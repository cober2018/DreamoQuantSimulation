"""渠道适配的公共类型。渠道只负责「和支付机构说话」：签名、验签、解密、下单、查单、关单、退款；
订单状态和会员开通全部在 payments/orders.py。"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional


class NotifyRejected(Exception):
    """通知验签或解密失败：应答 4xx，渠道会重发。"""


class ChannelError(Exception):
    """出站请求失败（网络、应答验签、业务错误）。订单保持原状，稍后再查。"""


@dataclass
class Notice:
    """渠道告诉我们的一笔交易的状态（来自异步通知或主动查单）。"""
    order_no: str
    paid: bool
    amount_cents: Optional[int] = None
    channel_trade_no: Optional[str] = None
    merchant_ok: bool = True          # 商户号 / AppID 与配置一致
    event_key: str = ""               # 通知 id，用于记录
    kind: str = "payment"             # payment | refund
    refund_no: Optional[str] = None   # kind=refund 时
    refund_status: Optional[str] = None
    currency_ok: bool = True          # 币种是人民币


@dataclass
class RefundResult:
    status: str                       # success | pending | failed | not_found（渠道查不到这笔退款，可用同一退款单号重新提交）
    channel_refund_no: Optional[str] = None
    reason: str = ""


def yuan_to_fen(value: str) -> int:
    """'12.30' → 1230。精确换算，拒绝超过两位小数或非数字。"""
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"金额格式不正确: {value!r}") from None
    fen = d * 100
    if fen != fen.to_integral_value() or d < 0:
        raise ValueError(f"金额格式不正确: {value!r}")
    return int(fen)


def fen_to_yuan(fen: int) -> str:
    return f"{fen // 100}.{fen % 100:02d}"
