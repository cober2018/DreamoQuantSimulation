"""口径更正（12-09 总控派）：成交额、涨跌家数、上涨占比、上涨股成交占比是沪深京全部 A 股（含 ST），只改标签、不动数据。

1. 网页、文档、博客、网关文字、复盘方法论包里不再有「两市」（博客里泛指别处只看沪深两市股票的那一句除外）。
2. 卡片和回看写明口径：涨跌家数旁「沪深京，含 ST」，成交额卡「沪深京三市成交额 含 ST」，回看格子「三市成交额」；
   回看脚注同时写两种范围（涨跌停只含沪深 A 股，不含 ST、北交所）。
3. 数据和计算没动：这次改动不碰取数字段、算法（只改字符串）。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-09_verify_three_market_label.py
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:300]))


def read(p):
    return (ROOT / p).read_text(encoding="utf-8")


# 博客里泛指别处统计范围的一句；每日快照里涨跌停、封板率那几句本来就是沪深口径（只含沪深 A 股），照实写「沪深两市」
ALLOWED = ("有的只看沪深两市股票", "沪深两市涨停", "沪深两市封板率")
files = [p for d in ("web/src", "web/content", "web/seo", "web/scripts", "backend/insight_api")
         for p in (ROOT / d).rglob("*") if p.is_file() and p.suffix in (".ts", ".tsx", ".md", ".mjs", ".py", ".json")]
hits = [(str(p.relative_to(ROOT)), line) for p in files for line in p.read_text(encoding="utf-8").splitlines()
        if "两市" in __import__("functools").reduce(lambda t, x: t.replace(x, ""), ALLOWED, line)]
check("1a 网页、文档、博客、网关、方法论包里没有「两市」（博客泛指别处的一句除外）", not hits, hits[:5])

breadth = read("web/src/components/charts/BreadthCard.tsx")
overview = read("web/src/pages/Overview.tsx")
board = read("web/src/components/charts/ReviewBoard.tsx")
demo = read("web/src/components/site/HistoryDemo.tsx")
check("2a 涨跌家数卡标题旁写「沪深京，含 ST」", ">涨跌家数 <span" in breadth and "沪深京，含 ST" in breadth)
check("2b 成交额卡标题「沪深京三市成交额」并注「含 ST」", "<Eyebrow>沪深京三市成交额 <span" in overview and "含 ST</span></Eyebrow>" in overview)
check("2c 近 60 日回看格子写「三市成交额」", '<TrendTile label="三市成交额"' in board)
scope = "涨跌家数、上涨占比、成交额是沪深京全部 A 股（含 ST）；涨停、跌停、炸板只含沪深 A 股，不含 ST、北交所。"
check("2d 回看脚注（总览和首页演示）同时写两种范围", scope in board and scope in demo)
content = read("web/src/intro/content.ts")
check("2e 首页星图的亮星名字和格子对得上（三市成交额 → turnover）",
      "'三市成交额']" in content and "{ 三市成交额: 'turnover'" in content)
pack = json.loads(read("web/src/review/pack.v1.json"))
gl = {g["id"]: g for g in pack["glossary"]}
check("2f 方法论包：成交额、涨跌家数、上涨股成交占比的含义写明沪深京三市全部 A 股含 ST；版本号 1.1.1 起（本次 1.1.2 不影响此项）",
      pack["pack_version"] in ("1.1.1", "1.1.2") and all("沪深京三市全部 A 股" in gl[k]["meaning"] for k in ("market_turnover", "breadth", "up_turnover_share"))
      and gl["market_turnover"]["term"] == "沪深京三市成交额")
docs = read("web/content/docs/indicators-overview.md")
check("2g 指标手册：成交额、上涨占比写范围和算法；涨停一节写明和涨跌家数范围不同",
      "## 沪深京三市成交额" in docs and "平盘不计入" in docs and "这和上面的涨跌家数、成交额范围不同" in docs)

# 3. 只改标签：和 main 比，代码文件改动行里的英文标识符（字段名、变量、函数）改前改后一样；
#    只允许多出口径小标签的写法（span、className 和样式类名）
# 只看口径更正这一个提交（和别的分支合并后，main 之后还有别的改动，不能拿 main 比）
commit = subprocess.run(["git", "log", "-1", "--format=%H", "--grep=口径标签改为沪深京三市"],
                        cwd=ROOT, capture_output=True, text=True).stdout.strip()
diff = subprocess.run(["git", "diff", f"{commit}^", commit, "--unified=0", "--", "web/src", "backend/insight_api", ":!*.json"],
                      cwd=ROOT, capture_output=True, text=True).stdout if commit else ""
ids = lambda sign: sorted(t for l in diff.splitlines() if l.startswith(sign) and not l.startswith(sign * 3)
                          for t in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", l[1:]))
markup = {"span", "className", "tracking", "normal", "text", "ink", "A", "ST"}   # A、ST 是口径文字「A 股」「含 ST」
removed, added = ids("-"), ids("+")
extra = [t for t in added if t not in markup]
for t in removed:
    if t in extra:
        extra.remove(t)
if commit:
    check("3a 代码改动只是标签文字：改动行的字段名、变量、函数和改之前一样（只多出口径小标签的 span 和样式），数据、计算没动",
          diff and not extra and all(t in added for t in removed), (extra[:10], [t for t in removed if t not in added][:10]))
else:
    print("（3a 跳过：这里没有 git 历史，比如 git archive 导出；在仓库里运行才查）")

print("| 检查项 | 结果 |\n|---|---|")
for name, ok, detail in RESULTS:
    print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
passed = sum(1 for _, ok, _ in RESULTS if ok)
print(f"\n{passed}/{len(RESULTS)} 通过")
sys.exit(0 if passed == len(RESULTS) else 1)
