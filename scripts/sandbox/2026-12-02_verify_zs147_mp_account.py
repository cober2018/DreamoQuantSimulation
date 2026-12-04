"""ZS-147 小程序公开接口改用独立的取数账号 miniprogram：
- 没配置 INSIGHT_MP_UPSTREAM_API_KEY 时公开接口一律 503，不回退到 free 或其他等级账号；
- 公开请求只带小程序的 Key，只要小程序页面实际显示的字段（不超出中台 miniprogram-v1 套餐）；网页请求从不带小程序的 Key；
- 上游缓存和公开响应缓存都按账号分开，不串；
- 策略里 public 只能路由到 miniprogram，其他等级不能用它；后台给 public 勾指标按 miniprogram 的授权检查；
- 小程序不用的参与度、两个补充数据公开接口 404。

夹具里的 miniprogram 授权（backend/fixtures/upstream-scope.json 的 "miniprogram"）是数据中台 ae1e3e717
compliance.package_grants("miniprogram-v1") 的拷贝。本脚本在夹具模式下模拟中台的规则：
小程序 Key 请求了套餐外的视图或字段，整个视图 403（key_access.check_query_permissions）。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_verify_zs147_mp_account.py   （临时 SQLite + 夹具，不连上游）
"""
import copy
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite)
make_app, Client, PW = suite.make_app, suite.Client, suite.PW
RESULTS = []
MP_KEY, FREE_KEY = "k-mp-test", "k-free-test"
DAY = "2026-09-09"
PAGES = ("overview", "industries", "industries?idx_type=概念板块", "themes", "calendar")
MP_DATASETS = ("cn_index", "global_index", "us_sector_etf", "us_theme_etf", "commodity_fx", "cn_macro", "us_macro")
# 带个股名单或网页才用的字段：不能向小程序账号要
NEVER_ASK = {"tier_counts", "limit_down_tiers", "stocks", "event_ref", "ai_curated", "stock_code", "stock_name"}


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


def mp_fixture_dir() -> Path:
    """夹具拷贝 + 补齐公开页要的 public-* 样例（总览涨跌家数、行业 facts、带事件的日历）；免费档账号上限照 svip。"""
    fx = Path(tempfile.mkdtemp())
    for f in (ROOT / "backend/fixtures").glob("*.json"):
        shutil.copy(f, fx / f.name)
    sc = json.loads((fx / "upstream-scope.json").read_text())
    sc["insight-free"] = sc["insight-svip"]
    (fx / "upstream-scope.json").write_text(json.dumps(sc, ensure_ascii=False))

    p = json.loads((fx / "public-market-participation.json").read_text())
    for day, k in (("2026-09-08", 1.0), (DAY, 1.1)):
        p[f"breadth|{day}|"] = {"trade_date": day, "rows": [{
            "trade_date": day, "index_code": "000001.SH", "index_change_pct": 0.52, "up_count": int(3000 * k),
            "down_count": int(1900 / k), "turnover_yi": round(9800.5 * k, 1), "up_turnover_share": 0.61, "data_status": "ok"}]}
    (fx / "public-market-participation.json").write_text(json.dumps(p, ensure_ascii=False))

    def facts(idx_type, names, levels=None):
        return {"trade_date": DAY, "rows": [{
            "industry_code": f"BK{900 + i}", "industry_name": n, "idx_type": idx_type,
            "level": (levels[i] if levels else (1 if idx_type == "行业板块" else None)),
            "sector_return": round((i - 2) * 0.0123, 4), "sector_return_5d": 0.01, "sector_return_20d": 0.02,
            "sector_return_60d": 0.03, "amount": 120.5 + i, "turnover_rate_1d": 1.2, "up_num": 10 + i, "down_num": 5,
            "member_count": 30, "up_stock_ratio": 0.6, "above_ma20_ratio": 0.5, "new_high_20d_ratio": 0.1, "di": 0.2,
            "market_amount_share": 0.03, "amount_ratio_ma20": 1.1, "rs_ratio": 0.01, "rs_momentum": 0.02,
            "net_flow_1d": 1.0, "net_flow_5d": 2.0, "net_flow_20d": 3.0, "coverage_ratio": 1.0, "is_fallback": 0}
            for i, n in enumerate(names)]}
    (fx / "public-industry-review.json").write_text(json.dumps({
        # ZS-152：行业板块是东财一、二、三级混在一起，公开接口只给一级；样例里放两条二、三级（白酒Ⅱ、白酒Ⅲ）
        f"facts|{DAY}|idx_type=行业板块": facts("行业板块", ["银行", "电子", "医药生物", "有色金属", "计算机", "白酒Ⅱ", "白酒Ⅲ"],
                                               [1, 1, 1, 1, 1, 2, 3]),
        f"facts|{DAY}|idx_type=概念板块": facts("概念板块", ["算力", "机器人", "固态电池"]),
    }, ensure_ascii=False))

    c = json.loads((fx / "public-forward-risk-events.json").read_text())
    key = f"calendar-facts|{DAY}|event_family=macro|window_days=14"
    ev = [("2026-09-10", "09:30", "中国", "CPI 年率", "0.4%", None), ("2026-09-11", "20:30", "美国", "CPI 月率", "0.2%", "0.3%"),
          ("2026-09-12", "盘后", "美国", "某公司三季度财报", None, None)]
    c[key] = {**c[key], "trade_date": DAY, "rows": [{
        "event_ref": f"e{i}", "event_date": d, "event_time": t, "country": ct, "event_type_label": "宏观数据", "title": ti,
        "indicator_code": "X", "period": "2026-08", "unit": "%", "publication_status": "scheduled", "previous_value": pv,
        "actual_value": av, "consensus_value": "0.3%", "consensus_source": "第三方", "source_importance": 3, "ai_curated": False}
        for i, (d, t, ct, ti, pv, av) in enumerate(ev)]}
    (fx / "public-forward-risk-events.json").write_text(json.dumps(c, ensure_ascii=False))
    return fx


