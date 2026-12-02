"""ZS-143 二期验证：代金券（券种、发放、兑换码、下单锁定/核销/释放、退款不退券）、零元开通、结束全员试用、新人券，
以及总控要求的随机次序（锁定后关单、迟到付款、重新报价挂起时券的归属、零元订单重复提交和并发、券加折抵压到 0 以下、
批量发券重复执行、退款组里退款不退券）。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-01_verify_zs143_vouchers.py [--long]
临时 SQLite + 模拟渠道；不连线上。
"""
import importlib.util
import random
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("zs143", ROOT / "scripts/sandbox/2026-12-01_verify_zs143.py")
Z = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Z)
Clock, DAY, mkuser, pay, user, ceil_div, local_close = Z.Clock, Z.DAY, Z.mkuser, Z.pay, Z.user, Z.ceil_div, Z.local_close


def setup():
    """这套检查测的是开通以后的发券和用券：付费开关按打开算（ZS-149 起开关关着时不发券，见 verify_zs149_voucher_gate）。"""
    access, svc, mock, ids = Z.setup()
    access.payment_enabled = True
    return access, svc, mock, ids

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:220]))


def ex(fn):
    try:
        fn()
    except Exception as e:      # noqa: BLE001
        return e
    return None


def vtype(svc, **kw):
    data = {"name": "新人券", "face_cents": 10000, "min_cents": 0, "roles": "", "min_days": 0, "valid_days": 30,
            "per_user": 1, "status": "active", "auto_register": False, **kw}
    return svc.vouchers.save(None, data, "root")


def uvs(access, uid, vid=None):
    sql = "SELECT * FROM user_vouchers WHERE user_id=?" + (" AND voucher_id=?" if vid else "") + " ORDER BY id"
    return access.store.q(sql, (uid, vid) if vid else (uid,))


def verify_types_and_issue():
    from insight_api.access.service import AccessError
    clock = Clock()
    try:
        access, svc, mock, ids = setup()
        V = svc.vouchers
        e = ex(lambda: V.save(None, {"name": "x", "face_cents": 100}, "root"))
        check("券种必须设有效期（领取后天数或固定到期日）", isinstance(e, AccessError) and e.status == 422, e)
        e = ex(lambda: V.save(None, {"name": "x", "face_cents": 0, "valid_days": 3}, "root"))
        check("面额必须为正", isinstance(e, AccessError) and e.status == 422)
        e = ex(lambda: V.save(None, {"name": "x", "face_cents": 100, "valid_days": 3, "roles": "admin"}, "root"))
        check("适用等级不能是管理员", isinstance(e, AccessError) and e.status == 422)
        vid = vtype(svc, face_cents=5000, total=3)
        a, b, c, d = (mkuser(access, n) for n in ("ia", "ib", "ic", "id"))
        access.store.x("UPDATE users SET disabled=1 WHERE id=?", (d,))
        r = V.issue_to(vid, ["ia", "ib", "nobody", "id"], "root")
        check("后台发给指定用户：不存在、停用的跳过", r["issued"] == 2 and set(r["skipped"]) == {"nobody", "id"}, r)
        r = V.issue_to(vid, ["ia"], "root")
        check("每人限领 1：再发给同一人跳过", r["issued"] == 0 and r["skipped"] == ["ia"], r)
        r = V.issue_all(vid, "root")
        check("总量 3：批量只再发 1 张", r["issued"] == 1, r)
        vid2 = vtype(svc, name="新人券2")
        r1 = V.issue_all(vid2, "root"); r2 = V.issue_all(vid2, "root")
        eligible = access.store.q1("SELECT COUNT(*) c FROM users WHERE deleted_at IS NULL AND disabled=0 AND base_role<>'admin'")["c"]
        check("批量发给全部已注册账号：管理员、停用账号不发；重复执行不重复发", r1["issued"] == eligible and r2["issued"] == 0
              and r2["batch_total"] == eligible, (r1, r2, eligible))
        V.void_unused(vid2, "root")
        r3 = V.issue_all(vid2, "root")
        check("作废后再点批量发放也不会重发（回滚后保持作废）", r3["issued"] == 0, r3)
        vid3 = vtype(svc, name="过期发放", issue_until=time.time() - 1)
        check("发放截止已过：不发", V.issue_to(vid3, ["ic"], "root")["issued"] == 0)

        # 注册后自动发：只发给开关打开之后注册、已验证邮箱的账号；每人一张
        old = mkuser(access, "before")
        access.store.x("UPDATE users SET email='before@x.cn' WHERE id=?", (old,))
        clock.advance(seconds=5)
        vr = vtype(svc, name="注册券", auto_register=True)
        check("开关打开之前注册的账号绑定邮箱：不发", V.issue_register(old) == 0)
        clock.advance(seconds=5)
        new = mkuser(access, "after")
        check("没有邮箱：不发", V.issue_register(new) == 0)
        access.store.x("UPDATE users SET email='after@x.cn' WHERE id=?", (new,))
        check("开关打开之后注册、已验证邮箱：发一张；重复触发不重复发", V.issue_register(new) == 1 and V.issue_register(new) == 0
              and len(uvs(access, new, vr)) == 1)
        access.email_verify = True
        access._check_code = lambda *a, **k: None
        rid = access.register("reguser", "Passw0rd-Test-1", True, None, "127.0.0.1", email="reg@x.cn", email_code="123456")["user_id"]
        check("注册（已验证邮箱）时自动发新人券", len(uvs(access, rid, vr)) == 1)

        # 兑换码
        codes = V.create_codes(vid2, 1, 2, None, "root")
        e1 = V.redeem_code(c, codes[0], "127.0.0.1")
        e2 = ex(lambda: V.redeem_code(c, codes[0], "127.0.0.1"))
        check("兑换码：领到券；同一人再用 409", e1["face_cents"] == 10000 and isinstance(e2, AccessError) and e2.status == 409, (e1, e2))
        e3 = ex(lambda: V.redeem_code(a, "AAAA-BBBB-CCCC", "127.0.0.9"))
        check("无效兑换码 422", isinstance(e3, AccessError) and e3.status == 422)
        mine = V.mine(c)
        check("我的券：列出面额、状态", any(x["face_cents"] == 10000 and x["status"] == "unused" for x in mine), mine)
    finally:
        clock.restore()


