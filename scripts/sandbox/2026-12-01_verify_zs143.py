"""ZS-143 一期验证：差价升级（折抵锁定/生效/释放、迟到付款、补开通）、升级订单退款（现金上限 + 来源订单保底退回、按先后提交、
部分完成）、以及随机属性检查（每笔订单 已退 + 已折抵 ≤ 实付；退出现金合计 ≤ 收到现金合计；会员扣回不超过开通天数）。

运行：backend/.venv/bin/python scripts/sandbox/2026-12-01_verify_zs143.py
临时 SQLite + 模拟渠道；不连线上。
"""
import importlib.util
import random
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
_spec = importlib.util.spec_from_file_location("pay_suite", ROOT / "scripts/sandbox/2026-12-01_verify_zs140_payment.py")
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)
Clock, DAY, mkuser, pay, user = P.Clock, P.DAY, P.mkuser, P.pay, P.user

RESULTS = []
# 用户定的六条套餐（季卡 9 折、年卡 8 折，向下取整到元）
SIX = (("VIP 月卡", "vip", 30, 49900), ("VIP 季卡", "vip", 90, 134700), ("VIP 年卡", "vip", 365, 479000),
       ("SVIP 月卡", "svip", 30, 99900), ("SVIP 季卡", "svip", 90, 269700), ("SVIP 年卡", "svip", 365, 959000))


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)[:220]))


