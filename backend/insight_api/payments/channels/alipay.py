"""支付宝（开放平台，RSA2 公钥模式）：电脑网站支付、手机网站支付。

不用第三方 SDK。签名规则：参数按键名 ASCII 升序，去掉 sign（验签时另去掉 sign_type）和空值，
以 key=value 用 & 连接，SHA256withRSA，Base64。私钥和支付宝公钥都从文件读取，代码里没有任何密钥。
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Mapping, Optional
from urllib.parse import parse_qsl, urlencode

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from .base import ChannelError, Notice, NotifyRejected, RefundResult, fen_to_yuan, yuan_to_fen


def load_private_key(data: bytes):
    """PEM，或支付宝密钥工具导出的不带头尾的 base64（PKCS#8 或 PKCS#1 的 DER）。"""
    if b"-----BEGIN" in data:
        return serialization.load_pem_private_key(data, password=None)
    try:
        return serialization.load_der_private_key(base64.b64decode(b"".join(data.split())), password=None)
    except ValueError:
        raise ValueError("支付宝应用私钥格式无法识别（应为 PEM 或 base64）") from None


def load_public_key(data: bytes):
    """PEM，或支付宝开放平台复制出来的不带头尾的 base64（SubjectPublicKeyInfo DER）。"""
    if b"-----BEGIN" in data:
        return serialization.load_pem_public_key(data)
    try:
        return serialization.load_der_public_key(base64.b64decode(b"".join(data.split())))
    except ValueError:
        raise ValueError("支付宝公钥格式无法识别（应为 PEM 或 base64）") from None

PROD_GATEWAY = "https://openapi.alipay.com/gateway.do"
CN = timezone(timedelta(hours=8))
PAID_STATES = {"TRADE_SUCCESS", "TRADE_FINISHED"}


def sign_content(params: Mapping[str, Any], *, exclude=("sign",)) -> str:
    return "&".join(f"{k}={params[k]}" for k in sorted(params)
                    if k not in exclude and params[k] is not None and params[k] != "")


def rsa2_sign(private_key, content: str) -> str:
    return base64.b64encode(private_key.sign(content.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())).decode()


