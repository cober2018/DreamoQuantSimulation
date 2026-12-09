"""小程序二期（ZS-146，ZS-148 对齐合同）用到的数据集：数据中台服务、视图、请求字段、白名单、单位、日期、市场，全部集中在这一处。

- 服务和字段按数据中台 DA-224 二期合同（中台 main b1d52f0d9，回执 DA-224-二期回执.md 第 3 节）：public-global-markets、
  public-macro-overview，以及现有的 public-market-index-position。字段都在 miniprogram-v1 套餐里（backend/fixtures/upstream-scope.json）。
- 只请求小程序页面实际显示的字段（同 ZS-147）：fields 的键就是向上游要的字段，也是白名单，合同多给的自动丢掉。
- 一个数据集可以由几处来源拼成（如商品和汇率 = 外盘期货 + 宏观 markets 视图里的上海金和汇率）；only 是品种白名单。
- 只有 a_share=True 的数据集按 21:30 可见日上限取数；其余（境外指数、美股行业 ETF、商品、宏观、日历）取上游最新，不套用上限。
  这个开关只由本表决定，不接受任何路由参数。
- 不做个股（用户 12-02）：没有任何个股代码、名称、财务字段。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .supplement import INDEX_CODES

# 任何数据集返回里都不能出现的字段（不放股价和估值，也不出现买卖推荐）：按下划线拆开的词逐个比对
BANNED_FIELD_TOKENS = frozenset({"price", "cap", "pe", "pb", "ps", "valuation", "target", "rating", "recommend"})


def banned_field(name: str) -> bool:
    return bool(set(name.lower().split("_")) & BANNED_FIELD_TOKENS)


@dataclass(frozen=True)
class Part:
    service: str                              # 数据中台服务名
    view: str
    fields: Dict[str, str]                    # 合同字段名 → 返回字段名（请求字段 + 白名单）
    only: Optional[Tuple[str, ...]] = None    # 只留这些代码（返回字段 code），其余品种丢掉
    values: Dict[str, Dict[str, str]] = field(default_factory=dict)   # 返回字段 → 值的换名（如市场代码 → 页面分组名）
    change_from_previous: bool = False        # 用 close / previous 现算 change_pct（相对上一个有数据的日子），previous 不返回
    params: Dict[str, str] = field(default_factory=dict)              # 额外的固定请求参数（如 sessions）
    each: Optional[Tuple[str, Tuple[str, ...]]] = None                 # (参数名, 取值)：每个取值各请求一次再拼起来（如逐个指数取走势）


@dataclass(frozen=True)
class MpDataset:
    key: str                                  # 公开接口里的名字：/api/v1/public/mp/{key}
    parts: Tuple[Part, ...]
    date: str = "date"                        # 返回里表示日期的字段（宏观按所属期）
    unit: Optional[str] = None                # 固定单位；为 None 时取每行的 unit 字段
    a_share: bool = False                     # True：按 21:30 可见日上限取数
    latest_by: Optional[str] = "code"         # 按这个字段分组，每组只留日期最新的一行

    @property
    def fields(self) -> Dict[str, str]:
        return {k: v for p in self.parts for k, v in p.fields.items()}


GM, MO = "public-global-markets", "public-macro-overview"
MARKET_GROUP = {"HK": "港股", "US": "美股", "JP": "日韩", "KR": "日韩"}
# 宏观带上期值（previous_value → prev），页面用来标比上期高还是低（小程序改版 12-03）
MACRO_PERIOD = {"indicator_code": "code", "indicator_name": "name", "period": "period", "value": "value",
                "previous_value": "prev", "unit": "unit"}
# NDX 纳指100、SOX 费城半导体、NBI 纳指生物科技：用户 12-03 要求，中台 12-04 起返回（含 60 日历史）
GLOBAL_INDEX = ("HSI", "HSTECH", "HSCEI", "DJI", "SPX", "IXIC", "NDX", "SOX", "NBI", "N225", "KS11")
TREND_SESSIONS = "20"                         # 全球指数迷你走势图：近 20 个交易日收盘

DATASETS: Dict[str, MpDataset] = {d.key: d for d in (
    # A 股主要指数（含深证成指，DA-224 已进指数池）：沿用「指数一览」服务，按 21:30 规则
    MpDataset("cn_index", (Part("public-market-index-position", "overview",
                                {"date": "date", "index_code": "code", "index_name": "name", "close": "close",
                                 "return_1d_pct": "change_pct"},
                                only=("000001.SH", "399001.SZ", "399006.SZ", "000688.SH", "000300.SH")),),   # 小程序显示的 5 个（ZS-156）
              unit="点", a_share=True),
    # 境外指数：港股、美股、日韩，各按自己市场最近一个收盘日（单独成条：用户若决定拿掉，删这一条即可）
    MpDataset("global_index", (Part(GM, "indices",
                                    {"date": "date", "index_code": "code", "index_name": "name", "market": "market",
                                     "close": "close", "change_pct": "change_pct", "change_20d_pct": "change_20d_pct"},
                                    only=GLOBAL_INDEX,
                                    values={"market": MARKET_GROUP}),),
              unit="点"),
    # 全球指数近 20 个交易日收盘（迷你走势图）：每个指数各取一次；每行一个日期，不按代码只留最新
    MpDataset("global_trend", (Part(GM, "index-history", {"date": "date", "index_code": "code", "close": "close"},
                                    only=GLOBAL_INDEX, params={"sessions": TREND_SESSIONS},
                                    each=("index_code", GLOBAL_INDEX)),),
              unit="点", latest_by=None),
    # 美股行业：11 只行业 ETF 当日和近 20 日涨跌（页面只显示行业名、ETF 代码和涨跌幅）
    MpDataset("us_sector_etf", (Part(GM, "us-sectors",
                                     {"date": "date", "sector_code": "code", "sector_name": "name", "change_pct": "change_pct",
                                      "change_20d_pct": "change_20d_pct"}),),
              unit="%"),
    # 美股概念：25 只主题 ETF（用户 12-04 定的清单，中台 DA-226 的 us-themes 视图，字段名 theme_*，单位同 us-sectors）；
    # 涨跌按前复权算，领涨领跌由前端排序，中台不给 rank；theme_group（主题/细分行业）页面不用，不要
    MpDataset("us_theme_etf", (Part(GM, "us-themes",
                                    {"date": "date", "theme_code": "code", "theme_name": "name", "change_pct": "change_pct",
                                     "change_20d_pct": "change_20d_pct"}),),
              unit="%"),
    # 商品和汇率：外盘放 COMEX 金银铜、LME 铜铝、NYMEX 原油（改版 12-03 加银、铝、COMEX 铜和近 20 日涨跌）；
    # 上海金和美元兑人民币取宏观 markets 视图，涨跌幅按上期值现算；近 20 日涨跌中台 12-04 起直接给（DA-225）
    MpDataset("commodity_fx", (
        Part(GM, "commodities", {"date": "date", "commodity_code": "code", "commodity_name": "name", "unit": "unit",
                                 "close": "close", "change_pct": "change_pct", "change_20d_pct": "change_20d_pct"},
             only=("GC", "SI", "HG", "CAD", "AHD", "CL")),
        Part(MO, "markets", {"date": "date", "indicator_code": "code", "indicator_name": "name", "unit": "unit",
                             "value": "close", "previous_value": "previous", "change_20d_pct": "change_20d_pct"},
             only=("SGE_GOLD", "USDCNY"),
             change_from_previous=True),
    )),
    # 中国宏观：每个指标最新一期（所属期 + 单位）；这个视图没有发布日期，按所属期取最新
    MpDataset("cn_macro", (Part(MO, "china", MACRO_PERIOD, only=("CN_CPI_YOY", "CN_PPI_YOY", "CN_PMI_MFG",
                                                                "CN_PMI_NONMFG", "CN_GDP_YOY", "CN_M2_YOY", "CN_TSF")),),
              date="period"),
    # 美国：CPI、失业率、非农（us 视图，所属期）；美债 10 年、2 年和联储目标利率上限（markets 视图，数据日期）
    MpDataset("us_macro", (
        Part(MO, "us", MACRO_PERIOD, only=("US_CPI_YOY", "US_UNEMPLOYMENT", "US_NFP")),
        Part(MO, "markets", {"date": "date", "indicator_code": "code", "indicator_name": "name", "value": "value",
                             "previous_value": "prev", "unit": "unit"}, only=("US_10Y", "US_2Y", "US_FED_TARGET_HIGH")),
    ), date=None),
)}

# ZS-173 R11：网页登录后的外围和宏观（/api/v1/markets/{key}，VIP 起），走用户自己等级的账号（insight-svip-v1 模板本来就有）。
# 返回字段名和上面的公开数据集一致（code、name、prev……），前端和方法论包不用改；和公开版的区别只有三处：
# ① 指数走势取 60 个交易日；② 美国宏观只留 us 视图，美债和联储利率移到 macro_markets；③ macro_markets 是宏观 markets 视图的全部品种
# （利率、联储、美元兑人民币、上海金、WTI），带数据日期和近 20 日变化。免费档照旧用公开数据集（只有最新一天）
MARKETS_PERM = "page.participation"
LOGIN_DATASETS: Dict[str, MpDataset] = {
    **{k: DATASETS[k] for k in ("global_index", "us_sector_etf", "us_theme_etf", "commodity_fx", "cn_macro")},
    "global_trend": MpDataset("global_trend", (Part(GM, "index-history", {"date": "date", "index_code": "code", "close": "close"},
                                                    only=GLOBAL_INDEX, params={"sessions": "60"},
                                                    each=("index_code", GLOBAL_INDEX)),),
                              unit="点", latest_by=None),
    "us_macro": MpDataset("us_macro", (Part(MO, "us", MACRO_PERIOD, only=("US_CPI_YOY", "US_UNEMPLOYMENT", "US_NFP")),),
                          date="period"),
    "macro_markets": MpDataset("macro_markets", (Part(MO, "markets", {"date": "date", "indicator_code": "code",
                                                                      "indicator_name": "name", "value": "value",
                                                                      "previous_value": "prev",
                                                                      "change_20d_pct": "change_20d_pct", "unit": "unit"}),)),
}

# 小程序宏观日历（/api/v1/public/calendar，走 mp_pages.calendar）：合同 public-macro-overview/calendar
CALENDAR = Part(MO, "calendar", {"date": "event_date", "time": "event_time", "country": "country", "category": "category",
                                 "title": "title", "previous_value": "previous_value", "actual_value": "actual_value"})
# 显示范围：influential 只给有影响力的事件，all 给全部。用户还没确认分类规则和范围（DA-224 回执第 3 节），先按 influential
CALENDAR_SCOPE = "influential"
CALENDAR_CATEGORIES = ("宏观事件", "行业事件")      # 「其他」不显示

# 日历标题里的股票代码（不做个股）：六位代码（中文紧挨着也算，可带 .SH/.SZ/.BJ）、单独的 .SH/.SZ/.BJ 后缀、港股 4–5 位 .HK。
# 指数代码不算。网关输出（mp_pages.calendar 整条丢掉）和检查（verify_zs146 的扫描）共用这一份。
STOCK_CODE = re.compile(r"(?<!\d)\d{6}(?:\.(?:SH|SZ|BJ)(?![A-Za-z]))?(?!\d)|\.(?:SH|SZ|BJ)(?![A-Za-z])"
                        r"|(?<!\d)\d{4,5}\.HK(?![A-Za-z])", re.I)
NOT_STOCK = frozenset(INDEX_CODES) | {"399001.SZ"}


def stock_code_hits(text) -> List[str]:
    return [m.group(0) for m in STOCK_CODE.finditer(str(text or "")) if m.group(0).upper() not in NOT_STOCK]


def _change(now, before) -> Optional[float]:
    """上期值为空或为 0 时不算（页面显示「—」）。保留两位小数，和中台给的 change_pct 口径一致（ZS-156）。"""
    try:
        now, before = float(now), float(before)
    except (TypeError, ValueError):
        return None
    return round((now / before - 1.0) * 100.0, 2) if before else None


def _part_rows(ds: MpDataset, part: Part, rows) -> list:
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        x = {ours: r.get(theirs) for theirs, ours in part.fields.items()}
        if part.only is not None and x.get("code") not in part.only:
            continue
        for f, mapping in part.values.items():
            if x.get(f) in mapping:
                x[f] = mapping[x[f]]
        if part.change_from_previous:
            x["change_pct"] = _change(x.get("close"), x.pop("previous", None))
        if not (x.get(ds.date) if ds.date else (x.get("date") or x.get("period"))):
            continue
        if ds.unit and "unit" not in x:
            x["unit"] = ds.unit
        out.append(x)
    return out


def normalize(ds: MpDataset, rows_per_part) -> list:
    """每处来源只留白名单字段和品种并改成我们的名字，拼在一起；按 latest_by 每组只留最新一行。"""
    out = [x for part, rows in zip(ds.parts, rows_per_part) for x in _part_rows(ds, part, rows)]
    if ds.latest_by:
        day = (lambda x: str(x.get(ds.date) or "")) if ds.date else (lambda x: str(x.get("date") or x.get("period") or ""))
        best: Dict[str, dict] = {}
        for x in out:
            k = x.get(ds.latest_by)
            if k is not None and (k not in best or day(x) > day(best[k])):
                best[k] = x
        out = [x for x in out if best.get(x.get(ds.latest_by)) is x]
    return out