def mp_requests():
    """小程序向上游要的全部（服务, 视图）→ 字段：一期四页（mp_pages）、日历和二期数据集（mp_datasets）。"""
    from insight_api.mp_datasets import CALENDAR, DATASETS
    from insight_api.mp_pages import MP_FIELDS
    out = {k: list(v) for k, v in MP_FIELDS.items()}
    for part in [CALENDAR] + [p for d in DATASETS.values() for p in d.parts]:
        out.setdefault((part.service, part.view), [])
        out[(part.service, part.view)] = list(dict.fromkeys(out[(part.service, part.view)] + list(part.fields)))
    return out


def grants():
    return json.loads((ROOT / "backend/fixtures/upstream-scope.json").read_text())["miniprogram"]


def install_platform(app, mp_grants):
    """包一层夹具数据源：记下每次请求的 Key、服务、视图、字段；小程序 Key 按中台规则校验视图和字段（越权整视图 403）。"""
    from insight_api.upstream import UpstreamError
    src = app.state.upstream._source
    orig = src.page
    calls = []

    async def page(service_key, params, headers=None):
        key = (headers or {}).get("X-API-Key", "")
        fields = [f for f in (params.get("fields") or "").split(",") if f]
        view = params.get("view")
        calls.append({"key": key, "service": service_key, "view": view, "fields": fields})
        if key == MP_KEY:
            allowed = (mp_grants.get(service_key) or {}).get(view)
            if allowed is None:
                raise UpstreamError(f"{service_key}/{view} view_forbidden", 403)
            if not fields or set(fields) - set(allowed):
                raise UpstreamError(f"{service_key}/{view} field_forbidden", 403)
        return await orig(service_key, params, headers)
    src.page = page
    return calls


def admin_and_free(tc):
    adm = Client(tc)
    adm.login("root", "Init-Passw0rd-1")
    adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
    adm.login("root", "Admin-Passw0rd-2")
    tc.post("/api/v1/auth/register", json={"username": "u_free", "password": PW, "accept_terms": True})
    free = Client(tc)
    free.login("u_free", PW)
    return adm, free


def submit(adm, policy, reason="t"):
    r = adm.post("/api/v1/admin/policy/drafts", json={"policy": policy, "reason": reason})
    if r.status_code != 200:
        return r
    return adm.post(f"/api/v1/admin/policy/versions/{r.json()['version']}/confirm")


