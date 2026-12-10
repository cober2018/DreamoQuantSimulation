#!/usr/bin/env python3
"""dk_site_check 的本机自测：全部用假的响应，不访问网络。运行：python3 test_dk_site_check.py"""
import json
import socket
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import dk_site_check as m  # noqa: E402

HOME = '<!doctype html><html><head><title>知数星耀量化平台</title></head></html>'


def at(s):
    """上海时间字符串 → 带时区的 datetime。"""
    return datetime.fromisoformat(s).replace(tzinfo=m.SHANGHAI)


class Site:
    """假站点：默认一切正常，可按路径改返回。"""

    def __init__(self, now):
        self.now = now
        self.over = {}
        self.cert = 60.0
        self.latest = None  # None 表示按 now 给「应有的」最新日期

    def get(self, url):
        path = url.replace(m.BASE, "")
        if path in self.over:
            v = self.over[path]
            if isinstance(v, Exception):
                raise v
            return v
        if path == "/":
            return 200, HOME
        if path == "/api/v1/health":
            return 200, json.dumps({"status": "ok", "data_mode": "live", "route_rule": {"active_version": 1, "ok": True}})
        if path == "/api/v1/meta/visible-date":
            return 200, json.dumps({"max_date": m._cap(self.now).isoformat(), "cutoff": "21:30"})
        if url == "https://fresh.test/date":
            return 200, json.dumps({"latest_trade_date": self.latest})
        return 404, "{}"


class Run:
    def __init__(self, fresh=False, holidays=()):
        self.state, self.sent = {}, []
        self.fresh, self.holidays = fresh, set(holidays)
        self.notify_ok = True

    def __call__(self, site):
        def notify(t):
            if self.notify_ok:
                self.sent.append(t)
            return self.notify_ok
        opts = {"cert_days": lambda now: site.cert, "holidays": self.holidays,
                "freshness_url": "https://fresh.test/date" if self.fresh else None}
        self.state, res = m.run_once(site.now, self.state, site.get, notify, opts)
        return {n: (s, w) for n, s, w in res}