def verify_orders():
    from insight_api.access.service import AccessError
    clock = Clock()
    try:
        access, svc, mock, ids = setup()
        V = svc.vouchers

        def give(uid, **kw):
            vid = vtype(svc, name=f"券{time.time()}{random.random()}", **kw)
            V.issue_to(vid, [user(access, uid)["username"]], "root")
            return uvs(access, uid, vid)[-1]["id"]

        def buy(uid, name, voucher=None, confirm=True):
            r = svc.create(uid, "web", ids[name], "mock", "pc", confirm_upgrade=confirm, voucher_id=voucher)
            if r["pay"]["type"] != "none":
                pay(svc, mock, r["order_no"])
            return r["order_no"]

        u = mkuser(access, "o1")
        v_any = give(u, face_cents=10000)
        v_svip = give(u, face_cents=20000, roles="svip")
        v_year = give(u, face_cents=30000, min_days=365)
        v_min = give(u, face_cents=5000, min_cents=100000)
        q = svc.quote(u, ids["VIP 月卡"])
        check("报价列出可用的券：等级、最短天数、最低消费都满足的（VIP 月卡只能用通用券）",
              [x["id"] for x in q["vouchers"]] == [v_any], q["vouchers"])
        q = svc.quote(u, ids["SVIP 年卡"], voucher_id=v_year)
        check("报价选券：应付 = 标价 − 面额", q["voucher_cents"] == 30000 and q["amount_cents"] == 959000 - 30000, q)
        e = ex(lambda: svc.quote(u, ids["VIP 月卡"], voucher_id=v_svip))
        check("不满足条件的券不能选（409）", isinstance(e, AccessError) and e.status == 409)

        r = svc.create(u, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=v_any)
        o = svc._order(r["order_no"])
        uv = access.store.q1("SELECT * FROM user_vouchers WHERE id=?", (v_any,))
        check("下单用券：订单记 代金券 10000、应付 39900；券锁定到这张订单", (o["voucher_cents"], o["amount_cents"]) == (10000, 39900)
              and uv["status"] == "locked" and uv["order_id"] == o["id"], (dict(o), dict(uv)))
        e = ex(lambda: svc.create(u, "web", ids["VIP 季卡"], "mock", "pc", voucher_id=v_any))
        check("同一张券不能再用在另一张订单上（409）", isinstance(e, AccessError) and e.status == 409, e)
        svc.cancel(u, r["order_no"])
        check("取消（关单）：券回到未使用", access.store.q1("SELECT status, order_id FROM user_vouchers WHERE id=?", (v_any,))["status"] == "unused")
        r2 = svc.create(u, "web", ids["VIP 月卡"], "mock", "pc")
        r3 = svc.create(u, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=v_any)
        check("换了券就不复用旧的待支付单（旧单关掉）", r3["order_no"] != r2["order_no"] and svc._order(r2["order_no"])["status"] == "closed")
        pay(svc, mock, r3["order_no"])
        check("付款开通：券记为已用", access.store.q1("SELECT status FROM user_vouchers WHERE id=?", (v_any,))["status"] == "used")
        sg = svc.refund_suggestion(svc._order(r3["order_no"]))
        check("用券订单的退款按实付算（39900）", sg["refundable_cents"] == 39900 and sg["amount_cents"] == 39900, sg)
        svc.refund(r3["order_no"], sg["amount_cents"], sg["deduct_days"], "全退", "root")
        check("退款不退券：全额退款后券仍是已用", access.store.q1("SELECT status FROM user_vouchers WHERE id=?", (v_any,))["status"] == "used")

        # 券面额 ≥ 价格：零元开通
        z = mkuser(access, "z1"); vz = give(z, face_cents=60000)
        r = svc.create(z, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=vz)
        oz = svc._order(r["order_no"])
        check("券面额 ≥ 价格：零元订单，不走渠道，直接开通；代金券只记到价格（多出的作废）",
              r["pay"]["type"] == "none" and oz["channel"] == "none" and oz["status"] == "paid" and oz["paid_cents"] == 0
              and oz["voucher_cents"] == 49900 and oz["fulfillment"] == "granted" and user(access, z)["member_role"] == "vip", dict(oz))
        check("零元订单：审计 order_zero_pay，券已用", access.store.q1("SELECT 1 FROM audit_log WHERE action='order_zero_pay' AND target=?",
                                                                (oz["order_no"],)) and
              access.store.q1("SELECT status FROM user_vouchers WHERE id=?", (vz,))["status"] == "used")
        check("零元订单重复开通是幂等的", svc._settle_zero(oz["order_no"]) == "duplicate"
              and access.store.q1("SELECT COUNT(*) c FROM membership_grants WHERE user_id=? AND source='payment'", (z,))["c"] == 1)
        e = ex(lambda: svc.create(z, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=vz))
        check("零元订单重复提交：券已用，409", isinstance(e, AccessError) and e.status == 409, e)
        e = ex(lambda: svc.set_invoice(oz["order_no"], True, "x", "root"))
        check("零元订单不开发票（409）", isinstance(e, AccessError) and e.status == 409)
        sgz = svc.refund_suggestion(oz)
        check("零元订单没有现金可退", sgz["amount_cents"] == 0 and sgz["refundable_cents"] == 0)

        # 零元订单并发：同一张券两个请求同时下单，只成功一个
        zc = mkuser(access, "zc"); vzc = give(zc, face_cents=60000)
        out = []

        def go():
            try:
                out.append(svc.create(zc, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=vzc)["order_no"])
            except AccessError as e_:
                out.append(e_.status)
        ts = [threading.Thread(target=go) for _ in range(4)]
        [t.start() for t in ts]; [t.join() for t in ts]
        nos = [x for x in out if isinstance(x, str)]
        check("零元订单并发：同一张券只开通一次", len(set(nos)) == 1 and access.store.q1(
            "SELECT COUNT(*) c FROM membership_grants WHERE user_id=? AND source='payment'", (zc,))["c"] == 1, out)

        # 折抵 + 券把应付压到 0 或以下
        w = mkuser(access, "w1"); buy(w, "VIP 月卡"); clock.advance(days=5)
        q = svc.quote(w, ids["SVIP 月卡"])                    # 折抵 ⌈49900×25÷30⌉ = 41584
        vw = give(w, face_cents=80000)
        r = svc.create(w, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True, voucher_id=vw)
        ow = svc._order(r["order_no"])
        check("折抵 + 券 ≥ 价格：零元开通，代金券 = 价格 − 折抵，应付 0，折抵生效",
              ow["amount_cents"] == 0 and ow["credit_cents"] == q["credit_cents"] and ow["voucher_cents"] == 99900 - q["credit_cents"]
              and ow["fulfillment"] == "granted" and user(access, w)["member_role"] == "svip", dict(ow))
        sgw = svc.refund_suggestion(ow)
        check("零元升级订单：现金 0，被折抵部分可从来源订单退回（券的部分不退）",
              sgw["amount_cents"] == 0 and sgw["source_cents"] == ow["credit_cents"], sgw)
        rr = svc.refund(ow["order_no"], 0, sgw["deduct_days"], "退回折抵", "root", source_cents=sgw["source_cents"])
        check("零元升级订单退回折抵成功，券仍是已用", rr["status"] == "success"
              and access.store.q1("SELECT status FROM user_vouchers WHERE id=?", (vw,))["status"] == "used", rr)

        # 迟到付款：关单时券已释放；付款到账时券仍可用就重新占用，否则挂起只能退款
        l1 = mkuser(access, "late1"); vl1 = give(l1, face_cents=10000)
        r = svc.create(l1, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=vl1)
        local_close(svc, r["order_no"], clock.t); access.store.x("UPDATE user_vouchers SET status='unused', order_id=NULL WHERE id=?", (vl1,))
        pay(svc, mock, r["order_no"])
        o = svc._order(r["order_no"])
        check("迟到付款、券还在：重新占用并开通", o["fulfillment"] == "granted"
              and access.store.q1("SELECT status, order_id FROM user_vouchers WHERE id=?", (vl1,))["order_id"] == o["id"])
        l2 = mkuser(access, "late2"); vl2 = give(l2, face_cents=10000)
        r = svc.create(l2, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=vl2)
        svc.store.x("UPDATE orders SET status='closed' WHERE order_no=?", (r["order_no"],))
        access.store.x("UPDATE user_vouchers SET status='unused', order_id=NULL WHERE id=?", (vl2,))
        other = buy(l2, "VIP 季卡", voucher=vl2)                      # 券被另一张订单用掉
        pay(svc, mock, r["order_no"])
        o = svc._order(r["order_no"])
        check("迟到付款、券已被别的订单用掉：挂起 voucher_unavailable", o["fulfillment"] == "held" and o["held_reason"] == "voucher_unavailable", dict(o))
        e = ex(lambda: svc.fulfill(r["order_no"], "root"))
        check("voucher_unavailable 不能补开通（409）", isinstance(e, AccessError) and e.status == 409)
        svc.refund(r["order_no"], o["paid_cents"], 0, "券已用", "root")
        check("全额退款后，另一张订单上的券不受影响", access.store.q1("SELECT order_id FROM user_vouchers WHERE id=?", (vl2,))["order_id"]
              == svc._order(other)["id"])
        l3 = mkuser(access, "late3"); vl3 = give(l3, face_cents=10000, valid_days=1)
        r = svc.create(l3, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=vl3)
        local_close(svc, r["order_no"], clock.t); access.store.x("UPDATE user_vouchers SET status='unused', order_id=NULL WHERE id=?", (vl3,))
        clock.advance(days=2)
        pay(svc, mock, r["order_no"])
        check("迟到付款时券已过期：挂起 voucher_unavailable", svc._order(r["order_no"])["held_reason"] == "voucher_unavailable")

        # 重新报价挂起时券的归属：留在挂起的订单上；从未开通就全额退款后回到未使用
        h = mkuser(access, "rq1"); vh = give(h, face_cents=10000, roles="svip")
        P = svc.create(h, "web", ids["SVIP 月卡"], "mock", "pc", voucher_id=vh)["order_no"]
        buy(h, "VIP 月卡")
        pay(svc, mock, P)
        o = svc._order(P)
        uv = access.store.q1("SELECT * FROM user_vouchers WHERE id=?", (vh,))
        check("重新报价挂起（requote_needed）：券留在这张订单上（锁定），不能再用在别处",
              o["held_reason"] == "requote_needed" and uv["status"] == "locked" and uv["order_id"] == o["id"]
              and vh not in [x["id"] for x in svc.quote(h, ids["SVIP 季卡"])["vouchers"]], (dict(o), dict(uv)))
        svc.refund(P, o["paid_cents"], 0, "重新下单", "root")
        check("从未开通、全额退款后：券回到未使用，可以重新下单用", access.store.q1(
            "SELECT status FROM user_vouchers WHERE id=?", (vh,))["status"] == "unused")

        # 挂起后补开通：券记为已用
        k = mkuser(access, "held1"); vk = give(k, face_cents=10000)
        R = svc.create(k, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=vk)["order_no"]
        access.store.x("UPDATE users SET disabled=1 WHERE id=?", (k,)); pay(svc, mock, R); access.store.x("UPDATE users SET disabled=0 WHERE id=?", (k,))
        svc.fulfill(R, "root")
        check("挂起后补开通：券记为已用", access.store.q1("SELECT status FROM user_vouchers WHERE id=?", (vk,))["status"] == "used")

        # 退款组里退款不退券：升级单用券，全额退（现金 + 来源退回）
        g = mkuser(access, "grp1"); buy(g, "VIP 月卡"); clock.advance(days=10)
        vg = give(g, face_cents=20000)
        U = buy(g, "SVIP 月卡", voucher=vg)
        sg = svc.refund_suggestion(svc._order(U))
        uo = svc._order(U)
        check("升级单用券：可退总价值 = 实付 + 折抵（券的部分不算）", sg["value_cents"] == ceil_div((uo["paid_cents"] + uo["credit_cents"]) * 30, 30), sg)
        rr = svc.refund(U, sg["amount_cents"], sg["deduct_days"], "全退", "root", source_cents=sg["source_cents"])
        check("退款组全部成功后，券仍是已用", all(x["status"] == "success" for x in rr.get("group", [rr]))
              and access.store.q1("SELECT status FROM user_vouchers WHERE id=?", (vg,))["status"] == "used")
    finally:
        clock.restore()