MP_TICKS = {"overview": ["overview.market.up_count", "overview.market.down_count", "overview.market.up_ratio",
                         "overview.market.turnover_yi"],
            "industries": ["industries.list.sector_return"],
            "themes": ["themes.structure.limit_up_count", "themes.structure.broken_board_count",
                       "themes.structure.limit_down_count"],
            "calendar": ["calendar.events.previous_value", "calendar.events.actual_value"]}


def base_policy(adm):
    """free → insight-free，其余 → insight-svip；按旧权限生成各等级配置；再给 public 配小程序显示的指标。"""
    acct, facct = "insight-svip", "insight-free"
    assert submit(adm, {"routes": {"free": facct, "vip": acct, "svip": acct, "admin": acct}}).status_code == 200
    r = adm.post("/api/v1/admin/policy/drafts/from-legacy", json={"reason": "迁移"})
    assert r.status_code == 200, r.text
    adm.post(f"/api/v1/admin/policy/versions/{r.json()['version']}/confirm")
    pol = adm.get("/api/v1/admin/policy/catalog").json()["active"]["policy"]
    pol = copy.deepcopy(pol)
    pol["routes"]["public"] = "miniprogram"
    pol["roles"]["public"] = {**pol["roles"]["free"], "history_days": 1, "entries": [], "pages": MP_TICKS}
    return pol


# ------------------------------------------------------------------ 静态
def verify_static():
    from insight_api.mp_pages import MP_UPSTREAM
    from insight_api.tier_routing import MP_ACCOUNT, account_keys
    g = grants()
    req = mp_requests()
    out = [f"{s}/{v}/{f}" for (s, v), fs in req.items() for f in fs if f not in set((g.get(s) or {}).get(v) or ())]
    check("小程序请求字段全部在 miniprogram-v1 套餐里（一期四页、日历、二期六个数据集）", not out, out)
    asked = {f for fs in req.values() for f in fs}
    check("不向小程序账号要带个股名单或网页才用的字段（tier_counts、limit_down_tiers、event_ref、ai_curated 等）",
          not (asked & NEVER_ASK), asked & NEVER_ASK)
    check("涨停家数按连板梯队相加检查（tier、count）",
          MP_UPSTREAM.get("themes.structure.limit_up_count") == (("public-theme-limit-stats", "ladder", "tier"),
                                                                 ("public-theme-limit-stats", "ladder", "count")))
    keys = account_keys("k-svip", {"INSIGHT_MP_UPSTREAM_API_KEY": "k-mp", "INSIGHT_UPSTREAM_API_KEY_FREE": "k-free"})
    check("小程序 Key 的变量名不会变成可路由的等级账号", MP_ACCOUNT not in keys and "insight-mp" not in keys
          and "k-mp" not in keys.values(), sorted(keys))
    env = (ROOT / "deploy/dk/insight.env.example").read_text(encoding="utf-8")
    lines = [l for l in env.splitlines() if "INSIGHT_MP_UPSTREAM_API_KEY" in l]
    check("部署示例只写变量名和说明，不写值", lines and all(re.fullmatch(r"#\s*INSIGHT_MP_UPSTREAM_API_KEY=\s*", l) or
                                              not re.search(r"INSIGHT_MP_UPSTREAM_API_KEY=\S", l) for l in lines), lines)
    readme = (ROOT / "deploy/dk/README.md").read_text(encoding="utf-8")
    check("部署说明的变量表里有 INSIGHT_MP_UPSTREAM_API_KEY", "`INSIGHT_MP_UPSTREAM_API_KEY`" in readme)
    docs = (ROOT / "miniprogram/src/utils/docs.js").read_text(encoding="utf-8")
    check("数据来源表：宏观日历一行写「根据公开来源整理」「每个交易日」（用户 12-02：AI 整理的事件不逐条标注）",
          "['宏观与行业日历', '根据公开来源整理', '每个交易日']" in docs)