class T(unittest.TestCase):
    def test_all_ok(self):
        r = Run()(Site(at("2026-11-27T10:00")))
        self.assertEqual([s for s, _ in r.values()], ["OK", "OK", "OK", "OK", "SKIP"])

    def test_http_500(self):
        s = Site(at("2026-11-27T10:00")); s.over["/api/v1/health"] = (500, "boom")
        self.assertEqual(Run()(s)["健康检查接口"], ("FAIL", "HTTP 500"))

    def test_timeout(self):
        s = Site(at("2026-11-27T10:00")); s.over["/"] = socket.timeout("timed out")
        st, why = Run()(s)["首页"]
        self.assertEqual(st, "FAIL"); self.assertIn("timed out", why)

    def test_wrong_page(self):
        s = Site(at("2026-11-27T10:00")); s.over["/"] = (200, "<title>Welcome to nginx!</title>")
        self.assertEqual(Run()(s)["首页"][0], "FAIL")

    def test_health_fields(self):
        s = Site(at("2026-11-27T10:00"))
        s.over["/api/v1/health"] = (200, json.dumps({"status": "ok", "route_rule": {"ok": False}}))
        self.assertEqual(Run()(s)["健康检查接口"][0], "FAIL")
        s.over["/api/v1/health"] = (200, "<html>not json")
        self.assertEqual(Run()(s)["健康检查接口"], ("FAIL", "返回的不是 JSON"))

    def test_visible_date(self):
        s = Site(at("2026-11-27T10:00"))
        s.over["/api/v1/meta/visible-date"] = (200, json.dumps({"max_date": "2026/11/26"}))
        self.assertIn("格式不对", Run()(s)["可见日期接口"][1])
        s.over["/api/v1/meta/visible-date"] = (200, json.dumps({"max_date": "2026-11-27"}))  # 21:30 前给了当天
        self.assertEqual(Run()(s)["可见日期接口"][0], "FAIL")
        s = Site(at("2026-11-27T21:32"))   # 刚过 21:30：给昨天也算对（时钟误差）
        s.over["/api/v1/meta/visible-date"] = (200, json.dumps({"max_date": "2026-11-26"}))
        self.assertEqual(Run()(s)["可见日期接口"][0], "OK")

    def test_cert_expiring(self):
        s = Site(at("2026-11-27T10:00")); s.cert = 13.5
        st, why = Run()(s)["HTTPS 证书"]
        self.assertEqual(st, "FAIL"); self.assertIn("13.5", why)
        s.cert = 14.2
        self.assertEqual(Run()(s)["HTTPS 证书"][0], "OK")

    def test_fresh(self):
        run = Run(fresh=True)
        s = Site(at("2026-11-27T22:10"))  # 周五交易日 22:00 后
        s.latest = "2026-11-27"; self.assertEqual(run(s)["数据按时更新"][0], "OK")
        s.latest = "2026-11-26"; self.assertIn("应为 2026-11-27", run(s)["数据按时更新"][1])
        s = Site(at("2026-11-27T21:50")); s.latest = "2026-11-26"   # 22:00 前，上一交易日即可
        self.assertEqual(run(s)["数据按时更新"][0], "OK")
        s = Site(at("2026-11-30T09:00")); s.latest = "2026-11-27"   # 周一早上，上一交易日是周五
        self.assertEqual(run(s)["数据按时更新"][0], "OK")
        s = Site(at("2026-11-29T23:00")); s.latest = "2026-11-27"   # 周日晚上不要求当天
        self.assertEqual(run(s)["数据按时更新"][0], "OK")
        hol = Run(fresh=True, holidays=[date(2027, 1, 1)])           # 元旦休市
        s = Site(at("2027-01-01T23:00")); s.latest = "2026-12-31"
        self.assertEqual(hol(s)["数据按时更新"][0], "OK")
        s.latest = "2026-12-30"
        self.assertEqual(hol(s)["数据按时更新"][0], "FAIL")

    def test_two_fails_then_one_alert_then_recover(self):
        run = Run()
        bad = Site(at("2026-11-27T10:00")); bad.over["/"] = (502, "bad gateway")
        run(bad); self.assertEqual(run.sent, [])                    # 第 1 次失败：不通知
        run(bad); self.assertEqual(len(run.sent), 1)               # 第 2 次：通知故障
        self.assertIn("【知数星耀故障】", run.sent[0]); self.assertIn("首页：HTTP 502", run.sent[0])
        run(bad); run(bad); self.assertEqual(len(run.sent), 1)     # 持续故障：不重复通知
        run(Site(at("2026-11-27T10:20")))
        self.assertEqual(len(run.sent), 2); self.assertIn("【知数星耀恢复】", run.sent[1])
        run(Site(at("2026-11-27T10:25"))); self.assertEqual(len(run.sent), 2)  # 恢复后不再发

    def test_blip_not_alerted(self):
        run = Run()
        bad = Site(at("2026-11-27T10:00")); bad.over["/"] = (500, "")
        run(bad); run(Site(at("2026-11-27T10:05"))); run(bad)
        self.assertEqual(run.sent, [])                               # 失败-成功-失败：计数清零，不通知

    def test_notify_failure_retries(self):
        run = Run(); run.notify_ok = False
        bad = Site(at("2026-11-27T10:00")); bad.over["/"] = (500, "")
        run(bad); run(bad); self.assertFalse(run.state["home"]["down"])  # 没发出去，不标记
        run.notify_ok = True
        run(bad); self.assertEqual(len(run.sent), 1); self.assertTrue(run.state["home"]["down"])

    def test_skip_keeps_state(self):
        run = Run()
        run(Site(at("2026-11-27T10:00")))
        self.assertEqual(run.state["fresh"], {"fails": 0, "down": False})

    def test_main_writes_state(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            orig = (m.http_get, m.cert_days_left)
            site = Site(datetime.now(m.SHANGHAI))
            m.http_get, m.cert_days_left = site.get, (lambda now: 90)
            try:
                code = m.main(["--state", str(p), "--holidays", str(Path(d) / "none.txt")])
            finally:
                m.http_get, m.cert_days_left = orig
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(p.read_text())["home"]["fails"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
