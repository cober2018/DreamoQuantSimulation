"""每日盘后快照 /daily/YYYY-MM-DD（12-09 总控派）：不用登录，网关直接输出纯 HTML，给推广稿引用公开来源。

- 只放全市场汇总的事实：主要指数收盘和涨跌幅、成交额、上涨下跌家数和上涨占比、上涨股成交占比、涨跌停和炸板、封板率。
  不放个股、评分和任何判断。每一项写成能直接摘录的整句，带数据日期和口径。
- 数字和市场总览同一套接口、同一套算法、同样的小数位：成交额取整到亿元，占比一位小数，指数收盘和涨跌幅两位小数。
  上涨占比 = 上涨 ÷（上涨 + 下跌），封板率 = 涨停 ÷（涨停 + 炸板），涨停数 = 各连板梯队只数之和。
- 取数和小程序公开接口一样，只用 miniprogram 账号（ZS-147）。12-09 c3 只读核对：这里要的服务、视图、字段该账号都已授权，
  能按历史日期取。涨停数取 theme-limit-stats 的 ladder（各梯队只数相加），不用涨跌停 history 的 tier_counts（下面带个股名单，未授权）。
- 只开放可见日上限往前 WINDOW_DAYS 个自然日（约 60 个交易日）。晚于 21:30 可见日、早于窗口、或当天没有数据（非交易日），都是 404。
"""
from __future__ import annotations

import asyncio
import html
import logging
import time
from collections import OrderedDict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Tuple

from .projection import clean, to_float, to_int
from .public_modules import BREADTH, LADDER, POOL_CURRENT, _date
from .upstream import Upstream, UpstreamError

log = logging.getLogger(__name__)

WINDOW_DAYS = 92                   # 约 60 个交易日
INDEX = ("public-market-index-position", "overview")
# 和市场总览首屏、小程序同一组指数
INDEXES = [("000001.SH", "上证指数"), ("399001.SZ", "深证成指"), ("399006.SZ", "创业板指"),
           ("000688.SH", "科创50"), ("000300.SH", "沪深300"), ("000852.SH", "中证1000")]
FIELDS: Dict[tuple, List[str]] = {
    BREADTH: ["up_count", "down_count", "turnover_yi", "up_turnover_share"],
    LADDER: ["tier", "count"],
    POOL_CURRENT: ["trade_date", "broken_board_count", "limit_down_count"],
    INDEX: ["date", "index_code", "index_name", "close", "return_1d_pct"],
}
CACHE_SECONDS = 600
_cache: "OrderedDict[Tuple[str, str], Tuple[float, int, str]]" = OrderedDict()

DISCLAIMER = "本页只列已发生的市场统计数据，不构成投资建议。数据来自知数星耀量化平台，如与交易所公告不一致，以交易所为准。"
BREADTH_SCOPE = "沪深京全部 A 股，含 ST"
LIMIT_SCOPE = "沪深 A 股，不含 ST、*ST 和北交所"


async def _get(up: Upstream, target, day: str):
    """返回 FetchResult；取不到返回 None（原因只写日志）。"""
    try:
        return await up.fetch(target[0], {"view": target[1], "trade_date": day, "fields": ",".join(FIELDS[target])})
    except UpstreamError as e:
        log.warning("daily %s/%s upstream error: %s", target[0], target[1], e)
        return None


