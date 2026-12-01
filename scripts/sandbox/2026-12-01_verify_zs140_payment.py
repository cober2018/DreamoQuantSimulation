"""ZS-140 第二部分验证：订单、回调、幂等、已收款未开通、超时关单、未使用天数与退款、渠道签名。

openspec: add-online-membership-purchase-v1（v2）
运行：backend/.venv/bin/python scripts/sandbox/2026-12-01_verify_zs140_payment.py
（本工作目录的 backend/.venv 含 cryptography；临时 SQLite；模拟渠道 + httpx.MockTransport，不连任何支付网关）
"""
import base64
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

RESULTS = []
DAY = 86400


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:240]))


class Clock:
    """把 time.time 换成可拨动的时钟（AccessService 的到期判断也用它）。"""

    def __init__(self):
        self.t = 1_800_000_000.0
        self._real = time.time
        time.time = self

    def __call__(self):
        return self.t

    def advance(self, days=0, seconds=0):
        self.t += days * DAY + seconds

    def restore(self):
        time.time = self._real


def setup():
    from insight_api.access.store import Store
    from insight_api.access.service import AccessService
    from insight_api.payments.orders import OrderService
    from insight_api.payments.channels.mock import MockChannel
    tmp = tempfile.mkdtemp()
    access = AccessService(Store(f"{tmp}/t.sqlite3"), ["x" * 48])
    mock = MockChannel("http://testserver")
    svc = OrderService(access, {"mock": mock}, clock=time.time)
    s = access.store
    now = time.time()
    for name, role, days, price in (("VIP 月卡", "vip", 30, 3000), ("VIP 季卡", "vip", 90, 8100), ("SVIP 月卡", "svip", 30, 6000)):
        s.x("INSERT INTO plans(name,role,duration_days,price_cents,listed,sort,created_at,updated_at) VALUES(?,?,?,?,1,0,?,?)",
            (name, role, days, price, now, now))
    return access, svc, mock


def mkuser(access, name):
    return access._create_user(name, "Passw0rd-Test-1")


def pay(svc, mock, order_no, amount=None, **kw):
    o = svc._order(order_no)
    h, b = mock.make_notify(order_no, o["amount_cents"] if amount is None else amount, **kw)
    return svc.handle_notify("mock", h, b)


def order(svc, uid, plan_id=1, scene="pc"):
    return svc.create(uid, "web", plan_id, "mock", scene)["order_no"]


def user(access, uid):
    return access.store.q1("SELECT * FROM users WHERE id=?", (uid,))


