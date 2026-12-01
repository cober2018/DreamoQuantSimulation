"""看板数据导出 CSV（ZS-141）。

只做格式转换：输入是网页同一个取数函数返回、已按等级裁剪过的结果，这里不取数、不裁剪。
- UTF-8 带 BOM，Excel 直接打开不乱码。
- 开头两行是来源、数据日、溯源码和使用约定，末行再写一遍使用约定。
- data 里的标量（含嵌套对象，键用点连接）放在「概要」一节；对象列表各成一节（表头 + 行），
  单元格里的嵌套列表或对象写成 JSON。
- 字段名用中文：指标目录里有的用「名称（单位）」，常见的通用字段用 COMMON_LABELS，其余保留接口字段名。
"""
from __future__ import annotations

import csv
import io
import json
import time
from typing import Any, Dict, List, Tuple

NOTICE = "数据来源：知数星耀数据服务。仅供个人研究和学习，不构成投资建议；不得转售或再分发。"

# 指标目录之外、各看板都常见的字段
COMMON_LABELS = {
    "trade_date": "交易日", "source_trade_date": "来源数据日", "sector_code": "板块代码", "sector_name": "板块名称",
    "idx_type": "板块分类", "industry": "行业", "tier": "梯队", "count": "家数", "value": "数值",
    "numerator": "分子", "denominator": "分母", "definition": "口径说明", "unit": "单位", "note": "说明",
    "status": "状态", "event_date": "日期", "event_time": "时间", "country": "国家或地区", "title": "事件",
    "event_type_label": "事件类型", "period": "统计期", "previous_value": "前值", "actual_value": "公布值",
    "consensus_value": "预期值", "consensus_source": "预期来源", "publication_status": "公布状态",
    "available_count": "可用数", "total_count": "总数", "net_flow": "资金净流入", "member_count": "成分股数",
    "index_code": "指数代码", "stock_code": "股票代码", "stock_name": "股票名称",
}
# 对象列表一节的标题（各看板通用；不从指标目录取，避免不同看板同名路径串用）
SECTION_LABELS = {
    "items": "明细", "board_tiers": "连板梯队", "history": "历史序列", "events": "事件", "flow_ranking": "资金净流入排行",
    "themes": "题材", "derivatives": "衍生品", "factors": "因子", "camps": "风格", "conditions": "观察条件",
}


def _labels(page: str) -> Dict[str, str]:
    """只取这个看板的指标；成分股（data.members）自成一个接口，单独一组。"""
    from .indicator_catalog import INDICATORS
    members = page == "industry_members"
    out: Dict[str, str] = {}
    for ind in INDICATORS.values():
        if members != (ind.perm == "data.members") or ind.page != ("industries" if members else page):
            continue
        name = f"{ind.label}（{ind.unit}）" if ind.unit else ind.label
        for p in ind.paths:
            if "[" in p and "[]" not in p:
                continue                                    # 形如 a[key=k] 的选择项不做列名映射
            out.setdefault(p[5:] if p.startswith("data.") else p, name)
    return out


_CACHE: Dict[str, Dict[str, str]] = {}


def label(path: str, page: str = "") -> str:
    """path：相对 data 的位置，列表列写成 list[].col。"""
    labels = _CACHE.setdefault(page, _labels(page))
    if path in labels:
        return labels[path]
    if path.startswith("units."):
        return "单位：" + label(path[6:], page)
    last = path.rsplit(".", 1)[-1]
    return COMMON_LABELS.get(last, path)


def section(name: str) -> str:
    last = name.rsplit(".", 1)[-1]
    return SECTION_LABELS.get(last, name)


def _flatten(prefix: str, value: Any, out: List[Tuple[str, Any]], tables: List[Tuple[str, List[Dict[str, Any]]]]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(f"{prefix}.{k}" if prefix else str(k), v, out, tables)
    elif isinstance(value, list) and value and all(isinstance(x, dict) for x in value):
        tables.append((prefix, value))
    elif isinstance(value, list):
        out.append((prefix, "；".join("" if x is None else str(x) for x in value)))
    else:
        out.append((prefix, value))


def _cell(v: Any) -> Any:
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return "" if v is None else v


def _row_flat(item: Dict[str, Any]) -> Dict[str, Any]:
    flat: Dict[str, Any] = {}
    for k, v in item.items():
        if isinstance(v, dict) and not any(isinstance(x, (dict, list)) for x in v.values()):
            for k2, v2 in v.items():
                flat[f"{k}.{k2}"] = v2
        else:
            flat[k] = v
    return flat


def to_csv(title: str, result: Dict[str, Any], params: Dict[str, Any], page: str = "") -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    data_date = result.get("trade_date") or params.get("trade_date") or ""
    w.writerow([f"知数星耀 · {title}", f"数据日 {data_date}", f"导出时间 {time.strftime('%Y-%m-%d %H:%M:%S')}",
                f"溯源码 {result.get('trace', '')}"])
    w.writerow([NOTICE])
    given = [f"{k}={v}" for k, v in params.items() if v not in (None, "")]
    if given:
        w.writerow(["参数"] + given)
    if result.get("status") not in (None, "ok"):
        w.writerow(["状态", result.get("status")])
    w.writerow([])

    scalars: List[Tuple[str, Any]] = []
    tables: List[Tuple[str, List[Dict[str, Any]]]] = []
    _flatten("", result.get("data") or {}, scalars, tables)
    if scalars:
        w.writerow(["[概要]"])
        w.writerow(["字段", "值", "接口字段"])
        for k, v in scalars:
            w.writerow([label(k, page), _cell(v), k])
        w.writerow([])
    for name, rows in tables:
        flat = [_row_flat(r) for r in rows]
        head = list(dict.fromkeys(k for r in flat for k in r))
        w.writerow([f"[{section(name)}]"])
        w.writerow([label(f"{name}[].{k}", page) for k in head])
        for r in flat:
            w.writerow([_cell(r.get(k)) for k in head])
        w.writerow([])
    gaps = result.get("gaps")
    if gaps:
        w.writerow(["[缺失说明]"])
        for g in gaps:
            w.writerow([_cell(g)])
        w.writerow([])
    w.writerow([NOTICE])
    return ("﻿" + buf.getvalue()).encode("utf-8")
