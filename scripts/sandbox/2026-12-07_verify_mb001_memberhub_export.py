"""MB-001 会员总览导出接口（DreamoMemberHub docs/export-api.md 第 1–5 节）。

默认：临时 SQLite + 本地造的假账号，跑接口单元检查（入口 404、鉴权 503/401/429、打码、分页、墓碑不出现、
禁止字段不出现、30 天口径、试用标记、详情、最近登录时间写入和回填、只读连接、索引）。
--perf：另造一份生产规模的假数据（用户数、日志行数见 PERF_*），测单页、全量、详情的服务端耗时，不连生产。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-07_verify_mb001_memberhub_export.py [--perf]
"""
import hashlib
import importlib.util
import json
import os
import random
import re
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite)
make_app, Client, PW = suite.make_app, suite.Client, suite.PW
RESULTS = []
TOKEN, TOKEN2 = "mhx_" + "A" * 43, "mhx_" + "B" * 43
H1, H2 = hashlib.sha256(TOKEN.encode()).hexdigest(), hashlib.sha256(TOKEN2.encode()).hexdigest()
ENTRY = {"X-Insight-Entry": "memberhub-tailscale"}
BASE = "/api/v1/internal/memberhub/v1"
ROW_KEYS = {"product_user_id", "username", "email", "email_is_relay", "phone_last4", "status", "registered_at", "tier",
            "tier_label", "is_paid", "member_expires_at", "last_login_at", "last_active_at", "active_days_30",
            "usage_30d", "usage_unit", "extra"}
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
DAY = 86400


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


def hdr(token=TOKEN, **extra):
    return {**ENTRY, "Authorization": f"Bearer {token}", **extra}


def app_with(**env):
    os.environ.pop("MEMBERHUB_EXPORT_TOKEN_SHA256", None)
    if "token" in env:
        os.environ["MEMBERHUB_EXPORT_TOKEN_SHA256"] = env.pop("token")
    try:
        return make_app(**env)
    finally:
        os.environ.pop("MEMBERHUB_EXPORT_TOKEN_SHA256", None)


def all_pages(tc, limit):
    rows, cursor, pages = [], None, 0
    while True:
        q = f"?limit={limit}" + (f"&cursor={cursor}" if cursor else "")
        r = tc.get(f"{BASE}/members{q}", headers=hdr())
        assert r.status_code == 200, r.text
        body = r.json()
        rows += body["items"]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            return rows, pages


def verify_gate(TestClient):
    # 没配令牌
    with TestClient(app_with()) as tc:
        r = tc.get(f"{BASE}/members", headers=hdr())
        check("没配 MEMBERHUB_EXPORT_TOKEN_SHA256：503 export_off", r.status_code == 503 and r.json() == {"error": "export_off"}, r.text)
    for bad in ("abc", f"{H1},{H2},{H1}", H1.upper()[:-1] + "Z"):
        try:
            app_with(token=bad)
            check(f"令牌哈希格式不对启动就报错：{bad[:8]}…", False)
        except Exception as e:  # 每次 make_app 都重新导入模块，按类名认
            check(f"令牌哈希格式不对启动就报错（不打印值）：{bad[:8]}…", type(e).__name__ == "ConfigError" and bad not in str(e) and H1 not in str(e), e)

    with TestClient(app_with(token=f"{H1},{H2}")) as tc:
        # 入口：没有 Tailscale 入口标记、或带公网反代标记，一律 404，和不存在的路径一样
        for name, h in (("没有入口标记", {"Authorization": f"Bearer {TOKEN}"}),
                        ("入口标记值不对", {**hdr(), "X-Insight-Entry": "public"}),
                        ("带公网反代的 X-Forwarded-Proto", hdr(**{"X-Forwarded-Proto": "https"}))):
            r = tc.get(f"{BASE}/members", headers=h)
            check(f"入口：{name} → 404", r.status_code == 404 and r.json() == {"detail": "Not Found"}, r.text)
        r = tc.post(f"{BASE}/members", headers={"Authorization": f"Bearer {TOKEN}"})
        check("入口：公网 POST 也是 404（不暴露 405）", r.status_code == 404, r.status_code)
        r = tc.get("/api/v1/internal/whatever", headers={})
        check("入口：/api/v1/internal/ 下别的路径也是 404", r.status_code == 404, r.status_code)
        r = tc.post(f"{BASE}/members", headers=hdr())
        check("只接受 GET：POST → 405", r.status_code == 405, r.status_code)

        r = tc.get(f"{BASE}/members", headers=hdr())
        check("令牌对：200，Cache-Control: no-store", r.status_code == 200 and r.headers.get("cache-control") == "no-store", r.status_code)
        r = tc.get(f"{BASE}/members", headers=hdr(TOKEN2))
        check("第二个令牌（轮换）也能用", r.status_code == 200, r.status_code)
        bad = [tc.get(f"{BASE}/members", headers=h) for h in (hdr("mhx_wrong"), {**ENTRY}, hdr(""), {**ENTRY, "Authorization": TOKEN})]
        check("令牌不对、没带、空、没有 Bearer：401 unauthorized，带 no-store",
              all(r.status_code == 401 and r.json() == {"error": "unauthorized"} and r.headers.get("cache-control") == "no-store"
                  for r in bad), [r.status_code for r in bad])
        r = tc.get(f"{BASE}/members", headers=hdr("mhx_wrong5"))
        check("同一来源一分钟内第 5 次失败仍是 401", r.status_code == 401, r.status_code)
        r = tc.get(f"{BASE}/members", headers=hdr())
        check("失败满 5 次后同一来源 429（令牌对也不放）", r.status_code == 429 and r.json() == {"error": "rate_limited"}, r.text)
        r = tc.get(f"{BASE}/members/1/detail", headers=hdr())
        check("429 对详情接口同样生效", r.status_code == 429, r.status_code)


