"""ZS-148 小程序二期对齐数据中台 DA-224 二期合同（中台 main b1d52f0d9）。

- 六个数据集和日历只向上游要页面显示的字段，视图和字段都在 miniprogram-v1 里（模拟中台：越权整视图 403）；
- 品种白名单：商品只放 LME 铜、COMEX 黄金、NYMEX 原油、上海金、美元兑人民币；美国只放 CPI、失业率、非农、美债 10 年和 2 年、
  联储目标利率上限；LME 铝、COMEX 铜和白银、EIA 现货、联邦基金有效利率不出现；
- 上海金和汇率的涨跌幅按 value / previous_value − 1 现算，上期值为空、为 0 或不是数时给 null（页面显示「—」）；
- 境外市场代码换成页面分组（港股、美股、日韩）；美国的利率行没有所属期，带数据日期；
- 日历改用 public-macro-overview/calendar：scope 按 mp_datasets 的开关，只显示宏观事件和行业事件，不再按标题关键词过滤，
  不套 21:30（事件是未来的发布）；网页日历不变；
- 涨停夹具改成和生产一致：09-08 72、09-09 48（梯队相加和 tier_counts 相加一致）。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_verify_zs148_mp_contract.py   （临时 SQLite + 夹具，不连上游）
"""
import importlib.util
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec147 = importlib.util.spec_from_file_location("zs147", ROOT / "scripts/sandbox/2026-12-02_verify_zs147_mp_account.py")
zs147 = importlib.util.module_from_spec(_spec147)
_spec147.loader.exec_module(zs147)
make_app, MP_KEY, FREE_KEY = zs147.make_app, zs147.MP_KEY, zs147.FREE_KEY
RESULTS = []
SH = timezone(timedelta(hours=8))

# 每处来源向上游要的字段（页面显示的）：同 ZS-147 的 B
EXPECT_FIELDS = {
    ("cn_index", "public-market-index-position", "overview"): {"date", "index_code", "index_name", "close", "return_1d_pct"},
    ("global_index", "public-global-markets", "indices"): {"date", "index_code", "index_name", "market", "close", "change_pct",
                                                           "change_20d_pct"},
    ("global_trend", "public-global-markets", "index-history"): {"date", "index_code", "close"},
    ("us_sector_etf", "public-global-markets", "us-sectors"): {"date", "sector_code", "sector_name", "change_pct", "change_20d_pct"},
    ("us_theme_etf", "public-global-markets", "us-themes"): {"date", "theme_code", "theme_name", "change_pct", "change_20d_pct"},
    ("commodity_fx", "public-global-markets", "commodities"): {"date", "commodity_code", "commodity_name", "unit", "close", "change_pct",
                                                               "change_20d_pct"},
    ("commodity_fx", "public-macro-overview", "markets"): {"date", "indicator_code", "indicator_name", "unit", "value", "previous_value",
                                                          "change_20d_pct"},
    ("cn_macro", "public-macro-overview", "china"): {"indicator_code", "indicator_name", "period", "value", "previous_value", "unit"},
    ("us_macro", "public-macro-overview", "us"): {"indicator_code", "indicator_name", "period", "value", "previous_value", "unit"},
    ("us_macro", "public-macro-overview", "markets"): {"date", "indicator_code", "indicator_name", "value", "previous_value", "unit"},
}
CAL_FIELDS = {"date", "time", "country", "category", "title", "previous_value", "actual_value"}


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


def at(text):
    t = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=SH).astimezone(timezone.utc)
    return lambda: t


