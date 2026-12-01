"""模拟渠道：只用于开发和测试，production 环境配置拒绝启用（config.py）。
「支付」由本站的模拟支付页触发：生成一份带 HMAC 签名的通知，走与真实渠道完全相同的通知处理流程。"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from typing import Dict, Optional

from .base import Notice, NotifyRejected, RefundResult

MOCK_MERCHANT = "mock-merchant"


class MockChannel:
    name = "mock"
    scenes = {"pc", "wap", "native"}

    def __init__(self, public_base: str = ""):
        self._key = secrets.token_bytes(32)
        self.public_base = public_base.rstrip("/")
        self.trades: Dict[str, dict] = {}       # order_no → {paid, amount_cents, trade_no, closed}
        self.refunds: Dict[str, RefundResult] = {}
        self.refund_mode = "success"            # 测试可改为 pending / failed
        self.fail_calls = False                 # 测试：模拟渠道不可用

    # ---- 下单 ----
    def create(self, order, scene: str, ctx: Optional[dict] = None) -> dict:
        self.trades.setdefault(order["order_no"], {"paid": False, "amount_cents": order["amount_cents"],
                                                   "trade_no": None, "closed": False})
        url = f"{self.public_base}/api/v1/pay/mock/{order['order_no']}"
        if scene == "native":
            return {"type": "qrcode", "code_url": url}
        return {"type": "redirect", "url": url}

    # ---- 模拟付款：生成签名通知（测试与模拟支付页共用）----
    def make_notify(self, order_no: str, amount_cents: int, *, merchant: str = MOCK_MERCHANT,
                    event_key: Optional[str] = None, kind: str = "payment", refund_no: Optional[str] = None,
                    refund_status: str = "SUCCESS") -> tuple:
        trade = self.trades.setdefault(order_no, {"paid": False, "amount_cents": amount_cents, "trade_no": None,
                                                  "closed": False})
        if kind == "payment":
            if trade["closed"]:
                raise ValueError("订单已在渠道侧关闭，不能再付款")
            trade.update(paid=True, trade_no=trade["trade_no"] or f"MOCK{secrets.token_hex(6).upper()}",
                         paid_amount=amount_cents)
        body = json.dumps({"order_no": order_no, "amount_cents": amount_cents, "trade_no": trade["trade_no"],
                           "merchant": merchant, "event_key": event_key or secrets.token_hex(8), "kind": kind,
                           "refund_no": refund_no, "refund_status": refund_status}).encode()
        sig = hmac.new(self._key, body, hashlib.sha256).hexdigest()
        return {"x-mock-sign": sig}, body

    def parse_notify(self, headers, body: bytes) -> Notice:
        sig = headers.get("x-mock-sign", "")
        if not hmac.compare_digest(sig, hmac.new(self._key, body, hashlib.sha256).hexdigest()):
            raise NotifyRejected("mock 签名不符")
        d = json.loads(body)
        return Notice(order_no=d["order_no"], paid=d["kind"] == "payment", amount_cents=d["amount_cents"],
                      channel_trade_no=d["trade_no"], merchant_ok=d["merchant"] == MOCK_MERCHANT,
                      event_key=d["event_key"], kind=d["kind"], refund_no=d.get("refund_no"),
                      refund_status=d.get("refund_status"))

    notify_ok = (200, "text/plain", b"success")
    notify_fail = (400, "text/plain", b"fail")

    # ---- 查单、关单、退款 ----
    def _check(self):
        if self.fail_calls:
            from .base import ChannelError
            raise ChannelError("mock 渠道不可用")

    def query(self, order) -> Optional[Notice]:
        self._check()
        t = self.trades.get(order["order_no"])
        if not t:
            return None
        return Notice(order_no=order["order_no"], paid=t["paid"], amount_cents=t.get("paid_amount", t["amount_cents"]),
                      channel_trade_no=t["trade_no"], event_key="query")

    def close(self, order) -> None:
        self._check()
        t = self.trades.setdefault(order["order_no"], {"paid": False, "amount_cents": order["amount_cents"],
                                                       "trade_no": None, "closed": False})
        if not t["paid"]:
            t["closed"] = True

    def refund(self, order, refund) -> RefundResult:
        self._check()
        if refund["refund_no"] in self.refunds and self.refunds[refund["refund_no"]].status == "success":
            return self.refunds[refund["refund_no"]]       # 同一退款单号重复提交：幂等
        r = RefundResult(status=self.refund_mode, channel_refund_no=f"MOCKR{secrets.token_hex(5).upper()}",
                         reason="模拟退款失败" if self.refund_mode == "failed" else "")
        self.refunds[refund["refund_no"]] = r
        return r

    def query_refund(self, order, refund) -> RefundResult:
        self._check()
        return self.refunds.get(refund["refund_no"], RefundResult(status="not_found"))
