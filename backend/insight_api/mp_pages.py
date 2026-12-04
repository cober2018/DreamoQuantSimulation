"""小程序一期四个公开页（ZS-147）：用 miniprogram 账号取数，只向上游要小程序页面实际显示的字段。

- 网页用的 public_modules 会把网页要的全部字段一起请求；miniprogram 套餐只给小程序用到的字段，
  请求里只要有一个字段没授权，中台就整个视图拒绝。所以公开接口单独走这里，不和网页共用请求字段。
- 返回的形状和 public_modules 相同（同一套 trim、内容守卫），只是没有小程序不显示的部分。
- 涨停家数用连板梯队相加，跌停用 limit_down_count；不请求 tier_counts、limit_down_tiers 这类带个股名单的字段。
- 宏观日历（ZS-148）用中台 public-macro-overview/calendar：按事件类别只显示宏观事件和行业事件，范围开关在 mp_datasets。
"""
from __future__ import annotations

import logging
from datetime import timedelta, timezone
from typing import Any, Dict, List, Optional

from .projection import clean, envelope, first, issue_gaps, null_missing_counts, pick, status_from, to_float, to_int
from .public_modules import (
    BREADTH, FACTS, LADDER, POOL_CURRENT, IDX_TYPES, INDUSTRY_RENAME, _ctx, _date, _latest, _source,
)
from .content_scope import gap
from .mp_datasets import CALENDAR, CALENDAR_CATEGORIES, CALENDAR_SCOPE, stock_code_hits
from .upstream import Upstream, UpstreamError

log = logging.getLogger(__name__)

# 服务/视图 → 向 miniprogram 账号请求的字段（只列小程序页面显示或算显示值要用的）
MP_FIELDS: Dict[tuple, List[str]] = {
    BREADTH: ["up_count", "down_count", "turnover_yi"],                     # 上涨、下跌家数，上涨占比，成交额
    FACTS: ["industry_code", "industry_name", "sector_return", "level"],    # 板块名、当日涨跌幅；level 只用来筛一级行业，不返回
    LADDER: ["tier", "count"],                                              # 各梯队家数相加 = 涨停家数
    POOL_CURRENT: ["trade_date", "broken_board_count", "limit_down_count"],  # 炸板、跌停家数
}


# 后台给 public 勾指标时按 miniprogram 账号的上游授权检查；这里的取法和网页不同的指标，按这里实际要的字段检查
MP_UPSTREAM: Dict[str, tuple] = {
    "themes.structure.limit_up_count": tuple((LADDER[0], LADDER[1], f) for f in MP_FIELDS[LADDER]),
    "calendar.events.previous_value": ((CALENDAR.service, CALENDAR.view, "previous_value"),),
    "calendar.events.actual_value": ((CALENDAR.service, CALENDAR.view, "actual_value"),),
}


async def _get(up: Upstream, target, trade_date: Optional[str] = None, **params):
    service, view = target
    return await up.fetch(service, {"view": view, "trade_date": trade_date or "latest",
                                    "fields": ",".join(MP_FIELDS[target]), **params})


async def overview(up: Upstream, trade_date: Optional[str] = None) -> Dict[str, Any]:
    ids = ["CNT-002", "CNT-004"]
    res = await _get(up, BREADTH)
    row = first(res.rows)
    if not row:
        return envelope("overview", ids, up.data_mode, status="empty", latest_available_date=_latest(res))
    up_n, down_n = to_int(row.get("up_count")), to_int(row.get("down_count"))
    total = (up_n or 0) + (down_n or 0)
    data = {
        "up_count": up_n,
        "down_count": down_n,
        "up_ratio": clean(up_n / total) if total and up_n is not None else None,
        "turnover_yi": clean(to_float(row.get("turnover_yi"))),
        "units": {"turnover_yi": "亿元"},
    }
    return envelope("overview", ids, up.data_mode, trade_date=_date(res), status=status_from([], res.issues),
                    sources=[_source(BREADTH[0], res)], gaps=issue_gaps("CNT-002", res.issues), data=data)


