"""ZS-144 开通前的缓存防护：按内存上限淘汰、定期清过期、同一个键并发没命中只取一次（失败一起报同样的错）、
空结果短缓存、_resolved 也有上限。假上游 + 可控时钟，不连中台。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_verify_zs144_cache.py
"""
import asyncio
import gc
import json
import os
import sys
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
RESULTS = []
OLD_DAY = "2025-06-02"          # 历史日：长缓存


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:300]))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Source:
    """每次调用记一笔；可设延迟、失败、空结果、每行大小。"""

    def __init__(self):
        self.calls = []
        self.delay = 0.0
        self.fail = None
        self.empty = False
        self.row_bytes = 200

    async def page(self, service_key, params, headers=None):
        self.calls.append((service_key, dict(params)))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise self.fail
        if self.empty:
            return [], {"trade_date": params.get("trade_date")}
        rows = [{"trade_date": params.get("trade_date"), "code": f"C{i}", "name": "x" * self.row_bytes, "v": i * 1.5}
                for i in range(10)]
        return rows, {"trade_date": params.get("trade_date")}

    async def close(self):
        return None


def make(max_mb=200):
    from insight_api.config import load_settings
    from insight_api.upstream import Upstream

    class Router:
        def resolve(self, service_key, ctx):
            return "k", "insight-svip", 1

        def active_version(self):
            return 1
    os.environ["INSIGHT_DATA_MODE"] = "fixture"
    os.environ["INSIGHT_CACHE_MAX_MB"] = str(max_mb)
    up = Upstream(load_settings(), Router())
    up._source = Source()
    up._now = Clock()
    return up


def run(coro):
    return asyncio.run(coro)


def verify_estimate():
    """估算的内存不低于实际（tracemalloc），也不高出太多。"""
    from insight_api.upstream import FetchResult, _scrub, cache_size
    worst = []
    for f in ("review-industry", "public-theme-limit-stats", "review-limit-list-detail", "public-market-participation"):
        raw = (ROOT / "backend/fixtures" / f"{f}.json").read_text()
        gc.collect(); tracemalloc.start()
        d = json.loads(raw)
        rows = d if isinstance(d, list) else [r for v in d.values() for r in (v.get("rows") or [])]
        res = FetchResult(rows=[_scrub(r) for r in rows], meta={"trade_date": "2026-12-01"})
        del d, rows; gc.collect()
        real = tracemalloc.get_traced_memory()[0]; tracemalloc.stop()
        worst.append((f, round(cache_size(res) / real, 2)))
    check("每条缓存的内存估算：不低于实际，也不超过实际的 1.5 倍（按夹具实测）", all(0.95 <= r <= 1.5 for _, r in worst), worst)


def verify_memory_cap():
    from insight_api import upstream as U
    up = make(max_mb=1)
    src = up._source
    src.row_bytes = 5000                         # 每条约 50 KB+，1 MB 放不下 30 条

    async def go():
        for i in range(30):
            await up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY, "n": str(i)})
        return up._cache_bytes
    used = run(go())
    check("内存上限：总量不超过设定（1 MB）", used <= 1024 * 1024 and len(up._cache) < 30, (used, len(up._cache)))
    n = len(src.calls)
    run(up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY, "n": "0"}))
    check("内存上限：最早的条目被淘汰，再取会向上游重新请求", len(src.calls) == n + 1)
    run(up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY, "n": "29"}))
    check("内存上限：最近用过的还在缓存里", len(src.calls) == n + 1)

    # 最近用过的不先被淘汰：先取 A，再塞新的，A 仍在
    up2 = make(max_mb=1)
    up2._source.row_bytes = 5000

    async def go2():
        await up2.fetch("public-x", {"view": "v", "trade_date": OLD_DAY, "n": "A"})
        for i in range(30):
            await up2.fetch("public-x", {"view": "v", "trade_date": OLD_DAY, "n": str(i)})
            await up2.fetch("public-x", {"view": "v", "trade_date": OLD_DAY, "n": "A"})   # 一直在用
    run(go2())
    a_calls = sum(1 for _, p in up2._source.calls if p.get("n") == "A")
    check("淘汰按「最久没用」：一直在用的那条不会被挤掉", a_calls == 1, a_calls)

    big = make(max_mb=200)
    check("默认上限 200 MB（INSIGHT_CACHE_MAX_MB）", big._cache_max_bytes == 200 * 1024 * 1024, big._cache_max_bytes)


