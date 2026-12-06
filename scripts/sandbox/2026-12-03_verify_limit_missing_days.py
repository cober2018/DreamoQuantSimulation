"""涨停类数据缺数的显示（12-03 用户报：10-10、10-11 涨停和封板率显示 0；整天缺的 11-11 悄悄不见）。

- 网关：梯队整个没给时涨停数为 None（不再把空和当 0），封板率、涨跌停比随之为 None；明确给了空数组才是 0；
- 网关：总览 limit_history、题材页历史按交易日历补整天缺的日子（全 None + missing），保留这一天；
  交易日历 = 涨跌家数、上证指数日线两个序列与股票池历史本身日期的并集（中台没有对外交易日历视图）；
- 网关（12-06 修）：取日历的 sessions 只能是中台合同允许的值（涨跌家数 20/60，指数日线 20/60/252）。题材页要 10 个交易日，
  原来直接传 sessions=10，中台每次 422，补缺口在题材页从 12-03 上线起从未生效；假上游原先不检查这个取值，所以没测出来；
- 前端：迷你柱缺数不画 0；涨跌停面板、题材页缺数写「当日数据暂缺」，图下写缺哪几天，所选日期没有数据写「该日暂无数据」；
- 首页演示数据：导出有空值拒绝写入；超过 30 天发版前报错。
"""
import asyncio
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


class FakeUp:
    """只回答这几个视图：股票池历史缺 11-11 整天、11-10 梯队没给、11-12 炸板数空；涨跌家数和上证日线有完整交易日。"""
    data_mode = "fixture"
    # 中台合同里这两个视图的 sessions 只收这几个值，别的值整条 422（线上的 route log 里就是这样被拒的）
    SESSIONS = {("public-market-participation", "breadth-history"): (20, 60),
                ("public-market-index-position", "history"): (20, 60, 252)}

    def __init__(self, days):
        self.days = days
        self.asked = []                                              # 取日历时实际发出的 sessions

    async def fetch(self, service, params, max_rows=None, *, visible_cap=True):
        from insight_api.upstream import FetchResult, UpstreamUnsupported
        view = params.get("view")
        if (service, view) in self.SESSIONS:
            self.asked.append(int(params["sessions"]))
            if int(params["sessions"]) not in self.SESSIONS[(service, view)]:
                raise UpstreamUnsupported(f"{service} 返回 HTTP 422", 422)
        if service == "public-limit-pool-structure" and view == "history":
            rows = []
            for d in self.days:
                if d == "2026-11-11":
                    continue                                            # 整天缺
                tiers = None if d == "2026-11-10" else [{"tier": "首板", "count": 30}, {"tier": "2连板", "count": 5}]
                rows.append({"trade_date": d, "tier_counts": tiers, "broken_board_count": None if d == "2026-11-12" else 8,
                             "limit_down_count": 3})
            return FetchResult(rows=rows[-int(params.get("sessions", 20)):], issues=[], meta={})
        if service == "public-market-participation" and view == "breadth-history":
            return FetchResult(rows=[{"trade_date": d} for d in self.days if d != "2026-11-13"], issues=[], meta={})   # 它也缺一天
        if service == "public-market-index-position" and view == "history":
            return FetchResult(rows=[{"date": d, "index_code": "000001.SH"} for d in self.days], issues=[], meta={})
        return FetchResult(rows=[], issues=[], meta={})


