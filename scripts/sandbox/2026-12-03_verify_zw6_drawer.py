"""ZW-6：手机导航抽屉——遮罩和抽屉一起进出，拖动 1:1 跟手收起，焦点困在抽屉里。静态检查 + 构建；逐帧实测见回执 ZW-UX.md。"""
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
    d = src("src/components/shell/useDrawer.ts")
    shell = src("src/components/shell/AppShell.tsx")
    check("遮罩一直挂着，和抽屉同一时长曲线（400ms，cubic-bezier(.32,.72,0,1)），关着时不接收点击",
          "{open && <div" not in shell and "transition-opacity duration-[400ms] ease-[cubic-bezier(.32,.72,0,1)]" in shell
          and "transition-transform duration-[400ms] ease-[cubic-bezier(.32,.72,0,1)]" in shell and "'pointer-events-none opacity-0'" in shell)
    check("拖动 1:1 跟手，遮罩跟进度；只认横向（竖向多 10px 算滚动）",
          "el.style.transform = `translateX(${d}px)`" in d and "1 + d / el.offsetWidth" in d and "Math.abs(my) > Math.abs(mx) + 10" in d)
    check("松手：速度超过 0.3px/ms 或拖过一半收起，否则弹回；剩余距离按比例接着走（至少 150ms）",
          "const FLICK = 0.3" in d and "v < -FLICK || dx < -w / 2" in d and "Math.max(150, Math.round(DURATION *" in d)
    check("拖过不算点击（手指下的导航项不跳转）", "el.addEventListener('click', stop, { capture: true, once: true })" in d)
    check("焦点：打开到第一个导航项，Tab/Shift+Tab 在抽屉里循环，Esc 收起并还给菜单按钮",
          "el.querySelector<HTMLElement>('nav a')?.focus" in d and "e.key !== 'Tab'" in d and "e.key === 'Escape'" in d
          and "menu.current?.focus" in d)
    check("打开时背后的顶栏和主内容 inert；关着时抽屉 inert；手机下 role=dialog aria-modal",
          shell.count("inert={mobile && open}") == 2 and "inert={mobile && !open}" in shell and "role: 'dialog', 'aria-modal': open" in shell)
    check("遮罩、关闭按钮收起时焦点还给菜单按钮", shell.count("onClick={closeAndReturn}") == 2 and "ref={menuRef}" in shell)
    check("从抽屉点导航：只认抽屉自己的位移结束再跳转，450ms 兜底",
          "e.target === aside && /transform|translate/.test(e.propertyName)" in shell and "window.setTimeout(go, 450)" in shell)
    check("减弱动态效果：拖动不受影响（不读设置）；松手后的位移由 ZW-1 的全局规则直接到位", "prefers-reduced-motion" not in d.split("const subscribe")[1])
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