def seed(access, now):
    """本地假账号：普通、VIP 有效、VIP 过期、管理员、注销墓碑、禁用、微信。"""
    st = access.store
    ids = {}
    for name in ("alice", "bob", "carol", "dave", "erin", "frank"):
        ids[name] = access._create_user(name, PW, email=f"{name}@example.com" if name != "frank" else None)
    st.x("UPDATE users SET member_role='vip', member_expires_at=? WHERE id=?", (now + 20 * DAY, ids["bob"]))
    st.x("UPDATE users SET member_role='vip', member_expires_at=? WHERE id=?", (now - 3 * DAY, ids["carol"]))
    st.x("UPDATE users SET disabled=1 WHERE id=?", (ids["erin"],))
    return ids


def route(st, uid, at, n=1):
    for i in range(n):
        st.x("INSERT INTO upstream_route_log(at,request_id,user_id,end_user_ref,role_at_request,client,service_key,view,"
             "cache_hit,result) VALUES(?,?,?,?,?,?,?,?,?,?)", (at + i, f"rq{at}{i}", uid, "ref", "vip", "web", "svc",
                                                               "params:code=600519", 0, "ok"))


def verify_export(TestClient):
    from insight_api.memberhub_export import window_start, ip_prefix
    app = app_with(token=H1, INSIGHT_MP_LOGIN_ENABLED="1", INSIGHT_MP_MOCK_LOGIN="1",
                   INSIGHT_TRIAL_ROLE="svip", INSIGHT_TRIAL_UNTIL="2099-12-31")
    with TestClient(app) as tc:
        access = app.state.gate.access
        st = access.store
        now = time.time()
        ids = seed(access, now)
        # 登录：密码登录（大小写和注册时不同）、微信登录（模拟）；登录前 last_login_at 都是空的
        check("新账号 last_login_at 为空", st.q1("SELECT last_login_at FROM users WHERE id=?", (ids["alice"],))[0] is None)
        c = Client(tc)
        r = c.login("ALICE", PW)
        la = st.q1("SELECT last_login_at FROM users WHERE id=?", (ids["alice"],))[0]
        check("密码登录写 last_login_at", r.status_code == 200 and la and abs(la - time.time()) < 5, la)
        r = tc.post("/api/v1/auth/refresh")   # 网页端刷新令牌在 cookie 里
        check("刷新会话不改 last_login_at", r.status_code == 200 and
              st.q1("SELECT last_login_at FROM users WHERE id=?", (ids["alice"],))[0] == la)
        r = tc.post("/api/v1/auth/wechat", json={"code": "mock:wx1", "accept_terms": True})
        wx = st.q1("SELECT id, username, last_login_at FROM users WHERE wechat_openid='mock-wx1'")
        check("微信首次登录：写 last_login_at", r.status_code == 200 and wx["last_login_at"], r.text[:120])
        time.sleep(0.01)
        tc.post("/api/v1/auth/wechat", json={"code": "mock:wx1"})
        logins = st.q("SELECT detail FROM audit_log WHERE actor=? AND action='login'", (wx["username"],))
        check("微信登录每次都记一条 audit login（client=mp, method=wechat）",
              len(logins) == 2 and all(json.loads(x["detail"]) == {"client": "mp", "method": "wechat"} for x in logins), logins)
        # 注销一个账号（墓碑）
        access.admin_delete_user(ids["dave"], 1, "root", "dave", "测试", "127.0.0.1")
        # 30 天活动：bob 在窗口内 3 个北京时间自然日各有数据请求，窗口外一条；alice 有 MCP 调用
        ws = window_start(now)
        route(st, ids["bob"], ws + 60, 4)                     # 窗口第一天
        route(st, ids["bob"], ws + 10 * DAY + 60, 2)
        route(st, ids["bob"], now - 30, 1)                   # 今天
        route(st, ids["bob"], ws - 60, 5)                    # 窗口前一刻（前一天），不算
        st.x("INSERT INTO mcp_call_log(at,request_id,user_id,token_prefix,role_at_request,tool,params_hash,result) "
             "VALUES(?,?,?,?,?,?,?,?)", (now - 2 * DAY, "m1", ids["alice"], "mcp_ab", "svip", "t", "h" * 64, "ok"))
        # 后台改等级、开通会员（带金额）
        access.update_user(ids["carol"], "root", member_role="svip", member_expires_at=now - DAY)
        access.update_user(ids["carol"], "root", disabled=False)
        access.grant_membership(ids["frank"], "root", role="vip", days=30, amount_cents=9900, channel="offline",
                                note="线下转账 单号 PAY-123")
        # 详情用的登录记录：IPv4、IPv6、失败
        st.audit("bob", "login", ip="203.0.113.77", detail={"client": "web"})
        st.audit("BOB", "login_failed", ip="2408:8207:1234:5678::9")
        st.audit("bob", "login", ip="::ffff:198.51.100.23", detail={"client": "mp"})
        st.audit("bob", "login", ip="not-an-ip")
        st.audit("bob", "register", ip="203.0.113.5")
        st.x("INSERT INTO audit_log(at,actor,action,target,detail,ip) VALUES(?,?,?,?,?,?)",
             (now - 100 * DAY, "bob", "login", None, "{}", "203.0.113.1"))     # 90 天外

        rows, pages = all_pages(tc, 2)
        by = {r["username"]: r for r in rows}
        n_live = st.q1("SELECT COUNT(*) c FROM users WHERE deleted_at IS NULL")["c"]
        check("分页：limit=2 逐页拉完，人数 = 未注销账号数，id 升序不重复",
              len(rows) == n_live and pages == (n_live + 1) // 2
              and [int(r["product_user_id"]) for r in rows] == sorted({int(r["product_user_id"]) for r in rows}),
              f"{len(rows)} 行 {pages} 页 / {n_live}")
        check("注销的账号（墓碑）不出现", "dave" not in by and not any(r["username"].startswith("deleted#") for r in rows), list(by))
        check("每行字段正好是约定的 17 个", all(set(r) == ROW_KEYS for r in rows), [sorted(set(r) ^ ROW_KEYS) for r in rows][:2])
        times = [r[k] for r in rows for k in ("registered_at", "member_expires_at", "last_login_at", "last_active_at") if r[k]]
        check("时间都是 ISO 8601 UTC 带 Z", times and all(ISO.match(t) for t in times), times[:3])
        check("免费用户：tier=free，标签「免费用户」，试用期间 extra.trial_role=svip，不算付费",
              by["alice"]["tier"] == "free" and by["alice"]["tier_label"] == "免费用户"
              and by["alice"]["extra"].get("trial_role") == "svip" and by["alice"]["is_paid"] is False, by["alice"])
        check("VIP 有效：is_paid=true，tier=vip，到期时间照填，不标试用（试用档高的才标）",
              by["bob"]["is_paid"] is True and by["bob"]["tier"] == "vip" and by["bob"]["member_expires_at"]
              and by["bob"]["extra"].get("trial_role") == "svip", by["bob"])
        check("VIP 已过期：is_paid=false，tier 回到 free", by["carol"]["is_paid"] is False and by["carol"]["tier"] == "free", by["carol"])
        check("管理员：tier=admin，不算付费，不标试用",
              by["root"]["tier"] == "admin" and by["root"]["is_paid"] is False and "trial_role" not in by["root"]["extra"], by["root"])
        check("禁用账号 status=disabled", by["erin"]["status"] == "disabled" and by["bob"]["status"] == "active")
        check("微信账号 extra.has_wechat=true，其他没有", by[wx["username"]]["extra"].get("has_wechat") is True
              and "has_wechat" not in by["alice"]["extra"])
        check("extra.email_verified 恒为 null（产品没有按账号的验证标记）",
              all("email_verified" in r["extra"] and r["extra"]["email_verified"] is None for r in rows))
        check("phone_last4 恒为 null（不存手机号），email_is_relay=false，usage_unit=数据请求",
              all(r["phone_last4"] is None and r["email_is_relay"] is False and r["usage_unit"] == "数据请求" for r in rows))
        check("近 30 天：bob 3 个北京自然日、7 次数据请求（窗口前那天不算）",
              by["bob"]["active_days_30"] == 3 and by["bob"]["usage_30d"] == 7, (by["bob"]["active_days_30"], by["bob"]["usage_30d"]))
        check("近 30 天：alice 有会话（今天）和 MCP（两天前）→ 2 天，数据请求 0",
              by["alice"]["active_days_30"] == 2 and by["alice"]["usage_30d"] == 0, by["alice"])
        check("没来过的账号：活跃 0 天、使用 0、last_login/last_active 为空",
              by["erin"]["active_days_30"] == 0 and by["erin"]["usage_30d"] == 0 and by["erin"]["last_login_at"] is None
              and by["erin"]["last_active_at"] is None, by["erin"])
        check("last_active_at 取各类记录里最晚的（bob = 今天的数据请求）", by["bob"]["last_active_at"] and
              abs(time.mktime(time.strptime(by["bob"]["last_active_at"], "%Y-%m-%dT%H:%M:%SZ")) - time.timezone - (now - 30)) < 2,
              by["bob"]["last_active_at"])
        text = json.dumps(rows, ensure_ascii=False)
        secrets_seen = [s for s in ("mock-wx1", "password_hash", "token_hash", "pbkdf2", "$argon", "params:code", "600519",
                                    "9900", "PAY-123", "offline", "203.0.113", "end_user_ref") if s in text]
        check("名单里没有密码/令牌哈希、openid、行情参数、金额、单号、完整 IP", not secrets_seen, secrets_seen)
        check("游标不透明但就是上一页最后一个 id", tc.get(f"{BASE}/members?limit=1", headers=hdr()).json()["next_cursor"]
              == rows[0]["product_user_id"])
        for q in ("limit=0", "limit=1001", "limit=abc", "cursor=abc", "cursor=-1"):
            r = tc.get(f"{BASE}/members?{q}", headers=hdr())
            check(f"参数不对：{q} → 400", r.status_code == 400 and r.json() == {"error": "bad_request"}, r.status_code)
        r = tc.get(f"{BASE}/members", headers=hdr())
        check("默认 limit=500，一页拉完时 next_cursor=null，带 generated_at",
              r.json()["next_cursor"] is None and ISO.match(r.json()["generated_at"]), r.json()["next_cursor"])

        # 详情
        d = tc.get(f"{BASE}/members/{ids['bob']}/detail", headers=hdr())
        body = d.json()
        lg = body["logins"]
        check("详情：200，三个字段，devices=[]，no-store", d.status_code == 200 and set(body) == {"logins", "membership_changes", "devices"}
              and body["devices"] == [] and d.headers.get("cache-control") == "no-store", d.text[:200])
        check("详情登录记录：90 天内、时间倒序，用户名大小写不同的也算",
              len(lg) == 5 and [x["at"] for x in lg] == sorted([x["at"] for x in lg], reverse=True), [x["kind"] for x in lg])
        ips = sorted(x["ip_prefix"] or "-" for x in lg)
        check("IP 打码：IPv4 两段、IPv6 两组、映射地址按 IPv4、认不出的给 null",
              ips == sorted(["203.0.*.*", "2408:8207:*", "198.51.*.*", "-", "203.0.*.*"]), ips)
        kinds = {(x["kind"], x["method"], x["client"]) for x in lg}
        check("kind/method/client：密码登录、失败、注册", {("login", "password", "web"), ("login_failed", "password", None),
                                                          ("login", "password", "mp"), ("register", "password", None)} <= kinds, kinds)
        wxd = tc.get(f"{BASE}/members/{wx['id']}/detail", headers=hdr()).json()["logins"]
        check("微信账号详情：两次 login(wechat, mp) + 一次 register(wechat, mp)",
              sorted((x["kind"], x["method"], x["client"]) for x in wxd) ==
              [("login", "wechat", "mp"), ("login", "wechat", "mp"), ("register", "wechat", "mp")], wxd)
        fr = tc.get(f"{BASE}/members/{ids['frank']}/detail", headers=hdr()).json()["membership_changes"]
        check("会员变动：后台开通一条（source=admin，tier_to=vip，days=30，不带金额、渠道、备注）",
              len(fr) == 1 and fr[0]["source"] == "admin" and fr[0]["tier_to"] == "vip" and fr[0]["days"] == 30
              and set(fr[0]) == {"at", "source", "tier_from", "tier_to", "expires_before", "expires_after", "days"}, fr)
        ca = tc.get(f"{BASE}/members/{ids['carol']}/detail", headers=hdr()).json()["membership_changes"]
        check("会员变动：后台直接改等级算一条 admin_edit；只改禁用状态不算",
              len(ca) == 1 and ca[0]["source"] == "admin_edit" and ca[0]["tier_to"] == "svip" and ISO.match(ca[0]["expires_after"]), ca)
        dtext = json.dumps([body, wxd, fr, ca], ensure_ascii=False)
        check("详情里没有完整 IP、openid、金额、单号", not any(s in dtext for s in ("203.0.113.77", "2408:8207:1234", "mock-wx1",
                                                                         "9900", "PAY-123", "offline", "198.51.100.23")))
        for name, uid in (("注销的账号", ids["dave"]), ("不存在", 999999), ("不是数字", "abc"), ("路径穿越", "..%2Fadmin")):
            r = tc.get(f"{BASE}/members/{uid}/detail", headers=hdr())
            check(f"详情 404：{name}", r.status_code == 404 and (r.json() == {"error": "not_found"} or r.json().get("detail") == "Not Found"),
                  r.text[:80])

        # 审计：每次成功调用一行
        aud = st.q("SELECT target, detail FROM audit_log WHERE action='memberhub_export' ORDER BY id")
        check("每次成功调用记一行 memberhub_export（接口名、返回行数），失败不记",
              aud and all(a["target"] in ("members", "detail") and "rows" in json.loads(a["detail"]) for a in aud)
              and json.loads(aud[0]["detail"])["rows"] == 2, [tuple(a) for a in aud[:3]])

        # 只读连接：网关共用连接被锁住时导出照样能读；导出连接写不进去
        from insight_api.memberhub_export import MemberExport
        ex = MemberExport(access, os.environ["INSIGHT_DB_PATH"])
        # 记下导出期间经过网关共用连接的 SQL：用户表和三张日志表的查询都不能走它；
        # 允许的只有试用档比较用到的等级权限（有缓存，按请求每个等级最多一次，微秒级）
        seen_sql, orig_q = [], st.q
        st.q = lambda sql, args=(): (seen_sql.append(sql), orig_q(sql, args))[1]
        try:
            n = len(ex.members(0, 500)["items"]) + len(ex.detail(ids["bob"])["logins"])
        finally:
            st.q = orig_q
        heavy = [q for q in seen_sql if re.search(r"\b(users|upstream_route_log|refresh_tokens|mcp_call_log|audit_log|membership_grants)\b", q)]
        check("导出查询不走网关共用连接（用户表、日志表都在只读连接上查）；共用连接只有几次等级权限查询",
              n and not heavy and len(seen_sql) <= 10, f"{len(seen_sql)} 次：{heavy or seen_sql[:3]}")
        conn = ex.reader.connect()
        try:
            conn.execute("UPDATE users SET disabled=1")
            check("导出连接是只读的", False)
        except sqlite3.OperationalError as e:
            check("导出连接是只读的（写入报错）", "readonly" in str(e) or "read-only" in str(e), e)
        finally:
            conn.close()

        # 索引和查询计划
        idx = {r["name"] for r in st.q("SELECT name FROM sqlite_master WHERE type='index'")}
        check("新增索引：refresh_tokens(user_id,created_at)、mcp_call_log(user_id,at)、audit_log(actor,at)",
              {"ix_refresh_user_created", "ix_mcp_call_log_user", "ix_audit_actor_at", "ix_route_log_user"} <= idx)
        plans = explain_all(os.environ["INSIGHT_DB_PATH"])
        for q, plan in plans.items():
            check(f"查询走索引：{q}", plan["ok"], plan["plan"])
        check("ip_prefix 单元：空、IPv6 压缩写法", ip_prefix(None) is None and ip_prefix("2001:db8::1") == "2001:db8:*")