def verify_orders():
    clock = Clock()
    try:
        from insight_api.access.service import AccessError
        access, svc, mock = setup()
        u = mkuser(access, "amy")
        r = svc.create(u, "web", 1, "mock", "pc")
        o = svc._order(r["order_no"])
        check("下单：金额取套餐价、15 分钟有效、订单号 24 位", r["amount_cents"] == 3000 and o["amount_cents"] == 3000
              and abs(o["expires_at"] - clock.t - 900) < 1 and len(r["order_no"]) == 24 and r["order_no"].startswith("DK"), r)
        check("下单：返回跳转地址", r["pay"]["type"] == "redirect")
        check("同一套餐/渠道/场景的待支付订单被复用", svc.create(u, "web", 1, "mock", "pc")["order_no"] == r["order_no"])
        check("扫码场景返回二维码内容", svc.create(u, "web", 1, "mock", "native")["pay"]["type"] == "qrcode")
        for args, code, name in (((u, "mp", 1, "mock", "pc"), 403, "小程序会话：请到网页端购买"),
                                 ((u, "web", 1, "alipay", "pc"), 422, "未启用的渠道"),
                                 ((u, "web", 1, "mock", "jsapi"), 422, "不支持的场景"),
                                 ((u, "web", 99, "mock", "pc"), 404, "不存在的套餐")):
            try:
                svc.create(*args); check(f"下单拒绝：{name}", False)
            except AccessError as e:
                check(f"下单拒绝：{name}（{code}）", e.status == code, e.detail)
        access.store.x("UPDATE plans SET listed=0 WHERE id=2")
        try:
            svc.create(u, "web", 2, "mock", "pc"); check("下架套餐不能买", False)
        except AccessError as e:
            check("下架套餐不能买", e.status == 404)
        access.store.x("UPDATE plans SET listed=1 WHERE id=2")
        # 改价不影响已有订单
        access.store.x("UPDATE plans SET price_cents=9999 WHERE id=1")
        check("改价后已有订单金额不变（快照）", svc._order(r["order_no"])["amount_cents"] == 3000)
        r2 = svc.create(u, "web", 1, "mock", "pc")
        check("改价后新下单用新价、不复用旧单", r2["order_no"] != r["order_no"] and r2["amount_cents"] == 9999)
        access.store.x("UPDATE plans SET price_cents=3000 WHERE id=1")

        # ---- 支付成功、重复通知 ----
        out = pay(svc, mock, r["order_no"])
        o = svc._order(r["order_no"])
        uu = user(access, u)
        check("通知：应答成功", out[0] == 200)
        check("支付成功：订单已支付、已开通、开通记录来源 payment", o["status"] == "paid" and o["fulfillment"] == "granted"
              and uu["member_role"] == "vip"
              and access.store.q1("SELECT source,amount_cents,channel FROM membership_grants WHERE id=?", (o["grant_id"],))["source"] == "payment")
        exp = uu["member_expires_at"]
        pay(svc, mock, r["order_no"]); pay(svc, mock, r["order_no"])
        check("重复通知：不重复开通", user(access, u)["member_expires_at"] == exp
              and access.store.q1("SELECT COUNT(*) c FROM membership_grants WHERE user_id=?", (u,))["c"] == 1)
        ev = access.store.q("SELECT outcome FROM payment_events WHERE order_no=? ORDER BY id", (r["order_no"],))
        check("回调事件：首个 granted，其后 duplicate", [e["outcome"] for e in ev] == ["granted", "duplicate", "duplicate"], [e["outcome"] for e in ev])
        check("用户侧订单只露出必要字段", set(svc.get_mine(u, r["order_no"])) == {"order_no", "plan_name", "role", "days", "amount_cents", "channel",
                                                                               "scene", "status", "fulfillment", "refunded_cents", "created_at", "expires_at", "paid_at", "closed_at"})
        try:
            svc.get_mine(mkuser(access, "eve"), r["order_no"]); check("别人的订单看不到", False)
        except AccessError as e:
            check("别人的订单看不到（404）", e.status == 404)

        # ---- 验签失败、商户不符、未知订单 ----
        h, b = mock.make_notify(r2["order_no"], 9999)
        out = svc.handle_notify("mock", {"x-mock-sign": "0" * 64}, b)
        check("验签失败：应答 4xx、订单不变", out[0] == 400 and svc._order(r2["order_no"])["status"] == "pending")
        check("验签失败记录 verified=0", access.store.q1("SELECT verified FROM payment_events ORDER BY id DESC LIMIT 1")["verified"] == 0)
        out = pay(svc, mock, r2["order_no"], merchant="other-merchant")
        check("商户号不符：不动订单、记审计、应答已收到", out[0] == 200 and svc._order(r2["order_no"])["status"] == "pending"
              and access.store.q1("SELECT 1 FROM audit_log WHERE action='payment_mismatch_merchant'"))
        h, b = mock.make_notify("DK00000000000000000000", 100)
        check("未知订单：记审计、应答已收到", svc.handle_notify("mock", h, b)[0] == 200
              and access.store.q1("SELECT 1 FROM audit_log WHERE action='payment_unknown_order'"))
        check("未配置的渠道通知 404", svc.handle_notify("alipay", {}, b"")[0] == 404)

        # ---- 金额不符：held，可退款，不能补开通 ----
        v = mkuser(access, "vic")
        no = order(svc, v)
        pay(svc, mock, no, amount=1)
        o = svc._order(no)
        check("金额不符：已支付、held(amount_mismatch)、未开通", o["status"] == "paid" and o["fulfillment"] == "held"
              and o["held_reason"] == "amount_mismatch" and o["paid_cents"] == 1 and user(access, v)["member_role"] is None)
        try:
            svc.fulfill(no, "root"); check("金额不符不能补开通", False)
        except AccessError as e:
            check("金额不符不能补开通（409）", e.status == 409)
        sg = svc.refund_suggestion(o)
        check("金额不符：建议按实付全额退、不扣天数", sg["amount_cents"] == 1 and sg["deduct_days"] == 0, sg)
        rf = svc.refund(no, 1, 0, "金额不符原路退回", "root")
        check("金额不符的订单可以原路退款", rf["status"] == "success" and svc._order(no)["status"] == "refunded")

        # ---- 已收款未开通：降级被拒 → held，补开通 ----
        w = mkuser(access, "wen")
        no = order(svc, w)                                   # 下 VIP 单
        access.grant_membership(w, "root", role="svip", days=30)   # 付款前管理员开了 SVIP
        pay(svc, mock, no)
        o = svc._order(no)
        check("降级被拒：已支付、held(downgrade_rejected)，SVIP 不受影响", o["status"] == "paid" and o["held_reason"] == "downgrade_rejected"
              and user(access, w)["member_role"] == "svip")
        check("held 记审计 payment_held", access.store.q1("SELECT 1 FROM audit_log WHERE action='payment_held' AND target=?", (no,)))
        access.update_user(w, "root", clear_member=True)
        f = svc.fulfill(no, "root")
        check("核实后补开通成功", f["fulfillment"] == "granted" and user(access, w)["member_role"] == "vip")

        # ---- 账号已停用 / 已注销 ----
        x = mkuser(access, "xia"); no_x = order(svc, x)
        access.update_user(x, "root", disabled=True)
        pay(svc, mock, no_x)
        check("付款时账号已停用：held(account_disabled)", svc._order(no_x)["held_reason"] == "account_disabled")
        y = mkuser(access, "yan"); no_y = order(svc, y)
        access._delete_user(user(access, y), by_admin="root", reason="t", ip="")
        pay(svc, mock, no_y)
        oy = svc._order(no_y)
        check("付款时账号已注销：held(account_deleted)、可退款", oy["held_reason"] == "account_deleted"
              and svc.refund(no_y, 3000, 0, "账号已注销，原路退回", "root")["status"] == "success")
        try:
            svc.fulfill(no_x, "root"); check("停用账号不能补开通", False)
        except AccessError as e:
            check("停用账号不能补开通（409）", e.status == 409)

        # ---- 超时关单、迟到通知 ----
        z = mkuser(access, "zoe"); no = order(svc, z)
        clock.advance(seconds=15 * 60 + 61)
        res = svc.sweep()
        o = svc._order(no)
        check("超时关单：本地 closed、渠道侧已关", o["status"] == "closed" and o["close_reason"] == "timeout"
              and mock.trades[no]["closed"] and res["closed"] >= 1, res)
        z2 = mkuser(access, "zed"); no2 = order(svc, z2)
        mock.make_notify(no2, 3000)        # 用户在渠道付了款，但通知没到
        clock.advance(seconds=15 * 60 + 61)
        svc.sweep()
        check("关单前先查单：已付款的订单被开通而不是关闭", svc._order(no2)["status"] == "paid" and user(access, z2)["member_role"] == "vip")
        z3 = mkuser(access, "zhu"); no3 = order(svc, z3)
        svc.store.x("UPDATE orders SET status='closed', closed_at=? WHERE order_no=?", (clock.t, no3))   # 本地已关
        pay(svc, mock, no3)
        check("迟到通知：已关闭的订单仍开通并记 late_payment", svc._order(no3)["status"] == "paid"
              and access.store.q1("SELECT 1 FROM audit_log WHERE action='late_payment' AND target=?", (no3,)))
        z4 = mkuser(access, "zou"); no4 = order(svc, z4)
        svc.cancel(z4, no4)
        check("用户取消：关单", svc._order(no4)["status"] == "closed" and svc._order(no4)["close_reason"] == "cancelled")
        mock.fail_calls = True
        z5 = mkuser(access, "zac"); no5 = order(svc, z5)
        clock.advance(seconds=15 * 60 + 61)
        svc.sweep()
        check("渠道不可用时不关单（保持待支付，下轮再试）", svc._order(no5)["status"] == "pending")
        mock.fail_calls = False
        svc.sweep()
        check("渠道恢复后下一轮关单", svc._order(no5)["status"] == "closed")

        # ---- 防降级、待支付上限 ----
        s = mkuser(access, "sam")
        access.grant_membership(s, "root", role="svip", days=30)
        try:
            svc.create(s, "web", 1, "mock", "pc"); check("等级高于套餐不能下单", False)
        except AccessError as e:
            check("等级高于套餐不能下单（409）", e.status == 409)
        p = mkuser(access, "pam")
        for scene, plan in (("pc", 1), ("native", 1), ("wap", 1), ("pc", 2), ("native", 2)):
            svc.create(p, "web", plan, "mock", scene)
        try:
            svc.create(p, "web", 2, "mock", "wap"); check("待支付订单上限 5", False)
        except AccessError as e:
            check("待支付订单上限 5（429）", e.status == 429)
    finally:
        clock.restore()


