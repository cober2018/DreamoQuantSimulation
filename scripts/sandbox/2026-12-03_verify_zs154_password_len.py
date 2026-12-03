"""ZS-154 密码最短长度 10 → 8 位（用户 12-03），其他规则不变。

- 规则函数：7 位拒绝「密码至少 8 位」，8、9 位可以；和用户名相同、字符种类太少、只有一类字符照旧拒绝。
- 四个共用这条规则的入口：注册、改密码、邮箱找回密码、引导管理员。后台重置密码生成的临时密码照旧合规。
- 网页三处提示（注册、改密码、找回密码）都用 web/src/lib/auth.ts 的常量，和后端常量一致，网页里不再有「10 位」。
运行：backend/.venv/bin/python scripts/sandbox/2026-12-03_verify_zs154_password_len.py
"""
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("lifecycle", ROOT / "scripts/sandbox/2026-12-01_verify_zs140_lifecycle.py")
life = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(life)
RESULTS = []
P7, P8, P9 = "Abcde12", "Abcdef12", "Abcdefg12"


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:300]))


def verify_rule():
    from insight_api.access import security as s
    check("后端常量 PASSWORD_MIN_LENGTH = 8", s.PASSWORD_MIN_LENGTH == 8, s.PASSWORD_MIN_LENGTH)
    check("7 位拒绝，提示「密码至少 8 位」", s.password_policy_error(P7, "bob") == "密码至少 8 位", s.password_policy_error(P7, "bob"))
    check("8 位、9 位合规（大小写 + 数字）", s.password_policy_error(P8, "bob") is None and s.password_policy_error(P9, "bob") is None)
    check("其他规则照旧：和用户名相同 → 过于简单", s.password_policy_error("Alice12345", "alice12345") == "密码过于简单")
    check("其他规则照旧：不同字符少于 5 个 → 过于简单", s.password_policy_error("Aa1Aa1Aa", "bob") == "密码过于简单")
    check("其他规则照旧：只有一类字符 → 要求至少两类", s.password_policy_error("abcdefgh", "bob") == "密码需包含大小写字母与数字中的至少两类")
    check("其他规则照旧：8 位但只有小写和数字也行（两类）", s.password_policy_error("abcdef12", "bob") is None)


def verify_api():
    from fastapi.testclient import TestClient
    with TestClient(life.make_app(), base_url="http://testserver") as tc:
        anon = life.Client(tc)
        r = anon.post("/api/v1/auth/register", json={"username": "bob7", "password": P7, "accept_terms": True}, signed=False)
        check("注册：7 位 422「密码至少 8 位」", r.status_code == 422 and "密码至少 8 位" in r.text, (r.status_code, r.text[:80]))
        r = anon.post("/api/v1/auth/register", json={"username": "bob8", "password": P8, "accept_terms": True}, signed=False)
        check("注册：8 位成功", r.status_code == 200, (r.status_code, r.text[:80]))
        u = life.Client(tc)
        u.login("bob8", P8)
        r = u.post("/api/v1/auth/change-password", json={"old_password": P8, "new_password": "Xyzwv12"}, signed=False)
        check("改密码：新密码 7 位 422", r.status_code == 422 and "密码至少 8 位" in r.text, (r.status_code, r.text[:80]))
        r = u.post("/api/v1/auth/change-password", json={"old_password": P8, "new_password": "Xyzwvu12"}, signed=False)
        check("改密码：新密码 8 位成功", r.status_code == 200, (r.status_code, r.text[:80]))
        r = anon.post("/api/v1/auth/password/reset", json={"email": "nobody@example.com", "code": "000000", "new_password": P7}, signed=False)
        check("找回密码：新密码 7 位先被拒（不消耗验证码）", r.status_code == 422 and "密码至少 8 位" in r.text, (r.status_code, r.text[:80]))
        r = anon.post("/api/v1/auth/password/reset", json={"email": "nobody@example.com", "code": "000000", "new_password": P8}, signed=False)
        check("找回密码：新密码 8 位过了密码检查，接着才看验证码", r.status_code == 422 and "密码" not in r.text and "验证码" in r.text,
              (r.status_code, r.text[:80]))
        adm = life.admin(tc)          # 首次登录强制改密码，helper 会处理
        uid = next(x["id"] for x in adm.get("/api/v1/admin/users").json()["items"] if x["username"] == "bob8")
        temp = adm.post(f"/api/v1/admin/users/{uid}/reset-password").json().get("temporary_password", "")
        from insight_api.access import security as s
        check("后台重置密码：生成的临时密码照旧合规（17 位）", len(temp) == 17 and s.password_policy_error(temp, "bob8") is None, len(temp))
    # 引导管理员也走同一条规则
    with TestClient(life.make_app(INSIGHT_BOOTSTRAP_ADMIN_PASSWORD="Boot1234"), base_url="http://testserver") as tc:
        r = tc.post("/api/v1/auth/login", json={"username": "root", "password": "Boot1234"})
        check("引导管理员：8 位初始密码可以建出管理员并登录", r.status_code == 200, (r.status_code, r.text[:80]))
    try:
        with TestClient(life.make_app(INSIGHT_BOOTSTRAP_ADMIN_PASSWORD="Boot123")):
            bad = False
    except ValueError as e:
        bad = "密码至少 8 位" in str(e)
    check("引导管理员：7 位初始密码照旧拒绝启动", bad)


def verify_web():
    auth = (ROOT / "web/src/lib/auth.ts").read_text(encoding="utf-8")
    m = re.search(r"export const PASSWORD_MIN_LENGTH = (\d+)", auth)
    from insight_api.access import security as s
    check("网页常量 PASSWORD_MIN_LENGTH 和后端一致", m and int(m.group(1)) == s.PASSWORD_MIN_LENGTH, m and m.group(1))
    pages = {p: (ROOT / "web/src/pages" / p).read_text(encoding="utf-8") for p in ("Login.tsx", "Account.tsx", "ForgotPassword.tsx")}
    check("注册页提示用常量", "密码至少 {PASSWORD_MIN_LENGTH} 位" in pages["Login.tsx"])
    check("改密码、找回密码的提示用 PASSWORD_RULE", "PASSWORD_RULE" in pages["Account.tsx"] and "PASSWORD_RULE" in pages["ForgotPassword.tsx"])
    left = [str(p.relative_to(ROOT)) for p in (ROOT / "web/src").rglob("*.ts*") if re.search(r"(至少|最少)\s*10\s*位", p.read_text(encoding="utf-8"))]
    check("网页里不再有「至少 10 位」", not left, left)
    rb = (ROOT / "deploy/dk/RUNBOOK-EXECUTE.md").read_text(encoding="utf-8")
    check("部署手册的引导管理员密码说明改成至少 8 位", "至少 8 位" in rb and "至少 10 位" not in rb)


def main():
    verify_rule()
    verify_api()
    verify_web()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
