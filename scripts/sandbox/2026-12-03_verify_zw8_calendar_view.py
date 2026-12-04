"""ZW-8：日历「日 / 月」切换——选中框从日条飞到月历格子（反之亦然）。静态检查 + 构建；逐帧实测见回执 ZW-UX.md。"""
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
    v = src("src/lib/calViewVt.ts")
    cal = src("src/pages/Calendar.tsx")
    ds = src("src/components/calendar/DayStrip.tsx")
    mg = src("src/components/calendar/MonthGrid.tsx")
    css = src("src/styles/app.css")
    z8 = css[css.index("/* ZW-8"):]
    check("分段控件切换走 switchCalView（同文档 View Transition）", "onValueChange={(v) => switchCalView(() => setView(v))}" in cal)
    check("视图区、事件区标记；选中框两边都有 data-cal-sel", "<div data-cal-view>" in cal and "<div data-cal-list " in cal
          and "data-cal-sel layoutId=\"cal-day-sel\"" in ds and "data-cal-sel layoutId=\"cal-month-sel\"" in mg)
    check("更新里 flushSync 后再给新框命名；新视图没有选中框时打 calNobox 让旧框原地淡出",
          "flushSync(apply)" in v and "to.style.viewTransitionName = 'cal-sel'" in v and "root.dataset.calNobox = ''" in v
          and "html[data-cal-nobox]::view-transition-group(cal-sel) { animation: cal-sel-gone 90ms linear both; }" in z8)
    check("结束（含被打断）清掉名字和标记；清掉上次侧栏切页的位移", "vt.finished.finally" in v and "--nav-old-dy', '0px'" in v)
    check("选中框由组本身画：边框、主题色底色，快照不显示（改宽高不缩放，边框不变粗、不跳色）",
          "::view-transition-group(cal-sel) { border: 1px solid var(--color-primary); background: color-mix(in oklab, var(--color-accent) 45%, transparent);" in z8
          and "::view-transition-old(cal-sel), ::view-transition-new(cal-sel) { display: none; }" in z8)
    check("视图区旧 30% 前淡出、新 50% 起淡入；快照原尺寸贴左上", "::view-transition-old(cal-view) { animation-name: card-page-out; }" in z8
          and "::view-transition-new(cal-view) { animation-name: card-page-in; }" in z8 and "object-fit: none; object-position: left top" in z8)
    check("时长：桌面 300ms、lg 以下 450ms", "animation-duration: 300ms" in z8 and "animation-duration: 450ms" in z8)
    check("减弱动态效果：不飞框，视图 150ms 交叉淡化，事件区不平移",
          "reduced() ? null" in v and "::view-transition-group(cal-list) { animation: none !important; }" in z8 and "nav-xfade-out" in z8)
    check("日条首次出现立刻把选中日放中间（layout 阶段，截新画面前到位）；之后点选照旧平滑滚动",
          "useLayoutEffect(() => {" in ds and "box.current.scrollLeft =" in ds and "if (first.current) { first.current = false; return }" in ds)
    check("日 / 月切换挂载月历时不叠月历自己的进场（翻月照旧）", "'vtCal' in document.documentElement.dataset ? false : { opacity: 0, y: 6 }" in mg)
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
