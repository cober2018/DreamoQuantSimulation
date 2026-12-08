"""12-06 用户报的七项（参与度、题材、事件日历）里，本平台改动的校验。不连中台，全部用内存里的假上游。

七项和结论：
 1 「卖压缓和程度」「近 3 日卖压趋势」没有历史 —— 中台 history 视图有逐日的 pressure_change_pp / pressure_trend_pp
   （insight-svip-v1 已授权），网关以前没取。现在取回并换算成 observation 的口径，两张卡有走势。
 2 股权风险补偿走势图纵轴从 0 起 —— 改成按数值范围缩放。
 3 参与热度不能交互 —— 三张卡共用回看，指针移到曲线上回到那一天。
 4 卖压相对强度「9 月 8 号到 9 月十几号缺数」（用户报）—— 主图的数据没有缺：中台核对线上 history 视图 9 月每个交易日的
   selling_pressure_pct 都有值；12-06 用网关的账号按网关的请求形状直接查生产，60 行无空值，一致（我原先依据的开发夹具是
   观察表建表前的旧返回）。用户 12-06 晚发截图说明：缺的是「卖压缓和程度」「近 3 日卖压趋势」两张卡的走势线，也就是第 1 项，
   主图的折线是连续的。我中途猜是横轴日期标签太稀、给长序列改了按月标注，猜错了，已撤回（横轴仍交给图表库）。
   真缺数时的缺口补行和图下的缺数说明保留。
 5 开盘五分钟覆盖率 90% 左右 —— 中台核对：主要是口径，不是漏采。「不完整」是不足 5 根，或 5 根齐全但前 20 个交易日
   量能基准不够（12-04 的 151 只都属于后者）。页面按中台的判定写明差在哪。口径用户 12-06 定：「5 根齐全但基准不够」不算覆盖
   （规则不变）；09-07 至 09-09 重算（在中台做）。分母用户 12-06 在中台会话里定了：去掉北交所，只留沪深。
   页面说明改成「占沪深上市股票数的比例，不含北交所」，和中台那次发布一起上，不能先发。
 6 梯队里的「高板」「4 连跌停及以上」—— 家数为 0 的档不再列出。拆到具体几连板要中台加字段：方案 add-limit-pool-board-counts-v1
   用户 12-06 已批，字段上线后网关和页面再接。
 7 事件日历默认提示「所选时间范围超出了当日数据的覆盖范围」—— 中台日历窗口是 30 个交易日，本页往后看 45 个自然日，
   多数时候比它长，属于常态；警示条去掉，改在面板说明里写事件登记到哪一天。

顺带（12-06 查生产日志发现）：取交易日历的 sessions 只能是中台合同允许的值，题材页传 10 被中台每次 422。修在 trade_days，
回归在 2026-12-03_verify_limit_missing_days.py；这里的假上游同样按合同把关。

网关走真实的 supplement.load；假上游按 insight-svip-v1 的授权字段把关，请求里有未授权字段就整条拒绝（和线上 403 一样）。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-06_verify_dashboard_followups.py
"""
import asyncio
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)))


# 套餐 insight-svip-v1 当前可用的 participation history 字段（ZS-117-中台字段样例，ZS-164 校验脚本同一份）
AUTHORIZED = {"date", "turnover", "relative_turnover", "turnover_deviation_pct", "recent_position_pct", "long_position_pct",
              "low_participation_days", "duration_is_lower_bound", "selling_pressure_pct", "pressure_change_pp",
              "pressure_trend_pp", "selling_share_reference_pct", "buy_sell_change_pp", "status",
              "turnover_display_value", "turnover_display_unit"}
HIST = ("public-market-participation", "history")
BREADTH_H = ("public-market-participation", "breadth-history")
INDEX_H = ("public-market-index-position", "history")
OPEN5_H = ("public-daily-review-summary", "open5-history")
# 中台合同里这两个日历来源的 sessions 只收这几个值，别的值整条 422
SESSIONS = {BREADTH_H: (20, 60), INDEX_H: (20, 60, 252), OPEN5_H: (20, 60)}
# 模拟中台对这两天没有返回行（它的 history 视图不返回 data_status=missing 的日子）。只是构造的场景，
# 不对应线上的哪一天：中台 12-06 核对线上 9 月每天都有值
GAP = ("2026-09-08", "2026-09-09")