def explain_all(db):
    """每个导出查询的 EXPLAIN QUERY PLAN，看有没有全表扫描。"""
    conn = sqlite3.connect(db)
    ids = "1,2,3"
    qs = {
        "名单 + 三个 MAX 子查询": ("SELECT u.id,(SELECT MAX(created_at) FROM refresh_tokens t WHERE t.user_id=u.id),"
                              "(SELECT MAX(at) FROM upstream_route_log r WHERE r.user_id=u.id),"
                              "(SELECT MAX(at) FROM mcp_call_log m WHERE m.user_id=u.id) FROM users u "
                              "WHERE u.deleted_at IS NULL AND u.id>0 ORDER BY u.id LIMIT 501",
                              ["ix_refresh_user_created", "ix_route_log_user", "ix_mcp_call_log_user"]),
        "30 天数据请求": (f"SELECT user_id, CAST((at+28800)/86400 AS INTEGER) d, COUNT(*) FROM upstream_route_log "
                     f"WHERE user_id IN ({ids}) AND at>=0 GROUP BY user_id, d", ["ix_route_log_user"]),
        "30 天会话": (f"SELECT user_id, CAST((created_at+28800)/86400 AS INTEGER) d, COUNT(*) FROM refresh_tokens "
                   f"WHERE user_id IN ({ids}) AND created_at>=0 GROUP BY user_id, d", ["ix_refresh_user_created"]),
        "30 天 MCP": (f"SELECT user_id, CAST((at+28800)/86400 AS INTEGER) d, COUNT(*) FROM mcp_call_log "
                    f"WHERE user_id IN ({ids}) AND at>=0 GROUP BY user_id, d", ["ix_mcp_call_log_user"]),
        "详情登录记录": ("SELECT at FROM audit_log WHERE actor='bob' COLLATE NOCASE AND at>=0 "
                   "AND action IN ('login','login_failed','register','wechat_register') ORDER BY at DESC LIMIT 200",
                   ["ix_audit_actor_at"]),
    }
    out = {}
    for name, (sql, need) in qs.items():
        plan = " | ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql))
        out[name] = {"ok": all(n in plan for n in need) and not re.search(r"SCAN (r|t|m|upstream_route_log|refresh_tokens|mcp_call_log|audit_log)\b(?! USING)", plan),
                     "plan": plan}
    conn.close()
    return out


