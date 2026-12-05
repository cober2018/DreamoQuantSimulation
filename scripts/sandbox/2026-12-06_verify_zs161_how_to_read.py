"""ZS-161（用户 12-05、12-06 反馈）：
- 第 1 点：总览两市成交额迷你柱，最新一日不再加重（和其他柱同色），图例去掉「最新一日」。
- 第 2 点：用户能看到的指标说明只讲怎么读（加单位、日期、范围），不写公式、排位方法、数据表名、数据商。
- 第 3 点：不带日期首次加载总览，指数 60 日走势也有数据。中台对「快照已建、视图未生成」的日子回 trade_date＋availability=unavailable＋零行，
  网关原来当成「有数据」不往前找，指数走势首次加载是空的（选了日期才正常）。
- 第 4 点：衍生品里品种本来就没有的项（按中台 missing_reason：没有 ETF 期权、没有股指期货）显示「—」，不显示「数据待更新」、不补 0；
  原因代码不原样显示；不在前端写死品种，品种挂牌后中台不再给代码，页面自动显示数值。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-06_verify_zs161_how_to_read.py
"""
import asyncio
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "web/src"
RESULTS = []
# 不算「用户看到的指标说明」：管理后台（退款算式给管理员看）、协议隐私（法律文字）
SKIP = ("components/admin/", "legal/")


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)))


def read(rel):
    return (SRC / rel).read_text(encoding="utf-8")


def visible_lines():
    for f in sorted(list(SRC.rglob("*.tsx")) + list(SRC.rglob("*.ts"))):
        rel = f.relative_to(SRC).as_posix()
        if rel.startswith(SKIP):
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.match(r"\s*(//|\*|/\*)", line):
                continue
            yield rel, i, line.split(" // ")[0]


def verify_bars():
    mb = read("components/charts/MiniBars.tsx")
    ov = read("pages/Overview.tsx")
    check("第 1 点：迷你柱不再给最后一根换色（没有 pts.length - 1 的特殊配色）", "pts.length - 1 ?" not in mb and "--c-accent" not in mb)
    check("第 1 点：总览图例去掉「最新一日」，保留「20 日均值」", "最新一日" not in ov and "20 日均值" in ov)


def verify_words():
    hits = [(r, i, l.strip()[:80]) for r, i, l in visible_lines() if re.search(r"÷|排位|东方财富|数据提供方|分母|分子", l)]
    check("用户能看到的文字里没有「÷」「排位」「东方财富」「数据提供方」「分母」「分子」", not hits, hits)
    formula = [(r, i, l.strip()[:80]) for r, i, l in visible_lines()
               if re.search(r"[一-龥]\s*[=＝]\s*[一-龥（(]|−\s*10 年期", l)]
    check("没有「指标 = 公式」式的说明文字", not formula, formula)


def verify_pages():
    about = read("pages/About.tsx")
    check("About 指标说明表只有「指标 / 怎么读」两列，没有来源列和内部表名",
          "['指标', '怎么读']" in about and "const DEFS: [string, string][]" in about
          and not re.search(r"日表|平台计算|股票池统计", about))
    check("About 面板标题改为「指标说明」", 'title="指标说明"' in about and "统计口径" not in about)
    part = read("pages/Participation.tsx")
    check("卖压相对强度说明讲怎么读（越高卖压越大、看粗线趋势）",
          "越高表示卖压相对近期越大" in part and "看趋势用粗线" in part)
    check("开盘五分钟、估值、底部条件、标准分的说明不再讲算法",
          "持平按不跌算" not in part and "严格高于前收" not in part and "市净率大于 0" not in part
          and "60% 分位" not in part and "z 分为" not in part and "标准分为 60 日标准分" not in part)
    check("底部条件保留「越高表示该项的压力越低」（中台字段说明：三项都是 (1−压力分)×100）和后端 note",
          "越高表示该项的压力越低" in part and "bc.note" in part)
    check("风格强弱说明不再用后端 definition 字段", "style?.definition" not in part and "强度分 0–100" in part)
    themes = read("pages/Themes.tsx")
    check("题材页封板率讲怎么读；行业分布说明不再用后端字段、不提数据源",
          "封板率越高" in themes and "theme_member_rule" not in themes and "在数据源里" not in themes
          and "个别行业名称较短，按原样显示" in themes)
    members = read("components/industries/IndustryMembers.tsx")
    check("成分股表去掉列头算法悬停和「各列是怎么算的」，保留「分档由第三方划分，不代表真实账户身份」",
          "c.description" not in members and "怎么算" not in members and "这一列的算法" not in members
          and "由第三方划分，不代表真实账户身份" in members)
    rrg = read("components/industries/RrgChart.tsx")
    check("相对旋转图讲四个象限怎么读，不讲「参考表现的偏离」",
          "右上：相对强且在走强" in rrg and "左上：相对弱但在走强" in rrg and "参考表现的偏离" not in rrg)
    content = read("intro/content.ts")
    check("首页、关注条不再写「口径」（/blog 占位等博客上线时再改）",
          "数据日期和单位" in content and "口径和读法" not in content)


