"""代金券（ZS-143 二期）。只能由我们免费发放，不能购买、转让、兑现；一笔订单最多一张；退款不退券。

- vouchers：券种。面额、最低消费（按标价）、适用等级、最短天数、有效期（领取后若干天或固定到期日）、发放截止、每人限领、总量都在后台配置。
- user_vouchers：发到人的每一张。unused → locked（待支付订单占用）→ used（订单开通时）；关单、或订单从未开通就退款时回到 unused；
  后台可作废（void）。发放来源：admin（后台指定用户）、code（兑换码）、batch（发给全部已注册账号）、register（注册并验证邮箱后自动发）。
  batch、register 每人每个券种最多一张（唯一索引保证幂等）。
- voucher_email_claims：注册自动发过的邮箱（规范化后加密钥的 HMAC 摘要，不存原文、不关联用户），每个券种每个邮箱只发一次，
  注销后也记得；保留 email_keep_days 天（默认 365，INSIGHT_VOUCHER_EMAIL_KEEP_DAYS）。只约束注册自动发。
- voucher_codes：兑换码，哈希存储，和邀请码同样的格式和限流。
- 付费开关关着时（ZS-149）：可以建券种、改券种，但不发放——后台发给用户、发给全部、生成兑换码、兑换码兑换都拒绝，
  注册自动发放不触发。测试名单也不例外。开通当天的顺序：建券种 → 打开付费开关 → 再发券。
"""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any, Dict, List, Optional

from ..access import security
from ..access.service import AccessError
from ..access.store import sha256

ISSUE_CLOSED = "会员购买开放后才能发放"
REDEEM_CLOSED = "会员购买开放后才能兑换代金券"

SCHEMA = """
CREATE TABLE IF NOT EXISTS vouchers(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, face_cents INTEGER NOT NULL, min_cents INTEGER NOT NULL DEFAULT 0,
  roles TEXT NOT NULL DEFAULT '', min_days INTEGER NOT NULL DEFAULT 0, valid_days INTEGER, valid_until REAL, issue_until REAL,
  per_user INTEGER NOT NULL DEFAULT 1, total INTEGER, issued INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'active',
  auto_register INTEGER NOT NULL DEFAULT 0, auto_since REAL, note TEXT, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS user_vouchers(
  id INTEGER PRIMARY KEY AUTOINCREMENT, voucher_id INTEGER NOT NULL, user_id INTEGER NOT NULL, source TEXT NOT NULL,
  issue_key TEXT, status TEXT NOT NULL DEFAULT 'unused', order_id INTEGER, issued_at REAL NOT NULL, expires_at REAL,
  used_at REAL, actor TEXT);
CREATE INDEX IF NOT EXISTS ix_user_vouchers_user ON user_vouchers(user_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS ux_user_vouchers_key ON user_vouchers(voucher_id, user_id, issue_key) WHERE issue_key IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_user_vouchers_order ON user_vouchers(order_id) WHERE order_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS voucher_codes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, voucher_id INTEGER NOT NULL, code_hash TEXT UNIQUE NOT NULL, code_hint TEXT NOT NULL,
  max_uses INTEGER NOT NULL DEFAULT 1, used_count INTEGER NOT NULL DEFAULT 0, expires_at REAL, status TEXT NOT NULL DEFAULT 'active',
  created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS voucher_email_claims(
  voucher_id INTEGER NOT NULL, email_hash TEXT NOT NULL, claimed_at REAL NOT NULL, PRIMARY KEY(voucher_id, email_hash));
CREATE TABLE IF NOT EXISTS voucher_code_uses(
  code_id INTEGER NOT NULL, user_id INTEGER NOT NULL, at REAL NOT NULL, PRIMARY KEY(code_id, user_id));
"""

FIELDS = ("name", "face_cents", "min_cents", "roles", "min_days", "valid_days", "valid_until", "issue_until", "per_user",
          "total", "status", "auto_register", "note")


