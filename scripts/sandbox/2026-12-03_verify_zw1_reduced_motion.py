"""ZW-1：网页全部动画遵守系统「减弱动态效果」（界面连续性改造的前置项）。静态检查 + 构建产物检查。

- motion 组件：main.tsx 根部 MotionConfig reducedMotion="user"（去掉位移和缩放，留透明度）；
- BlurFade：减弱时 offset 0、blur 0、0.15s（MotionConfig 管不到 filter）；
- CSS：tokens.css 的 prefers-reduced-motion 块——过渡只留颜色、透明度、阴影，150ms；tw-animate 的缩放、位移、旋转、模糊归零，150ms；
  html 不平滑滚动；旋转的加载指示保留旋转、放慢到 1.5 秒一圈（页面里现在没有）；
- 脚本里的平滑滚动（DayStrip、行业页跳详情）走 lib/motion.scrollMotion()；
- Recharts 3（isAnimationActive 默认 'auto'）和 NumberFlow（respectMotionPreference 默认 true）本身就看这个设置，不改。
浏览器实测（ego-browser 模拟 prefers-reduced-motion）写在回执里。

运行：python3 scripts/sandbox/2026-12-03_verify_zw1_reduced_motion.py（构建检查需要 web/node_modules）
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
    m = src("src/main.tsx")
    check("main.tsx：根部包 MotionConfig reducedMotion=\"user\"，路由和数据都在里面",
          'import { MotionConfig } from \'motion/react\'' in m and re.search(r'<MotionConfig reducedMotion="user">\s*<QueryClientProvider', m))
    bf = src("src/components/fx/blur-fade.tsx")
    check("BlurFade：减弱时只淡入（offset 0、blur 0、0.15s）",
          ("useReducedMotion()" in bf or "useReducedMotionLive()" in bf) and 'blur = "0px"' in bf and "offset = 0" in bf and "duration = 0.15" in bf)
    t = src("src/styles/tokens.css")
    block = t[t.index("@media (prefers-reduced-motion: reduce)"):]
    check("tokens：减弱时 --dur-1/2/3 为 150ms（淡入淡出），--dur-draw、--dur-slow 为 0",
          all(f"--dur-{k}: 150ms" in block for k in (1, 2, 3)) and "--dur-draw: 0ms" in block and "--dur-slow: 0ms" in block)
    check("CSS：过渡只留颜色、透明度、阴影，没有 transform",
          "transition-property: color, background-color" in block and "transform" not in block.split("transition-property:")[1].split(";")[0])
    check("CSS：tw-animate 按子串匹配带状态前缀的类，缩放 1、位移 0、旋转 0、模糊 0，150ms",
          '[class*="animate-in"], [class*="animate-out"]' in block
          and all(f"--tw-{d}-{k}: {v} !important" in block for d in ("enter", "exit")
                  for k, v in (("scale", "1"), ("rotate", "0"), ("blur", "0"), ("translate-x", "0"), ("translate-y", "0"))))
    check("CSS：html 不平滑滚动；旋转加载指示放慢到 1.5 秒一圈", "scroll-behavior: auto !important" in block
          and ".animate-spin { animation-duration: 1.5s !important; }" in block)
    check("脚本平滑滚动都看系统设置（不再写死 behavior: 'smooth'）",
          "behavior: 'smooth'" not in src("src/components/calendar/DayStrip.tsx")
          and "behavior: 'smooth'" not in src("src/pages/Industries.tsx")
          and "matches ? 'auto' : 'smooth'" in src("src/lib/motion.ts"))
    check("总览卡片的悬停小箭头：减弱时不位移", "motion-reduce:transform-none" in src("src/pages/Overview.tsx"))
    nm = WEB / "node_modules"
    if nm.exists():
        rc = (nm / "recharts/lib/cartesian/Line.js").read_text(encoding="utf-8")
        nf = (nm / "number-flow/dist/lite.mjs").read_text(encoding="utf-8")
        check("Recharts 3 折线默认 isAnimationActive: 'auto'（看系统设置）", "isAnimationActive: 'auto'" in rc)
        check("NumberFlow 默认 respectMotionPreference: true", "respectMotionPreference: !0" in nf)
        out = tempfile.mkdtemp()
        r = subprocess.run(["npx", "vite", "build", "--outDir", out, "--emptyOutDir"], cwd=WEB, capture_output=True, text=True)
        css = "".join(p.read_text() for p in Path(out, "assets").glob("*.css")) if r.returncode == 0 else ""
        check("构建通过，产物里有 tw-animate 的减弱规则", r.returncode == 0 and '[class*=animate-in]' in css.replace('"', ""), r.stderr[-200:])
    else:
        check("构建检查（跳过：没有 web/node_modules）", False, "跳过")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")
    sys.exit(0 if all(ok for _, ok, _ in RESULTS) else 1)


if __name__ == "__main__":
    main()
