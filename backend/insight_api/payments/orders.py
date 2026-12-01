"""订单、通知处理、开通、退款（openspec add-online-membership-purchase-v1 design §1–§7）。

要点：
- 金额只取下单时的套餐快照；不信前端。
- 置为已支付和开通在同一个事务里；以 UPDATE … WHERE status IN ('pending','closed') 的影响行数做幂等。
- 钱已收但开通不了（降级被拒 / 账号已注销或停用 / 金额不符）：订单仍记已支付，fulfillment='held'，不回滚收款。
- 退款按「未使用天数」给建议值（§7），向上取整；退款成功后才扣回会员时长。
"""
from __future__ import annotations

import json
import logging
import math
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from ..access.service import AccessError, AccessService
from ..access.store import sha256
from .channels.base import ChannelError, Notice, NotifyRejected

logger = logging.getLogger(__name__)
CN = timezone(timedelta(hours=8))
ORDER_TTL = 15 * 60
MAX_PENDING = 5
QUERY_GAP = 5
DAY = 86400

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_no TEXT UNIQUE NOT NULL, user_id INTEGER NOT NULL,
  plan_id INTEGER, plan_name TEXT NOT NULL, role TEXT NOT NULL, days INTEGER NOT NULL, amount_cents INTEGER NOT NULL,
  channel TEXT NOT NULL, scene TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', fulfillment TEXT,
  held_reason TEXT, refunded_cents INTEGER NOT NULL DEFAULT 0, paid_cents INTEGER, channel_trade_no TEXT,
  grant_id INTEGER, created_at REAL NOT NULL, expires_at REAL NOT NULL, paid_at REAL, closed_at REAL,
  close_reason TEXT, last_query_at REAL, invoiced_at REAL, invoice_note TEXT, pay_payload TEXT,
  is_test INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_orders_user ON orders(user_id, id);
CREATE INDEX IF NOT EXISTS ix_orders_status ON orders(status, expires_at);
CREATE TABLE IF NOT EXISTS payment_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, channel TEXT NOT NULL, kind TEXT NOT NULL,
  order_no TEXT, event_key TEXT, verified INTEGER NOT NULL, outcome TEXT NOT NULL, body_sha256 TEXT);
CREATE TABLE IF NOT EXISTS refunds(
  id INTEGER PRIMARY KEY AUTOINCREMENT, refund_no TEXT UNIQUE NOT NULL, order_id INTEGER NOT NULL,
  amount_cents INTEGER NOT NULL, deduct_days INTEGER NOT NULL DEFAULT 0, reason TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', channel_refund_no TEXT, actor TEXT NOT NULL, created_at REAL NOT NULL,
  finished_at REAL, fail_reason TEXT, grant_id INTEGER, request_key TEXT);
