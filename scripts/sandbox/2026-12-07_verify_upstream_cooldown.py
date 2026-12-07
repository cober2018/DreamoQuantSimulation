"""上游连续失败后的冷却（12-07 用户问要不要加）。

背景：中台自身出问题、或它的上游配额用尽时（12-07 问财日配额耗尽），网关这边每次访问页面都会重打一次中台，
等于放大故障。网关原来失败不重试（同一个键只打一次），但失败结果不写缓存，所以每个新请求都真打上游。

规则：同一个键连着失败到 3 次才开始冷却；冷却期内直接返回同样的错误，不再打上游；时长随连续次数延长
（60s 起，上限 300s）；取数成功即清掉；不同键互不影响；冷却到期自动恢复。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-07_verify_upstream_cooldown.py
"""
import asyncio
import sys
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from insight_api.upstream import UpstreamError      # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


class FakeLog:
    def write(self, *a):
        pass


class Failing:
    def __init__(self):
        self.calls = 0

    async def page(self, sk, params, headers=None):
        self.calls += 1
        raise UpstreamError("boom", 503)

    async def close(self):
        pass


class Succeeding(Failing):
    async def page(self, sk, params, headers=None):
        self.calls += 1
        return [{"trade_date": "2026-12-04"}], {}


class Router:
    def resolve(self, service_key, ctx):
        return "k", "a", None

    def active_version(self):
        return None


def make(src):
    from insight_api.upstream import Upstream
    up = Upstream.__new__(Upstream)
    up.data_mode = "live"
    up.clock = lambda: datetime.now(timezone.utc)
    up._resolved = OrderedDict()
    up._ttl = 60
    up._cache = OrderedDict()
    up._cache_bytes = 0
    up._cache_max_bytes = 10 ** 7
    up._inflight = {}
    up._fails = OrderedDict()
    up._now = lambda: time.monotonic()
    up._last_purge = 0.0
    up._router = Router()
    up._route_log = FakeLog()
    up._source = src
    return up


def verify():
    from insight_api.upstream import FAIL_COOLDOWN, FAIL_COOLDOWN_MAX, FAIL_STREAK_MIN, UpstreamError

    async def run():
        # 连续失败到阈值后开始冷却：6 次请求只打上游 3 次
        up = make(Failing())
        for _ in range(6):
            try:
                await up.fetch("svc", {"view": "v"})
            except UpstreamError:
                pass
        check("连着失败 6 次只打上游 3 次（前 3 次真打，之后走冷却）", up._source.calls == 3, up._source.calls)
        rec = list(up._fails.values())
        check("冷却记录了连续失败次数和到期时刻", len(rec) == 1 and rec[0][2] >= FAIL_STREAK_MIN, rec)
        left = rec[0][0] - up._now()
        check(f"冷却时长在 {FAIL_COOLDOWN:.0f}s 到 {FAIL_COOLDOWN_MAX:.0f}s 之间",
              FAIL_COOLDOWN - 1 <= left <= FAIL_COOLDOWN_MAX, left)

        # 冷却到期后自动恢复
        up2 = make(Failing())
        for _ in range(4):
            try:
                await up2.fetch("svc", {"view": "v"})
            except UpstreamError:
                pass
        before = up2._source.calls
        up2._now = lambda: time.monotonic() + FAIL_COOLDOWN_MAX + 60
        try:
            await up2.fetch("svc", {"view": "v"})
        except UpstreamError:
            pass
        check("冷却到期后重新打上游（不永久放弃）", up2._source.calls == before + 1, (before, up2._source.calls))

        # 取数成功即清掉冷却记录
        up3 = make(Succeeding())
        for _ in range(3):
            await up3.fetch("svc", {"view": "v"})
        check("取数成功后没有冷却记录", len(up3._fails) == 0, up3._fails)

        # 不同键互不影响
        up4 = make(Failing())
        for _ in range(4):
            try:
                await up4.fetch("svc", {"view": "v"})
            except UpstreamError:
                pass
        b = up4._source.calls
        try:
            await up4.fetch("svc", {"view": "w"})
        except UpstreamError:
            pass
        check("冷却只作用于同一个键：另一个键照常打上游", up4._source.calls - b == 1, (b, up4._source.calls))

        # 冷却期内返回的是同一个错误（页面显示一致，不换措辞）
        up5 = make(Failing())
        for _ in range(3):
            try:
                await up5.fetch("svc", {"view": "v"})
            except UpstreamError:
                pass
        err = None
        try:
            await up5.fetch("svc", {"view": "v"})
        except UpstreamError as e:
            err = e
        check("冷却期内直接返回同样的错误（不再打上游）", err is not None and getattr(err, "status", None) == 503, err)

    asyncio.run(run())
    src = (ROOT / "backend/insight_api/upstream.py").read_text(encoding="utf-8")
    check("冷却到期记录随缓存一起清理（_purge 含 _fails）", "for k in [k for k, e in self._fails.items() if e[0] <= now]" in src)
    check("路由日志把冷却记成 result=cooldown（可事后统计）", '"cooldown"' in src)


def main():
    verify()
    for n, ok, d in RESULTS:
        print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {d}"))
    bad = [r for r in RESULTS if not r[1]]
    print(f"\n上游失败冷却: {len(RESULTS) - len(bad)}/{len(RESULTS)} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
