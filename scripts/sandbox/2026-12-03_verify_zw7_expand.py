"""ZW-7：题材页「展开全部」——新条目从原列表末尾接着长出来，下方内容 FLIP 让位，收起时按钮留在原处。静态检查 + 构建；实测见回执 ZW-UX.md。"""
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
    ex = src("src/lib/expand.ts")
    tb = src("src/components/charts/TierBoard.tsx")
    th = src("src/pages/Themes.tsx")
    rb = src("src/components/charts/RankBars.tsx")
    bf = src("src/components/fx/blur-fade.tsx")
    css = src("src/styles/app.css")
    z7 = css[css.index("/* ZW-7"):]
    check("新条目入场：前 20 个间隔 20ms，后面的一起；只在点展开后 600ms 内挂载的才做",
          "Math.min(k, 20) * step" in ex and "step = 20" in ex and "APPEAR_WINDOW = 600" in ex and "performance.now() - expandAt.current < APPEAR_WINDOW" in tb)
    check("入场用 backwards 填充（放完回到正常样式，不压住关键词高亮）", ".expand-in { animation: expand-in 200ms ease-out backwards; }" in z7)
    check("收起：先淡出 150ms，再收起并补偿滚动，按钮留在原处；减弱动态效果直接收但仍补偿",
          "FADE_OUT_MS = 150" in ex and "window.scrollBy({ top: dy, behavior: 'instant' })" in ex and "if (reduced()) { run(); return }" in ex)
    check("layoutDependency：只在展开时加一（梯队行、按钮、下方面板）",
          tb.count("layoutDependency={rev}") == 3 and "setRev((n) => n + 1)" in tb and th.count("layoutDependency={layoutRev}") == 3
          and "onExpand={bump}" in th)
    check("收起不做 FLIP（rev 不变），淡出期间重复点击不重复排", "if (fading === tier) return" in tb and "if (themesFading) return" in th)
    check("BlurFade 的 layout 位移用自己的 280ms ease-in-out，不继承进场延迟", 'layout: { duration: reduced ? 0 : 0.28, ease: "easeInOut" }' in bf)
    check("行业「展开全部 N 个行业」同样：新行入场、收起前淡出、按钮留在原处",
          "appearFrom={performance.now() - themesAt.current < APPEAR_WINDOW ? 15 : undefined}" in th and "fadingFrom" in rb
          and "collapseKeeping(btn, setThemesFading" in th)
    check("按钮带 aria-expanded", "aria-expanded={expanded}" in tb and "aria-expanded={allThemes}" in th)
    check("减弱动态效果：入场只淡入 150ms、不错开不位移", "@media (prefers-reduced-motion: reduce)" in z7 and "animation-delay: 0ms !important" in z7)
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
