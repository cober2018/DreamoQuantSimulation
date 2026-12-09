"""ZS-156 股票池缺源时家数给「—」不给 0；cn_index 只给小程序显示的 5 个指数。

线上 12-02：中台跌停池缺了（missing_sources 里有 limit_down_pool），limit_down_count 却是 0，网页和小程序都显示「跌停 0 家」。
中台把「池子是空的」记成缺源，「真为 0」和「没数据」分不开，所以网关在缺源时把对应家数给 None：
board_tier_pools → 涨停，broken_board_pool → 炸板，limit_down_pool → 跌停；由它们算出的比率也给 None。
三条取数路径都管：网页 public-*（public_modules）、网页 review-*（modules）、小程序（mp_pages）。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-03_verify_zs156_missing_counts.py
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("s147", ROOT / "scripts/sandbox/2026-12-02_verify_zs147_mp_account.py")
s147 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s147)
RESULTS = []
LATEST = "2026-09-09"


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:300]))


def verify_helper():
    from insight_api.projection import null_missing_counts
    from insight_api.public_modules import _board_counts
    row = {"tier_counts": [{"tier": "首板", "count": 40}, {"tier": "2板", "count": 8}], "broken_board_count": 20, "limit_down_count": 0}
    base = _board_counts(row)
    out = null_missing_counts(base, ["high_recognition_pool", "limit_down_pool"])
    check("缺 limit_down_pool：跌停给 None，涨停 48、炸板 20 不动", out["limit_down_count"] is None and out["limit_up_count"] == 48
          and out["broken_board_count"] == 20, out)
    check("缺 limit_down_pool：涨跌停比给 None（分母没数据）", out["limit_up_down_ratio"]["value"] is None
          and out["limit_up_down_ratio"]["denominator"] is None)
    check("缺 limit_down_pool：炸板率照常算（20/68）", out["broken_board_rate"]["value"] == base["broken_board_rate"]["value"]
          and base["broken_board_rate"]["value"] is not None)
    out = null_missing_counts(base, ["broken_board_pool"])
    check("缺 broken_board_pool：炸板、炸板率给 None", out["broken_board_count"] is None and out["broken_board_rate"]["value"] is None)
    out = null_missing_counts(base, ["board_tier_pools"])
    check("缺 board_tier_pools：涨停、炸板率、涨跌停比都给 None", out["limit_up_count"] is None
          and out["broken_board_rate"]["value"] is None and out["limit_up_down_ratio"]["value"] is None)
    check("没缺源、只缺无关的池（high_recognition_pool、momentum）：原样返回，真 0 照旧是 0",
          null_missing_counts(base, ["high_recognition_pool", "momentum_10d"]) is base and base["limit_down_count"] == 0)
    check("缺源列表为空或 None、计数为 None：不出错", null_missing_counts(base, None) is base and null_missing_counts(None, ["limit_down_pool"]) is None)
    check("小程序三个数的扁平结构也能用", null_missing_counts({"limit_up_count": 5, "broken_board_count": 2, "limit_down_count": 0},
                                                      ["limit_down_pool"]) == {"limit_up_count": 5, "broken_board_count": 2, "limit_down_count": None})


def fixture(missing_latest):
    fx = s147.mp_fixture_dir()
    p = json.loads((fx / "public-limit-pool-structure.json").read_text())
    for k, v in p.items():
        if k.startswith(f"current|{LATEST}|"):
            v["context"]["missing_sources"] = missing_latest
    (fx / "public-limit-pool-structure.json").write_text(json.dumps(p, ensure_ascii=False))
    ip = json.loads((fx / "public-market-index-position.json").read_text())
    for v in ip.values():
        extra = [{**v["rows"][0], "index_code": c, "index_name": n} for c, n in (("000016.SH", "上证50"), ("000905.SH", "中证500"))]
        v["rows"] = v["rows"] + extra
    (fx / "public-market-index-position.json").write_text(json.dumps(ip, ensure_ascii=False))
    return fx


def run(missing_latest):
    from fastapi.testclient import TestClient
    app = s147.make_app(INSIGHT_FIXTURE_DIR=str(fixture(missing_latest)), INSIGHT_UPSTREAM_API_KEY_FREE=s147.FREE_KEY,
                        INSIGHT_MP_UPSTREAM_API_KEY=s147.MP_KEY, INSIGHT_PUBLIC_PAGES="overview,participation,industries,themes,history,calendar")
    out = {}
    with TestClient(app, base_url="http://testserver") as tc:
        s147.install_platform(app, s147.grants())
        adm, _ = s147.admin_and_free(tc)
        # 照线上：策略 v1 只有路由（全部 insight-free），权限走旧「角色」表
        assert s147.submit(adm, {"routes": {"free": "insight-free", "vip": "insight-free", "svip": "insight-free",
                                            "admin": "insight-free"}}).status_code == 200
        # 照线上：旧「角色」表给 public 勾四页（ZS-153 的做法）
        r = adm.put("/api/v1/admin/roles/public", json={"label": "小程序公开", "permissions": {
            "page.overview": 1, "page.industries": 1, "page.themes": 1, "page.calendar": 1, "data.history_days": 1, "max_sessions": 1}})
        assert r.status_code == 200, r.text
        out["web"] = adm.get(f"/api/v1/themes?trade_date={LATEST}").json()
        out["web_0908"] = adm.get("/api/v1/themes?trade_date=2026-09-08").json()
        app.state.gate.limiter._hits.clear()
        out["mp"] = tc.get("/api/v1/public/themes").json()
        out["cn"] = tc.get("/api/v1/public/mp/cn_index").json()
        out["fx"] = tc.get("/api/v1/public/mp/commodity_fx").json()
    return out


def verify_paths():
    a = run(["high_recognition_pool", "limit_down_pool"])
    st = a["web"]["data"]["structure"]
    check("网页题材页（public-*）：缺跌停池 → 跌停 None（页面显示「—」），涨停、炸板照常",
          st["limit_down_count"] is None and isinstance(st["limit_up_count"], int) and isinstance(st["broken_board_count"], int), st)
    check("网页：来源信息里照旧写着缺 limit_down_pool（不隐瞒）",
          any("limit_down_pool" in s.get("missing_sources", []) for s in a["web"]["sources"]), a["web"]["sources"])
    check("网页：09-08 的夹具本来就缺跌停池，同样给 None", a["web_0908"]["data"]["structure"]["limit_down_count"] is None,
          a["web_0908"]["data"]["structure"]["limit_down_count"])
    mp = a["mp"]["data"]["structure"]
    check("小程序：缺跌停池 → 跌停 None，涨停、炸板照常", mp["limit_down_count"] is None and isinstance(mp["limit_up_count"], int)
          and isinstance(mp["broken_board_count"], int), mp)
    b = run(["broken_board_pool", "board_tier_pools"])
    check("缺炸板池、梯队池：网页的炸板、涨停都给 None", b["web"]["data"]["structure"]["broken_board_count"] is None
          and b["web"]["data"]["structure"]["limit_up_count"] is None, b["web"]["data"]["structure"])
    check("缺炸板池、梯队池：小程序同样给 None", b["mp"]["data"]["structure"]["broken_board_count"] is None
          and b["mp"]["data"]["structure"]["limit_up_count"] is None, b["mp"]["data"]["structure"])
    c = run(["high_recognition_pool"])
    check("不缺这三个池：网页、小程序的三个家数都是数字（真 0 照旧显示 0）",
          all(isinstance(c[k]["data"]["structure"][f], int) for k in ("web", "mp")
              for f in ("limit_up_count", "broken_board_count", "limit_down_count")),
          (c["web"]["data"]["structure"], c["mp"]["data"]["structure"]))
    verify_rounding(a)
    codes = [r["code"] for r in a["cn"]["rows"]]
    check("cn_index：上游多给的上证 50、中证 500 被丢掉，只给小程序显示的 5 个", sorted(codes) == sorted(
        ["000001.SH", "399001.SZ", "399006.SZ", "000688.SH", "000300.SH"]), codes)


def verify_rounding(a):
    rows = a["fx"]["rows"]
    pct = {r["code"]: r.get("change_pct") for r in rows}
    computed = {c: v for c, v in pct.items() if c in ("USDCNY", "SGE_GOLD")}
    check("commodity_fx：网关现算的涨跌幅（汇率、上海金）保留两位小数，和中台给的口径一致",
          computed and all(v is None or round(v, 2) == v for v in computed.values()), pct)
    from insight_api.mp_datasets import _change
    check("现算涨跌幅：6.7079/6.7069 → 0.01；770.32/784.19 → -1.77；上期 0 或空 → None",
          _change(6.7079, 6.7069) == 0.01 and _change(770.32, 784.19) == -1.77 and _change(1, 0) is None and _change(1, None) is None,
          (_change(6.7079, 6.7069), _change(770.32, 784.19)))


def verify_legacy_and_ui():
    from insight_api.modules import _board_counts as legacy
    from insight_api.projection import missing_list, null_missing_counts
    summary = {"board_tier_counts": {"首板": 30, "2板": 5}, "broken_board_count": 12, "limit_down_count": 0}
    out = null_missing_counts(legacy(summary), missing_list(json.dumps(["limit_down_pool"])))
    check("网页 review-* 旧路径：同样处理（missing_sources_json 里有 limit_down_pool → 跌停 None）",
          out["limit_down_count"] is None and out["limit_up_count"] == 35)
    src = (ROOT / "backend/insight_api/modules.py").read_text(encoding="utf-8")
    check("旧路径的当日家数确实经过 null_missing_counts", "null_missing_counts(_board_counts(summary), missing_list(prow.get(\"missing_sources_json\"))" in src)
    vue = (ROOT / "miniprogram/src/pages/global/index.vue").read_text(encoding="utf-8")   # 改版（12-03）后在全球页的 A 股抽屉里
    check("小程序 A 股抽屉：三个家数缺数据时显示「—」，不再藏起来",
          all(f"dash(st.{k})" in vue for k in ("limit_up_count", "limit_down_count", "broken_board_count"))
          and "v-if=\"st.limit_down_count != null\"" not in vue and "const dash = (v) => (v == null ? '—' : v)" in vue)
    tile = (ROOT / "web/src/components/charts/TrendTile.tsx").read_text(encoding="utf-8")
    # ZS-166 起：没有回看时值为 null 仍显示「—」；回看到某一天且那天缺数时写「暂缺」（gap 只在 at != null 时成立）
    check("网页题材页的数字卡片：值为 null 时显示「—」（原有行为）",
          "shownValue == null ? '—'" in tile and "const gap = at != null && shownText == null && shownValue == null" in tile)


def main():
    verify_helper()
    verify_paths()
    verify_legacy_and_ui()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