class VoucherUnavailable(Exception):
    """订单上的券此刻不能用（已被别的订单用掉、已过期或已作废）。"""


def normalize_email(email: str) -> str:
    """转小写、去掉本地部分 + 之后的内容；gmail 再去掉本地部分的点。"""
    local, _, domain = (email or "").strip().lower().rpartition("@")
    local = local.split("+", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


class Vouchers:
    def __init__(self, access, clock=time.time, email_keep_days: int = 365):
        self.access = access
        self.store = access.store
        self.clock = clock
        self.email_keep_days = email_keep_days
        with self.store._lock:
            self.store._conn.executescript(SCHEMA)
            cols = {r[1] for r in self.store._conn.execute("PRAGMA table_info(user_vouchers)")}
            if "void_on_release" not in cols:
                self.store._conn.execute("ALTER TABLE user_vouchers ADD COLUMN void_on_release INTEGER NOT NULL DEFAULT 0")

    def _require_open(self, msg: str = ISSUE_CLOSED) -> None:
        if not self.access.payment_enabled:
            raise AccessError(409, msg)

    def _email_hashes(self, email: str) -> List[str]:
        """规范化邮箱的 HMAC 摘要。第一个用当前密钥（写入时用）；其余用列表里的旧密钥（换密钥期间仍能认出）。"""
        norm = normalize_email(email).encode()
        return [hmac.new(("voucher-email:" + k).encode(), norm, hashlib.sha256).hexdigest() for k in self.access._secrets]

    # ------------------------------------------------------------------ 券种（后台）
    def _clean(self, data: Dict[str, Any]) -> Dict[str, Any]:
        name = (data.get("name") or "").strip()
        if not name or len(name) > 40:
            raise AccessError(422, "券名称 1–40 字")
        face = data.get("face_cents")
        if not isinstance(face, int) or isinstance(face, bool) or not (1 <= face <= 10_000_000):
            raise AccessError(422, "面额无效")
        out = {"name": name, "face_cents": face}
        for k, lo, hi in (("min_cents", 0, 100_000_000), ("min_days", 0, 3650), ("per_user", 1, 100)):
            v = data.get(k, 0 if k != "per_user" else 1)
            if not isinstance(v, int) or isinstance(v, bool) or not (lo <= v <= hi):
                raise AccessError(422, f"{k} 超出范围")
            out[k] = v
        for k, lo, hi in (("valid_days", 1, 3650), ("total", 1, 10_000_000)):
            v = data.get(k)
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not (lo <= v <= hi)):
                raise AccessError(422, f"{k} 超出范围")
            out[k] = v
        for k in ("valid_until", "issue_until"):
            v = data.get(k)
            if v is not None and not isinstance(v, (int, float)):
                raise AccessError(422, f"{k} 无效")
            out[k] = v
        if out["valid_days"] is None and out["valid_until"] is None:
            raise AccessError(422, "请设置有效期：领取后有效天数，或固定到期日")
        roles = [r.strip() for r in (data.get("roles") or "").split(",") if r.strip()]
        for r in roles:
            if r in ("admin", "public") or not self.store.q1("SELECT 1 FROM roles WHERE name=?", (r,)):
                raise AccessError(422, f"适用等级无效：{r}")
        out["roles"] = ",".join(roles)
        status = data.get("status", "active")
        if status not in ("active", "disabled"):
            raise AccessError(422, "状态无效")
        out["status"] = status
        out["auto_register"] = int(bool(data.get("auto_register")))
        out["note"] = (data.get("note") or "")[:200]
        return out

    def save(self, voucher_id: Optional[int], data: Dict[str, Any], actor: str) -> int:
        v = self._clean(data)
        now = self.clock()
        if voucher_id is None:
            voucher_id = self.store.x(
                "INSERT INTO vouchers(name,face_cents,min_cents,roles,min_days,valid_days,valid_until,issue_until,per_user,total,"
                "status,auto_register,note,auto_since,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (*[v[k] for k in FIELDS], now if v["auto_register"] else None, now))
        else:
            old = self.store.q1("SELECT * FROM vouchers WHERE id=?", (voucher_id,))
            if not old:
                raise AccessError(404, "券种不存在")
            # 打开「注册后自动发放」的那一刻起算：只发给之后注册的账号
            since = old["auto_since"] if (old["auto_register"] and v["auto_register"]) else (now if v["auto_register"] else None)
            self.store.x("UPDATE vouchers SET " + ",".join(f"{k}=?" for k in FIELDS) + ", auto_since=? WHERE id=?",
                         (*[v[k] for k in FIELDS], since, voucher_id))
        self.store.audit(actor, "voucher_save", str(voucher_id), {k: v[k] for k in FIELDS})
        return voucher_id

    def auto_warning(self, voucher_id: int) -> Optional[str]:
        """注册自动发、且面额不低于最便宜的上架套餐：提醒（不拦截）。"""
        v = self._type(voucher_id)
        p = self.store.q1("SELECT name, price_cents FROM plans WHERE listed=1 AND test_only=0 ORDER BY price_cents LIMIT 1")
        if v["auto_register"] and v["status"] == "active" and p and v["face_cents"] >= p["price_cents"]:
            return f"注意：这张券注册后自动发，面额不低于「{p['name']}」的价格，新用户可以零元开通这个套餐。"
        return None

    def list_types(self) -> List[Dict[str, Any]]:
        rows = self.store.q("SELECT v.*, (SELECT COUNT(*) FROM user_vouchers u WHERE u.voucher_id=v.id AND u.status='used') used "
                            "FROM vouchers v ORDER BY id DESC")
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ 发放
    def _issue_in_tx(self, c, v, user_id: int, source: str, issue_key: Optional[str], actor: str, now: float) -> bool:
        """发一张。超过每人限领、总量、发放截止，或同一 issue_key 已发过，返回 False（不报错，批量时逐个跳过）。"""
        if v["status"] != "active" or (v["issue_until"] and now > v["issue_until"]):
            return False
        if v["total"] is not None and c.execute("SELECT issued FROM vouchers WHERE id=?", (v["id"],)).fetchone()[0] >= v["total"]:
            return False
        n = c.execute("SELECT COUNT(*) FROM user_vouchers WHERE voucher_id=? AND user_id=? AND status<>'void'",
                      (v["id"], user_id)).fetchone()[0]
        if n >= v["per_user"]:
            return False
        expires = now + v["valid_days"] * 86400 if v["valid_days"] else None
        if v["valid_until"]:
            expires = min(expires, v["valid_until"]) if expires else v["valid_until"]
        cur = c.execute("INSERT OR IGNORE INTO user_vouchers(voucher_id,user_id,source,issue_key,issued_at,expires_at,actor)"
                        " VALUES(?,?,?,?,?,?,?)", (v["id"], user_id, source, issue_key, now, expires, actor))
        if cur.rowcount != 1:
            return False
        c.execute("UPDATE vouchers SET issued=issued+1 WHERE id=?", (v["id"],))
        return True

    def _type(self, voucher_id: int):
        v = self.store.q1("SELECT * FROM vouchers WHERE id=?", (voucher_id,))
        if not v:
            raise AccessError(404, "券种不存在")
        return v

    def issue_to(self, voucher_id: int, usernames: List[str], actor: str) -> Dict[str, Any]:
        """后台发给指定用户（用户名列表）。"""
        v = self._type(voucher_id)
        self._require_open()
        now = self.clock()
        names = [u.strip().lower() for u in usernames if u.strip()][:500]
        done, skipped = [], []
        with self.store.tx() as c:
            for name in names:
                u = c.execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
                if not u or u["deleted_at"] or u["disabled"] or not self._issue_in_tx(c, v, u["id"], "admin", None, actor, now):
                    skipped.append(name)
                else:
                    done.append(name)
        self.store.audit(actor, "voucher_issue", str(voucher_id), {"issued": len(done), "skipped": skipped[:50]})
        return {"issued": len(done), "skipped": skipped}

    def issue_all(self, voucher_id: int, actor: str) -> Dict[str, Any]:
        """发给全部已注册账号（不含管理员、已注销、已停用），每人一张，重复执行只补发没发到的。"""
        v = self._type(voucher_id)
        self._require_open()
        now = self.clock()
        issued = have = 0
        stopped = None
        with self.store.tx() as c:
            users = c.execute("SELECT id, base_role FROM users WHERE deleted_at IS NULL AND disabled=0 ORDER BY id").fetchall()
            targets = [u["id"] for u in users if u["base_role"] != "admin"]
            if v["status"] != "active":
                stopped = "disabled"
            elif v["issue_until"] and now > v["issue_until"]:
                stopped = "issue_until"
            for uid in targets if stopped is None else []:
                if v["total"] is not None and c.execute("SELECT issued FROM vouchers WHERE id=?", (v["id"],)).fetchone()[0] >= v["total"]:
                    stopped = "total"
                    break
                if self._issue_in_tx(c, v, uid, "batch", "batch", actor, now):
                    issued += 1
                else:
                    have += 1          # 已经有了（批量发过，或别的来源已到每人限领）
        total = self.store.q1("SELECT COUNT(*) c FROM user_vouchers WHERE voucher_id=? AND issue_key='batch'", (voucher_id,))["c"]
        out = {"issued": issued, "skipped_have": have, "skipped_admin": len(users) - len(targets),
               "not_reached": len(targets) - issued - have, "stopped": stopped, "batch_total": total}
        self.store.audit(actor, "voucher_issue_all", str(voucher_id), out)
        return out

    def issue_register(self, user_id: int) -> int:
        """账号验证了邮箱（注册时，或之后绑定邮箱）：发所有打开了「注册后自动发放」的券种。
        只发给在打开这个开关之后注册的账号；每人每个券种一张。付费开关关着时不发（ZS-149）。"""
        if not self.access.payment_enabled:
            return 0
        now = self.clock()
        n = 0
        with self.store.tx() as c:
            c.execute("DELETE FROM voucher_email_claims WHERE claimed_at<?", (now - self.email_keep_days * 86400,))
            u = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
            if not u or u["deleted_at"] or u["disabled"] or not u["email"] or u["base_role"] == "admin":
                return 0
            hashes = self._email_hashes(u["email"])
            marks = ",".join("?" * len(hashes))
            for v in c.execute("SELECT * FROM vouchers WHERE auto_register=1 AND status='active'").fetchall():
                if not (v["auto_since"] and u["created_at"] >= v["auto_since"]):
                    continue
                # 同一个邮箱（规范化后）每个券种只发一次，账号注销后再注册也不再发
                if c.execute(f"SELECT 1 FROM voucher_email_claims WHERE voucher_id=? AND email_hash IN ({marks})",
                             (v["id"], *hashes)).fetchone():
                    continue
                if self._issue_in_tx(c, v, user_id, "register", "register", "system", now):
                    c.execute("INSERT INTO voucher_email_claims(voucher_id,email_hash,claimed_at) VALUES(?,?,?)",
                              (v["id"], hashes[0], now))
                    n += 1
        if n:
            self.store.audit("system", "voucher_issue_register", str(user_id), {"count": n})
        return n

    def void_unused(self, voucher_id: int, actor: str) -> int:
        """回滚用：作废这个券种所有还没用的券。锁在待支付（或挂起）订单上的打上「释放后作废」：
        订单关掉或全额退款时直接作废，不回到未使用；订单照常付款开通则记为已用。返回作废加标记的张数。"""
        self._type(voucher_id)
        with self.store.tx() as c:
            n = c.execute("UPDATE user_vouchers SET status='void' WHERE voucher_id=? AND status='unused'", (voucher_id,)).rowcount
            m = c.execute("UPDATE user_vouchers SET void_on_release=1 WHERE voucher_id=? AND status='locked'", (voucher_id,)).rowcount
        self.store.audit(actor, "voucher_void_unused", str(voucher_id), {"count": n, "locked_marked": m})
        return n + m

    # ------------------------------------------------------------------ 兑换码
    def create_codes(self, voucher_id: int, count: int, max_uses: int, expires_at: Optional[float], actor: str) -> List[str]:
        self._type(voucher_id)
        self._require_open()
        if not (1 <= count <= 200 and 1 <= max_uses <= 10000):
            raise AccessError(422, "数量/次数超出范围")
        codes = []
        for _ in range(count):
            code = security.new_invite_code()
            self.store.x("INSERT INTO voucher_codes(voucher_id,code_hash,code_hint,max_uses,expires_at,created_at) VALUES(?,?,?,?,?,?)",
                         (voucher_id, sha256(security.normalize_code(code)), code[-4:], max_uses, expires_at, self.clock()))
            codes.append(code)
        self.store.audit(actor, "voucher_code_create", str(voucher_id), {"count": count, "max_uses": max_uses})
        return codes

    def redeem_code(self, user_id: int, code: str, ip: str) -> Dict[str, Any]:
        self._require_open(REDEEM_CLOSED)          # 先于限流计数：开关关着时的尝试不算失败次数
        self.access._redeem_guard(user_id, ip)
        now = self.clock()

        def fail(msg: str):
            for key in (f"u:{user_id}", f"ip:{ip}"):
                self.store.x("INSERT INTO redeem_attempts(key,at,ok) VALUES(?,?,0)", (key, now))
            raise AccessError(422, msg)

        if not security.code_checksum_ok(code):
            fail("兑换码无效")
        got = None
        with self.store.tx() as c:
            row = c.execute("SELECT * FROM voucher_codes WHERE code_hash=?", (sha256(security.normalize_code(code)),)).fetchone()
            ok = bool(row) and row["status"] == "active" and not (row["expires_at"] and row["expires_at"] <= now) \
                and row["used_count"] < row["max_uses"]
            if ok and c.execute("SELECT 1 FROM voucher_code_uses WHERE code_id=? AND user_id=?", (row["id"], user_id)).fetchone():
                raise AccessError(409, "这个兑换码你已经用过了")
            if ok:
                v = c.execute("SELECT * FROM vouchers WHERE id=?", (row["voucher_id"],)).fetchone()
                if self._issue_in_tx(c, v, user_id, "code", f"code#{row['id']}", str(user_id), now):
                    c.execute("UPDATE voucher_codes SET used_count=used_count+1 WHERE id=?", (row["id"],))
                    c.execute("INSERT INTO voucher_code_uses(code_id,user_id,at) VALUES(?,?,?)", (row["id"], user_id, now))
                    c.execute("INSERT INTO redeem_attempts(key,at,ok) VALUES(?,?,1)", (f"u:{user_id}", now))
                    got = v
                else:
                    raise AccessError(409, "这张券你已领过，或已经发完")
        if got is None:
            fail("兑换码无效、已过期或已用完")
        self.store.audit(str(user_id), "voucher_redeem", str(got["id"]), ip=ip)
        return {"name": got["name"], "face_cents": got["face_cents"]}

    # ------------------------------------------------------------------ 用户侧
    def usable(self, user_id: int, plan, now: Optional[float] = None, c=None) -> List[Dict[str, Any]]:
        """这个账号能用在这个套餐上的券（未使用、没过期、券种有效、等级和天数和最低消费都满足），面额从大到小。"""
        now = now or self.clock()
        q = (lambda sql, a: c.execute(sql, a).fetchall()) if c is not None else self.store.q
        out = []
        for r in q("SELECT u.*, v.name, v.face_cents, v.min_cents, v.roles, v.min_days, v.status vstatus FROM user_vouchers u "
                   "JOIN vouchers v ON v.id=u.voucher_id WHERE u.user_id=? AND u.status='unused'", (user_id,)):
            if r["vstatus"] != "active" or (r["expires_at"] and r["expires_at"] <= now):
                continue
            roles = [x for x in (r["roles"] or "").split(",") if x]
            if roles and plan["role"] not in roles:
                continue
            if plan["duration_days"] < r["min_days"] or plan["price_cents"] < r["min_cents"]:
                continue
            out.append({"id": r["id"], "name": r["name"], "face_cents": r["face_cents"], "expires_at": r["expires_at"]})
        return sorted(out, key=lambda x: (-x["face_cents"], x["expires_at"] or 1e18))

    def mine(self, user_id: int) -> List[Dict[str, Any]]:
        now = self.clock()
        rows = self.store.q("SELECT u.*, v.name, v.face_cents, v.min_cents, v.roles, v.min_days FROM user_vouchers u "
                            "JOIN vouchers v ON v.id=u.voucher_id WHERE u.user_id=? AND u.status<>'void' ORDER BY u.id DESC LIMIT 100",
                            (user_id,))
        out = []
        for r in rows:
            st = r["status"]
            if st == "unused" and r["expires_at"] and r["expires_at"] <= now:
                st = "expired"
            out.append({"id": r["id"], "name": r["name"], "face_cents": r["face_cents"], "min_cents": r["min_cents"],
                        "roles": r["roles"], "min_days": r["min_days"], "status": st, "expires_at": r["expires_at"]})
        return out

    # ------------------------------------------------------------------ 订单（由 OrderService 在它的事务里调用）
    def lock_in_tx(self, c, uv_id: int, user_id: int, order_id: int, plan, now: float) -> int:
        """下单时把券锁到这张订单上；返回面额。不能用就 409。"""
        ok = {x["id"]: x for x in self.usable(user_id, plan, now, c)}
        if uv_id not in ok:
            raise AccessError(409, "这张券现在不能用在这个套餐上（已用、已过期或不满足条件）")
        hit = c.execute("UPDATE user_vouchers SET status='locked', order_id=? WHERE id=? AND user_id=? AND status='unused'",
                        (order_id, uv_id, user_id)).rowcount
        if hit != 1:
            raise AccessError(409, "这张券已被另一张订单占用")
        return ok[uv_id]["face_cents"]

    def release_in_tx(self, c, order_id: int) -> None:
        """关单（或订单从未开通就全额退款）：券回到未使用；作废时打过「释放后作废」的直接作废。"""
        c.execute("UPDATE user_vouchers SET status=CASE WHEN void_on_release=1 THEN 'void' ELSE 'unused' END, order_id=NULL "
                  "WHERE order_id=? AND status='locked'", (order_id,))

    def use_in_tx(self, c, o, now: float) -> None:
        """订单开通时把券记为已用。关单后迟到的付款：券已回到未使用的，要它此刻仍可用才重新占用；否则 VoucherUnavailable。"""
        if not o["user_voucher_id"]:
            return
        uv = c.execute("SELECT u.*, v.status vstatus FROM user_vouchers u JOIN vouchers v ON v.id=u.voucher_id WHERE u.id=?",
                       (o["user_voucher_id"],)).fetchone()
        if uv is None or uv["user_id"] != o["user_id"]:
            raise VoucherUnavailable()
        if uv["status"] == "locked" and uv["order_id"] == o["id"]:
            pass
        elif uv["status"] == "unused" and uv["order_id"] is None and uv["vstatus"] == "active" \
                and not (uv["expires_at"] and uv["expires_at"] <= now):
            pass
        else:
            raise VoucherUnavailable()
        try:
            hit = c.execute("UPDATE user_vouchers SET status='used', order_id=?, used_at=? WHERE id=? AND status IN ('locked','unused')",
                            (o["id"], now, uv["id"])).rowcount
        except Exception:
            raise VoucherUnavailable()
        if hit != 1:
            raise VoucherUnavailable()
