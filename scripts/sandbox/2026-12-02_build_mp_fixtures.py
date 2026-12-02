"""ZS-146 小程序二期夹具：按 20_小程序二期方案.md 第三节第 1 小节的字段造样例数据（不是真实行情，只用于开发和检查）。
合同定了以后按合同改字段，服务名和字段对照在 backend/insight_api/mp_datasets.py。

故意放进去的情况：港股、日韩和美股的日期不同；同一个指数、同一个宏观指标各有一条更早的旧行（要被丢掉）；
合同里多给的字段（成交量）——返回里不能出现。不做个股（用户 12-02）：没有任何个股数据。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_build_mp_fixtures.py [输出目录，默认 backend/fixtures]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backend/fixtures"


def page(rows, day):
    return {"trade_date": day, "rows": rows}


def build(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    files = {}

    # A 股主要指数（沿用「指数一览」服务，overview 视图）：12-01、12-02 两天，用来检查 21:30
    def cn(day, k):
        return [{"date": day, "index_code": c, "index_name": n, "close": round(v * k, 2), "return_1d_pct": r, "valuation": None}
                for c, n, v, r in (("000001.SH", "上证指数", 3812.35, 0.42), ("399001.SZ", "深证成指", 11920.6, 0.31),
                                   ("399006.SZ", "创业板指", 2650.77, -0.85), ("000688.SH", "科创50", 1268.4, 1.21),
                                   ("000300.SH", "沪深300", 4502.18, 0.18))]
    files["public-market-index-position"] = {"overview|2026-12-01|": page(cn("2026-12-01", 1.0), "2026-12-01"),
                                             "overview|2026-12-02|": page(cn("2026-12-02", 1.004), "2026-12-02")}

    gi = [("HSI", "恒生指数", "港股", "2026-12-02", 20210.5, 0.86), ("HSTECH", "恒生科技", "港股", "2026-12-02", 4501.2, 1.42),
          ("HSCEI", "国企指数", "港股", "2026-12-02", 7302.8, 0.77), ("DJI", "道琼斯", "美股", "2026-12-01", 44120.3, -0.21),
          ("SPX", "标普500", "美股", "2026-12-01", 6012.7, 0.12), ("IXIC", "纳斯达克", "美股", "2026-12-01", 19340.1, 0.48),
          ("N225", "日经225", "日韩", "2026-12-02", 38650.0, -0.33), ("KS11", "KOSPI", "日韩", "2026-12-02", 2510.4, 0.05)]
    rows = [{"trade_date": d, "index_code": c, "index_name": n, "market": m, "close": v, "change": round(v * p / 100, 2),
             "pct_chg": p, "volume": 123456} for c, n, m, d, v, p in gi]
    rows.append({"trade_date": "2026-11-28", "index_code": "HSI", "index_name": "恒生指数", "market": "港股", "close": 19800.0,
                 "change": -50.0, "pct_chg": -0.25, "volume": 1})          # 旧行：同一指数更早的日期，要被丢掉
    files["public-mp-global-index"] = {"latest|2026-12-02|": page(rows, "2026-12-02")}

    etf = [("XLK", "科技"), ("XLF", "金融"), ("XLV", "医疗"), ("XLE", "能源"), ("XLY", "可选消费"), ("XLP", "必需消费"),
           ("XLI", "工业"), ("XLB", "材料"), ("XLU", "公用事业"), ("XLRE", "房地产"), ("XLC", "通信服务")]
    files["public-mp-us-sector-etf"] = {"latest|2026-12-01|": page(
        [{"trade_date": "2026-12-01", "symbol": s, "sector_name": n, "close": 50 + i * 7.3, "pct_chg": round((i - 5) * 0.37, 2),
          "volume": 1000000 + i} for i, (s, n) in enumerate(etf)], "2026-12-01")}

    cf = [("XAUUSD", "国际黄金", "商品", "2026-12-01", 2655.2, 0.35, "美元/盎司"), ("XAGUSD", "国际白银", "商品", "2026-12-01", 31.2, -0.6, "美元/盎司"),
          ("CU", "铜", "商品", "2026-12-02", 74210.0, 0.9, "元/吨"), ("WTI", "WTI 原油", "商品", "2026-12-01", 68.4, -1.1, "美元/桶"),
          ("AU9999", "上海金", "商品", "2026-12-02", 612.5, 0.28, "元/克"), ("USDCNY", "美元兑人民币", "汇率", "2026-12-02", 7.2431, 0.05, "人民币")]
    files["public-mp-commodity-fx"] = {"latest|2026-12-02|": page(
        [{"trade_date": d, "code": c, "name": n, "category": k, "close": v, "pct_chg": p, "unit": u} for c, n, k, d, v, p, u in cf], "2026-12-02")}

    cnm = [("CPI", "CPI 同比", "2026-10", "2026-11-10", 0.4, "%"), ("PPI", "PPI 同比", "2026-10", "2026-11-10", -2.1, "%"),
           ("PMI", "制造业 PMI", "2026-11", "2026-11-30", 50.2, "点"), ("GDP", "GDP 同比", "2026Q3", "2026-10-20", 4.8, "%"),
           ("M2", "M2 同比", "2026-10", "2026-11-14", 7.5, "%"), ("TSF", "社融增量", "2026-10", "2026-11-14", 14000, "亿元")]
    usm = [("US_CPI", "CPI 同比", "2026-10", "2026-11-13", 2.6, "%"), ("US_UNEMP", "失业率", "2026-10", "2026-11-07", 4.1, "%"),
           ("US_NFP", "非农新增就业", "2026-10", "2026-11-07", 12.0, "万人"), ("FFR", "联邦基金利率上限", "2026-11", "2026-11-07", 4.75, "%"),
           ("UST2Y", "2 年期国债收益率", "2026-12-01", "2026-12-01", 4.15, "%"), ("UST10Y", "10 年期国债收益率", "2026-12-01", "2026-12-01", 4.18, "%")]
    old = {"release_date": "2026-10-15", "indicator": "CPI", "name": "CPI 同比", "period": "2026-09", "value": 0.3, "unit": "%"}
    files["public-mp-macro"] = {
        "cn|2026-11-30|": page([{"release_date": r, "indicator": c, "name": n, "period": p, "value": v, "unit": u} for c, n, p, r, v, u in cnm] + [old], "2026-11-30"),
        "us|2026-12-01|": page([{"release_date": r, "indicator": c, "name": n, "period": p, "value": v, "unit": u} for c, n, p, r, v, u in usm], "2026-12-01")}

    for name, data in files.items():
        (out / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    build(OUT)
    print(f"written to {OUT}")
