"""ZS-141 验证：权限点 client.mcp / data.export 与旧库迁移、公开价格接口、MCP 按等级开放与按账号限流、数据导出 CSV、
免费试用不授予 MCP 和导出。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-01_verify_zs141.py
临时 SQLite + 夹具数据；不连线上。
"""
import importlib.util
import os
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
NEW = ("client.mcp", "data.export")


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:200]))


def admin(tc):
    adm = Client(tc)
    adm.login("root", "Init-Passw0rd-1")
    adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
    adm.login("root", "Admin-Passw0rd-2")
    return adm


def member(tc, adm, name, role=None, days=30):
    tc.post("/api/v1/auth/register", json={"username": name, "password": PW, "accept_terms": True})
    uid = next(u["id"] for u in adm.get("/api/v1/admin/users").json()["items"] if u["username"] == name)
    if role:
        r = adm.post(f"/api/v1/admin/users/{uid}/grant", json={"role": role, "days": days})
        assert r.status_code == 200, r.text
    c = Client(tc); c.login(name, PW)
    return c, uid


def db():
    return sqlite3.connect(os.environ["INSIGHT_DB_PATH"])


# ---------------------------------------------------------------- 权限点与迁移
def verify_migration():
    from insight_api.access.store import Store

    def perms(path):
        c = sqlite3.connect(path)
        rows = c.execute("SELECT role, perm FROM role_permissions WHERE perm IN (?,?)", NEW).fetchall()
        ver = int(c.execute("SELECT value FROM meta WHERE key='role_version'").fetchone()[0])
        c.close()
        return {(r, p) for r, p in rows}, ver

    want = {(r, p) for r in ("svip", "admin") for p in NEW}
    path = str(Path(tempfile.mkdtemp()) / "m.db")
    Store(path)
    got, _ = perms(path)
    check("新库：svip、admin 有 client.mcp 和 data.export，vip、free 没有", got == want, got)

    # 模拟 ZS-141 之前的旧库：去掉两个权限点和迁移标记
    c = sqlite3.connect(path)
    c.execute("DELETE FROM role_permissions WHERE perm IN (?,?)", NEW)
    c.execute("DELETE FROM meta WHERE key='perm_seed_mcp_export'")
    c.commit(); c.close()
    _, v0 = perms(path)
    Store(path)
    got, v1 = perms(path)
    check("旧库升级：启动迁移给 svip、admin 补上，vip、free 没有", got == want, got)
    check("旧库升级：角色权限版本号加一（权限缓存失效）", v1 == v0 + 1, (v0, v1))
    Store(path)
    got2, v2 = perms(path)
    check("迁移幂等：再启动一次不变", got2 == want and v2 == v1)

    c = sqlite3.connect(path)
    c.execute("DELETE FROM role_permissions WHERE role='svip' AND perm='client.mcp'")
    c.commit(); c.close()
    Store(path)
    got3, _ = perms(path)
    check("只迁移一次：管理员去掉 svip 的 MCP 后，重启不会被加回", ("svip", "client.mcp") not in got3, got3)


def verify_policy():
    from insight_api.access.policy import ENTRIES, from_legacy, perms_for, validate_roles
    from insight_api.access.store import DEFAULT_ROLE_PERMS
    check("策略入口包含 mcp", "mcp" in ENTRIES)
    legacy = from_legacy(DEFAULT_ROLE_PERMS)
    check("由旧权限生成策略：svip 入口含 mcp、可导出；vip 都没有",
          "mcp" in legacy["svip"]["entries"] and legacy["svip"]["data_export"]
          and "mcp" not in legacy["vip"]["entries"] and not legacy["vip"]["data_export"], (legacy["svip"], legacy["vip"]))
    check("策略推导：entries 含 mcp → client.mcp；data_export → data.export",
          perms_for(legacy["svip"]).get("client.mcp") == 1 and perms_for(legacy["svip"]).get("data.export") == 1
          and "client.mcp" not in perms_for(legacy["vip"]) and "data.export" not in perms_for(legacy["vip"]))
    from insight_api.indicator_catalog import INDICATORS
    full = {u for ind in INDICATORS.values() for u in ind.upstream}          # 假定上游账号全部授权，只测本次新增的字段
    roles = validate_roles(legacy, {r: f"insight-{r}" for r in legacy}, set(legacy), lambda a: full)
    check("策略校验接受 mcp 入口和 data_export", roles["svip"]["data_export"] is True and "mcp" in roles["svip"]["entries"],
          roles["svip"])