def trading_days(end: str, n: int) -> list:
    """从 end 往前数 n 个交易日：周一至周五，去掉 2026 年中秋、国庆休市日。"""
    off = {"2026-09-25", *(f"2026-10-0{d}" for d in range(1, 8))}
    out, d = [], date.fromisoformat(end)
    while len(out) < n:
        if d.weekday() < 5 and d.isoformat() not in off:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return out[::-1]


CAL = trading_days("2026-12-04", 60)


def hist_row(d: str, one_pp=-0.34, three_pp=0.12) -> dict:
    """中台 history 视图的一行；后三个键是中台自己带出来的，不该出网关。"""
    return {"date": d, "turnover": 20000.0, "relative_turnover": 1.2, "recent_position_pct": 50.0,
            "low_participation_days": 0, "duration_is_lower_bound": False, "selling_pressure_pct": 55.0,
            "pressure_change_pp": one_pp, "pressure_trend_pp": three_pp,
            "selling_share_reference_pct": 52.3, "buy_sell_change_pp": -0.2,
            "trade_date": "2026-12-04", "heat": 1, "interpretation": {"pressure": {}}}


def strict_upstream(data):
    sys.path.insert(0, str(ROOT / "backend"))
    spec = importlib.util.spec_from_file_location("zs135", ROOT / "scripts/sandbox/2026-11-26_verify_zs135.py")
    z = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(z)
    from insight_api.upstream import UpstreamError, UpstreamUnsupported

    class Strict(z.FakeSource):
        async def page(self, service_key, params, headers=None):
            if (service_key, params.get("view")) == HIST:
                asked = set(params.get("fields", "").split(","))
                if asked - AUTHORIZED:
                    raise UpstreamError(f"403 未授权字段 {sorted(asked - AUTHORIZED)}")
            allowed = SESSIONS.get((service_key, params.get("view")))
            if allowed and int(params.get("sessions", 0)) not in allowed:
                raise UpstreamUnsupported(f"{service_key} 返回 HTTP 422", 422)      # 和线上的拒绝一样
            return await super().page(service_key, params, headers)

    up = z.make_upstream(data, z.at("2026-12-06 10:00"))
    up._source = Strict(up._source.data)
    return up


def harness(data, name="participation_history", trade_date="2026-12-04"):
    async def run(name="participation_history", trade_date="2026-12-04"):
        up = strict_upstream(data)
        up.follow_latest(trade_date)
        return await sup.load(up, name, trade_date)
    return asyncio.run(run(name, trade_date))

def calendar_data():
    return {BREADTH_H: {"2026-12-04": [{"trade_date": d} for d in CAL]},
            INDEX_H: {"2026-12-04": [{"date": d, "index_code": "000001.SH"} for d in CAL]}}


