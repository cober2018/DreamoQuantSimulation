"""补充视图（ZS-117 精简版所需）：只读取数据中台已对外的视图，按白名单挑字段，不做任何判断加工
（三个例外只做算术：limit_history 按题材页同一套计算把梯队计数换算成涨停数和炸板率；
breadth_history 按总览同一算法补上涨占比；participation_history 把卖压变化的百分点换算回 observation 的比例口径）。

每个条目：service/view 为中台视图；perm 为页面权限点；params 为固定请求参数；fields 为白名单；
history 视图按 sessions 取序列；index_history 对每个指数分别取一次。
"""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
import logging
from typing import Any, Dict, List, Optional

from .projection import clean, pick, to_float, to_int
from .upstream import FetchResult, Upstream, UpstreamError

log = logging.getLogger(__name__)

# 与中台指数一览（overview 视图）同一组指数。深证成指 399001.SZ 早先不在中台指数池里、被拿掉；中台 overview 现已返回它，
# 「主要指数一览」的 60 日走势跟着加回（12-04 总控复核）。某只指数取不到只影响它自己，其余照常
INDEX_CODES = ["000001.SH", "399001.SZ", "000016.SH", "399006.SZ", "000688.SH", "000300.SH", "000905.SH", "000852.SH", "000985.SH"]

SUPPLEMENT: Dict[str, Dict[str, Any]] = {
    "index_overview": {
        "service": "public-market-index-position", "view": "overview", "perm": "page.overview", "params": {},
        # 套餐未授权的字段（volatility_pct、price_date、valuation_date、valuation_position_252d_pct、valuation_state_252d）不请求，否则整条 403
        "fields": ["date", "index_code", "index_name", "close", "valuation", "return_1d_pct", "return_20d_pct",
                   "drawdown_pct", "valuation_position_5y_pct"],
        # ZS-173 R10：市盈率在近 5 年里的分位（0–100）。中台契约写明已在模板里；万一被拒（4xx），去掉它再取一次，指数一览照常
        "optional": ["valuation_position_5y_pct"],
        # 两个估值字段和参与度页的估值同档（VIP 起，ZS-173 契约 R10 建议档位）：没有这个权限的账号返回里去掉
        "field_perms": {"valuation": "page.participation", "valuation_position_5y_pct": "page.participation"},
    },
    "index_history": {
        "service": "public-market-index-position", "view": "history", "perm": "page.overview",
        "params": {"sessions": "60"}, "per_index": True,
        # status 未授权，不请求
        "fields": ["date", "index_code", "close", "valuation"],
    },
    "pool_counts": {
        "service": "public-limit-pool-structure", "view": "pool-counts", "perm": "page.overview", "params": {},
        "fields": ["pool", "window_days", "count", "status", "reason", "latest_date", "lag_days"],
    },
    "limit_history": {
        # 涨停、炸板、跌停的当日值与近 60 个交易日序列（总览「近 60 日回看」，12-03）。中台该视图 sessions 上限 20，
        # 按 pages 往前翻 3 页（每页以上一页最早一天的前一天为截止日）拼成 60 天。最后一行是所选交易日。
        # 涨停数 = 各连板梯队个股数之和，炸板率 = 炸板数 / (涨停数 + 炸板数)，与题材页同一套计算（_board_counts）
        "service": "public-limit-pool-structure", "view": "history", "perm": "page.overview",
        "params": {"sessions": "20"}, "pages": 3, "board_counts": True,
        "fields": ["trade_date", "tier_counts", "broken_board_count", "limit_down_count"],
    },
    "breadth_history": {
        # 全市场上涨、下跌家数与成交额的近 60 个交易日序列（中台 2026-11-22 确认 insight-svip-v1 已授权这些字段）。
        # 上涨占比 = 上涨 ÷（上涨 + 下跌），与总览当日值同一算法
        "service": "public-market-participation", "view": "breadth-history", "perm": "page.overview",
        "params": {"sessions": "60"}, "up_ratio": True,
        # up_turnover_share：上涨个股成交额占比（0–1），总览回看的成交额柱子里标出上涨部分（12-03）
        "fields": ["trade_date", "index_code", "index_change_pct", "up_count", "down_count", "turnover_yi", "up_turnover_share", "data_status"],
    },
    "participation_history": {
        "service": "public-market-participation", "view": "history", "perm": "page.participation",
        # heat、participation_state、pressure_state 未授权，不请求（请求任何一个未授权字段整条 403）。
        # recent_position_pct：成交额分位（60 日）的逐日值，中台标注与 observation.participation_pctile_60d 同源；
        # insight-svip-v1 已授权（ZS-117 2026-11-20 核对），ZS-164 加上给参与热度那张卡画走势线
        # pressure_change_pp / pressure_trend_pp：「卖压缓和程度（1 日变化）」「近 3 日卖压趋势」的逐日值（12-06 用户报这两张卡
        # 没有历史）。中台给的是解读口径（百分点，负值为缓和），取回后换算成 observation 的口径，见 _with_pressure_change
        "params": {"sessions": "60"},
        "fields": ["date", "turnover", "relative_turnover", "recent_position_pct",
                   "low_participation_days", "duration_is_lower_bound", "selling_pressure_pct",
                   "pressure_change_pp", "pressure_trend_pp",
                   "selling_share_reference_pct", "buy_sell_change_pp"],
        # 对外比 fields 多出的字段：由 pressure_change_pp / pressure_trend_pp 换算而来（见 _with_pressure_change），
        # 这两个中台字段本身不出网关。输出字段 = fields 去掉这两个 + derived
        "derived": ["sell_pressure_change_1d", "sell_pressure_change_3d"],
        "pressure_change": True,
        # 中台 history 视图不返回 data_status=missing 的日子，不补的话图上会把缺的日子悄悄连过去。
        # 和涨停序列一样按交易日补一行缺口（12-06 中台核对：线上 9 月每天的卖压分位都有值，目前没有这样的日子）
        "fill_days": True,
    },
    "compensation_history": {
        # 该视图不支持 sessions；不传时返回全部（按日期升序），取最后 60 行
        "service": "public-market-compensation", "view": "history-position", "perm": "page.participation",
        "params": {}, "tail": 60, "fields": ["date", "compensation_pct"],
    },
    "style_history": {
        "service": "public-market-style-rotation", "view": "history", "perm": "page.participation",
        "params": {"sessions": "20"}, "fields": ["key", "name", "strength", "z_score", "strength_series", "missing_reason"],
    },
    "open5_history": {
        "service": "public-daily-review-summary", "view": "open5-history", "perm": "page.history",
        # 60：和参与度、卖压两条曲线同一窗口（合同收 20/60）。原先 20 天时，页面曲线最左边是 10-13 缺口
        # 拖累的 11-09/11-10（~89%），修复后的 10 月段根本不在显示范围里，用户看不出修复效果（12-07 用户报）
        "params": {"sessions": "60"},
        "drop_unavailable": True,
        "fields": ["trade_date", "expected_stock_count", "open5_ready_count", "close_ready_count",
                   "open5_observed_count", "open5_incomplete_count", "open5_unavailable_count", "coverage_ratio",
                   "positive_open5_ratio", "continuation_ratio", "over_response_ratio", "data_status"],
    },
}


