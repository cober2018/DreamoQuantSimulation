"""每日盘后快照 /daily/YYYY-MM-DD（12-09）的验证。真网关（fixture 模式、要登录）+ 假上游行，不连生产。

假上游用 c3 12-09 在生产只读取到的 2026-11-18 数（up 1318、down 4133、turnover_yi 13800.17、up_turnover_share 0.481621；
梯队 32/7/0/1；炸板 24、跌停 42）。这些数和博客、市场总览上的 13,800 亿、24.2%、48.2%、涨停 40、封板率 62.5% 应当逐字一致。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-09_verify_daily_snapshot.py
"""
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update({"INSIGHT_DATA_MODE": "fixture", "INSIGHT_ENV": "development", "INSIGHT_AUTH_MODE": "required",
                   "INSIGHT_DB_PATH": str(Path(tempfile.mkdtemp()) / "daily.db"),
                   "INSIGHT_MP_UPSTREAM_API_KEY": "fixture-local"})

from fastapi.testclient import TestClient  # noqa: E402
from insight_api import daily, main as gw  # noqa: E402
from insight_api.tier_routing import current_context  # noqa: E402
from insight_api.upstream import FetchResult  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:300]))


DAY = "2026-11-18"
IDX = [("000001.SH", "上证指数", 3939.8123, -0.8149), ("399001.SZ", "深证成指", 13080.09, -0.9235),
       ("399006.SZ", "创业板指", 3069.2215, -1.1609), ("000688.SH", "科创50", 1339.555, 0.0), ("000300.SH", "沪深300", 4568.18, -0.6512),
       ("000852.SH", "中证1000", 7208.1, -1.2349), ("000905.SH", "中证500", 7000.0, -1.0)]
DATA = {
    DAY: {
        ("public-market-participation", "breadth"): [{"up_count": 1318, "down_count": 4133, "turnover_yi": 13800.17,
                                                      "up_turnover_share": 0.481621}],
        ("public-theme-limit-stats", "ladder"): [{"tier": "首板", "count": 32}, {"tier": "2连板", "count": 7},
                                                 {"tier": "3连板", "count": 0}, {"tier": "高板", "count": 1}],
        ("public-limit-pool-structure", "current"): [{"trade_date": DAY, "broken_board_count": 24, "limit_down_count": 42}],
        ("public-market-index-position", "overview"): [{"date": DAY, "index_code": c, "index_name": n, "close": cl,
                                                        "return_1d_pct": p} for c, n, cl, p in IDX],
    },
    # 有缺数的一天：上涨股成交占比没有、梯队没有
    "2026-11-17": {
        ("public-market-participation", "breadth"): [{"up_count": 2000, "down_count": 3000, "turnover_yi": 14675.0,
                                                      "up_turnover_share": None}],
        ("public-limit-pool-structure", "current"): [{"trade_date": "2026-11-17", "broken_board_count": 10, "limit_down_count": 5}],
    },
}
CALLS = []


async def fake_fetch(self, service_key, params, max_rows):
    ctx = current_context()
    CALLS.append((service_key, params.get("view"), params.get("trade_date"), params.get("fields", "").split(","),
                  ctx.role if ctx else None))
    day = params.get("trade_date")
    fields = params.get("fields", "").split(",")
    rows = DATA.get(day, {}).get((service_key, params.get("view")), [])
    return FetchResult(rows=[{k: v for k, v in r.items() if k in fields} for r in rows],
                       meta={"trade_date": day} if rows else {})


