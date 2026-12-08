"""ZW-2：侧栏切换数据页的转场（同文档 View Transitions）。静态检查 + 构建；逐帧实测写在回执 ZW-UX.md。

- 侧栏项 <Link viewTransition>；选中底色按正在进行的跳转目标移动（点击就动，不等分块）；
- 只给内容区命名（.nav-page → page）；root 不做动画；组不插值，旧快照按滚动差（--nav-old-dy）留在原来那一屏；
- 新旧快照原尺寸贴左上，不缩放；5%–30% 互补交替 + plus-lighter；方向按 data-nav-dir；桌面 280ms、lg 以下 400ms；
- 减弱动态效果：不位移，150ms 全程交叉淡化；
- 手机抽屉开着时先收起再跳转；切页后焦点移到新页 h1（tabIndex -1，只在 :focus-visible 显示焦点框）；
- 滚动位置：跳到新页从顶部开始，后退、前进恢复（ScrollRestoration，先于 --nav-old-dy 计算）。
"""
import re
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
    shell = src("src/components/shell/AppShell.tsx")
    css = src("src/styles/app.css")
    vt = css[css.index("/* ZW-2"):]
    vt = vt[:vt.index("/* ZW-3")] if "/* ZW-3" in vt else vt      # 只看 ZW-2 这一段（ZW-3 另有自己的命名）
    check("侧栏项带 viewTransition", "<Link to={to} viewTransition" in shell)
    check("选中底色按正在进行的跳转目标（useNavigation().location）",
          "navigation.location?.pathname ?? pathname" in shell and "useNavigation()" in shell)
    check("所有侧栏项走 onNav（方向、焦点、抽屉）", shell.count("onClick={onNav(") == shell.count("<NavItem ") >= 5 and "onClick={close}>" not in shell)
    check("方向写在 html[data-nav-dir]，按目标项和当前项的先后", "dataset.navDir = dest > from ? 'down' : 'up'" in shell)
    check("抽屉开着时先收起，抽屉自己的位移结束（或 450ms 兜底）后再带 viewTransition 跳转",
          "e.preventDefault()" in shell and "navigate(to, { viewTransition: true })" in shell and "window.setTimeout(go, 450)" in shell
          and "e.target === aside && /transform|translate/.test(e.propertyName)" in shell)
    check("旧快照按滚动差留在原位（useLayoutEffect 写 --nav-old-dy）",
          "useLayoutEffect" in shell and "--nav-old-dy" in shell and "window.scrollY - lastScrollY" in shell)
    check("切页后焦点移到新页 h1（preventScroll）", "focus({ preventScroll: true })" in shell)
    for f in ("src/components/shell/PageFrame.tsx", "src/components/shell/PageHead.tsx"):
        s = src(f)
        check(f"{Path(f).name}：h1 可接收焦点，只在 focus-visible 显示焦点框",
              "data-page-title tabIndex={-1}" in s and "outline-none focus-visible:ring-2" in s)
    check("只给内容区命名", ".nav-page { view-transition-name: page; }" in vt and 'className="nav-page ' in shell
          and len(re.findall(r"view-transition-name", vt)) == 1)
    check("root 不做动画；page 组不插值", "::view-transition-old(root), ::view-transition-new(root) { animation: none; }" in vt
          and "::view-transition-group(page) { animation: none; }" in vt)
    check("快照原尺寸贴左上，不缩放", "width: auto; height: auto; object-fit: none; object-position: left top;" in vt)
    check("5%–30% 互补交替 + plus-lighter", "mix-blend-mode: plus-lighter" in vt
          and "@keyframes nav-fade-out { 0%, 5% { opacity: 1; } 30%, 100% { opacity: 0; } }" in vt
          and "@keyframes nav-fade-in { 0%, 5% { opacity: 0; } 30%, 100% { opacity: 1; } }" in vt)
    check("时长曲线：桌面 280ms、lg 以下 400ms，位移 cubic-bezier(.32,.72,0,1)",
          "animation-duration: 280ms" in vt and "@media (max-width: 1023px)" in vt and "animation-duration: 400ms" in vt
          and "linear, cubic-bezier(.32, .72, 0, 1)" in vt)
    check("方向：往下新页上移 14px、旧页上移 6px；往上相反",
          'html[data-nav-dir="down"] { --nav-new-from: 14px; --nav-old-to: -6px; }' in vt
          and 'html[data-nav-dir="up"] { --nav-new-from: -14px; --nav-old-to: 6px; }' in vt)
    red = vt[vt.index("@media (prefers-reduced-motion: reduce)"):]
    check("减弱动态效果：不位移，150ms 全程交叉淡化", "150ms !important" in red and "--nav-new-from: 0px; --nav-old-to: 0px;" in red
          and "nav-xfade-out" in red and "nav-xfade-in" in red)
    router = src("src/router.tsx")
    check("滚动位置：ScrollRestoration 放在 AppShell 前面（新页从顶部开始，后退前进恢复；先于 --nav-old-dy 的计算）",
          "return <><ScrollRestoration />{h.bare ? <Outlet /> : <AppShell />}</>" in router)
    check("管理后台切标签（只改查询参数）不回顶部", "setParams({ tab: v }, { replace: true, preventScrollReset: true })" in src("src/pages/Admin.tsx"))
    nm = WEB / "node_modules"
    if nm.exists():
        out = tempfile.mkdtemp()
        r = subprocess.run(["npx", "vite", "build", "--outDir", out, "--emptyOutDir"], cwd=WEB, capture_output=True, text=True)
        built = "".join(p.read_text() for p in Path(out, "assets").glob("*.css")) if r.returncode == 0 else ""
        check("构建通过，产物里有转场样式", r.returncode == 0 and "view-transition-name:page" in built.replace(" ", ""), r.stderr[-200:])
    else:
        check("构建检查（跳过：没有 web/node_modules）", False, "跳过")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")
    sys.exit(0 if all(ok for _, ok, _ in RESULTS) else 1)


if __name__ == "__main__":
    main()
