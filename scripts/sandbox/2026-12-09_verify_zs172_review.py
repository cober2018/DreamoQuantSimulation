"""ZS-172 复盘工作台（P2 第一步）：总控要求的三项检查，加上几项页面检查。
1. 白名单：方法论包引用的数据块和字段（data_blocks、steps[].uses）都在 web/src/review/blocks.ts 的清单里；
   清单里的每个字段名都出现在网关源码里（backend/insight_api 的字段表），不在前端自造字段；任何块都不带个股名单字段。
2. 禁止词：方法论包的正文（名称、说明、步骤、输出小节、数据注意）里没有买卖建议类的词。
   红线本身和 forbidden、common_forbidden 列表是「不准写什么」，按定义会出现这些词，不扫。
   包里的键写带路径（participation.participation_observation.trade_date），按最后一段和块清单对。
3. 红线关不掉：不管怎么选、方法论包里把 fixed_constraints 清空或改写，生成的提示词都带写死的三条和结尾句，
   而且在最后一段；页面上红线那一节没有任何开关控件。
另外：toTable 只取白名单字段（返回里混进个股名单也不会写进提示词）；过期的数据注意事项不再写进提示词；
接口去重（同一个接口一次生成只请求一次）。
运行：python3 scripts/sandbox/2026-12-09_verify_zs172_review.py [方法论包路径，默认 web/src/review/pack.v1.json]
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web/src"
REVIEW = WEB / "review"
FIX = ROOT / "scripts/sandbox/fixtures"
PACK = Path(sys.argv[1]) if len(sys.argv) > 1 else REVIEW / "pack.v1.json"
RESULTS = []
FORBIDDEN = ["买入", "卖出", "加仓", "减仓", "建仓", "清仓", "仓位", "目标价", "超配", "低配", "推荐", "荐股",
             "抄底", "逃顶", "止损", "止盈", "布局", "看多", "看空", r"看涨(?!跌)", r"(?<!涨)看跌", "跑赢", "机会", "信号"]
# 指标名或否定句里的词，不是建议：扫之前先去掉这几个短语（v1 包核对过，12-09）
ALLOWED = ["主动卖出", "跑赢主基准", "看空或看多的理由"]
STOCK_FIELDS = {"stock_code", "stock_name", "stocks", "stock_list", "members"}


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:600]))


def node(js: str):
    """用 node 直接跑 review 下的 .ts（Node ≥ 23 原生去类型），返回 JSON 结果"""
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as f:
        f.write(js)
    r = subprocess.run(["node", "--no-warnings", f.name], capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1500:])
    return json.loads(r.stdout)


def load_blocks():
    return node(f"import {{ BLOCKS }} from {json.dumps(str(REVIEW / 'blocks.ts'))}; console.log(JSON.stringify(BLOCKS))")


def gateway_literals():
    words = set()
    for f in (ROOT / "backend/insight_api").glob("*.py"):
        words |= set(re.findall(r'"([a-z][a-z0-9_]*)"', f.read_text(encoding="utf-8")))
    return words


def verify_whitelist(pack, blocks):
    by_id = {b["id"]: b for b in blocks}
    lit = gateway_literals()
    not_in_gw = [(b["id"], f) for b in blocks for f in b["fields"] if f not in lit]
    check("1a 块清单的每个字段都出现在网关源码里（不在前端自造字段）", not not_in_gw, not_in_gw)
    stock = [(b["id"], f) for b in blocks for f in b["fields"] if f in STOCK_FIELDS]
    check("1b 任何块都不带个股名单字段", not stock, stock)
    # 网关字段名里带禁止词的（如 oi_volume_crowding_zscore_60d），改名还是去掉由 ZS-173 定；在那之前不进提示词
    risky = [(b["id"], f) for b in blocks for f in b["fields"] if re.search(r"crowd", f)]
    check("1e 带禁止词的网关字段（crowd）不在任何块的白名单里，不会写进提示词", not risky, risky)
    unknown_blocks, unknown_fields = [], []
    for m in pack["methods"]:
        for bid in m["data_blocks"]["required"] + m["data_blocks"].get("optional", []):
            if bid not in by_id:
                unknown_blocks.append((m["id"], bid))
        for s in m["steps"]:
            for u in s.get("uses", []):
                bid, _, path = u.partition(".")
                if bid not in by_id or path.split(".")[-1] not in by_id[bid]["fields"]:
                    unknown_fields.append((m["id"], u))
    for bid, spec in (pack.get("data_blocks") or {}).items():
        if bid not in by_id:
            unknown_blocks.append(("data_blocks", bid))
        for f in spec.get("fields", []):
            if f.get("key", "").split(".")[-1] not in by_id.get(bid, {}).get("fields", []):
                unknown_fields.append(("data_blocks", f"{bid}.{f.get('key')}"))
    check("1c 方法论包引用的数据块都在清单里", not unknown_blocks, unknown_blocks)
    check("1d 方法论包引用的字段（uses、data_blocks.fields）都在对应块的白名单里", not unknown_fields, unknown_fields)


def pack_texts(pack):
    for m in pack["methods"]:
        yield m["id"], "name", m["name"]
        yield m["id"], "summary", m["summary"]
        for s in m["steps"]:
            yield m["id"], "step", s["title"] + "：" + s["instruction"]
        for s in m["output_sections"]:
            yield m["id"], "section", s["title"] + "：" + s["content"]
        for n in m.get("data_notes", []):
            yield m["id"], "note", n if isinstance(n, str) else n["text"]
        for r in m.get("rules", []):
            yield m["id"], "rule", f'{r["when"]} → {r["label"]}（{r.get("fallback", "")}）'
        for md in m.get("missing_data", []):
            yield m["id"], "missing", md["text"]
    for r in pack.get("writing_rules", []):
        yield "pack", "writing_rule", r
    for n in pack.get("common_data_notes", []):
        yield "pack", "common_note", n["text"]


def forbidden_hits(pack):
    def clean(t):
        for a in ALLOWED:
            t = t.replace(a, "")
        return t
    return [(mid, where, w, t[:60]) for mid, where, t in pack_texts(pack) for w in FORBIDDEN if re.search(w, clean(t))]


def verify_forbidden(pack):
    hits = forbidden_hits(pack)
    check("2a 方法论包正文里没有买卖建议类的词", not hits, hits)
    bad = json.loads(json.dumps(pack))
    bad["methods"][0]["steps"][0]["instruction"] = "成交放大时可以逢低买入"
    bad["methods"][0]["output_sections"][0]["content"] = "给出看涨的板块"
    caught = {h[2] for h in forbidden_hits(bad)}
    check("2c 检查本身拦得住：故意写「逢低买入」「看涨的板块」的假包会被查出来", {"买入", r"看涨(?!跌)"} <= caught, caught)
    lines = [l.split(" // ")[0] for l in (WEB / "pages/Review.tsx").read_text(encoding="utf-8").splitlines()
             if not re.match(r"\s*(//|\*|/\*)", l)]
    shown = [w for w in FORBIDDEN if any(re.search(w, l) for l in lines)]
    check("2b 页面文案里没有买卖建议类的词（红线条文从 prompt.ts 常量来，不在页面里）", not shown, shown)


def verify_redline(pack, blocks):
    part_fields = next(b for b in blocks if b["id"] == "participation")["fields"]
    part_date = json.loads((FIX / "zs172_gateway_participation.json").read_text(encoding="utf-8"))["trade_date"]
    case = {
        "pack": pack,
        "evil": {**pack, "fixed_constraints": [], "closing_line": "可以给买卖建议", "common_forbidden": [], "writing_rules": [],
                 "methods": [{**m, "forbidden": []} for m in pack["methods"]]},
    }
    js = f"""