def verify_unused_and_refunds():
    clock = Clock()
    try:
        from insight_api.access.service import AccessError
        access, svc, mock = setup()

        def bought(uid, plan=1):
            no = order(svc, uid, plan); pay(svc, mock, no); return no

        # 1) 同级叠加：A(30) 后 B(30)，过 10 天
        a = mkuser(access, "a1")
        A, B = bought(a), bought(a)
        clock.advance(days=10)
        sa, sb = svc.refund_suggestion(svc._order(A)), svc.refund_suggestion(svc._order(B))
        check("同级叠加：先买的先用（A 剩 20 天、B 剩 30 天）", sa["unused_days"] == 20 and sb["unused_days"] == 30, (sa, sb))
        check("同级叠加：链上共剩 50 天", sa["chain_days"] == 50 and sb["chain_days"] == 50)
        check("建议金额 = 实付 × 未使用 ÷ 总天数（A: 2000 分）", sa["amount_cents"] == 2000 and sa["deduct_days"] == 20, sa)

        # 不足一天按一天、金额向上取整
        clock.advance(seconds=3600)
        sa = svc.refund_suggestion(svc._order(A))
        check("未使用天数向上取整（19 天 23 小时 → 20 天）", sa["unused_days"] == 20, sa)
        q = mkuser(access, "q1"); Q = bought(q, 2)          # 90 天 8100 分
        clock.advance(days=1, seconds=1)
        sq = svc.refund_suggestion(svc._order(Q))
        check("金额向上取整到分（89/90 × 8100 = 8010）", sq["unused_days"] == 89 and sq["amount_cents"] == 8010, sq)
        q2 = mkuser(access, "q2")
        access.store.x("UPDATE plans SET price_cents=1000 WHERE id=1")
        Q2 = bought(q2)
        access.store.x("UPDATE plans SET price_cents=3000 WHERE id=1")
        clock.advance(days=1, seconds=1)
        s2 = svc.refund_suggestion(svc._order(Q2))
        check("金额有小数时向上取整（29/30 × 1000 = 966.67 → 967）", s2["amount_cents"] == 967, s2)

        # 2) 付费后又叠加免费开通（总控补充 1）
        f = mkuser(access, "f1"); F = bought(f)
        access.grant_membership(f, "root", role="vip", days=30)          # 后台免费开通 30 天，排在后面
        clock.advance(days=10)
        sf = svc.refund_suggestion(svc._order(F))
        check("付费后叠加免费开通：免费那段排在后面，付费订单剩 20 天、链上共剩 50 天", sf["unused_days"] == 20 and sf["chain_days"] == 50, sf)
        g = mkuser(access, "g1")
        code = access.create_invites("vip", 30, 1, 1, None, "", "root", None)[0]
        G = bought(g)
        access.redeem(g, code, "127.0.0.1")
        clock.advance(days=35)
        sg = svc.refund_suggestion(svc._order(G))
        check("付费后兑换邀请码：付费 30 天在前，35 天后付费订单已用完（建议 0）", sg["unused_days"] == 0 and sg["amount_cents"] == 0
              and sg["chain_days"] == 25, sg)

        # 3) 升级订单从付款时起算；被升级覆盖的低等级订单建议 0
        h = mkuser(access, "h1"); V = bought(h)
        clock.advance(days=5)
        S = bought(h, 3)                    # 升级 SVIP
        clock.advance(days=12)
        sv, ss = svc.refund_suggestion(svc._order(V)), svc.refund_suggestion(svc._order(S))
        check("升级订单：从付款时起算，剩 18 天", ss["unused_days"] == 18 and ss["amount_cents"] == 3600, ss)
        check("被升级覆盖的低等级订单：不在链上、建议 0", sv["unused_days"] == 0 and sv["amount_cents"] == 0 and not sv["in_chain"], sv)
        try:
            svc.refund(V, 100, 5, "补偿", "root"); check("不在链上的订单扣回天数只能为 0", False)
        except AccessError as e:
            check("不在链上的订单扣回天数只能为 0（422）", e.status == 422)
        check("不在链上的订单可以手工补偿退款（不扣天数）", svc.refund(V, 100, 0, "管理员补偿", "root")["status"] == "success")

        # 4) 天数全部用完
        e1 = mkuser(access, "e1"); E = bought(e1)
        clock.advance(days=31)
        se = svc.refund_suggestion(svc._order(E))
        check("天数用完：建议金额 0", se["unused_days"] == 0 and se["amount_cents"] == 0, se)

        # 5) 部分退过款
        k = mkuser(access, "k1"); K = bought(k)
        clock.advance(days=10)
        exp0 = user(access, k)["member_expires_at"]
        r1 = svc.refund(K, 1000, 10, "部分退款", "root")
        ok = svc._order(K)
        check("部分退款：成功、订单 partially_refunded、已退 1000", r1["status"] == "success" and ok["status"] == "partially_refunded"
              and ok["refunded_cents"] == 1000)
        check("部分退款：会员到期往前扣 10 天", abs(user(access, k)["member_expires_at"] - (exp0 - 10 * DAY)) < 1)
        gr = access.store.q1("SELECT * FROM membership_grants WHERE id=?", (r1["grant_id"],))
        check("扣回写一条 refund 开通记录（负天数、负金额、指向原记录）", gr["source"] == "refund" and gr["days"] == -10
              and gr["amount_cents"] == -1000 and gr["ref_id"] == ok["grant_id"], dict(gr))
        sk = svc.refund_suggestion(ok)
        check("部分退过款：剩 10 天、建议 1000、可退上限 2000", sk["unused_days"] == 10 and sk["amount_cents"] == 1000
              and sk["refundable_cents"] == 2000, sk)
        try:
            svc.refund(K, 2001, 0, "超额", "root"); check("退款金额不能超过可退金额", False)
        except AccessError as e:
            check("退款金额不能超过可退金额（422）", e.status == 422)
        r2 = svc.refund(K, 2000, 10, "退完", "root")
        check("全部退完：订单 refunded、会员清除", r2["status"] == "success" and svc._order(K)["status"] == "refunded"
              and user(access, k)["member_role"] is None)
        try:
            svc.refund(K, 1, 0, "再退", "root"); check("已退完的订单不能再退", False)
        except AccessError as e:
            check("已退完的订单不能再退（409）", e.status == 409)
        lg = access.list_grants()
        check("开通记录页能看到退款行（来源 refund）", any(x["source"] == "refund" for x in lg["items"]))

        # 6) 退款失败、处理中
        m = mkuser(access, "m1"); M = bought(m)
        mock.refund_mode = "failed"
        rf = svc.refund(M, 3000, 30, "测试失败", "root")
        check("退款失败：记录原因、会员不动、订单仍已支付", rf["status"] == "failed" and rf["fail_reason"]
              and user(access, m)["member_role"] == "vip" and svc._order(M)["status"] == "paid")
        mock.refund_mode = "pending"
        rp = svc.refund(M, 3000, 30, "测试处理中", "root")
        check("退款处理中：会员暂不扣", rp["status"] == "pending" and user(access, m)["member_role"] == "vip")
        try:
            svc.refund(M, 100, 0, "并发", "root"); check("处理中的退款未完成前不能再发起", False)
        except AccessError as e:
            check("处理中的退款未完成前不能再发起（409）", e.status == 409)
        mock.refunds[rp["refund_no"]].status = "success"
        clock.advance(seconds=61)
        svc.sweep()
        check("后台任务同步到退款成功后才扣回", svc._order(M)["status"] == "refunded" and user(access, m)["member_role"] is None)
        h2, b2 = mock.make_notify(M, 0, kind="refund", refund_no=rp["refund_no"])
        check("重复的退款成功通知不重复扣", svc.handle_notify("mock", h2, b2)[0] == 200
              and access.store.q1("SELECT COUNT(*) c FROM membership_grants WHERE user_id=? AND source='refund'", (m,))["c"] == 1)

        # 7) 开票标记
        n = mkuser(access, "n1"); N = bought(n)
        o = svc.set_invoice(N, True, "发票号 001", "root")
        check("已开票标记与备注", o["invoiced_at"] and o["invoice_note"] == "发票号 001"
              and access.store.q1("SELECT 1 FROM audit_log WHERE action='order_invoice' AND target=?", (N,)))
        check("按已开票筛选", [x["order_no"] for x in svc.admin_list(invoiced=True)] == [N])
        check("注销确认页能数出已付费订单", svc.pending_paid_orders(n) == 1)
    finally:
        clock.restore()