def verify_purge():
    from insight_api import upstream as U
    up = make()

    async def go():
        for i in range(20):
            await up.fetch("public-x", {"view": "v", "n": str(i)})      # 最新日：短缓存
    run(go())
    before = len(up._cache)
    up._now.t += up._ttl + U.PURGE_EVERY + 1
    run(up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY, "n": "new"}))
    check("定期清掉过期条目（不等同一个键再被请求）", before >= 20 and len(up._cache) == 1 and up._cache_bytes > 0,
          (before, len(up._cache)))
    check("清过期后计数的字节数和实际条目一致", up._cache_bytes == sum(e[1] for e in up._cache.values()))


def verify_single_flight():
    from insight_api.upstream import UpstreamError
    up = make()
    up._source.delay = 0.2

    async def go():
        return await asyncio.gather(*[up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY}) for _ in range(20)])
    res = run(go())
    check("同一个键 20 个请求同时没命中：上游只收到 1 次", len(up._source.calls) == 1, len(up._source.calls))
    check("20 个请求拿到同一份结果", all(r.rows == res[0].rows for r in res) and len(res[0].rows) == 10)

    up = make()
    up._source.delay = 0.2
    up._source.fail = UpstreamError("public-x 返回 HTTP 503", 503)

    async def go_fail():
        return await asyncio.gather(*[up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY}) for _ in range(10)],
                                    return_exceptions=True)
    res = run(go_fail())
    check("那一次失败：10 个等待的请求都收到同样的错误，上游只被请求 1 次",
          len(up._source.calls) == 1 and all(isinstance(e, UpstreamError) and str(e) == "public-x 返回 HTTP 503" for e in res),
          (len(up._source.calls), [type(e).__name__ for e in res][:3]))
    up._source.fail = None
    up._source.delay = 0
    run(up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY}))
    check("失败不进缓存：之后的请求重新取一次，不会连续重试", len(up._source.calls) == 2 and not up._inflight, len(up._source.calls))

    # 第一个请求被取消（用户关了页面），其他等待的照样拿到结果
    up = make()
    up._source.delay = 0.2

    async def go_cancel():
        first = asyncio.ensure_future(up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY}))
        await asyncio.sleep(0.05)
        second = asyncio.ensure_future(up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY}))
        await asyncio.sleep(0.01)
        first.cancel()
        return await second
    r = run(go_cancel())
    check("第一个请求被取消：等待的请求照样拿到结果，上游仍只请求 1 次", len(r.rows) == 10 and len(up._source.calls) == 1)

    # 不同的键互不等待
    up = make()
    up._source.delay = 0.1

    async def go_diff():
        await asyncio.gather(*[up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY, "n": str(i)}) for i in range(5)])
    run(go_diff())
    check("不同的键各取各的", len(up._source.calls) == 5)


def verify_empty():
    from insight_api import upstream as U
    up = make()
    up._source.empty = True
    run(up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY}))
    run(up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY}))
    check("空结果缓存：短时间内再取不问上游", len(up._source.calls) == 1, len(up._source.calls))
    up._now.t += U.EMPTY_TTL + 1
    up._source.empty = False
    r = run(up.fetch("public-x", {"view": "v", "trade_date": OLD_DAY}))
    check("空结果过期后重新取，拿到新数据", len(up._source.calls) == 2 and len(r.rows) == 10)
    check("空结果缓存 1–5 分钟", 60 <= U.EMPTY_TTL <= 300, U.EMPTY_TTL)

    up = make()
    up._source.empty = True
    run(up.fetch("public-x", {"view": "v"}))           # 最新日（不带日期）
    left = [e[0] - up._now.t for e in up._cache.values()]
    check("最新日的空结果不超过最新日的缓存时间（INSIGHT_CACHE_TTL 仍是 60 秒）",
          up._ttl == 60 and left and max(left) <= up._ttl, (up._ttl, left[:3]))


def verify_resolved_cap():
    from insight_api import upstream as U
    up = make()
    for i in range(U.RESOLVED_MAX + 50):
        up._remember(f"k{i}", "2026-11-28")
    check("_resolved 有条数上限", len(up._resolved) == U.RESOLVED_MAX, len(up._resolved))
    up._now.t += up._ttl + U.PURGE_EVERY + 1
    up._purge()
    check("_resolved 过期的也会被清掉", len(up._resolved) == 0, len(up._resolved))


def main():
    verify_estimate()
    verify_memory_cap()
    verify_purge()
    verify_single_flight()
    verify_empty()
    verify_resolved_cap()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
