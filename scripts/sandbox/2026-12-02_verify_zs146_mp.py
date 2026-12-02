"""ZS-146 小程序二期公开接口：/api/v1/public/mp/{dataset}。

- 只给最新（每个指数、每个指标各自的最新一行），不接受日期或任何参数；
- 每行有日期和单位；合同多给的字段不出现；
- 21:30 只管 A 股：标了 A 股的数据集 21:30 前不出当天，境外数据集不受影响；不套上限只由数据集表决定，没有参数能改；
- 不做个股（用户 12-02）：小程序源码、构建产物和所有公开接口返回里，都没有个股代码、个股名称、个股财务字段；
  例外（用户 12-02，ZS-148）：日历里「行业事件」的标题可以有公司名和「财报」「发布会」，只给日期和事件名；
  这些标题仍然扫股票代码（A 股六位代码、.SH/.SZ/.BJ 后缀、港股代码）。其他字段和其他接口照旧全扫；
- 限流、缓存和一期共用；小程序源码里没有买卖推荐、股价、市值字样。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_verify_zs146_mp.py   （临时 SQLite + 夹具，不连上游）
"""
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite)
make_app, Client = suite.make_app, suite.Client
_fx = importlib.util.spec_from_file_location("mp_fixtures", ROOT / "scripts/sandbox/2026-12-02_build_mp_fixtures.py")
FX = importlib.util.module_from_spec(_fx)
_fx.loader.exec_module(FX)
RESULTS = []
SKIPPED = []
SH = timezone(timedelta(hours=8))
DATASET_KEYS = ("cn_index", "global_index", "us_sector_etf", "commodity_fx", "cn_macro", "us_macro")

# 个股相关：财务字段名、个股代码/名称字段名、常见个股代码和名称（样例）
STOCK_FIELDS = {"stock_code", "stock_name", "ts_code", "symbol_name", "revenue", "net_income", "eps", "operating_cash_flow",
                "gross_margin", "net_margin", "debt_to_asset", "roe", "close_price", "market_cap", "pe_ratio", "stocks", "members"}
STOCK_WORDS = ("AAPL", "MSFT", "NVDA", "TSLA", "AMZN", "GOOGL", "BABA", "苹果", "英伟达", "特斯拉", "阿里巴巴", "贵州茅台", "宁德时代",
               "财报", "营收", "净利润", "每股收益")
CN_CODE = re.compile(r"\b\d{6}\.(?:SH|SZ|BJ)\b")
# 行业事件标题里仍要拦的股票代码：六位数字（前后不是数字，中文紧挨着也算）、.SH/.SZ/.BJ 后缀、港股 4–5 位代码 .HK
TITLE_CODE = re.compile(r"(?<!\d)\d{6}(?:\.(?:SH|SZ|BJ)(?![A-Za-z]))?(?!\d)|\.(?:SH|SZ|BJ)(?![A-Za-z])|(?<!\d)\d{4,5}\.HK(?![A-Za-z])", re.I)
INDUSTRY_EVENT = "行业事件"


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


def at(text):
    t = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=SH).astimezone(timezone.utc)
    return lambda: t


def keys_of(obj, out=None):
    out = set() if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            keys_of(v, out)
    elif isinstance(obj, list):
        for v in obj:
            keys_of(v, out)
    return out


def index_codes():
    from insight_api.supplement import INDEX_CODES
    return set(INDEX_CODES) | {"399001.SZ"}


def stock_hits(text):
    """文本里的个股痕迹：A 股六位代码（指数代码除外）、常见个股代码和名称、个股财务字段名。"""
    hits = [m.group(0) for m in CN_CODE.finditer(text) if m.group(0) not in index_codes()]
    hits += [w for w in STOCK_WORDS if w in text]
    hits += [f for f in STOCK_FIELDS if re.search(rf'["\']{f}["\']', text)]
    return hits


