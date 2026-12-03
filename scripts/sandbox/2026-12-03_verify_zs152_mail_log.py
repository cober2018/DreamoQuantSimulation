"""ZS-152 发验证码邮件失败时记 warning：带用途和 SMTP 应答码，不带收件邮箱；接口照旧 502，验证码作废。
另：当天失败满 3 次发一次飞书告警（只带环境、次数、最近应答码），当天不重复；后台看今天成功和失败数；
飞书签名和中台一致；没配地址只记 warning；旧库加列迁移不丢数据。

用 monkeypatch 让 smtplib.SMTP_SSL 返回各种失败，不连任何真实邮件服务。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-03_verify_zs152_mail_log.py
"""
import base64
import hashlib
import hmac
import http.server
import json
import logging
import threading
import os
import secrets
import smtplib
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
RESULTS = []
TO = "victim.user+tag@example.com"


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:300]))


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def fake_ssl(behaviour):
    class S:
        def __init__(self, *a, **kw):
            if behaviour == "connect":
                raise ConnectionRefusedError(111, "Connection refused")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, u, p):
            if behaviour == "auth":
                raise smtplib.SMTPAuthenticationError(535, b"Authentication failure[0] for noreply@mail.example.cn")

        def send_message(self, msg):
            if behaviour == "rcpt":
                raise smtplib.SMTPRecipientsRefused({TO: (550, b"Mailbox not found " + TO.encode())})
            if behaviour == "data":
                raise smtplib.SMTPDataError(554, f"rejected for <{TO}>".encode())
    return S