def verify_trial():
    from insight_api.access.service import AccessError, AccessService
    from insight_api.access.store import Store
    clock = Clock()
    try:
        import tempfile
        path = str(Path(tempfile.mkdtemp()) / "t.db")
        acc = AccessService(Store(path), ["x" * 48], payment_enabled=True, trial_role="svip", trial_until=time.time() + 30 * DAY)
        u = acc._create_user("triala", "Passw0rd-Test-1")
        check("试用中：免费账号生效等级 svip", acc.effective_role(acc.store.q1("SELECT * FROM users WHERE id=?", (u,))) == "svip")
        st = acc.end_trial("root")
        check("结束全员试用：立即生效，账号回到免费", st["active"] is False and st["ended_at"]
              and acc.effective_role(acc.store.q1("SELECT * FROM users WHERE id=?", (u,))) == "free")
        e = ex(lambda: acc.end_trial("root"))
        check("只能结束一次（409）", isinstance(e, AccessError) and e.status == 409)
        acc2 = AccessService(Store(path), ["x" * 48], payment_enabled=True, trial_role="svip", trial_until=time.time() + 30 * DAY)
        check("重启后仍是已结束（写在 meta，不靠配置）", acc2.trial_active() is False and acc2.trial_status()["ended_at"])
        check("审计 trial_end", acc.store.q1("SELECT 1 FROM audit_log WHERE action='trial_end'"))
        acc3 = AccessService(Store(str(Path(tempfile.mkdtemp()) / "t.db")), ["x" * 48], payment_enabled=True)
        e = ex(lambda: acc3.end_trial("root"))
        check("没有进行中的试用时不能结束（409）", isinstance(e, AccessError) and e.status == 409)
    finally:
        clock.restore()