def gateway():
    global sup
    sys.path.insert(0, str(ROOT / "backend"))
    from insight_api import supplement as sup
    from insight_api import trade_days
    spec = sup.SUPPLEMENT["participation_history"]
    fields = spec["fields"]
    derived = spec["derived"]
    out_fields = (set(fields) - {"pressure_change_pp", "pressure_trend_pp"}) | set(derived)
    check("网关请求 pressure_change_pp、pressure_trend_pp", {"pressure_change_pp", "pressure_trend_pp"} <= set(fields), fields)
    check("请求的字段都在 insight-svip-v1 授权范围里（不会整条 403）", set(fields) <= AUTHORIZED, sorted(set(fields) - AUTHORIZED))

    rows = [hist_row(d) for d in CAL if d not in GAP]
    got = harness({HIST: {"2026-12-04": rows}, **calendar_data()})
    out = got.get("rows") or []
    check("走网关拿到 60 行（模拟中台没给行的 09-08、09-09 被补成两个整天缺的交易日）", got.get("reason") is None and len(out) == 60, (got.get("reason"), len(out)))
    check("按日期升序，日期和交易日历一致", [r.get("date") for r in out] == CAL, [r.get("date") for r in out[:3]])
    g = {r["date"]: r for r in out}
    check("整天缺的交易日补成缺口行：各字段为空、missing=True，不补 0",
          all(g[d].get("missing") is True and all(v is None for k, v in g[d].items() if k not in ("date", "missing")) for d in GAP),
          g[GAP[0]])
    check("有数据的日子原样保留（selling_pressure_pct=55、relative_turnover=1.2）", g["2026-12-04"].get("selling_pressure_pct") == 55.0 and g["2026-12-04"].get("relative_turnover") == 1.2 and not g["2026-12-04"].get("missing"))
    check("中台的百分点换回 observation 的比例口径：−0.34 → 0.0034、0.12 → −0.0012",
          g["2026-12-04"].get("sell_pressure_change_1d") == 0.0034 and g["2026-12-04"].get("sell_pressure_change_3d") == -0.0012,
          (g["2026-12-04"].get("sell_pressure_change_1d"), g["2026-12-04"].get("sell_pressure_change_3d")))
    check("中台字段 pressure_change_pp / pressure_trend_pp 和heat、interpretation、trade_date 不出网关",
          all(not ({"pressure_change_pp", "pressure_trend_pp", "heat", "interpretation", "trade_date"} & set(r)) for r in out))
    check("对外字段 = 白名单去掉这两个 + derived（补出来的缺口行另带 missing 标记）",
          all(set(r) <= out_fields | {"missing"} for r in out), [sorted(set(r) - out_fields - {"missing"}) for r in out if set(r) - out_fields - {"missing"}])

    # 方向：中台定义 pressure_change_pp = −100 × observation 的 sell_pressure_change_1d（正值为缓和）。往返不变
    for r1, r3 in ((0.0034, -0.0021), (-0.0021, 0.0), (0.0, 0.00012), (0.004, 0.004)):
        got = harness({HIST: {"2026-12-04": [hist_row("2026-12-03"), hist_row("2026-12-04", -100 * r1, -100 * r3)]}})
        last = (got.get("rows") or [])[-1]
        check(f"往返：observation {r1} / {r3} → 中台 {-100 * r1:.6g} / {-100 * r3:.6g} → 网关 {last.get('sell_pressure_change_1d')} / {last.get('sell_pressure_change_3d')}",
              last.get("sell_pressure_change_1d") == round(r1, 6) and last.get("sell_pressure_change_3d") == round(r3, 6), last)

    got = harness({HIST: {"2026-12-04": [hist_row("2026-12-03", None, None), hist_row("2026-12-04")]}})
    out = got.get("rows") or []
    check("中台给空的卖压变化保持空值，不当作 0", out and out[0].get("sell_pressure_change_1d") is None and out[0].get("sell_pressure_change_3d") is None
          and out[0].get("selling_pressure_pct") == 55.0, out[:1])

    got = harness({HIST: {"2026-12-04": []}, **calendar_data()})
    check("中台一行都没给时不编出 60 行缺口（照旧返回空）", got.get("rows") == [], len(got.get("rows") or []))

    # open5 历史曲线：60 天窗口；上游标 unavailable 的日子没有可用值（分母还是老口径，如 09-04 的 5600），
    # 丢掉它，否则图上是个贴地的假 0（12-07 用户看曲线时发现）
    o5_spec = sup.SUPPLEMENT["open5_history"]
    check("open5 历史取 60 个交易日（合同收 20/60）", o5_spec["params"]["sessions"] == "60", o5_spec["params"])
    o5_rows = [{"trade_date": "2026-09-04", "expected_stock_count": 5600, "open5_ready_count": 0,
                "coverage_ratio": 0.0, "data_status": "unavailable"},
               {"trade_date": "2026-09-07", "expected_stock_count": 5241, "open5_ready_count": 5105,
                "coverage_ratio": 0.974, "data_status": "partial"},
               {"trade_date": "2026-09-08", "expected_stock_count": 5241, "open5_ready_count": 5107,
                "coverage_ratio": 0.974, "data_status": "partial"}]
    got = harness({OPEN5_H: {"2026-12-04": o5_rows}}, name="open5_history")
    out = got.get("rows") or []
    check("上游标 unavailable 的日子被丢掉，partial 的日子留着（有真实值）",
          [r.get("trade_date") for r in out] == ["2026-09-07", "2026-09-08"], [r.get("trade_date") for r in out])

    rows = [hist_row(d) for d in CAL if d not in GAP]
    got = harness({HIST: {"2026-12-04": rows}})            # 两个日历来源都没有
    out = got.get("rows") or []
    check("交易日历取不到时照常返回中台给的行（58 行，不补缺口）", len(out) == 58 and not any(r.get("missing") for r in out), (got.get("reason"), len(out)))

    async def calendar_sessions(want):
        up = strict_upstream(calendar_data())
        up.follow_latest("2026-12-04")
        await trade_days.calendar(up, "2026-12-04", want)
        return [p.get("sessions") for s, p in up._source.calls if (s, p.get("view")) in SESSIONS]
    check("补缺口取交易日历：两个来源发的 sessions 都是中台合同允许的值（假上游按合同把关，不合规整条 422）",
          asyncio.run(calendar_sessions(60)) == ["60", "60"] and asyncio.run(calendar_sessions(10)) == ["20", "20"],
          (asyncio.run(calendar_sessions(60)), asyncio.run(calendar_sessions(10))))

    # trade_days.fill_missing_days 原来的调用方式（按 trade_date）不变
    filled = trade_days.fill_missing_days([{"trade_date": "2026-11-27", "a": 1}], ["2026-11-26", "2026-11-27"], 2, ["a"])
    check("fill_missing_days 默认仍按 trade_date 补行", filled[0] == {"trade_date": "2026-11-26", "a": None, "missing": True} and filled[1] == {"trade_date": "2026-11-27", "a": 1}, filled)


