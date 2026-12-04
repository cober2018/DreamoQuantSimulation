"""多条线配色（用户 12-04）：多条线用 --c-series-1～5，五个色相分得开、不用红绿；颜色跟着品种走。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-04_verify_chart_series_colors.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web/src"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)))


def main():
    ds = json.loads((ROOT / "design-system/tokens.json").read_text(encoding="utf-8"))
    web = json.loads((WEB / "lib/zx/tokens.json").read_text(encoding="utf-8"))
    for mode in ("light", "dark"):
        keys = [f"series-{i}" for i in range(1, 6)]
        check(f"设计变量（{mode}）有 series-1～5，两份 tokens.json 一致",
              all(k in ds["color"][mode] for k in keys) and all(ds["color"][mode][k] == web["color"][mode][k] for k in keys))
        hues = [int(re.match(r"hsl\((\d+)", ds["color"][mode][k]).group(1)) for k in keys]
        # 涨红（色相 0 附近）、跌绿（150 附近）留给涨跌
        check(f"series 色相不落在红（345–15）和绿（120–170）（{mode}）",
              all(not (h >= 345 or h <= 15) and not (120 <= h <= 170) for h in hues), hues)
    css = (WEB / "styles/tokens.css").read_text(encoding="utf-8")
    check("tokens.css 已重新生成（亮色、暗色、跟随系统三处都有 --c-series-5）", css.count("--c-series-5:") == 3)
    part = (WEB / "pages/Participation.tsx").read_text(encoding="utf-8")
    check("参与度页：衍生品和风格线不再用 viz 色（四种里三种是蓝）",
          "DH_COLORS" not in part and "STYLE_COLORS = SERIES_COLORS" in part)
    check("参与度页：衍生品线的颜色按品种固定（不按排位）", "DH_INSTRUMENTS.indexOf(ins)" in part and "color: dhColor(ins)" in part)
    check("参与度页：风格线末端写名字，指针停留时突出", "endLabels={campsWithSeries.length <= 4}" in part and "onFocusKey={setStyleHot}" in part)
    rb = (WEB / "components/charts/ReviewBoard.tsx").read_text(encoding="utf-8")
    check("总览回看：上涨占比换橙色（不再和成交额同是蓝），炸板换紫色",
          "'var(--c-viz-3)'" not in rb and rb.count("var(--c-series-2)") >= 4 and "炸板（只）', color: 'var(--c-series-4)'" in rb)
    th = (WEB / "pages/Themes.tsx").read_text(encoding="utf-8")
    check("题材页：炸板、封板率、最高连板三色分开", all(f"var(--c-series-{i})" in th for i in (3, 4, 5)))
    sc = (WEB / "components/charts/SeriesChart.tsx").read_text(encoding="utf-8")
    check("通用图：支持线末端名字（文字用正文色，不用线色）", "endLabels" in sc and 'fill="var(--c-ink-2)"' in sc)
    mp = (ROOT / "miniprogram/src/App.vue").read_text(encoding="utf-8")
    check("小程序：同一套 --series-1～5", all(f"--series-{i}:" in mp for i in range(1, 6)))
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    raise SystemExit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
