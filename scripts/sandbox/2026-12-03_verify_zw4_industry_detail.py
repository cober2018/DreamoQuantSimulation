"""ZW-4：行业页点行业，明细从「已选」处展开；「近期序列与成分股 ↓」行业名飞到明细标题。静态检查 + 构建；逐帧实测见回执 ZW-UX.md。

- 跳转：lib/jumpVt.ts 用同文档 View Transition 代替平滑滚动，更新里即时跳到明细并写 --nav-old-dy；「已选」条单独成组不动；
  名字只在这次转场期间给，结束或被打断清掉；减弱动态效果、不支持时直接跳（scrollMotion）；跳完焦点到明细标题的行业名；
- 明细块：AnimatePresence + clip-path 显现（先占最终高度，不逐帧改高度），内容过半淡入；用户取消反向收起；
  换筛选、换日期自动取消直接移除；减弱动态效果只淡入淡出 150ms；取消后焦点回到表格那一行。
"""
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
    jv = src("src/lib/jumpVt.ts")
    ind = src("src/pages/Industries.tsx")
    bar = src("src/components/industries/SelectionBar.tsx")
    det = src("src/components/industries/IndustryDetail.tsx")
    tbl = src("src/components/industries/IndustryTable.tsx")
    css = src("src/styles/app.css")
    z4 = css[css.index("/* ZW-4"):]
    check("跳转改用 jumpToDetail（不再平滑滚动）", "jumpToDetail(document.getElementById('industry-detail')" in ind and "scrollIntoView({ behavior: scrollMotion() })} />" not in ind)
    check("更新里即时跳转并写 --nav-old-dy；名字从「已选」条换到明细标题",
          "target.scrollIntoView({ behavior: 'instant' })" in jv and "--nav-old-dy" in jv
          and "from.style.viewTransitionName = ''\n    to.style.viewTransitionName = 'sel-name'" in jv)
    check("名字和标记在转场结束或被打断时清掉", "vt.finished.finally(() => { clear(); done() })" in jv and "delete root.dataset.vtJump" in jv)
    check("减弱动态效果、不支持、元素缺失时直接跳", "reduced() || !('startViewTransition' in document) || !from || !to || !bar" in jv)
    check("「已选」条、行业名、明细标题都有标记；明细标题可接收焦点，只在键盘操作时显示焦点框",
          "data-sel-bar" in bar and "<span data-sel-name>" in bar and "data-detail-name tabIndex={-1}" in det and "focus-visible:ring-2" in det)
    check("明细块：clip-path 显现、内容过半淡入、用户取消反向收起",
          "clipPath: 'inset(0 0 100% 0)'" in ind and "clipPath: 'inset(0 0 0% 0)'" in ind and "delay: reduce ? 0 : 0.15" in ind
          and 'exit="gone"' in ind)
    check("换筛选、换日期自动取消：直接移除（userAct 为假时 duration 0）",
          "useEffect(() => { userAct.current = false; setSelected('') }, [idxType, curLevel, keyword, tradeDate])" in ind
          and "!anim ? { opacity: 0, transition: { duration: 0 } }" in ind)
    check("减弱动态效果：明细块只淡入淡出 150ms", "reduce ? { opacity: 1, transition: { duration: 0.15 } }" in ind)
    check("减弱动态效果实时跟随系统设置（matchMedia change 监听）", "useReducedMotionLive()" in ind
          and "addEventListener('change', cb)" in src("src/lib/motion.ts"))
    check("取消后焦点回到表格那一行（在视口内时）", "button[data-sector=" in ind and "data-sector={r.sector_code}" in tbl)
    check("名字快照按原比例缩放贴左上，互补交替；旧屏 30% 前淡出、新屏 50% 起淡入；「已选」条组不动",
          "height: 100%; width: auto; object-fit: contain; object-position: left top;" in z4 and "animation-name: card-title-out" in z4
          and "html[data-vt-jump]::view-transition-old(page) { animation-name: card-page-out, nav-old-move;" in z4
          and "::view-transition-group(sel-bar), ::view-transition-old(sel-bar), ::view-transition-new(sel-bar) { animation: none; }" in z4)
    check("时长：桌面 300ms、lg 以下 450ms", "animation-duration: 300ms" in z4 and "animation-duration: 450ms" in z4)
    nm = WEB / "node_modules"
    if nm.exists():
        out = tempfile.mkdtemp()
        r = subprocess.run(["npx", "vite", "build", "--outDir", out, "--emptyOutDir"], cwd=WEB, capture_output=True, text=True)
        built = "".join(p.read_text() for p in Path(out, "assets").glob("*.css")) if r.returncode == 0 else ""
        check("构建通过，产物里有跳转样式", r.returncode == 0 and "sel-name" in built, r.stderr[-200:])
    else:
        check("构建检查（跳过：没有 web/node_modules）", False, "跳过")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")
    sys.exit(0 if all(ok for _, ok, _ in RESULTS) else 1)


if __name__ == "__main__":
    main()