def verify_backend():
    from insight_api import public_modules as pm, modules as m, supplement, trade_days
    c = pm._board_counts({"tier_counts": None, "broken_board_count": 8, "limit_down_count": 3})
    check("梯队没给：涨停数 None，封板（炸板）率 None，涨跌停比 None（原来是 0、0%）",
          c["limit_up_count"] is None and c["broken_board_rate"]["value"] is None and c["limit_up_down_ratio"]["value"] is None, c)
    check("明确给空数组：涨停数 0（当天确实没有涨停）", pm._board_counts({"tier_counts": [], "broken_board_count": 0})["limit_up_count"] == 0)
    check("正常：涨停 35、炸板 8 → 炸板率 8/43", abs(pm._board_counts({"tier_counts": [{"tier": "首板", "count": 35}], "broken_board_count": 8})["broken_board_rate"]["value"] - 8 / 43) < 1e-4)
    check("旧路径（review-*）同样：board_tier_counts 没给 → 涨停数 None", m._board_counts({"broken_board_count": 4})["limit_up_count"] is None)
    days = ["2026-11-0%d" % i for i in range(3, 8)] + ["2026-11-%d" % i for i in (10, 11, 12, 13, 14)]
    days = [d for d in days if d != "2026-11-08"]
    rows = asyncio.run(supplement.load(FakeUp(days), "limit_history", None))["rows"]
    by = {r["trade_date"]: r for r in rows}
    check("总览 limit_history：11-11 整天缺的日子补一行，全 None、missing=true，x 轴保留",
          "2026-11-11" in by and by["2026-11-11"].get("missing") is True and by["2026-11-11"]["limit_up_count"] is None
          and by["2026-11-11"]["broken_board_rate"] is None, by.get("2026-11-11"))
    check("11-10 梯队没给：涨停数、炸板率 None（不是 0）", by["2026-11-10"]["limit_up_count"] is None and by["2026-11-10"]["broken_board_rate"] is None, by.get("2026-11-10"))
    check("11-12 炸板数空：炸板数、炸板率 None，涨停数照常", by["2026-11-12"]["broken_board_count"] is None and by["2026-11-12"]["broken_board_rate"] is None
          and by["2026-11-12"]["limit_up_count"] == 35, by.get("2026-11-12"))
    check("涨跌家数自己缺 11-13 时，上证日线补上，交易日不漏", "2026-11-13" in by and not by["2026-11-13"].get("missing"), sorted(by))
    check("按日期升序，最后一天是所选交易日", [r["trade_date"] for r in rows] == sorted(by) and rows[-1]["trade_date"] == "2026-11-14")
    filled = trade_days.fill_missing_days([{"trade_date": "2026-11-10"}, {"trade_date": "2026-11-12"}],
                                          ["2026-11-07", "2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13"], 3, ("x",))
    check("补缺口不越过所选交易日、只留最近 N 天", [r["trade_date"] for r in filled] == ["2026-11-10", "2026-11-11", "2026-11-12"], filled)
    fake = FakeUp(days)
    got = asyncio.run(trade_days.calendar(fake, "2026-11-14", 10))
    check("题材页按 10 个交易日取日历：改用合同允许的 20 去要，两个来源都拿到交易日（原来传 10，中台每次 422）",
          fake.asked == [20, 20] and got == sorted(set(days)), (fake.asked, got))
    fake = FakeUp(days)
    asyncio.run(trade_days.calendar(fake, "2026-11-14", 60))
    check("总览按 60 个交易日取日历：两个来源都要 60", fake.asked == [60, 60], fake.asked)
    fake = FakeUp(days)
    got = asyncio.run(trade_days.calendar(fake, "2026-11-14", 100))
    check("所需天数超过合同上限时要上限（涨跌家数 60、指数日线 252），不报错", fake.asked == [60, 252] and got == sorted(set(days)), fake.asked)
    src = (ROOT / "backend/insight_api/public_modules.py").read_text(encoding="utf-8")
    check("题材页历史同样补缺口（10 个交易日）", "trade_days.fill_missing_days(history, await trade_days.calendar(up, td, 10), 10," in src)
    msrc = (ROOT / "backend/insight_api/modules.py").read_text(encoding="utf-8")
    check("旧路径历史行按 missing_sources 置空", 'null_missing_counts(_board_counts(parse_json(r.get("pool_summary_json"))), missing_list(r.get("missing_sources_json")))' in msrc)


def verify_frontend():
    web = ROOT / "web"
    g = (web / "src/lib/gaps.ts").read_text(encoding="utf-8")
    mb = (web / "src/components/charts/MiniBars.tsx").read_text(encoding="utf-8")
    lp = (web / "src/components/charts/ReviewBoard.tsx").read_text(encoding="utf-8")   # 12-03 起涨跌停面板并进「近 60 日回看」
    th = (web / "src/pages/Themes.tsx").read_text(encoding="utf-8")
    check("文案：当日数据暂缺 / 该日暂无数据（不出现「股票池数据待补」）", "当日数据暂缺" in g and "该日暂无数据" in g
          and "待补" not in g + lp + th)
    check("迷你柱：缺数不画成 0，留虚线占位", "(v != null && Number.isFinite(v) ? v : null)" in mb and "border-dashed" in mb and "? v : 0)" not in mb)
    check("近 60 日回看（原涨跌停面板）：缺数写「当日数据暂缺」、图下注明缺口、所选日没有数据写「该日暂无数据」",
          "cur == null ? DAY_GAP" in lp and "day.seal == null ? DAY_GAP" in lp and "{note && <p>{note}</p>}" in lp and "{noData && <p role=\"status\"" in lp)
    check("题材页：缺数写「当日数据暂缺」、数字「—」、图下注明缺口；所选日没有股票池数据时整块写「该日暂无数据」，不藏起来",
          "if (cur == null) return DAY_GAP" in th and "{gapNote(recent)}" in th and "(!loading && !!data && !st)" in th
          and "{!st ? <p role=\"status\" className=\"text-sm text-ink-3\">{NO_DATA}</p>" in th and "!st ? NO_DATA : '当日暂无连板数据。'" in th)
    ex = (web / "scripts/export-intro-sample.mjs").read_text(encoding="utf-8")
    check("首页演示导出：有空值拒绝写入；只从环境变量读 Key、不打印", "没有写入 sample.json" in ex and "process.exit(1)" in ex
          and "process.env.INSIGHT_UPSTREAM_API_KEY" in ex and "console.log(KEY" not in ex)
    pkg = (web / "package.json").read_text(encoding="utf-8")
    r = subprocess.run(["node", str(web / "scripts/check-intro-sample.mjs")], capture_output=True, text=True)
    check("发版前检查：build:prod 第一步检查演示数据导出日期（超过 30 天报错）",
          '"build:prod": "node scripts/check-intro-sample.mjs && ' in pkg and r.returncode == 0 and "INTRO SAMPLE OK" in r.stdout, r.stdout + r.stderr)


def main():
    verify_backend()
    verify_frontend()
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")
    sys.exit(0 if all(ok for _, ok, _ in RESULTS) else 1)


if __name__ == "__main__":
    main()
