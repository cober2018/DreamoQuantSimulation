"""开通时请已注册用户重新确认协议（ZS-143，用户 12-02 同意按总控意见办）。

做法：每个账号记下同意的协议版本（users.terms_version）；服务端的当前版本 TERMS_VERSION 等于两份协议里较晚的生效日期。
/auth/me 带 terms_ok；版本落后时网页登录后弹窗，同意（POST /auth/accept-terms）才能继续。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_verify_terms_version.py
临时 SQLite；不连线上。
"""
import importlib.util
import re
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:220]))


def verify_version_matches_legal_dates():
    from insight_api.access import service
    src = (ROOT / "web/src/legal/types.ts").read_text()
    dates = re.findall(r"_EFFECTIVE_DATE = '(\d{4}-\d{2}-\d{2})'", src)
    check("服务端协议版本 = 两份协议里较晚的生效日期（改协议日期时必须一起改）",
          len(dates) == 2 and service.TERMS_VERSION == max(dates), (service.TERMS_VERSION, dates))


def verify_migration():
    from insight_api.access.store import Store
    path = str(Path(tempfile.mkdtemp()) / "old.db")
    Store(path)
    con = sqlite3.connect(path)
    # 模拟旧库：去掉新列后写两个账号（一个同意过协议，一个没有）
    cols = [r[1] for r in con.execute("PRAGMA table_info(users)")]
    if "terms_version" in cols:
        con.execute("ALTER TABLE users DROP COLUMN terms_version")
    now = time.time()
    con.execute("INSERT INTO users(username,password_hash,base_role,terms_accepted_at,created_at) VALUES('olda','x','free',?,?)", (now, now))
    con.execute("INSERT INTO users(username,password_hash,base_role,created_at) VALUES('oldb','x','free',?)", (now,))
    con.commit(); con.close()
    st = Store(path)
    a = st.q1("SELECT terms_version FROM users WHERE username='olda'")["terms_version"]
    b = st.q1("SELECT terms_version FROM users WHERE username='oldb'")["terms_version"]
    check("迁移：同意过协议的老账号记为线上现行版本 2026-12-01；没同意过的为空", a == "2026-12-01" and b is None, (a, b))
    Store(path)
    check("迁移重复执行不改已有记录", st.q1("SELECT terms_version FROM users WHERE username='olda'")["terms_version"] == "2026-12-01")


def verify_service():
    from insight_api.access import service
    from insight_api.access.service import AccessError, AccessService
    from insight_api.access.store import Store
    acc = AccessService(Store(str(Path(tempfile.mkdtemp()) / "t.db")), ["x" * 48])
    old = service.TERMS_VERSION
    try:
        uid = acc._create_user("ta", "Passw0rd-Test-1")
        st = acc.store
        check("新注册：记下当前版本，不弹窗", acc.terms_state(uid) == {"terms_ok": True, "terms_version": old})
        service.TERMS_VERSION = "2099-01-01"
        check("协议更新后：老账号 terms_ok 为假，带上要同意的版本",
              acc.terms_state(uid) == {"terms_ok": False, "terms_version": "2099-01-01"}, acc.terms_state(uid))
        e = None
        try:
            acc.accept_terms(uid, old, "1.1.1.1")
        except AccessError as x:
            e = x
        check("同意的不是当前版本：409（页面过期）", e is not None and e.status == 409, e)
        acc.accept_terms(uid, "2099-01-01", "1.1.1.1")
        check("同意当前版本后不再弹窗；写审计", acc.terms_state(uid)["terms_ok"]
              and st.q1("SELECT 1 FROM audit_log WHERE action='terms_accept' AND actor='ta'"))
    finally:
        service.TERMS_VERSION = old


def verify_http():
    from fastapi.testclient import TestClient
    from insight_api.access import service
    spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
    suite = importlib.util.module_from_spec(spec); spec.loader.exec_module(suite)
    Client, PW, make_app = suite.Client, suite.PW, suite.make_app
    old = service.TERMS_VERSION
    try:
        with TestClient(make_app(), base_url="http://testserver") as tc:
            service = sys.modules["insight_api.access.service"]      # make_app 会重新导入模块：改它正在用的那一份
            old = service.TERMS_VERSION
            tc.post("/api/v1/auth/register", json={"username": "hta", "password": PW, "accept_terms": True})
            u = Client(tc); u.login("hta", PW)
            me = u.get("/api/v1/auth/me", signed=False).json()
            check("HTTP：注册后 /auth/me 的 terms_ok 为真", me.get("terms_ok") is True and me.get("terms_version") == old, me)
            service.TERMS_VERSION = "2099-01-01"
            me = u.get("/api/v1/auth/me", signed=False).json()
            check("HTTP：协议更新后 terms_ok 为假", me.get("terms_ok") is False and me.get("terms_version") == "2099-01-01", me)
            r = tc.post("/api/v1/auth/accept-terms", json={"version": "2099-01-01"})
            check("HTTP：没登录不能同意", r.status_code in (401, 403), r.status_code)
            check("HTTP：版本不对 409", u.post("/api/v1/auth/accept-terms", json={"version": old}).status_code == 409)
            r = u.post("/api/v1/auth/accept-terms", json={"version": "2099-01-01"})
            me = u.get("/api/v1/auth/me", signed=False).json()
            check("HTTP：同意后 terms_ok 为真", r.status_code == 200 and me.get("terms_ok") is True, (r.text, me))
    finally:
        sys.modules["insight_api.access.service"].TERMS_VERSION = old


def main():
    verify_version_matches_legal_dates()
    verify_migration()
    verify_service()
    verify_http()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
