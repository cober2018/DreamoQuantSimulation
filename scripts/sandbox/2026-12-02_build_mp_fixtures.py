"""小程序二期夹具（ZS-146 起，ZS-148 按数据中台 DA-224 二期合同改）：样例数据，不是真实行情，只用于开发和检查。
服务、视图和字段对照 backend/insight_api/mp_datasets.py；合同见中台 main b1d52f0d9 和 DA-224-二期回执.md 第 3 节。

故意放进去的情况：
- 港股、日韩和美股的日期不同；同一个指数、同一个宏观指标各有一条更早的旧行（要被丢掉）；
- 合同多给、页面不显示的字段（exchange、consensus_value、influential），返回里不能出现；
  change_20d_pct 和宏观的 previous_value 自小程序改版（12-03）起显示；
- 白名单以外的品种（EIA 现货、联邦基金有效利率），返回里不能出现（LME 铝、COMEX 铜和白银自改版起显示）；
- 全球指数近 20 个交易日走势（index-history，每个指数一份）；HSI 多给一条白名单外的 FTSE，要被丢掉；
- 日历里有「其他」类别的事件，小程序不显示；有一条标题带股票代码的行业事件，网关整条丢掉。
不做个股（用户 12-02）：没有个股行情和财务数据；日历里有一条头部公司财报的「行业事件」（用户 12-02 定可以显示，只给日期和事件名）。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_build_mp_fixtures.py [输出目录，默认 backend/fixtures]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backend/fixtures"


def page(rows, day):
    return {"trade_date": day, "data_status": "ready", "rows": rows}


def build(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    files = {}

    # A 股主要指数（「指数一览」服务，overview 视图）：12-01、12-02 两天，用来检查 21:30
    def cn(day, k):
        return [{"date": day, "index_code": c, "index_name": n, "close": round(v * k, 2), "return_1d_pct": r,
                 "return_20d_pct": 1.5}
                for c, n, v, r in (("000001.SH", "上证指数", 3812.35, 0.42), ("399001.SZ", "深证成指", 11920.6, 0.31),
                                   ("399006.SZ", "创业板指", 2650.77, -0.85), ("000688.SH", "科创50", 1268.4, 1.21),
                                   ("000300.SH", "沪深300", 4502.18, 0.18))]
    files["public-market-index-position"] = {"overview|2026-12-01|": page(cn("2026-12-01", 1.0), "2026-12-01"),
                                             "overview|2026-12-02|": page(cn("2026-12-02", 1.004), "2026-12-02")}

    # public-global-markets
    gi = [("DJI", "道琼斯", "US", "2026-12-01", 44120.3, -0.21), ("SPX", "标普500", "US", "2026-12-01", 6012.7, 0.12),
          ("IXIC", "纳斯达克", "US", "2026-12-01", 19340.1, 0.48), ("NDX", "纳斯达克100", "US", "2026-12-01", 27367.55, 0.52),
          ("SOX", "费城半导体", "US", "2026-12-01", 9626.80, 1.31), ("NBI", "纳斯达克生物科技", "US", "2026-12-01", 7696.66, -0.44), ("HSI", "恒生指数", "HK", "2026-12-02", 20210.5, 0.86),
          ("HSTECH", "恒生科技", "HK", "2026-12-02", 4501.2, 1.42), ("HSCEI", "国企指数", "HK", "2026-12-02", 7302.8, 0.77),
          ("N225", "日经225", "JP", "2026-12-02", 38650.0, -0.33), ("KS11", "韩国综合", "KR", "2026-12-02", 2510.4, 0.05)]
    indices = [{"index_code": c, "index_name": n, "market": m, "date": d, "close": v, "change_pct": p, "change_20d_pct": 2.1}
               for c, n, m, d, v, p in gi]
    indices.append({"index_code": "HSI", "index_name": "恒生指数", "market": "HK", "date": "2026-11-28", "close": 19800.0,
                    "change_pct": -0.25, "change_20d_pct": 0.4})          # 旧行：同一指数更早的日期，要被丢掉
    etf = [("XLK.US", "信息技术"), ("XLF.US", "金融"), ("XLV.US", "医疗保健"), ("XLY.US", "可选消费"), ("XLP.US", "日常消费"),
           ("XLE.US", "能源"), ("XLI.US", "工业"), ("XLB.US", "原材料"), ("XLU.US", "公用事业"), ("XLRE.US", "房地产"),
           ("XLC.US", "通信服务")]
    sectors = [{"sector_code": s, "sector_name": n, "date": "2026-12-01", "close": round(50 + i * 7.3, 2),
                "change_pct": round((i - 5) * 0.37, 2), "change_20d_pct": 1.0} for i, (s, n) in enumerate(etf)]
    import math
    # 美股概念：DA-226 第 7 节的 25 只（正式中文短名，顺序固定：主题在前、细分行业在后），字段 theme_*
    th = [("SMH.US", "半导体"), ("AIQ.US", "人工智能"), ("BOTZ.US", "机器人"), ("IGV.US", "软件"), ("CIBR.US", "网络安全"),
          ("QTUM.US", "量子计算"), ("UFO.US", "商业航天"), ("ARKK.US", "颠覆式创新"), ("BLOK.US", "区块链"), ("KWEB.US", "中概互联网"),
          ("XBI.US", "生物科技"), ("TAN.US", "光伏"), ("ICLN.US", "清洁能源"), ("LIT.US", "锂电池"), ("URA.US", "铀与核电"),
          ("REMX.US", "稀土"), ("ITA.US", "军工"), ("JETS.US", "航空公司"), ("GDX.US", "金矿"), ("KRE.US", "区域银行"),
          ("XOP.US", "油气开采"), ("ITB.US", "住宅建筑"), ("XRT.US", "零售"), ("XME.US", "金属采矿"), ("IHI.US", "医疗器械")]
    themes = [{"theme_code": s, "theme_name": n, "theme_group": "主题" if i < 16 else "细分行业", "date": "2026-12-01",
               "close": round(30 + i * 3.1, 2), "change_pct": round(2.6 * math.sin(i * 1.9 + 0.4), 2),
               "change_20d_pct": round(6 * math.cos(i * 0.7), 1)} for i, (s, n) in enumerate(th)]
    fut = [("CAD", "LME铜", "LME", "美元/吨", "2026-12-01", 9512.0, 0.9), ("AHD", "LME铝", "LME", "美元/吨", "2026-12-01", 2610.0, -0.4),
           ("HG", "COMEX铜", "COMEX", "美分/磅", "2026-12-01", 431.2, 0.7), ("GC", "COMEX黄金", "COMEX", "美元/盎司", "2026-12-01", 2655.2, 0.35),
           ("SI", "COMEX白银", "COMEX", "美元/盎司", "2026-12-01", 31.2, -0.6), ("CL", "NYMEX WTI原油", "NYMEX", "美元/桶", "2026-12-01", 68.4, -1.1),
           ("WTI_SPOT", "WTI原油现货（EIA）", "EIA", "美元/桶", "2026-11-24", 69.1, 0.2)]
    commodities = [{"commodity_code": c, "commodity_name": n, "exchange": x, "unit": u, "date": d, "close": v, "change_pct": p,
                    "change_20d_pct": None if c == "WTI_SPOT" else 3.0} for c, n, x, u, d, v, p in fut]
    import math
    hist = {}
    for k, (c, _, _, d, v, _) in enumerate(gi):
        rows = [{"index_code": c, "date": f"2026-11-{i + 3:02d}", "close": round(v * (1 + 0.02 * math.sin(i / 3 + k)), 2)}
                for i in range(20)]
        rows[-1]["date"] = d
        if c == "HSI":
            rows.append({"index_code": "FTSE", "date": d, "close": 8100.0})
        hist[f"index-history|2026-12-02|index_code={c}|sessions=20"] = page(rows, d)   # 中台按查询日往前取，美股最后一天是 12-01
        # ZS-173 R11：网页登录后的指数走势按 60 个交易日请求（/api/v1/markets/global_trend）；夹具沿用同一段 20 行
        hist[f"index-history|2026-12-02|index_code={c}|sessions=60"] = page(rows, d)
    files["public-global-markets"] = {**hist, "indices|2026-12-02|": page(indices, "2026-12-02"),
                                      "us-sectors|2026-12-01|": page(sectors, "2026-12-01"),
                                      "us-themes|2026-12-01|": page(themes, "2026-12-01"),
                                      "commodities|2026-12-01|": page(commodities, "2026-12-01")}

    # public-macro-overview
    def period_rows(items):
        return [{"indicator_code": c, "indicator_name": n, "period": p, "value": v, "previous_value": pv, "unit": u}
                for c, n, p, v, pv, u in items]
    china = period_rows([("CN_CPI_YOY", "CPI 同比", "2026-10", 0.4, 0.3, "%"), ("CN_PPI_YOY", "PPI 同比", "2026-10", -2.1, -2.3, "%"),
                         ("CN_PMI_MFG", "制造业 PMI", "2026-11", 50.2, 49.8, "点"), ("CN_PMI_NONMFG", "非制造业 PMI", "2026-11", 50.6, 50.2, "点"),
                         ("CN_GDP_YOY", "GDP 同比", "2026Q3", 4.8, 5.2, "%"), ("CN_M2_YOY", "M2 同比", "2026-10", 7.5, 7.4, "%"),
                         ("CN_TSF", "社会融资规模增量", "2026-10", 14000.0, 37600.0, "亿元"),
                         ("CN_CPI_YOY", "CPI 同比", "2026-09", 0.3, 0.1, "%")])      # 最后一行是旧行，要被丢掉
    us = period_rows([("US_CPI_YOY", "美国 CPI 同比", "2026-10", 2.6, 2.4, "%"), ("US_UNEMPLOYMENT", "美国失业率", "2026-10", 4.1, 4.1, "%"),
                      ("US_NFP", "美国非农新增就业", "2026-10", 12.0, 25.4, "万人")])
    mk = [("US_10Y", "美国10年期国债收益率", "2026-12-01", 4.18, 4.2, "%"), ("US_2Y", "美国2年期国债收益率", "2026-12-01", 4.15, 4.16, "%"),
          ("US_EFFR", "联邦基金有效利率", "2026-11-28", 4.58, 4.58, "%"), ("US_FED_TARGET_HIGH", "联储目标利率上限", "2026-11-28", 4.75, 4.75, "%"),
          ("USDCNY", "美元兑人民币（中间价）", "2026-12-02", 7.1032, 7.1011, "元"), ("SGE_GOLD", "上海金基准价（早盘）", "2026-12-02", 612.5, 610.8, "元/克"),
          ("WTI_SPOT", "WTI原油现货（EIA）", "2026-11-24", 69.1, 68.95, "美元/桶")]
    d20 = {"USDCNY": -0.15, "SGE_GOLD": -9.35}      # DA-225：只有这两项有近 20 日涨跌，其余为 null
    markets = [{"indicator_code": c, "indicator_name": n, "date": d, "value": v, "previous_value": pv, "unit": u,
                "change_20d_pct": d20.get(c)} for c, n, d, v, pv, u in mk]
    ev = [("2026-12-03", "21:15", "美国", "宏观事件", "美国 ADP 就业人数变动(十一月)", True, "4.2万", "5.0万", None),
          ("2026-12-04", "盘后", "美国", "行业事件", "英特尔三季度财报", True, None, None, None),   # 头部公司财报：用户 12-02 定可以显示
          ("2026-12-05", "21:30", "美国", "宏观事件", "美国 美国季调后非农就业人口变动(十一月)", True, "12.0万", "15.0万", None),
          ("2026-12-09", "09:30", "中国", "宏观事件", "中国 中国CPI年率(十一月)", True, "0.4%", "0.5%", None),
          ("2026-12-10", None, "中国", "行业事件", "中国国际半导体设备展", True, None, None, None),
          ("2026-12-10", None, "中国", "行业事件", "宁德时代(300750.SZ)新品发布会", True, None, None, None),  # 带股票代码：网关整条丢掉
          ("2026-12-11", "03:00", "美国", "宏观事件", "美联储利率决议", True, "4.75%", "4.50%", None),
          ("2026-12-12", None, "中国", "其他", "全国碳市场年度履约截止", True, None, None, None)]
    calendar = [{"date": d, "time": t, "country": c, "category": k, "title": ti, "influential": inf, "previous_value": pv,
                 "consensus_value": cv, "actual_value": av} for d, t, c, k, ti, inf, pv, cv, av in ev]
    files["public-macro-overview"] = {"china|2026-12-02|": page(china, "2026-12-02"), "us|2026-12-02|": page(us, "2026-12-02"),
                                      "markets|2026-12-02|": page(markets, "2026-12-02"),
                                      "calendar|2026-12-02|scope=influential|window_days=14": page(calendar, "2026-12-12")}

    for name, data in files.items():
        (out / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    build(OUT)
    print(f"written to {OUT}")