def verify_backfill():
    """老库没有 last_login_at：启动时加列并回填 = max(登录记录, 会话记录)，大小写不同的登录记录也算，墓碑不回填。"""
    for m in [m for m in sys.modules if m.startswith("insight_api")]:
        del sys.modules[m]
    from insight_api.access.store import Store
    db = Path(tempfile.mkdtemp()) / "old.sqlite3"
    st = Store(db)
    now = time.time()
    for i, name in enumerate(("amy", "ben", "cat", "deleted#4")):
        st.x("INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)", (name, "x", now - 100 * DAY))
    st.x("UPDATE users SET deleted_at=? WHERE username='deleted#4'", (now,))
    st.audit("AMY", "login"); st.x("UPDATE audit_log SET at=? WHERE actor='AMY'", (now - 5 * DAY,))
    st.x("INSERT INTO refresh_tokens(user_id,token_hash,client,created_at,expires_at) VALUES(1,'h1','web',?,?)", (now - 9 * DAY, now))
    st.x("INSERT INTO refresh_tokens(user_id,token_hash,client,created_at,expires_at) VALUES(2,'h2','web',?,?)", (now - 2 * DAY, now))
    st.audit("ben", "login"); st.x("UPDATE audit_log SET at=? WHERE actor='ben'", (now - 7 * DAY,))
    st.audit("ben", "login_failed")
    st.x("INSERT INTO refresh_tokens(user_id,token_hash,client,created_at,expires_at) VALUES(4,'h4','web',?,?)", (now - DAY, now))
    st._conn.execute("ALTER TABLE users DROP COLUMN last_login_at")
    st._conn.close()
    st = Store(db)
    got = {r["username"]: r["last_login_at"] for r in st.q("SELECT username,last_login_at FROM users")}
    check("回填：amy 取登录记录（用户名大写也算）5 天前，晚于会话 9 天前", abs(got["amy"] - (now - 5 * DAY)) < 1, got)
    check("回填：ben 取会话 2 天前，晚于登录 7 天前；登录失败不算", abs(got["ben"] - (now - 2 * DAY)) < 1, got)
    check("回填：没有任何记录的 cat 为空；墓碑不回填", got["cat"] is None and got["deleted#4"] is None, got)
    before = got
    st._conn.close()
    st = Store(db)
    check("回填只做一次（重启不再改）", {r["username"]: r["last_login_at"] for r in st.q("SELECT username,last_login_at FROM users")} == before)


