"""ZS-140 第 3、4 项验证：注销账号（自助、小程序、管理员）、邮箱绑定与更换、邮箱找回密码。

openspec: add-account-deletion-and-email-recovery-v1
运行：backend/.venv/bin/python scripts/sandbox/2026-12-01_verify_zs140_lifecycle.py
临时 SQLite + 夹具数据 + 假发信器（不发真实邮件、不连线上）。
"""
import importlib.util
import os
import re
import secrets
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite)
Client, PW = suite.Client, suite.PW

RESULTS = []
OUTBOX = []  # (to, subject, body)
DB = {}


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:200]))


class FakeMailer:
    def __init__(self, *a, **kw):
        pass

    def send(self, to, subject, body):
        OUTBOX.append((to, subject, body))


def make_app(smtp=True, **env):
    for k in [k for k in os.environ if k.startswith("INSIGHT_")]:
        del os.environ[k]
    tmp = tempfile.mkdtemp()
    DB["path"] = f"{tmp}/t.sqlite3"
    os.environ.update({"INSIGHT_DATA_MODE": "fixture", "INSIGHT_ENV": "development", "INSIGHT_DB_PATH": DB["path"],
                       "INSIGHT_JWT_SECRET": secrets.token_urlsafe(48), "INSIGHT_BOOTSTRAP_ADMIN_USER": "root",
                       "INSIGHT_BOOTSTRAP_ADMIN_PASSWORD": "Init-Passw0rd-1", "INSIGHT_MP_MOCK_LOGIN": "1", "INSIGHT_MP_LOGIN_ENABLED": "1", **env})
    if smtp:
        os.environ.update({"INSIGHT_SMTP_HOST": "smtp.invalid", "INSIGHT_SMTP_USER": "u", "INSIGHT_SMTP_PASSWORD": "p",
                           "INSIGHT_MAIL_FROM": "noreply@invalid"})
    for m in [m for m in sys.modules if m.startswith("insight_api")]:
        del sys.modules[m]
    import insight_api.access.mailer as mailer
    mailer.SmtpMailer = FakeMailer
    from insight_api.main import create_app
    OUTBOX.clear()
    return create_app()


def db():
    c = sqlite3.connect(DB["path"])
    c.row_factory = sqlite3.Row
    return c


def last_code(to):
    for addr, _, body in reversed(OUTBOX):
        if addr == to:
            return re.search(r"\d{6}", body).group(0)
    return None


def admin(tc):
    adm = Client(tc)
    adm.login("root", "Init-Passw0rd-1")
    adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
    adm.login("root", "Admin-Passw0rd-2")
    return adm


def user(tc, name, email=None):
    tc.post("/api/v1/auth/register", json={"username": name, "password": PW, "accept_terms": True})
    c = Client(tc)
    c.login(name, PW)
    if email:
        c.post("/api/v1/account/email/code", json={"email": email})
        c.post("/api/v1/account/email", json={"email": email, "code": last_code(email), "password": PW})
    return c


def uid(name):
    return db().execute("SELECT id FROM users WHERE username=?", (name,)).fetchone()["id"]