def response_hits(text):
    """公开接口返回的个股痕迹。日历「行业事件」的标题只扫股票代码；其余部分照 stock_hits 全扫。"""
    try:
        body = json.loads(text)
    except ValueError:
        return stock_hits(text)
    events = ((body.get("data") or {}).get("events") if isinstance(body, dict) else None) or []
    hits = []
    for e in events:
        if isinstance(e, dict) and e.get("category") == INDUSTRY_EVENT and isinstance(e.get("title"), str):
            hits += [m.group(0) for m in TITLE_CODE.finditer(e["title"]) if m.group(0) not in index_codes()]
            e["title"] = ""
    return hits + stock_hits(json.dumps(body, ensure_ascii=False))


def verify_scan_rules():
    def cal(*events):
        return json.dumps({"data": {"events": [{"category": c, "title": t} for c, t in events]}}, ensure_ascii=False)
    check("扫描规则：行业事件标题写「英特尔三季度财报」「英伟达新品发布会」能通过",
          not response_hits(cal((INDUSTRY_EVENT, "英特尔三季度财报"), (INDUSTRY_EVENT, "英伟达新品发布会"))))
    blocked = {t: response_hits(cal((INDUSTRY_EVENT, t))) for t in
               ("贵州茅台600519年报", "宁德时代(300750.SZ)财报", "腾讯控股 00700.HK 业绩发布会", "某公司.BJ 上市")}
    check("扫描规则：行业事件标题里带股票代码的会被拦下（六位代码、.SH/.SZ/.BJ、港股代码）",
          all(blocked.values()), {k: v for k, v in blocked.items() if not v})
    check("扫描规则：宏观事件和其他字段照旧全扫（宏观事件标题有「财报」也拦下）",
          response_hits(cal(("宏观事件", "英特尔三季度财报"))) and
          response_hits(json.dumps({"data": {"events": [{"category": INDUSTRY_EVENT, "title": "展会", "country": "英伟达"}]}},
                                   ensure_ascii=False)))
    check("扫描规则：指数代码不算股票代码", not response_hits(cal((INDUSTRY_EVENT, "000300.SH 指数调整"))))


def verify_table():
    from insight_api.mp_datasets import DATASETS, banned_field
    check("数据集表：二期六个数据集（没有美股公司和财报）", set(DATASETS) == set(DATASET_KEYS), sorted(DATASETS))
    bad = [(d.key, ours) for d in DATASETS.values() for ours in d.fields.values() if banned_field(ours) or ours in STOCK_FIELDS]
    check("数据集表：返回字段里没有价格、市值、估值、个股、财务类名字", not bad, bad)
    check("（自检）判定规则能抓到 close_price、market_cap、pe_ratio，不会误伤 operating_cash_flow",
          all(banned_field(x) for x in ("close_price", "market_cap", "pe_ratio")) and not banned_field("operating_cash_flow"))
    check("数据集表：只有 cn_index 标了 A 股（按 21:30）", [d.key for d in DATASETS.values() if d.a_share] == ["cn_index"])
    check("数据集表：境外指数单独成条", {p.service for p in DATASETS["global_index"].parts}
          .isdisjoint({p.service for p in DATASETS["cn_index"].parts}))


def setup():
    fx = Path(tempfile.mkdtemp())
    for f in (ROOT / "backend/fixtures").glob("*.json"):
        shutil.copy(f, fx / f.name)
    FX.build(fx)
    # ZS-147：公开接口用小程序自己的账号；没配置时一律 503（见 verify_zs147_mp_account）
    return make_app(INSIGHT_FIXTURE_DIR=str(fx), INSIGHT_MP_UPSTREAM_API_KEY="k-mp-test")


def enable_routes(tc):
    adm = Client(tc)
    adm.login("root", "Init-Passw0rd-1")
    adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
    adm.login("root", "Admin-Passw0rd-2")
    a = "insight-svip"
    r = adm.post("/api/v1/admin/policy/drafts", json={"policy": {"routes": {"free": a, "vip": a, "svip": a, "admin": a}}, "reason": "路由"})
    adm.post(f"/api/v1/admin/policy/versions/{r.json()['version']}/confirm")