def verify_review1():
    """二期审查意见（2026-12-02）第 1–5、9 条。"""
    from insight_api.access.service import AccessError, AccessService
    from insight_api.access.store import Store
    clock = Clock()
    try:
        access, svc, mock, ids = setup()
        V, st = svc.vouchers, access.store

        # 1. 新人券按规范化邮箱每个只发一次，注销后仍记得
        clock.advance(seconds=5)
        vr = vtype(svc, name="新人券", auto_register=True)
        clock.advance(seconds=5)

        def reg(name, email):
            uid = access._create_user(name, "Passw0rd-Test-1", email=email)
            access._email_verified(uid)
            return uid, len(uvs(access, uid, vr))

        a, n = reg("farm0", "One+a@Mail.com")
        check("新人券：第一次注册、验证邮箱后发一张", n == 1, n)
        access._delete_user(user(access, a), by_admin=None, reason="", ip="1.1.1.1")
        _, n = reg("farm1", "one@mail.com")
        check("同一邮箱注销后再注册：不再发新人券", n == 0, n)
        _, n = reg("farm2", "ONE+b@mail.com")
        check("加号别名、大小写不同：不再发", n == 0, n)
        _, n = reg("gm0", "a.b.c@gmail.com")
        _, n2 = reg("gm1", "abc+x@googlemail.com")
        check("gmail 去掉点后相同：不再发", n == 1 and n2 == 0, (n, n2))
        _, n = reg("farm3", "other@mail.com")
        check("别的邮箱照常发", n == 1, n)
        cols = [r[1] for r in st._conn.execute("PRAGMA table_info(voucher_email_claims)")]
        dump = " ".join(str(v) for r in st.q("SELECT * FROM voucher_email_claims") for v in tuple(r))
        check("记录表不存邮箱原文、不关联用户", cols and "user_id" not in cols and "email" not in cols
              and "mail" not in dump and "one" not in dump, (cols, dump[:80]))
        keys = access._secrets
        access._secrets = ["y" * 48] + list(keys)
        _, n = reg("farm1b", "one+r@mail.com")
        access._secrets = keys
        check("换了新密钥、旧密钥还在列表里：仍认得", n == 0, n)
        b = mkuser(access, "plain")
        st.x("UPDATE users SET email='one+p@mail.com' WHERE id=?", (b,))
        r = V.issue_to(vr, ["plain"], "root")
        check("只约束注册自动发：后台指定发放不受影响", r["issued"] == 1, r)
        V.email_keep_days = 30
        clock.advance(days=31)
        _, n = reg("farm4", "one+c@mail.com")
        check("超过保留期（可配置）后记录清掉，可再领", n == 1, n)
        low = st.q1("SELECT MIN(price_cents) p FROM plans WHERE listed=1 AND test_only=0")["p"]
        check("后台警告：注册自动发且面额不低于最便宜的上架套餐",
              V.auto_warning(vtype(svc, name="大额", face_cents=low, auto_register=True))
              and not V.auto_warning(vtype(svc, name="小额", face_cents=low - 1, auto_register=True))
              and not V.auto_warning(vtype(svc, name="非自动", face_cents=99900)))
        e = ex(lambda: V.save(None, {"name": "x", "face_cents": 99900, "valid_days": 3, "auto_register": True}, "root"))
        check("警告不拦截", e is None, e)

        # 2. 作废时锁在待支付订单上的券：释放后直接作废
        u = mkuser(access, "esc")
        ve = vtype(svc, name="回滚")
        V.issue_to(ve, ["esc"], "root")
        x = uvs(access, u, ve)[0]["id"]
        o = svc.create(u, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=x)["order_no"]
        n = V.void_unused(ve, "root")
        svc.cancel(u, o)
        check("作废时被锁的券：订单关掉后直接作废，不回到未使用", n == 1 and uvs(access, u, ve)[0]["status"] == "void",
              (n, uvs(access, u, ve)[0]["status"]))
        u2 = mkuser(access, "esc2")
        V.issue_to(ve, ["esc2"], "root")
        st.x("UPDATE user_vouchers SET status='unused' WHERE user_id=?", (u2,))
        x2 = uvs(access, u2, ve)[0]["id"]
        st.x("UPDATE vouchers SET status='active' WHERE id=?", (ve,))
        o2 = svc.create(u2, "web", ids["VIP 月卡"], "mock", "pc", voucher_id=x2)["order_no"]
        V.void_unused(ve, "root")
        pay(svc, mock, o2)
        check("被标记的券：订单照常付款时记为已用（按券后价收的钱）", svc._order(o2)["fulfillment"] == "granted"
              and uvs(access, u2, ve)[0]["status"] == "used")

        # 3. 挂起的零元订单：后台可以关闭，释放券和折抵
        u = mkuser(access, "dead")
        vz = vtype(svc, name="足额", face_cents=200000)
        no = svc.create(u, "web", ids["VIP 月卡"], "mock", "pc")["order_no"]
        pay(svc, mock, no)
        V.issue_to(vz, ["dead"], "root")
        x = uvs(access, u, vz)[0]["id"]
        orig = svc._settle_zero

        def disabled_in_between(order_no):
            st.x("UPDATE users SET disabled=1 WHERE id=?", (u,))
            return orig(order_no)
        svc._settle_zero = disabled_in_between
        U = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True, voucher_id=x)["order_no"]
        svc._settle_zero = orig
        st.x("UPDATE users SET disabled=0 WHERE id=?", (u,))
        check("（前提）零元订单挂起、券锁定", svc._order(U)["fulfillment"] == "held" and uvs(access, u, vz)[0]["status"] == "locked")
        e = ex(lambda: svc.close_held_zero(no, "root"))
        check("关闭挂起零元订单：普通订单 409", isinstance(e, AccessError) and e.status == 409, e)
        svc.close_held_zero(U, "root")
        o = svc._order(U)
        check("关闭挂起零元订单：订单已关闭、券回到未使用、折抵释放、写审计",
              o["status"] == "closed" and o["fulfillment"] != "held" and uvs(access, u, vz)[0]["status"] == "unused"
              and not st.q1("SELECT 1 FROM order_credits WHERE order_id=? AND status<>'released'", (o["id"],))
              and st.q1("SELECT 1 FROM audit_log WHERE action='order_close_held_zero' AND target=?", (U,)), dict(o))
        e1 = ex(lambda: svc.close_held_zero(U, "root"))
        e2 = ex(lambda: svc.fulfill(U, "root"))
        check("关闭后不能再关、不能补开通", isinstance(e1, AccessError) and e1.status == 409
              and isinstance(e2, AccessError) and e2.status == 409, (e1, e2))

        # 5. order_zero_pay 审计记券和来源订单
        u = mkuser(access, "zaud")
        no = svc.create(u, "web", ids["VIP 月卡"], "mock", "pc")["order_no"]
        pay(svc, mock, no)
        V.issue_to(vz, ["zaud"], "root")
        x = uvs(access, u, vz)[0]["id"]
        Z0 = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True, voucher_id=x)["order_no"]
        import json as _json
        d = _json.loads(st.q1("SELECT detail FROM audit_log WHERE action='order_zero_pay' AND target=?", (Z0,))["detail"])
        check("order_zero_pay 审计带券和来源订单", d.get("user_voucher_id") == x and d.get("sources") == [no], d)

        # 9. 发给全部：报告发了多少、跳过多少、为什么停
        st.x("UPDATE users SET base_role='admin' WHERE id=?", (mkuser(access, "adm2"),))
        vq = vtype(svc, name="限量", total=3)
        r = V.issue_all(vq, "root")
        check("发给全部：到总量停下并说明", r["issued"] == 3 and r["stopped"] == "total" and r["skipped_admin"] >= 1
              and r["not_reached"] > 0, r)
        vq2 = vtype(svc, name="全员")
        V.issue_to(vq2, ["plain"], "root")
        r = V.issue_all(vq2, "root")
        check("发给全部：已有的算跳过，正常发完 stopped 为空", r["skipped_have"] == 1 and r["stopped"] is None
              and r["not_reached"] == 0, r)
        st.x("UPDATE vouchers SET status='disabled' WHERE id=?", (vq2,))
        r = V.issue_all(vq2, "root")
        check("发给全部：券种停用时说明原因", r["issued"] == 0 and r["stopped"] == "disabled", r)
    finally:
        clock.restore()

    # 4. 两个管理员同时结束试用：第二个 409，不是 500
    import tempfile
    path = str(Path(tempfile.mkdtemp()) / "t.db")
    a1 = AccessService(Store(path), ["x" * 48], payment_enabled=True, trial_role="svip", trial_until=time.time() + 30 * DAY)
    a2 = AccessService(Store(path), ["x" * 48], payment_enabled=True, trial_role="svip", trial_until=time.time() + 30 * DAY)
    a1.end_trial("root")
    e = ex(lambda: a2.end_trial("root2"))
    check("并发结束试用：后到的 409（不是 500）", isinstance(e, AccessError) and e.status == 409, repr(e))


