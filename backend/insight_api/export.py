"""看板数据导出 CSV（ZS-141）。

只做格式转换：输入是网页同一个取数函数返回、已按等级裁剪过的结果，这里不取数、不裁剪。
- UTF-8 带 BOM，Excel 直接打开不乱码。
- 开头两行是来源、数据日、溯源码和使用约定，末行再写一遍使用约定。
- data 里的标量（含嵌套对象，键用点连接）放在「概要」一节；对象列表各成一节（表头 + 行），
  单元格里的嵌套列表或对象写成 JSON。
"""
from __future__ import annotations

import csv
import io
import json
import time
from typing import Any, Dict, List, Tuple

NOTICE = "数据来源：知数星耀数据服务。仅供个人研究和学习，不构成投资建议；不得转售或再分发。"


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


def to_csv(title: str, result: Dict[str, Any], params: Dict[str, Any]) -> bytes:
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
        w.writerow(["字段", "值"])
        for k, v in scalars:
            w.writerow([k, _cell(v)])
        w.writerow([])
    for name, rows in tables:
        flat = [_row_flat(r) for r in rows]
        head = list(dict.fromkeys(k for r in flat for k in r))
        w.writerow([f"[{name}]"])
        w.writerow(head)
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
