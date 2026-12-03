"""市场总览「近 60 日回看」（12-03 用户：首页那块图表怎么没放到登录后）。

- 首页演示和总览共用 components/charts/ReviewBoard（日期拖动条 + 成交额、上涨占比、涨停、封板率四个联动格子 + 对比图）；
  首页用静态样例、带入场演示；总览用实时数据、不演示；
- 网关 limit_history：中台一次最多 20 天，往前翻 3 页拼成 60 天，去重、按日期升序，整天缺的补 missing；
- 总览：成交额、涨跌家数取 breadth_history，涨停、跌停、炸板取 limit_history，日期取并集的最近 60 天；原「涨跌停与炸板」面板并进来。
"""
import asyncio
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


DAYS = []
_d = date(2026, 8, 3)
while len(DAYS) < 70:
    if _d.weekday() < 5:
        DAYS.append(_d.isoformat())
    _d += timedelta(days=1)


class PagedUp:
    """股票池历史：按 trade_date 截止、每次最多 20 天（和中台一样）；缺 DAYS[-15] 整天。涨跌家数、上证日线是完整交易日。"""
    data_mode = "fixture"

    def __init__(self):
        self.calls = []

    async def fetch(self, service, params, max_rows=None, *, visible_cap=True):
        from insight_api.upstream import FetchResult
        view, end = params.get("view"), params.get("trade_date", "latest")
        upto = DAYS if end == "latest" else [d for d in DAYS if d <= end]
        if service == "public-limit-pool-structure" and view == "history":
            self.calls.append(end)
            have = [d for d in upto if d != DAYS[-15]]
            rows = [{"trade_date": d, "tier_counts": [{"tier": "首板", "count": 30}], "broken_board_count": 8, "limit_down_count": 2}
                    for d in have[-min(int(params.get("sessions", 20)), 20):]]
            return FetchResult(rows=rows, issues=[], meta={})
        n = int(params.get("sessions", 60))
        if view == "breadth-history":
            return FetchResult(rows=[{"trade_date": d} for d in upto[-n:]], issues=[], meta={})
        if view == "history" and service == "public-market-index-position":
            return FetchResult(rows=[{"date": d} for d in upto[-n:]], issues=[], meta={})
        return FetchResult(rows=[], issues=[], meta={})


def verify_backend():
    from insight_api import supplement
    up = PagedUp()
    rows = asyncio.run(supplement.load(up, "limit_history", None))["rows"]
    ds = [r["trade_date"] for r in rows]
    check("limit_history 翻 3 页：第一页 latest，之后以上一页最早一天的前一天为截止", len(up.calls) == 3 and up.calls[0] == "latest"
          and all(c != "latest" for c in up.calls[1:]), up.calls)
    check("拼成最近 60 个交易日，按日期升序、不重复，最后一天是最新交易日", len(rows) == 60 and ds == sorted(set(ds)) and ds[-1] == DAYS[-1], (len(rows), ds[:2], ds[-2:]))
    miss = [r for r in rows if r.get("missing")]
    check("中间整天缺的那天补一行 missing、全 None", len(miss) == 1 and miss[0]["trade_date"] == DAYS[-15] and miss[0]["limit_up_count"] is None, miss)


def verify_frontend():
    web = ROOT / "web/src"
    rb = (web / "components/charts/ReviewBoard.tsx").read_text(encoding="utf-8")
    hd = (web / "components/site/HistoryDemo.tsx").read_text(encoding="utf-8")
    ov = (web / "pages/Overview.tsx").read_text(encoding="utf-8")
    check("首页演示改用共用的 ReviewBoard（静态样例 + 入场演示）", "<ReviewBoard days={DAYS} flash={flash} sweep" in hd)
    check("ReviewBoard：入场演示只在 sweep 时；数据换了回到最新一日；没有数据不渲染",
          "if (!sweep || !el" in rb and "useEffect(() => { setSel(N - 1) }, [days, N])" in rb and "if (!N) return null" in rb)
    check("总览放「近 N 日回看」，在首屏卡片下面；实时数据（breadth_history + limit_history，日期并集最近 60 天）",
          "<ReviewBoard days={reviewDays}" in ov and "slice(-60)" in ov and "turnover: t.get(d) ?? x?.turnover_yi ?? null" in ov
          and ov.index("<ReviewBoard days={reviewDays}") < ov.index('<div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-12">'))
    check("原「涨跌停与炸板」面板并进回看，不再单独出现", "LimitPanel" not in ov and not (web / "components/charts/LimitPanel.tsx").exists())


def main():
    verify_backend()
    verify_frontend()
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")
    sys.exit(0 if all(ok for _, ok, _ in RESULTS) else 1)


if __name__ == "__main__":
    main()
