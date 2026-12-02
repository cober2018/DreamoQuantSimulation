"""ZS-140 第一部分（直接做的 5 项）验证：免费开通、邀请码兑换不受开关影响、退出所有设备、到期清理函数已删、公安备案号配置。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-01_verify_zs140_part1.py
临时 SQLite + 夹具数据；不连线上、不发邮件。
"""
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite)
make_app, Client, PW = suite.make_app, suite.Client, suite.PW

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:200]))


def admin(tc):
    adm = Client(tc)
    adm.login("root", "Init-Passw0rd-1")
    adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
    adm.login("root", "Admin-Passw0rd-2")
    return adm


def uid(adm, name):
    return next(u["id"] for u in adm.get("/api/v1/admin/users").json()["items"] if u["username"] == name)


def verify_grant_and_redeem(TestClient):
    with TestClient(make_app(), base_url="http://testserver") as tc:
        adm = admin(tc)
        tc.post("/api/v1/auth/register", json={"username": "amy", "password": PW, "accept_terms": True})
        amy = uid(adm, "amy")
        r = adm.post(f"/api/v1/admin/users/{amy}/grant", json={"role": "vip", "days": 30, "note": "试用延长"})
        check("开关关：按角色+天数免费开通成功", r.status_code == 200 and r.json()["role"] == "vip", r.text)
        g = adm.get("/api/v1/admin/grants").json()["items"][0]
        check("免费开通记录：来源 admin、金额 0、无套餐", g["source"] == "admin" and g["amount_cents"] == 0 and g["plan_id"] is None, g)
        r = adm.post(f"/api/v1/admin/users/{amy}/grant", json={"plan_id": 1, "amount_cents": 0})
        check("开关关：带套餐仍被拒绝（403）", r.status_code == 403, r.text)
        r = adm.post(f"/api/v1/admin/users/{amy}/grant", json={"role": "vip", "days": 10, "amount_cents": 100})
        check("开关关：带金额仍被拒绝（403）", r.status_code == 403, r.text)
        r = adm.post(f"/api/v1/admin/users/{amy}/grant", json={"role": "vip", "days": 0})
        check("天数越界被拒绝（422）", r.status_code == 422, r.text)

        code = adm.post("/api/v1/admin/invites", json={"role": "svip", "duration_days": 7}).json()["codes"][0]
        tc.post("/api/v1/auth/register", json={"username": "ben", "password": PW, "accept_terms": True})
        ben = Client(tc); ben.login("ben", PW)
        check("开关关：me.payment_enabled 为假", ben.get("/api/v1/auth/me", signed=False).json()["payment_enabled"] is False)
        r = ben.post("/api/v1/invite/redeem", json={"code": code})
        check("开关关：已注册用户兑换邀请码成功", r.status_code == 200 and r.json()["role"] == "svip", r.text)

    with TestClient(make_app(INSIGHT_PAYMENT_ENABLED="1"), base_url="http://testserver") as tc:
        adm = admin(tc)
        tc.post("/api/v1/auth/register", json={"username": "cat", "password": PW, "accept_terms": True})
        plan = adm.post("/api/v1/admin/plans", json={"name": "VIP 月卡", "role": "vip", "duration_days": 30, "price_cents": 9900}).json()["id"]
        r = adm.post(f"/api/v1/admin/users/{uid(adm, 'cat')}/grant", json={"plan_id": plan, "amount_cents": 9900, "channel": "转账"})
        check("开关开：按套餐开通照旧", r.status_code == 200 and r.json()["role"] == "vip", r.text)


def verify_logout_all(TestClient):
    with TestClient(make_app(INSIGHT_MCP_ENABLED="1", INSIGHT_MCP_USERS="dan"), base_url="http://testserver") as tc:
        tc.post("/api/v1/auth/register", json={"username": "dan", "password": PW, "accept_terms": True})
        tc.post("/api/v1/auth/register", json={"username": "eve", "password": PW, "accept_terms": True})
        a, b, other = Client(tc), Client(tc), Client(tc)
        rt_a = a.login("dan", PW).cookies.get("insight_rt")
        rt_b = b.login("dan", PW).cookies.get("insight_rt")
        other.login("eve", PW)
        tok = a.post("/api/v1/account/mcp-tokens", json={"name": "t", "expires_days": 30})
        check("准备：MCP 令牌已生成", tok.status_code == 200, tok.text)
        r = a.post("/api/v1/auth/logout-all", json={}, signed=False)
        check("退出所有设备：不带签名被拒绝", r.status_code == 401, r.text)
        r = a.post("/api/v1/auth/logout-all")
        check("退出所有设备：成功", r.status_code == 200, r.text)
        tc.cookies.clear()
        check("本设备访问令牌失效", a.get("/api/v1/auth/me", signed=False).status_code == 401)
        check("另一设备访问令牌失效", b.get("/api/v1/auth/me", signed=False).status_code == 401)
        for name, rt in (("本设备", rt_a), ("另一设备", rt_b)):
            r = tc.post("/api/v1/auth/refresh", json={"refresh_token": rt})
            check(f"{name}刷新令牌失效", r.status_code == 401, r.text)
        check("其他用户不受影响", other.get("/api/v1/auth/me", signed=False).status_code == 200)
        c = Client(tc); c.login("dan", PW)
        items = c.get("/api/v1/account/mcp-tokens").json()["items"]
        check("MCP 令牌状态为失效", items and items[0]["status"] == "invalidated", items)
        check("重新登录正常", c.get("/api/v1/auth/me", signed=False).status_code == 200)
        adm = admin(tc)
        check("审计有 logout_all", any(x["action"] == "logout_all" and x["actor"] == "dan" for x in adm.get("/api/v1/admin/audit").json()["items"]))