# ------------------------------------------------------------------ 未配置
def verify_unconfigured():
    from fastapi.testclient import TestClient
    fx = mp_fixture_dir()
    app = make_app(INSIGHT_FIXTURE_DIR=str(fx), INSIGHT_UPSTREAM_API_KEY_FREE=FREE_KEY,
                   INSIGHT_PUBLIC_PAGES="overview,participation,industries,themes,history,calendar")
    with TestClient(app, base_url="http://testserver") as tc:
        calls = install_platform(app, grants())
        adm, free = admin_and_free(tc)
        submit(adm, base_policy(adm))
        n0 = len(calls)
        urls = [f"/api/v1/public/{p}" for p in PAGES] + [f"/api/v1/public/mp/{d}" for d in MP_DATASETS]
        codes = {u.split("/public/")[1]: tc.get(u).status_code for u in urls}
        check("没配置小程序 Key：一期、二期公开接口全部 503", set(codes.values()) == {503}, codes)
        r = tc.get("/api/v1/public/calendar")
        check("503 的说明是「小程序数据暂未开通」", "暂未开通" in r.text, r.text[:100])
        check("没配置时不回退：一次上游请求都没发（free 的 Key 配了也不用）", len(calls) == n0, calls[n0:][:3])
        db = sqlite3.connect(os.environ["INSIGHT_DB_PATH"])
        n = db.execute("SELECT COUNT(*) FROM upstream_route_log WHERE role_at_request='public'").fetchone()[0]
        check("路由日志里没有 public 的取数", n == 0, n)
        check("网页免费档不受影响（照旧 200）", free.get("/api/v1/calendar").status_code == 200)
        for u in ("participation", "supplement/index_overview", "supplement/pool_counts"):
            check(f"没配置时，已下线的公开接口仍是 404：{u}", tc.get(f"/api/v1/public/{u}").status_code == 404)
        from insight_api.tier_routing import RequestContext, RouteRejected
        try:
            app.state.upstream._router.resolve("public-x", RequestContext(request_id="t", user_id=0, end_user_ref="a",
                                                                          role="public", client="public"))
            got = "没有拒绝"
        except RouteRejected as e:
            got = str(e)
        check("路由层：public 没有小程序 Key 时直接拒绝（不查路由表、不借 free）", "miniprogram" in got, got)