# ------------------------------------------------------------------ 静态
def verify_static():
    from insight_api import mp_datasets as M
    got = {(d.key, p.service, p.view): set(p.fields) for d in M.DATASETS.values() for p in d.parts}
    check("每处来源只要页面显示的字段（字段表逐条对照）", got == EXPECT_FIELDS,
          {k: sorted(v ^ EXPECT_FIELDS.get(k, set())) for k, v in got.items() if v != EXPECT_FIELDS.get(k)})
    g = zs147.grants()
    out = [f"{s}/{v}/{f}" for (_, s, v), fs in got.items() for f in fs if f not in set((g.get(s) or {}).get(v) or ())]
    out += [f"calendar/{f}" for f in M.CALENDAR.fields if f not in set(g["public-macro-overview"]["calendar"])]
    check("请求字段全部在 miniprogram-v1 里（upstream-scope.json 按中台 b1d52f0d9）", not out, out)
    check("upstream-scope.json：两个新服务的全部视图都在小程序套餐里",
          set(g.get("public-global-markets") or {}) == {"indices", "index-history", "us-sectors", "us-themes", "commodities"}
          and set(g.get("public-macro-overview") or {}) == {"china", "us", "markets", "calendar"})
    only = {(d.key, p.view): set(p.only or ()) for d in M.DATASETS.values() for p in d.parts}
    check("商品白名单：COMEX 金银铜、LME 铜铝、NYMEX 原油（改版 12-03）；上海金、美元兑人民币",
          only[("commodity_fx", "commodities")] == {"GC", "SI", "HG", "CAD", "AHD", "CL"} and only[("commodity_fx", "markets")] == {"SGE_GOLD", "USDCNY"})
    check("美国白名单：CPI、失业率、非农；美债 10 年、2 年和联储目标利率上限（不放 EFFR）",
          only[("us_macro", "us")] == {"US_CPI_YOY", "US_UNEMPLOYMENT", "US_NFP"}
          and only[("us_macro", "markets")] == {"US_10Y", "US_2Y", "US_FED_TARGET_HIGH"})
    check("中国宏观白名单含社融", "CN_TSF" in only[("cn_macro", "china")] and len(only[("cn_macro", "china")]) == 7)
    check("日历：只要页面显示的字段（不要 ai_curated、influential、consensus_value）",
          (M.CALENDAR.service, M.CALENDAR.view) == ("public-macro-overview", "calendar") and set(M.CALENDAR.fields) == CAL_FIELDS)
    check("日历：显示范围开关集中在 mp_datasets，先按 influential；只显示宏观事件和行业事件",
          M.CALENDAR_SCOPE == "influential" and set(M.CALENDAR_CATEGORIES) == {"宏观事件", "行业事件"})
    check("（自检）上期值为空、为 0、不是数时不算涨跌幅；正常时按 value/previous−1",
          M._change(612.5, None) is None and M._change(612.5, 0) is None and M._change(612.5, "") is None
          and M._change(None, 1.0) is None and abs(M._change(110, 100) - 10.0) < 1e-9)
    main_src = (ROOT / "backend/insight_api/main.py").read_text(encoding="utf-8")
    check("按标题关键词过滤的临时做法已去掉", "PUBLIC_CALENDAR_DROP" not in main_src)
    # 小程序改版（12-03）：宏观并进全球页，日历单独一页
    vue = (ROOT / "miniprogram/src/pages/global/index.vue").read_text(encoding="utf-8")
    cal = (ROOT / "miniprogram/src/pages/calendar/index.vue").read_text(encoding="utf-8")
    check("小程序：宏观标签有所属期写所属期，没有就写数据日期；日历显示事件类别",
          "x.period || x.date" in vue and "e.category" in cal)
    lad = json.loads((ROOT / "backend/fixtures/public-theme-limit-stats.json").read_text(encoding="utf-8"))
    pool = json.loads((ROOT / "backend/fixtures/public-limit-pool-structure.json").read_text(encoding="utf-8"))
    sums = {d: sum(r["count"] for r in lad[f"ladder|{d}|"]["rows"]) for d in ("2026-09-08", "2026-09-09")}
    tiers = {d: sum(t["count"] for t in pool[f"current|{d}|"]["rows"][0]["tier_counts"]) for d in sums}
    check("涨停夹具和生产一致：09-08 72、09-09 48，梯队相加和 tier_counts 相加相同",
          sums == tiers == {"2026-09-08": 72, "2026-09-09": 48}, (sums, tiers))