def main():
    for k in [k for k in os.environ if k.startswith("INSIGHT_")]:
        del os.environ[k]
    tmp = tempfile.mkdtemp()
    db = f"{tmp}/t.sqlite3"
    os.environ.update({"INSIGHT_DATA_MODE": "fixture", "INSIGHT_ENV": "development", "INSIGHT_DB_PATH": db,
                       "INSIGHT_JWT_SECRET": secrets.token_urlsafe(48), "INSIGHT_EMAIL_VERIFY": "1",
                       "INSIGHT_SMTP_HOST": "smtp.invalid", "INSIGHT_SMTP_USER": "u", "INSIGHT_SMTP_PASSWORD": "p",
                       "INSIGHT_MAIL_FROM": "noreply@invalid"})
    from fastapi.testclient import TestClient
    from insight_api.main import create_app
    import insight_api.access.mailer as mailer
    cap = Capture()
    logging.getLogger("insight_api").addHandler(cap)
    from insight_api.ops_alert import FeishuAlert
    alerts, hooks = [], []
    real_call = FeishuAlert.__call__
    FeishuAlert.__call__ = lambda self, text: (alerts.append(text), hooks.append(self.url))   # 不起线程、不发网络
    # 记下网关建的 AccessService，用来读后台统计
    from insight_api.access.service import AccessService
    made, real_init = [], AccessService.__init__
    AccessService.__init__ = lambda self, *a, **kw: (real_init(self, *a, **kw), made.append(self))[0]
    app = create_app()
    AccessService.__init__ = real_init
    svc = made[0]
    tc = TestClient(app)
    hdr = {"Origin": "http://testserver"}

    for i, (beh, want) in enumerate((("auth", "SMTP 535"), ("data", "SMTP 554"), ("rcpt", "SMTPRecipientsRefused"),
                                     ("connect", "ConnectionRefusedError"))):
        mailer.smtplib.SMTP_SSL = fake_ssl(beh)
        cap.lines.clear()
        to = f"u{i}.{TO}"
        r = tc.post("/api/v1/auth/register/code", json={"email": to}, headers=hdr)
        line = next((l for l in cap.lines if "verification email failed" in l), "")
        check(f"{beh}：接口 502「验证码邮件发送失败，请稍后再试」", r.status_code == 502 and "验证码邮件发送失败" in r.text,
              (r.status_code, r.text[:80]))
        check(f"{beh}：记了一条 warning，带用途 register 和原因 {want}", "purpose=register" in line and want in line, cap.lines)
        check(f"{beh}：warning 里没有收件邮箱，也没有任何邮箱地址", "@" not in line and "victim" not in line, line)
        c = sqlite3.connect(db)
        check(f"{beh}：验证码作废（email_codes 没有这条）",
              c.execute("SELECT count(*) FROM email_codes WHERE email=?", (to.lower(),)).fetchone()[0] == 0)

    mailer.smtplib.SMTP_SSL = fake_ssl("ok")
    cap.lines.clear()
    r = tc.post("/api/v1/auth/register/code", json={"email": "ok." + TO}, headers=hdr)
    check("发信成功：200 sent=true，没有 warning", r.status_code == 200 and r.json().get("sent") is True
          and not [l for l in cap.lines if "verification email failed" in l], (r.status_code, cap.lines))

    # ---- 告警：上面 4 次失败里第 3 次（data，554）触发一次；第 4 次不再发
    check("当天失败满 3 次只告警一次（4 次失败 → 1 条）；网关默认装的是 FeishuAlert，没配地址", len(alerts) == 1 and hooks == [""], (alerts, hooks))
    a = alerts[0] if alerts else ""
    check("告警写了失败次数 3 和第 3 次的原因（收件人被拒，没有应答码时写异常类型）",
          "已失败 3 次" in a and "最近一次失败原因 SMTPRecipientsRefused（没有 SMTP 应答码）" in a, a)
    check("告警里没有任何邮箱地址", "@" not in "".join(alerts), alerts)
    c = sqlite3.connect(db)
    row = c.execute("SELECT sent, failed, alerted FROM email_send_daily").fetchone()
    check("计数：尝试 5 次、失败 4 次、已告警", tuple(row) == (5, 4, 1), row)

    # 后台看今天的成功、失败
    st = svc.email_stats()
    check("后台统计：成功 1、失败 4、已告警，不含邮箱", st["succeeded"] == 1 and st["failed"] == 4 and st["alerted"] is True
          and "@" not in json.dumps(st), st)
    r = tc.get("/api/v1/admin/email-stats")
    check("/admin/email-stats 未登录不给看", r.status_code in (401, 403), r.status_code)

    # 换一天（把今天这行改成旧日期）：重新计数，满 3 次再告警一次
    c.execute("UPDATE email_send_daily SET day='2000-01-01'"); c.commit()
    mailer.smtplib.SMTP_SSL = fake_ssl("connect")
    for i in range(3):
        tc.post("/api/v1/auth/register/code", json={"email": f"n{i}." + TO}, headers=hdr)
    check("新的一天重新计数，满 3 次再告警一次", len(alerts) == 2 and "已失败 3 次" in alerts[1], alerts[1:])
    c.execute("UPDATE email_send_daily SET day='2000-01-02' WHERE day!='2000-01-01'"); c.commit()
    app.state.gate.limiter._hits.clear()       # 每 IP 每小时 10 次发码，前面已经用掉了
    mailer.smtplib.SMTP_SSL = fake_ssl("auth")
    for i in range(3):
        tc.post("/api/v1/auth/register/code", json={"email": f"m{i}." + TO}, headers=hdr)
    check("有应答码时告警写「最近一次 SMTP 应答码 535」（这次线上的情形）", len(alerts) == 3 and "最近一次 SMTP 应答码 535。" in alerts[2],
          alerts[2:])

    FeishuAlert.__call__ = real_call
    # ---- FeishuAlert 本身：签名、内容、没配地址、飞书报错
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        reply = {"code": 0}

        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body = json.dumps(H.reply).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/hook"
    ok = FeishuAlert(url, "s3cret", "production").send("测试")
    p = got[-1] if got else {}
    want = base64.b64encode(hmac.new(f"{p.get('timestamp')}\ns3cret".encode(), b"", hashlib.sha256).digest()).decode()
    check("飞书：text 消息，前缀带环境；有密钥时带 timestamp 和 sign，签名算法和中台一致",
          ok and p.get("msg_type") == "text" and p["content"]["text"] == "【知数星耀 · production】测试" and p.get("sign") == want, p)
    FeishuAlert(url, "", "production").send("无签名")
    check("飞书：没配密钥时不带 sign", "sign" not in got[-1] and "timestamp" not in got[-1], got[-1])
    H.reply = {"code": 19021, "msg": "sign match fail"}
    cap.lines.clear()
    logging.getLogger("insight_api.ops_alert").addHandler(cap)
    ok = FeishuAlert(url, "bad", "production").send("x")
    check("飞书返回业务错误（如签名不对）：不抛异常，记 warning", ok is False and any("19021" in l for l in cap.lines), cap.lines)
    cap.lines.clear()
    ok = FeishuAlert("", "", "production").send("没配地址")
    check("没配地址：不发，记 warning（带告警内容，便于在日志里看到）", ok is False and any("未配置" in l and "没配地址" in l for l in cap.lines), cap.lines)
    cap.lines.clear()
    ok = FeishuAlert("http://127.0.0.1:1/x", "", "production").send("x")
    check("地址连不上：不抛异常，只记异常类型，不记地址", ok is False and cap.lines and "127.0.0.1" not in cap.lines[-1], cap.lines)
    srv.shutdown()

    # ---- 配置：地址必须是 https
    os.environ["INSIGHT_OPS_FEISHU_WEBHOOK_URL"] = "http://open.feishu.cn/x"
    from insight_api.config import ConfigError, load_settings
    try:
        load_settings(); bad = False
    except ConfigError:
        bad = True
    check("配置：INSIGHT_OPS_FEISHU_WEBHOOK_URL 不是 https 就拒绝启动", bad)
    del os.environ["INSIGHT_OPS_FEISHU_WEBHOOK_URL"]

    # ---- 迁移：旧库 email_send_daily 只有 day、sent
    old = f"{tmp}/old.sqlite3"
    oc = sqlite3.connect(old)
    oc.execute("CREATE TABLE email_send_daily(day TEXT PRIMARY KEY, sent INTEGER NOT NULL DEFAULT 0)")
    oc.execute("INSERT INTO email_send_daily VALUES('2026-12-03', 2)"); oc.commit(); oc.close()
    from insight_api.access.store import Store
    Store(old)
    oc = sqlite3.connect(old)
    check("迁移：旧库加上 failed、alerted 两列，原有计数不丢", oc.execute("SELECT * FROM email_send_daily").fetchall() == [("2026-12-03", 2, 0, 0)],
          oc.execute("SELECT * FROM email_send_daily").fetchall())

    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