# ---------------------------------------------------------------- 生产规模耗时（假数据）
PERF_USERS = int(os.getenv("MB_PERF_USERS", "20000"))
PERF_ROUTE = int(os.getenv("MB_PERF_ROUTE", "3000000"))        # 数据请求日志（保留 180 天）
PERF_SESSIONS = int(os.getenv("MB_PERF_SESSIONS", "400000"))
PERF_MCP = int(os.getenv("MB_PERF_MCP", "200000"))
PERF_AUDIT = int(os.getenv("MB_PERF_AUDIT", "600000"))


def perf():
    for m in [m for m in sys.modules if m.startswith("insight_api")]:
        del sys.modules[m]
    from insight_api.access.store import Store
    from insight_api.memberhub_export import MemberExport
    db = Path(tempfile.mkdtemp()) / "perf.sqlite3"
    st = Store(db)
    rng = random.Random(7)
    now = time.time()
    t0 = time.time()
    c = st._conn
    c.execute("BEGIN")
    c.executemany("INSERT INTO users(username,password_hash,created_at,email,member_role,member_expires_at,last_login_at,wechat_openid) "
                  "VALUES(?,?,?,?,?,?,?,?)",
                  ((f"u{i}", "x", now - rng.uniform(1, 400) * DAY, f"u{i}@example.com" if i % 3 else None,
                    "vip" if i % 7 == 0 else None, now + rng.uniform(-30, 300) * DAY if i % 7 == 0 else None,
                    now - rng.uniform(0, 120) * DAY, f"o{i}" if i % 4 == 0 else None) for i in range(PERF_USERS)))
    # 活跃度偏斜：少数人贡献大部分请求
    pick = lambda: int(PERF_USERS * rng.random() ** 2.5) + 1
    c.executemany("INSERT INTO upstream_route_log(at,request_id,user_id,end_user_ref,role_at_request,client,service_key,cache_hit,result) "
                  "VALUES(?,?,?,?,?,?,?,?,?)",
                  ((now - rng.uniform(0, 180) * DAY, "r", pick(), "e", "vip", "web", "s", 0, "ok") for _ in range(PERF_ROUTE)))
    c.executemany("INSERT INTO refresh_tokens(user_id,token_hash,client,created_at,expires_at) VALUES(?,?,?,?,?)",
                  ((pick(), f"h{i}", "web", now - rng.uniform(0, 200) * DAY, now) for i in range(PERF_SESSIONS)))
    c.executemany("INSERT INTO mcp_call_log(at,request_id,user_id,token_prefix,role_at_request,tool,params_hash,result) VALUES(?,?,?,?,?,?,?,?)",
                  ((now - rng.uniform(0, 180) * DAY, "m", pick(), "p", "svip", "t", "h", "ok") for _ in range(PERF_MCP)))
    acts = ["login"] * 6 + ["login_failed", "register", "user_update", "invite_redeem", "terms_accept"]
    c.executemany("INSERT INTO audit_log(at,actor,action,target,detail,ip) VALUES(?,?,?,?,?,?)",
                  ((now - rng.uniform(0, 300) * DAY, f"u{pick() - 1}", rng.choice(acts), f"u{pick() - 1}", "{}", "203.0.113.9")
                   for _ in range(PERF_AUDIT)))
    c.executemany("INSERT INTO membership_grants(user_id,role,days,source,at) VALUES(?,?,?,?,?)",
                  ((pick(), "vip", 30, "payment", now - rng.uniform(0, 300) * DAY) for _ in range(PERF_USERS // 2)))
    c.execute("COMMIT")
    c.execute("ANALYZE")
    gen = time.time() - t0

    class FakeAccess:          # 只用到等级计算；试用关
        trial_role = ""
        def trial_active(self): return False
        def _rank(self, role): return 0
        @staticmethod
        def actual_role(u):
            if u["base_role"] == "admin":
                return "admin"
            return u["member_role"] if u["member_role"] and u["member_expires_at"] and u["member_expires_at"] > time.time() else u["base_role"]

    ex = MemberExport(FakeAccess(), str(db))
    ex.members(0, 500)          # 预热（打开文件、页缓存）
    page_ms, cursor, total = [], 0, 0
    t_all = time.perf_counter()
    while True:
        t = time.perf_counter()
        out = ex.members(cursor, 500)
        page_ms.append((time.perf_counter() - t) * 1000)
        total += len(out["items"])
        if out["next_cursor"] is None:
            break
        cursor = int(out["next_cursor"])
    all_ms = (time.perf_counter() - t_all) * 1000
    # 详情：挑登录记录最多的几个人和随机的人
    heavy = [r[0] for r in c.execute("SELECT u.id FROM users u JOIN (SELECT actor, COUNT(*) n FROM audit_log GROUP BY actor "
                                    "ORDER BY n DESC LIMIT 5) a ON a.actor=u.username")]
    det = []
    for uid in heavy + [rng.randint(1, PERF_USERS) for _ in range(20)]:
        t = time.perf_counter()
        ex.detail(uid)
        det.append((time.perf_counter() - t) * 1000)
    size = os.path.getsize(db) / 1e6
    print(f"\n### 生产规模假数据耗时（{PERF_USERS} 人；数据请求 {PERF_ROUTE}，会话 {PERF_SESSIONS}，MCP {PERF_MCP}，"
          f"审计 {PERF_AUDIT}；库 {size:.0f} MB；造数 {gen:.0f}s）\n")
    print("| 项目 | 实测 | 上限 |\n|---|---|---|")
    print(f"| 单页 500 人（最慢 / 中位） | {max(page_ms):.0f} / {sorted(page_ms)[len(page_ms) // 2]:.0f} ms | 300 ms |")
    print(f"| 全量 {total} 人、{len(page_ms)} 页 | {all_ms:.0f} ms | 1000 ms |")
    print(f"| 详情（最慢 / 中位，含登录记录最多的 5 人） | {max(det):.0f} / {sorted(det)[len(det) // 2]:.0f} ms | 200 ms |")
    check(f"耗时：单页最慢 {max(page_ms):.0f} ms ≤ 300 ms", max(page_ms) <= 300)
    check(f"耗时：全量 {PERF_USERS} 人 {all_ms:.0f} ms ≤ 1000 ms", all_ms <= 1000 and total == PERF_USERS)
    check(f"耗时：详情最慢 {max(det):.0f} ms ≤ 200 ms", max(det) <= 200)


def main():
    from fastapi.testclient import TestClient
    if "--perf" in sys.argv:
        perf()
    else:
        verify_gate(TestClient)
        verify_export(TestClient)
        verify_backfill()
    print("\n| 检查项 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
