"""账号/角色/邀请码/会话业务逻辑 (不依赖 FastAPI)。"""
from __future__ import annotations

import hmac
import logging
import re
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Any, Dict, List, Optional

from . import security
from .mailer import MailError
from .store import ALL_PERMS, BUILTIN_ROLES, NUMERIC_PERMS, Store, sha256, UNASSIGNABLE_ROLES

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.@-]{3,32}$")
LOGIN_FAIL_LIMIT, LOGIN_WINDOW = 5, 15 * 60
REDEEM_FAIL_LIMIT, REDEEM_FREEZE = 5, 30 * 60
REDEEM_USER_PER_HOUR, REDEEM_IP_PER_HOUR = 10, 30
GENERIC_LOGIN_ERROR = "用户名或密码错误"
logger = logging.getLogger(__name__)
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
CODE_TTL, CODE_GAP, CODE_MAX_ATTEMPTS = 600, 60, 5
EMAIL_FAIL_ALERT_AT = 3   # 当天发信失败满这么多次发一次运维告警（ZS-152）


# 协议版本（ZS-143）：等于 web/src/legal/types.ts 里两份协议较晚的生效日期。改协议日期时一起改；
# 已注册账号同意的版本落后时，网页登录后弹窗请他重新确认。检查脚本 2026-12-02_verify_terms_version.py 核对两边一致
TERMS_VERSION = "2026-12-05"

class AccessError(Exception):
    def __init__(self, status: int, detail: str, headers: Optional[Dict[str, str]] = None):
        super().__init__(detail)
        self.status, self.detail, self.headers = status, detail, headers or {}


# 付费权益：MCP、数据导出不随免费试用授予（ZS-141）
PAID_ONLY_PERMS = ("client.mcp", "data.export")


@dataclass
class Principal:
    user_id: int
    username: str
    role: str
    perms: Dict[str, int]
    client: str
    session: str
    sign_key: str
    must_change_password: bool = False
    member_expires_at: Optional[float] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def can(self, perm: str) -> bool:
        return perm in self.perms

    @property
    def history_days(self) -> int:
        return int(self.perms.get("data.history_days", 1))