def verify_http():
    from fastapi.testclient import TestClient
    app = setup()
    with TestClient(app, base_url="http://testserver") as tc:
        enable_routes(tc)
        app.state.upstream.clock = at("2026-12-02 22:00")
        get = lambda p: tc.get("/api/v1/public/mp/" + p)
        for k in DATASET_KEYS:
            r = get(k)
            rows = r.json().get("rows", []) if r.status_code == 200 else []
            check(f"{k}：200，每行有日期（宏观为所属期）和单位", r.status_code == 200 and rows
                  and all((x.get("date") or x.get("period")) and x.get("unit") for x in rows), (r.status_code, rows[:1]))
            leaked = keys_of(r.json()) & {"volume", "price", "market_cap", "pe_ratio", "close_price", "change_20d_pct",
                                          "exchange", "previous_value", "previous", "return_20d_pct"}
            check(f"{k}：合同多给的字段不出现", not leaked, leaked)

        g = get("global_index").json()["rows"]
        hsi = [x for x in g if x["code"] == "HSI"]
        check("境外指数：每个指数只留最新一行（更早的旧行被丢掉）", len(hsi) == 1 and hsi[0]["date"] == "2026-12-02", hsi)
        dates = {x["market"]: x["date"] for x in g}
        check("境外指数：各按自己市场的日期，不强行对齐（港股 12-02，美股 12-01）",
              dates.get("港股") == "2026-12-02" and dates.get("美股") == "2026-12-01", dates)
        check("境外指数：港股、美股、日韩八个", sorted({x["code"] for x in g}) == sorted(
            ["HSI", "HSTECH", "HSCEI", "DJI", "SPX", "IXIC", "N225", "KS11"]))
        m = get("cn_macro").json()["rows"]
        cpi = [x for x in m if x["code"] == "CN_CPI_YOY"]
        check("宏观：每个指标只留最新一期，带所属期", len(cpi) == 1 and cpi[0]["period"] == "2026-10", cpi)
        check("宏观：中国宏观含社融", any(x["code"] == "CN_TSF" for x in m))
        check("美股行业：11 只行业 ETF", len(get("us_sector_etf").json()["rows"]) == 11)

        check("不接受日期参数：400", get("global_index?trade_date=2026-12-01").status_code == 400)
        check("不接受任何参数（不能靠参数绕过 21:30）：400", get("cn_index?visible_cap=0").status_code == 400
              and get("cn_index?cap=false").status_code == 400)
        for k in ("us_companies", "us_financials", "hk_stocks"):
            check(f"没登记的数据集 404：{k}", get(k).status_code == 404)

        # 21:30 只管 A 股
        app.state.upstream.clock = at("2026-12-02 21:00")
        a = get("cn_index").json()["rows"]
        g = get("global_index").json()["rows"]
        check("21:30 前：A 股指数不出当天（上游已有 12-02 也只给 12-01）", a and {x["date"] for x in a} == {"2026-12-01"},
              {x["date"] for x in a})
        check("21:30 前：境外指数照常给当天（港股 12-02）", any(x["date"] == "2026-12-02" for x in g))
        app.state.upstream.clock = at("2026-12-02 21:31")
        a = get("cn_index").json()["rows"]
        check("21:30 后：A 股指数给当天", a and {x["date"] for x in a} == {"2026-12-02"}, {x["date"] for x in a})
        check("A 股指数含深证成指（夹具）", any(x["code"] == "399001.SZ" for x in a))

        # 所有公开接口（一期和二期）返回里都没有个股
        app.state.gate.limiter._hits.clear()
        urls = [f"/api/v1/public/mp/{k}" for k in DATASET_KEYS] + [
            "/api/v1/public/overview", "/api/v1/public/calendar", "/api/v1/public/industries", "/api/v1/public/themes"]
        hits = {u: response_hits(tc.get(u).text) for u in urls}
        hits = {u: h for u, h in hits.items() if h}
        check("所有公开接口返回：没有个股代码、个股名称、个股财务字段", not hits, hits)
        pub = tc.get("/api/v1/public/calendar").json()["data"]["events"]
        check("公开日历：按中台类别只显示宏观事件和行业事件（ZS-148 起不再按标题关键词过滤）",
              {e["category"] for e in pub} == {"宏观事件", "行业事件"} and len(pub) == 6, [(e["category"], e["title"]) for e in pub])
        check("公开日历：行业事件里有头部公司财报（用户 12-02 定可以显示），个股扫描按例外规则通过",
              any(e["category"] == INDUSTRY_EVENT and "财报" in e["title"] for e in pub))

        # 缓存：同一请求第二次不再取数
        db = sqlite3.connect(os.environ["INSIGHT_DB_PATH"])
        n0 = db.execute("SELECT COUNT(*) FROM upstream_route_log").fetchone()[0]
        get("us_sector_etf")
        check("整份响应缓存：同一请求第二次不再取数", db.execute("SELECT COUNT(*) FROM upstream_route_log").fetchone()[0] == n0)
        # 限流和一期共用一组计数
        app.state.gate.limiter._hits.clear()
        codes = [get("us_sector_etf").status_code for _ in range(60)]
        check("限流和一期共用：二期接口用满 60 次后，一期接口也 429", codes.count(200) == 60
              and tc.get("/api/v1/public/overview").status_code == 429)