def ceil_div(a, b):
    return -(-a // b)


def setup():
    access, svc, mock = P.setup()
    now = time.time()
    ids = {}
    for name, role, days, price in SIX:
        ids[name] = access.store.x("INSERT INTO plans(name,role,duration_days,price_cents,listed,sort,created_at,updated_at)"
                                   " VALUES(?,?,?,?,1,0,?,?)", (name, role, days, price, now, now))
    return access, svc, mock, ids


def local_close(svc, order_no, t):
    """模拟本地已关单（含释放折抵），但渠道侧还能收款：和 _close 在本地做的两步一样。"""
    o = svc._order(order_no)
    svc.store.x("UPDATE orders SET status='closed', closed_at=?, close_reason='timeout' WHERE id=?", (t, o["id"]))
    svc.store.x("UPDATE order_credits SET status='released', released_at=? WHERE order_id=? AND status='pending'", (t, o["id"]))


def ex(fn):
    try:
        fn()
    except Exception as e:      # noqa: BLE001
        return e
    return None


def verify_upgrade():
    from insight_api.access.service import AccessError
    clock = Clock()
    try:
        access, svc, mock, ids = setup()

        def buy(uid, name, confirm=True):
            no = svc.create(uid, "web", ids[name], "mock", "pc", confirm_upgrade=confirm)["order_no"]
            pay(svc, mock, no)
            return no

        u = mkuser(access, "up1")
        M = buy(u, "VIP 月卡")
        clock.advance(days=10)
        q = svc.quote(u, ids["SVIP 月卡"])
        want = ceil_div(49900 * 20, 30)
        check("报价：VIP 月卡用 10 天后升级 SVIP 月卡，折抵 = ⌈49900×20÷30⌉", q["upgrade"] and q["credit_cents"] == want
              and q["amount_cents"] == 99900 - want and q["sources"][0]["days"] == 20 and q["blocked"] is None, q)
        e = ex(lambda: svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc"))
        check("升级下单未勾选确认：409", isinstance(e, AccessError) and e.status == 409, e)
        r = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)
        o = svc._order(r["order_no"])
        check("升级订单记录标价、折抵、实付；渠道下单金额 = 实付", (o["list_cents"], o["credit_cents"], o["amount_cents"])
              == (99900, want, 99900 - want) and r["amount_cents"] == 99900 - want, dict(o))
        cr = access.store.q1("SELECT * FROM order_credits WHERE order_id=?", (o["id"],))
        check("折抵在下单时锁定（pending），来源是 VIP 月卡订单", cr["status"] == "pending" and cr["cents"] == want
              and cr["source_id"] == svc._order(M)["id"], dict(cr))
        e = ex(lambda: svc.create(u, "web", ids["SVIP 季卡"], "mock", "pc", confirm_upgrade=True))
        check("已有待支付的升级订单：再下另一张升级单 409", isinstance(e, AccessError) and e.status == 409, e)
        e = ex(lambda: svc.refund(M, 100, 0, "试退", "root"))
        check("来源订单被待支付升级单锁定时不能退款（409）", isinstance(e, AccessError) and e.status == 409, e)
        try:
            access.store.x("INSERT INTO order_credits(order_id,source_id,cents,days,created_at) VALUES(999,?,1,1,0)",
                           (cr["source_id"],))
            check("唯一部分索引：同一来源订单不能有两条有效折抵", False)
        except sqlite3.IntegrityError:
            check("唯一部分索引：同一来源订单不能有两条有效折抵", True)

        svc.cancel(u, r["order_no"])
        cr = access.store.q1("SELECT * FROM order_credits WHERE id=?", (cr["id"],))
        sm = svc.refund_suggestion(svc._order(M))
        check("取消（关单）后折抵释放，来源订单完全恢复", cr["status"] == "released" and svc._order(M)["credited_cents"] == 0
              and sm["amount_cents"] == want and sm["in_chain"], (dict(cr), sm))

        S = buy(u, "SVIP 月卡")
        so, mo = svc._order(S), svc._order(M)
        check("付款成功：折抵生效，来源订单已折抵 = 折抵额", mo["credited_cents"] == want and so["fulfillment"] == "granted"
              and access.store.q1("SELECT status FROM order_credits WHERE order_id=?", (so["id"],))["status"] == "applied")
        uu = user(access, u)
        check("升级后 SVIP 从付款时起 30 天，原 VIP 那段结束", uu["member_role"] == "svip"
              and abs(uu["member_expires_at"] - (clock.t + 30 * DAY)) < 5, dict(uu))
        sm = svc.refund_suggestion(mo)
        check("原订单：不在链上、可退 = 实付 − 已折抵", not sm["in_chain"] and sm["refundable_cents"] == 49900 - want, sm)
        e = ex(lambda: svc.refund(M, 49900 - want + 1, 0, "超额", "root"))
        check("原订单退款不能超过「实付 − 已折抵」（422）", isinstance(e, AccessError) and e.status == 422, e)

        # 折抵额不低于套餐价：只能选更长周期
        v = mkuser(access, "up2")
        buy(v, "VIP 年卡")
        clock.advance(days=65)               # 剩 300 天
        cred = ceil_div(479000 * 300, 365)
        for name, ok in (("SVIP 月卡", False), ("SVIP 季卡", False), ("SVIP 年卡", True)):
            q = svc.quote(v, ids[name])
            check(f"VIP 年卡剩 300 天（折抵 {cred / 100:.2f} 元）升级 {name}：{'可以' if ok else '不可选'}",
                  q["credit_cents"] == cred and ((q["blocked"] is None) == ok), q)
        e = ex(lambda: svc.create(v, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True))
        check("折抵额不低于套餐价时下单 409", isinstance(e, AccessError) and e.status == 409, e)
        Y = buy(v, "SVIP 年卡")
        check("VIP 年卡 → SVIP 年卡：实付 = 959000 − 折抵", svc._order(Y)["amount_cents"] == 959000 - cred)

        # 同等级换周期：不算升级
        w = mkuser(access, "up3")
        buy(w, "VIP 月卡")
        q = svc.quote(w, ids["VIP 年卡"])
        check("同等级月卡 → 年卡：不算升级、不折抵、不需要确认", not q["upgrade"] and q["credit_cents"] == 0)
        WY = svc.create(w, "web", ids["VIP 年卡"], "mock", "pc")["order_no"]
        check("同等级续期下单不需要勾选", svc._order(WY)["credit_cents"] == 0)

        # 免费开通的那段不折抵，只提示
        f = mkuser(access, "up4")
        F = buy(f, "VIP 月卡")
        access.grant_membership(f, "root", role="vip", days=30)
        clock.advance(days=5)
        q = svc.quote(f, ids["SVIP 月卡"])
        check("付费 + 后台免费开通：只折抵付费那段（25 天），免费那 30 天只提示会结束",
              q["credit_cents"] == ceil_div(49900 * 25, 30) and q["free_days"] == 30 and len(q["sources"]) == 1, q)

        # 迟到的付款：关单后才到账
        g = mkuser(access, "up5")
        G = buy(g, "VIP 月卡")
        r = svc.create(g, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)
        clock.advance(seconds=16 * 60 + 61)
        svc.sweep()
        check("超时关单释放折抵", svc._order(r["order_no"])["status"] == "closed"
              and access.store.q1("SELECT status FROM order_credits WHERE order_id=?", (svc._order(r["order_no"])["id"],))["status"] == "released")
        r = svc.create(g, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)
        local_close(svc, r["order_no"], clock.t)
        pay(svc, mock, r["order_no"])
        lo = svc._order(r["order_no"])
        check("关单后迟到的付款：来源还在，重新占用折抵并开通", lo["fulfillment"] == "granted"
              and svc._order(G)["credited_cents"] == lo["credit_cents"], dict(lo))

        h = mkuser(access, "up6")
        H = buy(h, "VIP 月卡")
        r1 = svc.create(h, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)
        local_close(svc, r1["order_no"], clock.t)
        buy(h, "SVIP 季卡")                    # 另一张升级单占用了来源
        pay(svc, mock, r1["order_no"])
        l1 = svc._order(r1["order_no"])
        check("迟到的付款、来源已被另一张升级单占用：已收款未开通（credit_unavailable）",
              l1["fulfillment"] == "held" and l1["held_reason"] == "credit_unavailable", dict(l1))
        e = ex(lambda: svc.fulfill(r1["order_no"], "root"))
        check("credit_unavailable 不能补开通（409），只能退款", isinstance(e, AccessError) and e.status == 409, e)
        check("这笔可以原路全额退款", svc.refund(r1["order_no"], l1["paid_cents"], 0, "折抵已失效", "root")["status"] == "success")

        # 金额不符：已收款未开通，折抵释放
        k = mkuser(access, "up7")
        K = buy(k, "VIP 月卡")
        r2 = svc.create(k, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)
        pay(svc, mock, r2["order_no"], amount=1)
        check("金额不符的升级订单：held、折抵释放、来源订单恢复", svc._order(r2["order_no"])["held_reason"] == "amount_mismatch"
              and svc._order(K)["credited_cents"] == 0 and svc.refund_suggestion(svc._order(K))["in_chain"])
    finally:
        clock.restore()


def verify_refunds():
    from insight_api.access.service import AccessError
    clock = Clock()
    try:
        access, svc, mock, ids = setup()

        def buy(uid, name):
            no = svc.create(uid, "web", ids[name], "mock", "pc", confirm_upgrade=True)["order_no"]
            pay(svc, mock, no)
            return no

        def scenario(name):
            u = mkuser(access, name)
            V = buy(u, "VIP 年卡")
            clock.advance(days=65)                       # 剩 300 天，折抵 393699
            S = buy(u, "SVIP 年卡")
            return u, V, S

        # 1) 刚升级就退：现金退到上限，其余从来源订单退回；一次全部成功
        u, V, S = scenario("rf1")
        sg = svc.refund_suggestion(svc._order(S))
        cash, credit = svc._order(S)["amount_cents"], svc._order(S)["credit_cents"]
        check("刚升级的建议：总价值 = 实付 + 折抵；现金 = 实付；来源 = 折抵", sg["value_cents"] == cash + credit
              and sg["amount_cents"] == cash and sg["source_cents"] == credit and len(sg["sources"]) == 1, sg)
        e = ex(lambda: svc.refund(S, cash - 1, sg["deduct_days"], "试", "root", source_cents=credit))
        check("现金没退到上限就要从来源退回：422", isinstance(e, AccessError) and e.status == 422, e)
        e = ex(lambda: svc.refund(S, cash, sg["deduct_days"], "试", "root", source_cents=credit + 1))
        check("来源退回超过建议额：422", isinstance(e, AccessError) and e.status == 422, e)
        r = svc.refund(S, cash, sg["deduct_days"], "升级后反悔", "root", source_cents=credit)
        grp = r.get("group") or []
        so, vo = svc._order(S), svc._order(V)
        check("两笔都成功：本单 refunded；来源订单「已折抵」转为「已退」", len(grp) == 2 and all(x["status"] == "success" for x in grp)
              and so["status"] == "refunded" and vo["credited_cents"] == 0 and vo["refunded_cents"] == credit, (grp, dict(vo)))
        check("来源订单：已退 + 已折抵 ≤ 实付", vo["refunded_cents"] + vo["credited_cents"] <= vo["paid_cents"])
        check("用户合计拿回 = 总价值，会员被扣回（SVIP 清空）", so["value_returned_cents"] == cash + credit
              and user(access, u)["member_role"] is None, dict(so))
        g = svc.refund_groups(so["id"])[0]
        check("退款组状态 done", g["state"] == "done" and g["success_cents"] == cash + credit, g)

        # 2) 有先后：现金那笔处理中时，来源那笔排队、不发往渠道
        u, V, S = scenario("rf2")
        sg = svc.refund_suggestion(svc._order(S))
        mock.refund_mode = "pending"
        r = svc.refund(S, sg["amount_cents"], sg["deduct_days"], "排队", "root", source_cents=sg["source_cents"])
        rows = r["group"]
        check("现金那笔处理中，来源那笔 queued 且没有提交给渠道", rows[0]["status"] == "pending" and rows[1]["status"] == "queued"
              and rows[1]["refund_no"] not in mock.refunds, rows)
        e = ex(lambda: svc.refund(V, 1, 0, "插队", "root"))
        check("来源订单有排队中的退款：不能另起退款（409）", isinstance(e, AccessError) and e.status == 409, e)
        mock.refund_mode = "success"
        mock.refunds[rows[0]["refund_no"]].status = "success"
        clock.advance(seconds=61); svc.sweep()
        r1 = access.store.q1("SELECT * FROM refunds WHERE refund_no=?", (rows[1]["refund_no"],))
        check("现金那笔成功并扣回天数后，才提交来源那笔（随即成功）", r1["status"] == "success"
              and user(access, u)["member_role"] is None)

        # 3) 现金那笔失败：来源那笔保持排队，会员不扣；重试成功后继续
        u, V, S = scenario("rf3")
        sg = svc.refund_suggestion(svc._order(S))
        mock.refund_mode = "failed"
        r = svc.refund(S, sg["amount_cents"], sg["deduct_days"], "失败", "root", source_cents=sg["source_cents"])
        rows = r["group"]
        g = svc.refund_groups(svc._order(S)["id"])[0]
        check("现金那笔失败：来源那笔仍排队、未提交；会员不扣；组状态 stopped", rows[0]["status"] == "failed"
              and rows[1]["status"] == "queued" and rows[1]["refund_no"] not in mock.refunds
              and user(access, u)["member_role"] == "svip" and g["state"] == "stopped", (rows, g["state"]))
        mock.refund_mode = "success"
        svc.resolve_refund(rows[0]["refund_no"], "retry", "root")
        g = svc.refund_groups(svc._order(S)["id"])[0]
        check("后台对失败那笔用同一单号重试：成功后来源那笔自动提交，组 done", g["state"] == "done"
              and user(access, u)["member_role"] is None, g)

        # 4) 现金成功、来源失败：部分完成（用户少拿钱、会员已扣），后台明显标出，可重试
        u, V, S = scenario("rf4")
        sg = svc.refund_suggestion(svc._order(S))
        orig = mock.refund

        def fail_sources(order, refund):
            mock.refund_mode = "failed" if refund["credit_id"] else "success"
            return orig(order, refund)
        mock.refund = fail_sources
        svc.refund(S, sg["amount_cents"], sg["deduct_days"], "部分", "root", source_cents=sg["source_cents"])
        mock.refund = orig; mock.refund_mode = "success"
        so, vo = svc._order(S), svc._order(V)
        g = svc.refund_groups(so["id"])[0]
        check("现金成功、来源失败：组状态 partial，会员已扣，来源订单仍为已折抵", g["state"] == "partial"
              and user(access, u)["member_role"] is None and vo["credited_cents"] == so["credit_cents"]
              and vo["refunded_cents"] == 0, (g["state"], dict(vo)))
        check("partial 组在来源订单详情里也能看到", svc.admin_detail(V)["refund_groups"][0]["state"] == "partial")
        failed = next(x for x in g["rows"] if x["status"] == "failed")
        svc.resolve_refund(failed["refund_no"], "retry", "root")
        check("对失败的来源那笔重试成功：组 done、来源已退", svc.refund_groups(so["id"])[0]["state"] == "done"
              and svc._order(V)["refunded_cents"] == so["credit_cents"])

        # 5) 只退现金：被折抵部分保持已折抵；以后可以单独退回，合计不超过当时的总价值
        u, V, S = scenario("rf5")
        clock.advance(days=100)
        sg = svc.refund_suggestion(svc._order(S))
        r = svc.refund(S, sg["amount_cents"], sg["deduct_days"], "只退现金", "root")
        so = svc._order(S)
        check("只退现金：单笔、会员扣回、来源仍为已折抵", "group" not in r and r["status"] == "success"
              and user(access, u)["member_role"] is None and svc._order(V)["credited_cents"] == so["credit_cents"])
        sg2 = svc.refund_suggestion(so)
        check("之后的建议：现金 0，来源可退回 = 当时总价值 − 已退现金", sg2["amount_cents"] == 0
              and sg2["source_cents"] == min(so["credit_cents"], sg["value_cents"] - sg["amount_cents"]), (sg, sg2))
        r = svc.refund(S, 0, 0, "补退被折抵部分", "root", source_cents=sg2["source_cents"])
        so = svc._order(S)
        check("单独退回被折抵部分成功；合计 = 当时总价值", r["status"] == "success"
              and so["value_returned_cents"] == sg["value_cents"], dict(so))
        check("再没有可退的了", svc.refund_suggestion(so)["source_cents"] == 0 and svc.refund_suggestion(so)["amount_cents"] == 0)

        # 6) 现金为 0 时，天数扣回挂在第一笔来源退款上（先退了一部分现金、没扣天数）
        u, V, S = scenario("rf6")
        so = svc._order(S)
        svc.refund(S, so["amount_cents"], 0, "先退现金不扣天数", "root")
        sg = svc.refund_suggestion(svc._order(S))
        r = svc.refund(S, 0, sg["deduct_days"], "退回折抵并扣天数", "root", source_cents=sg["source_cents"])
        check("现金已退完：来源那笔带扣回天数，成功后会员被扣", r["deduct_days"] == sg["deduct_days"] > 0
              and r["status"] == "success" and user(access, u)["member_role"] is None, r)

        # 7) 排队中的那笔可以人工结束
        u, V, S = scenario("rf7")
        sg = svc.refund_suggestion(svc._order(S))
        mock.refund_mode = "pending"
        rows = svc.refund(S, sg["amount_cents"], sg["deduct_days"], "排队", "root", source_cents=sg["source_cents"])["group"]
        mock.refund_mode = "success"
        svc.resolve_refund(rows[1]["refund_no"], "mark_failed", "root", "改为线下退回")
        check("排队中的来源那笔可以人工结束", access.store.q1("SELECT status FROM refunds WHERE refund_no=?",
                                                     (rows[1]["refund_no"],))["status"] == "failed")

        # 7b) 回归（属性检查发现）：组里现金那笔失败 → 另起一笔现金退款成功 → 再重试失败那笔，不能多退
        u, V, S = scenario("rf7b")
        sg = svc.refund_suggestion(svc._order(S))
        mock.refund_mode = "failed"
        rows = svc.refund(S, sg["amount_cents"], sg["deduct_days"], "先失败", "root", source_cents=sg["source_cents"])["group"]
        mock.refund_mode = "success"
        svc.resolve_refund(rows[1]["refund_no"], "mark_failed", "root", "改走新的退款")
        sg2 = svc.refund_suggestion(svc._order(S))
        svc.refund(S, sg2["amount_cents"], sg2["deduct_days"], "另起一笔", "root")
        e = ex(lambda: svc.resolve_refund(rows[0]["refund_no"], "retry", "root"))
        so = svc._order(S)
        check("回归：失败那笔在余额变化后不能再重试（409），订单没有多退", isinstance(e, AccessError) and e.status == 409
              and so["refunded_cents"] <= so["paid_cents"], (e, dict(so)))

        # 8) 来源订单付款超过 300 天：提示可能超出渠道退款期限
        u = mkuser(access, "rf8")
        V = buy(u, "VIP 年卡")
        clock.advance(days=301)
        S = buy(u, "SVIP 年卡")
        sg = svc.refund_suggestion(svc._order(S))
        check("来源订单付款超过 300 天：建议里标记 old", sg["sources"] and sg["sources"][0]["old"], sg)
    finally:
        clock.restore()


def verify_property(rounds=400, seed=20261201):
    """随机：先买（同级可叠加）、可能升级（其中一部分先关单或挂起，期间对来源订单退款，再迟到付款或补开通）、
    两次退款之间随机推进 0–60 天、随机退款方式与渠道结果（成功/失败/处理中）、随机重试。
    每次退款操作都断言：这一次的金额 ≤ 按原始记录独立算出的可退额（V + 已扣回天数里还没退的部分 − 已退 − 在途）。"""
    clock = Clock()
    rnd = random.Random(seed)
    bad = []
    over_op = []

    def independent_avail(o):
        """不经过实现里的 _upgrade_avail，直接从开通记录和退款记录算。"""
        st = svc.store
        u = st.q1("SELECT * FROM users WHERE id=?", (o["user_id"],))
        alloc = svc._chain_allocation(u, svc.clock())[0] if u else {}
        secs = alloc.get(o["grant_id"], 0.0)
        unused = min(-(-int(secs) // DAY) if secs > 0 else 0, o["days"])
        d = -(st.q1("SELECT COALESCE(SUM(days),0) v FROM membership_grants WHERE source='refund' AND ref_id=?", (o["grant_id"],))["v"])
        rows = st.q("SELECT r.* FROM refunds r LEFT JOIN order_credits oc ON oc.id=r.credit_id WHERE r.order_id=? OR oc.order_id=?",
                    (o["id"], o["id"]))
        done = sum(r["amount_cents"] for r in rows if r["status"] == "success")
        busy = sum(r["amount_cents"] for r in rows if r["status"] in ("pending", "queued"))
        B = o["paid_cents"] + o["credit_cents"]
        return ceil_div(B * min(o["days"], unused + d), o["days"]) - done - busy, ceil_div(B * unused, o["days"]), d

    def do_refund(S, *a, **k):
        o = svc._order(S)
        if o["credit_cents"] and o["fulfillment"] == "granted":
            avail, v_now, d = independent_avail(o)
            before = {r["id"] for r in svc.store.q("SELECT id FROM refunds")}
            try:
                svc.refund(S, *a, **k)
            finally:
                new = [r for r in svc.store.q("SELECT * FROM refunds") if r["id"] not in before]
                tot = sum(r["amount_cents"] for r in new)
                if tot > max(0, avail) or (d == 0 and tot > v_now):
                    over_op.append((S, tot, avail, v_now, d))
        else:
            svc.refund(S, *a, **k)
    try:
        access, svc, mock, ids = setup()
        vip = [n for n in ids if n.startswith("VIP")]
        svip = [n for n in ids if n.startswith("SVIP")]
        orig = mock.refund

        def flaky(order, refund):
            mock.refund_mode = rnd.choice(["success", "success", "failed", "pending"])
            return orig(order, refund)
        mock.refund = flaky

        for i in range(rounds):
            u = mkuser(access, f"p{i}")
            try:
                for _ in range(rnd.randint(1, 2)):
                    no = svc.create(u, "web", ids[rnd.choice(vip)], "mock", "pc", confirm_upgrade=True)["order_no"]
                    pay(svc, mock, no)
                    clock.advance(seconds=rnd.randint(0, 40 * DAY))
                q = svc.quote(u, ids[rnd.choice(svip)])
                if not q["blocked"]:
                    S = svc.create(u, "web", q["plan_id"], "mock", "pc", confirm_upgrade=True)["order_no"]
                    detour = rnd.choice(["none", "none", "close", "held"])
                    if detour == "none":
                        pay(svc, mock, S)
                    else:
                        # 关单或挂起期间对来源订单退款（结果随机），然后迟到付款或补开通
                        if detour == "close":
                            local_close(svc, S, clock.t)
                        else:
                            access.store.x("UPDATE users SET disabled=1 WHERE id=?", (u,)); pay(svc, mock, S)
                            access.store.x("UPDATE users SET disabled=0 WHERE id=?", (u,))
                        clock.advance(seconds=rnd.randint(0, 20 * DAY))
                        srcs = access.store.q("SELECT s.order_no FROM order_credits oc JOIN orders s ON s.id=oc.source_id "
                                              "WHERE oc.order_id=?", (svc._order(S)["id"],))
                        for sr in srcs:
                            if rnd.random() < 0.7:
                                sgm = svc.refund_suggestion(svc._order(sr["order_no"]))
                                amt = sgm["amount_cents"] or sgm["refundable_cents"]
                                if amt > 0:
                                    try:
                                        svc.refund(sr["order_no"], rnd.randint(1, amt), rnd.randint(0, sgm["deduct_days"]),
                                                   "来源先退", "root")
                                    except Exception as e:     # noqa: BLE001
                                        if getattr(e, "status", None) not in (409, 422):
                                            raise
                        if rnd.random() < 0.5:
                            svc.sweep()
                        if detour == "close":
                            pay(svc, mock, S)
                        else:
                            try:
                                svc.fulfill(S, "root")
                            except Exception as e:     # noqa: BLE001
                                if getattr(e, "status", None) not in (409, 422):
                                    raise
                        svc.sweep()
                    clock.advance(seconds=rnd.randint(0, 120 * DAY))
                    for _ in range(rnd.randint(1, 3)):
                        o = svc._order(S)
                        if o["status"] not in ("paid", "partially_refunded"):
                            break
                        sg = svc.refund_suggestion(o)
                        mode = rnd.choice(["all", "cash", "part"])
                        try:
                            if mode == "all" and sg["source_cents"] and sg["amount_cents"] == sg["refundable_cents"]:
                                do_refund(S, sg["amount_cents"], sg["deduct_days"], "r", "root", source_cents=sg["source_cents"])
                            elif sg["amount_cents"] > 0:
                                amt = sg["amount_cents"] if mode != "part" else rnd.randint(1, sg["amount_cents"])
                                do_refund(S, amt, rnd.randint(0, sg["deduct_days"]), "r", "root")
                            elif sg["source_cents"]:
                                do_refund(S, 0, 0, "r", "root", source_cents=rnd.randint(1, sg["source_cents"]))
                        except Exception as e:     # noqa: BLE001  被规则拒绝（409/422）是允许的
                            if getattr(e, "status", None) not in (409, 422):
                                raise
                        clock.advance(seconds=rnd.randint(61, 60 * DAY))      # 两次退款之间推进 0–60 天（审查要求）
                        svc.sweep()
                        for r in access.store.q("SELECT * FROM refunds WHERE status='failed' AND group_no IS NOT NULL"):
                            if rnd.random() < 0.5:
                                try:
                                    svc.resolve_refund(r["refund_no"], "retry", "root")
                                except Exception as e:     # noqa: BLE001
                                    if getattr(e, "status", None) not in (409, 422):
                                        raise
                        svc.sweep()
            except Exception as e:      # noqa: BLE001
                if getattr(e, "status", None) not in (409, 422):
                    bad.append(f"第 {i} 轮异常：{e!r}")
        mock.refund = orig

        orders = access.store.q("SELECT * FROM orders WHERE paid_cents IS NOT NULL")
        over = [o["order_no"] for o in orders if o["refunded_cents"] + o["credited_cents"] > o["paid_cents"]]
        paid_total = sum(o["paid_cents"] for o in orders)
        ref_total = access.store.q1("SELECT COALESCE(SUM(amount_cents),0) v FROM refunds WHERE status='success'")["v"]
        neg = access.store.q("SELECT g.id, g.days, COALESCE((SELECT -SUM(r.days) FROM membership_grants r WHERE r.source='refund' "
                             "AND r.ref_id=g.id),0) d FROM membership_grants g WHERE g.source<>'refund' AND g.days>0")
        over_ded = [r["id"] for r in neg if r["d"] > r["days"]]
        ups = access.store.q("SELECT * FROM orders WHERE credit_cents>0 AND paid_cents IS NOT NULL")
        over_val = [o["order_no"] for o in ups if o["value_returned_cents"] > o["paid_cents"] + o["credit_cents"]]
        neg_exp = access.store.q1("SELECT COUNT(*) c FROM users WHERE member_role IS NOT NULL AND member_expires_at IS NULL")["c"]
        n_up = len(ups)
        n_grp = access.store.q1("SELECT COUNT(DISTINCT group_no) c FROM refunds WHERE group_no IS NOT NULL")["c"]
        n_cu = access.store.q1("SELECT COUNT(*) c FROM orders WHERE held_reason='credit_unavailable'")["c"]
        n_late = access.store.q1("SELECT COUNT(*) c FROM audit_log WHERE action IN ('late_payment','order_fulfill')")["c"]
        check(f"属性检查 {rounds} 轮（升级 {n_up} 笔、退款组 {n_grp} 组、迟到付款或补开通 {n_late} 次、"
              f"其中重新核对后挂起 {n_cu} 笔）：没有意外异常", not bad, bad[:3])
        check("属性检查覆盖到了「关单或挂起期间来源被退款」的路径", n_cu > 5 and n_late > 5, (n_cu, n_late))
        check("属性：每笔订单 已退 + 已折抵 ≤ 实付", not over, over[:5])
        check("属性：每一次退款操作 ≤ 当时独立算出的可退额（没有扣回过天数时 ≤ 当时的 V）", not over_op, over_op[:3])
        mism = [o["order_no"] for o in access.store.q("SELECT * FROM orders WHERE credit_cents>0 AND paid_cents IS NOT NULL")
                if o["value_returned_cents"] < access.store.q1(
                    "SELECT COALESCE(SUM(r.amount_cents),0) v FROM refunds r LEFT JOIN order_credits oc ON oc.id=r.credit_id "
                    "WHERE r.status='success' AND (r.order_id=? OR oc.order_id=?)", (o["id"], o["id"]))["v"]]
        check("属性：升级订单记的「已退回用户」不少于成功退款的实际合计", not mism, mism[:5])
        check("属性：退出的现金合计 ≤ 收到的现金合计", ref_total <= paid_total, (ref_total, paid_total))
        check("属性：每条开通记录被扣回的天数不超过它本身（会员天数不为负）", not over_ded, over_ded[:5])
        check("属性：升级订单退回用户的合计 ≤ 实付 + 折抵", not over_val, over_val[:5])
        check("属性：没有会员等级而无到期日的账号", neg_exp == 0)
        check("属性检查确实覆盖到了升级和退款组", n_up > 50 and n_grp > 10, (n_up, n_grp))
    finally:
        clock.restore()


def verify_review_fixes():
    """总控审查（ZS-143-一期审查意见.md）各条的固定用例：r01 A/B/C、r02 A/B/C、r03 a/b/c、r08、r09 A/B、第 9、10 条。"""
    from insight_api.access.service import AccessError
    from insight_api.payments.channels.base import ChannelError
    clock = Clock()
    try:
        access, svc, mock, ids = setup()

        def buy(uid, name):
            no = svc.create(uid, "web", ids[name], "mock", "pc", confirm_upgrade=True)["order_no"]
            pay(svc, mock, no)
            return no

        def V(o, unused):
            return ceil_div((o["paid_cents"] + o["credit_cents"]) * unused, o["days"])

        def group_total(r):
            return sum(x["amount_cents"] for x in r.get("group", [r]) if x["status"] == "success")

        # ---- 1. 上限随使用天数下降（r01）
        u = mkuser(access, "f1a"); buy(u, "VIP 月卡"); clock.advance(days=10); U = buy(u, "SVIP 月卡")
        sg = svc.refund_suggestion(svc._order(U))
        mock.refund_mode = "failed"
        r = svc.refund(U, sg["amount_cents"], sg["deduct_days"], "第 0 天被拒", "root", source_cents=sg["source_cents"])
        mock.refund_mode = "success"
        for x in r["group"]:
            if x["status"] == "queued":
                svc.resolve_refund(x["refund_no"], "mark_failed", "root", "放弃")
        clock.advance(days=29)
        o = svc._order(U); sg = svc.refund_suggestion(o)
        check("审查 1A：被拒的发起不留痕迹；第 29 天建议合计 = 当时的 V（3330）", sg["amount_cents"] + sg["source_cents"] == V(o, 1) == 3330, sg)
        e = ex(lambda: svc.resolve_refund(r["group"][0]["refund_no"], "retry", "root"))
        check("审查 1C：第 29 天重试第 0 天的失败组：金额不再成立，409", isinstance(e, AccessError) and e.status == 409, e)
        r = svc.refund(U, sg["amount_cents"], sg["deduct_days"], "第 29 天", "root", source_cents=sg["source_cents"])
        check("审查 1A：第 29 天一次退出 ≤ V", group_total(r) <= 3330, group_total(r))

        u = mkuser(access, "f1b"); buy(u, "VIP 月卡"); clock.advance(days=10); U = buy(u, "SVIP 月卡")
        svc.refund(U, 33300, 10, "部分：10 天", "root")
        clock.advance(days=10)
        o = svc._order(U); sg = svc.refund_suggestion(o)
        r = svc.refund(U, sg["amount_cents"], sg["deduct_days"], "退剩余", "root", source_cents=sg["source_cents"])
        check("审查 1B：部分退款 10 天后退剩余：这一次 ≤ 当时的 V（33300）", group_total(r) == V(o, 10) == 33300, group_total(r))
        check("审查 1B：合计 = 实付 + 折抵 × (10+10)/30（没有多退）", svc._order(U)["value_returned_cents"] == 66600)

        # ---- 9. 只退现金也按可退额封顶
        u = mkuser(access, "f9"); buy(u, "VIP 月卡"); clock.advance(days=10); U = buy(u, "SVIP 月卡")
        clock.advance(days=25)
        o = svc._order(U)
        e = ex(lambda: svc.refund(U, o["amount_cents"], 0, "只退现金超过 V", "root"))
        check("审查 9：升级订单只退现金也不超过此刻可退额（422）", isinstance(e, AccessError) and e.status == 422, e)

        # ---- 2. 折抵重新生效前重新核对（r02）
        u = mkuser(access, "f2a"); M = buy(u, "VIP 月卡"); clock.advance(days=10)
        U = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)["order_no"]
        access.store.x("UPDATE users SET disabled=1 WHERE id=?", (u,)); pay(svc, mock, U)
        access.store.x("UPDATE users SET disabled=0 WHERE id=?", (u,))
        clock.advance(days=25)
        e = ex(lambda: svc.fulfill(U, "root"))
        o = svc._order(U)
        check("审查 2A：挂起 25 天后补开通，来源订单已用完：409，挂起原因改为 credit_unavailable，来源不被折抵",
              isinstance(e, AccessError) and e.status == 409 and o["held_reason"] == "credit_unavailable"
              and svc._order(M)["credited_cents"] == 0, (e, o["held_reason"]))
        check("审查 2A：这笔可以原路全额退款", svc.refund(U, o["paid_cents"], 0, "折抵失效", "root")["status"] == "success")

        u = mkuser(access, "f2b"); M = buy(u, "VIP 月卡"); clock.advance(days=20)
        U = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)["order_no"]
        local_close(svc, U, clock.t)
        sg = svc.refund_suggestion(svc._order(M))
        svc.refund(M, sg["amount_cents"], sg["deduct_days"], "退未使用", "root")
        pay(svc, mock, U)
        o, m = svc._order(U), svc._order(M)
        check("审查 2B：来源已退过未使用部分，迟到付款不再按旧数折抵：挂起 credit_unavailable",
              o["fulfillment"] == "held" and o["held_reason"] == "credit_unavailable" and m["credited_cents"] == 0, dict(o))

        for path in ("迟到付款", "补开通"):
            u = mkuser(access, "f2c" + ("p" if path == "迟到付款" else "f")); M = buy(u, "VIP 季卡"); clock.advance(days=18)
            U = svc.create(u, "web", ids["SVIP 年卡"], "mock", "pc", confirm_upgrade=True)["order_no"]
            if path == "迟到付款":
                local_close(svc, U, clock.t)
            else:
                access.store.x("UPDATE users SET disabled=1 WHERE id=?", (u,)); pay(svc, mock, U)
                access.store.x("UPDATE users SET disabled=0 WHERE id=?", (u,))
            mock.refund_mode = "pending"
            sg = svc.refund_suggestion(svc._order(M))
            rf = svc.refund(M, sg["amount_cents"], sg["deduct_days"], "退未使用", "root")
            mock.refund_mode = "success"
            if path == "迟到付款":
                pay(svc, mock, U)
            else:
                ex(lambda: svc.fulfill(U, "root"))
            mock.refunds[rf["refund_no"]].status = "success"; clock.advance(seconds=61); svc.sweep()
            m, o = svc._order(M), svc._order(U)
            check(f"审查 2C（{path}）：来源有处理中的退款时折抵不生效；退款完成后 已退 + 已折抵 ≤ 实付",
                  o["fulfillment"] == "held" and o["held_reason"] == "credit_unavailable"
                  and m["refunded_cents"] + m["credited_cents"] <= m["paid_cents"], (dict(o), dict(m)))

        # ---- 3. 等级变了以后不复用旧的待支付订单（r03 c）
        u = mkuser(access, "f3")
        old = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc")["order_no"]           # 免费时下的单，未付
        buy(u, "VIP 月卡")
        e = ex(lambda: svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc"))
        check("审查 3：等级变了再点同一套餐：不复用旧单，要求升级确认（409）", isinstance(e, AccessError) and e.status == 409
              and svc._order(old)["status"] == "closed", (e, svc._order(old)["status"]))
        r = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)
        check("审查 3：确认后是一张新的升级单，带折抵", r["order_no"] != old and svc._order(r["order_no"])["credit_cents"] > 0)
        u2 = mkuser(access, "f3b")
        stale = svc.create(u2, "web", ids["SVIP 月卡"], "mock", "pc")["order_no"]
        buy(u2, "VIP 月卡")
        pay(svc, mock, stale)                                    # 用户拿着旧的支付页直接付了原价
        so = svc._order(stale)
        check("审查 3：旧的原价单在等级变化后被付款：挂起 requote_needed，VIP 不被挤出",
              so["fulfillment"] == "held" and so["held_reason"] == "requote_needed" and user(access, u2)["member_role"] == "vip", dict(so))

        # ---- 4. 只退来源部分时幂等键按整组生效（r03 a）
        u = mkuser(access, "f4"); M = buy(u, "VIP 月卡"); clock.advance(days=10); U = buy(u, "SVIP 月卡")
        o = svc._order(U); sg = svc.refund_suggestion(o)
        svc.refund(U, sg["amount_cents"], sg["deduct_days"], "只退现金", "root", request_key="k0")
        sg2 = svc.refund_suggestion(svc._order(U))
        part = min(10000, sg2["source_cents"])
        r1 = svc.refund(U, 0, 0, "退回部分折抵", "root", request_key="k1", source_cents=part)
        r2 = svc.refund(U, 0, 0, "退回部分折抵", "root", request_key="k1", source_cents=part)
        check("审查 4：同一幂等键的只退来源请求只退一次", r1["refund_no"] == r2["refund_no"] and svc._order(M)["refunded_cents"] == part,
              (r1["refund_no"], r2["refund_no"], svc._order(M)["refunded_cents"]))

        # ---- 5. 渠道查单一直失败：过期足够久后按未确认超时关单并释放（r03 b）
        u = mkuser(access, "f5"); M = buy(u, "VIP 月卡")
        U = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)["order_no"]
        mock.fail_calls = True
        clock.advance(seconds=16 * 60); svc.sweep()
        mid = svc._order(U)["status"]
        clock.advance(seconds=10 * 60 + 61); svc.sweep()
        mock.fail_calls = False
        o = svc._order(U)
        check("审查 5：查单失败时先不关；过期 10 分钟后按 timeout_unconfirmed 关单并释放折抵", mid == "pending"
              and o["status"] == "closed" and o["close_reason"] == "timeout_unconfirmed"
              and access.store.q1("SELECT status FROM order_credits WHERE order_id=?", (o["id"],))["status"] == "released", dict(o))

        # ---- 6. 排队孤儿由定时任务补推（r08）
        u = mkuser(access, "f6"); buy(u, "VIP 月卡"); clock.advance(days=10); U = buy(u, "SVIP 月卡")
        sg = svc.refund_suggestion(svc._order(U))
        orig = svc._advance_group
        svc._advance_group = lambda g: (_ for _ in ()).throw(RuntimeError("进程在这里退出"))
        ex(lambda: svc.refund(U, sg["amount_cents"], sg["deduct_days"], "x", "root", source_cents=sg["source_cents"]))
        svc._advance_group = orig
        clock.advance(seconds=61); svc.sweep()
        g = svc.refund_groups(svc._order(U)["id"])[0]
        check("审查 6：排队的那笔由定时任务补推，组 done", g["state"] == "done", g["state"])

        # ---- 7. create 里折抵在事务里算：别的写入插不进来（r09 A）
        u = mkuser(access, "f7"); M = buy(u, "VIP 月卡"); clock.advance(days=20)
        orig_uc = svc._upgrade_credits
        state = {}

        def gap(*a, **k):
            out = orig_uc(*a, **k)
            sg = svc.refund_suggestion(svc._order(M))
            state["e"] = ex(lambda: svc.refund(M, sg["amount_cents"], sg["deduct_days"], "插在中间", "root"))
            return out
        svc._upgrade_credits = gap
        svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)
        svc._upgrade_credits = orig_uc
        check("审查 7：折抵计算和锁定在同一个事务里，中途的退款写入进不来", state["e"] is not None
              and svc._order(M)["refunded_cents"] == 0, state.get("e"))

        # ---- 8. 来源订单旧的失败退款后来被确认成功（r09 B）
        u = mkuser(access, "f8"); M = buy(u, "VIP 月卡"); mock.refund_mode = "failed"
        rf = svc.refund(M, 40000, 0, "x", "root"); mock.refund_mode = "success"
        U = buy(u, "SVIP 月卡")
        h, b = mock.make_notify(M, 40000, kind="refund", refund_no=rf["refund_no"], refund_status="SUCCESS")
        svc.handle_notify("mock", h, b)
        m, o = svc._order(M), svc._order(U)
        check("审查 8：迟到确认的退款：超出部分从折抵冲回，已退 + 已折抵 ≤ 实付，升级订单标记 credit_overlap",
              m["refunded_cents"] + m["credited_cents"] <= m["paid_cents"] and o["attention"] == "credit_overlap"
              and access.store.q1("SELECT 1 FROM audit_log WHERE action='credit_overlap'"), (dict(m), o["attention"]))
        sg = svc.refund_suggestion(svc._order(U))
        check("审查 8：之后升级订单的可退额已扣除冲回部分（不再多退）",
              sg["amount_cents"] + sg["source_cents"] + svc._order(U)["value_returned_cents"] <= o["paid_cents"] + o["credit_cents"])

        # ---- 10. 折抵公式按方案：⌈未使用 ×（实付 − 已退）÷ 天数⌉
        u = mkuser(access, "f10"); M = buy(u, "VIP 季卡")
        svc.refund(M, 10000, 0, "补偿 100 元", "root")
        clock.advance(days=30)
        q = svc.quote(u, ids["SVIP 年卡"])
        # 第二轮 2 起改为和退款一致的口径：⌈实付 ×（未使用 + 已扣回）÷ 天数⌉ − 已退 − 已折抵；补偿性退款没扣天数，只减已退的钱
        check("审查 10 / 第二轮 2：来源订单退过 100 元补偿后，折抵 = ⌈134700 × 60 ÷ 90⌉ − 10000", q["credit_cents"] == ceil_div(134700 * 60, 90) - 10000, q)
    finally:
        clock.restore()