# ---------------------------------------------------------------- 公开价格
PLAN_KEYS = {"name", "role", "role_label", "duration_days", "price_cents", "note", "per_month_cents", "save_cents", "save_pct"}


def verify_pricing(TestClient):
    with TestClient(make_app(), base_url="http://testserver") as tc:
        import insight_api.main as mainmod
        r = tc.get("/api/v1/meta/pricing")
        body = r.json()
        check("未登录可读价格接口（200）", r.status_code == 200, r.text)
        check("没有上架套餐时 plans 为空、不报错", body["plans"] == [], body)
        tiers = {t["role"]: t for t in body["tiers"]}
        check("权益按当前生效权限算：免费 2 个看板 5 天、VIP 5 个看板 30 天、SVIP 6 个看板 250 天",
              (len(tiers["free"]["pages"]), tiers["free"]["history_days"], len(tiers["vip"]["pages"]), tiers["vip"]["history_days"],
               len(tiers["svip"]["pages"]), tiers["svip"]["history_days"]) == (2, 5, 5, 30, 6, 250), tiers)
        check("SVIP 有导出、明细、成分股；VIP 都没有", tiers["svip"]["export"] and tiers["svip"]["detail"] and tiers["svip"]["members"]
              and not (tiers["vip"]["export"] or tiers["vip"]["detail"] or tiers["vip"]["members"]))
        check("MCP 总开关关着时，价格接口不把 MCP 算作已有权益", tiers["svip"]["mcp"] is False)
        check("付费开关状态随接口返回（关）", body["payment_enabled"] is False)

        adm = admin(tc)
        rows = [("VIP 月卡", "vip", 30, 49900, True, False), ("VIP 季卡", "vip", 90, 134700, True, False),
                ("VIP 年卡", "vip", 365, 479000, True, False), ("SVIP 年卡", "svip", 365, 959000, True, False),
                ("内部套餐", "vip", 30, 100, False, False), ("门槛测试", "vip", 30, 1, False, True)]
        for i, (name, role, days, price, listed, test) in enumerate(rows):
            pid = adm.post("/api/v1/admin/plans", json={"name": name, "role": role, "duration_days": days, "price_cents": price,
                                                        "note": "优先支持（响应时间待定）" if role == "svip" else "",
                                                        "test_only": test, "sort": i}).json()["id"]
            if listed:
                adm.put(f"/api/v1/admin/plans/{pid}", json={"name": name, "role": role, "duration_days": days,
                                                             "price_cents": price, "listed": True, "sort": i,
                                                             "note": "优先支持（响应时间待定）" if role == "svip" else ""})
        check("缓存期内返回旧结果（短缓存）", tc.get("/api/v1/meta/pricing").json()["plans"] == [])
        mainmod.PRICING_CACHE_SECONDS = 0
        plans = tc.get("/api/v1/meta/pricing").json()["plans"]
        names = [p["name"] for p in plans]
        check("只列已上架的正式套餐，按排序", names == ["VIP 月卡", "VIP 季卡", "VIP 年卡", "SVIP 年卡"], names)
        check("返回字段里没有 id、排序、上架、测试标记", all(set(p) == PLAN_KEYS for p in plans), plans[0])
        by = {p["name"]: p for p in plans}
        check("季卡折算：每月 449.00 元、比月卡省 150.00 元（10%）",
              (by["VIP 季卡"]["per_month_cents"], by["VIP 季卡"]["save_cents"], by["VIP 季卡"]["save_pct"]) == (44900, 15000, 10),
              by["VIP 季卡"])
        check("年卡折算：每月 393.70 元、省 1281.17 元（21%），整数分无浮点误差",
              (by["VIP 年卡"]["per_month_cents"], by["VIP 年卡"]["save_cents"], by["VIP 年卡"]["save_pct"]) == (39370, 128117, 21),
              by["VIP 年卡"])
        check("月卡本身不显示折算", by["VIP 月卡"]["per_month_cents"] is None and by["VIP 月卡"]["save_cents"] is None)
        check("同等级没有 30 天套餐时不显示折算（SVIP 只有年卡）",
              by["SVIP 年卡"]["per_month_cents"] is None and by["SVIP 年卡"]["save_pct"] is None, by["SVIP 年卡"])
        check("套餐说明原样返回（优先支持写在说明里）", by["SVIP 年卡"]["note"] == "优先支持（响应时间待定）")

        c, _ = member(tc, adm, "pricer")
        check("现有 /plans 不变：开关关时登录用户 403", c.get("/api/v1/plans", signed=False).status_code == 403)
        check("现有下单不变：开关关时 403", c.post("/api/v1/orders", json={"plan_id": 1, "channel": "alipay", "scene": "pc"}).status_code == 403)

        mainmod.PRICING_PER_MIN = 3
        codes = [tc.get("/api/v1/meta/pricing").status_code for _ in range(5)]
        check("按 IP 限流：超过每分钟上限返回 429", 429 in codes, codes)
        mainmod.PRICING_PER_MIN, mainmod.PRICING_CACHE_SECONDS = 60, 30

    with TestClient(make_app(INSIGHT_MCP_ENABLED="1"), base_url="http://testserver") as tc:
        t = {x["role"]: x for x in tc.get("/api/v1/meta/pricing").json()["tiers"]}
        check("MCP 总开关打开时：SVIP 有 MCP，VIP、免费没有", t["svip"]["mcp"] and not t["vip"]["mcp"] and not t["free"]["mcp"], t)