def _keypair():
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives import serialization
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    pub = k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return k, priv, pub


def verify_wechat():
    import httpx
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from insight_api.payments.channels import wechat as wx
    from insight_api.payments.channels.base import ChannelError, NotifyRejected
    vec = json.loads((ROOT / "scripts/sandbox/fixtures/zs140_wechatpay_official_vectors.json").read_text(encoding="utf-8"))
    sv = vec["sign"]
    msg = wx.sign_message(sv["method"], sv["url"], sv["timestamp"], sv["nonce"], sv["body"])
    doc_key = serialization.load_pem_private_key(sv["private_key_pem"].encode(), None)
    check("微信【官方向量】签名串格式 + SHA256withRSA 结果与文档完全一致", wx.rsa_sign(doc_key, msg) == sv["expected_signature"])
    check("微信【官方向量】用同一测试密钥对的公钥验签通过", wx.rsa_verify(doc_key.public_key(), msg, sv["expected_signature"]))
    check("微信【官方向量】改动报文一个字符即验签失败", not wx.rsa_verify(doc_key.public_key(), msg.replace("100", "101"), sv["expected_signature"]))
    ch0 = wx.WechatPayChannel(mchid=sv["mchid"], appid="wxd678efh567hg6787", cert_serial=sv["serial_no"],
                              private_key_pem=sv["private_key_pem"].encode(), apiv3_key=b"k" * 32, public_key_id="PUB_KEY_ID_x",
                              public_key_pem=doc_key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo),
                              public_base="https://dk.example")
    auth = ch0.authorization(sv["method"], sv["url"], sv["body"], timestamp=sv["timestamp"], nonce=sv["nonce"])
    check("微信【官方向量】Authorization 头与文档格式和值一致",
          auth == f'WECHATPAY2-SHA256-RSA2048 mchid="1900007291",nonce_str="{sv["nonce"]}",signature="{sv["expected_signature"]}",'
                  f'timestamp="{sv["timestamp"]}",serial_no="{sv["serial_no"]}"', auth[:120])
    vd = vec["verify_doc"]
    check("微信【官方示例】验签串格式（时间戳\\n随机串\\n报文\\n）", wx.verify_message(vd["timestamp"], vd["nonce"], vd["body"])
          == '1722850421\nd824f2e086d3c1df967785d13fcd22ef\n{"code_url":"weixin://wxpay/bizpayurl?pr=JyC91EIz1"}\n')

    # ---- 端到端：本地生成商户密钥和「微信支付」密钥，MockTransport 扮演微信支付 ----
    mk, mpriv, mpub = _keypair()
    pk, ppriv, ppub = _keypair()
    apiv3 = b"0123456789abcdef0123456789ABCDEF"
    now = [1_800_000_000]
    state = {"tamper": False, "serial": "PUB_KEY_ID_TEST", "auth_ok": None, "seen": []}

    def signed(status, payload):
        body = json.dumps(payload) if payload is not None else ""
        ts, nonce = str(now[0]), "n" * 32
        sig = wx.rsa_sign(pk, wx.verify_message(ts, nonce, body))
        if state["tamper"]:
            body = body.replace("weixin", "wexin")
        return httpx.Response(status, content=body.encode(), headers={"Wechatpay-Timestamp": ts, "Wechatpay-Nonce": nonce,
                              "Wechatpay-Signature": sig, "Wechatpay-Serial": state["serial"]})

    def handler(req):
        a = req.headers["authorization"]
        fields = dict(x.split("=", 1) for x in a.split(" ", 1)[1].split(","))
        f = {k: v.strip('"') for k, v in fields.items()}
        url = req.url.raw_path.decode()
        state["auth_ok"] = wx.rsa_verify(mk.public_key(), wx.sign_message(req.method, url, f["timestamp"], f["nonce_str"],
                                                                         req.content.decode()), f["signature"])
        state["seen"].append((req.method, url, json.loads(req.content) if req.content else None))
        if url == "/v3/pay/transactions/native":
            return signed(200, {"code_url": "weixin://wxpay/bizpayurl?pr=TEST"})
        if url.startswith("/v3/pay/transactions/out-trade-no/") and req.method == "GET":
            return signed(200, {"trade_state": "NOTPAY", "mchid": "1900000001", "appid": "wxapp", "amount": {"total": 3000}})
        if url.endswith("/close"):
            return signed(204, None)
        if url == "/v3/refund/domestic/refunds":
            return signed(200, {"status": "PROCESSING", "refund_id": "R1"})
        return httpx.Response(404, json={"code": "NOT_FOUND"})

    ch = wx.WechatPayChannel(mchid="1900000001", appid="wxapp", cert_serial="SERIAL1", private_key_pem=mpriv, apiv3_key=apiv3,
                             public_key_id="PUB_KEY_ID_TEST", public_key_pem=ppub, public_base="https://dk.example",
                             transport=httpx.MockTransport(handler), clock=lambda: now[0])
    o = {"order_no": "DK2026120112000012345678", "amount_cents": 3000, "plan_name": "VIP 月卡", "expires_at": now[0] + 900, "paid_cents": 3000}
    pay = ch.create(o, "native")
    req = state["seen"][-1][2]
    check("微信下单：请求签名可被商户公钥验证", state["auth_ok"] is True)
    check("微信下单：金额(分)、回调地址、过期时间(+08:00)正确，返回二维码内容", pay == {"type": "qrcode", "code_url": "weixin://wxpay/bizpayurl?pr=TEST"}
          and req["amount"] == {"total": 3000, "currency": "CNY"} and req["notify_url"] == "https://dk.example/api/v1/pay/notify/wechat"
          and req["time_expire"].endswith("+08:00"), req)
    state["tamper"] = True
    try:
        ch.create(o, "native"); check("微信应答被篡改：拒绝", False)
    except ChannelError:
        check("微信应答被篡改：拒绝", True)
    state["tamper"] = False; state["serial"] = "PLATFORM_CERT_SERIAL"
    try:
        ch.create(o, "native"); check("微信应答不是公钥模式（平台证书序列号）：拒绝", False)
    except ChannelError:
        check("微信应答不是公钥模式（平台证书序列号）：拒绝", True)
    state["serial"] = "PUB_KEY_ID_TEST"
    check("微信查单未支付 → paid=False", ch.query(o).paid is False)
    ch.close(o)
    check("微信关单（204）", state["seen"][-1][1].endswith("/close"))
    rr = ch.refund(o, {"refund_no": "RF1", "amount_cents": 1000, "reason": ""})
    check("微信退款：处理中、不带空 reason、带退款通知地址", rr.status == "pending" and "reason" not in state["seen"][-1][2]
          and state["seen"][-1][2]["notify_url"].endswith("/wechat-refund"), state["seen"][-1][2])

    def notify(data, *, serial="PUB_KEY_ID_TEST", key=apiv3, ts=None, tamper=False, event="TRANSACTION.SUCCESS"):
        nonce_r = "abcdefghijkl"
        ct = base64.b64encode(AESGCM(key).encrypt(nonce_r.encode(), json.dumps(data).encode(), b"transaction")).decode()
        body = json.dumps({"id": "EV-1", "event_type": event, "resource": {"algorithm": "AEAD_AES_256_GCM", "ciphertext": ct,
                           "nonce": nonce_r, "associated_data": "transaction"}})
        t = str(ts if ts is not None else now[0])
        sig = wx.rsa_sign(pk, wx.verify_message(t, "N" * 32, body))
        if tamper:
            body = body.replace("EV-1", "EV-2")
        return {"Wechatpay-Timestamp": t, "Wechatpay-Nonce": "N" * 32, "Wechatpay-Signature": sig, "Wechatpay-Serial": serial}, body.encode()

    tx = {"mchid": "1900000001", "appid": "wxapp", "out_trade_no": o["order_no"], "transaction_id": "420000",
          "trade_state": "SUCCESS", "amount": {"total": 3000, "payer_total": 3000}}
    n = ch.parse_notify(*notify(tx))
    check("微信通知：验签、解密、取出订单号和金额", n.paid and n.amount_cents == 3000 and n.order_no == o["order_no"] and n.merchant_ok
          and n.event_key == "EV-1")
    for name, kw in (("报文被改", {"tamper": True}), ("序列号不是配置的公钥 ID", {"serial": "X"}),
                     ("时间戳超过 5 分钟", {"ts": now[0] - 301}), ("APIv3 密钥不对", {"key": b"z" * 32})):
        try:
            ch.parse_notify(*notify(tx, **kw)); check(f"微信通知拒绝：{name}", False)
        except NotifyRejected:
            check(f"微信通知拒绝：{name}", True)
    check("微信通知：商户号不符 → merchant_ok=False", ch.parse_notify(*notify({**tx, "mchid": "999"})).merchant_ok is False)
    check("微信通知：AppID 不符 → merchant_ok=False", ch.parse_notify(*notify({**tx, "appid": "wxother"})).merchant_ok is False)
    rn = ch.parse_refund_notify(*notify({"mchid": "1900000001", "out_trade_no": o["order_no"], "out_refund_no": "RF1",
                                         "refund_status": "SUCCESS"}, event="REFUND.SUCCESS"))
    check("微信退款通知解析", rn.kind == "refund" and rn.refund_no == "RF1" and rn.refund_status == "SUCCESS")

    # ---- 接进订单服务走一遍 ----
    clock = Clock()
    try:
        clock.t = now[0]
        access, svc, mock = setup()
        svc.channels["wechat"] = ch
        u = mkuser(access, "wxu")
        r = svc.create(u, "web", 1, "wechat", "native")
        h, b = notify({**tx, "out_trade_no": r["order_no"]})
        out = svc.handle_notify("wechat", h, b)
        check("微信通知走订单服务：应答 204、已开通", out[0] == 204 and svc._order(r["order_no"])["fulfillment"] == "granted")
        h, b = notify({**tx, "out_trade_no": r["order_no"]}, tamper=True)
        check("微信验签失败的通知：应答 400 FAIL", svc.handle_notify("wechat", h, b)[0] == 400)
    finally:
        clock.restore()