def verify_round2():
    """总控第二轮（审查意见末尾「第二轮」）合并前要改的四条：情况 8、9、10、11、12（t02_new_formula.py）。"""
    from insight_api.access.service import AccessError
    clock = Clock()
    try:
        access, svc, mock, ids = setup()
        st = access.store

        def buy(uid, name):
            no = svc.create(uid, "web", ids[name], "mock", "pc", confirm_upgrade=True)["order_no"]
            pay(svc, mock, no)
            return no

        # 情况 8：折抵口径和退款一致（扣过天数的退款之后不少算）
        u = mkuser(access, "r8"); M = buy(u, "VIP 月卡")
        svc.refund(M, 16634, 10, "退 10 天", "root")
        q = svc.quote(u, ids["SVIP 月卡"]); sg = svc.refund_suggestion(svc._order(M))
        check("第二轮 2：扣过 10 天的部分退款后，折抵 = 同样 20 天的退款建议（33266）",
              q["credit_cents"] == sg["amount_cents"] == 33266, (q["credit_cents"], sg["amount_cents"]))
        u = mkuser(access, "r8b"); buy(u, "VIP 月卡"); clock.advance(days=20); M2 = buy(u, "VIP 季卡")
        svc.refund(M2, 5000, 0, "补偿", "root"); clock.advance(days=5)
        q = svc.quote(u, ids["SVIP 年卡"])
        got = sorted(x["cents"] for x in q["sources"])
        check("第二轮 2：没扣天数的补偿性退款只减已退的钱（季卡 134700−5000，月卡 ⌈5×49900÷30⌉）",
              got == sorted([134700 - 5000, ceil_div(5 * 49900, 30)]), q["sources"])

        # 情况 9：带折抵的升级单待支付期间又续了低等级，再付款 → 挂起 requote_needed
        u = mkuser(access, "r9"); buy(u, "VIP 月卡"); clock.advance(days=10)
        U = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)["order_no"]
        M2 = buy(u, "VIP 季卡")
        pay(svc, mock, U)
        o = svc._order(U)
        check("第二轮 1：升级单待支付期间又续了 VIP，再付款：挂起 requote_needed，续费那笔不作废",
              o["fulfillment"] == "held" and o["held_reason"] == "requote_needed" and user(access, u)["member_role"] == "vip"
              and svc.refund_suggestion(svc._order(M2))["amount_cents"] > 0, dict(o))

        # 情况 10：挂起的原价 SVIP 单，期间买了 VIP 年卡，再补开通 → 409，挂起 requote_needed
        u = mkuser(access, "r10"); P = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc")["order_no"]
        st.x("UPDATE users SET disabled=1 WHERE id=?", (u,)); pay(svc, mock, P); st.x("UPDATE users SET disabled=0 WHERE id=?", (u,))
        MY = buy(u, "VIP 年卡")
        e = ex(lambda: svc.fulfill(P, "root"))
        check("第二轮 1：补开通前重新报价：已成升级时 409，挂起 requote_needed，VIP 年卡不作废",
              isinstance(e, AccessError) and e.status == 409 and svc._order(P)["held_reason"] == "requote_needed"
              and user(access, u)["member_role"] == "vip" and svc.refund_suggestion(svc._order(MY))["amount_cents"] > 0, (e, svc._order(P)["held_reason"]))

        # 情况 11：来源那笔「失败 → 另一组已退回同一折抵 → 旧行又被确认成功」
        u = mkuser(access, "r11"); M = buy(u, "VIP 月卡"); clock.advance(days=10); U = buy(u, "SVIP 月卡")
        svc.refund(U, svc._order(U)["amount_cents"], 30, "现金", "root")
        mock.refund_mode = "failed"; r1 = svc.refund(U, 0, 0, "退回折抵", "root", source_cents=20000); mock.refund_mode = "success"
        svc.refund(U, 0, 0, "再退回折抵", "root", source_cents=20000)
        h, b = mock.make_notify(M, 20000, kind="refund", refund_no=r1["refund_no"], refund_status="SUCCESS")
        svc.handle_notify("mock", h, b)
        m, o = svc._order(M), svc._order(U)
        cr = st.q1("SELECT * FROM order_credits WHERE source_id=?", (m["id"],))
        check("第二轮 3：渠道自相矛盾时数字不变成负的、不超上限（已折抵 ≥ 0，退回 ≤ 折抵额）",
              m["credited_cents"] >= 0 and cr["returned_cents"] <= cr["cents"], (dict(m), dict(cr)))
        check("第二轮 3：多退的情况被标出：来源订单和升级订单都标 refund_overrun，写审计",
              m["attention"] == "refund_overrun" and o["attention"] == "refund_overrun"
              and st.q1("SELECT 1 FROM audit_log WHERE action='refund_overrun'"), (m["attention"], o["attention"]))

        # 情况 12：52 个已停止的组排在前面，孤儿排队行仍能被推进
        for i in range(52):
            u = mkuser(access, f"r12s{i}"); buy(u, "VIP 月卡"); U = buy(u, "SVIP 月卡")
            sg = svc.refund_suggestion(svc._order(U)); mock.refund_mode = "failed"
            svc.refund(U, sg["amount_cents"], sg["deduct_days"], "x", "root", source_cents=sg["source_cents"]); mock.refund_mode = "success"
        u = mkuser(access, "r12o"); buy(u, "VIP 月卡"); U = buy(u, "SVIP 月卡")
        sg = svc.refund_suggestion(svc._order(U)); orig = svc._advance_group
        svc._advance_group = lambda g: (_ for _ in ()).throw(RuntimeError("进程退出"))
        ex(lambda: svc.refund(U, sg["amount_cents"], sg["deduct_days"], "x", "root", source_cents=sg["source_cents"]))
        svc._advance_group = orig
        clock.advance(seconds=120); svc.sweep()
        sts = [r["status"] for r in st.q("SELECT r.status FROM refunds r JOIN orders o ON o.id=r.order_id WHERE o.user_id=? "
                                         "ORDER BY r.id", (u,))]
        check("第二轮 4：52 个已停止的组不挡住孤儿排队行，一轮定时任务就推进", sts and all(x == "success" for x in sts), sts)
    finally:
        clock.restore()