# ---------------------------------------------------------------- MCP
def rpc(tc, token, method, params=None, i=1):
    return tc.post("/mcp", json={"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}},
                   headers={"Authorization": f"Bearer {token}"})


def verify_mcp(TestClient):
    with TestClient(make_app(INSIGHT_MCP_ENABLED="1", INSIGHT_MCP_USERS="tester"), base_url="http://testserver") as tc:
        import insight_api.mcp as mcpmod
        adm = admin(tc)
        sv, sv_id = member(tc, adm, "svipuser", "svip")
        vp, _ = member(tc, adm, "vipuser", "vip")
        fr, _ = member(tc, adm, "freeuser")
        te, _ = member(tc, adm, "tester")

        r = vp.get("/api/v1/account/mcp-tokens")
        check("VIP 管理令牌：403「MCP 需要 SVIP」", r.status_code == 403 and "SVIP" in r.json()["detail"], r.text)
        check("免费用户管理令牌：403", fr.get("/api/v1/account/mcp-tokens").status_code == 403)
        r = sv.get("/api/v1/account/mcp-tokens")
        check("SVIP 能管理令牌，上限按账号（每分钟 30、24 小时 2000）",
              r.status_code == 200 and r.json()["limits"] == {"per_minute": 30, "per_day": 2000}, r.text)
        check("名单内的免费账号仍可用（INSIGHT_MCP_USERS 作为额外放行）", te.get("/api/v1/account/mcp-tokens").status_code == 200)
        t1 = sv.post("/api/v1/account/mcp-tokens", json={"name": "a"}).json()["token"]
        t2 = sv.post("/api/v1/account/mcp-tokens", json={"name": "b"}).json()["token"]
        tools = rpc(tc, t1, "tools/list").json()["result"]["tools"]
        check("SVIP：tools/list 可用，含全部 9 个工具", len(tools) == 9, [x["name"] for x in tools])
        r = rpc(tc, t1, "tools/call", {"name": "get_market_overview", "arguments": {}})
        check("SVIP：调用取数工具成功", r.status_code == 200 and not r.json()["result"].get("isError"), r.text[:200])
        check("服务说明里不再写「内部封闭测试」", "封闭测试" not in rpc(tc, t1, "initialize").json()["result"]["instructions"])

        # 到期：令牌不吊销，立即不能用；续费后恢复
        c = db(); c.execute("UPDATE users SET member_expires_at=? WHERE id=?", (time.time() - 60, sv_id)); c.commit(); c.close()
        r = rpc(tc, t1, "tools/list")
        check("SVIP 到期后：/mcp 立即拒绝（403）", r.status_code == 403 and "SVIP" in r.json()["error"]["message"], r.text)
        c = db(); revoked = c.execute("SELECT COUNT(*) FROM mcp_tokens WHERE user_id=? AND revoked_at IS NOT NULL", (sv_id,)).fetchone()[0]; c.close()
        check("到期不吊销令牌", revoked == 0)
        check("到期后账号页令牌接口 403（面板换成「MCP 需要 SVIP」）", sv.get("/api/v1/account/mcp-tokens").status_code == 403)
        adm.post(f"/api/v1/admin/users/{sv_id}/grant", json={"role": "svip", "days": 30})
        check("续费后同一把令牌恢复可用", rpc(tc, t1, "tools/list").status_code == 200)

        # 按账号限流：两把令牌共用额度
        mcpmod.RATE_LIMITS["svip"] = (4, 2000)          # 这一分钟里前面已用 t1 调过 1 次
        call = {"name": "list_datasets", "arguments": {}}
        res = [rpc(tc, t, "tools/call", call, i).json() for i, t in enumerate((t1, t2, t1, t2), 10)]
        limited = ["error" in x for x in res]
        check("同一账号多把令牌共用每分钟额度（上限 4，加上前面 1 次，第 4 次就被限）", limited == [False, False, False, True], limited)
        mcpmod.RATE_LIMITS["svip"] = (30, 2000)

        # 全站熔断：上面已有多次调用，把全站上限压到 1，下一次就会被限
        mcpmod.GLOBAL_PER_MIN = 1
        b = rpc(tc, t2, "tools/call", call, 21).json()
        check("全站熔断：所有账号合计超过每分钟上限后返回「数据服务繁忙」", "error" in b and "繁忙" in b["error"]["message"], b)
        mcpmod.GLOBAL_PER_MIN = 300
        # 这一分钟里该账号成功的调用：取数 1 次 + list_datasets 3 次 = 4。熔断那次不该计入，上限设 5 时下一次应放行
        mcpmod.RATE_LIMITS["svip"] = (5, 2000)
        c2 = rpc(tc, t2, "tools/call", call, 22).json()
        check("被全站熔断拒绝的调用不占账号的分钟额度", "error" not in c2, c2)
        mcpmod.RATE_LIMITS["svip"] = (30, 2000)


# ---------------------------------------------------------------- 导出
def verify_export(TestClient):
    with TestClient(make_app(), base_url="http://testserver") as tc:
        import insight_api.main as mainmod
        import insight_api.modules as M
        import insight_api.public_modules as PM
        for mod in (M, PM):                       # 夹具里没有个股名单：注入一份，确认导出时会被去掉
            orig = mod.themes

            async def themes(up, d, _orig=orig):
                out = await _orig(up, d)
                data = out.get("data") or {}
                for t in data.get("board_tiers") or []:
                    t["stocks"] = [{"code": "600000", "name": "名单样例股"}]
                data["limit_down_tiers"] = [{"tier": "跌停", "stocks": [{"code": "000001", "name": "跌停样例股"}]}]
                return out
            mod.themes = themes

        adm = admin(tc)
        sv, _ = member(tc, adm, "svipuser", "svip")
        vp, _ = member(tc, adm, "vipuser", "vip")
        r = sv.get("/api/v1/export/overview")
        text = r.content.decode("utf-8")
        lines = text.strip().splitlines()
        check("SVIP 导出市场总览：200、text/csv", r.status_code == 200 and r.headers["content-type"].startswith("text/csv"), r.text[:200])
        check("CSV 带 UTF-8 BOM", r.content.startswith(b"\xef\xbb\xbf"))
        check("首行有来源、数据日、溯源码", "知数星耀" in lines[0] and "数据日" in lines[0] and "溯源码" in lines[0], lines[0])
        check("开头和末行都有使用约定（不构成投资建议、不得转售或再分发）",
              "不构成投资建议" in lines[1] and "不得转售或再分发" in lines[-1], (lines[1], lines[-1]))
        check("内容就是网页同一份数据（上涨家数一致）",
              str(sv.get("/api/v1/overview").json()["data"]["up_count"]) in text)
        check("文件名带看板和日期", "filename*=UTF-8''" in r.headers.get("content-disposition", ""))
        check("列名用中文（指标目录名称加单位），接口字段名另列一栏", "上涨家数（家）" in text and "全市场成交额（亿元）" in text
              and "字段,值,接口字段" in text)
        ti = sv.get("/api/v1/export/industries").content.decode("utf-8")
        check("列表的列名也用中文（板块名称、当日涨跌幅）", "板块名称" in ti and "当日涨跌幅" in ti, ti[:300])
        c = db(); n = c.execute("SELECT COUNT(*) FROM audit_log WHERE action='data_export' AND actor='svipuser' AND target='overview'").fetchone()[0]; c.close()
        check("导出写审计（谁、哪个看板、哪天）", n == 1)

        web = sv.get("/api/v1/themes").json()["data"]
        check("网页端题材页带个股名单（对照）", any("stocks" in t for t in web.get("board_tiers") or []))
        t = sv.get("/api/v1/export/themes").content.decode("utf-8")
        check("导出题材页：不含涨跌停个股名单", r.status_code == 200 and "名单样例股" not in t and "跌停样例股" not in t
              and "limit_down_tiers" not in t)
        check("导出题材页：连板梯队家数照常（中文列名：梯队、家数）", "连板梯队" in t and "梯队,家数" in t, t[:400])

        for ds in ("participation", "industries", "history", "calendar"):
            check(f"SVIP 导出 {ds}：200", sv.get(f"/api/v1/export/{ds}").status_code == 200)
        r = sv.get("/api/v1/export/industries?idx_type=概念板块")
        check("导出参数写进文件（板块分类）", "idx_type=概念板块" in r.content.decode("utf-8"))

        r = vp.get("/api/v1/export/overview")
        check("VIP 导出：403「数据导出需要 SVIP」", r.status_code == 403 and "SVIP" in r.json()["detail"], r.text)
        check("未签名请求不能导出", sv.get("/api/v1/export/overview", signed=False).status_code in (401, 403))
        check("未知数据集 404", sv.get("/api/v1/export/nothing").status_code == 404)
        r = sv.get("/api/v1/export/overview?trade_date=2000-01-04")
        check("超出历史范围的日期：403（与网页同一个 bind 校验）", r.status_code == 403, r.text)

        r = sv.get("/api/v1/export/industries/BK0001/members")
        check("成分股统计导出：有权限时可用（200 或上游无数据也不报 5xx）", r.status_code < 500, r.status_code)
        check("VIP 导出成分股：403", vp.get("/api/v1/export/industries/BK0001/members").status_code == 403)

        perms = {"page.overview": 1, "page.industries": 1, "client.web": 1, "data.export": 1,
                 "data.history_days": 30, "max_sessions": 2}
        r = adm.post("/api/v1/admin/roles", json={"name": "exp_nomem", "label": "可导出无成分股", "permissions": perms})
        check("建自定义角色：有行业页和导出、没有成分股", r.status_code == 200, r.text)
        nm, _ = member(tc, adm, "exportnomem", "exp_nomem")
        check("该角色能导出行业比较", nm.get("/api/v1/export/industries").status_code == 200)
        r = nm.get("/api/v1/export/industries/BK0001/members")
        check("没有 data.members：成分股导出 403（与网页一致）", r.status_code == 403, r.text)
        check("网页上看成分股同样 403（对照）", nm.get("/api/v1/industries/BK0001/members").status_code == 403)

        mainmod.EXPORT_LIMITS = (2, 200)
        sv2, _ = member(tc, adm, "svipuser2", "svip")
        codes = [sv2.get("/api/v1/export/calendar").status_code for _ in range(3)]
        check("导出按账号限流：超过每分钟上限 429", codes == [200, 200, 429], codes)
        mainmod.EXPORT_LIMITS = (10, 200)


def verify_trial(TestClient):
    """免费试用把生效等级抬到 svip，但 MCP 和导出不随试用授予，只认真实等级。"""
    future = time.strftime("%Y-%m-%d", time.localtime(time.time() + 30 * 86400))
    with TestClient(make_app(INSIGHT_MCP_ENABLED="1", INSIGHT_TRIAL_ROLE="svip", INSIGHT_TRIAL_UNTIL=future),
                    base_url="http://testserver") as tc:
        adm = admin(tc)
        fr, _ = member(tc, adm, "trialfree")
        sv, _ = member(tc, adm, "trialsvip", "svip")
        me = fr.get("/api/v1/auth/me", signed=False).json()
        check("试用中：免费账号生效等级为 svip，能看全部看板", me["role"] == "svip" and "page.history" in me["permissions"], me["role"])
        check("试用中：免费账号的权限里没有 client.mcp、data.export（前端据此显示「SVIP 可导出」）",
              "client.mcp" not in me["permissions"] and "data.export" not in me["permissions"], me["permissions"])
        r = fr.get("/api/v1/account/mcp-tokens")
        check("试用中：免费账号管理 MCP 令牌 403（账号页显示「MCP 需要 SVIP」）", r.status_code == 403, r.text)
        check("试用中：免费账号导出 403", fr.get("/api/v1/export/overview").status_code == 403)
        check("试用中：免费账号照常看数据页（试用其他权益不变）", fr.get("/api/v1/history").status_code == 200)
        me2 = sv.get("/api/v1/auth/me", signed=False).json()
        check("后台开通的 SVIP：权限含 client.mcp、data.export", "client.mcp" in me2["permissions"] and "data.export" in me2["permissions"])
        check("后台开通的 SVIP：MCP 令牌可用、导出可用", sv.get("/api/v1/account/mcp-tokens").status_code == 200
              and sv.get("/api/v1/export/overview").status_code == 200)
        tok = sv.post("/api/v1/account/mcp-tokens", json={"name": "t"}).json()["token"]
        check("后台开通的 SVIP：/mcp 可用", rpc(tc, tok, "tools/list").status_code == 200)
        t = {x["role"]: x for x in tc.get("/api/v1/meta/pricing").json()["tiers"]}
        check("价格页权益表按等级本身显示（SVIP 有 MCP、导出；免费没有），不受试用影响",
              t["svip"]["mcp"] and t["svip"]["export"] and not t["free"]["mcp"] and not t["free"]["export"])
        # 名单放行在试用中照常
    past = time.strftime("%Y-%m-%d", time.localtime(time.time() - 30 * 86400))
    with TestClient(make_app(INSIGHT_MCP_ENABLED="1", INSIGHT_TRIAL_ROLE="svip", INSIGHT_TRIAL_UNTIL=past),
                    base_url="http://testserver") as tc:
        adm = admin(tc)
        fr, _ = member(tc, adm, "afterfree")
        sv, _ = member(tc, adm, "aftersvip", "svip")
        me = fr.get("/api/v1/auth/me", signed=False).json()
        check("试用结束后：免费账号回到免费等级，MCP 403、导出 403", me["role"] == "free"
              and fr.get("/api/v1/account/mcp-tokens").status_code == 403 and fr.get("/api/v1/export/overview").status_code == 403, me["role"])
        check("试用结束后：后台开通的 SVIP 照常可用 MCP 和导出", sv.get("/api/v1/account/mcp-tokens").status_code == 200
              and sv.get("/api/v1/export/overview").status_code == 200)


def main():
    from fastapi.testclient import TestClient
    verify_migration()
    verify_policy()
    verify_pricing(TestClient)
    verify_mcp(TestClient)
    verify_export(TestClient)
    verify_trial(TestClient)
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