def verify_backend():
    for f in ("modules.py", "public_modules.py"):
        src = (ROOT / "backend/insight_api" / f).read_text(encoding="utf-8")
        check(f"{f}：导出 CSV「口径说明」列（炸板率、风格强度、开盘五分钟）改成读法，没有公式和字段名",
              "炸板数 / (涨停数" not in src and "阵营指数相对强度" not in src and "open5_ready_count / expected" not in src
              and "(分母 " not in src and "炸板率越高" in src and "开盘 5 分钟时上涨股票的占比" in src)


def verify_latest_fallback():
    """假上游（借 ZS-135 的 FakeSource）：上限日 12-05 有快照但指数历史未生成；12-04 有 60 行。"""
    sys.path.insert(0, str(ROOT / "backend"))
    spec = importlib.util.spec_from_file_location("zs135", ROOT / "scripts/sandbox/2026-11-26_verify_zs135.py")
    z = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(z)
    from insight_api import supplement as sup
    from insight_api.upstream import FetchResult, _has_data

    IDX = ("public-market-index-position", "history")

    class Source(z.FakeSource):
        async def page(self, service_key, params, headers=None):
            if (service_key, params.get("view")) == IDX and params.get("trade_date") == "2026-12-05":
                self.calls.append((service_key, dict(params)))
                return [], {"trade_date": "2026-12-05", "availability": "unavailable", "context": {}}
            return await super().page(service_key, params, headers)

    rows = [{"date": f"d{i:02d}", "index_code": "000001.SH", "close": 3900 + i, "trade_date": "2026-12-04"} for i in range(60)]
    up = z.make_upstream({IDX: {"2026-12-04": rows}}, z.at("2026-12-06 00:30"))
    up._source = Source(up._source.data)

    async def run():
        up.follow_latest(None)                      # 和 main.bind 一样：不带日期 = 跟随最新日
        return await sup.load(up, "index_history", None)
    got = asyncio.run(run())
    n = len(got["rows"] or [])
    check("第 3 点：不带日期首次加载，上限日视图未生成时往前取到 12-04，指数走势有数据（不是 0 行）",
          n == 60 * len(sup.INDEX_CODES), (n, got.get("reason")))
    sent = sorted({p.get("trade_date") for _, p in up._source.calls})
    check("第 3 点：先问上限日 12-05，再回落到中台最新（不越过 21:30 上限）", "2026-12-05" in sent, sent)
    check("第 3 点：真正零行但有数据的日子（如当天没有连板）仍算有数据，不往前找",
          _has_data(FetchResult(rows=[], issues=[], meta={"trade_date": "2026-12-04", "availability": "ready"})))
    check("第 3 点：availability=unavailable 且零行算没有数据",
          not _has_data(FetchResult(rows=[], issues=[], meta={"trade_date": "2026-12-05", "availability": "unavailable"})))