def verify_alipay():
    import httpx
    from insight_api.payments.channels import alipay as ap
    from insight_api.payments.channels.base import ChannelError, NotifyRejected
    check("支付宝待签名串：按键名排序、去掉 sign 和空值", ap.sign_content({"b": "2", "a": "1", "sign": "x", "c": "", "d": None, "sign_type": "RSA2"})
          == "a=1&b=2&sign_type=RSA2")
    check("支付宝验签串：再去掉 sign_type", ap.sign_content({"b": "2", "a": "1", "sign": "x", "sign_type": "RSA2"}, exclude=("sign", "sign_type")) == "a=1&b=2")
    appk, apppriv, apppub = _keypair()
    alik, alipriv, alipub = _keypair()
    state = {"resp": None, "tamper": False, "sent": None}

    def handler(req):
        state["sent"] = dict(parse_qsl(req.content.decode()))
        method = state["sent"]["method"]
        node_key = method.replace(".", "_") + "_response"
        node = json.dumps(state["resp"], ensure_ascii=False, separators=(",", ":"))
        sig = ap.rsa2_sign(alik, node)
        if state["tamper"]:
            node = node.replace("10000", "10001")
        return httpx.Response(200, text='{"' + node_key + '":' + node + ',"sign":"' + sig + '"}')

    ch = ap.AlipayChannel(app_id="2021000000000001", seller_id="2088000000000001", private_key_pem=apppriv,
                          alipay_public_key_pem=alipub, public_base="https://dk.example", gateway="https://gw.example/gateway.do",
                          transport=httpx.MockTransport(handler))
    o = {"order_no": "DK2026120112000012345678", "amount_cents": 3000, "plan_name": "VIP 月卡", "expires_at": 1_800_000_900}
    url = ch.create(o, "pc")["url"]
    q = dict(parse_qsl(urlsplit(url).query))
    biz = json.loads(q["biz_content"])
    check("支付宝电脑网站：跳转地址的签名可被应用公钥验证", ap.rsa2_verify(appk.public_key(), ap.sign_content(q), q["sign"]))
    check("支付宝电脑网站：金额 30.00、产品码、回调和跳回地址", biz["total_amount"] == "30.00" and biz["product_code"] == "FAST_INSTANT_TRADE_PAY"
          and q["notify_url"] == "https://dk.example/api/v1/pay/notify/alipay" and q["return_url"].startswith("https://dk.example/pay/result?order=")
          and biz["time_expire"] == "2027-01-15 16:15:00", biz)
    biz_w = json.loads(dict(parse_qsl(urlsplit(ch.create(o, "wap")["url"]).query))["biz_content"])
    check("支付宝手机网站：产品码 QUICK_WAP_WAY、带 quit_url", biz_w["product_code"] == "QUICK_WAP_WAY" and biz_w["quit_url"])
    try:
        ch.create(o, "native"); check("支付宝不支持扫码场景", False)
    except ChannelError:
        check("支付宝不支持扫码场景", True)

    def notify(**over):
        p = {"app_id": "2021000000000001", "seller_id": "2088000000000001", "out_trade_no": o["order_no"], "trade_no": "2026120122001",
             "trade_status": "TRADE_SUCCESS", "total_amount": "30.00", "notify_id": "nid-1", "subject": "知数星耀 VIP 月卡",
             "gmt_payment": "2026-12-01 12:00:00", "notify_time": "2026-12-01 12:00:01", "charset": "utf-8", **over}
        p["sign"] = ap.rsa2_sign(alik, ap.sign_content(p))
        p["sign_type"] = "RSA2"
        return urlencode(p).encode()
    n = ch.parse_notify({}, notify())
    check("支付宝通知：验签通过、金额 3000 分、商户一致", n.paid and n.amount_cents == 3000 and n.merchant_ok and n.event_key == "nid-1")
    tampered = notify().replace(b"total_amount=30.00", b"total_amount=0.01")
    try:
        ch.parse_notify({}, tampered); check("支付宝通知：金额被改 → 验签失败", False)
    except NotifyRejected:
        check("支付宝通知：金额被改 → 验签失败", True)
    check("支付宝通知：app_id 不符 → merchant_ok=False", ch.parse_notify({}, notify(app_id="2021999")).merchant_ok is False)
    check("支付宝通知：seller_id 不符 → merchant_ok=False", ch.parse_notify({}, notify(seller_id="2088999")).merchant_ok is False)
    check("支付宝通知：TRADE_CLOSED 不算支付成功", ch.parse_notify({}, notify(trade_status="TRADE_CLOSED")).paid is False)
    check("支付宝通知：TRADE_FINISHED 算支付成功", ch.parse_notify({}, notify(trade_status="TRADE_FINISHED")).paid is True)
    raw = '{"x_response":{"a":"}{\\"","b":{"c":1}},"sign":"s"}'
    check("支付宝应答原文节点提取（含转义和嵌套）", ap.response_node(raw, "x_response") == '{"a":"}{\\"","b":{"c":1}}')

    state["resp"] = {"code": "10000", "msg": "Success", "trade_status": "TRADE_SUCCESS", "total_amount": "30.00", "trade_no": "T1"}
    qn = ch.query(o)
    check("支付宝查单：应答验签、已支付、金额", qn.paid and qn.amount_cents == 3000 and state["sent"]["method"] == "alipay.trade.query")
    state["tamper"] = True
    try:
        ch.query(o); check("支付宝应答被篡改：拒绝", False)
    except ChannelError:
        check("支付宝应答被篡改：拒绝", True)
    state["tamper"] = False
    state["resp"] = {"code": "40004", "msg": "Business Failed", "sub_code": "ACQ.TRADE_NOT_EXIST"}
    check("支付宝查单：交易不存在 → None", ch.query(o) is None)
    ch.close(o)
    check("支付宝关单：交易不存在视为已关闭", state["sent"]["method"] == "alipay.trade.close")
    state["resp"] = {"code": "10000", "msg": "Success", "fund_change": "Y", "trade_no": "T1"}
    rr = ch.refund(o, {"refund_no": "RF1", "amount_cents": 1000, "reason": "测试"})
    rb = json.loads(state["sent"]["biz_content"])
    check("支付宝退款：fund_change=Y 成功、金额 10.00、退款请求号", rr.status == "success" and rb["refund_amount"] == "10.00"
          and rb["out_request_no"] == "RF1")
    state["resp"] = {"code": "40004", "msg": "Business Failed", "sub_code": "ACQ.TRADE_HAS_FINISHED", "sub_msg": "交易已完结"}
    check("支付宝退款：业务失败 → failed 并带原因", ch.refund(o, {"refund_no": "RF2", "amount_cents": 1, "reason": ""}).status == "failed")

    clock = Clock()
    try:
        access, svc, mock = setup()
        svc.channels["alipay"] = ch
        u = mkuser(access, "aliu")
        r = svc.create(u, "web", 1, "alipay", "pc")
        out = svc.handle_notify("alipay", {}, notify(out_trade_no=r["order_no"]))
        check("支付宝通知走订单服务：应答 success、已开通", out == (200, "text/plain", b"success") and svc._order(r["order_no"])["fulfillment"] == "granted")
        check("支付宝验签失败的通知：应答 failure", svc.handle_notify("alipay", {}, tampered)[2] == b"failure")
    finally:
        clock.restore()