def verify_invite_lower():
    """当前真实等级更高时，拒绝兑换低等级邀请码（总控第二轮答复）：不消耗邀请码、不改会员；同等级和免费用户照常。"""
    from insight_api.access.service import AccessError
    clock = Clock()
    try:
        access, svc, mock, ids = setup()
        st = access.store
        u = mkuser(access, "inv1")
        no = svc.create(u, "web", ids["VIP 月卡"], "mock", "pc")["order_no"]; pay(svc, mock, no)
        clock.advance(days=5)
        S = svc.create(u, "web", ids["SVIP 月卡"], "mock", "pc", confirm_upgrade=True)["order_no"]; pay(svc, mock, S)
        before = dict(user(access, u))
        vip_code = access.create_invites("vip", 30, 1, 1, None, "", "root", None)[0]
        e = ex(lambda: access.redeem(u, vip_code, "127.0.0.1"))
        inv = st.q1("SELECT * FROM invite_codes ORDER BY id DESC LIMIT 1")
        check("SVIP 期间兑换 VIP 邀请码：409「当前等级更高，到期后再兑换」", isinstance(e, AccessError) and e.status == 409
              and "到期后再兑换" in e.detail, e)
        check("被拒的兑换不消耗邀请码、不改会员", inv["used_count"] == 0 and dict(user(access, u))["member_expires_at"] == before["member_expires_at"])
        check("升级订单仍在会员链上，建议退款不变为 0", svc.refund_suggestion(svc._order(S))["amount_cents"] > 0)
        svip_code = access.create_invites("svip", 7, 1, 1, None, "", "root", None)[0]
        r = access.redeem(u, svip_code, "127.0.0.1")
        check("同等级邀请码照常延长", r["role"] == "svip" and r["member_expires_at"] > before["member_expires_at"])
        f = mkuser(access, "inv2")
        check("免费用户兑换 VIP 邀请码照常", access.redeem(f, access.create_invites("vip", 7, 1, 1, None, "", "root", None)[0],
                                                     "127.0.0.2")["role"] == "vip")
        clock.advance(days=40)
        check("SVIP 到期后，原来那张 VIP 邀请码可以兑换", access.redeem(u, vip_code, "127.0.0.1")["role"] == "vip")
    finally:
        clock.restore()