def frontend():
    part = (ROOT / "web/src/pages/Participation.tsx").read_text(encoding="utf-8")
    cal = (ROOT / "web/src/pages/Calendar.tsx").read_text(encoding="utf-8")
    th = (ROOT / "web/src/pages/Themes.tsx").read_text(encoding="utf-8")
    gaps = (ROOT / "web/src/lib/gaps.ts").read_text(encoding="utf-8")

    # 3 参与热度
    check("参与热度面板带日期标签（回看时显示那一天）", "<DayChip hover={heatHover}" in part)
    check("参与热度三张卡都接了回看（hover / onHover）", part.count("hover={heatHover} onHover={setHeatHover}") == 3, part.count("hover={heatHover} onHover={setHeatHover}"))
    check("参与热度回看时三张卡的值取那一天的 history 行，最新一日仍取 observation",
          "value={heatLatest ? num(obs.amount_ratio_20d) : num(heatRow?.relative_turnover)}" in part
          and "value={heatLatest ? num(obs.participation_pctile_60d) : num(heatRow?.recent_position_pct)}" in part
          and "value={heatLatest ? num(obs.low_participation_streak) : num(heatRow?.low_participation_days)}" in part)
    check("最新一日的判断：history 行的日期等于 observation 的数据日", "const heatLatest = heatHover == null || heatRow?.date === obs.trade_date" in part)

    # 1 卖压两张卡的历史
    check("「卖压缓和程度」卡有走势（series=spSeries1，有效点不足 2 个不画）", "label=\"卖压缓和程度（1 日变化，正值为缓和）\" text={spChange1 == null ? '—' : fmt.signed(spChange1, 3)} series={spark(spSeries1)}" in part)
    check("「近 3 日卖压趋势」卡有走势（series=spSeries3，有效点不足 2 个不画）", "label=\"近 3 日卖压趋势（斜率，正值为缓和）\" text={spChange3 == null ? '—' : fmt.signed(spChange3, 4)} series={spark(spSeries3)}" in part)
    check("两张卡的走势取网关换算好的 sell_pressure_change_1d / 3d（页面不再换算方向）",
          'const spSeries1 = partHist.map((r) => num(r.sell_pressure_change_1d))' in part and 'const spSeries3 = partHist.map((r) => num(r.sell_pressure_change_3d))' in part)
    check("回看卖压时最新一日取 observation、其余取 history 行",
          "const spChange1 = spLatest ? num(obs.sell_pressure_change_1d) : num(spRow?.sell_pressure_change_1d)" in part
          and "const spChange3 = spLatest ? num(obs.sell_pressure_change_3d) : num(spRow?.sell_pressure_change_3d)" in part)
    check("卖出占比回看：history 的百分数换成比例，和当日值同一格式", "const pctToRatio = (v: unknown) =>" in part and ": pctToRatio(spRow?.selling_share_reference_pct)" in part)

    # 4 缺数区间
    check("卖压走势图下写出连续缺数的区间", "const pressureGap = stretchNote(nullStretches(partHist.map((r) => r.date), pressureRaw))" in part and "{pressureGap &&" in part)
    check("卖压走势图接了回看（和三张卡指向同一天）", 'refLines={[{ y: 30 }, { y: 70 }]} onHover={setSpHover}' in part)

    # 2 股权风险补偿纵轴
    check("股权风险补偿走势图的纵轴按数值范围缩放", "yDomain={compAxis?.domain}" in part and 'compAxis && \' · 纵轴按数值范围缩放，不从 0 起画\'' in part)

    # 5 开盘五分钟覆盖
    check("覆盖不全时写明差在哪（开盘分钟线不完整、没有分钟线、没有开盘分钟记录）",
          "o5Row?.open5_incomplete_count" in part and "o5Row?.open5_unavailable_count" in part and "expected - observed" in part
          and "{o5Uncovered && `；${o5Uncovered}不计入`}" in part)
    check("「不完整」按中台的判定写：不足 5 根，或 20 日量能基准不够（不再只写「分钟线不足 5 根」）；计入的写「数据可用」",
          "开盘分钟线不完整的 ${fmt.num(inc, 0)} 只（不足 5 根，或 20 日量能基准不够）" in part and "分钟线不足 5 根的" not in part
          and "开盘头 5 分钟数据可用的有" in part and "分钟线齐全的有" not in part)
    check("覆盖率的分母写沪深、不含北交所，不再写「全部上市股票」",
          "占沪深上市股票数的比例，不含北交所" in part and "全部上市股票" not in part)
    check("缺口说明跟着悬停的那天走：回看时写那天的日期和数字，不再永远是当日（12-07 用户看 11-10 时说明还是 12-04）",
          "o5Partial = o5Row?.coverage_ratio" in part and "o5Row.expected_stock_count" in part
          and "`${o5Row.trade_date} 覆盖不全`" in part and "10-13 分钟底表真丢" in part and "新股上市不足 20 日" in part)
    check("中台按原因拆分的两列（baseline/bars）字段上线后，说明按原因分写；未上线时照旧合并一句",
          "open5_incomplete_baseline_count" in part and "open5_incomplete_bars_count" in part
          and "当天开盘分钟线不足 5 根或没有分钟线的" in part and "20 日量能基准不够的" in part)
    check("「没有开盘分钟线」补上新股上市首日等成因说明（12-07 用户追问 89% 的构成）",
          "当天没有开盘分钟线的" in part and "新股上市首日" in part)
    sup = (ROOT / "backend/insight_api/supplement.py").read_text(encoding="utf-8")
    check("open5 历史曲线取 60 个交易日（原 20 天时，页面最左边是 10-13 拖累的 11-09/11-10，修复后的 10 月段看不到）",
          '"open5_history"' in sup and re.search(r'"open5_history".*?"sessions": "60"', sup, re.S) is not None)

    # 7 日历
    check("事件日历不再默认弹「所选时间范围超出了当日数据的覆盖范围」", "所选时间范围超出了当日数据的覆盖范围" not in cal)
    check("事件日历在面板说明里写明事件登记到哪一天", "win.complete === false && '（事件登记到这里，之后的日子暂无数据）'" in cal)

    # 6 梯队
    check("涨停、跌停梯队都不列家数为 0 的档（家数缺失的保留）", th.count(".filter((t) => t.count !== 0)") == 2, th.count(".filter((t) => t.count !== 0)"))
    check("有实际连板数时，最高连板按当日实际值写；没有时仍说明只分到「4 板及以上」",
          "最高连板是当日涨停个股里实际最高的连板数。" in th
          and "数据源的梯队只分首板、2 连板、3 连板、4 板及以上四档，4 板以上没有拆到具体几连板" in th)
    check("个股标签显示最近封板时间，和首次相同的不重复显示；没给的不补 0",
          "s.last_seal_time !== s.first_seal_time" in (ROOT / "web/src/components/charts/TierBoard.tsx").read_text(encoding="utf-8")
          and "不补 0" in th)

    check("gaps.ts 导出连续缺数区间的两个工具", "export function nullStretches" in gaps and "export function stretchNote" in gaps)


