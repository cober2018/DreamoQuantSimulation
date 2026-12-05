"""ZS-149 整条发布前的检查（付费开关关着上线）。

- 付费开关关着时不发券（总控 12-02）：可以建券种；后台发给用户、发给全部、生成兑换码、兑换码兑换都拒绝（409，「会员购买开放后才能发放」
  「会员购买开放后才能兑换代金券」），注册自动发放不触发；测试名单也不例外。开关打开后这几条都正常。
- 订单付款后还没开通就全额退款时，券退回「未使用」，有效期不变（协议第 5 节第 6 条按这个写）。
- 付费开关关着时，非测试账号下单、报价返回 403。
- 协议生效日、TERMS_VERSION、小程序 EFFECTIVE 一致（发布日，暂定 2026-12-03）；协议和小程序说明里没有占位符。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-02_verify_zs149_release.py   （临时 SQLite + 模拟渠道，不连线上）
"""
import importlib.util
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_z = importlib.util.spec_from_file_location("zs143", ROOT / "scripts/sandbox/2026-12-01_verify_zs143.py")
Z = importlib.util.module_from_spec(_z)
_z.loader.exec_module(Z)
_s = importlib.util.spec_from_file_location("zs147", ROOT / "scripts/sandbox/2026-12-02_verify_zs147_mp_account.py")
S = importlib.util.module_from_spec(_s)
_s.loader.exec_module(S)
RESULTS = []
RELEASE_DAY = "2026-12-03"
PRIVACY_DAY = "2026-12-05"   # ZS-160 隐私政策补 openid、复制、撤回同意、订单保存 3 年


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