def main():
    with TestClient(gw.create_app()) as c:
        upstream = c.app.state.upstream
        upstream.clock = lambda: datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc)   # 北京 22:00，可见日 12-09
        type(upstream)._fetch = fake_fetch
        r = c.get(f"/daily/{DAY}")
        body = r.text
        check("1a /daily/2026-11-18 不用登录 200，text/html", r.status_code == 200 and r.headers["content-type"].startswith("text/html"),
              (r.status_code, r.headers.get("content-type")))
        check("1b noindex：响应头 X-Robots-Tag 和页面 meta 都有", r.headers.get("x-robots-tag") == "noindex"
              and '<meta name="robots" content="noindex">' in body, r.headers)
        must = [
            "2026-11-18 沪深京三市成交额 13,800 亿元。",
            "2026-11-18 沪深京三市上涨个股 1,318 家，下跌个股 4,133 家。",
            "2026-11-18 沪深京三市上涨占比 24.2%。",
            "2026-11-18 沪深京三市上涨个股成交额占全市场成交额的 48.2%。",
            "2026-11-18 沪深两市涨停 40 只，跌停 42 只，炸板 24 只。",
            "2026-11-18 沪深两市封板率 62.5%。",
            "2026-11-18 上证指数收盘 3,939.81 点，涨跌幅 -0.81%。",
            "2026-11-18 科创50收盘 1,339.56 点，涨跌幅 0.00%。",
        ]
        check("1c 整句逐字在原文里（数和总览、博客一致：13,800 亿、24.2%、48.2%、涨停 40、封板率 62.5%）",
              all(s in body for s in must), [s for s in must if s not in body])
        check("1d 每一节都写口径：涨跌家数和成交额写「沪深京全部 A 股，含 ST」，涨跌停写「沪深 A 股，不含 ST、*ST 和北交所」，写明两种范围不同",
              body.count("沪深京全部 A 股，含 ST") == 3 and "沪深 A 股，不含 ST、*ST 和北交所（和上面的涨跌家数范围不同）" in body
              and "上涨家数 ÷（上涨家数 + 下跌家数），平盘不计入" in body and "涨停只数 ÷（涨停只数 + 炸板只数）" in body)
        check("1e 页尾免责句", daily.DISCLAIMER in body and "不构成投资建议" in body)
        check("1f 没有平盘、没有「两市成交额」、没有脚本、没有判断性词语",
              "平盘家数" not in body and "两市成交额" not in body and "<script" not in body
              and not re.search(r"偏暖|偏冷|看多|看空|建议买|建议卖|利好|利空|情绪", body))
        check("1g 只列 6 个主要指数（和总览、小程序一组），不多列", body.count("收盘 ") == 6 and "中证500" not in body)
        reqs = [x for x in CALLS if x[2] == DAY]
        check("1h 只向 4 个视图要数，都按所选日期，账号上下文是 public（miniprogram 账号，ZS-147）",
              {(s, v) for s, v, *_ in reqs} == set(daily.FIELDS) and all(d == DAY and role == "public" for _, _, d, _, role in reqs), reqs)
        asked = {f for *_, fs, _ in reqs for f in fs}
        check("1i 请求里没有 tier_counts、stocks 这类带个股名单的字段",
              not ({"tier_counts", "stocks", "limit_down_tiers"} & asked), sorted(asked))

        r = c.get("/daily/2026-11-17")
        check("2a 缺数的一项写「暂缺」，不写 0：上涨股成交占比、涨停、封板率",
              r.status_code == 200 and "上涨个股成交额占比暂缺" in r.text and "涨停、跌停、炸板只数暂缺" in r.text
              and "封板率暂缺" in r.text and "上涨占比 40.0%" in r.text and not re.search(r"[ 的]0(\.0)?%", r.text),
              re.findall(r"<li>([^<]*)</li>", r.text))
        outs = {d: c.get(f"/daily/{d}").status_code for d in
                ("2026-11-22", "2026-12-10", "2026-08-01", "2026-02-30")}
        check("2b 非交易日（没数据）、晚于 21:30 可见日、早于约 60 个交易日、不存在的日期都是 404",
              set(outs.values()) == {404}, outs)
        n = len(CALLS)
        c.get("/daily/2026-12-10"); c.get("/daily/2026-08-01")
        check("2c 窗口外的日期不向上游要数（晚于可见日不会被改成取最新）", len(CALLS) == n, CALLS[n:])
        check("2d 带参数 400；/daily 本身没有这个页面", c.get(f"/daily/{DAY}?trade_date=2026-11-17").status_code == 400
              and c.get("/daily").status_code == 404)
        n = len(CALLS)
        r2 = c.get(f"/daily/{DAY}")
        check("2e 同一天第二次直接用缓存，内容不变", len(CALLS) == n and r2.text == body)
        codes = [c.get(f"/daily/{DAY}").status_code for _ in range(gw.PUBLIC_PER_IP_MIN)]
        check("2f 和小程序公开接口同一个限流（每个 IP 每分钟 60 次），超了 429", 429 in codes, codes[-3:])

    os.environ["INSIGHT_MP_UPSTREAM_API_KEY"] = ""
    with TestClient(gw.create_app()) as c:
        check("2g 小程序账号没配 Key 时不可用（503），不借用会员等级的账号", c.get(f"/daily/{DAY}").status_code == 503)

    conf = (ROOT / "deploy/dk/nginx/dk.dreamotech.cn.conf").read_text(encoding="utf-8")
    m = re.search(r'location ~ "\^/daily/\\d\{4\}-\\d\{2\}-\\d\{2\}\$" \{(.*?)\n    \}', conf, re.S)
    check("3a nginx：只把日期格式的 /daily/YYYY-MM-DD 转给网关，带 noindex 和安全头",
          m and "proxy_pass http://127.0.0.1:8090;" in m.group(1) and 'X-Robots-Tag "noindex"' in m.group(1)
          and "Content-Security-Policy" in m.group(1) and 'proxy_set_header X-Forwarded-For $remote_addr;' in m.group(1))
    site = (ROOT / "web/seo/site.mjs").read_text(encoding="utf-8")
    check("3b 不进 sitemap、不放入口：站点源和前端都没有 /daily 链接",
          "/daily" not in site and not any("/daily" in p.read_text(encoding="utf-8") for p in (ROOT / "web/src").rglob("*.ts*")))

    # 取整和总览逐字一致：用 node 跑总览里的同一组写法（toLocaleString、Intl 百分比、toFixed），和这里的输出逐个比
    import json, shutil, subprocess
    vals = [1339.555, 1.005, 2.675, 13800.5, 13801.5, 0.24175, 0.6255, 0.481621, -0.815, 0.0, 0.125, 4568.185, 0.999999]
    if shutil.which("node"):
        js = ("const v=" + json.dumps(vals) + ";console.log(JSON.stringify(v.map(x=>["
              "x.toLocaleString('zh-CN',{maximumFractionDigits:0}),"
              "x.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}),"
              "new Intl.NumberFormat('zh-CN',{style:'percent',minimumFractionDigits:1,maximumFractionDigits:1}).format(x),"
              "(x*100).toFixed(1)+'%',"
              "(x>0?'+':'')+Number(x).toFixed(2)+'%'])))")
        want = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True).stdout)
        got = [[daily.int_text(x), daily.fixed2(x), daily.pct_intl(x), daily.pct_fixed(x), daily.signed_pct2(x)] for x in vals]
        # 两个百分比写法只用在 0–1 的占比上；超过 1 的值只比其余三列
        mask = lambda rows: [[c if (i not in (2, 3) or abs(x) <= 1) else None for i, c in enumerate(r)] for x, r in zip(vals, rows)]
        got, want = mask(got), mask(want)
        check("4a 取整和总览逐字一致（node 跑总览同一组写法：toLocaleString、Intl 百分比、toFixed，含 1.005、0.6255 这类临界值）",
              got == want, [(v, g, w) for v, g, w in zip(vals, got, want) if g != w])
    else:
        check("4a 取整和总览逐字一致（本机没有 node，跳过）", False, "需要 node")


main()
print("| 检查项 | 结果 |\n|---|---|")
for name, ok, detail in RESULTS:
    print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
passed = sum(1 for _, ok, _ in RESULTS if ok)
print(f"\n{passed}/{len(RESULTS)} 通过")
sys.exit(0 if passed == len(RESULTS) else 1)