async def industries(up: Upstream, trade_date: Optional[str], idx_type: str) -> Dict[str, Any]:
    ids = ["CNT-014", "CNT-015", "CNT-016", "CNT-020"]
    res = await _get(up, FACTS, idx_type=idx_type)
    if not res.rows:
        return envelope("industries", ids, up.data_mode, status="empty", latest_available_date=_latest(res))
    out_names = {v: k for k, v in INDUSTRY_RENAME.items()}            # 中台字段名 → 本平台输出名（industry_code → sector_code）
    rows = [r for r in res.rows if isinstance(r, dict)]
    gaps = issue_gaps("CNT-014", res.issues)
    # ZS-152（用户 12-04 定「一级 31 个」）：行业板块是东财一、二、三级混在一起（31 + 128 + 337），公开接口只给一级。
    # level 是中台原值（DA-227：11-20 起行业板块没有空值）；万一整批都没有 level，照旧全给并注明，不按名称推算
    if idx_type == "行业板块":
        lv1 = [r for r in rows if to_int(r.get("level")) == 1]
        if lv1:
            rows = lv1
        else:
            gaps = [*gaps, gap("CNT-014", "行业层级暂缺，显示的是全部层级的行业板块")]
    items = [pick(r, {out_names.get(f, f): f for f in MP_FIELDS[FACTS] if f != "level"}) for r in rows]
    items.sort(key=lambda x: (x["sector_return"] is None, -(x["sector_return"] or 0)))
    return envelope("industries", ids, up.data_mode, trade_date=_date(res), status=status_from([], res.issues),
                    sources=[_source(FACTS[0], res)], gaps=gaps,
                    data={"idx_type": idx_type, "idx_types": list(IDX_TYPES), "items": items})


async def themes(up: Upstream, trade_date: Optional[str] = None) -> Dict[str, Any]:
    """只给涨停、跌停、炸板三个家数（小程序情绪页的「涨停跌停」卡片）。"""
    ids = ["CNT-025"]
    cur = await _get(up, POOL_CURRENT)
    row = first(cur.rows)
    if not isinstance(row, dict):
        return envelope("themes", ids, up.data_mode, status="empty", latest_available_date=_latest(cur))
    td = _date(cur) or (str(row.get("trade_date"))[:10] if row.get("trade_date") else None)
    gaps: List[Dict[str, Any]] = []
    limit_up = None
    try:
        lres = await _get(up, LADDER, td)
        counts = [to_int(t.get("count")) for t in lres.rows if isinstance(t, dict)]
        if counts:
            limit_up = sum(c for c in counts if c is not None)
    except UpstreamError as e:
        gaps.append(gap("CNT-025", f"连板梯队不可用: {e}"))
    structure = {"limit_up_count": limit_up, "broken_board_count": to_int(row.get("broken_board_count")),
                 "limit_down_count": to_int(row.get("limit_down_count"))}
    structure = null_missing_counts(structure, _ctx(cur).get("missing_sources"))   # 缺源给「—」，不给 0（ZS-156）
    return envelope("themes", ids, up.data_mode, trade_date=td, status=status_from(gaps, cur.issues),
                    sources=[_source(POOL_CURRENT[0], cur)], gaps=gaps + issue_gaps("CNT-025", cur.issues),
                    data={"structure": structure})


async def calendar(up: Upstream, trade_date: Optional[str] = None, days: int = 14) -> Dict[str, Any]:
    """事件是未来的发布，不是 A 股收盘数据：不套 21:30 上限（套了会把晚于上限日的事件都去掉），窗口从今天起算。"""
    ids = ["CNT-034", "CNT-035"]
    res = await up.fetch(CALENDAR.service, {"view": CALENDAR.view, "fields": ",".join(CALENDAR.fields),
                                            "window_days": str(days), "scope": CALENDAR_SCOPE}, visible_cap=False)
    start = up.clock().astimezone(timezone(timedelta(hours=8))).date()
    events = [{ours: e.get(theirs) for theirs, ours in CALENDAR.fields.items()} for e in res.rows if isinstance(e, dict)]
    events = [e for e in events if e.get("category") in CALENDAR_CATEGORIES]
    kept = []
    for e in events:            # 标题带股票代码（上游内容我们控制不了）：整条不显示，日志只记日期和类别，不记标题
        if stock_code_hits(e.get("title")):
            log.warning("小程序日历：标题含股票代码，已丢掉一条事件 date=%s category=%s", e.get("event_date"), e.get("category"))
        else:
            kept.append(e)
    events = kept
    events.sort(key=lambda e: (str(e.get("event_date") or ""), str(e.get("event_time") or "")))
    data = {"window": {"start_date": start.isoformat(), "end_date": (start + timedelta(days=days - 1)).isoformat(),
                       "complete": None},
            "view_days": days, "events": events}
    status = status_from([], res.issues)
    if status == "ok" and not events:
        status = "empty"
    return envelope("calendar", ids, up.data_mode, trade_date=start.isoformat(), status=status,
                    sources=[_source(CALENDAR.service, res)], gaps=issue_gaps("CNT-034", res.issues), data=data)
