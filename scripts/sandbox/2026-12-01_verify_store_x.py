"""Store.x 返回值：INSERT 返回新行 id，UPDATE/DELETE 返回影响行数（ZS-140 待办「Store.x 返回值」）。

修之前：影响 0 行的 UPDATE/DELETE 返回这个连接上次 INSERT 的 rowid，save_plan、delete_plan、revoke_invite
对不存在的 id 不报 404，还多写一条审计。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-01_verify_store_x.py
临时 SQLite + 夹具数据；不连线上。
"""
import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite)
make_app, Client = suite.make_app, suite.Client

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:200]))


def verify_store():
    from insight_api.access.store import Store
    s = Store(str(Path(tempfile.mkdtemp()) / "x.db"))
    s.x("CREATE TABLE t(id INTEGER PRIMARY KEY, v INTEGER, k TEXT UNIQUE)")
    a = s.x("INSERT INTO t(v,k) VALUES(1,'a')")
    b = s.x("INSERT INTO t(v,k) VALUES(1,'b')")
    check("INSERT 返回新行 id", (a, b) == (1, 2), (a, b))
    check("UPDATE 0 行返回 0（修前返回上次 INSERT 的 id）", s.x("UPDATE t SET v=2 WHERE id=999") == 0)
    check("UPDATE 多行返回影响行数", s.x("UPDATE t SET v=3") == 2)
    check("DELETE 0 行返回 0", s.x("DELETE FROM t WHERE id=999") == 0)
    check("DELETE 1 行返回 1", s.x("DELETE FROM t WHERE id=1") == 1)
    check("INSERT OR IGNORE 冲突时不报错", s.x("INSERT OR IGNORE INTO t(v,k) VALUES(1,'b')") is not None)
    c = s.x("  insert into t(v,k) values(1,'c')")
    check("小写、前导空格的 INSERT 也返回新行 id", c == 3, c)


def audits(adm, action):
    return sum(1 for a in adm.get("/api/v1/admin/audit").json()["items"] if a["action"] == action)


def verify_routes(TestClient):
    with TestClient(make_app(), base_url="http://testserver") as tc:
        adm = Client(tc)
        adm.login("root", "Init-Passw0rd-1")
        adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
        adm.login("root", "Admin-Passw0rd-2")
        body = {"name": "测试月卡", "role": "vip", "duration_days": 30, "price_cents": 100}
        r = adm.post("/api/v1/admin/plans", json=body)
        pid = r.json().get("id")
        check("新建套餐返回新 id", r.status_code == 200 and isinstance(pid, int) and pid > 0, r.text)
        adm.post("/api/v1/admin/invites", json={"role": "vip", "duration_days": 7})   # 让上次 INSERT 的 rowid 非 0

        n = audits(adm, "plan_save")
        r = adm.put("/api/v1/admin/plans/9999", json=body)
        check("更新不存在的套餐返回 404", r.status_code == 404, r.text)
        check("更新不存在的套餐不写审计", audits(adm, "plan_save") == n)
        r = adm.put(f"/api/v1/admin/plans/{pid}", json={**body, "name": "测试月卡2"})
        check("更新存在的套餐成功并写审计", r.status_code == 200 and audits(adm, "plan_save") == n + 1, r.text)

        n = audits(adm, "plan_delete")
        r = adm.delete("/api/v1/admin/plans/9999")
        check("删除不存在的套餐返回 404", r.status_code == 404, r.text)
        check("删除不存在的套餐不写审计", audits(adm, "plan_delete") == n)
        r = adm.delete(f"/api/v1/admin/plans/{pid}")
        check("删除存在的套餐成功并写审计", r.status_code == 200 and audits(adm, "plan_delete") == n + 1, r.text)

        n = audits(adm, "invite_revoke")
        r = adm.post("/api/v1/admin/invites/9999/revoke")
        check("吊销不存在的邀请码返回 404", r.status_code == 404, r.text)
        check("吊销不存在的邀请码不写审计", audits(adm, "invite_revoke") == n)
        iid = adm.get("/api/v1/admin/invites").json()["items"][0]["id"]
        r = adm.post(f"/api/v1/admin/invites/{iid}/revoke")
        check("吊销存在的邀请码成功并写审计", r.status_code == 200 and audits(adm, "invite_revoke") == n + 1, r.text)


def main():
    from fastapi.testclient import TestClient
    verify_store()
    verify_routes(TestClient)
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