def verify_miniprogram():
    words = ("买入", "卖出", "看多", "看空", "推荐", "股价", "市值", "市盈率", "估值")
    src = ROOT / "miniprogram/src"
    hits, stock = [], []
    for p in src.rglob("*"):
        if p.suffix in (".vue", ".js", ".json"):
            t = p.read_text(encoding="utf-8")
            if p.name != "docs.js":      # docs.js 是免责声明等法律文字，含「不代表…推荐」「市场价格」
                hits += [(str(p.relative_to(src)), w) for w in words if w in t]
            stock += [(str(p.relative_to(src)), h) for h in stock_hits(t)]
    check("小程序源码：没有买卖推荐、股价、市值、估值字样（法律文字除外）", not hits, hits)
    check("小程序源码：没有个股代码、个股名称、个股财务字段", not stock, stock)
    check("小程序：没有美股财报页", not (src / "pages/usfin").exists() and "usfin" not in (src / "pages.json").read_text(encoding="utf-8"))
    dist = ROOT / "miniprogram/dist/build/mp-weixin"
    if (ROOT / "miniprogram/node_modules").exists():      # 有依赖就现场构建，保证查的是这次提交的产物
        import subprocess
        b = subprocess.run(["npm", "run", "build:mp-weixin"], cwd=ROOT / "miniprogram", capture_output=True, text=True)
        check("小程序构建（mp-weixin）成功", b.returncode == 0, b.stdout[-200:] + b.stderr[-200:])
    if dist.exists():
        stock = [(str(p.relative_to(dist)), h) for p in dist.rglob("*") if p.suffix in (".js", ".json", ".wxml")
                 for h in stock_hits(p.read_text(encoding="utf-8", errors="ignore"))]
        check("小程序构建产物（mp-weixin）：没有个股代码、个股名称、个股财务字段", not stock, stock[:5])
    else:
        SKIPPED.append("小程序构建产物检查：miniprogram/node_modules 不存在，没法构建（导出目录里把依赖目录链接过来即可）")


def main():
    verify_scan_rules()
    verify_table()
    verify_http()
    verify_miniprogram()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    for s in SKIPPED:
        print(f"| ⚠️ 跳过：{s} | — |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过" + (f"（另有 {len(SKIPPED)} 项跳过）" if SKIPPED else ""))
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
