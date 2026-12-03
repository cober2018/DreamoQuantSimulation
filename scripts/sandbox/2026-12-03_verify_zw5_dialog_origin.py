"""ZW-5：确认框、购买框从触发按钮长出来，关闭时缩回按钮（clip-path 显现，不缩放）。静态检查 + 构建；逐帧实测见回执 ZW-UX.md。

- lib/dialogOrigin.ts：捕获阶段记下按下的按钮（1 秒内有效），键盘打开用焦点元素；按钮不在、不在视口内、减弱动态效果时不打标记，退回原淡入淡出；
- 打开：按最终尺寸渲染，clip-path 从按钮矩形（按钮圆角）展开到外扩 32px（留阴影），同时从按钮位置平移回正中；内容过半淡入；
- 关闭：按当时按钮位置裁回按钮，内容前 30% 淡出；关闭途中遮罩、对话框、body 都不挡点击（不锁输入）；关闭后焦点还给按钮；
- DialogHost 的确认框、输入框、明文框关闭时先 open=false 留到退出动画放完（原来直接卸载，没有退出动画、焦点回不去）。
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
    o = src("src/lib/dialogOrigin.ts")
    css = src("src/styles/app.css")
    z5 = css[css.index("/* ZW-5"):]
    host = src("src/components/shell/DialogHost.tsx")
    check("记录触发元素：捕获阶段 pointerdown，键盘 Enter/空格用焦点元素，1 秒内有效",
          "document.addEventListener('pointerdown'" in o and ", true)" in o and "e.key !== 'Enter' && e.key !== ' '" in o
          and "performance.now() - last.t < 1000" in o)
    check("按钮不在、不在视口内、减弱动态效果时不打标记（退回原来的淡入淡出）",
          "!trigger || !trigger.isConnected || reduced()" in o and "if (!inView(r)) return false" in o and "delete content.dataset.dlgOrigin" in o)
    check("关闭时按当时按钮位置重算终点；收起途中恢复 body 点击", "content.dataset.state !== 'closed'" in o and "document.body.style.pointerEvents = ''" in o)
    for f in ("src/components/ui/dialog.tsx", "src/components/ui/alert-dialog.tsx"):
        s = src(f)
        check(f"{Path(f).name}：挂上 attachOrigin，关闭后焦点还给按钮（不覆盖调用方的 onCloseAutoFocus）",
              "attachOrigin(el)" in s and "onCloseAutoFocus?.(e); if (!e.defaultPrevented) returnFocus(box.current, e)" in s
              and "  onCloseAutoFocus,\n  ...props" in s)
    check("打开：clip-path 从按钮矩形（按钮圆角）到外扩 32px，同时从按钮位置平移回来，不缩放",
          "from { clip-path: inset(var(--dlg-iy) var(--dlg-ix) round var(--dlg-r0)); transform: translate(var(--dlg-dx), var(--dlg-dy)); }" in z5
          and "to { clip-path: inset(-32px round calc(var(--dlg-r1) + 32px)); transform: none; }" in z5 and "scale" not in z5)
    check("内容过半淡入、关闭前 30% 淡出", "@keyframes dlg-content-in { 0%, 50% { opacity: 0; } 100% { opacity: 1; } }" in z5
          and "@keyframes dlg-content-out { 0% { opacity: 1; } 30%, 100% { opacity: 0; } }" in z5)
    check("时长：桌面开 280ms / 关 240ms，lg 以下 400 / 340ms", "dlg-grow 280ms" in z5 and "dlg-shrink 240ms" in z5
          and "animation-duration: 400ms" in z5 and "animation-duration: 340ms" in z5)
    check("关闭途中遮罩、对话框不挡点击（Radix 内联样式，用 !important）",
          '[data-slot$="dialog-overlay"][data-state="closed"], [data-slot$="dialog-content"][data-state="closed"] { pointer-events: none !important; }' in z5)
    check("DialogHost：关闭先 open=false，内容留到退出动画放完", "function useLast<T>" in host and "<AlertDialog open={open}" in host
          and "<Dialog open={open}" in host and "<Dialog open={cur === opts}" in host)
    nm = WEB / "node_modules"
    if nm.exists():
        out = tempfile.mkdtemp()
        r = subprocess.run(["npx", "vite", "build", "--outDir", out, "--emptyOutDir"], cwd=WEB, capture_output=True, text=True)
        built = "".join(p.read_text() for p in Path(out, "assets").glob("*.css")) if r.returncode == 0 else ""
        check("构建通过，产物里有对话框动画", r.returncode == 0 and "dlg-grow" in built, r.stderr[-200:])
    else:
        check("构建检查（跳过：没有 web/node_modules）", False, "跳过")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")
    sys.exit(0 if all(ok for _, ok, _ in RESULTS) else 1)


if __name__ == "__main__":
    main()
