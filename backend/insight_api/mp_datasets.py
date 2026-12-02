"""小程序二期（ZS-146）用到的数据集：数据中台服务名、字段对照、白名单、单位、日期、市场，全部集中在这一处。

- 服务名和字段名是按 20_小程序二期方案.md 第三节第 1 小节先定的占位，**待数据中台合同定下来后只改这个文件和夹具**。
- 只有 a_share=True 的数据集按 21:30 可见日上限取数；其余（境外指数、美股行业 ETF、商品、宏观）取上游最新，不套用上限。
  这个开关只由本表决定，不接受任何路由参数。
- 返回只留 fields 里登记的字段（合同多给的字段自动丢掉）。不做个股（用户 12-02）：没有任何个股代码、名称、财务字段。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

# 任何数据集返回里都不能出现的字段（不放股价和估值，也不出现买卖推荐）：按下划线拆开的词逐个比对
BANNED_FIELD_TOKENS = frozenset({"price", "cap", "pe", "pb", "ps", "valuation", "target", "rating", "recommend"})


def banned_field(name: str) -> bool:
    return bool(set(name.lower().split("_")) & BANNED_FIELD_TOKENS)


@dataclass(frozen=True)
class MpDataset:
    key: str                                  # 公开接口里的名字：/api/v1/public/mp/{key}
    service: str                              # 数据中台服务名（占位，待合同）
    params: Dict[str, str]                    # 固定参数（如 view）
    fields: Dict[str, str]                    # 合同字段名 → 返回字段名（白名单）
    date: str = "date"                        # 返回里表示日期的字段
    unit: Optional[str] = None                # 固定单位；为 None 时取每行的 unit 字段
    a_share: bool = False                     # True：按 21:30 可见日上限取数
    latest_by: Optional[str] = None           # 按这个字段分组，每组只留日期最新的一行（每个指数、每个指标各自的最新）


DATASETS: Dict[str, MpDataset] = {d.key: d for d in (
    # A 股主要指数（含深证成指，等 DA-224 进指数池）：沿用现有「指数一览」服务，按 21:30 规则
    MpDataset("cn_index", "public-market-index-position", {"view": "overview"},
              {"date": "date", "index_code": "code", "index_name": "name", "close": "close", "return_1d_pct": "change_pct"},
              unit="点", a_share=True, latest_by="code"),
    # 境外指数：港股、美股、日韩，各按自己市场最近一个收盘日（单独成条：用户若决定拿掉，删这一条即可）
    MpDataset("global_index", "public-mp-global-index", {"view": "latest"},
              {"trade_date": "date", "index_code": "code", "index_name": "name", "market": "market",
               "close": "close", "change": "change", "pct_chg": "change_pct"},
              unit="点", latest_by="code"),
    # 美股行业：11 只行业 ETF 当日涨跌
    MpDataset("us_sector_etf", "public-mp-us-sector-etf", {"view": "latest"},
              {"trade_date": "date", "symbol": "code", "sector_name": "name", "close": "close", "pct_chg": "change_pct"},
              unit="美元", latest_by="code"),
    # 商品和汇率：国际金银、铜、WTI、国内金价、美元兑人民币（单位逐行给）
    MpDataset("commodity_fx", "public-mp-commodity-fx", {"view": "latest"},
              {"trade_date": "date", "code": "code", "name": "name", "category": "category",
               "close": "close", "pct_chg": "change_pct", "unit": "unit"},
              latest_by="code"),
    # 宏观：每个指标最新一期（所属期 + 发布日期 + 单位）
    MpDataset("cn_macro", "public-mp-macro", {"view": "cn"},
              {"release_date": "date", "indicator": "code", "name": "name", "period": "period", "value": "value", "unit": "unit"},
              latest_by="code"),
    MpDataset("us_macro", "public-mp-macro", {"view": "us"},
              {"release_date": "date", "indicator": "code", "name": "name", "period": "period", "value": "value", "unit": "unit"},
              latest_by="code"),
)}


def normalize(ds: MpDataset, rows) -> list:
    """只留白名单字段并改成我们的名字；按 latest_by 每组只留最新一行。"""
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        x = {ours: r.get(theirs) for theirs, ours in ds.fields.items()}
        if ds.date and not x.get(ds.date):
            continue
        if ds.unit and "unit" not in x:
            x["unit"] = ds.unit
        out.append(x)
    if ds.latest_by:
        best: Dict[str, dict] = {}
        for x in out:
            k = x.get(ds.latest_by)
            if k is not None and (k not in best or str(x.get(ds.date) or "") > str(best[k].get(ds.date) or "")):
                best[k] = x
        out = [x for x in out if best.get(x.get(ds.latest_by)) is x]
    return out