# ------------------------------------------------------------------ 已配置
def verify_configured():
    from fastapi.testclient import TestClient
    from insight_api.tier_routing import RequestContext
    fx = mp_fixture_dir()
    app = make_app(INSIGHT_FIXTURE_DIR=str(fx), INSIGHT_UPSTREAM_API_KEY_FREE=FREE_KEY, INSIGHT_MP_UPSTREAM_API_KEY=MP_KEY,
                   INSIGHT_PUBLIC_PAGES="overview,participation,industries,themes,history,calendar")
    main = sys.modules["insight_api.main"]
    g = grants()
    with TestClient(app, base_url="http://testserver") as tc:
        calls = install_platform(app, g)
        adm, free = admin_and_free(tc)
        pol = base_policy(adm)
        r = submit(adm, pol, "小程序 public")
        check("（前提）public 路由到 miniprogram、勾小程序显示的指标：策略生效", r.status_code == 200
              and r.json().get("status") == "active", r.text[:200])

        # 公开请求：只带小程序 Key，字段都在套餐里（中台规则模拟：越权会 403，页面就不会是 ok）
        app.state.gate.limiter._hits.clear()
        n0 = len(calls)
        bodies = {}
        for pg in PAGES:
            rr = tc.get(f"/api/v1/public/{pg}")
            bodies[pg] = rr.json() if rr.status_code == 200 else {"_code": rr.status_code, "_text": rr.text[:120]}
        pub_calls = calls[n0:]
        check("一期四个公开页都 200 且有数据（套餐内字段够用）",
              all(b.get("status") in ("ok", "partial") for b in bodies.values()),
              {k: (b.get("status"), b.get("gaps") or b.get("_code")) for k, b in bodies.items()})
        check("公开请求全部只带小程序的 Key", pub_calls and {c["key"] for c in pub_calls} == {MP_KEY},
              {c["key"] for c in pub_calls})
        over = [f"{c['service']}/{c['view']}/{f}" for c in pub_calls for f in c["fields"]
                if f not in set((g.get(c["service"]) or {}).get(c["view"]) or ())]
        check("公开请求的视图和字段都在 miniprogram-v1 套餐里", not over, over)
        check("公开请求里没有带个股名单或网页才用的字段", not ({f for c in pub_calls for f in c["fields"]} & NEVER_ASK))
        check("公开请求不碰套餐外的服务（解禁、参与度观测、题材封板时间等）",
              {(c["service"], c["view"]) for c in pub_calls} <= {(s, v) for s, vs in g.items() for v in vs},
              sorted({(c["service"], c["view"]) for c in pub_calls}))

        # 二期数据集也走小程序 Key，视图和字段都在套餐里（ZS-148：中台合同已建，越权会 403）
        n1 = len(calls)
        st = {d: tc.get(f"/api/v1/public/mp/{d}").json().get("status") for d in MP_DATASETS}
        mp_calls = calls[n1:]
        check("二期六个数据集按中台规则取数都成功（没有 403）", set(st.values()) == {"ok"}, st)
        check("二期数据集也只带小程序的 Key", mp_calls and {c["key"] for c in mp_calls} == {MP_KEY}, mp_calls[:2])
        check("二期数据集请求的视图和字段都在套餐里",
              all(set(c["fields"]) <= set((g.get(c["service"]) or {}).get(c["view"]) or ()) for c in mp_calls),
              [c for c in mp_calls if not set(c["fields"]) <= set((g.get(c["service"]) or {}).get(c["view"]) or ())][:2])

        # 网页请求：从不带小程序 Key
        n2 = len(calls)
        w = {pg: free.get(f"/api/v1/{pg}").json() for pg in ("overview", "calendar")}
        wa = {pg: adm.get(f"/api/v1/{pg}").json() for pg in ("industries", "industries?idx_type=概念板块", "themes")}
        web_calls = calls[n2:]
        check("网页请求从不带小程序的 Key", web_calls and MP_KEY not in {c["key"] for c in web_calls})
        check("网页免费档请求带免费档的 Key", FREE_KEY in {c["key"] for c in web_calls})

        # 显示值和网页同一可见日一致
        D = lambda b: b.get("data") or {}            # 出错的响应没有 data，按空处理，让检查失败而不是中断
        po, wo = D(bodies["overview"]), D(w["overview"])
        check("总览：上涨、下跌家数，上涨占比，成交额和网页一致",
              all(po.get(k) == wo.get(k) for k in ("up_count", "down_count", "up_ratio", "turnover_yi"))
              and bodies["overview"].get("trade_date") == w["overview"].get("trade_date"),
              {k: (po.get(k), wo.get(k)) for k in ("up_count", "down_count", "up_ratio", "turnover_yi")})
        for pg in ("industries", "industries?idx_type=概念板块"):
            pi = [(i["sector_code"], i["sector_name"], i["sector_return"]) for i in D(bodies[pg]).get("items") or []]
            # 行业板块：网页（登录后）照旧给全部层级，公开接口只给一级（ZS-152），所以和网页的一级部分比
            wi = [(i["sector_code"], i["sector_name"], i["sector_return"]) for i in D(wa[pg]).get("items") or []
                  if pg != "industries" or i.get("level") == 1]
            check(f"行业（{pg}）：板块名和当日涨跌幅和网页一致、顺序相同（行业板块只比一级）", pi == wi and len(pi) > 0, (pi[:2], wi[:2]))
        names = [i["sector_name"] for i in D(bodies["industries"]).get("items") or []]
        wall = D(wa["industries"]).get("items") or []
        check("（ZS-152）公开行业板块只有东财一级：没有二级、三级（白酒Ⅱ、白酒Ⅲ），网页登录后仍有全部层级",
              len(names) == 5 and not any(n.endswith(("Ⅱ", "Ⅲ")) for n in names)
              and {i.get("level") for i in wall} == {1, 2, 3}, (names, sorted({i.get("level") for i in wall}, key=str)))
        check("（ZS-152）概念板块不受层级筛选影响", len(D(bodies["industries?idx_type=概念板块"]).get("items") or []) == 3)
        check("行业：公开接口只有代码、名称、当日涨跌幅三列",
              all(set(i) == {"sector_code", "sector_name", "sector_return"} for i in D(bodies["industries"]).get("items") or [])) and bool(D(bodies["industries"]).get("items"))
        ps, ws = D(bodies["themes"]).get("structure") or {}, D(wa["themes"]).get("structure") or {}
        lad = json.loads((fx / "public-theme-limit-stats.json").read_text())[f"ladder|{DAY}|"]["rows"]
        check("涨停跌停：跌停、炸板家数和网页一致", ps.get("limit_down_count") == ws.get("limit_down_count") is not None
              and ps.get("broken_board_count") == ws.get("broken_board_count"), (ps, ws))
        check("涨停家数 = 连板梯队各档相加", ps.get("limit_up_count") == sum(t["count"] for t in lad), (ps, lad))
        check("涨停跌停：公开接口没有梯队明细和个股名单", bool(ps) and set(D(bodies["themes"])) <= {"structure", "detail_locked"}
              and set(ps) == {"limit_up_count", "broken_board_count", "limit_down_count"}, D(bodies["themes"]))
        # 日历（ZS-148）：小程序改用中台 macro-overview/calendar，和网页不再同源；显示值和夹具逐条一致，「其他」不显示
        pe = D(bodies["calendar"]).get("events") or []
        src_ev = next(v for k, v in json.loads((fx / "public-macro-overview.json").read_text()).items()
                      if k.startswith("calendar|"))["rows"]
        cols = (("event_date", "date"), ("event_time", "time"), ("country", "country"), ("category", "category"),
                ("title", "title"), ("previous_value", "previous_value"), ("actual_value", "actual_value"))
        from insight_api.mp_datasets import stock_code_hits
        want = [tuple(e.get(t) for _, t in cols) for e in src_ev
                if e["category"] in ("宏观事件", "行业事件") and not stock_code_hits(e["title"])]
        check("日历：日期、时间、国家、类别、标题、前值、公布值和中台一致，「其他」和标题带股票代码的不显示",
              [tuple(e.get(o) for o, _ in cols) for e in pe] == want and len(pe) == 6, (pe[:2], want[:2]))
        check("日历窗口照常给出", (D(bodies["calendar"]).get("window") or {}).get("start_date") is not None,
              D(bodies["calendar"]).get("window"))

        # 路由日志与路由层：public 走 miniprogram，不看路由表
        db = sqlite3.connect(os.environ["INSIGHT_DB_PATH"])
        rows = db.execute("SELECT DISTINCT account, rule_version FROM upstream_route_log WHERE role_at_request='public'").fetchall()
        check("路由日志：public 的取数账号都是 miniprogram，不记路由版本", rows == [("miniprogram", None)], rows)
        rows = db.execute("SELECT DISTINCT account FROM upstream_route_log WHERE role_at_request='free'").fetchall()
        check("路由日志：网页免费档的取数账号是 insight-free", rows == [("insight-free",)], rows)
        ctx = RequestContext(request_id="t", user_id=0, end_user_ref="a", role="public", client="public")
        pol2 = copy.deepcopy(pol)
        pol2["routes"]["free"] = "insight-svip"
        submit(adm, pol2, "free 改路由")
        res = app.state.upstream._router.resolve("public-x", ctx)
        check("free 改了路由，public 仍然走 miniprogram（不跟随 free）", res[1] == "miniprogram" and res[0] == MP_KEY,
              res[1])
        submit(adm, pol, "改回")

        # 缓存不串
        up = app.state.upstream
        # 共用的服务：总览的涨跌家数（public-market-participation/breadth），网页和小程序都取
        shared = "public-market-participation"
        acc_of = {k.split("|", 1)[0] for k in up._cache if shared in k}
        check("上游缓存：同一服务，小程序和免费档各一条，按账号分开", {"miniprogram", "insight-free"} <= acc_of, acc_of)
        from insight_api.mp_datasets import CALENDAR, DATASETS
        asked = {",".join(fs) for fs in sys.modules["insight_api.mp_pages"].MP_FIELDS.values()} | {
            ",".join(p.fields) for p in [CALENDAR] + [p for d in DATASETS.values() for p in d.parts]}
        check("上游缓存：小程序账号的缓存条目只含小程序请求的字段",
              all(json.loads(k.split("|", 3)[3]).get("fields") in asked for k in up._cache if k.startswith("miniprogram|")),
              [k for k in up._cache if k.startswith("miniprogram|")
               and json.loads(k.split("|", 3)[3]).get("fields") not in asked][:3])
        up._cache.clear()
        up._cache_bytes = 0
        main._public_cache.clear()
        app.state.gate.limiter._hits.clear()
        n3 = len(calls)
        tc.get("/api/v1/public/overview")
        free.get("/api/v1/overview")
        seq = [c["key"] for c in calls[n3:] if (c["service"], c["view"]) == (shared, "breadth")]
        check("先公开后网页：网页没有拿小程序的缓存，自己向上游取一次", seq == [MP_KEY, FREE_KEY], seq)
        up._cache.clear()
        up._cache_bytes = 0
        main._public_cache.clear()
        n4 = len(calls)
        free.get("/api/v1/overview")
        tc.get("/api/v1/public/overview")
        seq = [c["key"] for c in calls[n4:] if (c["service"], c["view"]) == (shared, "breadth")]
        check("先网页后公开：公开接口没有拿免费档的缓存，自己向上游取一次", seq == [FREE_KEY, MP_KEY], seq)
        check("公开响应缓存的键带小程序账号", main._public_cache and all(json.loads(k)[0] == "miniprogram"
                                                          for k in main._public_cache), list(main._public_cache)[:1])

        # 已下线的公开接口
        for u in ("participation", "supplement/index_overview", "supplement/pool_counts"):
            check(f"小程序不用的公开接口 404：{u}", tc.get(f"/api/v1/public/{u}").status_code == 404)
        check("网页的参与度和补充数据不受影响", free.get("/api/v1/supplement/index_overview").status_code in (200, 403)
              and adm.get("/api/v1/participation").status_code == 200)

        # 策略校验
        cur = adm.get("/api/v1/admin/policy/catalog").json()
        bad = copy.deepcopy(pol)
        bad["routes"]["public"] = "insight-free"
        r = submit(adm, bad)
        check("策略：public 路由到 insight-free → 422", r.status_code == 422, r.text[:160])
        bad = copy.deepcopy(pol)
        bad["routes"]["free"] = "miniprogram"
        r = submit(adm, bad)
        check("策略：free 路由到 miniprogram → 422", r.status_code == 422, r.text[:160])
        bad = copy.deepcopy(pol)
        bad["roles"]["public"]["pages"]["themes"] = MP_TICKS["themes"] + ["themes.themes.highest_tier"]
        r = submit(adm, bad)
        check("策略：给 public 勾套餐外的指标（题材最高连板）→ 422", r.status_code == 422 and "miniprogram" in r.text, r.text[:200])
        acc = cur["accounts"]
        check("配置页：miniprogram 列在账号里、标为只给 public", acc.get("miniprogram", {}).get("public_only") is True
              and not any(v.get("public_only") for k, v in acc.items() if k != "miniprogram"), sorted(acc))
        bl = acc.get("miniprogram", {}).get("blocked") or {}
        check("配置页：miniprogram 不可选的有题材统计，没有涨停家数（按梯队相加算）",
              "themes.themes.highest_tier" in bl and "themes.structure.limit_up_count" not in bl
              and "themes.structure.ladder" in bl, [k for k in bl if k.startswith("themes.")])