CREATE INDEX IF NOT EXISTS ix_refunds_order ON refunds(order_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_refunds_pending ON refunds(order_id) WHERE status='pending';
CREATE UNIQUE INDEX IF NOT EXISTS ux_refunds_key ON refunds(order_id, request_key) WHERE request_key IS NOT NULL;
"""

PAID_STATES = ("paid", "partially_refunded", "refunded")
SWEEP_BATCH = 50
UNCONFIRMED_CLOSE_AFTER = 10 * 60     # 过了渠道 time_expire 10 分钟仍关不掉：渠道已不可能再收款，本地关闭
REJECT_LOG_PER_MIN = 30
NO_GRANT_REASONS = ("amount_mismatch", "amount_unknown")


def new_order_no(now: float) -> str:
    return "DK" + datetime.fromtimestamp(now, CN).strftime("%Y%m%d%H%M%S") + f"{secrets.randbelow(10 ** 8):08d}"


class OrderService:
    def __init__(self, access: AccessService, channels: Dict[str, Any], clock: Callable[[], float] = time.time):
        self.access = access
        self.store = access.store
        self.channels = channels
        self.clock = clock
        self._rejects = [0.0, 0]          # [分钟起点, 本分钟已记录的拒绝数]
        with self.store._lock:
            self.store._conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ 工具
    def _order(self, order_no: str):
        return self.store.q1("SELECT * FROM orders WHERE order_no=?", (order_no,))

    def _channel(self, name: str):
        ch = self.channels.get(name)
        if ch is None:
            raise AccessError(422, "该支付方式暂不可用")
        return ch

    def _event(self, channel: str, kind: str, order_no: Optional[str], event_key: str, verified: bool,
               outcome: str, body: bytes = b"") -> None:
        self.store.x("INSERT INTO payment_events(at,channel,kind,order_no,event_key,verified,outcome,body_sha256)"
                     " VALUES(?,?,?,?,?,?,?,?)", (self.clock(), channel, kind, order_no, event_key, int(verified),
                                                  outcome, sha256(body.decode("utf-8", "replace")) if body else None))

    @staticmethod
    def public(o) -> Dict[str, Any]:
        """用户可见的订单字段。"""
        out = {k: o[k] for k in ("order_no", "plan_name", "role", "days", "amount_cents", "channel", "scene", "status",
                                 "fulfillment", "refunded_cents", "created_at", "expires_at", "paid_at", "closed_at")}
        if o["is_test"]:
            out["is_test"] = True
        return out

    # ------------------------------------------------------------------ 下单
    def available(self) -> Dict[str, List[str]]:
        return {name: sorted(ch.scenes) for name, ch in self.channels.items()}

    def create(self, user_id: int, client: str, plan_id: int, channel: str, scene: str, *,
               tester: bool = False, formal: bool = True) -> Dict[str, Any]:
        if client == "mp":
            raise AccessError(403, "请到网页端购买")
        ch = self._channel(channel)
        if scene not in ch.scenes:
            raise AccessError(422, "该支付方式不支持当前场景")
        # 正式套餐：上架且非测试（付费开关打开时）；测试套餐：只有门槛测试名单能买
        conds = (["(listed=1 AND test_only=0)"] if formal else []) + (["test_only=1"] if tester else [])
        plan = self.store.q1(f"SELECT * FROM plans WHERE id=? AND ({' OR '.join(conds) or '0'})", (plan_id,))
        if not plan:
            raise AccessError(404, "套餐不存在或已下架")
        if plan["price_cents"] <= 0:
            raise AccessError(422, "该套餐不支持在线购买")
        user = self.store.q1("SELECT * FROM users WHERE id=?", (user_id,))
        if not user or user["disabled"] or user["deleted_at"]:
            raise AccessError(403, "账号不可用")
        cur = self.access.actual_role(user)
        if cur != "free" and self.access._rank(cur) > self.access._rank(plan["role"]):
            raise AccessError(409, f"你当前的等级（{self.access.role_label(cur)}）高于所选套餐，不能购买")
        now = self.clock()
        reuse = self.store.q1("SELECT * FROM orders WHERE user_id=? AND plan_id=? AND channel=? AND scene=? "
                              "AND status='pending' AND expires_at>? AND amount_cents=? ORDER BY id DESC LIMIT 1",
                              (user_id, plan_id, channel, scene, now + 60, plan["price_cents"]))
        if reuse and reuse["pay_payload"]:
            # 复用订单直接返回已生成的支付参数，不再调用渠道
            return {"order_no": reuse["order_no"], "amount_cents": reuse["amount_cents"],
                    "expires_at": reuse["expires_at"], "pay": json.loads(reuse["pay_payload"])}
        if reuse:
            order = reuse
        else:
            no = new_order_no(now)
            with self.store.tx() as c:       # 数和插在同一个事务里
                n = c.execute("SELECT COUNT(*) FROM orders WHERE user_id=? AND status='pending' AND expires_at>?",
                              (user_id, now)).fetchone()[0]
                if n >= MAX_PENDING:
                    raise AccessError(429, "待支付订单过多，请先完成或取消已有订单")
                c.execute("INSERT INTO orders(order_no,user_id,plan_id,plan_name,role,days,amount_cents,channel,scene,"
                          "created_at,expires_at,is_test) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                          (no, user_id, plan_id, plan["name"], plan["role"], plan["duration_days"], plan["price_cents"],
                           channel, scene, now, now + ORDER_TTL, int(bool(plan["test_only"]))))
            order = self._order(no)
            self.store.audit(user["username"], "order_create", no, {"plan_id": plan_id, "amount_cents": plan["price_cents"],
                                                                     "channel": channel, "test": bool(plan["test_only"])})
        try:
            pay = ch.create(dict(order), scene)
        except ChannelError as e:
            logger.warning("channel create failed: %s", e)
            raise AccessError(502, "支付渠道暂不可用，请稍后再试")
        self.store.x("UPDATE orders SET pay_payload=? WHERE id=?", (json.dumps(pay, ensure_ascii=False), order["id"]))
        return {"order_no": order["order_no"], "amount_cents": order["amount_cents"], "expires_at": order["expires_at"],
                "pay": pay}

    # ------------------------------------------------------------------ 用户查单 / 取消
    def list_mine(self, user_id: int) -> List[Dict[str, Any]]:
        return [self.public(o) for o in self.store.q("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 100",
                                                     (user_id,))]

    def get_mine(self, user_id: int, order_no: str) -> Dict[str, Any]:
        o = self._order(order_no)
        if not o or o["user_id"] != user_id:
            raise AccessError(404, "订单不存在")
        now = self.clock()
        if o["status"] == "pending" and now - (o["last_query_at"] or 0) >= QUERY_GAP:
            self.store.x("UPDATE orders SET last_query_at=? WHERE id=?", (now, o["id"]))
            self.sync(order_no)
            o = self._order(order_no)
        return self.public(o)

    def cancel(self, user_id: int, order_no: str) -> Dict[str, Any]:
        o = self._order(order_no)
        if not o or o["user_id"] != user_id:
            raise AccessError(404, "订单不存在")
        if o["status"] != "pending":
            return self.public(o)
        self._close(o, "cancelled")
        return self.public(self._order(order_no))

    def _close(self, o, reason: str) -> None:
        """先查一次（防止已付款），再向渠道关单，最后本地关闭。渠道失败就保持待支付，下一轮再试。"""
        ch = self.channels.get(o["channel"])
        if ch is not None:
            try:
                n = ch.query(dict(o))
            except ChannelError as e:
                logger.warning("query before close %s failed: %s", o["order_no"], e)
                return
            if n and n.paid:
                outcome = self.settle(o["channel"], n, source="query")
                if outcome in ("granted", "duplicate") or outcome.startswith("held:"):
                    return
                # 查单结果异常（商户不符等）：不能开通，也不能每分钟一直查下去。关掉并留审计，人工核对
                reason = "query_anomaly"
                self.store.audit("payment", "order_close_anomaly", o["order_no"], {"outcome": outcome})
            else:
                try:
                    ch.close(dict(o))
                except ChannelError as e:
                    # 下单时已把 time_expire 交给渠道；过期足够久后渠道不可能再收款，查单也确认未支付，本地关闭
                    if self.clock() - o["expires_at"] < UNCONFIRMED_CLOSE_AFTER:
                        logger.warning("close %s failed: %s", o["order_no"], e)
                        return
                    reason = "timeout_unconfirmed"
        self.store.x("UPDATE orders SET status='closed', closed_at=?, close_reason=? WHERE id=? AND status='pending'",
                     (self.clock(), reason, o["id"]))

    def sync(self, order_no: str) -> Dict[str, Any]:
        """主动查单：渠道说已支付就按通知同样处理；浏览器跳回来的参数从不用作依据。"""
        o = self._order(order_no)
        if not o:
            raise AccessError(404, "订单不存在")
        ch = self.channels.get(o["channel"])
        if ch is not None and o["status"] in ("pending", "closed"):
            try:
                n = ch.query(dict(o))
            except ChannelError as e:
                logger.warning("query %s failed: %s", order_no, e)
                n = None
            if n and n.paid:
                self.settle(o["channel"], n, source="query")
        if ch is not None and o["fulfillment"] == "held" and o["held_reason"] == "amount_unknown":
            try:
                n = ch.query(dict(o))
            except ChannelError as e:
                logger.warning("query %s failed: %s", order_no, e)
                n = None
            if n and n.paid and isinstance(n.amount_cents, int) and n.merchant_ok:
                # 金额向渠道核实后：相符 → 可补开通；不符 → 只能退款
                reason = "amount_verified" if n.amount_cents == o["amount_cents"] and n.currency_ok else "amount_mismatch"
                self.store.x("UPDATE orders SET paid_cents=?, held_reason=? WHERE id=? AND held_reason='amount_unknown'",
                             (n.amount_cents, reason, o["id"]))
                self.store.audit("payment", "order_amount_verified", order_no, {"paid_cents": n.amount_cents, "result": reason})
        for r in self.store.q("SELECT * FROM refunds WHERE order_id=? AND status='pending'", (o["id"],)):
            self._poll_refund(o, r)
        return dict(self._order(order_no))

    # ------------------------------------------------------------------ 通知
    def handle_notify(self, channel: str, headers, body: bytes, *, refund: bool = False) -> tuple:
        ch = self.channels.get(channel)
        if ch is None:
            return 404, "text/plain", b"not found"
        try:
            n: Notice = ch.parse_refund_notify(headers, body) if refund else ch.parse_notify(headers, body)
        except NotifyRejected as e:
            now = self.clock()
            if now - self._rejects[0] >= 60:
                self._rejects = [now, 0]
            self._rejects[1] += 1
            if self._rejects[1] <= REJECT_LOG_PER_MIN:      # 未验签的垃圾通知：每分钟最多记 30 条
                self._event(channel, "refund" if refund else "payment", None, "", False, f"rejected: {e}", body)
                logger.warning("notify rejected (%s): %s", channel, e)
            return ch.notify_fail
        if n.kind == "refund":
            self._refund_notice(channel, n, body)
            return ch.notify_ok
        outcome = self.settle(channel, n, source="notify", body=body)
        self._event(channel, "payment", n.order_no, n.event_key, True, outcome, body)
        return ch.notify_ok

    def settle(self, channel: str, n: Notice, *, source: str, body: bytes = b"") -> str:
        """处理一份已验签的「交易状态」。返回结果说明（写入 payment_events）。"""
        if not n.paid:
            return "not_paid"
        o = self._order(n.order_no)
        if not o or o["channel"] != channel:
            logger.error("payment for unknown order %s via %s", n.order_no, channel)
            self.store.audit("payment", "payment_unknown_order", n.order_no, {"channel": channel})
            return "unknown_order"
        if not n.merchant_ok:
            # 钱不在我们的商户号上（或通知伪造）：不动订单，人工处理
            logger.error("payment merchant mismatch %s", n.order_no)
            self.store.audit("payment", "payment_mismatch_merchant", n.order_no, {"channel": channel})
            return "merchant_mismatch"
        now = self.clock()
        paid = n.amount_cents if isinstance(n.amount_cents, int) and n.amount_cents >= 0 else None
        held_reason = None
        with self.store.tx() as c:
            hit = c.execute("UPDATE orders SET status='paid', paid_cents=?, paid_at=?, channel_trade_no=? "
                            "WHERE id=? AND status IN ('pending','closed')",
                            (paid, now, n.channel_trade_no, o["id"])).rowcount
            if hit == 0:
                return "duplicate"
            late = o["status"] == "closed"
            user = c.execute("SELECT * FROM users WHERE id=?", (o["user_id"],)).fetchone()
            if paid is None:
                held_reason = "amount_unknown"           # 金额缺失：不存负数，管理员向渠道核实后再处理
            elif paid != o["amount_cents"] or not n.currency_ok:
                held_reason = "amount_mismatch"
            elif user is None or user["deleted_at"]:
                held_reason = "account_deleted"
            elif user["disabled"]:
                held_reason = "account_disabled"
            if held_reason is None:
                c.execute("SAVEPOINT grant_sp")
                try:
                    self.access._grant_in_tx(c, user, o["role"], o["days"], now, source="payment", lower="reject",
                                             plan_id=o["plan_id"], amount_cents=paid, channel=channel,
                                             note=o["order_no"], actor="payment")
                    gid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                    c.execute("RELEASE grant_sp")
                    c.execute("UPDATE orders SET fulfillment='granted', grant_id=? WHERE id=?", (gid, o["id"]))
                except AccessError:
                    c.execute("ROLLBACK TO grant_sp")
                    c.execute("RELEASE grant_sp")
                    held_reason = "downgrade_rejected"
                except Exception:
                    # 非预期错误：不能让整笔事务回滚把收款也丢掉，记为已收款未开通
                    logger.exception("grant failed for %s", o["order_no"])
                    c.execute("ROLLBACK TO grant_sp")
                    c.execute("RELEASE grant_sp")
                    held_reason = "grant_error"
            if held_reason:
                c.execute("UPDATE orders SET fulfillment='held', held_reason=? WHERE id=?", (held_reason, o["id"]))
        detail = {"channel": channel, "paid_cents": paid, "source": source, "late": late, "test": bool(o["is_test"])}
        if held_reason:
            logger.error("payment held %s: %s", o["order_no"], held_reason)
            self.store.audit("payment", "payment_held", o["order_no"], {**detail, "reason": held_reason})
            return f"held:{held_reason}"
        self.store.audit("payment", "late_payment" if late else "payment_paid", o["order_no"], detail)
        return "granted"

    # ------------------------------------------------------------------ 后台
    def admin_list(self, *, status: Optional[str] = None, username: Optional[str] = None, held: bool = False,
                   invoiced: Optional[bool] = None, test: Optional[bool] = None, limit: int = 500) -> List[Dict[str, Any]]:
        where, args = ["1=1"], []
        if status:
            where.append("o.status=?"); args.append(status)
        if username:
            where.append("u.username=?"); args.append(username.lower())
        if held:
            where.append("o.fulfillment='held'")
        if invoiced is not None:
            where.append("o.invoiced_at IS NOT NULL" if invoiced else "o.invoiced_at IS NULL")
        if test is not None:
            where.append("o.is_test=1" if test else "o.is_test=0")
        rows = self.store.q(f"SELECT o.*, u.username FROM orders o JOIN users u ON u.id=o.user_id "
                            f"WHERE {' AND '.join(where)} ORDER BY o.id DESC LIMIT ?", (*args, limit))
        return [dict(r) for r in rows]

    def anomalies(self, limit: int = 200) -> List[Dict[str, Any]]:
        """后台「异常通知」：找不到订单、商户不符、验签失败、退款金额不符等（审查 17）。"""
        rows = self.store.q("SELECT id, at, channel, kind, order_no, event_key, verified, outcome FROM payment_events "
                            "WHERE outcome NOT IN ('granted','duplicate','not_paid') AND outcome NOT LIKE 'refund:%' "
                            "ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def admin_detail(self, order_no: str) -> Dict[str, Any]:
        o = self._order(order_no)
        if not o:
            raise AccessError(404, "订单不存在")
        user = self.store.q1("SELECT username FROM users WHERE id=?", (o["user_id"],))
        refunds = [dict(r) for r in self.store.q("SELECT * FROM refunds WHERE order_id=? ORDER BY id", (o["id"],))]
        return {**dict(o), "username": user["username"] if user else None, "refunds": refunds,
                "refund_suggestion": self.refund_suggestion(o) if o["status"] in ("paid", "partially_refunded") else None}

    def fulfill(self, order_no: str, actor: str) -> Dict[str, Any]:
        """补开通：核实后对 held 订单重新开通（规则照旧）。金额不符的不能补开通，只能退款。"""
        o = self._order(order_no)
        if not o:
            raise AccessError(404, "订单不存在")
        now = self.clock()
        with self.store.tx() as c:
            # 所有检查都在事务里，用带条件的更新抢占：并发的第二个请求影响 0 行
            cur = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
            if cur["fulfillment"] != "held":
                raise AccessError(409, "只有已收款未开通的订单可以补开通")
            if cur["held_reason"] in NO_GRANT_REASONS:
                raise AccessError(409, "金额不符或未核实的订单不能补开通，请先向渠道查询金额或直接退款")
            if c.execute("SELECT 1 FROM refunds WHERE order_id=? AND status IN ('pending','success')", (o["id"],)).fetchone():
                raise AccessError(409, "这笔订单有处理中或已成功的退款，不能补开通")
            hit = c.execute("UPDATE orders SET fulfillment='granted', held_reason=NULL WHERE id=? AND fulfillment='held' "
                            "AND refunded_cents=0", (o["id"],)).rowcount
            if hit != 1:
                raise AccessError(409, "订单状态已变化，请刷新")
            user = c.execute("SELECT * FROM users WHERE id=?", (o["user_id"],)).fetchone()
            if user is None or user["deleted_at"] or user["disabled"]:
                raise AccessError(409, "账号已注销或停用，不能开通")
            self.access._grant_in_tx(c, user, o["role"], o["days"], now, source="payment", lower="reject",
                                     plan_id=o["plan_id"], amount_cents=o["paid_cents"], channel=o["channel"],
                                     note=o["order_no"], actor=actor)
            gid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
            c.execute("UPDATE orders SET grant_id=? WHERE id=?", (gid, o["id"]))
        self.store.audit(actor, "order_fulfill", order_no)
        return dict(self._order(order_no))

    def set_invoice(self, order_no: str, invoiced: bool, note: str, actor: str) -> Dict[str, Any]:
        o = self._order(order_no)
        if not o or o["status"] not in PAID_STATES:
            raise AccessError(409, "只有已支付的订单可以标记开票")
        self.store.x("UPDATE orders SET invoiced_at=?, invoice_note=? WHERE id=?",
                     (self.clock() if invoiced else None, (note or "").strip()[:200] or None, o["id"]))
        self.store.audit(actor, "order_invoice", order_no, {"invoiced": invoiced, "note": (note or "")[:200]})
        return dict(self._order(order_no))

    # ------------------------------------------------------------------ 未使用天数（design §7）
    def _chain_allocation(self, user, now: float) -> tuple:
        """当前等级会员链上，每条开通记录分到的剩余秒数（最新的先分）。返回 ({grant_id: 秒}, 链上剩余秒数)。"""
        if not (user["member_role"] and user["member_expires_at"] and user["member_expires_at"] > now):
            return {}, 0.0
        role, remaining = user["member_role"], user["member_expires_at"] - now
        total = remaining
        deducted: Dict[int, int] = {}
        for r in self.store.q("SELECT ref_id, days FROM membership_grants WHERE user_id=? AND source='refund' "
                              "AND ref_id IS NOT NULL", (user["id"],)):
            deducted[r["ref_id"]] = deducted.get(r["ref_id"], 0) - r["days"]
        alloc: Dict[int, float] = {}
        for g in self.store.q("SELECT * FROM membership_grants WHERE user_id=? AND days>0 AND source<>'refund' "
                              "ORDER BY id DESC", (user["id"],)):
            if g["role"] != role or remaining <= 0:
                break
            cap = max(0, g["days"] - deducted.get(g["id"], 0)) * DAY
            take = min(cap, remaining)
            if take > 0:
                alloc[g["id"]] = take
            remaining -= take
            start = g["expires_after"] - g["days"] * DAY
            appended = g["expires_before"] is not None and abs(start - g["expires_before"]) < 1
            if not appended:  # 这一条新起一段（首次开通或升级）：链到此为止
                break
        return alloc, total

    def refund_suggestion(self, o) -> Dict[str, Any]:
        refundable = (o["paid_cents"] or 0) - o["refunded_cents"]
        if o["paid_cents"] is None:
            return {"unused_days": o["days"], "chain_days": None, "amount_cents": 0, "deduct_days": 0, "in_chain": False,
                    "refundable_cents": 0, "amount_unknown": True}
        if o["fulfillment"] == "held":
            return {"unused_days": o["days"], "chain_days": None, "amount_cents": max(0, refundable),
                    "deduct_days": 0, "in_chain": False, "refundable_cents": max(0, refundable)}
        user = self.store.q1("SELECT * FROM users WHERE id=?", (o["user_id"],))
        alloc, total = self._chain_allocation(user, self.clock()) if user else ({}, 0.0)
        secs = alloc.get(o["grant_id"], 0.0)
        unused = math.ceil(secs / DAY) if secs > 0 else 0            # 不足一天按一天（对用户有利）
        unused = min(unused, o["days"])
        amount = -(-(o["paid_cents"] or 0) * unused // o["days"]) if o["days"] else 0   # 向上取整到分
        return {"unused_days": unused, "chain_days": math.ceil(total / DAY) if total > 0 else 0,
                "amount_cents": max(0, min(amount, refundable)), "deduct_days": unused,
                "in_chain": o["grant_id"] in alloc, "refundable_cents": max(0, refundable)}

    # ------------------------------------------------------------------ 退款
    def refund(self, order_no: str, amount_cents: int, deduct_days: int, reason: str, actor: str,
               request_key: Optional[str] = None) -> Dict[str, Any]:
        o = self._order(order_no)
        if not o:
            raise AccessError(404, "订单不存在")
        ch = self._channel(o["channel"])          # 渠道不可用：先拒绝，不留孤儿行（审查 2）
        reason = (reason or "").strip()
        key = (request_key or "").strip()[:64] or None
        now = self.clock()
        with self.store.tx() as c:                # 检查与插入在同一个事务里（审查 5）
            if key:
                hit = c.execute("SELECT * FROM refunds WHERE order_id=? AND request_key=?", (o["id"], key)).fetchone()
                if hit:
                    return dict(hit)              # 同一幂等键的重复提交：返回同一笔
            o = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
            if o["status"] not in ("paid", "partially_refunded"):
                raise AccessError(409, "只有已支付且未退完的订单可以退款")
            if o["paid_cents"] is None:
                raise AccessError(409, "这笔订单的实付金额未核实，请先「向渠道查询」")
            if not reason or len(reason) > 200:
                raise AccessError(422, "请填写退款原因（200 字以内）")
            refundable = o["paid_cents"] - o["refunded_cents"]
            if not isinstance(amount_cents, int) or not (0 < amount_cents <= refundable):
                raise AccessError(422, f"退款金额应在 0.01 到 {refundable / 100:.2f} 元之间")
            if c.execute("SELECT 1 FROM refunds WHERE order_id=? AND status='pending'", (o["id"],)).fetchone():
                raise AccessError(409, "该订单有处理中的退款，请等待结果或在后台人工处理")
            sugg = self.refund_suggestion(o)
            # 扣回天数上限 = 这笔订单此刻还占着的未使用天数（审查 6）；不在当前会员链上只能为 0
            cap = sugg["unused_days"] if (o["fulfillment"] == "granted" and sugg["in_chain"]) else 0
            if not isinstance(deduct_days, int) or not (0 <= deduct_days <= cap):
                raise AccessError(422, f"扣回天数应在 0 到 {cap} 之间（这笔订单当前还占着 {cap} 天）")
            no = "RF" + new_order_no(now)[2:]
            rid = c.execute("INSERT INTO refunds(refund_no,order_id,amount_cents,deduct_days,reason,actor,created_at,request_key)"
                            " VALUES(?,?,?,?,?,?,?,?)", (no, o["id"], amount_cents, deduct_days, reason, actor, now, key)).lastrowid
        self.store.audit(actor, "refund_request", order_no, {"refund_no": no, "amount_cents": amount_cents,
                                                              "deduct_days": deduct_days, "reason": reason,
                                                              "test": bool(o["is_test"])})
        r = self.store.q1("SELECT * FROM refunds WHERE id=?", (rid,))
        self._submit_refund(ch, o, r)
        return dict(self.store.q1("SELECT * FROM refunds WHERE id=?", (rid,)))

    def _submit_refund(self, ch, o, r) -> None:
        """提交（或用同一退款单号重新提交，两个渠道都幂等）。出错一律保持处理中，由后台任务继续查。"""
        try:
            res = ch.refund(dict(o), dict(r))
        except ChannelError as e:
            logger.warning("refund %s pending after channel error: %s", r["refund_no"], e)
            return
        self._apply_refund_result(o, r, res.status, res.channel_refund_no, res.reason)

    def _poll_refund(self, o, r) -> None:
        ch = self.channels.get(o["channel"])
        if ch is None:
            return                                 # 渠道被移除：保持处理中，后台可人工结束
        try:
            res = ch.query_refund(dict(o), dict(r))
        except ChannelError as e:
            logger.warning("refund query %s failed: %s", r["refund_no"], e)
            return
        if res.status == "not_found":
            self._submit_refund(ch, o, r)          # 渠道查不到：请求可能没到，用同一单号重新提交（审查 2）
        elif res.status != "pending":
            self._apply_refund_result(o, r, res.status, res.channel_refund_no, res.reason)

    def resolve_refund(self, refund_no: str, action: str, actor: str, note: str = "") -> Dict[str, Any]:
        """后台人工处理卡住的退款：retry 用同一单号重新提交；mark_failed 结束这笔（会员不动，可重新发起）。"""
        r = self.store.q1("SELECT * FROM refunds WHERE refund_no=?", (refund_no,))
        if not r:
            raise AccessError(404, "退款单不存在")
        o = self.store.q1("SELECT * FROM orders WHERE id=?", (r["order_id"],))
        if r["status"] != "pending":
            raise AccessError(409, "只有处理中的退款可以人工处理")
        note = (note or "").strip()[:200]
        if action == "retry":
            self._submit_refund(self._channel(o["channel"]), o, r)
        elif action == "mark_failed":
            if not note:
                raise AccessError(422, "请写明依据（例如已在商户后台确认渠道未受理）")
            self.store.x("UPDATE refunds SET status='failed', finished_at=?, fail_reason=? WHERE id=? AND status='pending'",
                         (self.clock(), f"人工结束：{note}", r["id"]))
        else:
            raise AccessError(422, "未知操作")
        self.store.audit(actor, f"refund_resolve_{action}", o["order_no"], {"refund_no": refund_no, "note": note})
        return dict(self.store.q1("SELECT * FROM refunds WHERE id=?", (r["id"],)))

    def _refund_notice(self, channel: str, n: Notice, body: bytes) -> None:
        r = self.store.q1("SELECT * FROM refunds WHERE refund_no=?", (n.refund_no or "",))
        o = self.store.q1("SELECT * FROM orders WHERE id=?", (r["order_id"],)) if r else None
        if not r or not o or o["channel"] != channel or not n.merchant_ok:
            self._event(channel, "refund", n.order_no, n.event_key, True, "unknown_refund", body)
            return
        if n.amount_cents is not None and n.amount_cents != r["amount_cents"]:
            self.store.audit("payment", "refund_amount_mismatch", o["order_no"],
                             {"refund_no": r["refund_no"], "notice_cents": n.amount_cents})
            self._event(channel, "refund", o["order_no"], n.event_key, True, "refund_amount_mismatch", body)
            return
        status = {"SUCCESS": "success", "PROCESSING": "pending"}.get(n.refund_status or "", "failed")
        if status != "pending":
            self._apply_refund_result(o, r, status, None, f"退款状态 {n.refund_status}")
        self._event(channel, "refund", o["order_no"], n.event_key, True, f"refund:{status}", body)

    def _apply_refund_result(self, o, r, status: str, channel_refund_no: Optional[str], reason: str) -> None:
        now = self.clock()
        if status in ("pending", "not_found"):
            if channel_refund_no:
                self.store.x("UPDATE refunds SET channel_refund_no=? WHERE id=?", (channel_refund_no, r["id"]))
            return
        deducted = 0.0
        with self.store.tx() as c:
            # pending → success/failed；验过签的「成功」还能把 failed 改成 success（审查 1）
            allowed = "status IN ('pending','failed')" if status == "success" else "status='pending'"
            hit = c.execute(f"UPDATE refunds SET status=?, finished_at=?, channel_refund_no=COALESCE(?,channel_refund_no),"
                            f" fail_reason=? WHERE id=? AND {allowed}",
                            (status, now, channel_refund_no, reason if status == "failed" else None, r["id"])).rowcount
            if hit and status == "success":
                order = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
                refunded = order["refunded_cents"] + r["amount_cents"]
                c.execute("UPDATE orders SET refunded_cents=?, status=? WHERE id=?",
                          (refunded, "refunded" if refunded >= (order["paid_cents"] or 0) else "partially_refunded", o["id"]))
                user = c.execute("SELECT * FROM users WHERE id=?", (o["user_id"],)).fetchone()
                before = user["member_expires_at"] if user else None
                after = before
                if r["deduct_days"] and user and order["grant_id"]:
                    # 退款完成时重新算会员链：只扣这笔订单此刻还占着的时长；已不在链上（如已升级）就不扣（审查 4）
                    alloc, _ = self._chain_allocation(user, now)
                    deducted = min(r["deduct_days"] * DAY, alloc.get(order["grant_id"], 0.0))
                    if deducted > 0:
                        after = before - deducted
                        if after <= now:
                            c.execute("UPDATE users SET member_role=NULL, member_expires_at=NULL WHERE id=?", (user["id"],))
                        else:
                            c.execute("UPDATE users SET member_expires_at=? WHERE id=?", (after, user["id"]))
                days = -math.ceil(deducted / DAY) if deducted > 0 else 0
                c.execute("INSERT INTO membership_grants(user_id,role,days,expires_before,expires_after,source,plan_id,"
                          "amount_cents,channel,note,ref_id,actor,at) VALUES(?,?,?,?,?,'refund',?,?,?,?,?,?,?)",
                          (o["user_id"], o["role"], days, before, after, o["plan_id"], -r["amount_cents"], o["channel"],
                           f"{o['order_no']} {r['refund_no']}", order["grant_id"], r["actor"], now))
                gid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                c.execute("UPDATE refunds SET grant_id=? WHERE id=?", (gid, r["id"]))
        if hit:
            self.store.audit(r["actor"], f"refund_{status}", o["order_no"],
                             {"refund_no": r["refund_no"], "amount_cents": r["amount_cents"], "reason": reason or None,
                              "deducted_days": round(deducted / DAY, 2)})

    # ------------------------------------------------------------------ 后台任务
    def sweep(self) -> Dict[str, int]:
        """超时关单 + 处理中退款同步。网关进程内每 60 秒调用一次。"""
        now = self.clock()
        closed = refunds = 0
        for o in self.store.q("SELECT * FROM orders WHERE status='pending' AND expires_at<? ORDER BY expires_at LIMIT ?",
                              (now - 60, SWEEP_BATCH)):
            self._close(o, "timeout")
            closed += 1
        for r in self.store.q("SELECT * FROM refunds WHERE status='pending' AND created_at<? ORDER BY id LIMIT ?",
                              (now - 60, SWEEP_BATCH)):
            o = self.store.q1("SELECT * FROM orders WHERE id=?", (r["order_id"],))
            if o:
                self._poll_refund(o, r)
                refunds += 1
        return {"closed": closed, "refunds": refunds}

    def pending_paid_orders(self, user_id: int) -> int:
        """注销确认页用：已支付且未退完的订单数。"""
        return self.store.q1("SELECT COUNT(*) c FROM orders WHERE user_id=? AND status IN ('paid','partially_refunded')",
                             (user_id,))["c"]
