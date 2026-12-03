"""ZW-9：日历国家筛选「其他 N 个国家和地区」——新国家从按钮原位依次淡入，后面的控件和下面的内容 FLIP 让位。静态检查 + 构建；实测见回执 ZW-UX.md。"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:200]))


def src(p):
    return (WEB / p).read_text(encoding="utf-8")


def main():
    c = src("src/pages/Calendar.tsx")
    check("新国家从按钮原位插入，25ms 错开，只在点展开后 600ms 内挂载的才入场",
          "appear(k - FOLD_C, 25)" in c and "extra && moreRecent" in c and "performance.now() - moreAt.current < APPEAR_WINDOW" in c)
    check("后面的按钮、重要程度行、说明、视图和事件区、下方注释：layout + layoutDependency={moreOpen}，250ms ease-in-out",
          "layoutDependency: moreOpen" in c and "duration: reduce ? 0 : 0.25" in c and c.count("{...lay}") >= 7)
    check("收起：多出来的先淡出 150ms 再移除；淡出期间重复点击不重复排", "window.setTimeout(done, FADE_OUT_MS)" in c and "if (moreFading) return" in c
          and "extra && moreFading ? 'expand-out'" in c)
    check("焦点在被移除的国家上时，收起后交回「其他 N 个」按钮", "closest?.('[data-country-extra]')" in c and "moreBtn.current?.focus" in c)
    check("按钮 aria-expanded", "aria-expanded={moreOpen}" in c)
    check("减弱动态效果实时跟随（useReducedMotionLive），位移时长 0；收起直接收",
          "useReducedMotionLive()" in c and "if (reduceNow()) { done(); return }" in c)
    for f in ("src/components/charts/TierBoard.tsx", "src/components/fx/blur-fade.tsx"):
        s = src(f)
        check(f"{Path(f).name}：layout 位移的减弱动态效果实时跟随", "useReducedMotionLive()" in s)
    nm = WEB / "node_modules"
    if nm.exists():
        out = tempfile.mkdtemp()
        r = subprocess.run(["npx", "vite", "build", "--outDir", out, "--emptyOutDir"], cwd=WEB, capture_output=True, text=True)
        check("构建通过", r.returncode == 0, r.stderr[-200:])
    else:
        check("构建检查（跳过：没有 web/node_modules）", False, "跳过")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")
    sys.exit(0 if all(ok for _, ok, _ in RESULTS) else 1)


if __name__ == "__main__":
    main()