def verify_email(TestClient):
    with TestClient(make_app(), base_url="http://testserver") as tc:
        a = user(tc, "alice")
        me = a.get("/api/v1/auth/me", signed=False).json()
        check("me：未绑定时 email 为空、可发信", me["email"] is None and me["email_bound"] is False and me["mail_available"] is True, me)
        check("发绑定码：不带签名被拒绝", a.post("/api/v1/account/email/code", json={"email": "x@a.com"}, signed=False).status_code == 401)
        check("发绑定码：格式错误 422", a.post("/api/v1/account/email/code", json={"email": "bad"}).status_code == 422)
        r = a.post("/api/v1/account/email/code", json={"email": "Alice@Example.com"})
        check("发绑定码：成功并发到新邮箱（小写化）", r.status_code == 200 and OUTBOX[-1][0] == "alice@example.com", r.text)
        check("同一邮箱 60 秒内再发被限", a.post("/api/v1/account/email/code", json={"email": "alice@example.com"}).status_code == 429)
        code = last_code("alice@example.com")
        r = a.post("/api/v1/account/email", json={"email": "alice@example.com", "code": code, "password": "wrong-Passw0rd"})
        check("绑定：密码错误 401，验证码不被消耗", r.status_code == 401
              and db().execute("SELECT 1 FROM email_codes WHERE email='alice@example.com'").fetchone(), r.text)
        r = a.post("/api/v1/account/email", json={"email": "alice@example.com", "code": "000000" if code != "000000" else "111111", "password": PW})
        check("绑定：验证码错误 422", r.status_code == 422, r.text)
        r = a.post("/api/v1/account/email", json={"email": "alice@example.com", "code": code, "password": PW})
        check("绑定：成功", r.status_code == 200 and r.json()["email"] == "al***@example.com", r.text)
        me = a.get("/api/v1/auth/me", signed=False).json()
        check("me：显示打码邮箱", me["email"] == "al***@example.com" and me["email_bound"], me)
        check("同一邮箱再绑 422", a.post("/api/v1/account/email/code", json={"email": "alice@example.com"}).status_code == 422)

        b = user(tc, "bob")
        check("别人的邮箱不能绑（409）", b.post("/api/v1/account/email/code", json={"email": "alice@example.com"}).status_code == 409)
        b.post("/api/v1/account/email/code", json={"email": "bob@example.com"})
        reg_code = last_code("bob@example.com")
        # 注册用途的验证码不能拿来绑定：直接写一条 register 用途的码
        import hashlib
        c = db()
        c.execute("UPDATE email_codes SET code_hash=? WHERE email='bob@example.com'",
                  (hashlib.sha256(f"register|bob@example.com|{reg_code}".encode()).hexdigest(),))
        c.commit()
        r = b.post("/api/v1/account/email", json={"email": "bob@example.com", "code": reg_code, "password": PW})
        check("验证码按用途隔离：注册码不能用于绑定", r.status_code == 422, r.text)

        db().execute("UPDATE email_codes SET sent_at=0").connection.commit()
        a.post("/api/v1/account/email/code", json={"email": "alice2@example.com"})
        n = len(OUTBOX)
        r = a.post("/api/v1/account/email", json={"email": "alice2@example.com", "code": last_code("alice2@example.com"), "password": PW})
        check("更换邮箱：成功", r.status_code == 200, r.text)
        check("更换邮箱：通知旧邮箱，且不含新邮箱全文", len(OUTBOX) == n + 1 and OUTBOX[-1][0] == "alice@example.com"
              and "alice2@example.com" not in OUTBOX[-1][2], OUTBOX[-1:])
        audit = db().execute("SELECT detail FROM audit_log WHERE action='email_bind'").fetchall()
        check("审计不记录邮箱", audit and all("@" not in r["detail"] for r in audit), [r["detail"] for r in audit])

        # ---- 找回密码 ----
        anon = Client(tc)
        n = len(OUTBOX)
        r1 = anon.post("/api/v1/auth/password/forgot", json={"email": "alice2@example.com"})
        r2 = anon.post("/api/v1/auth/password/forgot", json={"email": "nobody@example.com"})
        check("找回：已绑定和未绑定的响应完全一样", r1.status_code == r2.status_code == 200 and r1.json() == r2.json(), (r1.text, r2.text))
        check("找回：只给已绑定邮箱发信", len(OUTBOX) == n + 1 and OUTBOX[-1][0] == "alice2@example.com")
        r3 = anon.post("/api/v1/auth/password/forgot", json={"email": "alice2@example.com"})
        check("找回：60 秒内重复请求也返回同样结果（不暴露）", r3.status_code == 200 and r3.json() == r1.json() and len(OUTBOX) == n + 1)
        code = last_code("alice2@example.com")
        check("找回：别的来源被拒绝", tc.post("/api/v1/auth/password/forgot", json={"email": "alice2@example.com"},
                                              headers={"Origin": "https://evil.example"}).status_code == 403)
        r = anon.post("/api/v1/auth/password/reset", json={"email": "alice2@example.com", "code": code, "new_password": "short"})
        check("重置：弱密码 422 且不消耗验证码", r.status_code == 422
              and db().execute("SELECT 1 FROM email_codes WHERE email='alice2@example.com'").fetchone(), r.text)
        other = Client(tc); other.login("alice", PW)
        for _ in range(3):
            tc.post("/api/v1/auth/login", json={"username": "alice", "password": "wrong-Passw0rd"})
        r = anon.post("/api/v1/auth/password/reset", json={"email": "alice2@example.com", "code": code, "new_password": "New-Passw0rd-9"})
        check("重置：成功", r.status_code == 200, r.text)
        check("重置后旧会话失效", other.get("/api/v1/auth/me", signed=False).status_code == 401)
        check("重置后旧密码登不上", tc.post("/api/v1/auth/login", json={"username": "alice", "password": PW}).status_code == 401)
        check("重置后新密码能登录", Client(tc).login("alice", "New-Passw0rd-9").status_code == 200)
        check("验证码用过即失效", anon.post("/api/v1/auth/password/reset", json={
            "email": "alice2@example.com", "code": code, "new_password": "New-Passw0rd-10"}).status_code == 422)

        # ---- 停用账号不能靠找回绕过 ----
        adm = admin(tc)
        c = user(tc, "carl", "carl@example.com")
        db().execute("UPDATE email_codes SET sent_at=0").connection.commit()
        anon.post("/api/v1/auth/password/forgot", json={"email": "carl@example.com"})
        code = last_code("carl@example.com")
        adm.patch(f"/api/v1/admin/users/{uid('carl')}", json={"disabled": True})
        r = anon.post("/api/v1/auth/password/reset", json={"email": "carl@example.com", "code": code, "new_password": "New-Passw0rd-9"})
        check("停用账号：重置密码不改变停用状态", db().execute("SELECT disabled FROM users WHERE username='carl'").fetchone()[0] == 1, r.text)
        check("停用账号：重置后仍然登不上", tc.post("/api/v1/auth/login", json={"username": "carl", "password": "New-Passw0rd-9"}).status_code == 401)
        n = len(OUTBOX)
        db().execute("UPDATE email_codes SET sent_at=0").connection.commit()
        anon.post("/api/v1/auth/password/forgot", json={"email": "carl@example.com"})
        check("停用账号：找回不发信", len(OUTBOX) == n)

    with TestClient(make_app(smtp=False), base_url="http://testserver") as tc:
        a = user(tc, "dora")
        check("没配 SMTP：me.mail_available 为假", a.get("/api/v1/auth/me", signed=False).json()["mail_available"] is False)
        check("没配 SMTP：找回接口 404", tc.post("/api/v1/auth/password/forgot", json={"email": "d@example.com"}).status_code == 404)
        check("没配 SMTP：绑定接口 404", a.post("/api/v1/account/email/code", json={"email": "d@example.com"}).status_code == 404)

    with TestClient(make_app(INSIGHT_EMAIL_VERIFY="1"), base_url="http://testserver") as tc:
        tc.post("/api/v1/auth/register/code", json={"email": "new@example.com"})
        r = tc.post("/api/v1/auth/register", json={"username": "newbie", "password": PW, "accept_terms": True,
                                                   "email": "new@example.com", "email_code": last_code("new@example.com")})
        check("注册邮箱验证照常可用", r.status_code == 200, r.text)
        n = len(OUTBOX)
        tc.post("/api/v1/auth/password/forgot", json={"email": "new@example.com"})
        check("注册绑定的邮箱可以找回", len(OUTBOX) == n + 1)