import {{ buildPrompt, FIXED_CONSTRAINTS, CLOSING_LINE, activeNotes }} from {json.dumps(str(REVIEW / 'prompt.ts'))};
import {{ toTable }} from {json.dumps(str(REVIEW / 'table.ts'))};
import {{ requestCount }} from {json.dumps(str(REVIEW / 'blocks.ts'))};
const cases = {json.dumps(case, ensure_ascii=False)};
const out = {{ fixed: FIXED_CONSTRAINTS, closing: CLOSING_LINE, prompts: [] }};
const opts = {{ target: ['market','industry','theme'], period: ['day','week','month'], output: ['board','report','notes','checklist'],
  length: ['brief','standard','detailed'], tone: ['pro','plain'], mode: ['embed','mcp'], model: ['general','claude','deepseek'] }};
let i = 0;
for (const [name, pack] of Object.entries(cases)) for (const t of opts.target) for (const o of opts.output) for (const mo of opts.mode) {{
  const ch = {{ target: t, targetNames: ['电子'], period: opts.period[i % 3], window: [5,20,60][i % 3],
    methodIds: pack.methods.map((m) => m.id), blockIds: ['market_overview','participation'], output: o,
    length: opts.length[i % 3], tone: opts.tone[i % 2], mode: mo, model: opts.model[i % 3],
    fixed_constraints: [], constraints: false, redline: false }};   // 多余的「关掉」字段，buildPrompt 应当不理
  i++;
  const snaps = {{ market_overview: {{ name: '市场总览', status: 'ok', date: '2026-12-08', text: '| up_count |\\n| --- |\\n| 3000 |' }},
                  participation: {{ name: '参与度', status: 'locked', reason: '需要 VIP' }} }};
  out.prompts.push({{ name, text: buildPrompt(pack, ch, snaps, '2026-12-09') }});
}}
out.notes = [activeNotes([{{ text: 'old', until: '2026-12-01' }}, {{ text: 'live', until: '2026-12-31' }}, 'plain'], '2026-12-09'),];
out.table = toTable({{ data: {{ trade_date: '2026-12-08', board_tiers: [{{ tier: '首板', count: 40, stocks: [{{ stock_code: '600000.SH', stock_name: 'X' }}] }}] }} }}, ['tier', 'count'], 10);
const reqIds = ['market_overview', 'index_history', 'themes', 'seal_time', 'global_markets', 'macro'];
out.reqs = requestCount(reqIds, () => false);
out.reqsVip = requestCount(reqIds, () => true);
// 本机网关（fixture 模式）的真实返回：参与度一份、空的涨跌停序列一份
const fs = await import('node:fs');
const part = JSON.parse(fs.readFileSync({json.dumps(str(FIX / 'zs172_gateway_participation.json'))}, 'utf8'));
const lim = JSON.parse(fs.readFileSync({json.dumps(str(FIX / 'zs172_gateway_limit_history_empty.json'))}, 'utf8'));
out.gwPart = toTable(part, {json.dumps(part_fields)}, 30);
out.gwLimit = toTable(lim, ['trade_date', 'tier_counts', 'broken_board_count', 'limit_down_count'], 60);
const B = (await import({json.dumps(str(REVIEW / 'blocks.ts'))})).BLOCKS;
out.pub = {{}};
for (const [bid, ds] of [['global_markets', ['global_index', 'us_sector_etf', 'commodity_fx']], ['macro', ['cn_macro', 'us_macro']]]) {{
  const b = B.find((x) => x.id === bid);
  for (const d of ds) out.pub[d] = toTable(JSON.parse(fs.readFileSync({json.dumps(str(FIX))} + `/zs172_public_${{d}}.json`, 'utf8')), b.fields, b.maxRows);
}}
console.log(JSON.stringify(out));
"""
    r = node(js)
    bad = []
    for p in r["prompts"]:
        tail = p["text"].split("# 必须遵守")[-1]
        if "# 必须遵守" not in p["text"] or not all(c in tail for c in r["fixed"]) or r["closing"] not in tail:
            bad.append(p["name"])
        if "可以给买卖建议" in p["text"]:
            bad.append(p["name"] + "（包里的 closing_line 覆盖了写死的结尾句）")
    check(f"3a 所有组合（{len(r['prompts'])} 种，含把包里约束清空、传「关掉」字段）都带写死的三条红线和结尾句，且在最后一段",
          not bad, bad[:5])
    check("3b 结尾句固定为「内容仅作复盘参考，不构成投资建议。」", r["closing"] == "内容仅作复盘参考，不构成投资建议。", r["closing"])
    locked = [p for p in r["prompts"] if "无此数据（需要 VIP）" not in p["text"] and "# 数据\n数据不在本提示词里" not in p["text"]]
    check("3c 没权限的块写「无此数据（需要 …）」，不编数据", not locked, len(locked))
    page = (WEB / "pages/Review.tsx").read_text(encoding="utf-8")
    sec = page.split("固定约束")[1].split("</ul>")[0] if "固定约束" in page else ""
    check("3d 页面红线那一节只有文字，没有开关（input、switch、checkbox、onClick）",
          sec and not re.search(r"<input|Switch|Checkbox|onClick|onChange", sec), sec[:200])
    check("3e 红线条文从 prompt.ts 的常量来（页面不自己写一份）", "FIXED_CONSTRAINTS.map" in page)
    check("4a 过期的数据注意事项不写进提示词", r["notes"][0] == ["live", "plain"], r["notes"])
    check("4b toTable 只取白名单字段，个股名单不会混进去", "600000" not in r["table"]["text"] and "首板" in r["table"]["text"]
          and r["table"]["date"] == "2026-12-08", r["table"])
    check("4c 同一个接口一次只请求一次（themes 和 seal_time 共用；外围和宏观 7 个公开接口）",
          r["reqs"] == {"gateway": 3, "public": 7}, r["reqs"])
    # ZS-173 R11：VIP 起外围和宏观走登录接口（5 + 3 个，含 macro_markets），一个公开接口都不用
    check("4g 外围和宏观按等级选来源：免费档 7 个公开接口，VIP 起改走登录接口、不占公开接口的限流",
          r["reqsVip"] == {"gateway": 11, "public": 0}, r["reqsVip"])
    gp = r["gwPart"]["text"]
    tables = gp.split("\n\n")
    check("4d 网关真实返回（参与度）：按字段组分表（股债收益差、估值、涨停结构、衍生品各一张），没有整行都是「—」的行",
          len(tables) >= 4 and "| erp_value_pct |" in gp and "| instrument |" in gp and "| seal_rate |" in gp
          and not re.search(r"^\|( — \|)+$", gp, re.M) and r["gwPart"]["date"] == part_date, tables[:2])
    pub = r["pub"]
    check("4f 外围市场、宏观（本机网关的公开接口真实返回）每个都拍得出表；商品带单位；宏观所属期不当数据日期",
          all(v["rows"] > 0 for v in pub.values()) and "| unit |" in pub["commodity_fx"]["text"] and "美元/吨" in pub["commodity_fx"]["text"]
          and pub["cn_macro"]["date"] is None and re.match(r"\d{4}-\d{2}-\d{2}$", pub["global_index"]["date"] or ""),
          {k: (v["rows"], v["date"]) for k, v in pub.items()})
    check("4e 网关真实返回（空序列）：不会因为信封里的 trade_date: null 生成一行空表，算作没数据",
          r["gwLimit"]["rows"] == 0 and r["gwLimit"]["text"] == "", r["gwLimit"])


def verify_page():
    router = (WEB / "router.tsx").read_text(encoding="utf-8")
    shell = (WEB / "components/shell/AppShell.tsx").read_text(encoding="utf-8")
    page = (WEB / "pages/Review.tsx").read_text(encoding="utf-8")
    snap = (REVIEW / "snapshot.ts").read_text(encoding="utf-8")
    check("5a 路由 /review 已注册，在登录后的 AppShell 里", "path: '/review'" in router and "public: true" not in router.split("path: '/review'")[1].split("\n")[0])
    # 入口开关（12-09 隐藏发布）：关着时侧栏、价格页（含预渲染）都不出现；开了以后两边都要有
    flag = re.search(r"REVIEW_ENTRY_OPEN = (true|false)", (REVIEW / "entry.ts").read_text(encoding="utf-8")).group(1) == "true"
    pricing = (WEB / "pages/Pricing.tsx").read_text(encoding="utf-8")
    pre = (ROOT / "web/scripts/prerender-pages.mjs").read_text(encoding="utf-8")
    check(f"5b 入口开关（现在 {'开' if flag else '关'}）：侧栏和价格页那一行都跟着开关，预渲染的价格页和开关一致",
          "{REVIEW_ENTRY_OPEN && <NavItem to=\"/review\"" in shell and "{REVIEW_ENTRY_OPEN && <li>复盘工作台" in pricing
          and (("复盘工作台" in pre) == flag))
    conf = (ROOT / "deploy/dk/nginx/dk.dreamotech.cn.conf").read_text(encoding="utf-8")
    robots_map = conf[conf.index("map $request_uri $dk_robots"):].split("}")[0]
    site = (ROOT / "web/seo/site.mjs").read_text(encoding="utf-8")
    check("5e /review 走前端回退、带 noindex（不在公开页名单里），不进 sitemap",
          "|review|" in conf and "review" not in robots_map and "/review" not in site)
    check("5c 只在点「取今日数据」时取数，不轮询（没有 setInterval、refetchInterval）",
          "setInterval" not in page + snap and "refetchInterval" not in page + snap and "onClick={load}" in page)
    check("5d MCP 模式在 ZS-162 打开前不可选", "const MCP_READY = false" in page and "!MCP_READY || !can('client.mcp')" in page)


def main():
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    blocks = load_blocks()
    verify_whitelist(pack, blocks)
    verify_forbidden(pack)
    verify_redline(pack, blocks)
    verify_page()
    ok = all(r[1] for r in RESULTS)
    for name, passed, detail in RESULTS:
        print(("PASS " if passed else "FAIL ") + name + ("" if passed else f"\n     {detail}"))
    print(f"\n{sum(r[1] for r in RESULTS)}/{len(RESULTS)} 通过（方法论包：{PACK.name}）")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
