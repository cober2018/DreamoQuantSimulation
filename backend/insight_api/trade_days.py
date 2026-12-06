"""历史序列里整天缺的交易日（12-03 用户报：涨停、封板率显示成 0；整天缺的日子悄悄不见）。

数据中台没有对外的交易日历视图，交易日按三个序列日期的并集算：涨跌家数（breadth-history）、
股票池历史本身、上证指数日线（index history，000001.SH）。三个都缺的日子仍然会漏掉（回执写明这个限制）。
缺的日子补一行：取值全部 None，并标 missing=True，页面保留这一天、标出缺口，不补 0。
参与度历史（12-06）也用它：中台 history 视图不返回 data_status=missing 的日子，行按 date 排，用 date_key 指定。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .upstream import Upstream, UpstreamError

log = logging.getLogger(__name__)

# 末尾一项是这个来源的 sessions 在中台合同里允许的取值（contracts.py）：涨跌家数 20/60，指数日线 20/60/252，
# 别的值中台整条 422。12-06 查生产日志发现：题材页按 10 个交易日去要，从 12-03 上线起每次都被拒，补缺口在题材页从未生效
CALENDAR_SOURCES = (
    ("public-market-participation", {"view": "breadth-history", "fields": "trade_date"}, "trade_date", (20, 60)),
    ("public-market-index-position", {"view": "history", "fields": "date,index_code", "index_code": "000001.SH"}, "date",
     (20, 60, 252)),
)


async def _dates(up: Upstream, service: str, params: Dict[str, str], key: str, trade_date: Optional[str],
                 sessions: int, allowed: Tuple[int, ...]) -> List[str]:
    # 日历只是取交易日，多取几天无妨：按「不小于所需天数的最小可用值」去要；所需天数超过上限时要上限（能并出的日子少一些）
    want = min((a for a in allowed if a >= sessions), default=max(allowed))
    try:
        res = await up.fetch(service, {**params, "trade_date": trade_date or "latest", "sessions": str(want)})
    except UpstreamError as e:      # 日历只用来补缺口，取不到就少一个来源，不影响主数据
        log.warning("trade days %s unavailable: %s", service, e)
        return []
    return [str(r.get(key))[:10] for r in res.rows if isinstance(r, dict) and r.get(key)]


async def calendar(up: Upstream, trade_date: Optional[str], sessions: int) -> List[str]:
    got = await asyncio.gather(*[_dates(up, s, p, k, trade_date, sessions, a) for s, p, k, a in CALENDAR_SOURCES])
    return sorted({d for part in got for d in part})


def fill_missing_days(rows: List[Dict[str, Any]], days: Iterable[str], sessions: int,
                      blank: Iterable[str], date_key: str = "trade_date") -> List[Dict[str, Any]]:
    """rows 按日期排（键是 date_key，默认 trade_date）；days 为交易日历。返回最近 sessions 个交易日，缺的日子补
    {日期, 各字段 None, missing: True}。不晚于序列最后一天（所选交易日），不早于窗口。"""
    have = {r[date_key]: r for r in rows if r.get(date_key)}
    if not have and not days:
        return rows
    end = max(have) if have else max(days)
    all_days = sorted({d for d in (*have, *days) if d <= end})[-sessions:]
    keys = list(blank)
    # blank 里带着日期键时跳过它，否则会把刚填的日期盖成空
    return [have.get(d) or {date_key: d, **{k: None for k in keys if k != date_key}, "missing": True} for d in all_days]