def verify_http():
    from fastapi.testclient import TestClient
    spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
    suite = importlib.util.module_from_spec(spec); spec.loader.exec_module(suite)
    Client, PW, make_app = suite.Client, suite.PW, suite.make_app
    until = time.strftime("%Y-%m-%d", time.localtime(time.time() + 30 * 86400))
    with TestClient(make_app(INSIGHT_PAYMENT_ENABLED="1", INSIGHT_PAY_CHANNELS="mock", INSIGHT_PAY_PUBLIC_BASE="http://testserver",
                             INSIGHT_TRIAL_ROLE="svip", INSIGHT_TRIAL_UNTIL=until), base_url="http://testserver") as tc:
        adm = Client(tc)
        adm.login("root", "Init-Passw0rd-1")
        adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
        adm.login("root", "Admin-Passw0rd-2")
        pid = adm.post("/api/v1/admin/plans", json={"name": "VIP 月卡", "role": "vip", "duration_days": 30, "price_cents": 49900}).json()["id"]
        adm.put(f"/api/v1/admin/plans/{pid}", json={"name": "VIP 月卡", "role": "vip", "duration_days": 30, "price_cents": 49900, "listed": True})
        tc.post("/api/v1/auth/register", json={"username": "vbuyer", "password": PW, "accept_terms": True})
        u = Client(tc); u.login("vbuyer", PW)
        r = adm.post("/api/v1/admin/vouchers", json={"name": "新人券", "face_cents": 10000, "valid_days": 30})
        vid = r.json()["id"]
        check("后台建券种", r.status_code == 200 and vid)
        check("批量发券要输入确认词", adm.post(f"/api/v1/admin/vouchers/{vid}/issue-all", json={"confirm": "x"}).status_code == 422)
        r = adm.post(f"/api/v1/admin/vouchers/{vid}/issue-all", json={"confirm": "发给全部"})
        check("批量发给全部已注册账号", r.status_code == 200 and r.json()["issued"] >= 1, r.text)
        mine = u.get("/api/v1/vouchers").json()["items"]
        check("用户看得到自己的券", len(mine) == 1 and mine[0]["face_cents"] == 10000, mine)
        q = u.get(f"/api/v1/orders/quote?plan_id={pid}").json()
        check("报价接口列出可用的券", [x["id"] for x in q["vouchers"]] == [mine[0]["id"]], q)
        r = u.post("/api/v1/orders", json={"plan_id": pid, "channel": "mock", "scene": "pc", "voucher_id": mine[0]["id"]})
        check("下单带券：应付 39900", r.status_code == 200 and r.json()["amount_cents"] == 39900, r.text)
        code = adm.post(f"/api/v1/admin/vouchers/{vid}/codes", json={"count": 1, "max_uses": 5}).json()["codes"][0]
        tc.post("/api/v1/auth/register", json={"username": "vcode", "password": PW, "accept_terms": True})
        cu = Client(tc); cu.login("vcode", PW)
        check("兑换码接口：注册在批量发放之后的账号用码领券", cu.post("/api/v1/vouchers/redeem", json={"code": code}).status_code == 200)
        check("普通用户不能用后台券接口", u.get("/api/v1/admin/vouchers").status_code == 403)
        t = adm.get("/api/v1/admin/trial").json()
        check("后台看试用状态：进行中", t["active"] is True, t)
        check("结束试用要输入确认词", adm.post("/api/v1/admin/trial/end", json={"confirm": "x"}).status_code == 422)
        r = adm.post("/api/v1/admin/trial/end", json={"confirm": "结束试用"})
        check("后台结束全员试用", r.status_code == 200 and r.json()["active"] is False, r.text)
        check("结束后 /meta/trial 为空，/auth/me 没有试用", tc.get("/api/v1/meta/trial").json()["until"] is None
              and u.get("/api/v1/auth/me", signed=False).json()["trial"] is None)
        check("结束后账号回到免费等级", u.get("/api/v1/auth/me", signed=False).json()["role"] == "free")