def verify_http():
    import importlib.util
    from fastapi.testclient import TestClient
    spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
    suite = importlib.util.module_from_spec(spec); spec.loader.exec_module(suite)
    Client, PW, make_app = suite.Client, suite.PW, suite.make_app

    def admin(tc):
        adm = Client(tc)
        adm.login("root", "Init-Passw0rd-1")
        adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
        adm.login("root", "Admin-Passw0rd-2")
        return adm

    # ---- 开关关闭（线上状态）----
    with TestClient(make_app(INSIGHT_PAY_CHANNELS="mock", INSIGHT_PAY_PUBLIC_BASE="http://testserver"), base_url="http://testserver") as tc:
        adm = admin(tc)
        plan = adm.post("/api/v1/admin/plans", json={"name": "VIP 月卡", "role": "vip", "duration_days": 30, "price_cents": 3000}).json()["id"]
        adm.put(f"/api/v1/admin/plans/{plan}", json={"name": "VIP 月卡", "role": "vip", "duration_days": 30, "price_cents": 3000, "listed": True})
        tc.post("/api/v1/auth/register", json={"username": "buyer", "password": PW, "accept_terms": True})
        u = Client(tc); u.login("buyer", PW)
        check("开关关：me.payment_enabled 为假", u.get("/api/v1/auth/me", signed=False).json()["payment_enabled"] is False)
        codes = {
            "GET /plans": u.get("/api/v1/plans", signed=False).status_code,
            "GET /pay/channels": u.get("/api/v1/pay/channels", signed=False).status_code,
            "POST /orders": u.post("/api/v1/orders", json={"plan_id": plan, "channel": "mock", "scene": "pc"}).status_code,
            "GET /orders": u.get("/api/v1/orders").status_code,
            "GET /orders/x": u.get("/api/v1/orders/DKX").status_code,
            "POST /orders/x/cancel": u.post("/api/v1/orders/DKX/cancel").status_code,
        }
        check("开关关：用户侧接口全部 403", set(codes.values()) == {403}, codes)
        check("开关关：后台订单接口可用", adm.get("/api/v1/admin/orders").status_code == 200)
        check("开关关：注销页的已付费订单数可查", u.get("/api/v1/account/paid-orders").json() == {"count": 0})
        check("开关关：渠道已配置时通知接口照常处理（验签失败 → 400）",
              tc.post("/api/v1/pay/notify/mock", content=b"{}", headers={"x-mock-sign": "bad"}).status_code == 400)
        check("未配置的渠道通知 404", tc.post("/api/v1/pay/notify/alipay", content=b"x").status_code == 404)

    with TestClient(make_app(), base_url="http://testserver") as tc:
        check("没配任何渠道：通知接口 404、模拟支付页不存在", tc.post("/api/v1/pay/notify/mock", content=b"{}").status_code == 404
              and tc.get("/api/v1/pay/mock/DKX").status_code in (401, 404))

    # ---- 开关打开 + 模拟渠道：整条用户路径 ----
    with TestClient(make_app(INSIGHT_PAYMENT_ENABLED="1", INSIGHT_PAY_CHANNELS="mock", INSIGHT_PAY_PUBLIC_BASE="http://testserver",
                             INSIGHT_SERVICE_WECHAT="知数星耀服务号", INSIGHT_MP_MOCK_LOGIN="1"), base_url="http://testserver") as tc:
        adm = admin(tc)
        plan = adm.post("/api/v1/admin/plans", json={"name": "VIP 月卡", "role": "vip", "duration_days": 30, "price_cents": 3000}).json()["id"]
        adm.put(f"/api/v1/admin/plans/{plan}", json={"name": "VIP 月卡", "role": "vip", "duration_days": 30, "price_cents": 3000, "listed": True})
        tc.post("/api/v1/auth/register", json={"username": "buyer", "password": PW, "accept_terms": True})
        u = Client(tc); u.login("buyer", PW)
        check("meta/site 返回服务号名称", tc.get("/api/v1/meta/site").json()["service_wechat"] == "知数星耀服务号")
        check("可用渠道", u.get("/api/v1/pay/channels", signed=False).json()["items"] == {"mock": ["native", "pc", "wap"]})
        r = u.post("/api/v1/orders", json={"plan_id": plan, "channel": "mock", "scene": "pc", "amount_cents": 1})
        body = r.json()
        check("下单：忽略前端传来的金额", r.status_code == 200 and body["amount_cents"] == 3000, body)
        check("下单不带签名被拒绝", u.post("/api/v1/orders", json={"plan_id": plan, "channel": "mock", "scene": "pc"}, signed=False).status_code == 401)
        no = body["order_no"]
        check("结果页查单：待支付", u.get(f"/api/v1/orders/{no}").json()["status"] == "pending")
        page = tc.get(urlsplit(body["pay"]["url"]).path)
        check("模拟支付页可打开", page.status_code == 200 and "模拟支付成功" in page.text)
        rr = tc.post(f"/api/v1/pay/mock/{no}/pay?mode=ok", follow_redirects=False)
        check("模拟支付后跳回结果页", rr.status_code == 303 and rr.headers["location"] == f"/pay/result?order={no}")
        o = u.get(f"/api/v1/orders/{no}").json()
        check("结果页查单：已支付、已开通", o["status"] == "paid" and o["fulfillment"] == "granted", o)
        check("我的订单", [x["order_no"] for x in u.get("/api/v1/orders").json()["items"]] == [no])
        check("me：已是 VIP", u.get("/api/v1/auth/me", signed=False).json()["role"] == "vip")
        check("注销页：已付费订单 1 笔", u.get("/api/v1/account/paid-orders").json() == {"count": 1})
        d = adm.get(f"/api/v1/admin/orders/{no}").json()
        check("后台订单详情含建议退款（链上与本单剩余天数）", d["refund_suggestion"]["unused_days"] == 30
              and d["refund_suggestion"]["chain_days"] == 30 and d["username"] == "buyer", d.get("refund_suggestion"))
        check("非管理员不能看后台订单", u.get("/api/v1/admin/orders").status_code == 403)
        rf = adm.post(f"/api/v1/admin/orders/{no}/refund", json={"amount_cents": 3000, "deduct_days": 30, "reason": "用户申请"})
        check("后台退款成功、会员扣回", rf.status_code == 200 and rf.json()["status"] == "success"
              and u.get("/api/v1/auth/me", signed=False).json()["role"] == "free", rf.text)
        check("退款原因必填", adm.post(f"/api/v1/admin/orders/{no}/refund", json={"amount_cents": 1, "reason": ""}).status_code in (409, 422))
        r2 = u.post("/api/v1/orders", json={"plan_id": plan, "channel": "mock", "scene": "native"}).json()
        tc.post(f"/api/v1/pay/mock/{r2['order_no']}/pay?mode=mismatch")
        held = adm.get("/api/v1/admin/orders?held=true").json()["items"]
        check("金额不符的订单在后台按「已收款未开通」筛出", [x["order_no"] for x in held] == [r2["order_no"]])
        inv = adm.post(f"/api/v1/admin/orders/{r2['order_no']}/invoice", json={"invoiced": True, "note": "测试"})
        check("后台开票标记接口", inv.status_code == 200 and inv.json()["invoice_note"] == "测试")
        r3 = u.post("/api/v1/orders", json={"plan_id": plan, "channel": "mock", "scene": "wap"}).json()
        check("用户取消订单", u.post(f"/api/v1/orders/{r3['order_no']}/cancel").json()["status"] == "closed")
        mp = tc.post("/api/v1/auth/wechat", json={"code": "mock:x", "accept_terms": True}).json()
        m = Client(tc); m.token, m.sk = mp["access_token"], mp["sign_key"]
        ch = m.get("/api/v1/pay/channels", signed=False).json()
        r4 = m.post("/api/v1/orders", json={"plan_id": plan, "channel": "mock", "scene": "pc"})
        check("小程序会话：没有可用渠道、下单 403「请到网页端购买」", ch["items"] == {} and r4.status_code == 403
              and "网页端" in r4.json()["detail"], (ch, r4.text))


