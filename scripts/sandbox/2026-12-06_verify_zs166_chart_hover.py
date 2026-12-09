"""ZS-166：图表悬停看历史，缺数显示「暂缺」（12-06 用户报：参与热度三张卡的迷你图不能悬停，看不到那一天的数）。

本批（参与度页先不动，等另一批次的分支合进来再接参与热度三卡和卖压卡）：
- TrendTile：给了 dates 时，回看那一天的日期写在右上角；回看到缺数日，大数字写「暂缺」（以前是「—」，和「从来没有值」混在一起）。
  外层没接 hover 时格子自己回看。
- TrendSpark / Sparkline / MiniBars：给了 dates 时悬停显示「日期 数值 单位」，缺数写「暂缺」。
  Sparkline 以前把缺的点直接删掉、前后连成一条线，现在留在原位、线断开。
- SeriesChart：提示框里缺的那条写「暂缺」；整天缺数时 recharts 默认不出提示框（filterNull），现在写「日期 当日数据暂缺」；
  叠柱里按设计为空的那一段不列。
- 成交额 20 日均值：取截至当天、有数的最近 20 个交易日；以前要求窗口里 20 天都有数，缺一天后面 20 天的线全没了。
- 接上 dates 的地方：总览指数迷你线（卡片和表格）、基准指数 60 日线、成交额柱（卡片大数字跟着回看）、涨跌家数（缺数写「暂缺」）、
  行业表每行的累计涨跌迷你线、题材封板率和最高连板。

检查分三部分：源码静态检查；vite 构建；--e2e 时生成夹具（60 个交易日截至 2026-09-09，08-20 整天缺数）、
起本地网关（fixture、auth off）和 vite，用干净的 WebKit 逐个图悬停（2026-12-06_zs166_hover_e2e.mjs）。

运行：python3 scripts/sandbox/2026-12-06_verify_zs166_chart_hover.py [--e2e]
  --e2e 需要后端依赖（用跑后端的那个 python）、web/node_modules 和 playwright-core（路径用 PLAYWRIGHT_CORE 指定）。
"""
import datetime
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
RESULTS = []
PW = os.environ.get("PLAYWRIGHT_CORE", "/Users/mshengran/xhs-analytics/node_modules/playwright-core/index.mjs")


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:300]))


def src(p):
    return (WEB / "src" / p).read_text(encoding="utf-8")


def static():
    tip = src("components/charts/HoverTip.tsx")
    check("HoverTip：缺数文字是「暂缺」，有值时按 format 写", "GAP_TEXT = '暂缺'" in tip and "tipValue" in tip)
    tile = src("components/charts/TrendTile.tsx")
    check("TrendTile：回看到缺数日写「暂缺」，日期写在右上角（data-tile-day）",
          "gap ? <span" in tile and "GAP_TEXT" in tile and "data-tile-day" in tile and "dates?:" in tile)
    check("TrendTile：缺数时右上角只留日期，不带单位", "{gap ? '' : unit}" in tile)
    check("总览成交额卡：大数字写「暂缺」时不带「亿元」", "{!(tvDay && cardTurnover == null) && <span className=\"text-sm text-ink-3\">亿元</span>}" in src("pages/Overview.tsx"))
    check("TrendTile：外层没接 hover 时自己回看", "const self = !onHover && !!dates && !!series" in tile and "onHover={self ? setOwn : onHover}" in tile)
    ts = src("components/charts/TrendSpark.tsx")
    check("TrendSpark：给了 dates 时悬停显示 HoverTip", "<HoverTip" in ts and "dates[hover]" in ts)
    sp = src("components/charts/Sparkline.tsx")
    check("Sparkline：缺的点留在原位、线断开（不再先删掉空值再连线）",
          "pts.map((v, i) => `${i ? 'L' : 'M'}" not in sp and "pen = false; return" in sp)
    check("Sparkline：给了 dates 才能悬停，显示 HoverTip", "const interactive = !!dates" in sp and "<HoverTip" in sp)
    mb = src("components/charts/MiniBars.tsx")
    check("MiniBars：给了 dates 时悬停显示「日期 数值」，可补 20 日均值", "<HoverTip" in mb and "tipExtra" in mb)
    sc = src("components/charts/SeriesChart.tsx")
    check("SeriesChart：关掉 filterNull，整天缺数写「当日数据暂缺」，缺的那条写「暂缺」，叠柱空段不列",
          "filterNull={false}" in sc and "data-tip-gap" in sc and "当日数据{GAP_TEXT}" in sc and "stacked.has(" in sc and "'—'}" not in sc)
    bc = src("components/charts/BreadthCard.tsx")
    check("涨跌家数：回看到缺数日三个数写「暂缺」", bc.count("hover != null ? <span className=\"text-sm text-ink-3\">{GAP_TEXT}</span>") == 2)
    ov = src("pages/Overview.tsx")
    check("总览：三处指数迷你线都接上日期（closeTip）", ov.count("{...closeTip(") == 3)
    check("总览：成交额柱接上日期、单位亿元、20 日均值", "tipFormat={(v) => `${Math.round(v).toLocaleString('zh-CN')} 亿元`}" in ov and "20 日均" in ov)
    check("总览：成交额卡跟着柱子回看（大数字、上涨股成交、右上角日期），缺数日写「暂缺」",
          "onHover={setTvHover}" in ov and "const cardTurnover = tvDay ? tvDay.turnover : turnoverBillion" in ov and "回看 {tvDay.date}" in ov)
    check("总览：20 日均值取有数的最近 20 个交易日，缺数日跳过，之后照常画",
          ".filter((x): x is number => x != null).slice(-20)" in ov and "if (i < 19) return null" not in ov)
    it = src("components/industries/IndustryTable.tsx")
    check("行业表：累计涨跌迷你线接上日期，写「累计 ±x.xx%」", "dates={pts.map((p) => p.trade_date)}" in it and "累计 " in it)
    th = src("pages/Themes.tsx")
    check("题材：封板率、最高连板接上日期", "dates={recent.map((h) => h.trade_date)}" in th)