async def _one(up: Upstream, name: str, spec: Dict[str, Any], trade_date: Optional[str], extra: Dict[str, str]):
    fields = spec["fields"]
    while True:
        params = {"view": spec["view"], "trade_date": trade_date or "latest",
                  "fields": ",".join(fields), **spec["params"], **extra}
        try:
            res: FetchResult = await up.fetch(spec["service"], params)
            break
        except UpstreamError as e:
            # 原因只写日志，不返回给页面（错误文本含内部服务名）
            log.warning("supplement %s upstream error: %s params=%s", name, e, sorted(params.keys()))
            # 新加的字段被中台拒绝（4xx）时，去掉 optional 再取一次；输出里这些字段为空
            if fields is spec["fields"] and spec.get("optional") and e.status and 400 <= e.status < 500:
                fields = [f for f in fields if f not in spec["optional"]]
                continue
            return None
    return [pick(r, spec["fields"]) for r in res.rows if isinstance(r, dict)]


def strip_fields(name: str, rows: List[Dict[str, Any]], can) -> List[Dict[str, Any]]:
    """按 field_perms 去掉当前账号没有权限的字段（键整个去掉，不是置空）。"""
    hidden = [f for f, perm in SUPPLEMENT[name].get("field_perms", {}).items() if not can(perm)]
    return [{k: v for k, v in r.items() if k not in hidden} for r in rows] if hidden else rows