def verify_delete(TestClient):
    with TestClient(make_app(INSIGHT_MCP_ENABLED="1", INSIGHT_MCP_USERS="erin"), base_url="http://testserver") as tc:
        adm = admin(tc)
        e = user(tc, "erin", "erin@example.com")
        eid = uid("erin")
        other = Client(tc); other.login("erin", PW)
        e.post("/api/v1/account/mcp-tokens", json={"name": "t", "expires_days": 30})
        code = adm.post("/api/v1/admin/invites", json={"role": "vip", "duration_days": 30}).json()["codes"][0]
        e.post("/api/v1/invite/redeem", json={"code": code})
        adm.post(f"/api/v1/admin/users/{eid}/grant", json={"role": "svip", "days": 10})
        e.get("/api/v1/overview")  # 生成匿名编号
        tc.post("/api/v1/auth/login", json={"username": "erin", "password": "wrong-Passw0rd"})
        c = db()
        c.execute("INSERT INTO end_user_refs(user_id,ref,created_at) VALUES(?,?,0) ON CONFLICT DO NOTHING", (eid, "ref-erin"))
        c.commit()

        r = e.post("/api/v1/account/delete", json={"confirm": "注销", "password": PW}, signed=False)
        check("注销：不带签名被拒绝", r.status_code == 401, r.text)
        r = e.post("/api/v1/account/delete", json={"confirm": "删除", "password": PW})
        check("注销：确认词不对 422", r.status_code == 422, r.text)
        r = e.post("/api/v1/account/delete", json={"confirm": "注销", "password": "wrong-Passw0rd"})
        check("注销：密码错误 401，账号仍在", r.status_code == 401 and uid("erin") == eid, r.text)
        r = e.post("/api/v1/account/delete", json={"confirm": "注销", "password": PW})
        check("注销：成功", r.status_code == 200, r.text)

        row = db().execute("SELECT * FROM users WHERE id=?", (eid,)).fetchone()
        check("墓碑：用户名 deleted#id、邮箱和微信清空、停用、会员清空、有注销时间",
              row["username"] == f"deleted#{eid}" and row["email"] is None and row["wechat_openid"] is None
              and row["disabled"] == 1 and row["member_role"] is None and row["deleted_at"], dict(row))
        check("另一设备会话失效", other.get("/api/v1/auth/me", signed=False).status_code == 401)
        cnt = lambda sql, *a: db().execute(sql, a).fetchone()[0]
        check("刷新令牌全部删除", cnt("SELECT COUNT(*) FROM refresh_tokens WHERE user_id=?", eid) == 0)
        check("MCP 令牌全部删除", cnt("SELECT COUNT(*) FROM mcp_tokens WHERE user_id=?", eid) == 0)
        check("匿名编号对应关系删除", cnt("SELECT COUNT(*) FROM end_user_refs WHERE user_id=?", eid) == 0)
        check("登录失败记录删除", cnt("SELECT COUNT(*) FROM login_attempts WHERE key LIKE 'erin|%'") == 0)
        check("开通记录保留（邀请码 + 后台开通）", cnt("SELECT COUNT(*) FROM membership_grants WHERE user_id=?", eid) == 2)
        check("兑换记录保留但 IP 清空", cnt("SELECT COUNT(*) FROM redemptions WHERE user_id=? AND ip IS NULL", eid) == 1
              and cnt("SELECT COUNT(*) FROM redemptions WHERE user_id=?", eid) == 1)
        leaks = cnt("SELECT COUNT(*) FROM audit_log WHERE actor IN ('erin','erin@example.com') OR target IN ('erin','erin@example.com') "
                    "OR (actor=? AND action IN ('invite_redeem','refresh_reuse_detected'))", str(eid))
        check("审计里不再出现原用户名、邮箱", leaks == 0, leaks)
        check("墓碑名下的审计记录不留 IP", cnt("SELECT COUNT(*) FROM audit_log WHERE (actor=? OR target=?) AND ip IS NOT NULL",
                                               f"deleted#{eid}", f"deleted#{eid}") == 0)
        check("审计有 account_delete（本人）", cnt("SELECT COUNT(*) FROM audit_log WHERE action='account_delete' AND target=? "
                                                   "AND detail LIKE '%self%'", f"deleted#{eid}") == 1)
        check("别人的数字 target（套餐/邀请码编号）不受影响",
              cnt("SELECT COUNT(*) FROM audit_log WHERE target=?", f"deleted#{eid}") >= 1)
        check("原用户名登不上（之后的失败记录属于注销后的新尝试）", tc.post("/api/v1/auth/login", json={"username": "erin", "password": PW}).status_code == 401)
        grants = adm.get("/api/v1/admin/grants").json()
        check("后台开通记录仍可见、合计不变", grants["count"] == 2 and all(g["username"] == f"deleted#{eid}" for g in grants["items"]), grants)
        check("后台用户列表隐藏已注销账号", all(u["id"] != eid for u in adm.get("/api/v1/admin/users").json()["items"]))
        r = tc.post("/api/v1/auth/register", json={"username": "erin", "password": PW, "accept_terms": True})
        check("原用户名可以重新注册", r.status_code == 200, r.text)
        n = Client(tc); n.login("erin", PW)
        n.post("/api/v1/account/email/code", json={"email": "erin@example.com"})
        r = n.post("/api/v1/account/email", json={"email": "erin@example.com", "code": last_code("erin@example.com"), "password": PW})
        check("原邮箱可以重新绑定", r.status_code == 200, r.text)
        check("新账号拿不到旧账号的会员", n.get("/api/v1/auth/me", signed=False).json()["role"] == "free")

        # ---- 管理员 ----
        root_id = uid("root")
        r = adm.post("/api/v1/account/delete", json={"confirm": "注销", "password": "Admin-Passw0rd-2"})
        check("管理员不能自助注销（409）", r.status_code == 409 and "管理员" in r.json()["detail"], r.text)
        f = user(tc, "fred")
        fid = uid("fred")
        rq = lambda i, body: tc.request("DELETE", f"/api/v1/admin/users/{i}", json=body, headers=adm.sign_headers("DELETE", f"/api/v1/admin/users/{i}"))
        check("管理员删除：非管理员调用被拒绝", tc.request("DELETE", f"/api/v1/admin/users/{fid}", json={"confirm_username": "fred", "reason": "x"},
                                                           headers=f.sign_headers("DELETE", f"/api/v1/admin/users/{fid}")).status_code == 403)
        check("管理员删除：用户名不一致 422", rq(fid, {"confirm_username": "fredd", "reason": "测试"}).status_code == 422)
        check("管理员删除：没填原因 422", rq(fid, {"confirm_username": "fred", "reason": " "}).status_code == 422)
        check("管理员删除：不能删自己", rq(root_id, {"confirm_username": "root", "reason": "x"}).status_code == 409)
        tc.post("/api/v1/auth/register", json={"username": "gina", "password": PW, "accept_terms": True})
        adm.patch(f"/api/v1/admin/users/{uid('gina')}", json={"base_role": "admin"})
        check("管理员删除：不能删管理员账号", rq(uid("gina"), {"confirm_username": "gina", "reason": "x"}).status_code == 409)
        r = rq(fid, {"confirm_username": "FRED", "reason": "用户来信要求删除"})
        check("管理员删除：成功（用户名不区分大小写）", r.status_code == 200, r.text)
        check("被删用户的会话失效", f.get("/api/v1/auth/me", signed=False).status_code == 401)
        check("审计记录删除原因和操作人", cnt("SELECT COUNT(*) FROM audit_log WHERE action='account_delete' AND actor='root' "
                                             "AND target=? AND detail LIKE '%用户来信要求删除%'", f"deleted#{fid}") == 1)
        check("已删除的用户再删 404", rq(fid, {"confirm_username": f"deleted#{fid}", "reason": "x"}).status_code == 404)

        # ---- 小程序 ----
        mp = tc.post("/api/v1/auth/wechat", json={"code": "mock:henry", "accept_terms": True}).json()
        m = Client(tc); m.token, m.sk = mp["access_token"], mp["sign_key"]
        mid = db().execute("SELECT id FROM users WHERE wechat_openid='mock-henry'").fetchone()["id"]
        r = m.post("/api/v1/account/delete", json={"confirm": "注销"})
        check("小程序注销：没有微信确认 422", r.status_code == 422, r.text)
        r = m.post("/api/v1/account/delete", json={"confirm": "注销", "wx_code": "mock:someone-else"})
        check("小程序注销：别的微信号 401", r.status_code == 401, r.text)
        r = m.post("/api/v1/account/delete", json={"confirm": "注销", "wx_code": "mock:henry"})
        check("小程序注销：同一微信号确认后成功", r.status_code == 200, r.text)
        check("小程序注销：微信绑定已清空", db().execute("SELECT wechat_openid FROM users WHERE id=?", (mid,)).fetchone()[0] is None)
        again = tc.post("/api/v1/auth/wechat", json={"code": "mock:henry", "accept_terms": True}).json()
        check("同一微信再次登录得到新的免费账号", again["user"]["role"] == "free"
              and db().execute("SELECT id FROM users WHERE wechat_openid='mock-henry'").fetchone()["id"] != mid)