NODE_GAPS = r"""
const m = await import(process.argv[1]);
const out = {
  csiPcr: m.isAbsent({ pcr_value: null, missing_reason: 'csi1000_etf_option_not_listed' }, 'pcr_value'),
  csiPcrZ: m.isAbsent({ pcr_zscore_60d: null, missing_reason: 'csi1000_etf_option_not_listed' }, 'pcr_zscore_60d'),
  csiBasis: m.isAbsent({ basis_value: null, missing_reason: 'csi1000_etf_option_not_listed' }, 'basis_value'),
  listedLater: m.isAbsent({ pcr_value: 1.1, missing_reason: 'csi1000_etf_option_not_listed' }, 'pcr_value'),
  starBasis: m.isAbsent({ basis_value: null, missing_reason: 'star50_proxy_via_CSI1000_IM_same_run' }, 'basis_value'),
  starPos: m.isAbsent({ position_ratio: null, missing_reason: 'star50_proxy_via_CSI1000_IM_same_run' }, 'position_ratio'),
  starOi: m.isAbsent({ oi_volume_crowding_zscore_60d: null, missing_reason: 'star50_proxy_via_CSI1000_IM_same_run' }, 'oi_volume_crowding_zscore_60d'),
  starPcr: m.isAbsent({ pcr_value: null, missing_reason: 'star50_proxy_via_CSI1000_IM_same_run' }, 'pcr_value'),
  otherIns: m.isAbsent({ pcr_value: null, missing_reason: 'csi2000_etf_option_not_listed' }, 'pcr_value'),
  unknownCode: m.isAbsent({ pcr_value: null, missing_reason: 'upstream_timeout' }, 'pcr_value'),
  noCode: m.isAbsent({ pcr_value: null, missing_reason: null }, 'pcr_value'),
  textOpt: m.notProvided('csi1000_etf_option_not_listed')?.text,
};
console.log(JSON.stringify(out));
"""


def verify_deriv_gaps():
    ts = SRC / "lib/derivGaps.ts"
    r = subprocess.run(["node", "--input-type=module", "-e", NODE_GAPS, str(ts)], capture_output=True, text=True)
    try:
        o = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        check("第 4 点：derivGaps 能在 node 里运行", False, r.stderr[-300:])
        return
    check("第 4 点：没有 ETF 期权的品种，认沽认购比和它的标准分算「本来没有」，基差不算",
          o["csiPcr"] and o["csiPcrZ"] and not o["csiBasis"], o)
    check("第 4 点：没有股指期货（*_proxy_*）的品种，基差、持仓比、成交持仓比算「本来没有」，认沽认购比不算",
          o["starBasis"] and o["starPos"] and o["starOi"] and not o["starPcr"], o)
    check("第 4 点：按代码判断，不写死品种（别的品种给同样代码也认）；有数值就显示数值（挂牌后自动显示）",
          o["otherIns"] and not o["listedLater"], o)
    check("第 4 点：认不出的代码、没有代码，都当暂时缺（显示「数据待更新」）", not o["unknownCode"] and not o["noCode"], o)
    check("第 4 点：说明文字讲人话", o["textOpt"] == "没有对应的 ETF 期权，认沽认购比不显示", o["textOpt"])
    part = read("pages/Participation.tsx")
    ruler = read("components/charts/ZRuler.tsx")
    check("第 4 点：页面不再原样显示原因代码，不再写死 STAR50",
          "g.missingReason" not in part and "matrixGaps" not in part and "'STAR50' &&" not in part
          and "ins === 'STAR50'" not in part and "missingReason" not in ruler)
    check("第 4 点：原始指标表和常态尺对本来没有的项显示「—」，暂时缺的仍显示「数据待更新」，不补 0",
          "isAbsent(r, f) ? <span" in part and "{PENDING}" in part and "r.absent ? '—' : zText(r.value)" in ruler
          and "?? 0" not in part.split("const cell")[1][:300])


def main():
    verify_deriv_gaps()
    verify_latest_fallback()
    verify_bars()
    verify_words()
    verify_pages()
    verify_backend()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    raise SystemExit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