def verify_sweep_removed():
    from insight_api.access.service import AccessService
    check("到期清理函数已删除（到期按读取时判断）", not hasattr(AccessService, "sweep_expired_memberships"))
    hits = [str(p) for p in (ROOT / "backend").rglob("*.py") if "sweep_expired" in p.read_text(encoding="utf-8")]
    check("代码里没有残留调用", not hits, hits)


def verify_psb(TestClient):
    with TestClient(make_app(), base_url="http://testserver") as tc:
        r = tc.get("/api/v1/meta/site").json()
        check("未配置备案号：返回 null", r.get("psb_record") is None and r.get("psb_code") is None, r)
    with TestClient(make_app(INSIGHT_PSB_RECORD="浙公网安备33010602000001号"), base_url="http://testserver") as tc:
        r = tc.get("/api/v1/meta/site").json()
        check("已配置：返回备案号与编号", r.get("psb_record") == "浙公网安备33010602000001号" and r.get("psb_code") == "33010602000001", r)
    try:
        make_app(INSIGHT_PSB_RECORD="待定")
        check("备案号没有编号：拒绝启动", False)
    except Exception as e:  # ConfigError
        check("备案号没有编号：拒绝启动", "INSIGHT_PSB_RECORD" in str(e), e)


def verify_sources():
    acc = (ROOT / "web/src/pages/Account.tsx").read_text(encoding="utf-8")
    check("网页账号页：兑换面板不再受付费开关控制", "<BlurFade delay={0.12}><RedeemPanel /></BlurFade>" in acc and "payOn() && <BlurFade delay={0.12}>" not in acc)
    check("网页账号页：有退出所有设备", "/api/v1/auth/logout-all" in acc)
    # ZS-145：小程序改为免登录的公开数据工具，「我的」页已删除。原来查「我的」页的注销、兑换、退出所有设备，
    # 改为断言小程序代码里没有任何登录、账号、注销、兑换、购买入口
    mp = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "miniprogram/src").rglob("*") if p.suffix in (".vue", ".js", ".json"))
    bad = [w for w in ("/api/v1/auth/", "/api/v1/account/", "/api/v1/invite", "/api/v1/orders", "购买", "会员", "注销", "兑换")
           if w in mp]
    check("小程序：没有「我的」页，没有登录、账号、注销、兑换、购买入口",
          not (ROOT / "miniprogram/src/pages/mine/index.vue").exists() and not bad, bad)
    users = (ROOT / "web/src/components/admin/UsersTab.tsx").read_text(encoding="utf-8")
    check("后台：开关关时用免费开通对话框（只提交 role/days/note）", "FreeGrantDialog" in users and "{ role, days: n, note }" in users)
    for f in ("web/src/components/site/SiteFooter.tsx", "site/src/components/SiteFooter.astro"):
        check(f"页脚读取备案号配置：{f}", "/api/v1/meta/site" in (ROOT / f).read_text(encoding="utf-8"))
    rec = (ROOT / "web/src/components/shell/RecordLine.tsx").read_text(encoding="utf-8")
    check("备案号一行复用配置 hook：web/src/components/shell/RecordLine.tsx", "usePsbRecord" in rec and "ICP_RECORD" in rec and "/api/v1/meta/site" not in rec)
    for f in ("web/src/components/shell/PageFrame.tsx", "web/src/components/shell/Disclaimer.tsx", "web/src/pages/Account.tsx"):
        src = (ROOT / f).read_text(encoding="utf-8")
        check(f"页脚挂备案号（共用 RecordLine）：{f}", "<RecordLine" in src and "beian.miit.gov.cn" not in src)
    acc_footer = re.search(r"<footer[^>]*>(.*?)</footer>", acc, re.S)
    check("账号页页脚只有备案号，不放投资免责声明", acc_footer and "DISCLAIMER" not in acc_footer.group(1) and "<Disclaimer" not in acc)


def main():
    from fastapi.testclient import TestClient
    verify_grant_and_redeem(TestClient)
    verify_logout_all(TestClient)
    verify_sweep_removed()
    verify_psb(TestClient)
    verify_sources()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
