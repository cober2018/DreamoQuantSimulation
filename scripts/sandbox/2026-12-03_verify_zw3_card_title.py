"""ZW-3：总览「更多数据」卡片标题延续成目标页 h1，返回原路退回。静态检查 + 构建；逐帧实测写在回执 ZW-UX.md。

- 名字只在转场期间给被点的那一张卡（lib/cardVt.ts，内联 view-transition-name）；导航完成、被打断（再点卡片或侧栏、分块失败）都清掉；
- 卡片不在视口内不命名（去和回都是）；减弱动态效果不命名；
- 新页 h1 在 html[data-vt-card] 时取名 card-title（新快照截之前、旧快照截之后才加）；
- 标题按原比例缩放贴左上，7.5%–27.5% 互补交替；内容区旧页 30% 前淡出、新页 50%–80% 淡入；桌面 350ms、lg 以下 500ms；
- 转场标记等整个转场结束（:active-view-transition 为假）才清，避免中途改动画名让浏览器重放；
- 没权限的数据页直接链到 /locked/<key>（侧栏和卡片），不经过路由守卫的重定向。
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
    vt = src("src/lib/cardVt.ts")
    ov = src("src/pages/Overview.tsx")
    shell = src("src/components/shell/AppShell.tsx")
    css = src("src/styles/app.css")
    z3 = css[css.index("/* ZW-3"):]
    check("卡片 Link 带 viewTransition，点击时只给这张卡的标题命名（修饰键点击不命名）",
          "viewTransition" in ov and "markCard(e.currentTarget.querySelector<HTMLElement>('[data-card-title]'), p.key" in ov
          and "!e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0" in ov and "data-card-title={p.key}" in ov)
    check("点下一张卡或返回前先清掉上一次的名字", "export function markCard" in vt and vt.index("clearPending()\n  clearBack()") < vt.index("el.style.viewTransitionName = 'card-title'"))
    check("点侧栏时清掉卡片名字", "clearPending()   // 点了卡片又马上点侧栏" in shell)
    check("导航结束但没到目标页（打断、分块失败）时清掉", "export function idleCard" in vt
          and "useEffect(() => { if (navigation.state === 'idle') idleCard(pathname) }, [navigation.state, pathname])" in shell)
    check("新页提交后（新快照截之前）才给 html 加 data-vt-card；每次提交先清掉旧的", "delete root().dataset.vtCard" in vt
          and "root().dataset.vtCard = ''" in vt and "commitCard(pathname, navType === 'POP')" in shell)
    check("卡片不在视口内不命名（去和回）；减弱动态效果、不支持时不命名",
          vt.count("inView(el)") == 2 and "r.top >= 0 && r.bottom <= window.innerHeight" in vt
          and "prefers-reduced-motion: reduce" in vt and "'startViewTransition' in document" in vt)
    check("返回只在后退（POP）回总览、且上一页是从卡片进来的时候", "if (pop && prev && pathname === '/overview' && !off())" in vt)
    check("转场标记等整个转场结束才清（避免中途改动画名重放），1.5 秒兜底",
          ":active-view-transition" in vt and "requestAnimationFrame(settle)" in vt and "window.setTimeout(done, 1500)" in vt)
    check("从卡片进入（含被打断没配对的）焦点给新页 h1", "if (fromClick) return pathname !== '/overview'" in vt
          and "focusTitle.current = true" in shell)
    check("没权限的数据页直接链到预告页（侧栏、卡片）",
          "to={can(p.perm) ? p.path : `/locked/${p.key}`}" in shell and "to={can(p.perm) ? p.path : `/locked/${p.key}`} viewTransition" in ov)
    check("新页 h1 取同名只在 html[data-vt-card] 时", "html[data-vt-card] [data-page-title] { view-transition-name: card-title; }" in z3)
    check("标题快照按原比例缩放贴左上（不拉伸），互补交替 7.5%–27.5% + plus-lighter",
          "height: 100%; width: auto; object-fit: contain; object-position: left top;" in z3 and "mix-blend-mode: plus-lighter" in z3
          and "@keyframes card-title-out { 0%, 7.5% { opacity: 1; } 27.5%, 100% { opacity: 0; } }" in z3)
    check("内容区：旧页 30% 前淡出，新页 50%–80% 淡入",
          "@keyframes card-page-out { 0% { opacity: 1; } 30%, 100% { opacity: 0; } }" in z3
          and "@keyframes card-page-in { 0%, 50% { opacity: 0; } 80%, 100% { opacity: 1; } }" in z3)
    check("时长：桌面 350ms、lg 以下 500ms，曲线 cubic-bezier(.32,.72,0,1)",
          "animation-duration: 350ms" in z3 and "animation-duration: 500ms" in z3 and "cubic-bezier(.32, .72, 0, 1)" in z3)
    nm = WEB / "node_modules"
    if nm.exists():
        out = tempfile.mkdtemp()
        r = subprocess.run(["npx", "vite", "build", "--outDir", out, "--emptyOutDir"], cwd=WEB, capture_output=True, text=True)
        built = "".join(p.read_text() for p in Path(out, "assets").glob("*.css")) if r.returncode == 0 else ""
        check("构建通过，产物里有卡片标题转场样式", r.returncode == 0 and "card-title" in built, r.stderr[-200:])
    else:
        check("构建检查（跳过：没有 web/node_modules）", False, "跳过")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")
    sys.exit(0 if all(ok for _, ok, _ in RESULTS) else 1)


if __name__ == "__main__":
    main()