# ------------------------------------------------------------------ 接口
def verify_http():
    from fastapi.testclient import TestClient
    fx = zs147.mp_fixture_dir()
    app = make_app(INSIGHT_FIXTURE_DIR=str(fx), INSIGHT_UPSTREAM_API_KEY_FREE=FREE_KEY, INSIGHT_MP_UPSTREAM_API_KEY=MP_KEY,
                   INSIGHT_PUBLIC_PAGES="overview,participation,industries,themes,history,calendar")
    main = sys.modules["insight_api.main"]
    with TestClient(app, base_url="http://testserver") as tc:
        calls = zs147.install_platform(app, zs147.grants())
        adm, free = zs147.admin_and_free(tc)
        zs147.submit(adm, zs147.base_policy(adm))
        app.state.upstream.clock = at("2026-12-02 22:00")

        def get(d):
            app.state.gate.limiter._hits.clear()
            r = tc.get(f"/api/v1/public/mp/{d}")
            return r.json() if r.status_code == 200 else {"_code": r.status_code}

        n0 = len(calls)
        body = {d: get(d) for d in ("global_index", "us_sector_etf", "us_theme_etf", "commodity_fx", "cn_macro", "us_macro")}
        check("五个境外和宏观数据集按中台规则取数都成功（没有 403）",
              all(b.get("status") == "ok" for b in body.values()), {k: b.get("status", b.get("_code")) for k, b in body.items()})
        check("取数只带小程序的 Key", {c["key"] for c in calls[n0:]} == {MP_KEY})
        rows = {k: b.get("rows") or [] for k, b in body.items()}

        n1 = len(calls)
        tr = get("global_trend").get("rows") or []
        hist_calls = [c for c in calls[n1:] if c["view"] == "index-history"]
        check("全球指数走势：11 个指数各请求一次 index-history，只要 date、index_code、close",
              len(hist_calls) == 11 and all(set(c["fields"]) == {"date", "index_code", "close"} for c in hist_calls), hist_calls[:1])
        by = {}
        for x in tr:
            by.setdefault(x["code"], []).append(x)
        check("全球指数走势：每个指数 20 个交易日，白名单外的品种被丢掉，最后一天是该市场最新收盘日",
              sorted(by) == sorted(["HSI", "HSTECH", "HSCEI", "DJI", "SPX", "IXIC", "NDX", "SOX", "NBI", "N225", "KS11"])
              and all(len(v) == 20 for v in by.values()) and by["HSI"][-1]["date"] == "2026-12-02"
              and all(set(x) == {"date", "code", "close", "unit"} for x in tr), {k: len(v) for k, v in by.items()})

        g = rows["global_index"]
        check("境外指数：市场代码换成页面分组（港股、美股、日韩，日韩含日经和韩国综合）",
              {x["code"]: x["market"] for x in g} == {"HSI": "港股", "HSTECH": "港股", "HSCEI": "港股", "DJI": "美股", "SPX": "美股",
                                                    "IXIC": "美股", "NDX": "美股", "SOX": "美股", "NBI": "美股", "N225": "日韩", "KS11": "日韩"}, [(x["code"], x["market"]) for x in g])
        check("美股行业：11 只，带 ETF 代码、行业名、当日和近 20 日涨跌幅，单位 %",
              len(rows["us_sector_etf"]) == 11 and all(set(x) == {"date", "code", "name", "change_pct", "change_20d_pct", "unit"}
                                                    and x["unit"] == "%"
                                                    for x in rows["us_sector_etf"]), rows["us_sector_etf"][:1])

        check("美股 ETF：25 只主题 ETF（用户 12-04 清单），字段同美股行业，代码带 .US，单位 %",
              len(rows["us_theme_etf"]) == 25 and all(set(x) == {"date", "code", "name", "change_pct", "change_20d_pct", "unit"}
                                                   and x["unit"] == "%" and x["code"].endswith(".US") for x in rows["us_theme_etf"]),
              rows["us_theme_etf"][:1])
        cf = {x["code"]: x for x in rows["commodity_fx"]}
        check("商品和汇率：外盘 6 个（金银、两种铜、铝、原油）、上海金、美元兑人民币（EIA 现货被过滤）",
              sorted(cf) == sorted(["CAD", "AHD", "HG", "GC", "SI", "CL", "USDCNY", "SGE_GOLD"]), list(cf))
        check("商品和汇率：每行有名称、日期、收盘、单位、涨跌幅，没有上期值；8 项都带近 20 日涨跌（上海金、汇率 DA-225 起）",
              all(set(x) == {"date", "code", "name", "unit", "close", "change_pct", "change_20d_pct"} for x in cf.values())
              and cf.get("GC", {}).get("change_20d_pct") == 3.0
              and cf.get("USDCNY", {}).get("change_20d_pct") == -0.15 and cf.get("SGE_GOLD", {}).get("change_20d_pct") == -9.35,
              {k: cf.get(k, {}).get("change_20d_pct") for k in ("GC", "USDCNY", "SGE_GOLD")})
        check("外盘：涨跌幅直接用中台给的", cf.get("CAD", {}).get("change_pct") == 0.9 and cf.get("GC", {}).get("unit") == "美元/盎司")
        sge, fxr = cf.get("SGE_GOLD", {}), cf.get("USDCNY", {})
        check("上海金、汇率：涨跌幅 = value / previous_value − 1（%），保留两位（ZS-156，和中台口径一致）",
              sge.get("change_pct") == round((612.5 / 610.8 - 1) * 100, 2)
              and fxr.get("change_pct") == round((7.1032 / 7.1011 - 1) * 100, 2) and sge.get("close") == 612.5, (sge, fxr))

        cn = {x["code"]: x for x in rows["cn_macro"]}
        check("中国宏观：7 个指标含社融，每个只留最新一期",
              len(cn) == 7 and len(rows["cn_macro"]) == 7 and cn.get("CN_CPI_YOY", {}).get("period") == "2026-10"
              and cn.get("CN_TSF", {}).get("unit") == "亿元", list(cn))
        us = {x["code"]: x for x in rows["us_macro"]}
        check("美国：CPI、失业率、非农、美债 10 年和 2 年、联储目标利率上限，没有 EFFR、WTI 现货",
              list(us) == ["US_CPI_YOY", "US_UNEMPLOYMENT", "US_NFP", "US_10Y", "US_2Y", "US_FED_TARGET_HIGH"], list(us))
        check("美国：CPI 这类按所属期，利率按数据日期（页面标签用这个日期）",
              us.get("US_NFP", {}).get("period") == "2026-10" and "date" not in us.get("US_NFP", {})
              and us.get("US_10Y", {}).get("date") == "2026-12-01" and "period" not in us.get("US_10Y", {})
              and us.get("US_FED_TARGET_HIGH", {}).get("name") == "联储目标利率上限", (us.get("US_NFP"), us.get("US_10Y")))

        # 上期值为空、为 0：不算出异常值，给 null（页面显示「—」）
        path = fx / "public-macro-overview.json"
        orig = path.read_text(encoding="utf-8")
        data = json.loads(orig)
        for r in data["markets|2026-12-02|"]["rows"]:
            if r["indicator_code"] == "SGE_GOLD":
                r["previous_value"] = None
            if r["indicator_code"] == "USDCNY":
                r["previous_value"] = 0
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        app.state.upstream._cache.clear()
        app.state.upstream._cache_bytes = 0
        main._public_cache.clear()
        b = get("commodity_fx")
        cf2 = {x["code"]: x for x in b.get("rows") or []}
        check("上期值为空：涨跌幅为 null，行照常显示", "SGE_GOLD" in cf2 and cf2["SGE_GOLD"]["change_pct"] is None
              and cf2["SGE_GOLD"]["close"] == 612.5, cf2.get("SGE_GOLD"))
        check("上期值为 0：涨跌幅为 null，不出现无穷大或异常值", "USDCNY" in cf2 and cf2["USDCNY"]["change_pct"] is None,
              cf2.get("USDCNY"))
        check("（前提）夹具改动确实生效", b.get("status") == "ok" and cf2.get("CAD", {}).get("change_pct") == 0.9, b.get("status"))
        path.write_text(orig, encoding="utf-8")

        # 日历：21:30 之前也给全部窗口内事件（不套上限），按类别显示
        app.state.upstream.clock = at("2026-12-02 21:00")
        app.state.upstream._cache.clear()
        app.state.upstream._cache_bytes = 0
        main._public_cache.clear()
        app.state.gate.limiter._hits.clear()
        n1 = len(calls)
        records = []

        class Grab(logging.Handler):
            def emit(self, rec):
                records.append(rec)
        lg = logging.getLogger("insight_api.mp_pages")
        grab = Grab(level=logging.WARNING)
        lg.addHandler(grab)
        cal = tc.get("/api/v1/public/calendar").json()
        lg.removeHandler(grab)
        cc = [c for c in calls[n1:] if c["service"] == "public-macro-overview"]
        check("日历：只向 macro-overview/calendar 要页面显示的字段，带小程序 Key",
              len(cc) == 1 and cc[0]["view"] == "calendar" and set(cc[0]["fields"]) == CAL_FIELDS and cc[0]["key"] == MP_KEY, cc)
        check("日历：不再请求旧的 forward-risk-events", not [c for c in calls[n1:] if c["service"] == "public-forward-risk-events"])
        ev = (cal.get("data") or {}).get("events") or []
        check("日历：只有宏观事件和行业事件，「其他」不显示", [e.get("category") for e in ev]
              == ["宏观事件", "行业事件", "宏观事件", "宏观事件", "行业事件", "宏观事件"], [(e.get("category"), e.get("title")) for e in ev])
        check("日历：21:30 前也给窗口内全部事件（事件是未来的发布，不套上限）", len(ev) == 6 and ev[0]["event_date"] == "2026-12-03")
        check("日历：每条有日期、时间、国家、类别、标题、前值、公布值，没有预期值和有影响力标记",
              all(set(e) == {"event_date", "event_time", "country", "category", "title", "previous_value", "actual_value"} for e in ev),
              ev[:1])
        src_titles = [r["title"] for k, v in json.loads((fx / "public-macro-overview.json").read_text()).items()
                      if k.startswith("calendar|") for r in v["rows"]]
        coded = [t for t in src_titles if "300750.SZ" in t]
        check("日历：夹具里标题带股票代码的行业事件不出现在公开接口输出里（网关整条丢掉）",
              coded and not any("300750" in str(e) for e in ev) and "300750" not in json.dumps(cal, ensure_ascii=False), coded)
        msgs = [r.getMessage() for r in records]
        check("日历：丢掉时日志记一条，只有事件日期和类别，不记标题",
              len(msgs) == 1 and "2026-12-10" in msgs[0] and "行业事件" in msgs[0]
              and "宁德" not in msgs[0] and "300750" not in msgs[0], msgs)
        from insight_api import mp_datasets as M
        check("日历：网关和检查共用同一份股票代码规则（mp_datasets.stock_code_hits）",
              sys.modules["insight_api.mp_pages"].stock_code_hits is M.stock_code_hits
              and "stock_code_hits" in (ROOT / "scripts/sandbox/2026-12-02_verify_zs146_mp.py").read_text(encoding="utf-8")
              and "TITLE_CODE" not in (ROOT / "scripts/sandbox/2026-12-02_verify_zs146_mp.py").read_text(encoding="utf-8"))
        w = (cal.get("data") or {}).get("window") or {}
        check("日历窗口：从今天起 14 天", w.get("start_date") == "2026-12-02" and w.get("end_date") == "2026-12-15", w)

        # 范围开关：请求参数跟着 mp_datasets 走
        mp = sys.modules["insight_api.mp_pages"]
        raw = {}
        orig_fetch = app.state.upstream.fetch

        async def spy(service, params=None, max_rows=None, **kw):
            raw.setdefault(service, params)
            return await orig_fetch(service, params, max_rows, **kw)
        app.state.upstream.fetch = spy
        app.state.upstream._cache.clear()
        app.state.upstream._cache_bytes = 0
        main._public_cache.clear()
        app.state.gate.limiter._hits.clear()
        tc.get("/api/v1/public/calendar")
        app.state.upstream.fetch = orig_fetch
        p = raw.get("public-macro-overview") or {}
        check("日历：请求带 scope=influential、window_days=14（开关在 mp_datasets）",
              p.get("scope") == mp.CALENDAR_SCOPE == "influential" and p.get("window_days") == "14", p)

        # 网页日历不变
        n2 = len(calls)
        r = free.get("/api/v1/calendar")
        web = {c["service"] for c in calls[n2:]}
        check("网页日历不变：仍用 forward-risk-events，不用小程序的 macro-overview",
              r.status_code == 200 and "public-forward-risk-events" in web and "public-macro-overview" not in web, web)


def main():
    verify_static()
    verify_http()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
