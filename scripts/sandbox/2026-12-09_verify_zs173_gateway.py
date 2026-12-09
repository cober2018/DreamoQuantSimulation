"""ZS-173 网关侧（1A：R8、R10、R11；1D：二档字段先带上请求）的验证。假上游 + 本机 fixture 网关，不连生产。

1. R10 指数位置：index_overview 多要 valuation_position_5y_pct；中台拒绝（4xx）时去掉它再取一次；
   两个估值字段只给有 page.participation 的账号（VIP 起），其余账号返回里整列去掉。
2. 1D 二档字段：facts 带 9 个、series 带 4 个一起请求；中台还没开放被拒时退回原字段清单，页面照常、新字段为空；
   开放以后原样透传。5xx 不退回（照旧报错）。新键名都不命中网关的禁止键守卫。
3. R11 登录后的外围和宏观 /api/v1/markets/{dataset}：要登录（VIP 起）；指数走势 60 个交易日；
   us_macro 只留经济指标，利率三行在 macro_markets 里且带近 20 日变化；公开接口的 us_macro 不变（小程序照旧）。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-09_verify_zs173_gateway.py
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update({"INSIGHT_DATA_MODE": "fixture", "INSIGHT_ENV": "development", "INSIGHT_AUTH_MODE": "off",
                   "INSIGHT_DB_PATH": str(Path(tempfile.mkdtemp()) / "zs173.db"),
                   "INSIGHT_MP_UPSTREAM_API_KEY": "fixture-local"})

from insight_api import public_modules as pm, supplement as sup, mp_datasets as md  # noqa: E402
from insight_api.content_scope import FORBIDDEN_KEY_RE  # noqa: E402
from insight_api.upstream import FetchResult, UpstreamError  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:200]))


class FakeUp:
    """按 (服务, 视图) 返回预置行；请求的字段里有 reject 中的任何一个就按 status 拒绝。记录每次请求的字段。"""
    data_mode = "fixture"

    def __init__(self, rows, reject=(), status=403):
        self.rows, self.reject, self.status, self.calls = rows, set(reject), status, []

    async def fetch(self, service_key, params=None, max_rows=None, **kw):
        fields = (params or {}).get("fields", "").split(",")
        self.calls.append(fields)
        if self.reject & set(fields):
            raise UpstreamError(f"{service_key} 返回 HTTP {self.status}", self.status)
        key = (service_key, (params or {}).get("view"))
        return FetchResult(rows=[{k: v for k, v in r.items() if k in fields} for r in self.rows.get(key, [])],
                           meta={"trade_date": "2026-12-08"})


async def main():
    # ---- 1. R10 ----
    idx = {("public-market-index-position", "overview"): [
        {"date": "2026-12-08", "index_code": "000300.SH", "index_name": "沪深300", "close": 3989.12, "return_1d_pct": -0.41,
         "return_20d_pct": 2.15, "drawdown_pct": -3.62, "valuation": 13.05, "valuation_position_5y_pct": 68.4}]}
    up = FakeUp(idx)
    got = await sup.load(up, "index_overview", None)
    check("1a 指数位置带上近 5 年市盈率分位", got["rows"][0]["valuation_position_5y_pct"] == 68.4 and len(up.calls) == 1, got)
    up = FakeUp(idx, reject={"valuation_position_5y_pct"})
    got = await sup.load(up, "index_overview", None)
    check("1b 中台拒绝新字段（403）时去掉它再取一次：指数一览照常，这一列为空",
          len(up.calls) == 2 and "valuation_position_5y_pct" not in up.calls[1] and got["rows"][0]["close"] == 3989.12
          and got["rows"][0]["valuation_position_5y_pct"] is None, (up.calls, got))
    up = FakeUp(idx, reject={"close"})
    got = await sup.load(up, "index_overview", None)
    check("1c 去掉新字段后还被拒：照旧标「暂不可用」，不无限重试", got["rows"] is None and len(up.calls) == 2, (up.calls, got))
    rows = [{"index_code": "000300.SH", "close": 1, "valuation": 13.0, "valuation_position_5y_pct": 68.4}]
    free = sup.strip_fields("index_overview", rows, lambda p: p in ("page.overview", "page.calendar"))
    vip = sup.strip_fields("index_overview", rows, lambda p: True)
    check("1d 免费档返回里没有两个估值字段（整列去掉），VIP 起都有",
          "valuation" not in free[0] and "valuation_position_5y_pct" not in free[0] and free[0]["close"] == 1
          and vip[0]["valuation_position_5y_pct"] == 68.4, (free, vip))
    check("1e 其他补充视图不受影响（没有 field_perms 时原样返回）",
          sup.strip_fields("index_history", [{"valuation": 1}], lambda p: False) == [{"valuation": 1}])

    # ---- 2. 1D 二档字段 ----
    tier2 = {"di_change_5d": 0.0812, "strong_member_count": 7, "trading_heat_pctile_60d": 0.8833, "trading_heat_level": "hot",
             "trading_heat_warming_up": False, "rotation_quadrant": "leading", "rotation_strength_score": 1.2041,
             "rotation_momentum_score": 0.3377, "top_member_drop_state": "ok"}
    fact = {"industry_code": "BK1027", "industry_name": "小金属", "idx_type": "行业板块", "level": 2, "sector_return": 0.01, **tier2}
    facts = {("public-industry-review", "facts"): [fact]}
    up = FakeUp(facts)
    out = await pm.industries(up, None, "行业板块")
    it = out["data"]["items"][0]
    check("2a 中台开放以后：二档 9 个字段原样透传（键名照契约），层级照旧",
          all(it.get(k) == v for k, v in tier2.items()) and it["level"] == 2 and len(up.calls) == 1, it)
    up = FakeUp(facts, reject=set(pm.INDUSTRY_TIER2_FIELDS))
    out = await pm.industries(up, None, "行业板块")
    it = out["data"]["items"][0]
    check("2b 中台还没开放（整条 403）：退回原字段清单，行业页照常，二档字段都是空",
          len(up.calls) == 2 and not set(pm.INDUSTRY_TIER2_FIELDS) & set(up.calls[1]) and it["sector_name"] == "小金属"
          and all(it[k] is None for k in pm.INDUSTRY_TIER2_FIELDS), (up.calls[1][:3], it))
    up = FakeUp(facts, reject=set(pm.INDUSTRY_TIER2_FIELDS), status=502)
    try:
        await pm.industries(up, None, "行业板块")
        check("2c 上游 5xx 不退回、照旧报错（不把故障当成没开放）", False)
    except UpstreamError:
        check("2c 上游 5xx 不退回、照旧报错（不把故障当成没开放）", len(up.calls) == 1, up.calls)
    srow = {"trade_date": "2026-12-08", "sector_return": 0.01, "di": 0.6, "di_change_5d": 0.08, "rotation_quadrant": "leading",
            "rotation_strength_score": 1.2, "rotation_momentum_score": 0.3}
    series = {("public-industry-review", "series"): [srow]}
    up = FakeUp(series)
    pts = (await pm.industry_series(up, "BK1027", None, 5))["data"]["points"]
    check("2d 板块序列带上 4 个二档字段", pts[0]["rotation_quadrant"] == "leading" and pts[0]["di_change_5d"] == 0.08, pts)
    up = FakeUp(series, reject=set(pm.SERIES_TIER2_FIELDS))
    pts = (await pm.industry_series(up, "BK1027", None, 5))["data"]["points"]
    check("2e 序列的二档字段被拒时退回，序列照常", len(up.calls) == 2 and pts[0]["di"] == 0.6 and pts[0]["rotation_quadrant"] is None, pts)
    keys = [*pm.INDUSTRY_TIER2_FIELDS, *pm.SERIES_TIER2_FIELDS, "valuation_position_5y_pct", "change_20d_pct", "prev", "level"]
    check("2f 新键名都不命中网关的禁止键守卫", not [k for k in keys if FORBIDDEN_KEY_RE.search(k)])

    # ---- 3. R11 ----
    L, P = md.LOGIN_DATASETS, md.DATASETS
    check("3a 登录后的数据集齐全：外围 5 个、宏观 3 个（含 macro_markets）",
          set(L) == {"global_index", "global_trend", "us_sector_etf", "us_theme_etf", "commodity_fx", "cn_macro", "us_macro", "macro_markets"})
    check("3b 指数走势登录后取 60 个交易日，公开接口照旧 20 个",
          L["global_trend"].parts[0].params["sessions"] == "60" and P["global_trend"].parts[0].params["sessions"] == "20")
    check("3c 登录后的 us_macro 只有经济指标（利率移到 macro_markets）；公开接口的 us_macro 不变（小程序照旧有利率三行）",
          [p.view for p in L["us_macro"].parts] == ["us"] and [p.view for p in P["us_macro"].parts] == ["us", "markets"])
    check("3d macro_markets 带数据日期和近 20 日变化，不限品种",
          {"date", "change_20d_pct", "prev"} <= set(L["macro_markets"].fields.values()) and L["macro_markets"].parts[0].only is None)
    check("3e 返回字段名和公开数据集一致（前端、方法论包不用改）",
          all(L[k].fields == P[k].fields for k in ("global_index", "us_sector_etf", "us_theme_etf", "commodity_fx", "cn_macro")))
    check("3f 登录数据集的字段都不是禁止字段（不放股价和估值）", not [f for d in L.values() for f in d.fields.values() if md.banned_field(f)])

    from fastapi.testclient import TestClient
    from insight_api.main import create_app
    with TestClient(create_app()) as c:
        got = {n: c.get(f"/api/v1/markets/{n}") for n in L}
        check("3g 本机 fixture 网关：8 个数据集都 200 且有数据", all(r.status_code == 200 and r.json()["rows"] for r in got.values()),
              {n: (r.status_code, r.json().get("status")) for n, r in got.items()})
        trend = got["global_trend"].json()["rows"]
        check("3h 指数走势按 60 个交易日请求（fixture 里每个指数 20 行）", len(trend) >= 20 * 5, len(trend))
        mm = got["macro_markets"].json()["rows"]
        check("3i macro_markets 有利率三行、上海金、美元兑人民币，每行带 change_20d_pct 键",
              {"US_10Y", "US_2Y", "US_FED_TARGET_HIGH"} <= {r["code"] for r in mm} and all("change_20d_pct" in r for r in mm),
              [r["code"] for r in mm])
        check("3j 登录后的 us_macro 里没有利率行", not {"US_10Y", "US_2Y"} & {r["code"] for r in got["us_macro"].json()["rows"]})
        check("3k 不认识的数据集 404，带参数 400",
              c.get("/api/v1/markets/nope").status_code == 404 and c.get("/api/v1/markets/us_macro?trade_date=2026-12-01").status_code == 400)
        r = c.get("/api/v1/supplement/index_overview").json()
        check("3l 指数位置补充视图（本机 fixture）多出近 5 年分位这一列", "valuation_position_5y_pct" in r["rows"][0], r["rows"][:1])

    os.environ["INSIGHT_AUTH_MODE"] = "required"
    with TestClient(create_app()) as c:
        check("3m 要登录：没带登录信息请求 /api/v1/markets 返回 401", c.get("/api/v1/markets/macro_markets").status_code == 401)
        pub = c.get("/api/v1/public/mp/us_macro").json()
        check("3n 公开接口照旧：小程序的 us_macro 还带利率三行", {"US_10Y", "US_2Y"} <= {x["code"] for x in pub.get("rows", [])}, pub)


asyncio.run(main())
print("| 检查项 | 结果 |\n|---|---|")
for name, ok, detail in RESULTS:
    print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
passed = sum(1 for _, ok, _ in RESULTS if ok)
print(f"\n{passed}/{len(RESULTS)} 通过")
sys.exit(0 if passed == len(RESULTS) else 1)