# 和市场总览逐字一致：总览有两种取整，这里分别照做（五入都远离零）。
# - toLocaleString / Intl（成交额、家数、上涨占比、封板率、指数收盘）：按数字最短的十进制写法取整，1.005 → 1.01
# - toFixed（上涨股成交占比、指数涨跌幅）：按 double 的精确值取整，1.005 → 1.00
def _intl(v: float, digits: int, scale: int = 1) -> Decimal:
    return (Decimal(repr(float(v))) * scale).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def _tofixed(v: float, digits: int) -> Decimal:
    return Decimal(float(v)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def int_text(v: Optional[float]) -> Optional[str]:
    """成交额、家数：总览 toLocaleString 取整到个位，千分位逗号。"""
    return None if v is None else f"{_intl(v, 0):,.0f}"


def fixed2(v: Optional[float]) -> Optional[str]:
    """指数收盘：总览 fixed2（toLocaleString 两位小数）。"""
    return None if v is None else f"{_intl(v, 2):,.2f}"


def pct_intl(ratio: Optional[float]) -> Optional[str]:
    """上涨占比、封板率：总览回看卡片的 Intl 百分比，一位小数。"""
    return None if ratio is None else f"{_intl(ratio, 1, 100):.1f}%"


def pct_fixed(ratio: Optional[float]) -> Optional[str]:
    """上涨股成交占比：总览 (share * 100).toFixed(1)。"""
    return None if ratio is None else f"{_tofixed(ratio * 100, 1):.1f}%"


def signed_pct2(v: Optional[float]) -> Optional[str]:
    """指数涨跌幅（已是百分数）：总览 fmt.signedPct，toFixed(2)，正数带 +。"""
    return None if v is None else f"{'+' if v > 0 else ''}{_tofixed(v, 2):.2f}%"


def facts(day: str, breadth, ladder, pool, index) -> Optional[Dict[str, Any]]:
    """把四个结果换成页面要的数。涨跌家数那一份不是这一天（非交易日或没数据）就返回 None。"""
    row = breadth.rows[0] if breadth and breadth.rows and isinstance(breadth.rows[0], dict) else None
    if row is None or _date(breadth) != day:
        return None
    up_n, down_n = to_int(row.get("up_count")), to_int(row.get("down_count"))
    total = (up_n or 0) + (down_n or 0)
    out: Dict[str, Any] = {
        "turnover": clean(to_float(row.get("turnover_yi"))),
        "up": up_n, "down": down_n,
        "up_ratio": clean(up_n / total) if total and up_n is not None else None,   # 和网关 _breadth_rows 同一算法
        "up_share": clean(to_float(row.get("up_turnover_share"))),
        "limit_up": None, "limit_down": None, "broken": None, "seal": None, "indexes": [],
    }
    if ladder is not None and _date(ladder) in (day, None) and ladder.rows:
        counts = [to_int(r.get("count")) for r in ladder.rows if isinstance(r, dict)]
        out["limit_up"] = sum(c for c in counts if c is not None)
    prow = next((r for r in (pool.rows if pool else []) if isinstance(r, dict) and str(r.get("trade_date"))[:10] == day), None)
    if prow:
        out["broken"], out["limit_down"] = to_int(prow.get("broken_board_count")), to_int(prow.get("limit_down_count"))
    if out["limit_up"] is not None and out["broken"] is not None and out["limit_up"] + out["broken"] > 0:
        out["seal"] = out["limit_up"] / (out["limit_up"] + out["broken"])
    by_code = {r.get("index_code"): r for r in (index.rows if index else []) if isinstance(r, dict)
               and str(r.get("date"))[:10] == day}
    for code, name in INDEXES:
        r = by_code.get(code)
        out["indexes"].append({"code": code, "name": name,
                               "close": clean(to_float(r.get("close"))) if r else None,
                               "pct": clean(to_float(r.get("return_1d_pct"))) if r else None})
    return out


GAP = "暂缺"


def sentences(day: str, f: Dict[str, Any]) -> List[Tuple[str, List[str], str]]:
    """[(小标题, [整句...], 口径说明)]。缺数的一项写「暂缺」，不写 0。"""
    idx = []
    for i in f["indexes"]:
        close, pct = fixed2(i["close"]), signed_pct2(i["pct"])
        idx.append(f"{day} {i['name']}收盘 {close} 点，涨跌幅 {pct}。" if close and pct
                   else f"{day} {i['name']}收盘和涨跌幅{GAP}。")
    tv = int_text(f["turnover"])
    up, down, ratio = int_text(f["up"]), int_text(f["down"]), pct_intl(f["up_ratio"])
    share = pct_fixed(f["up_share"])
    lu, ld, br, seal = int_text(f["limit_up"]), int_text(f["limit_down"]), int_text(f["broken"]), pct_intl(f["seal"])
    return [
        ("主要指数", idx, "指数收盘点位和较前一交易日的涨跌幅，保留两位小数。"),
        ("成交额", [f"{day} 沪深京三市成交额 {tv} 亿元。" if tv else f"{day} 沪深京三市成交额{GAP}。"],
         f"口径：{BREADTH_SCOPE}，当日成交额合计，四舍五入到亿元。"),
        ("涨跌家数与上涨占比",
         [f"{day} 沪深京三市上涨个股 {up} 家，下跌个股 {down} 家。" if up and down else f"{day} 沪深京三市涨跌家数{GAP}。",
          f"{day} 沪深京三市上涨占比 {ratio}。" if ratio else f"{day} 沪深京三市上涨占比{GAP}。"],
         f"口径：{BREADTH_SCOPE}。上涨占比 = 上涨家数 ÷（上涨家数 + 下跌家数），平盘不计入；保留一位小数。"),
        ("上涨股成交占比",
         [f"{day} 沪深京三市上涨个股成交额占全市场成交额的 {share}。" if share
          else f"{day} 沪深京三市上涨个股成交额占比{GAP}。"],
         f"口径：{BREADTH_SCOPE}。上涨个股成交额 ÷ 全部 A 股成交额，平盘个股计入分母；保留一位小数。"),
        ("涨停、跌停与封板率",
         [f"{day} 沪深两市涨停 {lu} 只，跌停 {ld} 只，炸板 {br} 只。" if lu and ld and br
          else f"{day} 沪深两市涨停、跌停、炸板只数{GAP}。",
          f"{day} 沪深两市封板率 {seal}。" if seal else f"{day} 沪深两市封板率{GAP}。"],
         f"口径：{LIMIT_SCOPE}（和上面的涨跌家数范围不同）。涨停数 = 各连板梯队只数之和；"
         "封板率 = 涨停只数 ÷（涨停只数 + 炸板只数）；保留一位小数。"),
    ]


STYLE = "max-width:46em;margin:0 auto;padding:40px 20px;font:16px/1.75 system-ui,sans-serif;color:#1f2328"


def page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>{html.escape(title)}</title>
</head>
<body>
<main style="{STYLE}">
{body}
</main>
</body>
</html>
"""


def render_facts(day: str, f: Dict[str, Any]) -> str:
    parts = [f'<p style="font-size:14px;color:#57606a">知数星耀 · 每日盘后快照</p>',
             f'<h1 style="font-size:28px;font-weight:400;margin:0 0 8px">{day} 盘后快照</h1>',
             f"<p>数据日期：{day}。以下是这一个交易日收盘后的全市场汇总统计，每一项都注明统计范围和算法。</p>"]
    for head, lines, note in sentences(day, f):
        parts.append(f'<section><h2 style="font-size:18px;margin:28px 0 6px">{html.escape(head)}</h2>')
        parts.append("<ul>" + "".join(f"<li>{html.escape(s)}</li>" for s in lines) + "</ul>")
        parts.append(f'<p style="font-size:14px;color:#57606a">{html.escape(note)}</p></section>')
    parts.append(f'<hr style="margin:32px 0;border:0;border-top:1px solid #d0d7de">'
                 f'<p style="font-size:14px;color:#57606a">{html.escape(DISCLAIMER)}</p>')
    return page(f"{day} 盘后快照 · 知数星耀", "\n".join(parts))


def render_message(title: str, text: str) -> str:
    return page(f"{title} · 知数星耀", f'<h1 style="font-size:24px;font-weight:400">{html.escape(title)}</h1>'
                                     f"<p>{html.escape(text)}</p><p><a href=\"/\">知数星耀首页</a></p>")


def in_window(day: str, cap: str) -> bool:
    try:
        d = date.fromisoformat(day)
    except ValueError:
        return False
    c = date.fromisoformat(cap)
    return c - timedelta(days=WINDOW_DAYS) <= d <= c


NOT_FOUND = ("没有这一天的快照", "只提供最近约 60 个交易日、已经收盘并在 21:30 后更新的交易日。")


async def render(up: Upstream, day: str) -> Tuple[int, str]:
    """返回 (状态码, HTML)。"""
    cap = up.date_cap()
    if not in_window(day, cap):
        return 404, render_message(*NOT_FOUND)
    hit = _cache.get((day, cap))
    if hit and time.monotonic() < hit[0]:
        return hit[1], hit[2]
    breadth, ladder, pool, index = await asyncio.gather(*[_get(up, t, day) for t in (BREADTH, LADDER, POOL_CURRENT, INDEX)])
    if breadth is None:
        return 503, render_message("暂时取不到数据", "请稍后再试。")
    f = facts(day, breadth, ladder, pool, index)
    status, body = (404, render_message(*NOT_FOUND)) if f is None else (200, render_facts(day, f))
    _cache[(day, cap)] = (time.monotonic() + CACHE_SECONDS, status, body)
    while len(_cache) > 200:
        _cache.popitem(last=False)
    return status, body