def rsa2_verify(public_key, content: str, sign: str) -> bool:
    try:
        public_key.verify(base64.b64decode(sign), content.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
        return True
    except (InvalidSignature, ValueError):
        return False


def response_node(raw: str, key: str) -> Optional[str]:
    """从应答原文里取出 "<key>": {...} 的原始 JSON 子串（支付宝对这段原文签名，不能先解析再序列化）。"""
    start = raw.find(f'"{key}"')
    if start < 0:
        return None
    i = raw.find("{", start)
    if i < 0:
        return None
    depth, in_str, esc = 0, False, False
    for j in range(i, len(raw)):
        ch = raw[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return raw[i:j + 1]
    return None


class AlipayChannel:
    name = "alipay"
    scenes = {"pc", "wap"}
    notify_ok = (200, "text/plain", b"success")
    notify_fail = (400, "text/plain", b"failure")

    def __init__(self, *, app_id: str, seller_id: str, private_key_pem: bytes, alipay_public_key_pem: bytes,
                 public_base: str, gateway: str = PROD_GATEWAY, transport: Optional[httpx.BaseTransport] = None):
        self.app_id, self.seller_id = app_id, seller_id
        self._key = load_private_key(private_key_pem)
        self._alipay_pub = load_public_key(alipay_public_key_pem)
        self.gateway = gateway
        base = public_base.rstrip("/")
        self.notify_url = f"{base}/api/v1/pay/notify/alipay"
        self.return_url = f"{base}/pay/result"
        self._http = httpx.Client(timeout=10, transport=transport)

    # ---- 公共参数 ----
    def _common(self, method: str, biz: Dict[str, Any], **extra) -> Dict[str, str]:
        params = {"app_id": self.app_id, "method": method, "format": "JSON", "charset": "utf-8",
                  "sign_type": "RSA2", "timestamp": datetime.now(CN).strftime("%Y-%m-%d %H:%M:%S"),
                  "version": "1.0", "biz_content": json.dumps(biz, ensure_ascii=False, separators=(",", ":")), **extra}
        params["sign"] = rsa2_sign(self._key, sign_content(params))
        return params

    # ---- 下单：服务端生成带签名的跳转地址 ----
    def create(self, order, scene: str, ctx: Optional[dict] = None) -> dict:
        if scene not in self.scenes:
            raise ChannelError(f"支付宝不支持场景 {scene}")
        biz = {"out_trade_no": order["order_no"], "total_amount": fen_to_yuan(order["amount_cents"]),
               "subject": f"知数星耀 {order['plan_name']}",
               "product_code": "FAST_INSTANT_TRADE_PAY" if scene == "pc" else "QUICK_WAP_WAY",
               "time_expire": datetime.fromtimestamp(order["expires_at"], CN).strftime("%Y-%m-%d %H:%M:%S")}
        if scene == "wap":
            biz["quit_url"] = self.return_url
        method = "alipay.trade.page.pay" if scene == "pc" else "alipay.trade.wap.pay"
        params = self._common(method, biz, notify_url=self.notify_url,
                              return_url=f"{self.return_url}?order={order['order_no']}")
        return {"type": "redirect", "url": f"{self.gateway}?{urlencode(params)}"}

    # ---- 异步通知 ----
    def parse_notify(self, headers, body: bytes) -> Notice:
        try:
            params = dict(parse_qsl(body.decode("utf-8"), keep_blank_values=True, strict_parsing=True))
        except (UnicodeDecodeError, ValueError):
            raise NotifyRejected("通知格式不正确")
        sign = params.get("sign", "")
        if not sign or not rsa2_verify(self._alipay_pub, sign_content(params, exclude=("sign", "sign_type")), sign):
            raise NotifyRejected("支付宝通知验签失败")
        try:
            amount = yuan_to_fen(params.get("total_amount", ""))
        except ValueError:
            amount = None
        return Notice(order_no=params.get("out_trade_no", ""), paid=params.get("trade_status") in PAID_STATES,
                      amount_cents=amount, channel_trade_no=params.get("trade_no"),
                      merchant_ok=params.get("app_id") == self.app_id
                      and (not params.get("seller_id") or params.get("seller_id") == self.seller_id),
                      event_key=params.get("notify_id", ""))

    # ---- 出站接口 ----
    def _call(self, method: str, biz: Dict[str, Any]) -> Dict[str, Any]:
        params = self._common(method, biz)
        try:
            resp = self._http.post(self.gateway, data=params,
                                   headers={"Content-Type": "application/x-www-form-urlencoded;charset=utf-8"})
        except httpx.HTTPError as e:
            raise ChannelError(f"支付宝请求失败: {type(e).__name__}") from None
        raw = resp.text
        node_key = method.replace(".", "_") + "_response"
        node = response_node(raw, node_key)
        try:
            sign = json.loads(raw).get("sign")
        except ValueError:
            raise ChannelError("支付宝应答不是 JSON") from None
        if node is None:
            raise ChannelError("支付宝应答缺少业务节点")
        if not sign or not rsa2_verify(self._alipay_pub, node, sign):
            raise ChannelError("支付宝应答验签失败")
        return json.loads(node)        # 只用验过签的那段原文

    def query(self, order) -> Optional[Notice]:
        r = self._call("alipay.trade.query", {"out_trade_no": order["order_no"]})
        if r.get("code") != "10000":
            if r.get("sub_code") == "ACQ.TRADE_NOT_EXIST":
                return None
            raise ChannelError(f"支付宝查单失败: {r.get('sub_code') or r.get('code')}")
        if r.get("out_trade_no") and r["out_trade_no"] != order["order_no"]:
            raise ChannelError("支付宝查单应答的订单号不符")
        try:
            amount = yuan_to_fen(r.get("total_amount", ""))
        except ValueError:
            amount = None
        return Notice(order_no=order["order_no"], paid=r.get("trade_status") in PAID_STATES, amount_cents=amount,
                      channel_trade_no=r.get("trade_no"), event_key="query")

    def close(self, order) -> None:
        r = self._call("alipay.trade.close", {"out_trade_no": order["order_no"]})
        # 用户没扫码时支付宝侧没有交易：视为已关闭。已到 time_expire 自动关闭的交易再关单会报状态不合法，
        # 调用前已经查过单确认未支付，这里同样视为已关闭（文档未能核实具体应答，见 PAYMENT-SETUP 上线门槛）
        if r.get("code") != "10000" and r.get("sub_code") not in ("ACQ.TRADE_NOT_EXIST", "ACQ.TRADE_STATUS_ERROR"):
            raise ChannelError(f"支付宝关单失败: {r.get('sub_code') or r.get('code')}")

    def refund(self, order, refund) -> RefundResult:
        try:
            return self._refund(order, refund)
        except ChannelError as e:     # 网络或应答问题：渠道可能已受理，按处理中记，之后用同一 out_request_no 重查（幂等）
            return RefundResult("pending", reason=str(e))

    def _refund(self, order, refund) -> RefundResult:
        r = self._call("alipay.trade.refund", {"out_trade_no": order["order_no"],
                                               "refund_amount": fen_to_yuan(refund["amount_cents"]),
                                               "out_request_no": refund["refund_no"],
                                               "refund_reason": (refund.get("reason") or "")[:100]})
        if r.get("code") == "20000" or (r.get("sub_code") or "").startswith("isp.") or r.get("sub_code") == "ACQ.SYSTEM_ERROR":
            return RefundResult("pending", reason=f"{r.get('sub_code') or r.get('code')}")
        if r.get("code") != "10000":
            return RefundResult("failed", reason=f"{r.get('sub_code') or r.get('code')}: {r.get('sub_msg') or r.get('msg') or ''}")
        # fund_change=Y 表示本次请求退款成功；N 可能是重复请求，以退款查询为准
        return RefundResult("success" if r.get("fund_change") == "Y" else "pending", channel_refund_no=r.get("trade_no"))

    def query_refund(self, order, refund) -> RefundResult:
        r = self._call("alipay.trade.fastpay.refund.query", {"out_trade_no": order["order_no"],
                                                             "out_request_no": refund["refund_no"]})
        if r.get("code") != "10000":
            raise ChannelError(f"支付宝退款查询失败: {r.get('sub_code') or r.get('code')}")
        if r.get("refund_status") == "REFUND_SUCCESS":
            return RefundResult("success", channel_refund_no=r.get("trade_no"))
        # 没有退款状态：支付宝没有这笔成功的退款（请求没到或没成功）。用同一 out_request_no 重新提交是幂等的
        return RefundResult("not_found")