# ------------------------------------------------------------------ 小程序没有调用下线的接口
def verify_miniprogram_calls():
    pat = re.compile(r"participation|supplement|index_overview|pool_counts")
    src = [str(p.relative_to(ROOT)) for p in (ROOT / "miniprogram/src").rglob("*")
           if p.is_file() and p.suffix in (".vue", ".js") and p.name != "docs.js" and pat.search(p.read_text(encoding="utf-8"))]
    check("小程序源码不调用参与度和补充数据接口", not src, src)
    mp = ROOT / "miniprogram"
    if not (mp / "node_modules").exists():
        check("小程序构建产物检查（跳过：没有 miniprogram/node_modules）", False, "跳过")
        return
    r = subprocess.run(["npm", "run", "build:mp-weixin"], cwd=mp, capture_output=True, text=True, timeout=300)
    out = mp / "dist/build/mp-weixin"
    hits = [str(p.relative_to(out)) for p in out.rglob("*") if p.is_file() and p.suffix in (".js", ".json", ".wxml")
            and pat.search(p.read_text(encoding="utf-8", errors="ignore"))]
    check("小程序 mp-weixin 现场构建成功，产物里没有参与度和补充数据接口", r.returncode == 0 and not hits,
          (r.returncode, hits, r.stderr[-200:]))


def main():
    verify_static()
    verify_unconfigured()
    verify_configured()
    verify_miniprogram_calls()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