class AccessService:
    def __init__(self, store: Store, jwt_secrets: List[str], *, registration: str = "open",
                 payment_enabled: bool = False, trial_role: str = "", trial_until: float = 0.0,
                 mailer=None, email_verify: bool = False, email_daily_cap: int = 300,
                 pay_test_users: frozenset = frozenset(), ops_alert: Optional[Callable[[str], Any]] = None):
        self.store = store
        self.ops_alert = ops_alert
        self.email_daily_cap = email_daily_cap
        self.mailer = mailer
        self.email_verify = email_verify
        self.payment_enabled = payment_enabled
        self.pay_test_users = pay_test_users
        self.trial_role = trial_role
        self.trial_until = trial_until
        # 后台「结束全员试用」（ZS-143 二期）：只能结束、不能恢复；写在 meta，重启后仍有效
        row = store.q1("SELECT value FROM meta WHERE key='trial_ended_at'")
        self.trial_ended_at = float(row["value"]) if row else None
        # 验证了邮箱之后的回调（OrderService 装上「注册后自动发券」）
        self.on_email_verified: Optional[Callable[[int], Any]] = None
        self._secrets = jwt_secrets
        self.registration = registration  # open | invite_only
        self._perm_cache: Dict[str, tuple] = {}
        # D9：返回生效策略里的 roles（{角色: 权限配置}）；None 表示尚未启用角色策略，权限仍读 role_permissions
        self.policy_roles: Callable[[], Optional[Dict[str, Any]]] = lambda: None

    # ------------------------------------------------------------------ 角色/权限
    def role_permissions(self, role: str) -> Dict[str, int]:
        ver = self.store.role_version()
        hit = self._perm_cache.get(role)
        if hit and hit[0] == ver:
            return hit[1]
        roles = self.policy_roles()
        if role == "public" and not self._has_own_config(role, roles):
            perms = self.role_permissions("free")          # 小程序公开等级没单独配置：照免费档
        elif roles is not None:
            from .policy import perms_for
            perms = perms_for(roles[role]) if role in roles else {}
        else:
            perms = self.legacy_role_permissions(role)
        self._perm_cache[role] = (ver, perms)
        return perms

    def _has_own_config(self, role: str, roles) -> bool:
        if roles is not None:
            return role in roles
        return bool(self.store.q1("SELECT 1 FROM role_permissions WHERE role=? LIMIT 1", (role,)))

    @staticmethod
    def _assignable(role: Optional[str]) -> None:
        if role in UNASSIGNABLE_ROLES:
            raise AccessError(422, f"{role} 等级不能分配给账号")

    def legacy_role_permissions(self, role: str) -> Dict[str, int]:
        rows = self.store.q("SELECT perm,value FROM role_permissions WHERE role=?", (role,))
        return {r["perm"]: int(r["value"]) for r in rows}

    def role_indicators(self, role: str) -> Optional[set]:
        """角色可见的指标编号；None 表示未启用指标级策略。"""
        roles = self.policy_roles()
        if roles is None:
            return None
        from .policy import allowed_indicators
        if role == "public" and role not in roles:
            role = "free"                                    # 小程序公开等级没加入策略：照免费档
        return allowed_indicators(roles[role]) if role in roles else set()

    def trial_active(self) -> bool:
        return bool(self.trial_role) and time.time() < self.trial_until and self.trial_ended_at is None

    def end_trial(self, actor: str) -> Dict[str, Any]:
        """结束全员试用（收费开通当天，后台按一次）。立即生效、不能恢复；不改配置、不重启。"""
        if self.trial_ended_at is not None:
            raise AccessError(409, "试用已经结束")
        if not self.trial_active():
            raise AccessError(409, "现在没有进行中的试用")
        now = time.time()
        # 两个管理员同时点：后到的插入不进去，按「已经结束」处理（409），并以库里的时间为准
        with self.store.tx() as c:
            hit = c.execute("INSERT OR IGNORE INTO meta(key,value) VALUES('trial_ended_at',?)", (str(now),)).rowcount
            row = c.execute("SELECT value FROM meta WHERE key='trial_ended_at'").fetchone()
        self.trial_ended_at = float(row["value"])
        if hit != 1:
            raise AccessError(409, "试用已经结束")
        self.store.audit(actor, "trial_end", self.trial_role, {"configured_until": self.trial_until})
        return self.trial_status()

    def trial_status(self) -> Dict[str, Any]:
        return {"role": self.trial_role or None, "configured_until": self.trial_until or None,
                "ended_at": self.trial_ended_at, "active": self.trial_active()}

    def _email_verified(self, user_id: int) -> None:
        if self.on_email_verified:
            try:
                self.on_email_verified(user_id)
            except Exception:
                logger.exception("on_email_verified failed for %s", user_id)

    def effective_role(self, user) -> str:
        role = self.actual_role(user)
        # 试用只抬高、不降低：已有更高等级的用户保持原等级
        if role != "admin" and self.trial_active() and self._rank(self.trial_role) > self._rank(role):
            return self.trial_role
        return role

    def actual_role(self, user) -> str:
        """不含试用的真实等级；会员开通的升降级判断只看它。"""
        if user["base_role"] == "admin":
            return "admin"
        if user["member_role"] and user["member_expires_at"] and user["member_expires_at"] > time.time():
            return user["member_role"]
        return user["base_role"]

    def user_permissions(self, user) -> Dict[str, int]:
        """账号此刻的权限：按生效等级（含试用）。但付费权益（PAID_ONLY_PERMS）不随试用授予，
        只在真实等级（付费、后台开通的会员、管理员）本身有时才保留（ZS-141）。"""
        role = self.effective_role(user)
        perms = self.role_permissions(role)
        actual = self.actual_role(user)
        if role != actual:
            real = self.role_permissions(actual)
            perms = {k: v for k, v in perms.items() if k not in PAID_ONLY_PERMS or k in real}
        return perms

    def principal_for(self, user, client: str, session: str, sign_key: str) -> Principal:
        role = self.effective_role(user)
        return Principal(
            user_id=user["id"], username=user["username"], role=role, perms=self.user_permissions(user),
            client=client, session=session, sign_key=sign_key,
            must_change_password=bool(user["must_change_password"]),
            member_expires_at=user["member_expires_at"] if role == user["member_role"] else None,
            extra={"indicators": self.role_indicators(role)},
        )

    # ------------------------------------------------------------------ 注册/登录
    def _create_user(self, username: str, password: str, base_role: str = "free", must_change: bool = False,
                     terms: bool = True, email: Optional[str] = None) -> int:
        return self.store.x(
            "INSERT INTO users(username,password_hash,base_role,must_change_password,terms_accepted_at,created_at,email,terms_version)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (username.lower(), security.hash_password(password), base_role, int(must_change),
             time.time() if terms else None, time.time(), email, TERMS_VERSION if terms else None))

    @staticmethod
    def _code_hash(purpose: str, email: str, code: str) -> str:
        # 用途进哈希：注册验证码不能拿去绑定邮箱或重置密码
        return sha256(f"{purpose}|{email}|{code}")

    @staticmethod
    def _norm_email(email: Optional[str]) -> str:
        email = (email or "").strip().lower()
        if len(email) > 254 or not EMAIL_RE.match(email):
            raise AccessError(422, "邮箱格式不正确")
        return email

    def _issue_code(self, email: str, purpose: str, subject: str, body: str, actor: str, ip: str) -> Dict[str, Any]:
        """发验证码：同一邮箱 60 秒间隔、10 分钟有效；全站每日上限（按北京时间零点重置，注册/绑定/找回共用）。"""
        now = time.time()
        row = self.store.q1("SELECT sent_at FROM email_codes WHERE email=?", (email,))
        if row and now - row["sent_at"] < CODE_GAP:
            raise AccessError(429, "验证码发送过于频繁，请稍后再试", {"Retry-After": str(int(CODE_GAP - (now - row["sent_at"])) + 1)})
        day = time.strftime("%Y-%m-%d", time.gmtime(now + 8 * 3600))
        with self.store.tx():
            self.store.x("INSERT OR IGNORE INTO email_send_daily(day,sent) VALUES(?,0)", (day,))
            self.store.x("UPDATE email_send_daily SET sent=sent+1 WHERE day=?", (day,))
            count = self.store.q1("SELECT sent FROM email_send_daily WHERE day=?", (day,))["sent"]
        if count > self.email_daily_cap:
            self.store.x("UPDATE email_send_daily SET sent=sent-1 WHERE day=?", (day,))
            logger.warning("email daily cap reached: %s/%s", self.email_daily_cap, day)
            raise AccessError(429, "今日验证码发送已达上限，请明天再试")
        code = f"{secrets.randbelow(1000000):06d}"
        self.store.x(
            "INSERT OR REPLACE INTO email_codes(email,code_hash,expires_at,attempts,sent_at) VALUES(?,?,?,?,?)",
            (email, self._code_hash(purpose, email, code), now + CODE_TTL, 0, now))
        try:
            self.mailer.send(email, subject, body.format(code=code, minutes=CODE_TTL // 60))
        except Exception as e:
            self.store.x("DELETE FROM email_codes WHERE email=?", (email,))
            # 只记用途和失败原因（SMTP 应答码、打码后的应答），不记收件邮箱（ZS-152）
            logger.warning("verification email failed: purpose=%s reason=%s", purpose,
                           e if isinstance(e, MailError) else type(e).__name__)
            self._count_mail_failure(day, getattr(e, "smtp_code", None) or type(e.__cause__ or e).__name__)
            raise AccessError(502, "验证码邮件发送失败，请稍后再试") from e
        self.store.audit(actor, f"{purpose}_code_sent", ip=ip)
        return {"sent": True, "expires_in": CODE_TTL}

    def _count_mail_failure(self, day: str, code) -> None:
        """当天失败计数；满 EMAIL_FAIL_ALERT_AT 次发一次告警，当天不再重复。告警只带失败次数和最近一次应答码。"""
        with self.store.tx():
            self.store.x("UPDATE email_send_daily SET failed=failed+1 WHERE day=?", (day,))
            row = self.store.q1("SELECT failed, alerted FROM email_send_daily WHERE day=?", (day,))
            fire = row["failed"] >= EMAIL_FAIL_ALERT_AT and not row["alerted"]
            if fire:
                self.store.x("UPDATE email_send_daily SET alerted=1 WHERE day=?", (day,))
        if fire and self.ops_alert:
            last = f"最近一次 SMTP 应答码 {code}" if isinstance(code, int) else f"最近一次失败原因 {code}（没有 SMTP 应答码）"
            self.ops_alert(f"验证码邮件发送失败：今天（{day}，北京时间）已失败 {row['failed']} 次，"
                           f"{last}。注册、绑定邮箱、找回密码都收不到验证码。")

    def email_stats(self) -> Dict[str, Any]:
        """后台看今天的验证码邮件：成功、失败（ZS-152）。"""
        day = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 8 * 3600))
        row = self.store.q1("SELECT sent, failed, alerted FROM email_send_daily WHERE day=?", (day,))
        sent, failed = (row["sent"], row["failed"]) if row else (0, 0)
        return {"day": day, "succeeded": sent - failed, "failed": failed, "alerted": bool(row and row["alerted"]),
                "daily_cap": self.email_daily_cap, "mailer": self.mailer is not None}

    def _check_code(self, email: str, purpose: str, code: str) -> None:
        row = self.store.q1("SELECT code_hash,expires_at,attempts FROM email_codes WHERE email=?", (email,))
        if not row:
            raise AccessError(422, "请先获取邮箱验证码")
        if time.time() > row["expires_at"]:
            self.store.x("DELETE FROM email_codes WHERE email=?", (email,))
            raise AccessError(422, "验证码已过期，请重新获取")
        if row["attempts"] >= CODE_MAX_ATTEMPTS:
            raise AccessError(429, "验证码错误次数过多，请重新获取")
        if not hmac.compare_digest(row["code_hash"], self._code_hash(purpose, email, (code or "").strip())):
            self.store.x("UPDATE email_codes SET attempts=attempts+1 WHERE email=?", (email,))
            raise AccessError(422, "验证码错误")
        self.store.x("DELETE FROM email_codes WHERE email=?", (email,))

    def _require_mailer(self) -> None:
        if self.mailer is None:
            raise AccessError(404, "邮件服务未开通")

    def send_register_code(self, email: str, ip: str) -> Dict[str, Any]:
        if not self.email_verify or self.mailer is None:
            raise AccessError(404, "当前未开启邮箱验证")
        email = self._norm_email(email)
        if self.store.q1("SELECT 1 FROM users WHERE email=?", (email,)):
            raise AccessError(409, "该邮箱已注册")
        # 审计 actor 沿用邮箱（注册前没有用户名）；注销时按邮箱一并脱敏
        return self._issue_code(email, "register", "知数星耀 注册验证码",
                                "您的注册验证码是 {code}，{minutes} 分钟内有效。如非本人操作，请忽略本邮件。", email, ip)

    def bootstrap_admin(self, username: str, password: str) -> bool:
        if self.store.q1("SELECT 1 FROM users WHERE base_role='admin' LIMIT 1"):
            return False
        err = security.password_policy_error(password, username)
        if err:
            raise ValueError(f"引导管理员密码不合规: {err}")
        self._create_user(username, password, base_role="admin", must_change=True)
        self.store.audit("system", "bootstrap_admin", username)
        return True

    def register(self, username: str, password: str, accept_terms: bool, invite_code: Optional[str], ip: str,
                 email: Optional[str] = None, email_code: Optional[str] = None) -> Dict[str, Any]:
        if not accept_terms:
            raise AccessError(422, "请先阅读并同意用户协议与隐私政策")
        email = (email or "").strip().lower() or None
        if self.email_verify:
            if not email or not EMAIL_RE.match(email) or len(email) > 254:
                raise AccessError(422, "请填写正确的邮箱")
            if not email_code:
                raise AccessError(422, "请填写邮箱验证码")
        if email and self.store.q1("SELECT 1 FROM users WHERE email=?", (email,)):
            raise AccessError(409, "该邮箱已注册")
        if not USERNAME_RE.match(username or ""):
            raise AccessError(422, "用户名为 3-32 位字母、数字或 _ . @ -")
        err = security.password_policy_error(password, username)
        if err:
            raise AccessError(422, err)
        if self.registration == "invite_only" and not invite_code:
            raise AccessError(422, "当前仅支持邀请码注册")
        if self.store.q1("SELECT 1 FROM users WHERE username=?", (username.lower(),)):
            raise AccessError(409, "用户名已被使用")
        if self.email_verify:
            self._check_code(email, "register", email_code)
        uid = self._create_user(username, password, email=email)
        self.store.audit(username, "register", ip=ip)
        if self.email_verify and email:
            self._email_verified(uid)                 # 注册时已验证邮箱：发「注册后自动发放」的券
        out: Dict[str, Any] = {"user_id": uid}
        if invite_code:
            out["redeemed"] = self.redeem(uid, invite_code, ip)
        return out

    def _login_key(self, username: str, ip: str) -> str:
        return f"{username.lower()}|{ip}"

    def _check_lockout(self, key: str) -> None:
        now = time.time()
        rows = self.store.q("SELECT at FROM login_attempts WHERE key=? AND at>? ORDER BY at", (key, now - LOGIN_WINDOW))
        if len(rows) >= LOGIN_FAIL_LIMIT:
            wait = int(rows[-LOGIN_FAIL_LIMIT]["at"] + LOGIN_WINDOW - now) + 1
            raise AccessError(429, "登录失败次数过多，请稍后再试", {"Retry-After": str(max(wait, 1))})

    def login(self, username: str, password: str, ip: str, client: str = "web") -> Dict[str, Any]:
        key = self._login_key(username, ip)
        self._check_lockout(key)
        user = self.store.q1("SELECT * FROM users WHERE username=?", (username.lower(),))
        ok = bool(user) and security.verify_password(user["password_hash"], password)
        if not ok or user["disabled"]:
            self.store.x("INSERT INTO login_attempts(key,at) VALUES(?,?)", (key, time.time()))
            self.store.audit(username, "login_failed", ip=ip)
            raise AccessError(401, GENERIC_LOGIN_ERROR)
        self.store.x("DELETE FROM login_attempts WHERE key=?", (key,))
        self.store.audit(username, "login", ip=ip, detail={"client": client})
        out = self._issue_session(user, client, ip)
        self.mark_login(user["id"])
        return out

    def mark_login(self, user_id: int) -> None:
        """MB-001：记最近一次登录成功的时间（密码登录、微信登录；刷新会话不算）。"""
        self.store.x("UPDATE users SET last_login_at=? WHERE id=?", (time.time(), user_id))

    def _issue_session(self, user, client: str, ip: str, rotate_from: Optional[int] = None) -> Dict[str, Any]:
        role = self.effective_role(user)
        perms = self.role_permissions(role)
        if client == "mp" and "client.mp" not in perms:
            raise AccessError(403, "当前角色无权使用小程序")
        if client == "web" and "client.web" not in perms:
            raise AccessError(403, "当前角色无权使用网页端")
        refresh = security.opaque_token()
        sk = security.sign_key()
        session = uuid.uuid4().hex[:16]
        now = time.time()
        with self.store.tx() as c:
            c.execute("INSERT INTO refresh_tokens(user_id,token_hash,client,created_at,expires_at,ip) VALUES(?,?,?,?,?,?)",
                      (user["id"], sha256(refresh), client, now, now + security.REFRESH_TTL, ip))
            max_sessions = int(perms.get("max_sessions", 2))
            active = c.execute(
                "SELECT id FROM refresh_tokens WHERE user_id=? AND used=0 AND revoked=0 AND expires_at>? ORDER BY id DESC",
                (user["id"], now)).fetchall()
            for row in active[max_sessions:]:
                c.execute("UPDATE refresh_tokens SET revoked=1 WHERE id=?", (row["id"],))
        access = security.make_access_token(self._secrets[0], user_id=user["id"], token_version=user["token_version"],
                                            client=client, sk=sk, session=session)
        return {"access_token": access, "expires_in": security.ACCESS_TTL, "refresh_token": refresh,
                "sign_key": sk, "session": session, "user": self.me_payload(self.principal_for(user, client, session, sk))}

    def refresh(self, refresh_token: str, ip: str) -> Dict[str, Any]:
        row = self.store.q1("SELECT * FROM refresh_tokens WHERE token_hash=?", (sha256(refresh_token or ""),))
        if not row or row["revoked"] or row["expires_at"] <= time.time():
            raise AccessError(401, "会话已失效，请重新登录")
        if row["used"]:
            # 已轮换的令牌再次出现: 视为被盗, 吊销该用户全部会话
            self.store.x("UPDATE refresh_tokens SET revoked=1 WHERE user_id=?", (row["user_id"],))
            self.store.audit(str(row["user_id"]), "refresh_reuse_detected", ip=ip)
            raise AccessError(401, "会话已失效，请重新登录")
        user = self.store.q1("SELECT * FROM users WHERE id=?", (row["user_id"],))
        if not user or user["disabled"]:
            raise AccessError(401, "会话已失效，请重新登录")
        self.store.x("UPDATE refresh_tokens SET used=1 WHERE id=?", (row["id"],))
        return self._issue_session(user, row["client"], ip)

    def logout(self, refresh_token: Optional[str]) -> None:
        if refresh_token:
            self.store.x("UPDATE refresh_tokens SET revoked=1 WHERE token_hash=?", (sha256(refresh_token),))

    def authenticate(self, access_token: str) -> Optional[Principal]:
        claims = security.decode_access_token(self._secrets, access_token)
        if not claims:
            return None
        user = self.store.q1("SELECT * FROM users WHERE id=?", (int(claims["sub"]),))
        if not user or user["disabled"] or user["token_version"] != claims.get("tv"):
            return None
        return self.principal_for(user, claims.get("cl", "web"), claims.get("ses", ""), claims.get("sk", ""))

    def change_password(self, user_id: int, old: str, new: str, ip: str) -> None:
        user = self.store.q1("SELECT * FROM users WHERE id=?", (user_id,))
        if not user or not security.verify_password(user["password_hash"], old):
            raise AccessError(401, "原密码错误")
        err = security.password_policy_error(new, user["username"])
        if err:
            raise AccessError(422, err)
        self.store.x("UPDATE users SET password_hash=?, token_version=token_version+1, must_change_password=0 WHERE id=?",
                     (security.hash_password(new), user_id))
        self.store.x("UPDATE refresh_tokens SET revoked=1 WHERE user_id=?", (user_id,))
        self.store.audit(user["username"], "change_password", ip=ip)

    def logout_all(self, user_id: int, ip: str) -> None:
        """退出所有设备：令牌版本加 1（访问令牌、MCP 令牌立即失效），刷新令牌全部吊销。"""
        with self.store.tx() as c:
            c.execute("UPDATE users SET token_version=token_version+1 WHERE id=?", (user_id,))
            c.execute("UPDATE refresh_tokens SET revoked=1 WHERE user_id=?", (user_id,))
        user = self.store.q1("SELECT username FROM users WHERE id=?", (user_id,))
        self.store.audit(user["username"] if user else str(user_id), "logout_all", ip=ip)

    # ------------------------------------------------------------------ 邮箱绑定与找回密码 (ZS-140)
    def _verify_current_password(self, user, password: str, ip: str) -> None:
        """敏感操作再次输入密码：错误计入登录失败锁定。"""
        key = self._login_key(user["username"], ip)
        self._check_lockout(key)
        if not security.verify_password(user["password_hash"], password or ""):
            self.store.x("INSERT INTO login_attempts(key,at) VALUES(?,?)", (key, time.time()))
            self.store.audit(user["username"], "password_confirm_failed", ip=ip)
            raise AccessError(401, "密码错误")

    def send_bind_code(self, user_id: int, email: str, ip: str) -> Dict[str, Any]:
        self._require_mailer()
        email = self._norm_email(email)
        user = self.store.q1("SELECT * FROM users WHERE id=?", (user_id,))
        if user["email"] == email:
            raise AccessError(422, "这已经是当前绑定的邮箱")
        if self.store.q1("SELECT 1 FROM users WHERE email=? AND id<>?", (email, user_id)):
            raise AccessError(409, "该邮箱已被其他账号使用")
        return self._issue_code(email, "bind", "知数星耀 绑定邮箱验证码",
                                "您正在为知数星耀账号绑定此邮箱，验证码是 {code}，{minutes} 分钟内有效。如非本人操作，请忽略本邮件。",
                                user["username"], ip)

    def bind_email(self, user_id: int, email: str, code: str, password: str, ip: str) -> Dict[str, Any]:
        self._require_mailer()
        email = self._norm_email(email)
        user = self.store.q1("SELECT * FROM users WHERE id=?", (user_id,))
        self._verify_current_password(user, password, ip)
        self._check_code(email, "bind", code)
        old = user["email"]
        try:
            self.store.x("UPDATE users SET email=? WHERE id=?", (email, user_id))
        except sqlite3.IntegrityError:
            raise AccessError(409, "该邮箱已被其他账号使用")
        self.store.audit(user["username"], "email_bind", detail={"changed": bool(old)}, ip=ip)
        self._email_verified(user_id)                 # 绑定（验证）了邮箱：同样只发给开关打开之后注册的账号、每人一张
        if old and old != email:
            try:  # 通知旧邮箱；发不出去不影响绑定结果
                self.mailer.send(old, "知数星耀 账号邮箱已更换",
                                 f"您的知数星耀账号（{user['username']}）绑定的邮箱已于刚才更换为 {self.mask_email(email)}。"
                                 "如非本人操作，请立即发邮件到 business@dreamotech.cn。")
            except Exception:
                logger.warning("email change notice to old address failed")
        return {"email": self.mask_email(email), "email_bound": True}

    def forgot_password(self, email: str, ip: str) -> Dict[str, Any]:
        """无论邮箱是否绑定都返回同样结果，避免被用来探测注册情况。停用、已注销的账号不发信。"""
        self._require_mailer()
        email = self._norm_email(email)
        user = self.store.q1("SELECT * FROM users WHERE email=? AND disabled=0 AND deleted_at IS NULL", (email,))
        if user:
            try:
                self._issue_code(email, "reset", "知数星耀 重置密码验证码",
                                 "您正在重置知数星耀账号的密码，验证码是 {code}，{minutes} 分钟内有效。"
                                 "如非本人操作，请忽略本邮件，您的密码不会改变。", user["username"], ip)
            except AccessError as e:
                logger.info("reset code not sent: %s", e.detail)
        return {"sent": True, "expires_in": CODE_TTL}

    def reset_password_by_email(self, email: str, code: str, new_password: str, ip: str) -> None:
        self._require_mailer()
        email = self._norm_email(email)
        user = self.store.q1("SELECT * FROM users WHERE email=? AND deleted_at IS NULL", (email,))
        # 先校验新密码，避免弱密码白白消耗验证码
        err = security.password_policy_error(new_password, user["username"] if user else "")
        if err:
            raise AccessError(422, err)
        self._check_code(email, "reset", code)
        if not user:
            raise AccessError(422, "请先获取邮箱验证码")
        # 不改 disabled：被管理员停用的账号重置后仍然登不上
        with self.store.tx() as c:
            c.execute("UPDATE users SET password_hash=?, token_version=token_version+1, must_change_password=0 WHERE id=?",
                      (security.hash_password(new_password), user["id"]))
            c.execute("UPDATE refresh_tokens SET revoked=1 WHERE user_id=?", (user["id"],))
            prefix = self._login_key(user["username"], "")
            c.execute("DELETE FROM login_attempts WHERE substr(key,1,?)=?", (len(prefix), prefix))
        self.store.audit(user["username"], "password_reset_by_email", ip=ip)

    # ------------------------------------------------------------------ 注销 / 删除 (ZS-140)
    def delete_self(self, user_id: int, confirm: str, ip: str, *, password: Optional[str] = None,
                    wechat_openid: Optional[str] = None) -> None:
        if confirm != "注销":
            raise AccessError(422, "请输入「注销」两个字确认")
        user = self.store.q1("SELECT * FROM users WHERE id=?", (user_id,))
        if not user or user["deleted_at"]:
            raise AccessError(404, "用户不存在")
        if user["base_role"] == "admin":
            raise AccessError(409, "管理员账号不能自助注销，请先由其他管理员取消管理员角色（防止系统里没有管理员）")
        if wechat_openid is not None:
            if not user["wechat_openid"] or not hmac.compare_digest(user["wechat_openid"], wechat_openid):
                raise AccessError(401, "微信身份确认失败")
        else:
            self._verify_current_password(user, password or "", ip)
        self._delete_user(user, by_admin=None, reason="", ip=ip)

    def admin_delete_user(self, user_id: int, actor_id: int, actor: str, confirm_username: str, reason: str, ip: str) -> None:
        user = self.store.q1("SELECT * FROM users WHERE id=?", (user_id,))
        if not user or user["deleted_at"]:
            raise AccessError(404, "用户不存在")
        if user_id == actor_id:
            raise AccessError(409, "不能删除自己的账号")
        if user["base_role"] == "admin":
            raise AccessError(409, "不能删除管理员账号，请先取消其管理员角色")
        if (confirm_username or "").strip().lower() != user["username"]:
            raise AccessError(422, "确认用户名不一致")
        reason = (reason or "").strip()
        if not reason or len(reason) > 200:
            raise AccessError(422, "请填写删除原因（200 字以内）")
        self._delete_user(user, by_admin=actor, reason=reason, ip=ip)

    def _delete_user(self, user, *, by_admin: Optional[str], reason: str, ip: str) -> None:
        """按 openspec add-account-deletion-and-email-recovery-v1 design §2：账号行改成墓碑，去掉能指向本人的信息。"""
        uid, name, email = user["id"], user["username"], user["email"]
        tomb = f"deleted#{uid}"
        now = time.time()
        with self.store.tx() as c:
            c.execute("UPDATE users SET username=?, email=NULL, wechat_openid=NULL, password_hash=?, disabled=1, "
                      "token_version=token_version+1, member_role=NULL, member_expires_at=NULL, must_change_password=0, "
                      "deleted_at=? WHERE id=?",
                      (tomb, security.hash_password(security.opaque_token()), now, uid))
            c.execute("DELETE FROM refresh_tokens WHERE user_id=?", (uid,))
            c.execute("DELETE FROM mcp_tokens WHERE user_id=?", (uid,))
            c.execute("DELETE FROM end_user_refs WHERE user_id=?", (uid,))
            prefix = self._login_key(name, "")
            c.execute("DELETE FROM login_attempts WHERE substr(key,1,?)=?", (len(prefix), prefix))
            c.execute("DELETE FROM redeem_attempts WHERE key=?", (f"u:{uid}",))
            c.execute("UPDATE redemptions SET ip=NULL WHERE user_id=?", (uid,))
            idents = [name] + ([email] if email else [])
            marks = ",".join("?" * len(idents))
            # 以 user_id 作 actor 的只有兑换和刷新令牌重用这两类；其余数字 target 是套餐/邀请码等编号，不能误改
            by_id = "(actor=? AND action IN ('invite_redeem','refresh_reuse_detected'))"
            c.execute(f"UPDATE audit_log SET ip=NULL WHERE actor IN ({marks}) OR target IN ({marks}) OR {by_id}",
                      (*idents, *idents, str(uid)))
            c.execute(f"UPDATE audit_log SET actor=? WHERE actor IN ({marks}) OR {by_id}", (tomb, *idents, str(uid)))
            c.execute(f"UPDATE audit_log SET target=? WHERE target IN ({marks})", (tomb, *idents))
            if email:
                c.execute("DELETE FROM email_codes WHERE email=?", (email,))
        self.store.audit(by_admin or tomb, "account_delete", tomb,
                         {"by": "admin" if by_admin else "self", "reason": reason}, None if by_admin is None else ip)

    def is_pay_tester(self, username: str) -> bool:
        return username.lower() in self.pay_test_users

    def can_buy(self, username: str) -> bool:
        """付费开关打开，或在门槛测试名单里。"""
        return self.payment_enabled or self.is_pay_tester(username)

    def me_payload(self, p: Principal) -> Dict[str, Any]:
        out = self._me_payload(p)
        # 名单外的账号：输出与没有名单时逐字节一致；名单内才多出 payment_test 并打开入口
        if self.is_pay_tester(p.username):
            out["payment_enabled"] = True
            out["payment_test"] = True
        return out

    def _me_payload(self, p: Principal) -> Dict[str, Any]:
        return {
            "username": p.username, "role": p.role, "role_label": self.role_label(p.role),
            "permissions": sorted(p.perms), "history_days": p.history_days,
            "member_expires_at": p.member_expires_at, "must_change_password": p.must_change_password,
            "client": p.client, "perm_min_role": self.perm_min_role(),
            "payment_enabled": self.payment_enabled,
            **self._email_fields(p.user_id),
            **(self.terms_state(p.user_id) if p.user_id else {}),
            "trial": {"role": self.trial_role, "role_label": self.role_label(self.trial_role), "until": self.trial_until}
            if self.trial_active() else None,
        }

    def terms_state(self, user_id: int) -> Dict[str, Any]:
        """terms_ok 为假时网页弹窗请用户确认 terms_version 这一版协议。"""
        row = self.store.q1("SELECT terms_version FROM users WHERE id=?", (user_id,))
        return {"terms_ok": bool(row) and row["terms_version"] == TERMS_VERSION, "terms_version": TERMS_VERSION}

    def accept_terms(self, user_id: int, version: str, ip: str) -> Dict[str, Any]:
        if version != TERMS_VERSION:
            raise AccessError(409, "协议已更新，请刷新页面后再确认")
        self.store.x("UPDATE users SET terms_version=?, terms_accepted_at=? WHERE id=?", (version, time.time(), user_id))
        row = self.store.q1("SELECT username FROM users WHERE id=?", (user_id,))
        self.store.audit(row["username"] if row else str(user_id), "terms_accept", version, ip=ip)
        return self.terms_state(user_id)

    @staticmethod
    def mask_email(email: str) -> str:
        local, _, domain = email.partition("@")
        keep = 2 if len(local) > 2 else 1
        return f"{local[:keep]}***@{domain}"

    def _email_fields(self, user_id: int) -> Dict[str, Any]:
        row = self.store.q1("SELECT email FROM users WHERE id=?", (user_id,)) if user_id else None
        email = row["email"] if row else None
        return {"email": self.mask_email(email) if email else None, "email_bound": bool(email),
                "mail_available": self.mailer is not None}

    def role_label(self, role: str) -> str:
        row = self.store.q1("SELECT label FROM roles WHERE name=?", (role,))
        return row["label"] if row else role

    # ------------------------------------------------------------------ 邀请码
    def create_invites(self, role: str, duration_days: int, count: int, max_uses: int,
                       expires_at: Optional[float], note: str, actor: str, actor_id: Optional[int]) -> List[str]:
        if not self.store.q1("SELECT 1 FROM roles WHERE name=?", (role,)):
            raise AccessError(422, "目标角色不存在")
        if role == "admin":
            raise AccessError(422, "邀请码不能授予管理员角色")
        self._assignable(role)
        if not (1 <= duration_days <= 3650 and 1 <= count <= 200 and 1 <= max_uses <= 10000):
            raise AccessError(422, "天数/数量/次数超出范围")
        codes = []
        for _ in range(count):
            code = security.new_invite_code()
            self.store.x(
                "INSERT INTO invite_codes(code_hash,code_hint,role,duration_days,max_uses,expires_at,note,created_by,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (sha256(security.normalize_code(code)), code[-4:], role, duration_days, max_uses, expires_at, note,
                 actor_id, time.time()))
            codes.append(code)
        self.store.audit(actor, "invite_create", role, {"count": count, "days": duration_days, "max_uses": max_uses})
        return codes

    def _redeem_guard(self, user_id: int, ip: str) -> None:
        now = time.time()
        freeze = self.store.q(
            "SELECT at FROM redeem_attempts WHERE key=? AND ok=0 AND at>? ORDER BY at", (f"u:{user_id}", now - REDEEM_FREEZE))
        if len(freeze) >= REDEEM_FAIL_LIMIT:
            wait = int(freeze[-REDEEM_FAIL_LIMIT]["at"] + REDEEM_FREEZE - now) + 1
            raise AccessError(429, "兑换失败次数过多，已临时冻结", {"Retry-After": str(max(wait, 1))})
        for key, limit in ((f"u:{user_id}", REDEEM_USER_PER_HOUR), (f"ip:{ip}", REDEEM_IP_PER_HOUR)):
            n = self.store.q1("SELECT COUNT(*) c FROM redeem_attempts WHERE key=? AND at>?", (key, now - 3600))["c"]
            if n >= limit:
                raise AccessError(429, "兑换过于频繁，请稍后再试", {"Retry-After": "3600"})

    def redeem(self, user_id: int, code: str, ip: str) -> Dict[str, Any]:
        self._redeem_guard(user_id, ip)
        now = time.time()

        def fail(msg: str):
            for key in (f"u:{user_id}", f"ip:{ip}"):
                self.store.x("INSERT INTO redeem_attempts(key,at,ok) VALUES(?,?,0)", (key, now))
            raise AccessError(422, msg)

        if not security.code_checksum_ok(code):
            fail("邀请码无效")
        with self.store.tx() as c:
            inv = c.execute("SELECT * FROM invite_codes WHERE code_hash=?",
                            (sha256(security.normalize_code(code)),)).fetchone()
            if not inv or inv["status"] != "active":
                invalid = True
            elif inv["expires_at"] and inv["expires_at"] <= now:
                invalid = True
            elif inv["used_count"] >= inv["max_uses"]:
                invalid = True
            else:
                invalid = False
            if invalid:
                pass
            else:
                user = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
                # 当前真实等级（不含试用）更高时拒绝兑换低等级邀请码，不消耗邀请码（ZS-143 第二轮）：
                # 否则会延长高等级、并把付费的升级订单挤出会员链
                cur = self.actual_role(user)
                if cur != "free" and self._rank(cur) > self._rank(inv["role"]):
                    raise AccessError(409, "当前等级更高，到期后再兑换")
                new_role, expires = self._grant_in_tx(c, user, inv["role"], inv["duration_days"], now, source="invite",
                                                      lower="keep", note=f"invite#{inv['id']}", actor=str(user_id))
                c.execute("UPDATE invite_codes SET used_count=used_count+1 WHERE id=?", (inv["id"],))
                c.execute("INSERT INTO redemptions(invite_id,user_id,role,expires_at,at,ip) VALUES(?,?,?,?,?,?)",
                          (inv["id"], user_id, new_role, expires, now, ip))
                c.execute("INSERT INTO redeem_attempts(key,at,ok) VALUES(?,?,1)", (f"u:{user_id}", now))
        if invalid:
            fail("邀请码无效、已过期或已用完")
        self.store.audit(str(user_id), "invite_redeem", new_role, {"expires_at": expires}, ip)
        return {"role": new_role, "role_label": self.role_label(new_role), "member_expires_at": expires}

    def _rank(self, role: str) -> int:
        perms = self.role_permissions(role)
        return sum(1 for p in perms if p.startswith("page.")) * 1000 + perms.get("data.history_days", 0)

    # ------------------------------------------------------------------ 会员开通 (后台/邀请码/将来的支付回调统一入口)
    def _grant_in_tx(self, c, user, role: str, days: int, now: float, *, source: str, lower: str,
                     plan_id: Optional[int] = None, amount_cents: int = 0, channel: Optional[str] = None,
                     note: Optional[str] = None, actor: Optional[str] = None) -> tuple:
        active = bool(user["member_role"] and user["member_expires_at"] and user["member_expires_at"] > now)
        before = user["member_expires_at"] if active else None
        start = user["member_expires_at"] if active and user["member_role"] == role else now
        expires = start + days * 86400
        new_role = role
        cur_role = self.actual_role(user)
        if cur_role != "free" and self._rank(cur_role) > self._rank(role):
            # 后台开通拒绝降级, 避免误缩短用户已付费时长
            if lower == "reject":
                raise AccessError(409, f"该用户当前等级（{self.role_label(cur_role)}）高于所选套餐，请先清除会员再开通")
            new_role = cur_role
            expires = max(expires, user["member_expires_at"] or 0)
        c.execute("UPDATE users SET member_role=?, member_expires_at=? WHERE id=?", (new_role, expires, user["id"]))
        c.execute("INSERT INTO membership_grants(user_id,role,days,expires_before,expires_after,source,plan_id,"
                  "amount_cents,channel,note,actor,at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  (user["id"], new_role, days, before, expires, source, plan_id, amount_cents, channel, note, actor, now))
        return new_role, expires

    def grant_membership(self, user_id: int, actor: str, *, plan_id: Optional[int] = None, role: Optional[str] = None,
                         days: Optional[int] = None, amount_cents: int = 0, channel: str = "", note: str = "",
                         source: str = "admin") -> Dict[str, Any]:
        if plan_id is not None:
            plan = self.store.q1("SELECT * FROM plans WHERE id=?", (plan_id,))
            if not plan:
                raise AccessError(404, "套餐不存在")
            role, days = plan["role"], plan["duration_days"]
        if not role or not self.store.q1("SELECT 1 FROM roles WHERE name=?", (role,)) or role == "admin":
            raise AccessError(422, "目标角色无效")
        self._assignable(role)
        if not isinstance(days, int) or not (1 <= days <= 3650):
            raise AccessError(422, "天数范围 1–3650")
        if amount_cents < 0:
            raise AccessError(422, "金额不能为负，更正请使用冲正")
        now = time.time()
        with self.store.tx() as c:
            user = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
            if not user:
                raise AccessError(404, "用户不存在")
            new_role, expires = self._grant_in_tx(c, user, role, days, now, source=source, lower="reject",
                                                  plan_id=plan_id, amount_cents=amount_cents, channel=channel or None,
                                                  note=note or None, actor=actor)
        self.store.audit(actor, "membership_grant", user["username"],
                         {"role": new_role, "days": days, "plan_id": plan_id, "amount_cents": amount_cents,
                          "channel": channel, "expires_at": expires})
        return {"role": new_role, "role_label": self.role_label(new_role), "member_expires_at": expires}

    def correct_grant(self, grant_id: int, amount_cents: int, note: str, actor: str) -> None:
        ref = self.store.q1("SELECT * FROM membership_grants WHERE id=?", (grant_id,))
        if not ref:
            raise AccessError(404, "开通记录不存在")
        if amount_cents == 0 or not note:
            raise AccessError(422, "冲正需填写非零金额与说明")
        # 记录只追加不修改: 更正以冲正行体现, 原行保留
        self.store.x("INSERT INTO membership_grants(user_id,role,days,source,amount_cents,channel,note,ref_id,actor,at)"
                     " VALUES(?,?,0,'admin',?,'correction',?,?,?,?)",
                     (ref["user_id"], ref["role"], amount_cents, note, grant_id, actor, time.time()))
        self.store.audit(actor, "grant_correction", str(grant_id), {"amount_cents": amount_cents, "note": note})

    def list_grants(self, start: Optional[float] = None, end: Optional[float] = None, source: Optional[str] = None,
                    username: Optional[str] = None, limit: int = 1000) -> Dict[str, Any]:
        where, args = ["1=1"], []
        if start is not None:
            where.append("g.at>=?"); args.append(start)
        if end is not None:
            where.append("g.at<?"); args.append(end)
        if source:
            where.append("g.source=?"); args.append(source)
        if username:
            where.append("u.username=?"); args.append(username.lower())
        sql = (" FROM membership_grants g JOIN users u ON u.id=g.user_id LEFT JOIN plans p ON p.id=g.plan_id"
               f" WHERE {' AND '.join(where)}")
        rows = self.store.q(f"SELECT g.*, u.username, p.name plan_name{sql} ORDER BY g.id DESC LIMIT ?", (*args, limit))
        total = self.store.q1(f"SELECT COALESCE(SUM(g.amount_cents),0) t, COUNT(*) n{sql}", args)
        return {"items": [dict(r) for r in rows], "total_cents": total["t"], "count": total["n"]}

    # ------------------------------------------------------------------ 套餐
    def list_plans(self, listed_only: bool = False, *, tester: bool = False, formal: bool = True) -> List[Dict[str, Any]]:
        """listed_only：用户侧。formal=上架的正式套餐；tester=再加上测试套餐（只对门槛测试名单）。"""
        if listed_only:
            conds = (["(listed=1 AND test_only=0)"] if formal else []) + (["test_only=1"] if tester else [])
            sql = "SELECT * FROM plans WHERE " + (" OR ".join(conds) or "0") + " ORDER BY sort, id"
        else:
            sql = "SELECT * FROM plans ORDER BY sort, id"
        return [{**dict(r), "listed": bool(r["listed"]), "test_only": bool(r["test_only"]),
                 "role_label": self.role_label(r["role"])} for r in self.store.q(sql)]

    def save_plan(self, plan_id: Optional[int], data: Dict[str, Any], actor: str) -> int:
        name = (data.get("name") or "").strip()
        role, days, price = data.get("role"), data.get("duration_days"), data.get("price_cents")
        if not name or len(name) > 40:
            raise AccessError(422, "套餐名称 1–40 字")
        if not role or role == "admin" or not self.store.q1("SELECT 1 FROM roles WHERE name=?", (role,)):
            raise AccessError(422, "套餐对应角色无效（不能是管理员）")
        self._assignable(role)
        if not isinstance(days, int) or not (1 <= days <= 3650):
            raise AccessError(422, "天数范围 1–3650")
        if not isinstance(price, int) or not (0 <= price <= 100_000_000):
            raise AccessError(422, "标价无效")
        now = time.time()
        test_only = int(bool(data.get("test_only")))
        if test_only and data.get("listed"):
            raise AccessError(422, "测试套餐不能上架（只给门槛测试名单使用）")
        vals = (name, role, days, price, int(bool(data.get("listed"))), int(data.get("sort") or 0),
                (data.get("note") or "")[:200])
        if plan_id is None:
            # 新套餐默认不上架: 上架前需确认主体资质与价格
            vals = vals[:4] + (0,) + vals[5:]
            plan_id = self.store.x("INSERT INTO plans(name,role,duration_days,price_cents,listed,sort,note,created_at,"
                                   "updated_at,test_only) VALUES(?,?,?,?,?,?,?,?,?,?)", (*vals, now, now, test_only))
        elif self.store.x("UPDATE plans SET name=?,role=?,duration_days=?,price_cents=?,listed=?,sort=?,note=?,"
                          "updated_at=?,test_only=? WHERE id=?", (*vals, now, test_only, plan_id)) == 0:
            raise AccessError(404, "套餐不存在")
        self.store.audit(actor, "plan_save", str(plan_id), {"name": name, "role": role, "days": days,
                                                             "price_cents": price, "listed": vals[4], "test_only": test_only})
        return plan_id

    def delete_plan(self, plan_id: int, actor: str) -> None:
        if self.store.q1("SELECT 1 FROM membership_grants WHERE plan_id=? LIMIT 1", (plan_id,)):
            raise AccessError(409, "该套餐已有开通记录，只能下架不能删除")
        if self.store.x("DELETE FROM plans WHERE id=?", (plan_id,)) == 0:
            raise AccessError(404, "套餐不存在")
        self.store.audit(actor, "plan_delete", str(plan_id))

    def public_pricing(self) -> Dict[str, Any]:
        """公开价格页（ZS-141，免登录）：已上架的正式套餐，加各等级按当前生效权限算出的权益。
        只给展示用字段，不含 id、排序、上架和测试标记。"""
        from ..indicator_catalog import PAGES
        rows = self.store.q("SELECT name, role, duration_days, price_cents, note FROM plans "
                            "WHERE listed=1 AND test_only=0 ORDER BY sort, id")
        plans = [{"name": r["name"], "role": r["role"], "role_label": self.role_label(r["role"]),
                  "duration_days": r["duration_days"], "price_cents": r["price_cents"], "note": r["note"] or ""}
                 for r in rows]
        # 折算：同等级有 30 天套餐时，按它算「相当于每月」和「比月卡省多少」；全部用整数分，四舍五入
        month = {}
        for p in plans:
            if p["duration_days"] == 30:
                month.setdefault(p["role"], p["price_cents"])
        for p in plans:
            base, days, price = month.get(p["role"]), p["duration_days"], p["price_cents"]
            p["per_month_cents"] = p["save_cents"] = p["save_pct"] = None
            if base and days != 30:
                p["per_month_cents"] = (price * 60 + days) // (2 * days)
                diff = base * days - price * 30                    # 单位：1/30 分
                if diff > 0:
                    p["save_cents"] = (diff * 2 + 30) // 60
                    p["save_pct"] = (diff * 200 + base * days) // (2 * base * days)
        tiers = []
        for role in dict.fromkeys(["free", "vip", "svip", *(p["role"] for p in plans)]):
            perms = self.role_permissions(role)
            tiers.append({"role": role, "label": self.role_label(role),
                          "pages": [title for key, title in PAGES.items() if perms.get(f"page.{key}")],
                          "history_days": int(perms.get("data.history_days", 0)),
                          "max_sessions": int(perms.get("max_sessions", 0)),
                          "detail": bool(perms.get("data.detail")), "members": bool(perms.get("data.members")),
                          "export": bool(perms.get("data.export")), "mcp": bool(perms.get("client.mcp"))})
        return {"plans": plans, "tiers": tiers}

    def plan_contact_text(self) -> str:
        row = self.store.q1("SELECT value FROM meta WHERE key='plan_contact_text'")
        return row["value"] if row else ""

    def set_plan_contact_text(self, text: str, actor: str) -> None:
        text = (text or "").strip()[:500]
        self.store.x("INSERT INTO meta(key,value) VALUES('plan_contact_text',?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (text,))
        self.store.audit(actor, "plan_contact_update")

    def perm_min_role(self) -> Dict[str, Optional[str]]:
        """各权限点的最低可开通等级 (不含管理员), 供前端锁定预告显示, 不涉及数据。"""
        roles = [r["name"] for r in self.store.q("SELECT name FROM roles WHERE name NOT IN ('admin','free','public')")]
        roles.sort(key=self._rank)
        out: Dict[str, Optional[str]] = {}
        for perm in [p for p in ALL_PERMS if p.startswith("page.")] + ["data.detail", "data.members"]:
            hit = next((r for r in roles if perm in self.role_permissions(r)), None)
            out[perm] = self.role_label(hit) if hit else None
        return out

    # ------------------------------------------------------------------ 管理
    def list_users(self, limit: int = 200, expiring_within_days: Optional[int] = None) -> List[Dict[str, Any]]:
        if expiring_within_days:
            now = time.time()
            rows = self.store.q("SELECT * FROM users WHERE deleted_at IS NULL AND member_expires_at>? AND member_expires_at<=? "
                                "ORDER BY member_expires_at LIMIT ?", (now, now + expiring_within_days * 86400, limit))
        else:
            rows = self.store.q("SELECT * FROM users WHERE deleted_at IS NULL ORDER BY id DESC LIMIT ?", (limit,))
        return [{"id": r["id"], "username": r["username"], "base_role": r["base_role"], "member_role": r["member_role"],
                 "member_expires_at": r["member_expires_at"], "effective_role": self.effective_role(r),
                 "disabled": bool(r["disabled"]), "created_at": r["created_at"],
                 "has_wechat": bool(r["wechat_openid"]), "has_email": bool(r["email"])} for r in rows]

    def update_user(self, user_id: int, actor: str, *, base_role: Optional[str] = None, member_role: Optional[str] = None,
                    member_expires_at: Optional[float] = None, disabled: Optional[bool] = None,
                    clear_member: bool = False) -> None:
        user = self.store.q1("SELECT * FROM users WHERE id=?", (user_id,))
        if not user:
            raise AccessError(404, "用户不存在")
        for role in (base_role, member_role):
            if role and not self.store.q1("SELECT 1 FROM roles WHERE name=?", (role,)):
                raise AccessError(422, f"角色不存在: {role}")
            self._assignable(role)
        if user["base_role"] == "admin" and (base_role not in (None, "admin") or disabled):
            if self.store.q1("SELECT COUNT(*) c FROM users WHERE base_role='admin' AND disabled=0")["c"] <= 1:
                raise AccessError(409, "不能移除或禁用最后一个管理员")
        with self.store.tx() as c:
            if base_role:
                c.execute("UPDATE users SET base_role=? WHERE id=?", (base_role, user_id))
            if clear_member:
                c.execute("UPDATE users SET member_role=NULL, member_expires_at=NULL WHERE id=?", (user_id,))
            if member_role:
                c.execute("UPDATE users SET member_role=? WHERE id=?", (member_role, user_id))
            if member_expires_at is not None:
                c.execute("UPDATE users SET member_expires_at=? WHERE id=?", (member_expires_at, user_id))
            if disabled is not None:
                c.execute("UPDATE users SET disabled=?, token_version=token_version+1 WHERE id=?", (int(disabled), user_id))
                if disabled:
                    c.execute("UPDATE refresh_tokens SET revoked=1 WHERE user_id=?", (user_id,))
        self.store.audit(actor, "user_update", user["username"], {
            "base_role": base_role, "member_role": member_role, "member_expires_at": member_expires_at,
            "disabled": disabled, "clear_member": clear_member})

    def reset_password(self, user_id: int, actor: str) -> str:
        user = self.store.q1("SELECT * FROM users WHERE id=?", (user_id,))
        if not user:
            raise AccessError(404, "用户不存在")
        temp = security.opaque_token()[:14] + "Aa1"
        self.store.x("UPDATE users SET password_hash=?, must_change_password=1, token_version=token_version+1 WHERE id=?",
                     (security.hash_password(temp), user_id))
        self.store.x("UPDATE refresh_tokens SET revoked=1 WHERE user_id=?", (user_id,))
        self.store.audit(actor, "password_reset", user["username"])
        return temp

    def list_roles(self) -> List[Dict[str, Any]]:
        out = []
        for r in self.store.q("SELECT * FROM roles ORDER BY builtin DESC, name"):
            out.append({"name": r["name"], "label": r["label"], "builtin": bool(r["builtin"]),
                        "permissions": self.role_permissions(r["name"])})
        return out

    def _validate_perms(self, perms: Dict[str, int]) -> Dict[str, int]:
        clean: Dict[str, int] = {}
        for perm, val in perms.items():
            if perm not in ALL_PERMS:
                raise AccessError(422, f"未知权限点: {perm}")
            if perm in NUMERIC_PERMS:
                lo, hi = NUMERIC_PERMS[perm]
                if not isinstance(val, int) or not (lo <= val <= hi):
                    raise AccessError(422, f"{perm} 取值范围 {lo}–{hi}")
                clean[perm] = val
            elif val:
                clean[perm] = 1
        return clean

    def save_role(self, name: str, label: str, perms: Dict[str, int], actor: str, create: bool) -> None:
        if not re.match(r"^[a-z][a-z0-9_]{1,31}$", name):
            raise AccessError(422, "角色标识为 2-32 位小写字母/数字/下划线，字母开头")
        exists = self.store.q1("SELECT * FROM roles WHERE name=?", (name,))
        if create and exists:
            raise AccessError(409, "角色已存在")
        if not create and not exists:
            raise AccessError(404, "角色不存在")
        if self.policy_roles() is not None and perms:
            raise AccessError(410, "角色权限已改由“角色权限配置”页按策略版本修改")
        clean = self._validate_perms(perms) if self.policy_roles() is None else {}
        if self.policy_roles() is None and name == "admin" and "admin.console" not in clean:
            raise AccessError(409, "管理员角色必须保留 admin.console")
        with self.store.tx() as c:
            if create:
                c.execute("INSERT INTO roles(name,label,builtin) VALUES(?,?,0)", (name, label or name))
            else:
                c.execute("UPDATE roles SET label=? WHERE name=?", (label or exists["label"], name))
            c.execute("DELETE FROM role_permissions WHERE role=?", (name,))
            for perm, val in clean.items():
                c.execute("INSERT INTO role_permissions(role,perm,value) VALUES(?,?,?)", (name, perm, val))
        self.store.bump_role_version()
        self.store.audit(actor, "role_create" if create else "role_update", name, {"permissions": clean})

    def delete_role(self, name: str, actor: str) -> None:
        row = self.store.q1("SELECT * FROM roles WHERE name=?", (name,))
        if not row:
            raise AccessError(404, "角色不存在")
        if row["builtin"]:
            raise AccessError(409, "内置角色不可删除")
        if self.store.q1("SELECT 1 FROM users WHERE base_role=? OR member_role=? LIMIT 1", (name, name)):
            raise AccessError(409, "仍有用户使用该角色")
        if name in (self.policy_roles() or {}):
            raise AccessError(409, "该角色仍在生效的角色策略中，请先在角色权限配置页移除")
        with self.store.tx() as c:
            c.execute("DELETE FROM role_permissions WHERE role=?", (name,))
            c.execute("DELETE FROM roles WHERE name=?", (name,))
        self.store.bump_role_version()
        self.store.audit(actor, "role_delete", name)

    def list_invites(self, limit: int = 200) -> List[Dict[str, Any]]:
        rows = self.store.q("SELECT * FROM invite_codes ORDER BY id DESC LIMIT ?", (limit,))
        return [{"id": r["id"], "hint": f"****-****-{r['code_hint']}", "role": r["role"],
                 "duration_days": r["duration_days"], "max_uses": r["max_uses"], "used_count": r["used_count"],
                 "expires_at": r["expires_at"], "status": r["status"], "note": r["note"]} for r in rows]

    def revoke_invite(self, invite_id: int, actor: str) -> None:
        if self.store.x("UPDATE invite_codes SET status='revoked' WHERE id=?", (invite_id,)) == 0:
            raise AccessError(404, "邀请码不存在")
        self.store.audit(actor, "invite_revoke", str(invite_id))

    def list_audit(self, limit: int = 200) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.store.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]

    def list_redemptions(self, limit: int = 200) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.store.q(
            "SELECT r.*, u.username FROM redemptions r JOIN users u ON u.id=r.user_id ORDER BY r.id DESC LIMIT ?", (limit,))]