def javascript():
    """页面里的纯函数（纵轴范围、缺数区间及其说明）原样抽出来，用 Node 自带的类型擦除跑一遍。
    这几个函数只用了可擦除的 TS 语法（参数和返回值标注），Node 22.6+ 可直接运行；更低版本记为不通过。"""
    major, minor = (int(x) for x in subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip().lstrip("v").split(".")[:2])
    if (major, minor) < (22, 6):
        check("Node 22.6+（用自带的类型擦除运行页面里的纯函数）", False, f"node {major}.{minor}")
        return
    part = (ROOT / "web/src/pages/Participation.tsx").read_text(encoding="utf-8")
    gaps = (ROOT / "web/src/lib/gaps.ts").read_text(encoding="utf-8")
    a = part.index("const niceStep =")
    b = part.index("\n}\n", part.index("const niceDomain = ")) + 3
    src = part[a:b] + "\n" + gaps[gaps.index("/** 一条曲线里连续缺数的区间"):] + """
console.log(JSON.stringify({
  a: niceDomain([2.30, 2.55, 2.80, 3.10]), b: niceDomain([5, 5, 5]), c: niceDomain([-0.5, 0.3, 0.1]),
  d: niceDomain([1]), e: niceDomain([]), f: niceDomain([2.501, 2.509]), g: niceDomain([120.3, 121.0, 119.8]),
  s1: nullStretches(['09-04','09-07','09-08','09-09','09-10','09-11','09-14'], [60, 61, null, undefined, null, 55, 57]),
  s2: stretchNote([['2026-09-08', '2026-09-10']]), s3: stretchNote([]), s4: stretchNote([['2026-09-08','2026-09-08']]),
  s5: stretchNote([['2026-09-08', '2026-09-10'], ['2026-10-09','2026-10-09'], ['2026-11-02','2026-11-04'], ['2026-11-20','2026-11-20']]),
}));
"""
    flag = [] if (major, minor) >= (23, 6) else ["--experimental-strip-types"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "followups.mts"
        path.write_text(src, encoding="utf-8")
        r = subprocess.run(["node", *flag, str(path)], capture_output=True, text=True, cwd=tmp)
    if r.returncode != 0 or not r.stdout.strip().startswith("{"):
        check("纵轴范围、缺数区间两个纯函数能跑", False, (r.stderr or r.stdout)[-400:])
        return
    o = json.loads(r.stdout)
    check("纵轴范围 [2.30, 3.10] → 2.2 至 3.2，刻度 1 位小数", o["a"] == {"domain": [2.2, 3.2], "decimals": 1}, o["a"])
    check("一路相同的序列也给出上下各一档的范围（5 → 4.8 至 5.2）", o["b"] == {"domain": [4.8, 5.2], "decimals": 1}, o["b"])
    check("跨 0 的序列范围取整后仍包含全部数值（−0.6 至 0.4）", o["c"] == {"domain": [-0.6, 0.4], "decimals": 1}, o["c"])
    check("只有一个点或没有数据时不指定范围", o["d"] is None and o["e"] is None, (o["d"], o["e"]))
    check("波动很小时刻度多留小数（2.5 至 2.51，3 位）", o["f"] == {"domain": [2.5, 2.51], "decimals": 3}, o["f"])
    check("数值在 100 以上时范围包含全部数值", o["g"]["domain"][0] <= 119.8 and o["g"]["domain"][1] >= 121.0, o["g"])
    check("连续缺数的日子合成一段（09-08 至 09-10），前后的有值日子不算", o["s1"] == [["09-08", "09-10"]], o["s1"])
    check("缺数说明：「无数据：09-08 至 09-10（数据源缺数，不补值）。」", o["s2"] == "无数据：09-08 至 09-10（数据源缺数，不补值）。", o["s2"])
    check("没有缺数时说明为空串", o["s3"] == "", o["s3"])
    check("只缺一天写「无数据：09-08…」", o["s4"] == "无数据：09-08（数据源缺数，不补值）。", o["s4"])
    check("超过 3 段只列前 3 段并写总段数", o["s5"] == "无数据：09-08 至 09-10、10-09、11-02 至 11-04 等 4 段（数据源缺数，不补值）。", o["s5"])


if __name__ == "__main__":
    gateway()
    frontend()
    javascript()
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, d in RESULTS:
        print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {d}"))
    print(f"\n12-06 七项跟进: {len(RESULTS) - len(bad)}/{len(RESULTS)} passed")
    sys.exit(1 if bad else 0)
