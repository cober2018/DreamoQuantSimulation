"""ZS-164（用户 12-06 截图「数据缺失」）：参与度页「参与热度」的「成交额分位（60 日）」卡没有近 60 日走势线。
当日值有（observation.participation_pctile_60d），缺的是逐日序列：网关 participation_history 白名单没取中台 history 视图的
recent_position_pct（中台标注与 participation_pctile_60d 同源；ZS-117 2026-11-20 核对 insight-svip-v1 已授权）。
- 走网关真实的 supplement.load，假上游按 insight-svip-v1 授权字段把关：请求里有任何未授权字段就整条拒绝（和线上 403 一样）。
- 行取 12-04 中台只读工具实际返回的值（最后一行 88.33，页面当日值 88.3）。
- 前端这张卡把 recent_position_pct 作为 series 传给 TrendTile。
运行：<venv>/bin/python scripts/sandbox/2026-12-06_verify_zs164_pctile_series.py
"""
import asyncio
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)))


# ZS-117-中台字段样例.md「套餐 insight-svip-v1 当前可用的字段」participation history 一行
AUTHORIZED = {"date", "turnover", "relative_turnover", "turnover_deviation_pct", "recent_position_pct", "long_position_pct",
              "low_participation_days", "duration_is_lower_bound", "selling_pressure_pct", "pressure_change_pp",
              "pressure_trend_pp", "selling_share_reference_pct", "buy_sell_change_pp", "status",
              "turnover_display_value", "turnover_display_unit"}
# 12-04 中台 history 视图（sessions=60）最后 5 行原样
TAIL = [("2026-11-30", 100, 1.45), ("2026-12-01", 76.67, 1.19), ("2026-12-02", 68.33, 1.14),
        ("2026-12-03", 41.67, 1.02), ("2026-12-04", 88.33, 1.27)]


def gateway():
    sys.path.insert(0, str(ROOT / "backend"))
    spec = importlib.util.spec_from_file_location("zs135", ROOT / "scripts/sandbox/2026-11-26_verify_zs135.py")
    z = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(z)
    from insight_api import supplement as sup
    from insight_api.upstream import UpstreamError

    rows = [{"date": d, "recent_position_pct": p, "relative_turnover": r, "turnover": 20000.0, "trade_date": "2026-12-04"} for d, p, r in TAIL]
    key = ("public-market-participation", "history")

    class Strict(z.FakeSource):
        async def page(self, service_key, params, headers=None):
            if (service_key, params.get("view")) == key:
                asked = set(params.get("fields", "").split(","))
                if asked - AUTHORIZED:
                    raise UpstreamError(f"403 未授权字段 {sorted(asked - AUTHORIZED)}")
            return await super().page(service_key, params, headers)

    up = z.make_upstream({key: {"2026-12-04": rows}}, z.at("2026-12-06 10:00"))
    up._source = Strict(up._source.data)

    async def run():
        up.follow_latest("2026-12-04")
        return await sup.load(up, "participation_history", "2026-12-04")
    got = asyncio.run(run())
    fields = sup.SUPPLEMENT["participation_history"]["fields"]
    # 12-06 补充：网关把中台的 pressure_change_pp / pressure_trend_pp 换算成 observation 口径的两个字段对外（spec["derived"]），
    # 这两个中台字段本身不出网关。对外白名单 = fields 去掉这两个 + derived；其余中台字段照旧不外露
    out_fields = (set(fields) - {"pressure_change_pp", "pressure_trend_pp"}) | set(sup.SUPPLEMENT["participation_history"].get("derived", []))
    check("网关 participation_history 请求 recent_position_pct", "recent_position_pct" in fields, fields)
    check("请求的字段都在 insight-svip-v1 授权范围里（不会整条 403）", set(fields) <= AUTHORIZED, sorted(set(fields) - AUTHORIZED))
    out = got.get("rows") or []
    check("走网关拿到 5 行，每行带 recent_position_pct", len(out) == 5 and all("recent_position_pct" in r for r in out), (got.get("reason"), out[:1]))
    check("最后一行 12-04 = 88.33，和页面当日值 88.3 是同一个数", out and out[-1].get("date") == "2026-12-04" and out[-1].get("recent_position_pct") == 88.33, out[-1:] if out else None)
    check("1.27 倍那张卡的序列（relative_turnover）最后一行 12-04 = 1.27，和当日值一致", out and out[-1].get("relative_turnover") == 1.27)
    check("中台内部字段不外露（只回白名单字段，没有 trade_date 以外的东西）", all(set(r) <= out_fields for r in out), [sorted(r) for r in out[:1]])


def frontend():
    part = (ROOT / "web/src/pages/Participation.tsx").read_text(encoding="utf-8")
    line = next((l for l in part.splitlines() if 'label="成交额分位（60 日）"' in l), "")
    check("「成交额分位（60 日）」卡传了 series = recent_position_pct", "series={partHist.map((r) => r.recent_position_pct)}" in line, line.strip()[:160])
    check("三张卡用同一份近 60 日序列（partHist）", part.count("partHist.map((r) => r.") >= 3)


if __name__ == "__main__":
    gateway()
    frontend()
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, d in RESULTS:
        print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {d}"))
    print(f"\nZS-164: {len(RESULTS) - len(bad)}/{len(RESULTS)} passed")
    sys.exit(1 if bad else 0)