async def load(up: Upstream, name: str, trade_date: Optional[str]) -> Dict[str, Any]:
    """返回 {rows: [...]} 或 {rows: None, reason: str}。失败不抛出，只标注。指数序列并发读取。"""
    spec = SUPPLEMENT[name]
    if spec.get("per_index"):
        parts = await asyncio.gather(*[_one(up, name, spec, trade_date, {"index_code": c}) for c in INDEX_CODES])
        if all(p is None for p in parts):
            return {"rows": None, "reason": "暂不可用"}
        rows = [r for p in parts if p for r in p]
    elif spec.get("pages"):
        rows, end = [], trade_date
        for i in range(spec["pages"]):
            got = await _one(up, name, spec, end, {})
            if got is None:
                if i == 0:
                    return {"rows": None, "reason": "暂不可用"}
                break                       # 后面的页取不到：用已有的，前面缺的日子由下面补缺口标出
            days = sorted(str(r.get("trade_date"))[:10] for r in got if r.get("trade_date"))
            if not days:
                break
            rows = got + rows
            end = (date.fromisoformat(days[0]) - timedelta(days=1)).isoformat()
        seen = set()
        rows = [r for r in rows if not (str(r.get("trade_date"))[:10] in seen or seen.add(str(r.get("trade_date"))[:10]))]
    else:
        got = await _one(up, name, spec, trade_date, {})
        if got is None:
            return {"rows": None, "reason": "暂不可用"}
        rows = got
    if spec.get("tail"):
        rows = rows[-spec["tail"]:]
    if spec.get("drop_unavailable"):
        # 上游标 unavailable 的日子没有可用值（分母也还是老口径，如 09-04 的 5600），画在曲线上是个贴地的假 0，
        # 丢掉它。partial 的日子有真实值，留着（12-07 用户看曲线时发现 09-04 是 0%）
        rows = [r for r in rows if r.get("data_status") != "unavailable"]
    if spec.get("pressure_change"):
        rows = _with_pressure_change(rows)
    if spec.get("fill_days") and rows:
        from . import trade_days
        n = int(spec["params"]["sessions"])
        rows = trade_days.fill_missing_days(rows, await trade_days.calendar(up, trade_date, n), n,
                                            list(rows[0]), date_key="date")
    if spec.get("board_counts"):
        rows = _limit_rows(rows)
        # 整天缺的交易日补一行（全 None、missing）：总览的涨跌停曲线保留这一天并标出缺口
        from . import trade_days
        n = int(spec["params"].get("sessions", "20")) * int(spec.get("pages", 1))
        rows = trade_days.fill_missing_days(rows, await trade_days.calendar(up, trade_date, n), n,
                                            ("limit_up_count", "broken_board_count", "limit_down_count", "broken_board_rate"))
    if spec.get("up_ratio"):
        rows = _breadth_rows(rows)
    return {"rows": rows, "reason": None}


def _with_pressure_change(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把中台 history 的 pressure_change_pp / pressure_trend_pp 换成 observation 视图的口径。
    中台这两个是解读口径（百分点，负值为缓和），按中台自己的定义等于 −100 × observation 的
    sell_pressure_change_1d / sell_pressure_change_3d（比例，正值为缓和）；这里除以 −100 换回去，
    页面「卖压缓和程度」「近 3 日卖压趋势」两张卡的走势和当日值用同一单位。缺数保持空值，不补 0。"""
    out = []
    for r in rows:
        one, three = to_float(r.pop("pressure_change_pp", None)), to_float(r.pop("pressure_trend_pp", None))
        out.append({**r,
                    "sell_pressure_change_1d": clean(-one / 100) if one is not None else None,
                    "sell_pressure_change_3d": clean(-three / 100) if three is not None else None})
    return out


def _limit_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把梯队计数换算成涨停数和炸板率，按日期升序输出；口径复用题材页的 _board_counts，不另写一套。"""
    from .public_modules import _board_counts  # 延迟导入：public_modules 体量大，只有这个视图用到
    out = []
    for r in sorted(rows, key=lambda x: str(x.get("trade_date"))):
        c = _board_counts(r)
        if c:
            out.append({"trade_date": str(r.get("trade_date"))[:10], "limit_up_count": c["limit_up_count"],
                        "broken_board_count": c["broken_board_count"], "limit_down_count": c["limit_down_count"],
                        "broken_board_rate": c["broken_board_rate"]["value"]})
    return out


def _breadth_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按日期升序，补上涨占比。缺数的日子（家数为 null）占比也是 null，不补 0。"""
    out = []
    for r in sorted(rows, key=lambda x: str(x.get("trade_date"))):
        up_n, down_n = to_int(r.get("up_count")), to_int(r.get("down_count"))
        total = (up_n or 0) + (down_n or 0)
        out.append({**r, "trade_date": str(r.get("trade_date"))[:10],
                    "up_ratio": clean(up_n / total) if total and up_n is not None else None})
    return out