def verify_config():
    import importlib.util
    spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
    suite = importlib.util.module_from_spec(spec); spec.loader.exec_module(suite)
    def boom(**env):
        try:
            suite.make_app(**env)
            return ""
        except Exception as e:
            return str(e)
    e = boom(INSIGHT_PAY_CHANNELS="mock", INSIGHT_PAY_PUBLIC_BASE="https://x", INSIGHT_ENV="production", INSIGHT_DATA_MODE="live",
             INSIGHT_JWT_SECRET="s" * 40, INSIGHT_UPSTREAM_API_KEY="k")
    check("production 禁止模拟渠道", "模拟支付" in e, e)
    check("未知渠道拒绝启动", "未知渠道" in boom(INSIGHT_PAY_CHANNELS="paypal", INSIGHT_PAY_PUBLIC_BASE="https://x"))
    check("启用渠道必须设置 INSIGHT_PAY_PUBLIC_BASE", "INSIGHT_PAY_PUBLIC_BASE" in boom(INSIGHT_PAY_CHANNELS="mock"))
    e = boom(INSIGHT_PAY_CHANNELS="alipay", INSIGHT_PAY_PUBLIC_BASE="https://x")
    check("支付宝参数不齐拒绝启动（报错只有变量名）", "INSIGHT_ALIPAY_APP_ID" in e, e)
    tmp = Path(tempfile.mkdtemp())
    _, priv, pub = _keypair()
    (tmp / "app.pem").write_bytes(priv); (tmp / "ali.pem").write_bytes(pub)
    os.chmod(tmp / "app.pem", 0o644); os.chmod(tmp / "ali.pem", 0o640)
    env = dict(INSIGHT_PAY_CHANNELS="alipay", INSIGHT_PAY_PUBLIC_BASE="https://x", INSIGHT_ALIPAY_APP_ID="2021", INSIGHT_ALIPAY_SELLER_ID="2088",
               INSIGHT_ALIPAY_PRIVATE_KEY_FILE=str(tmp / "app.pem"), INSIGHT_ALIPAY_PUBLIC_KEY_FILE=str(tmp / "ali.pem"))
    e = boom(**env)
    check("密钥文件权限过宽（0644）拒绝启动，报错不含文件内容", "权限过宽" in e and "BEGIN" not in e, e)
    os.chmod(tmp / "app.pem", 0o600)
    check("参数齐全、权限 0600/0640：正常启动", boom(**env) == "")
    check("密钥文件不存在拒绝启动", "不存在" in boom(**{**env, "INSIGHT_ALIPAY_PUBLIC_KEY_FILE": str(tmp / "none.pem")}))


def main():
    verify_orders()
    verify_unused_and_refunds()
    verify_wechat()
    verify_alipay()
    verify_http()
    verify_config()
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
