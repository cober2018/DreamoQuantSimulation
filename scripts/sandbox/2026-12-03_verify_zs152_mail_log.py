"""ZS-152 发验证码邮件失败时记 warning：带用途和 SMTP 应答码，不带收件邮箱；接口照旧 502，验证码作废。

用 monkeypatch 让 smtplib.SMTP_SSL 返回各种失败，不连任何真实邮件服务。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-03_verify_zs152_mail_log.py
"""
import logging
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
    tc = TestClient(create_app())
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

    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
