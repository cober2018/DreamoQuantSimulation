"""行业页「概念板块」序列画不出线（12-07 用户报：可用的相对强度历史不足 2 个交易日，无法连线）。

原因：中台 12-07 00:38 的发布让 series 视图按 idx_type 区分代码空间（行业、概念、地域的 BK 代码共用一套编号，
不带 idx_type 只在默认的「行业板块」里找）。12-07 用网关的 insight-free 账号只读实测：
概念 BK0477 不带 idx_type → 0 行（series_partial=true）；带 idx_type=概念板块 → 20 行，rs 全有值；
行业代码不带时仍能查到（默认类型）。网关的 series 请求从来不带 idx_type，所以概念板块整块没历史。

修法：网页路由、MCP 工具、前端四个调用方（领涨行业、表格迷你线、选中明细、旋转图轨迹）都把板块类型带过来。

假上游按中台合同把关：series 只在 idx_type 指定的类型里找代码（不传按默认「行业板块」），找不到返回 0 行。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-07_verify_industry_series_idx.py
"""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


DAYS = [f"2026-11-{d:02d}" for d in range(5, 20)] + [f"2026-12-0{d}" for d in range(1, 10)]


class FakeUp:
    """public-industry-review：facts 按类型给名单；series 只在 idx_type 指定的类型里找（和线上 12-07 的行为一致）。"""
    data_mode = "fixture"

    def __init__(self):
        self.asked = []
        # 行业、概念共用 BK 编号：BK0471 在行业、BK0477 在概念，两边都有值
        self.names = {"行业板块": {"BK0471.DC"}, "概念板块": {"BK0477.DC"}}

    async def fetch(self, service, params, max_rows=None, *, visible_cap=True):
        from insight_api.upstream import FetchResult
        view = params.get("view")
        if service == "public-industry-review" and view == "facts":
            idx = params.get("idx_type", "行业板块")
            codes = self.names.get(idx, set())
            rows = [{"industry_code": c, "industry_name": f"{idx}{c}", "level": 1, "member_count": 30} for c in sorted(codes)]
            return FetchResult(rows=rows, issues=[], meta={"trade_date": params.get("trade_date"), "context": {}})
        if service == "public-industry-review" and view == "series":
            self.asked.append(dict(params))
            idx = params.get("idx_type") or "行业板块"          # 中台合同：不传按默认「行业板块」
            if params.get("idx_type") not in (None, "行业板块", "概念板块", "地域板块"):
                from insight_api.upstream import UpstreamUnsupported
                raise UpstreamUnsupported("public-industry-review 返回 HTTP 422", 422)
            if params.get("industry_code") not in self.names.get(idx, set()):
                # 12-07 线上行为：类型不对查不到代码 → 0 行，context 标 series_partial
                return FetchResult(rows=[], issues=[], meta={"trade_date": params.get("trade_date"),
                                                             "context": {"series_partial": True, "idx_type": idx}})
            rows = [{"trade_date": d, "sector_return": 0.01, "net_flow_1d": 1.0, "amount": 2.0,
                     "rs_ratio": 0.5, "rs_momentum": -0.2, "di": 55.0, "coverage_ratio": 1.0} for d in DAYS]
            return FetchResult(rows=rows, issues=[], meta={"trade_date": params.get("trade_date"), "context": {"idx_type": idx}})
        return FetchResult(rows=[], issues=[], meta={})

    async def fetch_range(self, service, end_date, days, params):
        from insight_api.upstream import FetchResult
        self.asked.append(dict(params or {}))
        rows = [{"trade_date": d, "idx_type": "行业板块", "sector_return": 0.01} for d in DAYS]
        return FetchResult(rows=rows, issues=[], meta={})