def build():
    if not (WEB / "node_modules").exists():
        check("构建（跳过：没有 web/node_modules）", False, "跳过")
        return
    r = subprocess.run(["npx", "tsc", "--noEmit"], cwd=WEB, capture_output=True, text=True)
    check("tsc 类型检查通过", r.returncode == 0, (r.stdout + r.stderr)[-300:])
    out = tempfile.mkdtemp()
    r = subprocess.run(["npx", "vite", "build", "--outDir", out, "--emptyOutDir"], cwd=WEB, capture_output=True, text=True)
    check("vite 构建通过", r.returncode == 0, r.stderr[-300:])
    shutil.rmtree(out, ignore_errors=True)


GAP = "2026-08-20"


def trade_days(end: datetime.date, n: int):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= datetime.timedelta(days=1)
    return out[::-1]


def make_fixtures(fx: Path):
    """在原夹具基础上加 60 个交易日的历史（截至 2026-09-09，和夹具的数据日一致），GAP 那天整天缺数。"""
    shutil.copytree(ROOT / "backend" / "fixtures", fx)
    days = trade_days(datetime.date(2026, 9, 9), 60)
    p = fx / "public-market-index-position.json"
    j = json.loads(p.read_text())
    for k, code in enumerate(["000001.SH", "399001.SZ", "000016.SH", "399006.SZ", "000688.SH", "000300.SH", "000905.SH", "000852.SH", "000985.SH"]):
        base = [3800, 11900, 2700, 2650, 1270, 4500, 6600, 6900, 5500][k]
        rows = [{"date": dt, "index_code": code, "close": None if dt == GAP else round(base * (1 + 0.03 * math.sin(i / 7 + k)), 2), "valuation": None}
                for i, dt in enumerate(days)]
        j[f"history|2026-09-09|index_code={code}|sessions=60"] = {"rows": rows, "trade_date": "2026-09-09"}
    p.write_text(json.dumps(j, ensure_ascii=False))
    p = fx / "public-market-participation.json"
    j = json.loads(p.read_text())
    br, ph = [], []
    for i, dt in enumerate(days):
        miss = dt == GAP
        br.append({"trade_date": dt, "index_code": "000300.SH", "index_change_pct": 0.1, "up_count": None if miss else 2000 + 30 * i % 900,
                   "down_count": None if miss else 2600 - 25 * i % 800, "turnover_yi": None if miss else 9000 + 40 * i,
                   "up_turnover_share": None if miss else 0.45, "data_status": "missing" if miss else "ready"})
        ph.append({"date": dt, "turnover": None if miss else 9000 + 40 * i + 300 * math.sin(i / 3), "relative_turnover": None if miss else round(1 + 0.2 * math.sin(i / 5), 2),
                   "recent_position_pct": None if miss else round(50 + 40 * math.sin(i / 6), 2), "low_participation_days": None if miss else 0,
                   "duration_is_lower_bound": False, "selling_pressure_pct": None if miss else 50, "selling_share_reference_pct": None if miss else 50, "buy_sell_change_pp": 0.1})
    j["breadth-history|2026-09-09|sessions=60"] = {"rows": br, "trade_date": "2026-09-09"}
    j["history|2026-09-09|sessions=60"] = {"rows": ph, "trade_date": "2026-09-09"}
    p.write_text(json.dumps(j, ensure_ascii=False))
    # 涨停序列：网关按 20 日一页往前翻 3 页；GAP 那天中台不返回，网关按交易日补一行 missing
    p = fx / "public-limit-pool-structure.json"
    j = json.loads(p.read_text())
    row = lambda dt, i: {"trade_date": dt, "tier_counts": [{"tier": "首板", "count": 30 + i % 15}, {"tier": "2连板", "count": 8}, {"tier": "3连板", "count": 2}, {"tier": "高板", "count": 1}],
                         "broken_board_count": 15 + i % 7, "limit_down_count": 3 + i % 5}
    for pg in range(3):
        chunk = days[60 - 20 * (pg + 1):60 - 20 * pg]
        end = days[59] if pg == 0 else (datetime.date.fromisoformat(days[60 - 20 * pg]) - datetime.timedelta(days=1)).isoformat()
        j[f"history|{end}|sessions=20"] = {"rows": [row(dt, i) for i, dt in enumerate(chunk) if dt != GAP], "trade_date": end}
    p.write_text(json.dumps(j, ensure_ascii=False))


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); return port


