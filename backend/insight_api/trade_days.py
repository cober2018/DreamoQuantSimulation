"""涨停类历史序列的缺口（12-03 用户报：涨停、封板率显示成 0；整天缺的日子悄悄不见）。

数据中台没有对外的交易日历视图，交易日按三个序列日期的并集算：涨跌家数（breadth-history）、
股票池历史本身、上证指数日线（index history，000001.SH）。三个都缺的日子仍然会漏掉（回执写明这个限制）。
缺的日子补一行：取值全部 None，并标 missing=True，页面保留这一天、标出缺口，不补 0。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Iterable, List, Optional

from .upstream import Upstream, UpstreamError

log = logging.getLogger(__name__)

CALENDAR_SOURCES = (
    ("public-market-participation", {"view": "breadth-history", "fields": "trade_date"}, "trade_date"),
    ("public-market-index-position", {"view": "history", "fields": "date,index_code", "index_code": "000001.SH"}, "date"),
)


async def _dates(up: Upstream, service: str, params: Dict[str, str], key: str, trade_date: Optional[str],
                 sessions: int) -> List[str]:
    try:
        res = await up.fetch(service, {**params, "trade_date": trade_date or "latest", "sessions": str(sessions)})
    except UpstreamError as e:      # 日历只用来补缺口，取不到就少一个来源，不影响主数据
        log.warning("trade days %s unavailable: %s", service, e)
        return []
    return [str(r.get(key))[:10] for r in res.rows if isinstance(r, dict) and r.get(key)]


async def calendar(up: Upstream, trade_date: Optional[str], sessions: int) -> List[str]:
    got = await asyncio.gather(*[_dates(up, s, p, k, trade_date, sessions) for s, p, k in CALENDAR_SOURCES])
    return sorted({d for part in got for d in part})


def fill_missing_days(rows: List[Dict[str, Any]], days: Iterable[str], sessions: int,
                      blank: Iterable[str]) -> List[Dict[str, Any]]:
    """rows 按 trade_date；days 为交易日历。返回最近 sessions 个交易日，缺的日子补 {trade_date, 各字段 None, missing: True}。
    不晚于序列最后一天（所选交易日），不早于窗口。"""
    have = {r["trade_date"]: r for r in rows if r.get("trade_date")}
    if not have and not days:
        return rows
    end = max(have) if have else max(days)
    all_days = sorted({d for d in (*have, *days) if d <= end})[-sessions:]
    keys = list(blank)
    return [have.get(d) or {"trade_date": d, **{k: None for k in keys}, "missing": True} for d in all_days]