def verify_http():
    """接口层：报价、升级确认、后台详情的四项金额与折抵关系、后台退款带来源退回。"""
    from fastapi.testclient import TestClient
    spec = importlib.util.spec_from_file_location("access_suite", ROOT / "scripts/sandbox/2026-10-15_verify_insight_access.py")
    suite = importlib.util.module_from_spec(spec); spec.loader.exec_module(suite)
    Client, PW, make_app = suite.Client, suite.PW, suite.make_app
    with TestClient(make_app(INSIGHT_PAYMENT_ENABLED="1", INSIGHT_PAY_CHANNELS="mock", INSIGHT_PAY_PUBLIC_BASE="http://testserver"),
                    base_url="http://testserver") as tc:
        adm = Client(tc)
        adm.login("root", "Init-Passw0rd-1")
        adm.post("/api/v1/auth/change-password", json={"old_password": "Init-Passw0rd-1", "new_password": "Admin-Passw0rd-2"})
        adm.login("root", "Admin-Passw0rd-2")
        pid = {}
        for name, role, days, price in SIX:
            pid[name] = adm.post("/api/v1/admin/plans", json={"name": name, "role": role, "duration_days": days,
                                                              "price_cents": price}).json()["id"]
            adm.put(f"/api/v1/admin/plans/{pid[name]}", json={"name": name, "role": role, "duration_days": days,
                                                               "price_cents": price, "listed": True})
        tc.post("/api/v1/auth/register", json={"username": "httpbuyer", "password": PW, "accept_terms": True})
        u = Client(tc); u.login("httpbuyer", PW)
        q = u.get(f"/api/v1/orders/quote?plan_id={pid['VIP 月卡']}").json()
        check("接口：首次购买报价不是升级、实付 = 标价", q["upgrade"] is False and q["amount_cents"] == 49900, q)
        no = u.post("/api/v1/orders", json={"plan_id": pid["VIP 月卡"], "channel": "mock", "scene": "pc"}).json()["order_no"]
        tc.post(f"/api/v1/pay/mock/{no}/pay?mode=ok")
        q = u.get(f"/api/v1/orders/quote?plan_id={pid['SVIP 月卡']}").json()
        check("接口：升级报价带来源订单和折抵", q["upgrade"] and q["credit_cents"] > 0 and q["sources"][0]["order_no"] == no
              and "order_id" not in q["sources"][0], q)
        r = u.post("/api/v1/orders", json={"plan_id": pid["SVIP 月卡"], "channel": "mock", "scene": "pc"})
        check("接口：升级未确认 409", r.status_code == 409, r.text)
        r = u.post("/api/v1/orders", json={"plan_id": pid["SVIP 月卡"], "channel": "mock", "scene": "pc", "confirm_upgrade": True})
        body = r.json()
        check("接口：确认后下单，渠道金额 = 实付", r.status_code == 200 and body["amount_cents"] == q["amount_cents"], body)
        tc.post(f"/api/v1/pay/mock/{body['order_no']}/pay?mode=ok")
        mine = u.get(f"/api/v1/orders/{body['order_no']}").json()
        check("接口：用户侧订单带标价和折抵", mine["list_cents"] == 99900 and mine["credit_cents"] == q["credit_cents"], mine)
        d = adm.get(f"/api/v1/admin/orders/{body['order_no']}").json()
        check("后台详情：折抵来源、建议里的现金与来源两部分", d["credits_used"][0]["source_no"] == no
              and d["refund_suggestion"]["source_cents"] == q["credit_cents"], d["refund_suggestion"])
        d0 = adm.get(f"/api/v1/admin/orders/{no}").json()
        check("后台详情：来源订单显示被哪张订单折抵", d0["credited_to"][0]["order_no"] == body["order_no"])
        sg = d["refund_suggestion"]
        r = adm.post(f"/api/v1/admin/orders/{body['order_no']}/refund", json={
            "amount_cents": sg["amount_cents"], "deduct_days": sg["deduct_days"], "reason": "接口测试",
            "source_cents": sg["source_cents"], "request_key": "k1"})
        rb = r.json()
        check("后台退款带来源退回：返回两笔、都成功", r.status_code == 200 and len(rb.get("group", [])) == 2
              and all(x["status"] == "success" for x in rb["group"]), rb)
        g = adm.get(f"/api/v1/admin/orders/{body['order_no']}").json()["refund_groups"]
        check("后台详情：退款组 done", g and g[0]["state"] == "done", g)


def main():
    verify_upgrade()
    verify_refunds()
    verify_review_fixes()
    verify_round2()
    verify_invite_lower()
    verify_http()
    verify_property()
    if "--long" in sys.argv:                    # 发布前多跑几组种子
        for seed in (1, 2, 3, 42, 777):
            verify_property(rounds=1500, seed=seed)
    print("| 检查 | 结果 |\n|---|---|")
    for name, ok, detail in RESULTS:
        print(f"| {name} | {'✅' if ok else '❌ ' + detail} |")
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} 通过")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