def wait(url, secs=40):
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            urllib.request.urlopen(url, timeout=2).read(); return True
        except Exception:
            time.sleep(0.5)
    return False


def e2e():
    if not Path(PW).exists() or not (WEB / "node_modules").exists():
        check("浏览器回归（跳过：没有 playwright-core 或 web/node_modules）", False, "跳过")
        return
    tmp = Path(tempfile.mkdtemp())
    make_fixtures(tmp / "fx")
    api, web = free_port(), free_port()
    env = {**os.environ, "INSIGHT_DATA_MODE": "fixture", "INSIGHT_FIXTURE_DIR": str(tmp / "fx"), "INSIGHT_AUTH_MODE": "off",
           "INSIGHT_DB_PATH": str(tmp / "db.sqlite3")}
    procs = [subprocess.Popen([sys.executable, "-m", "uvicorn", "insight_api.main:app", "--port", str(api)], cwd=ROOT / "backend", env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
             subprocess.Popen(["npx", "vite", "--port", str(web), "--host", "127.0.0.1", "--strictPort"], cwd=WEB,
                              env={**os.environ, "INSIGHT_API_TARGET": f"http://127.0.0.1:{api}"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
    try:
        up = wait(f"http://127.0.0.1:{api}/api/v1/health") and wait(f"http://127.0.0.1:{web}/")
        check("本地网关和 vite 起来了", up)
        if not up:
            return
        shots = Path(os.environ.get("ZS166_SHOTS", tmp / "shots")); shots.mkdir(parents=True, exist_ok=True)
        for width in (1440, 390):
            r = subprocess.run(["node", str(Path(__file__).with_name("2026-12-06_zs166_hover_e2e.mjs")), f"http://127.0.0.1:{web}", str(shots), str(width), PW],
                               capture_output=True, text=True, timeout=600)
            for line in r.stdout.splitlines():
                parts = line.split("  ")
                if len(parts) >= 2 and parts[0] in ("PASS", "FAIL"):
                    check(f"[{width}] {parts[1]}", parts[0] == "PASS", "  ".join(parts[2:]))
            if r.returncode not in (0, 1):
                check(f"[{width}] 浏览器脚本运行", False, r.stderr[-300:])
        print(f"截图：{shots}")
    finally:
        for p in procs:
            p.terminate()


def main():
    static()
    build()
    if "--e2e" in sys.argv:
        e2e()
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    print(f"\n{sum(ok for _, ok, _ in RESULTS)}/{len(RESULTS)} 通过")
    sys.exit(0 if all(ok for _, ok, _ in RESULTS) else 1)


if __name__ == "__main__":
    main()