def ex(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return e
    return None


def vtype(svc, **kw):
    data = {"name": "新人券", "face_cents": 49900, "min_cents": 0, "roles": "vip", "min_days": 0, "valid_days": 15,
            "per_user": 1, "total": 200, "status": "active", "auto_register": False, **kw}
    return svc.vouchers.save(None, data, "root")


def count_uv(access, vid):
    return access.store.q1("SELECT COUNT(*) c FROM user_vouchers WHERE voucher_id=?", (vid,))["c"]


# ------------------------------------------------------------------ 服务层
def verify_gate():
    from insight_api.access.service import AccessError
    from insight_api.payments.vouchers import ISSUE_CLOSED, REDEEM_CLOSED
    access, svc, mock, ids = Z.setup()
    V = svc.vouchers
    access.payment_enabled = False
    vid = vtype(svc)
    auto = vtype(svc, name="自动", auto_register=True)
    check("开关关着：可以建券种（为开通当天准备）", vid and auto)
    a, b = Z.mkuser(access, "ga"), Z.mkuser(access, "gb")

    def refused(fn, msg):
        e = ex(fn)
        return isinstance(e, AccessError) and e.status == 409 and e.detail == msg, e
    for name, fn in (("后台发给用户", lambda: V.issue_to(vid, ["ga"], "root")),
                     ("发给全部已注册账号", lambda: V.issue_all(vid, "root")),
                     ("生成兑换码", lambda: V.create_codes(vid, 2, 1, None, "root"))):
        ok, e = refused(fn, ISSUE_CLOSED)
        check(f"开关关着：{name}拒绝（409「会员购买开放后才能发放」）", ok, e)
    access.store.x("UPDATE users SET email=? WHERE id=?", ("ga@example.com", a))
    check("开关关着：验证邮箱后注册自动发放不触发", V.issue_register(a) == 0 and count_uv(access, auto) == 0)

    # 开关开着时先生成兑换码，再关掉：兑换也拒绝，且不记失败次数
    access.payment_enabled = True
    codes = V.create_codes(vid, 1, 5, None, "root")
    access.payment_enabled = False
    n0 = access.store.q1("SELECT COUNT(*) c FROM redeem_attempts")["c"]
    ok, e = refused(lambda: V.redeem_code(b, codes[0], "1.2.3.4"), REDEEM_CLOSED)
    check("开关关着：兑换码兑换拒绝（409「会员购买开放后才能兑换代金券」），不记失败次数",
          ok and access.store.q1("SELECT COUNT(*) c FROM redeem_attempts")["c"] == n0, e)
    check("开关关着：一张券都没有发出去", count_uv(access, vid) == 0 and count_uv(access, auto) == 0)

    # 测试名单不例外
    access.pay_test_users = frozenset({"gb"})
    ok, e = refused(lambda: V.redeem_code(b, codes[0], "1.2.3.4"), REDEEM_CLOSED)
    check("开关关着：测试名单里的账号兑换也拒绝", ok, e)
    access.pay_test_users = frozenset()

    # 打开以后正常
    access.payment_enabled = True
    r1 = V.issue_to(vid, ["ga"], "root")
    r2 = V.issue_all(vid, "root")
    got = V.redeem_code(b, V.create_codes(auto, 1, 1, None, "root")[0], "1.2.3.4")
    c = Z.mkuser(access, "gc")
    access.store.x("UPDATE users SET email=? WHERE id=?", ("gc@example.com", c))
    check("开关打开：后台发给用户、发给全部、生成兑换码、兑换都正常",
          r1["issued"] == 1 and r2["issued"] >= 1 and got["face_cents"] == 49900, (r1, r2, got))
    check("开关打开：之后验证邮箱的新账号自动拿到新人券", V.issue_register(c) == 1, count_uv(access, auto))


def verify_release_keeps_expiry():
    """订单付款后还没开通就全额退款（release_in_tx）：券回到未使用，有效期不变。"""
    access, svc, mock, ids = Z.setup()
    access.payment_enabled = True
    V = svc.vouchers
    vid = vtype(svc, roles="")
    u = Z.mkuser(access, "rk")
    V.issue_to(vid, ["rk"], "root")
    uv = access.store.q1("SELECT * FROM user_vouchers WHERE user_id=?", (u,))
    with access.store.tx() as c:
        c.execute("UPDATE user_vouchers SET status='locked', order_id=999 WHERE id=?", (uv["id"],))
        V.release_in_tx(c, 999)
    after = access.store.q1("SELECT * FROM user_vouchers WHERE id=?", (uv["id"],))
    check("没开通就全额退款：券退回未使用，有效期不变",
          after["status"] == "unused" and after["order_id"] is None and after["expires_at"] == uv["expires_at"]
          and uv["expires_at"] is not None, (dict(uv), dict(after)))
    src = (ROOT / "backend/insight_api/payments/orders.py").read_text(encoding="utf-8")
    check("（前提）orders.py 在「从未开通、钱已全额退回」时调用 release_in_tx", "release_in_tx" in src)


# ------------------------------------------------------------------ 接口
def verify_http():
    from fastapi.testclient import TestClient
    app = S.make_app()
    with TestClient(app, base_url="http://testserver") as tc:
        adm, free = S.admin_and_free(tc)
        r = adm.post("/api/v1/admin/vouchers", json={"name": "新人券", "face_cents": 49900, "roles": "vip", "valid_days": 15,
                                                      "total": 200, "per_user": 1, "status": "active"})
        check("接口：开关关着时后台能建券种", r.status_code == 200, r.text[:160])
        vid = r.json().get("id")
        rs = {"发给用户": adm.post(f"/api/v1/admin/vouchers/{vid}/issue", json={"usernames": ["u_free"]}),
              "发给全部": adm.post(f"/api/v1/admin/vouchers/{vid}/issue-all", json={"confirm": "发给全部"}),
              "兑换码": adm.post(f"/api/v1/admin/vouchers/{vid}/codes", json={"count": 1, "max_uses": 1})}
        check("接口：开关关着时后台发券三条都 409，提示「会员购买开放后才能发放」",
              all(x.status_code == 409 and "会员购买开放后才能发放" in x.text for x in rs.values()),
              {k: (x.status_code, x.text[:60]) for k, x in rs.items()})
        r = free.post("/api/v1/vouchers/redeem", json={"code": "ABCD-EFGH-JKMN"})
        check("接口：开关关着时用户兑换代金券 409", r.status_code == 409 and "会员购买开放后" in r.text, (r.status_code, r.text[:80]))
        me = free.get("/api/v1/auth/me").json()
        check("接口：开关关着时 me.payment_enabled 为假（前端不显示购买、兑换框换成提示）", me.get("payment_enabled") is False)
        plans = adm.get("/api/v1/admin/plans").json().get("items") or []
        pid = plans[0]["id"] if plans else 1
        r1 = free.post("/api/v1/orders", json={"plan_id": pid, "channel": "alipay", "scene": "pc"})
        r2 = free.get(f"/api/v1/orders/quote?plan_id={pid}")
        check("接口：开关关着时非测试账号下单、报价都 403「会员购买暂未开放」",
              r1.status_code == 403 and r2.status_code == 403 and "暂未开放" in r1.text, (r1.status_code, r2.status_code))


# ------------------------------------------------------------------ 文字和日期
def verify_texts():
    from insight_api.access import service
    types = (ROOT / "web/src/legal/types.ts").read_text(encoding="utf-8")
    dates = re.findall(r"EFFECTIVE_DATE = '(\d{4}-\d{2}-\d{2})'", types)
    docs = (ROOT / "miniprogram/src/utils/docs.js").read_text(encoding="utf-8")
    mp = re.search(r"export const EFFECTIVE = '([^']*)'", docs).group(1)
    # ZS-160（12-05）：只有隐私政策改了正文，只改它的日期；TERMS_VERSION 跟较晚的日期走，小程序 EFFECTIVE 不动
    check(f"生效日：网页协议、小程序是 {RELEASE_DAY}，隐私政策是 {PRIVACY_DAY}（ZS-160），TERMS_VERSION 等于较晚的 {PRIVACY_DAY}",
          dates == [RELEASE_DAY, PRIVACY_DAY] and service.TERMS_VERSION == PRIVACY_DAY and mp == RELEASE_DAY,
          (dates, service.TERMS_VERSION, mp))
    legal = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "web/src/legal").glob("*.ts"))
    holes = re.findall(r"\{(开通日期|生效日期|来源)\}", legal + docs)
    check("协议、隐私政策、小程序说明里没有占位符", not holes, holes)
    check("协议第 5 节第 6 条：没开通就全额退款的，券退回，有效期不变",
          "但订单付款后还没开通就全额退款的，券退回，有效期不变" in legal)
    check("协议第 4 节不写未定的开通日期", "公测免费试用的结束日期会在站内公告" in legal)
    acc = (ROOT / "web/src/pages/Account.tsx").read_text(encoding="utf-8")
    tab = (ROOT / "web/src/components/admin/VouchersTab.tsx").read_text(encoding="utf-8")
    check("前端：开关关时账号页提示「会员购买开放后才能兑换代金券」，后台发券按钮禁用并提示「会员购买开放后才能发放」",
          "会员购买开放后才能兑换代金券" in acc and tab.count("disabled={!open}") == 3 and "会员购买开放后才能发放" in tab)


def main():
    verify_gate()
    verify_release_keeps_expiry()
    verify_http()
    verify_texts()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