def verify_gateway():
    from insight_api import public_modules as pm, modules as m
    up = FakeUp()
    out = asyncio.run(pm.industry_series(up, "BK0477.DC", "2026-12-04", 20, "概念板块"))
    sent = up.asked[-1]
    check("概念板块带上 idx_type：网关把类型、代码、天数原样交给中台",
          sent.get("idx_type") == "概念板块" and sent.get("industry_code") == "BK0477.DC" and sent.get("sessions") == "20", sent)
    points = out["data"]["points"]
    check("概念板块序列有 20 个点，相对强度有值（页面能连线）", len(points) == 20 and all(p["rs_ratio"] is not None for p in points), len(points))
    out = asyncio.run(pm.industry_series(FakeUp(), "BK0477.DC", "2026-12-04", 20))
    check("概念板块不带 idx_type：中台只搜默认的行业类型，查不到 → 空状态（就是线上这次的现象）",
          out["status"] == "empty" and out["data"] == {}, out.get("status"))
    up = FakeUp()
    out = asyncio.run(pm.industry_series(up, "BK0471.DC", "2026-12-04", 5, "行业板块"))
    check("行业板块带 idx_type=行业板块 照常返回", out["status"] == "ok" and len(out["data"]["points"]) == 5, out.get("status"))
    out = asyncio.run(pm.industry_series(FakeUp(), "BK0471.DC", "2026-12-04", 5))
    check("行业板块不带 idx_type 仍走默认类型（旧客户端、MCP 不传也兼容）",
          out["status"] == "ok" and len(out["data"]["points"]) == 5, out.get("status"))
    up = FakeUp()
    asyncio.run(m.industry_series(up, "X1", "2026-12-04", 5, "概念板块"))
    check("旧链路（review-*）同样接受 idx_type 并交给取数层", up.asked[-1].get("idx_type") == "概念板块", up.asked[-1])

    src = (ROOT / "backend/insight_api/main.py").read_text(encoding="utf-8")
    check("网页路由 series 接可选的 idx_type（枚举三种，不填为 None）并传给取数",
          "idx_type: Optional[IdxType] = Query(None)" in src
          and "load_industry_series(up(request), p, sector_code, end_date, days, idx_type)" in src)
    check("load_industry_series 把 idx_type 传给模块函数", "industry_series(u, sector_code, end_date, min(days, p.history_days), idx_type)" in src)
    mcp = (ROOT / "backend/insight_api/mcp.py").read_text(encoding="utf-8")
    check("MCP 工具 get_industry_series 的参数表加 idx_type（三种类型）并在取数时带上",
          '"idx_type": {"type": "string", "enum": ["行业板块", "概念板块", "地域板块"]' in mcp
          and 'a.get("idx_type")' in mcp)


def verify_frontend():
    lib = (ROOT / "web/src/lib/industrySeries.ts").read_text(encoding="utf-8")
    check("序列查询：idxType 进缓存键和请求参数", "idxType ?? null" in lib and "idx_type: idxType" in lib)
    rr = (ROOT / "web/src/components/industries/RrgChart.tsx").read_text(encoding="utf-8")
    de = (ROOT / "web/src/components/industries/IndustryDetail.tsx").read_text(encoding="utf-8")
    tb = (ROOT / "web/src/components/industries/IndustryTable.tsx").read_text(encoding="utf-8")
    pg = (ROOT / "web/src/pages/Industries.tsx").read_text(encoding="utf-8")
    check("旋转图轨迹带板块类型", "industrySeriesQuery(selected, day, 20, idxType)" in rr and "idxType?: string" in rr)
    check("选中明细的序列带板块类型", "useIndustrySeries(code, endDate, canDetail, undefined, idxType)" in de)
    check("表格迷你线带板块类型（行键也含类型，换页签重新取数）", "useIndustrySeries(code, endDate, canDetail && seen, 20, idxType)" in tb
          and "key={`${endDate}|${idxType ?? ''}|${r.sector_code}`}" in tb)
    check("页面把当前页签的板块类型传给各处调用（领涨行业走 industrySeriesQuery，旋转图、表格、明细、成员表走 props）",
          pg.count("idxType={idxType}") == 4 and "industrySeriesQuery(r.sector_code, day, undefined, idxType)" in pg, pg.count("idxType={idxType}"))
    check("「不足 2 个交易日」的说明保留（真缺数时仍然写）", "可用的相对强度历史不足 2 个交易日" in rr)


def main():
    verify_gateway()
    verify_frontend()
    for n, ok, d in RESULTS:
        print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {d}"))
    bad = [r for r in RESULTS if not r[1]]
    print(f"\n12-07 概念板块序列: {len(RESULTS) - len(bad)}/{len(RESULTS)} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