def verify_sources():
    acc = (ROOT / "web/src/pages/Account.tsx").read_text(encoding="utf-8")
    check("网页账号页：邮箱面板与注销面板", "/api/v1/account/email" in acc and "/api/v1/account/delete" in acc)
    login = (ROOT / "web/src/pages/Login.tsx").read_text(encoding="utf-8")
    check("登录页：忘记密码入口", "/forgot-password" in login)
    check("找回页存在", (ROOT / "web/src/pages/ForgotPassword.tsx").exists())
    # ZS-145：小程序改为免登录的公开数据工具，「我的」页已删除。原来查「我的」页的注销、兑换、退出所有设备，
    # 改为断言小程序代码里没有任何登录、账号、注销、兑换、购买入口
    mp = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "miniprogram/src").rglob("*") if p.suffix in (".vue", ".js", ".json"))
    bad = [w for w in ("/api/v1/auth/", "/api/v1/account/", "/api/v1/invite", "/api/v1/orders", "购买", "会员", "注销", "兑换")
           if w in mp]
    check("小程序：没有「我的」页，没有登录、账号、注销、兑换、购买入口",
          not (ROOT / "miniprogram/src/pages/mine/index.vue").exists() and not bad, bad)
    users = (ROOT / "web/src/components/admin/UsersTab.tsx").read_text(encoding="utf-8")
    check("后台：删除用户", "confirm_username" in users and "'DELETE'" in users)


def main():
    from fastapi.testclient import TestClient
    verify_email(TestClient)
    verify_delete(TestClient)
    verify_sources()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