def verify_property(rounds=300, seed=20261202):
    """随机：发券（指定、批量重复执行、兑换码）、下单用券/不用券、升级（折抵 + 券可能压到 0）、零元订单重复提交、
    取消、关单后迟到付款、挂起（停用、重新报价）后补开通或退款、来源订单退款、随机退款（含退款组），推进时间。
    断言：券的状态与订单一致（已用 ⇔ 一张已开通订单；锁定 ⇔ 一张待支付或挂起订单）、一张券最多抵一次、
    应付 = 标价 − 折抵 − 券 ≥ 0、券抵扣 ≤ 面额、零元订单实付 0、每笔订单 已退 + 已折抵 ≤ 实付、现金出 ≤ 现金进、批量发放幂等。"""
    from insight_api.access.service import AccessError
    clock = Clock()
    rnd = random.Random(seed)
    bad = []
    try:
        access, svc, mock, ids = setup()
        V = svc.vouchers
        st = access.store
        vt = [vtype(svc, name=f"t{i}", face_cents=f, roles=r, min_days=d, valid_days=rnd.choice([3, 30, 365]), per_user=3)
              for i, (f, r, d) in enumerate([(5000, "", 0), (30000, "svip", 0), (60000, "", 90), (120000, "", 0), (1000000, "", 0)])]
        orig = mock.refund

        def flaky(order, refund):
            mock.refund_mode = rnd.choice(["success", "success", "failed", "pending"])
            return orig(order, refund)
        mock.refund = flaky
        names = list(ids)

        def ok_err(fn):
            try:
                return fn()
            except AccessError as e:
                if e.status not in (403, 404, 409, 422, 429):
                    raise
            return None

        for i in range(rounds):
            u = mkuser(access, f"vp{i}")
            uname = f"vp{i}"
            try:
                for _ in range(rnd.randint(0, 3)):
                    act = rnd.random()
                    if act < 0.5:
                        V.issue_to(rnd.choice(vt), [uname], "root")
                    elif act < 0.7:
                        V.issue_all(rnd.choice(vt), "root")
                for _ in range(rnd.randint(1, 4)):
                    plan = rnd.choice(names)
                    q = ok_err(lambda: svc.quote(u, ids[plan]))
                    if not q or q["blocked"]:
                        continue
                    vid = rnd.choice([None] + [x["id"] for x in q["vouchers"]])
                    r = ok_err(lambda: svc.create(u, "web", ids[plan], "mock", "pc", confirm_upgrade=True, voucher_id=vid))
                    if not r:
                        continue
                    no = r["order_no"]
                    if r["pay"]["type"] == "none":
                        ok_err(lambda: svc.create(u, "web", ids[plan], "mock", "pc", confirm_upgrade=True, voucher_id=vid))
                        svc._settle_zero(no)
                    else:
                        path = rnd.choice(["pay", "pay", "pay", "cancel", "close_late", "held", "leave"])
                        if path == "pay":
                            pay(svc, mock, no)
                        elif path == "cancel":
                            svc.cancel(u, no)
                        elif path == "close_late":
                            local_close(svc, no, clock.t); st.x("UPDATE user_vouchers SET status='unused', order_id=NULL "
                                                                "WHERE order_id=? AND status='locked'", (svc._order(no)["id"],))
                            clock.advance(seconds=rnd.randint(0, 3 * DAY))
                            if rnd.random() < 0.5:
                                q2 = ok_err(lambda: svc.quote(u, ids[rnd.choice(names)]))
                                if q2 and q2["vouchers"] and not q2["blocked"]:
                                    ok_err(lambda: svc.create(u, "web", q2["plan_id"], "mock", "pc", confirm_upgrade=True,
                                                              voucher_id=q2["vouchers"][0]["id"]))
                            pay(svc, mock, no)
                        elif path == "held":
                            st.x("UPDATE users SET disabled=1 WHERE id=?", (u,)); pay(svc, mock, no)
                            st.x("UPDATE users SET disabled=0 WHERE id=?", (u,))
                            if rnd.random() < 0.5:
                                ok_err(lambda: svc.fulfill(no, "root"))
                    clock.advance(seconds=rnd.randint(0, 20 * DAY))
                    svc.sweep()
                    o = svc._order(no)
                    if o["status"] in ("paid", "partially_refunded") and rnd.random() < 0.4:
                        sg = svc.refund_suggestion(o)
                        if sg["source_cents"] and sg["amount_cents"] == sg["refundable_cents"] and rnd.random() < 0.5:
                            ok_err(lambda: svc.refund(no, sg["amount_cents"], sg["deduct_days"], "r", "root", source_cents=sg["source_cents"]))
                        elif sg["amount_cents"] > 0:
                            ok_err(lambda: svc.refund(no, rnd.randint(1, sg["amount_cents"]), rnd.randint(0, sg["deduct_days"]), "r", "root"))
                        elif o["fulfillment"] == "held" and sg["refundable_cents"] > 0:
                            ok_err(lambda: svc.refund(no, sg["refundable_cents"], 0, "r", "root"))
                    svc.sweep()
            except Exception as e:      # noqa: BLE001
                bad.append(f"第 {i} 轮：{e!r}")
        mock.refund = orig
        clock.advance(seconds=3600); svc.sweep()

        probs = []
        for uv in st.q("SELECT * FROM user_vouchers"):
            used_by = st.q("SELECT * FROM orders WHERE user_voucher_id=? AND fulfillment='granted'", (uv["id"],))
            if len(used_by) > 1:
                probs.append(("一张券抵了多次", uv["id"]))
            if uv["status"] == "used":
                o = st.q1("SELECT * FROM orders WHERE id=?", (uv["order_id"],))
                if not o or o["user_voucher_id"] != uv["id"] or o["fulfillment"] != "granted":
                    probs.append(("已用的券没有对应已开通订单", uv["id"], dict(o) if o else None))
            elif uv["status"] == "locked":
                o = st.q1("SELECT * FROM orders WHERE id=?", (uv["order_id"],))
                if not o or not (o["status"] == "pending" or o["fulfillment"] == "held"):
                    probs.append(("锁定的券没有对应待支付或挂起订单", uv["id"], dict(o) if o else None))
            elif uv["order_id"] is not None and uv["status"] in ("unused",):
                probs.append(("未使用的券仍挂着订单", uv["id"]))
        for o in st.q("SELECT * FROM orders"):
            if o["voucher_cents"] and o["fulfillment"] == "granted":
                uv = st.q1("SELECT * FROM user_vouchers WHERE id=?", (o["user_voucher_id"],))
                if not uv or uv["status"] != "used" or uv["order_id"] != o["id"]:
                    probs.append(("已开通的用券订单，券没有记为已用", o["order_no"]))
                face = st.q1("SELECT v.face_cents f FROM user_vouchers u JOIN vouchers v ON v.id=u.voucher_id WHERE u.id=?",
                             (o["user_voucher_id"],))["f"]
                if o["voucher_cents"] > face:
                    probs.append(("券抵扣超过面额", o["order_no"]))
            if o["amount_cents"] != (o["list_cents"] or 0) - o["credit_cents"] - o["voucher_cents"] or o["amount_cents"] < 0:
                probs.append(("应付 ≠ 标价 − 折抵 − 券", o["order_no"]))
            if o["channel"] == "none" and o["paid_cents"] not in (None, 0):
                probs.append(("零元订单实付不为 0", o["order_no"]))
            if o["paid_cents"] is not None and o["refunded_cents"] + o["credited_cents"] > o["paid_cents"] and o["attention"] is None:
                probs.append(("已退 + 已折抵 > 实付（未标出）", o["order_no"]))
        cash_in = st.q1("SELECT COALESCE(SUM(paid_cents),0) v FROM orders WHERE paid_cents IS NOT NULL")["v"]
        cash_out = st.q1("SELECT COALESCE(SUM(amount_cents),0) v FROM refunds WHERE status='success'")["v"]
        n_zero = st.q1("SELECT COUNT(*) c FROM orders WHERE channel='none' AND status<>'pending'")["c"]
        n_used = st.q1("SELECT COUNT(*) c FROM user_vouchers WHERE status='used'")["c"]
        n_vu = st.q1("SELECT COUNT(*) c FROM orders WHERE held_reason='voucher_unavailable'")["c"]
        n_late = st.q1("SELECT COUNT(*) c FROM audit_log WHERE action='late_payment'")["c"]
        check(f"属性检查 {rounds} 轮（零元订单 {n_zero}、券已用 {n_used}、迟到付款 {n_late}、券不可用挂起 {n_vu}）：没有意外异常",
              not bad, bad[:3])
        check("属性：券与订单的状态一致、一张券最多抵一次、应付 = 标价 − 折抵 − 券、零元订单实付 0", not probs, probs[:4])
        check("属性：现金出 ≤ 现金进", cash_out <= cash_in, (cash_out, cash_in))
        check("属性：覆盖到零元订单、迟到付款、券不可用挂起", n_zero > 5 and n_late > 5 and n_vu > 0, (n_zero, n_late, n_vu))
    finally:
        clock.restore()


def main():
    verify_types_and_issue()
    verify_orders()
    verify_trial()
    verify_review1()
    verify_http()
    verify_property()
    if "--long" in sys.argv:
        for seed in (1, 2, 3, 4, 5):
            verify_property(rounds=1000, seed=seed)
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
