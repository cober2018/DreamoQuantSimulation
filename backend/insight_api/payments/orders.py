"""订单、通知处理、开通、退款（openspec add-online-membership-purchase-v1 design §1–§7）。

要点：
- 金额只取下单时的套餐快照；不信前端。
- 置为已支付和开通在同一个事务里；以 UPDATE … WHERE status IN ('pending','closed') 的影响行数做幂等。
- 钱已收但开通不了（降级被拒 / 账号已注销或停用 / 金额不符）：订单仍记已支付，fulfillment='held'，不回滚收款。
- 退款按「未使用天数」给建议值（§7），向上取整；退款成功后才扣回会员时长。
"""
from __future__ import annotations

import json
import sqlite3
import logging
import math
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from ..access.service import AccessError, AccessService
from ..access.store import sha256
from .vouchers import VoucherUnavailable, Vouchers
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
-- ZS-143 差价升级：新订单 order_id 用来源订单 source_id 未使用部分折抵 cents。pending=下单锁定，applied=付款生效，released=关单释放
CREATE TABLE IF NOT EXISTS order_credits(
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, source_id INTEGER NOT NULL, cents INTEGER NOT NULL,
  days INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending', returned_cents INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, applied_at REAL, released_at REAL);
CREATE INDEX IF NOT EXISTS ix_order_credits_order ON order_credits(order_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_order_credits_source ON order_credits(source_id) WHERE status IN ('pending','applied');
"""

# 已有库补列（启动时幂等）：订单金额拆成 标价 − 折抵 = 实付（amount_cents 仍是实付）；被折抵掉的金额；退款关联
MIGRATE_COLUMNS = (
    ("orders", "list_cents", "INTEGER"),
    ("orders", "credit_cents", "INTEGER NOT NULL DEFAULT 0"),
    ("orders", "credited_cents", "INTEGER NOT NULL DEFAULT 0"),
    ("orders", "value_returned_cents", "INTEGER NOT NULL DEFAULT 0"), # 升级订单：已退回给用户的合计（本单现金 + 来源退回）
    ("orders", "attention", "TEXT"),                                   # 需要人工核对的标记（如 credit_overlap）
    ("orders", "voucher_cents", "INTEGER NOT NULL DEFAULT 0"),        # 二期：代金券抵扣（应付 = 标价 − 折抵 − 代金券）
    ("orders", "user_voucher_id", "INTEGER"),
    ("refunds", "credit_id", "INTEGER"),
    ("refunds", "group_no", "TEXT"),
)
# 退款单状态：queued=同组里排在后面、前一笔成功后才提交给渠道（ZS-143）；pending=已提交处理中；success；failed
OPEN_REFUND = "('pending','queued')"
OLD_SOURCE_DAYS = 300               # 来源订单付款超过这么多天：退回可能超过渠道退款期限，后台提示

PAID_STATES = ("paid", "partially_refunded", "refunded")
SWEEP_BATCH = 50
UNCONFIRMED_CLOSE_AFTER = 10 * 60     # 过了渠道 time_expire 10 分钟仍关不掉：渠道已不可能再收款，本地关闭
REJECT_LOG_PER_MIN = 30
NO_GRANT_REASONS = ("amount_mismatch", "amount_unknown")


class CreditUnavailable(Exception):
    """升级折抵的来源订单此刻已不能折抵这么多（已退款或被别的订单占用）。"""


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
            for table, col, decl in MIGRATE_COLUMNS:
                cols = {r[1] for r in self.store._conn.execute(f"PRAGMA table_info({table})")}
                if col not in cols:
                    self.store._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            self.store._conn.execute("UPDATE orders SET list_cents=amount_cents WHERE list_cents IS NULL")
        self.vouchers = Vouchers(access, clock)
        # 验证了邮箱（注册时或之后绑定）：发「注册后自动发放」的券
        access.on_email_verified = self.vouchers.issue_register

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
        out = {k: o[k] for k in ("order_no", "plan_name", "role", "days", "amount_cents", "list_cents", "credit_cents", "voucher_cents",
                                 "channel", "scene", "status", "fulfillment", "refunded_cents", "created_at", "expires_at",
                                 "paid_at", "closed_at")}
        if o["is_test"]:
            out["is_test"] = True
        return out

    # ------------------------------------------------------------------ 下单
    def available(self) -> Dict[str, List[str]]:
        return {name: sorted(ch.scenes) for name, ch in self.channels.items()}

    def _plan_for(self, user_id: int, plan_id: int, tester: bool, formal: bool):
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
        return plan, user, cur

    def _deducted_days(self, grant_id: Optional[int], c=None) -> int:
        """开通记录 grant_id 被成功的退款扣回了多少天（refund 行里指向它的负天数之和）。"""
        if not grant_id:
            return 0
        q1 = (lambda sql, a: c.execute(sql, a).fetchone()) if c is not None else self.store.q1
        return -(q1("SELECT COALESCE(SUM(days),0) FROM membership_grants WHERE source='refund' AND ref_id=?", (grant_id,))[0] or 0)

    def _creditable(self, o, alloc: Dict[int, float]) -> tuple:
        """来源订单此刻可折抵的金额，和退款一侧同一个口径（总控第二轮 2）：
        ⌈实付 ×（未使用天数 + 已扣回天数）÷ 订单天数⌉ − 已退 − 已被折抵，不低于 0。
        扣过天数的退款：天数和钱各只减一次；没扣天数的补偿性退款：只减已退的钱。返回 (金额, 未使用天数)。"""
        secs = alloc.get(o["grant_id"], 0.0)
        unused = min(math.ceil(secs / DAY) if secs > 0 else 0, o["days"])
        d = self._deducted_days(o["grant_id"])
        paid = o["paid_cents"] or 0
        worth = -(-paid * min(o["days"], unused + d) // o["days"]) if o["days"] else 0
        free = paid - o["refunded_cents"] - o["credited_cents"]
        return max(0, min(worth - o["refunded_cents"] - o["credited_cents"], free)) if unused > 0 else 0, unused

    def _upgrade_credits(self, user, cur: str, plan, ignore_order_id: Optional[int] = None) -> Dict[str, Any]:
        """差价升级（ZS-143）：目标等级高于当前真实等级时，当前会员链上每笔低等级已付订单的未使用部分折成金额（_creditable）。
        同等级换周期不算升级（续期顺延，不折抵）。免费开通、邀请码那几段没有付过钱，不折抵，只提示会结束。
        ignore_order_id：复用待支付订单时，它自己锁定的折抵不算「已有待支付的升级订单」。"""
        out = {"upgrade": False, "credit_cents": 0, "sources": [], "free_days": 0, "blocked": None}
        if cur == "free" or self.access._rank(plan["role"]) <= self.access._rank(cur):
            return out
        now = self.clock()
        alloc, _ = self._chain_allocation(user, now)
        if not alloc:
            return out
        out["upgrade"] = True
        by_grant = {o["grant_id"]: o for o in self.store.q(
            "SELECT * FROM orders WHERE user_id=? AND fulfillment='granted' AND grant_id IS NOT NULL "
            "AND status IN ('paid','partially_refunded') AND paid_cents IS NOT NULL", (user["id"],))}
        for gid, secs in sorted(alloc.items(), key=lambda kv: -kv[0]):
            o = by_grant.get(gid)
            if o is None:
                out["free_days"] += math.ceil(secs / DAY)
                continue
            if self.store.q1("SELECT 1 FROM refunds WHERE order_id=? AND status IN ('pending','queued')", (o["id"],)):
                out["blocked"] = f"原订单 {o['order_no']} 正在退款，退完后再升级。"
            if self.store.q1("SELECT 1 FROM order_credits WHERE source_id=? AND status='pending' AND order_id IS NOT ?",
                             (o["id"], ignore_order_id)):
                out["blocked"] = "你有一张没付款的升级订单，请先付款或取消。"
            cents, unused = self._creditable(o, alloc)
            if cents > 0:
                out["sources"].append({"order_id": o["id"], "order_no": o["order_no"], "plan_name": o["plan_name"],
                                       "days": unused, "cents": cents})
        out["credit_cents"] = sum(x["cents"] for x in out["sources"])
        return out

    def quote(self, user_id: int, plan_id: int, *, tester: bool = False, formal: bool = True,
              voucher_id: Optional[int] = None) -> Dict[str, Any]:
        """下单前报价：标价、升级折抵（来源订单与天数）、代金券、应付；升级或有可用券时页面据此显示并确认。"""
        plan, user, cur = self._plan_for(user_id, plan_id, tester, formal)
        cr = self._upgrade_credits(user, cur, plan)
        price = plan["price_cents"]
        if cr["credit_cents"] >= price and not cr["blocked"]:
            cr["blocked"] = f"你可抵扣 {cr['credit_cents'] / 100:.2f} 元，不低于这个套餐的价格，请选更长的套餐。"
        usable = self.vouchers.usable(user_id, plan)
        vc = 0
        if voucher_id is not None:
            hit = next((x for x in usable if x["id"] == voucher_id), None)
            if hit is None:
                raise AccessError(409, "这张券现在不能用在这个套餐上")
            vc = min(hit["face_cents"], max(0, price - cr["credit_cents"]))
        return {"plan_id": plan_id, "plan_name": plan["name"], "role": plan["role"], "days": plan["duration_days"],
                "list_cents": price, "credit_cents": cr["credit_cents"], "voucher_id": voucher_id, "voucher_cents": vc,
                "vouchers": usable, "amount_cents": max(0, price - cr["credit_cents"] - vc),
                "upgrade": cr["upgrade"], "from_role": cur, "sources": [{k: v for k, v in x.items() if k != "order_id"}
                                                                        for x in cr["sources"]],
                "free_days": cr["free_days"], "blocked": cr["blocked"]}

    def create(self, user_id: int, client: str, plan_id: int, channel: str, scene: str, *,
               tester: bool = False, formal: bool = True, confirm_upgrade: bool = False,
               voucher_id: Optional[int] = None) -> Dict[str, Any]:
        if client == "mp":
            raise AccessError(403, "请到网页端购买")
        ch = self._channel(channel)
        if scene not in ch.scenes:
            raise AccessError(422, "该支付方式不支持当前场景")
        plan, user, cur = self._plan_for(user_id, plan_id, tester, formal)
        now = self.clock()
        reuse = self.store.q1("SELECT * FROM orders WHERE user_id=? AND plan_id=? AND channel=? AND scene=? "
                              "AND status='pending' AND expires_at>? AND list_cents=? ORDER BY id DESC LIMIT 1",
                              (user_id, plan_id, channel, scene, now + 60, plan["price_cents"]))
        if reuse:
            # 复用前按当前状态重新报价（审查 3）：折抵、应付、可选性或是否需要确认变了，就关掉旧单重新下单
            cr0 = self._upgrade_credits(user, cur, plan, ignore_order_id=reuse["id"])
            if (cr0["blocked"] or cr0["credit_cents"] != reuse["credit_cents"] or (cr0["upgrade"] and not confirm_upgrade)
                    or cr0["credit_cents"] >= plan["price_cents"] or reuse["user_voucher_id"] != voucher_id):
                self._close(reuse, "requote")
                if self._order(reuse["order_no"])["status"] == "pending":
                    raise AccessError(409, "你有一张旧的待支付订单暂时无法关闭，请稍后再试")
                reuse = None
        if reuse and reuse["channel"] == "none":
            reuse = None                     # 零元订单不复用（它要么已开通，要么已关闭）
        if reuse and reuse["pay_payload"]:
            # 复用订单直接返回已生成的支付参数，不再调用渠道
            return {"order_no": reuse["order_no"], "amount_cents": reuse["amount_cents"],
                    "expires_at": reuse["expires_at"], "pay": json.loads(reuse["pay_payload"])}
        if reuse:
            order = reuse
        else:
            price = plan["price_cents"]
            no = new_order_no(now)
            try:
                with self.store.tx() as c:       # 读用户、算折抵、数、插订单、锁定折抵都在同一个事务里（审查 7）
                    user = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
                    if not user or user["disabled"] or user["deleted_at"]:
                        raise AccessError(403, "账号不可用")
                    cur = self.access.actual_role(user)
                    if cur != "free" and self.access._rank(cur) > self.access._rank(plan["role"]):
                        raise AccessError(409, f"你当前的等级（{self.access.role_label(cur)}）高于所选套餐，不能购买")
                    cr = self._upgrade_credits(user, cur, plan)
                    credit = cr["credit_cents"]
                    if cr["blocked"]:
                        raise AccessError(409, cr["blocked"])
                    if cr["upgrade"] and not confirm_upgrade:
                        raise AccessError(409, "升级前请先确认抵扣信息。")
                    if credit >= price:
                        raise AccessError(409, f"你可抵扣 {credit / 100:.2f} 元，不低于这个套餐的价格，请选更长的套餐。")
                    vc = 0
                    if voucher_id is not None:
                        hit = next((x for x in self.vouchers.usable(user_id, plan, now, c) if x["id"] == voucher_id), None)
                        if hit is None:
                            raise AccessError(409, "这张券现在不能用在这个套餐上（已用、已过期或不满足条件）")
                        vc = min(hit["face_cents"], price - credit)        # 多出来的面额作废，不找零
                    zero = price - credit - vc <= 0
                    n = c.execute("SELECT COUNT(*) FROM orders WHERE user_id=? AND status='pending' AND expires_at>?",
                                  (user_id, now)).fetchone()[0]
                    if n >= MAX_PENDING:
                        raise AccessError(429, "待支付订单过多，请先完成或取消已有订单")
                    oid = c.execute("INSERT INTO orders(order_no,user_id,plan_id,plan_name,role,days,amount_cents,list_cents,"
                                    "credit_cents,voucher_cents,user_voucher_id,channel,scene,created_at,expires_at,is_test)"
                                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                    (no, user_id, plan_id, plan["name"], plan["role"], plan["duration_days"],
                                     price - credit - vc, price, credit, vc, voucher_id, "none" if zero else channel, scene,
                                     now, now + ORDER_TTL, int(bool(plan["test_only"])))).lastrowid
                    if voucher_id is not None:
                        self.vouchers.lock_in_tx(c, voucher_id, user_id, oid, plan, now)
                    for src in cr["sources"]:
                        c.execute("INSERT INTO order_credits(order_id,source_id,cents,days,created_at) VALUES(?,?,?,?,?)",
                                  (oid, src["order_id"], src["cents"], src["days"], now))
            except sqlite3.IntegrityError:
                raise AccessError(409, "你已有一张待支付的升级订单，请先完成支付或取消后再下单")
            order = self._order(no)
            self.store.audit(user["username"], "order_create", no, {
                "plan_id": plan_id, "list_cents": price, "credit_cents": credit, "voucher_cents": vc,
                "amount_cents": price - credit - vc, "credit_from": [x["order_no"] for x in cr["sources"]],
                "voucher": voucher_id, "channel": "none" if zero else channel, "test": bool(plan["test_only"])})
            if zero:
                # 应付为 0（折抵加代金券已够）：不走渠道，直接开通（独立的幂等路径）
                self._settle_zero(order["order_no"])
                return {"order_no": no, "amount_cents": 0, "expires_at": order["expires_at"],
                        "pay": {"type": "none", "url": f"/pay/result?order={no}"}}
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
                # 渠道查单一直失败（审查 5）：过了有效期足够久，渠道已不可能再按这笔订单收款，按「未确认超时」本地关闭并释放折抵；
                # 万一之后真有迟到的付款，走迟到付款的路径（折抵重新核对，不够就挂起）
                if self.clock() - o["expires_at"] < UNCONFIRMED_CLOSE_AFTER:
                    logger.warning("query before close %s failed: %s", o["order_no"], e)
                    return
                n, reason = None, "timeout_unconfirmed"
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
        now = self.clock()
        with self.store.tx() as c:
            hit = c.execute("UPDATE orders SET status='closed', closed_at=?, close_reason=? WHERE id=? AND status='pending'",
                            (now, reason, o["id"])).rowcount
            if hit:                                  # 关单释放升级折抵（来源订单完全恢复）和代金券（回到未使用）
                c.execute("UPDATE order_credits SET status='released', released_at=? WHERE order_id=? AND status='pending'",
                          (now, o["id"]))
                self.vouchers.release_in_tx(c, o["id"])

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
        with self.store.tx() as c:
            hit = c.execute("UPDATE orders SET status='paid', paid_cents=?, paid_at=?, channel_trade_no=? "
                            "WHERE id=? AND status IN ('pending','closed')",
                            (paid, now, n.channel_trade_no, o["id"])).rowcount
            if hit == 0:
                return "duplicate"
            late = o["status"] == "closed"
            held_reason = self._settle_in_tx(c, o, paid, now, channel, n.currency_ok)
        detail = {"channel": channel, "paid_cents": paid, "source": source, "late": late, "test": bool(o["is_test"])}
        if held_reason:
            logger.error("payment held %s: %s", o["order_no"], held_reason)
            self.store.audit("payment", "payment_held", o["order_no"], {**detail, "reason": held_reason})
            return f"held:{held_reason}"
        self.store.audit("payment", "late_payment" if late else "payment_paid", o["order_no"], detail)
        return "granted"

    def _settle_zero(self, order_no: str) -> str:
        """零元订单（折抵加代金券已覆盖应付）：不走渠道，直接按「已支付 0 元」开通。条件更新保证只开通一次。"""
        o = self._order(order_no)
        now = self.clock()
        with self.store.tx() as c:
            hit = c.execute("UPDATE orders SET status='paid', paid_cents=0, paid_at=?, channel_trade_no='ZERO' "
                            "WHERE id=? AND status='pending' AND channel='none' AND amount_cents=0", (now, o["id"])).rowcount
            if hit == 0:
                return "duplicate"
            held_reason = self._settle_in_tx(c, o, 0, now, "none", True)
        sources = [r["order_no"] for r in self.store.q("SELECT s.order_no FROM order_credits oc JOIN orders s ON s.id=oc.source_id "
                                                         "WHERE oc.order_id=? ORDER BY oc.id", (o["id"],))]
        self.store.audit("payment", "order_zero_pay", order_no, {"held": held_reason, "credit_cents": o["credit_cents"],
                                                                  "voucher_cents": o["voucher_cents"],
                                                                  "user_voucher_id": o["user_voucher_id"], "sources": sources})
        return f"held:{held_reason}" if held_reason else "granted"

    def _settle_in_tx(self, c, o, paid, now: float, channel: str, currency_ok: bool) -> Optional[str]:
        """收款已记上（status=paid）之后：校验、重新报价、折抵与代金券生效、开通；不能开通就挂起。返回挂起原因或 None。"""
        held_reason = None
        user = c.execute("SELECT * FROM users WHERE id=?", (o["user_id"],)).fetchone()
        if paid is None:
            held_reason = "amount_unknown"           # 金额缺失：不存负数，管理员向渠道核实后再处理
        elif paid != o["amount_cents"] or not currency_ok:
            held_reason = "amount_mismatch"
        elif user is None or user["deleted_at"]:
            held_reason = "account_deleted"
        elif user["disabled"]:
            held_reason = "account_disabled"
        if held_reason is None and user is not None and self._needs_requote(o, user):
            # 下单后用户又买了低等级的付费套餐：按旧条件开通会把那笔挤出会员链又不折抵（审查 3、第二轮 1），
            # 挂起交给管理员（通常原路退款后让用户重新下单）
            held_reason = "requote_needed"
        if held_reason is None:
            c.execute("SAVEPOINT grant_sp")
            try:
                self._apply_credits_in_tx(c, o["id"], now, user)
                self.vouchers.use_in_tx(c, o, now)
                self.access._grant_in_tx(c, user, o["role"], o["days"], now, source="payment", lower="reject",
                                         plan_id=o["plan_id"], amount_cents=paid, channel=channel,
                                         note=o["order_no"], actor="payment")
                gid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                c.execute("RELEASE grant_sp")
                c.execute("UPDATE orders SET fulfillment='granted', grant_id=? WHERE id=?", (gid, o["id"]))
            except CreditUnavailable:
                c.execute("ROLLBACK TO grant_sp")
                c.execute("RELEASE grant_sp")
                held_reason = "credit_unavailable"
            except VoucherUnavailable:
                # 关单后迟到的付款，券已被别的订单用掉或过期：按原折扣收的钱不对应可用的券，挂起只能退款
                c.execute("ROLLBACK TO grant_sp")
                c.execute("RELEASE grant_sp")
                held_reason = "voucher_unavailable"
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
            # 已收款未开通：释放折抵（来源订单恢复）；补开通时再重新生效
            c.execute("UPDATE order_credits SET status='released', released_at=? WHERE order_id=? AND status='pending'",
                      (now, o["id"]))
            # 代金券：下单 15 分钟内付款后挂起的，券仍锁在这张订单上（这笔钱按券后的价格收的），补开通时记为已用，
            # 从未开通就全额退款时回到未使用。关单后迟到的付款再挂起的，券在关单时已回到未使用、这里不重新锁定；
            # 用户可能已把它用掉，之后补开通会以 voucher_unavailable 结束，只能退款
        return held_reason

    def _needs_requote(self, o, user) -> bool:
        """开通前重新报价（第二轮 1）：此刻会被这次开通结束掉的付费订单，不在这张订单的折抵来源里，就要重新下单。"""
        cr = self._upgrade_credits(user, self.access.actual_role(user), {"role": o["role"]}, ignore_order_id=o["id"])
        own = {r["source_id"] for r in self.store.q("SELECT source_id FROM order_credits WHERE order_id=?", (o["id"],))}
        return any(x["order_id"] not in own for x in cr["sources"])

    def _apply_credits_in_tx(self, c, order_id: int, now: float, user=None) -> None:
        """付款成功（或补开通）时让折抵生效。来源订单有处理中或排队中的退款，一律不生效（审查 2）。
        pending（正常付款，下单 15 分钟内）按下单时锁定的金额生效；released（关单后迟到的付款、挂起后补开通）
        按此刻重新算来源订单的可折抵额，不够就 CreditUnavailable（订单挂起，原因 credit_unavailable）。"""
        alloc = None
        for cr in c.execute("SELECT * FROM order_credits WHERE order_id=? AND status IN ('pending','released')",
                            (order_id,)).fetchall():
            src = c.execute("SELECT * FROM orders WHERE id=?", (cr["source_id"],)).fetchone()
            if src is None or c.execute(f"SELECT 1 FROM refunds WHERE order_id=? AND status IN {OPEN_REFUND}",
                                        (src["id"],)).fetchone():
                raise CreditUnavailable()
            free = (src["paid_cents"] or 0) - src["refunded_cents"] - src["credited_cents"]
            if cr["status"] == "released":
                if alloc is None:
                    u = user if user is not None else c.execute("SELECT * FROM users WHERE id=?", (src["user_id"],)).fetchone()
                    alloc = self._chain_allocation(u, now)[0] if u is not None else {}
                if self._creditable(src, alloc)[0] < cr["cents"] or free < cr["cents"]:
                    raise CreditUnavailable()
                try:
                    c.execute("UPDATE order_credits SET status='applied', applied_at=?, released_at=NULL WHERE id=?",
                              (now, cr["id"]))
                except sqlite3.IntegrityError:
                    raise CreditUnavailable()
            else:
                if free < cr["cents"]:
                    raise CreditUnavailable()
                c.execute("UPDATE order_credits SET status='applied', applied_at=? WHERE id=?", (now, cr["id"]))
            c.execute("UPDATE orders SET credited_cents=credited_cents+? WHERE id=?", (cr["cents"], cr["source_id"]))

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
        credits_used = [dict(r) for r in self.store.q(
            "SELECT oc.*, s.order_no AS source_no FROM order_credits oc JOIN orders s ON s.id=oc.source_id "
            "WHERE oc.order_id=? ORDER BY oc.id", (o["id"],))]
        credited_to = [dict(r) for r in self.store.q(
            "SELECT oc.*, n.order_no AS order_no FROM order_credits oc JOIN orders n ON n.id=oc.order_id "
            "WHERE oc.source_id=? AND oc.status IN ('pending','applied') ORDER BY oc.id", (o["id"],))]
        return {**dict(o), "username": user["username"] if user else None, "refunds": refunds,
                "credits_used": credits_used, "credited_to": credited_to, "refund_groups": self.refund_groups(o["id"]),
                "refund_suggestion": self.refund_suggestion(o) if (o["status"] in ("paid", "partially_refunded")
                                                                   or (o["status"] == "refunded" and (o["credit_cents"] or 0) > 0))
                else None}

    def close_held_zero(self, order_no: str, actor: str) -> Dict[str, Any]:
        """后台关闭挂起的零元订单（实付 0、没有现金可退，补开通又不成立时的出口）：订单关闭，释放折抵和券，写审计。"""
        o = self._order(order_no)
        if not o:
            raise AccessError(404, "订单不存在")
        now = self.clock()
        with self.store.tx() as c:
            if c.execute("SELECT 1 FROM refunds WHERE order_id=?", (o["id"],)).fetchone():
                raise AccessError(409, "这笔订单有退款记录，不能直接关闭")
            hit = c.execute("UPDATE orders SET status='closed', fulfillment=NULL, closed_at=?, close_reason='admin_held_zero' "
                            "WHERE id=? AND status='paid' AND fulfillment='held' AND channel='none' AND paid_cents=0",
                            (now, o["id"])).rowcount
            if hit != 1:
                raise AccessError(409, "只有实付 0 元、已挂起的订单可以这样关闭")
            c.execute("UPDATE order_credits SET status='released', released_at=? WHERE order_id=? AND status='pending'",
                      (now, o["id"]))
            self.vouchers.release_in_tx(c, o["id"])
        self.store.audit(actor, "order_close_held_zero", order_no, {"held_reason": o["held_reason"],
                                                                     "user_voucher_id": o["user_voucher_id"],
                                                                     "credit_cents": o["credit_cents"]})
        return dict(self._order(order_no))

    def fulfill(self, order_no: str, actor: str) -> Dict[str, Any]:
        """补开通：核实后对 held 订单重新开通（规则照旧）。金额不符的不能补开通，只能退款。"""
        o = self._order(order_no)
        if not o:
            raise AccessError(404, "订单不存在")
        now = self.clock()
        unavailable = requote = False
        with self.store.tx() as c:
            # 所有检查都在事务里，用带条件的更新抢占：并发的第二个请求影响 0 行
            cur = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
            if cur["fulfillment"] != "held":
                raise AccessError(409, "只有已收款未开通的订单可以补开通")
            if cur["held_reason"] in NO_GRANT_REASONS:
                raise AccessError(409, "金额不符或未核实的订单不能补开通，请先向渠道查询金额或直接退款")
            if cur["held_reason"] in ("credit_unavailable", "requote_needed", "voucher_unavailable"):
                raise AccessError(409, "这笔升级订单的折抵已不成立（或付款时等级已变化），不能补开通，请原路退款后让用户重新下单")
            if c.execute("SELECT 1 FROM refunds WHERE order_id=? AND status IN ('pending','queued','success')", (o["id"],)).fetchone():
                raise AccessError(409, "这笔订单有处理中或已成功的退款，不能补开通")
            hit = c.execute("UPDATE orders SET fulfillment='granted', held_reason=NULL WHERE id=? AND fulfillment='held' "
                            "AND refunded_cents=0", (o["id"],)).rowcount
            if hit != 1:
                raise AccessError(409, "订单状态已变化，请刷新")
            user = c.execute("SELECT * FROM users WHERE id=?", (o["user_id"],)).fetchone()
            if user is None or user["deleted_at"] or user["disabled"]:
                raise AccessError(409, "账号已注销或停用，不能开通")
            if self._needs_requote(cur, user):
                # 挂起期间用户又买了低等级的付费套餐：按旧条件开通会让那笔作废（第二轮 1）
                c.execute("UPDATE orders SET fulfillment='held', held_reason='requote_needed' WHERE id=?", (o["id"],))
                requote = True
            c.execute("SAVEPOINT credit_sp")
            why = None
            try:
                if requote:
                    raise CreditUnavailable()
                self._apply_credits_in_tx(c, o["id"], now, user)
                self.vouchers.use_in_tx(c, cur, now)
                c.execute("RELEASE credit_sp")
            except (CreditUnavailable, VoucherUnavailable) as ex_:
                # 补开通时按此刻重新核对（审查 2、第二轮 1、二期）：不成立就保持挂起，并写明原因
                why = ("requote_needed" if requote else
                       "voucher_unavailable" if isinstance(ex_, VoucherUnavailable) else "credit_unavailable")
                c.execute("ROLLBACK TO credit_sp")
                c.execute("RELEASE credit_sp")
                c.execute("UPDATE orders SET fulfillment='held', held_reason=? WHERE id=?", (why, o["id"]))
                unavailable = True
            if not unavailable:
                self.access._grant_in_tx(c, user, o["role"], o["days"], now, source="payment", lower="reject",
                                         plan_id=o["plan_id"], amount_cents=o["paid_cents"], channel=o["channel"],
                                         note=o["order_no"], actor=actor)
                gid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                c.execute("UPDATE orders SET grant_id=? WHERE id=?", (gid, o["id"]))
        if unavailable:
            self.store.audit(actor, "order_fulfill_rejected", order_no, {"reason": why})
            raise AccessError(409, {
                "requote_needed": "挂起期间用户又买了低等级的付费套餐，按原条件开通会让那笔作废；请原路退款后让用户重新下单",
                "voucher_unavailable": "这笔订单用的代金券已不可用（过期、作废或被别的订单用掉），不能补开通；请原路退款",
            }.get(why, "折抵来源已变化（来源订单已退款、有处理中的退款或未使用天数不够），不能补开通；订单保持挂起，请原路退款"))
        self.store.audit(actor, "order_fulfill", order_no)
        return dict(self._order(order_no))

    def set_invoice(self, order_no: str, invoiced: bool, note: str, actor: str) -> Dict[str, Any]:
        o = self._order(order_no)
        if not o or o["status"] not in PAID_STATES:
            raise AccessError(409, "只有已支付的订单可以标记开票")
        if not o["paid_cents"]:
            raise AccessError(409, "零元订单没有收款，不开发票")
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
        refundable = (o["paid_cents"] or 0) - o["refunded_cents"] - (o["credited_cents"] or 0)
        if o["paid_cents"] is None:
            return {"unused_days": o["days"], "chain_days": None, "amount_cents": 0, "deduct_days": 0, "in_chain": False,
                    "refundable_cents": 0, "amount_unknown": True, "value_cents": 0, "cap_cents": 0, "source_cents": 0,
                    "sources": []}
        if o["fulfillment"] == "held":
            # 已收款未开通：可原路全额退（折抵在 held 时已释放），不涉及来源订单
            return {"unused_days": o["days"], "chain_days": None, "amount_cents": max(0, refundable),
                    "deduct_days": 0, "in_chain": False, "refundable_cents": max(0, refundable),
                    "value_cents": max(0, refundable), "cap_cents": max(0, refundable), "source_cents": 0, "sources": []}
        user = self.store.q1("SELECT * FROM users WHERE id=?", (o["user_id"],))
        alloc, total = self._chain_allocation(user, self.clock()) if user else ({}, 0.0)
        secs = alloc.get(o["grant_id"], 0.0)
        unused = math.ceil(secs / DAY) if secs > 0 else 0            # 不足一天按一天（对用户有利）
        unused = min(unused, o["days"])
        # 升级订单（ZS-143）：总价值 V =（实付 + 折抵）× 未使用天数 ÷ 订单天数，向上取整到分。
        # 这一次最多可退 = V + 「已扣回天数对应、还没退给用户的价值」− 在途；见 _upgrade_avail。现金部分另以
        # 「实付 − 已退 − 已被折抵」为上限，超出的部分可以从来源订单原路退回（保底）
        value_base = (o["paid_cents"] or 0) + (o["credit_cents"] or 0)
        value = -(-value_base * unused // o["days"]) if o["days"] else 0   # 向上取整到分
        upgrade = (o["credit_cents"] or 0) > 0
        if upgrade:
            av = self._upgrade_avail(None, o, unused)
            cap_total = av["avail"]
            cash = max(0, min(cap_total, refundable - av["pending_cash"]))
        else:
            cap_total = value
            cash = max(0, min(value, refundable))
        sources, left = [], cap_total - cash
        if upgrade and left > 0:
            # 每笔来源退回不超过「被本单折抵、还没退回、也不在途」的金额，从新到旧
            now = self.clock()
            for cr in self.store.q("SELECT oc.*, s.order_no, s.channel, s.paid_at, s.paid_cents, s.refunded_cents, s.invoiced_at "
                                   "FROM order_credits oc JOIN orders s ON s.id=oc.source_id "
                                   "WHERE oc.order_id=? AND oc.status='applied' ORDER BY oc.source_id DESC", (o["id"],)):
                busy = self.store.q1(f"SELECT COALESCE(SUM(amount_cents),0) v FROM refunds WHERE credit_id=? "
                                     f"AND status IN {OPEN_REFUND}", (cr["id"],))["v"]
                room = min(cr["cents"] - cr["returned_cents"] - busy, (cr["paid_cents"] or 0) - cr["refunded_cents"])
                take = min(room, left)
                if take > 0:
                    sources.append({"credit_id": cr["id"], "order_no": cr["order_no"], "channel": cr["channel"],
                                    "cents": take, "old": bool(cr["paid_at"] and now - cr["paid_at"] > OLD_SOURCE_DAYS * DAY),
                                    "invoiced": bool(cr["invoiced_at"])})
                    left -= take
        return {"unused_days": unused, "chain_days": math.ceil(total / DAY) if total > 0 else 0,
                "amount_cents": cash, "deduct_days": unused, "value_cents": value, "cap_cents": cap_total,
                "source_cents": sum(x["cents"] for x in sources), "sources": sources,
                "in_chain": o["grant_id"] in alloc, "refundable_cents": max(0, refundable)}

    def _upgrade_avail(self, c, o, unused: int, exclude_row: Optional[int] = None) -> Dict[str, int]:
        """升级订单此刻（这一次操作）最多还能退给用户多少（审查 1、9）。
        B = 实付 + 折抵；d = 已经成功扣回的天数（开通记录里指向本单的 refund 行）；R = 已退给用户的合计（本单现金 + 来源退回，只算成功的）；
        I = 在途（排队、处理中）的合计。可退 = ⌈B ×（未使用 + d）÷ 订单天数⌉ − R − I，不低于 0。
        - 「只退现金、扣完天数」之后，被折抵部分仍可单独退回：额度来自已扣回的 d 天，不来自历史上算过的数；
        - 失败或被拒的退款不留任何痕迹（R、d 只记成功）；时间流逝时「未使用」变少，额度随之下降。"""
        q1 = (lambda sql, a: c.execute(sql, a).fetchone()) if c is not None else self.store.q1
        B = (o["paid_cents"] or 0) + (o["credit_cents"] or 0)
        d = self._deducted_days(o["grant_id"], c)
        R = o["value_returned_cents"] or 0
        I = q1("SELECT COALESCE(SUM(r.amount_cents),0) FROM refunds r LEFT JOIN order_credits oc ON oc.id=r.credit_id "
               f"WHERE r.status IN {OPEN_REFUND} AND (r.order_id=? OR oc.order_id=?) AND r.id IS NOT ?",
               (o["id"], o["id"], exclude_row))[0]
        pending_cash = q1(f"SELECT COALESCE(SUM(amount_cents),0) FROM refunds WHERE order_id=? AND status IN {OPEN_REFUND} "
                          "AND id IS NOT ?", (o["id"], exclude_row))[0]
        days = o["days"] or 1
        entitled = -(-B * min(days, unused + d) // days)
        return {"avail": max(0, entitled - R - I), "entitled": entitled, "deducted_days": d, "returned": R,
                "inflight": I, "pending_cash": pending_cash}

    # ------------------------------------------------------------------ 退款
    def refund(self, order_no: str, amount_cents: int, deduct_days: int, reason: str, actor: str,
               request_key: Optional[str] = None, source_cents: int = 0) -> Dict[str, Any]:
        """source_cents > 0：升级订单退款被实付上限卡住时，超出部分从来源订单原路退回（ZS-143 保底）。
        只有现金部分退到上限时才能用；几笔金额在同一个事务里定死，各走各的渠道，任何一笔失败都只会少退。"""
        o = self._order(order_no)
        if not o:
            raise AccessError(404, "订单不存在")
        if o["channel"] != "none" or amount_cents:
            self._channel(o["channel"])           # 渠道不可用：先拒绝，不留孤儿行（审查 2）；零元订单只能退来源部分
        if not isinstance(source_cents, int) or source_cents < 0:
            raise AccessError(422, "来源订单退回金额无效")
        reason = (reason or "").strip()
        key = (request_key or "").strip()[:64] or None
        now = self.clock()
        with self.store.tx() as c:                # 检查与插入在同一个事务里（审查 5）
            if key:
                # 幂等键按整组生效（ZS-143 审查 4）：键记在这一组的第一笔上（现金那笔，或现金为 0 时第一笔来源退回）
                # 记在来源订单那笔上的键加了本单前缀（u<本单id>:键），不会和来源订单自己的退款键冲突
                hit = c.execute("SELECT r.* FROM refunds r LEFT JOIN order_credits oc ON oc.id=r.credit_id "
                                "WHERE ((r.order_id=? AND r.request_key=?) OR (oc.order_id=? AND r.request_key=?)) "
                                "ORDER BY r.id LIMIT 1", (o["id"], key, o["id"], f"u{o['id']}:{key}")).fetchone()
                if hit:
                    return self._group_view(hit)  # 同一幂等键的重复提交：返回同一组
            o = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
            # 升级订单的现金退完后（refunded），被折抵的部分仍可单独从来源订单退回
            late_source = o["status"] == "refunded" and source_cents > 0 and (o["credit_cents"] or 0) > 0
            if o["status"] not in ("paid", "partially_refunded") and not late_source:
                raise AccessError(409, "只有已支付且未退完的订单可以退款")
            if o["paid_cents"] is None:
                raise AccessError(409, "这笔订单的实付金额未核实，请先「向渠道查询」")
            if not reason or len(reason) > 200:
                raise AccessError(422, "请填写退款原因（200 字以内）")
            if c.execute("SELECT 1 FROM order_credits WHERE source_id=? AND status='pending'", (o["id"],)).fetchone():
                raise AccessError(409, "这笔订单正被一张待支付的升级订单折抵，请等那张订单支付或关闭后再退款")
            refundable = o["paid_cents"] - o["refunded_cents"] - o["credited_cents"]
            if source_cents == 0 and (not isinstance(amount_cents, int) or not (0 < amount_cents <= refundable)):
                raise AccessError(422, f"退款金额应在 0.01 到 {max(0, refundable) / 100:.2f} 元之间"
                                       + ("（其余已被升级订单折抵）" if o["credited_cents"] else ""))
            if c.execute(f"SELECT 1 FROM refunds WHERE order_id=? AND status IN {OPEN_REFUND}", (o["id"],)).fetchone():
                raise AccessError(409, "该订单有处理中的退款，请等待结果或在后台人工处理")
            sugg = self.refund_suggestion(o)
            if (o["credit_cents"] or 0) > 0 and o["fulfillment"] == "granted" and amount_cents + source_cents > sugg["cap_cents"]:
                # 升级订单：任何一次退款（含只退现金）都不超过此刻的可退额（审查 9）
                raise AccessError(422, f"这一次最多可退 {sugg['cap_cents'] / 100:.2f} 元（按此刻未使用天数和已扣回天数计算）")
            # 扣回天数上限 = 这笔订单此刻还占着的未使用天数（审查 6）；不在当前会员链上只能为 0
            cap = sugg["unused_days"] if (o["fulfillment"] == "granted" and sugg["in_chain"]) else 0
            if not isinstance(deduct_days, int) or not (0 <= deduct_days <= cap):
                raise AccessError(422, f"扣回天数应在 0 到 {cap} 之间（这笔订单当前还占着 {cap} 天）")
            plan_src: list = []
            if source_cents:
                # 保底：现金必须退到上限、合计不超过总价值、来源部分不超过建议的可退回额
                if not isinstance(amount_cents, int) or amount_cents != sugg["amount_cents"] or amount_cents != max(0, refundable):
                    raise AccessError(422, f"从来源订单退回之前，现金部分要先退到上限 {max(0, refundable) / 100:.2f} 元")
                if amount_cents + source_cents > sugg["cap_cents"] or source_cents > sugg["source_cents"]:
                    raise AccessError(422, f"来源订单退回最多 {sugg['source_cents'] / 100:.2f} 元")
                left = source_cents
                for x in sugg["sources"]:
                    take = min(x["cents"], left)
                    if take <= 0:
                        break
                    cr = c.execute("SELECT * FROM order_credits WHERE id=?", (x["credit_id"],)).fetchone()
                    if c.execute(f"SELECT 1 FROM refunds WHERE order_id=? AND status IN {OPEN_REFUND}",
                                 (cr["source_id"],)).fetchone():
                        raise AccessError(409, f"来源订单 {x['order_no']} 有处理中的退款，请稍后再试")
                    plan_src.append((cr, take))
                    left -= take
            no = "RF" + new_order_no(now)[2:]
            rows = []
            # 有先后：先提交本单现金那笔（带扣回天数）；它成功后才依次提交来源订单那几笔（queued）。
            # 现金为 0 时，扣回天数挂在第一笔来源退款上
            if amount_cents > 0:
                rows.append(c.execute("INSERT INTO refunds(refund_no,order_id,amount_cents,deduct_days,reason,actor,created_at,"
                                      "request_key,group_no) VALUES(?,?,?,?,?,?,?,?,?)",
                                      (no, o["id"], amount_cents, deduct_days, reason, actor, now, key,
                                       no if plan_src else None)).lastrowid)
            for i, (cr, take) in enumerate(plan_src, 1):
                first = not rows
                rows.append(c.execute("INSERT INTO refunds(refund_no,order_id,amount_cents,deduct_days,reason,actor,created_at,"
                                      "credit_id,group_no,status,request_key) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                      (f"{no}{i}", cr["source_id"], take, deduct_days if first else 0,
                                       f"升级订单 {o['order_no']} 退款：退回被折抵部分", actor, now, cr["id"], no,
                                       "pending" if first else "queued",
                                       f"u{o['id']}:{key}" if (first and key) else None)).lastrowid)
        self.store.audit(actor, "refund_request", order_no, {"refund_no": no, "amount_cents": amount_cents,
                                                              "source_cents": source_cents, "deduct_days": deduct_days,
                                                              "reason": reason, "test": bool(o["is_test"])})
        self._submit_row(rows[0])          # 后面的由前一笔成功时依次提交（_advance_group）
        return self._group_view(self.store.q1("SELECT * FROM refunds WHERE id=?", (rows[0],)))

    def _group_view(self, r) -> Dict[str, Any]:
        """返回第一笔；属于退款组时附上整组（按先后）。"""
        r = dict(self.store.q1("SELECT * FROM refunds WHERE id=?", (r["id"],)))
        if not r["group_no"]:
            return r
        rows = [dict(x) for x in self.store.q("SELECT * FROM refunds WHERE group_no=? ORDER BY id", (r["group_no"],))]
        return {**rows[0], "group": rows} if len(rows) > 1 else rows[0]

    def _submit_row(self, rid: int) -> None:
        r = self.store.q1("SELECT * FROM refunds WHERE id=?", (rid,))
        ro = self.store.q1("SELECT * FROM orders WHERE id=?", (r["order_id"],))
        try:
            rch = self._channel(ro["channel"])
        except AccessError:
            self._apply_refund_result(ro, r, "failed", None, "该订单的支付渠道暂不可用")
            return
        self._submit_refund(rch, ro, r)

    def _row_fits(self, c, r) -> bool:
        """一笔（失败后要重试的）退款金额按此刻的余额是否仍然成立。"""
        o = c.execute("SELECT * FROM orders WHERE id=?", (r["order_id"],)).fetchone()
        if r["credit_id"]:
            cr = c.execute("SELECT * FROM order_credits WHERE id=?", (r["credit_id"],)).fetchone()
            busy = c.execute(f"SELECT COALESCE(SUM(amount_cents),0) FROM refunds WHERE credit_id=? AND id<>? "
                             f"AND status IN {OPEN_REFUND}", (cr["id"], r["id"])).fetchone()[0]
            if r["amount_cents"] > min(cr["cents"] - cr["returned_cents"] - busy, (o["paid_cents"] or 0) - o["refunded_cents"]):
                return False
            up = c.execute("SELECT * FROM orders WHERE id=?", (cr["order_id"],)).fetchone()
        else:
            if r["amount_cents"] > (o["paid_cents"] or 0) - o["refunded_cents"] - o["credited_cents"]:
                return False
            up = o if (o["credit_cents"] or 0) > 0 else None
        if up is not None and up["fulfillment"] == "granted":
            # 升级订单：按此刻的可退额重新算（未使用天数会随时间减少），这一笔不能超过（审查 1）
            user = c.execute("SELECT * FROM users WHERE id=?", (up["user_id"],)).fetchone()
            alloc = self._chain_allocation(user, self.clock())[0] if user else {}
            secs = alloc.get(up["grant_id"], 0.0)
            unused = min(math.ceil(secs / DAY) if secs > 0 else 0, up["days"])
            if r["amount_cents"] > self._upgrade_avail(c, up, unused, exclude_row=r["id"])["avail"]:
                return False
        return True

    def _advance_group(self, group_no: Optional[str]) -> None:
        """同组退款：前面的都成功后，把下一笔排队的改为处理中并提交。前面有失败或处理中的就停在这里。"""
        if not group_no:
            return
        rows = self.store.q("SELECT * FROM refunds WHERE group_no=? ORDER BY id", (group_no,))
        for r in rows:
            if r["status"] == "success":
                continue
            if r["status"] == "queued":
                # 提交前按此刻的余额重新校验（前一笔可能处理了很久，天数和可退额都变了）；不成立就结束这笔，组变为部分完成
                with self.store.tx() as c:
                    cur = c.execute("SELECT * FROM refunds WHERE id=?", (r["id"],)).fetchone()
                    if cur["status"] != "queued":
                        return
                    ok = self._row_fits(c, cur)
                    c.execute("UPDATE refunds SET status=?, finished_at=?, fail_reason=? WHERE id=? AND status='queued'",
                              ("pending", None, None, r["id"]) if ok else
                              ("failed", self.clock(), "金额已不成立（前一笔处理期间天数或余额变化），请按新的建议重新发起", r["id"]))
                if ok:
                    self._submit_row(r["id"])
            return

    def refund_groups(self, order_id: int) -> List[Dict[str, Any]]:
        """后台展示：本单（或作为来源订单）参与的退款组和状态。partial=已有成功、后面有失败或卡住（用户少拿了钱但会员已扣）。"""
        # 本单的行，以及退回本单折抵的行（现金为 0 时整组都在来源订单上）
        nos = [r["group_no"] for r in self.store.q(
            "SELECT DISTINCT group_no FROM refunds WHERE group_no IS NOT NULL AND (order_id=? OR credit_id IN "
            "(SELECT id FROM order_credits WHERE order_id=?))", (order_id, order_id))]
        out = []
        for g in nos:
            rows = [dict(r) for r in self.store.q("SELECT r.*, o.order_no FROM refunds r JOIN orders o ON o.id=r.order_id "
                                                  "WHERE r.group_no=? ORDER BY r.id", (g,))]
            st = {r["status"] for r in rows}
            if st == {"success"}:
                state = "done"
            elif "success" in st and "failed" in st:
                state = "partial"
            elif "failed" in st:
                state = "stopped"
            else:
                state = "in_progress"
            out.append({"group_no": g, "state": state, "rows": rows,
                        "success_cents": sum(r["amount_cents"] for r in rows if r["status"] == "success"),
                        "planned_cents": sum(r["amount_cents"] for r in rows)})
        return out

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
        # 退款组（ZS-143）：组里失败的那笔可以用同一单号重试；排队中的可以人工结束
        grouped_retry = action == "retry" and r["status"] == "failed" and r["group_no"]
        if not (r["status"] == "pending" or grouped_retry or (r["status"] == "queued" and action == "mark_failed")):
            raise AccessError(409, "只有处理中的退款（或退款组里失败、排队的那笔）可以人工处理")
        note = (note or "").strip()[:200]
        if action == "retry":
            if grouped_retry:
                with self.store.tx() as c:
                    if c.execute(f"SELECT 1 FROM refunds WHERE order_id=? AND status IN {OPEN_REFUND}", (o["id"],)).fetchone():
                        raise AccessError(409, "该订单有处理中的退款，请稍后再试")
                    # 失败之后可能已有别的退款成功：重试前按此刻的余额重新校验，金额不再成立就不能重试（防止多退）
                    if not self._row_fits(c, r):
                        raise AccessError(409, "这笔退款失败后订单余额已变化，金额不再成立；请人工结束后按新的建议重新发起")
                    c.execute("UPDATE refunds SET status='pending', finished_at=NULL, fail_reason=NULL WHERE id=? "
                              "AND status='failed'", (r["id"],))
                r = self.store.q1("SELECT * FROM refunds WHERE id=?", (r["id"],))
            self._submit_refund(self._channel(o["channel"]), o, r)
        elif action == "mark_failed":
            if not note:
                raise AccessError(422, "请写明依据（例如已在商户后台确认渠道未受理）")
            self.store.x("UPDATE refunds SET status='failed', finished_at=?, fail_reason=? WHERE id=? "
                         "AND status IN ('pending','queued')", (self.clock(), f"人工结束：{note}", r["id"]))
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
        overlap_note = overrun_note = 0
        with self.store.tx() as c:
            # pending → success/failed；验过签的「成功」还能把 failed 改成 success（审查 1）
            allowed = "status IN ('pending','failed')" if status == "success" else "status='pending'"
            hit = c.execute(f"UPDATE refunds SET status=?, finished_at=?, channel_refund_no=COALESCE(?,channel_refund_no),"
                            f" fail_reason=? WHERE id=? AND {allowed}",
                            (status, now, channel_refund_no, reason if status == "failed" else None, r["id"])).rowcount
            if hit and status == "success":
                order = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
                refunded = order["refunded_cents"] + r["amount_cents"]
                credited = order["credited_cents"]
                overrun = 0
                if r["credit_id"]:
                    # 保底退回成功：来源订单的「已折抵」转为「已退」，二者之和不变，不会超过实付。
                    # 渠道自相矛盾（失败的旧行后来又被确认成功、同一笔折抵已被别的组退回）时，超出部分不让数字变负，
                    # 记为多退并标出（第二轮 3）
                    crow = c.execute("SELECT * FROM order_credits WHERE id=?", (r["credit_id"],)).fetchone()
                    take = max(0, min(r["amount_cents"], crow["cents"] - crow["returned_cents"], credited))
                    overrun = r["amount_cents"] - take
                    credited -= take
                    c.execute("UPDATE order_credits SET returned_cents=returned_cents+? WHERE id=?", (take, r["credit_id"]))
                overlap = refunded + credited - (order["paid_cents"] or 0)
                if overlap > 0:
                    # 来源订单之前「失败」的退款后来被渠道确认成功（审查 8）：钱确实退了，同一部分又被升级订单折抵。
                    # 把超出的部分从折抵里冲回（视为已退回给用户），升级订单标记待人工核对
                    credited -= overlap
                    left = overlap
                    for oc in c.execute("SELECT * FROM order_credits WHERE source_id=? AND status='applied' "
                                        "ORDER BY id DESC", (order["id"],)).fetchall():
                        take = min(left, oc["cents"] - oc["returned_cents"])
                        if take <= 0:
                            continue
                        c.execute("UPDATE order_credits SET returned_cents=returned_cents+? WHERE id=?", (take, oc["id"]))
                        c.execute("UPDATE orders SET value_returned_cents=value_returned_cents+?, attention='credit_overlap' "
                                  "WHERE id=?", (take, oc["order_id"]))
                        left -= take
                        if left <= 0:
                            break
                    overlap_note = overlap
                c.execute("UPDATE orders SET refunded_cents=?, credited_cents=?, status=? WHERE id=?",
                          (refunded, credited, "refunded" if refunded >= (order["paid_cents"] or 0) else "partially_refunded",
                           o["id"]))
                if order["fulfillment"] == "held" and refunded >= (order["paid_cents"] or 0):
                    # 从未开通、钱已全额退回：券回到未使用（退款不退券只针对开通过的订单）
                    self.vouchers.release_in_tx(c, order["id"])
                user = c.execute("SELECT * FROM users WHERE id=?", (o["user_id"],)).fetchone()
                before = user["member_expires_at"] if user else None
                after = before
                up_id = order["id"] if (order["credit_cents"] or 0) > 0 else None
                ded_grant = order["grant_id"]
                if r["credit_id"]:
                    up_id = c.execute("SELECT order_id FROM order_credits WHERE id=?", (r["credit_id"],)).fetchone()[0]
                    ded_grant = c.execute("SELECT grant_id FROM orders WHERE id=?", (up_id,)).fetchone()[0]
                if up_id:
                    c.execute("UPDATE orders SET value_returned_cents=value_returned_cents+? WHERE id=?", (r["amount_cents"], up_id))
                    upo = c.execute("SELECT * FROM orders WHERE id=?", (up_id,)).fetchone()
                    if upo["value_returned_cents"] > (upo["paid_cents"] or 0) + (upo["credit_cents"] or 0):
                        overrun = max(overrun, upo["value_returned_cents"] - (upo["paid_cents"] or 0) - (upo["credit_cents"] or 0))
                if overrun > 0:
                    for oid in {order["id"], up_id} - {None}:
                        c.execute("UPDATE orders SET attention='refund_overrun' WHERE id=?", (oid,))
                    overrun_note = overrun
                if r["deduct_days"] and user and ded_grant:
                    # 退款完成时重新算会员链：只扣这笔订单此刻还占着的时长；已不在链上（如已升级）就不扣（审查 4）
                    # 来源订单那笔（现金为 0 时第一笔）扣的是升级订单的时长
                    alloc, _ = self._chain_allocation(user, now)
                    deducted = min(r["deduct_days"] * DAY, alloc.get(ded_grant, 0.0))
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
                           f"{o['order_no']} {r['refund_no']}", ded_grant, r["actor"], now))
                gid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                c.execute("UPDATE refunds SET grant_id=? WHERE id=?", (gid, r["id"]))
        if hit:
            self.store.audit(r["actor"], f"refund_{status}", o["order_no"],
                             {"refund_no": r["refund_no"], "amount_cents": r["amount_cents"], "reason": reason or None,
                              "deducted_days": round(deducted / DAY, 2)})
            if overrun_note:
                logger.error("refund overrun on %s: %s", o["order_no"], overrun_note)
                self.store.audit("payment", "refund_overrun", o["order_no"], {"refund_no": r["refund_no"], "cents": overrun_note})
            if overlap_note:
                logger.error("credit overlap on %s: %s", o["order_no"], overlap_note)
                self.store.audit("payment", "credit_overlap", o["order_no"], {"refund_no": r["refund_no"], "cents": overlap_note})
            if status == "success":
                self._advance_group(r["group_no"])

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
        # 排队的退款没人推（进程在「前一笔成功」和「提交下一笔」之间退出）：定时任务补推（审查 6）
        # 只取真正能推进的组（有排队行，且组里没有处理中或失败的行），按时间从早到晚（第二轮 4）
        for g in self.store.q("SELECT group_no FROM refunds r WHERE status='queued' AND created_at<? AND NOT EXISTS ("
                              "SELECT 1 FROM refunds x WHERE x.group_no=r.group_no AND x.status IN ('pending','failed')) "
                              "GROUP BY group_no ORDER BY MIN(id) LIMIT ?", (now - 60, SWEEP_BATCH)):
            self._advance_group(g["group_no"])
        return {"closed": closed, "refunds": refunds}

    def pending_paid_orders(self, user_id: int) -> int:
        """注销确认页用：已支付且未退完的订单数。"""
        return self.store.q1("SELECT COUNT(*) c FROM orders WHERE user_id=? AND status IN ('paid','partially_refunded')",
                             (user_id,))["c"]
