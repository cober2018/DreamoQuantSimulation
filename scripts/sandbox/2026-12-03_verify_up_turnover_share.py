"""总览成交额柱子里标出上涨部分（12-03 用户选 A）。

- 中台 12-03 核对：生产 insight-svip-v1 模板（insight-free、insight-vip 都挂在它下面）的 breadth、breadth-history 已含 up_turnover_share；
- 网关：总览 breadth 请求带上这个字段、返回 data.up_turnover_share（缺就是 null，不补 0）；breadth_history 也带上；指标目录登记；
- 前端：总览成交额卡片写「上涨股成交 X 亿（Y%）」、迷你柱里标红；回看对比图「成交额 · 上涨占比」拆成上涨股 + 其余叠柱；
  该字段缺数的日子整根用浅色画、单列图例「上涨部分暂缺」，格子写「当日数据暂缺」。历史大多还没值（中台补历史后再发版）。
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


class Up:
    data_mode = "fixture"

    def __init__(self, share):
        self.share, self.params = share, []

    async def fetch(self, service, params, max_rows=None, *, visible_cap=True):
        from insight_api.upstream import FetchResult
        self.params.append((service, dict(params)))
        if params.get("view") == "breadth":
            row = {"trade_date": "2026-12-03", "index_code": "000001.SH", "index_change_pct": 0.4, "up_count": 3000,
                   "down_count": 2000, "turnover_yi": 12000.0}
            if self.share != "absent":
                row["up_turnover_share"] = self.share
            return FetchResult(rows=[row], issues=[], meta={"trade_date": "2026-12-03"})
        return FetchResult(rows=[], issues=[], meta={})


def run_overview(share):
    from insight_api import public_modules as pm
    up = Up(share)
    env = asyncio.run(pm.overview(up, None))
    return up, env.get("data") or {}


def main():
    from insight_api import public_modules as pm, supplement, indicator_catalog as cat
    up, d = run_overview(0.55)
    bp = [p for s, p in up.params if p.get("view") == "breadth"]
    check("总览 breadth 请求带 up_turnover_share", bp and "up_turnover_share" in bp[0]["fields"].split(","), bp[:1])
    check("有值时原样返回（0–1）", d.get("up_turnover_share") == 0.55, d.get("up_turnover_share"))
    check("单位写「比例」", (d.get("units") or {}).get("up_turnover_share") == "比例", d.get("units"))
    _, d2 = run_overview(None)
    check("上游给 null → null，不补 0", "up_turnover_share" in d2 and d2["up_turnover_share"] is None, d2.get("up_turnover_share"))
    _, d3 = run_overview("absent")
    check("上游没给这个字段 → null", d3.get("up_turnover_share") is None, d3.get("up_turnover_share"))
    check("breadth_history 请求这个字段", "up_turnover_share" in supplement.SUPPLEMENT["breadth_history"]["fields"])
    ids = [i.id for i in cat._ITEMS]
    check("指标目录登记 overview.market.up_turnover_share", "overview.market.up_turnover_share" in ids)
    fx = json.loads((ROOT / "backend/fixtures/upstream-scope.json").read_text())["insight-svip"]["public-market-participation"]
    check("夹具授权含 breadth、breadth-history 的 up_turnover_share",
          "up_turnover_share" in fx.get("breadth", []) and "up_turnover_share" in fx.get("breadth-history", []))

    web = ROOT / "web/src"
    rb = (web / "components/charts/ReviewBoard.tsx").read_text()
    ov = (web / "pages/Overview.tsx").read_text()
    mb = (web / "components/charts/MiniBars.tsx").read_text()
    sc = (web / "components/charts/SeriesChart.tsx").read_text()
    check("回看：上涨股 + 其余叠柱（stackId）", "key: 'upTurn'" in rb and "key: 'restTurn'" in rb and "stackId: 't'" in rb and "stackId={s.stackId}" in sc)
    check("回看：缺数日浅色整根、单列图例「上涨部分暂缺」，不算进其余",
          "noSplit" in rb and "上涨部分暂缺" in rb and "restTurn: x.turnover != null && x.up_share != null" in rb)
    check("回看：格子写上涨股成交，缺数写暂缺", "上涨股成交 ${DAY_GAP}" in rb)
    check("总览卡片：上涨股成交文字 + 缺数暂缺", "上涨股成交：当日数据暂缺" in ov and "up_turnover_share" in ov)
    check("迷你柱 parts 标红，缺数不标", "parts?.[i] != null" in mb and "parts={show('up_turnover_share')" in ov)
    check("回看成交额底数和卡片、小柱同一个（涨跌家数序列 turnover_yi 优先，12-04）", "turnover: x?.turnover_yi ?? t.get(d)" in ov and "turnoverRows.map((r) => [String(r.date).slice(0, 10)" in ov)
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")


if __name__ == "__main__":
    main()
