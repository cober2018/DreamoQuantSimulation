"""微信支付 APIv3（直连商户，「微信支付公钥」验签模式）：Native 扫码支付。

- 请求：签名串 = 方法\\nURL\\n时间戳\\n随机串\\n报文主体\\n，商户私钥 SHA256withRSA，放进
  Authorization: WECHATPAY2-SHA256-RSA2048 mchid="",nonce_str="",signature="",timestamp="",serial_no=""
- 应答和通知：验签串 = 时间戳\\n随机串\\n报文主体\\n，用微信支付公钥验 Wechatpay-Signature；
  Wechatpay-Serial 必须等于配置的公钥 ID（不是公钥 ID 说明是「平台证书」模式，本实现不支持，直接拒绝）。
- 通知的 resource 用 APIv3 密钥 AEAD_AES_256_GCM 解密。
小程序 JSAPI 这一轮不做（ZS-140 v2），scene 只有 native。
"""
from __future__ import annotations

import base64
import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Mapping, Optional, Tuple

import httpx
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .base import ChannelError, Notice, NotifyRejected, RefundResult

API_BASE = "https://api.mch.weixin.qq.com"
CN = timezone(timedelta(hours=8))
TS_WINDOW = 300


def sign_message(method: str, url: str, timestamp: str, nonce: str, body: str) -> str:
    return f"{method}\n{url}\n{timestamp}\n{nonce}\n{body}\n"


def verify_message(timestamp: str, nonce: str, body: str) -> str:
    return f"{timestamp}\n{nonce}\n{body}\n"


def rsa_sign(private_key, message: str) -> str:
    return base64.b64encode(private_key.sign(message.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())).decode()


def rsa_verify(public_key, message: str, signature: str) -> bool:
    try:
        public_key.verify(base64.b64decode(signature), message.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
        return True
    except (InvalidSignature, ValueError):
        return False


def decrypt_resource(apiv3_key: bytes, resource: Mapping[str, Any]) -> Dict[str, Any]:
    if resource.get("algorithm") != "AEAD_AES_256_GCM":
        raise NotifyRejected("不支持的加密算法")
    try:
        plain = AESGCM(apiv3_key).decrypt(resource["nonce"].encode(), base64.b64decode(resource["ciphertext"]),
                                          (resource.get("associated_data") or "").encode())
        return json.loads(plain)
    except (InvalidTag, KeyError, ValueError):
        raise NotifyRejected("通知解密失败") from None


class WechatPayChannel:
    name = "wechat"
    scenes = {"native"}
    notify_ok = (204, "text/plain", b"")
    notify_fail = (400, "application/json", b'{"code":"FAIL","message":"rejected"}')

    def __init__(self, *, mchid: str, appid: str, cert_serial: str, private_key_pem: bytes, apiv3_key: bytes,
                 public_key_id: str, public_key_pem: bytes, public_base: str, api_base: str = API_BASE,
                 transport: Optional[httpx.BaseTransport] = None, clock=time.time):
        if len(apiv3_key) != 32:
            raise ValueError("APIv3 密钥应为 32 字节")
        self.mchid, self.appid, self.serial = mchid, appid, cert_serial
        self._key = serialization.load_pem_private_key(private_key_pem, password=None)
        self._apiv3 = apiv3_key
        self.public_key_id = public_key_id
        self._pub = serialization.load_pem_public_key(public_key_pem)
        self.api_base = api_base.rstrip("/")
        base = public_base.rstrip("/")
        self.notify_url = f"{base}/api/v1/pay/notify/wechat"
        self.refund_notify_url = f"{base}/api/v1/pay/notify/wechat-refund"
        self._http = httpx.Client(timeout=10, transport=transport)
        self._clock = clock

    # ---- 签名与验签 ----
    def authorization(self, method: str, url: str, body: str, *, timestamp: Optional[str] = None,
                      nonce: Optional[str] = None) -> str:
        ts = timestamp or str(int(self._clock()))
        nonce = nonce or secrets.token_hex(16).upper()
        sig = rsa_sign(self._key, sign_message(method, url, ts, nonce, body))
        return (f'WECHATPAY2-SHA256-RSA2048 mchid="{self.mchid}",nonce_str="{nonce}",signature="{sig}",'
                f'timestamp="{ts}",serial_no="{self.serial}"')

    def _verify_headers(self, headers, body: str, *, check_time: bool = True) -> bool:
        h = {k.lower(): v for k, v in headers.items()}
        if h.get("wechatpay-serial") != self.public_key_id:
            return False
        ts, nonce, sig = h.get("wechatpay-timestamp", ""), h.get("wechatpay-nonce", ""), h.get("wechatpay-signature", "")
        try:
            # 应答必须新鲜；通知不查时效：文档没有写明重发通知是否重新签名，而通知处理是幂等的，重放没有效果
            if check_time and abs(self._clock() - int(ts)) > TS_WINDOW:
                return False
        except ValueError:
            return False
        return bool(nonce and sig) and rsa_verify(self._pub, verify_message(ts, nonce, body), sig)

    def _request(self, method: str, path: str, payload: Optional[dict] = None) -> Tuple[int, Dict[str, Any]]:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) if payload is not None else ""
        # Wechatpay-Serial 带微信支付公钥 ID：告诉微信用公钥签名应答（官方「如何从平台证书切换成微信支付公钥」）
        headers = {"Authorization": self.authorization(method, path, body), "Accept": "application/json",
                   "User-Agent": "dk-insight", "Wechatpay-Serial": self.public_key_id}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        try:
            resp = self._http.request(method, self.api_base + path, content=body.encode("utf-8") if body else None,
                                      headers=headers)
        except httpx.HTTPError as e:
            raise ChannelError(f"微信支付请求失败: {type(e).__name__}") from None
        text = resp.text
        if resp.status_code < 300 and not self._verify_headers(resp.headers, text):
            raise ChannelError("微信支付应答验签失败")
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            data = {}
        return resp.status_code, data

    # ---- 下单 ----
    def create(self, order, scene: str, ctx: Optional[dict] = None) -> dict:
        if scene != "native":
            raise ChannelError(f"微信支付不支持场景 {scene}")
        status, data = self._request("POST", "/v3/pay/transactions/native", {
            "appid": self.appid, "mchid": self.mchid, "description": f"知数星耀 {order['plan_name']}"[:127],
            "out_trade_no": order["order_no"],
            "time_expire": datetime.fromtimestamp(order["expires_at"], CN).isoformat(timespec="seconds"),
            "notify_url": self.notify_url, "amount": {"total": order["amount_cents"], "currency": "CNY"}})
        if status >= 300 or not data.get("code_url"):
            raise ChannelError(f"微信下单失败: {data.get('code') or status}")
        return {"type": "qrcode", "code_url": data["code_url"]}

    # ---- 通知 ----
    def _notify_payload(self, headers, body: bytes) -> Dict[str, Any]:
        try:
            text = body.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise NotifyRejected("通知不是有效的 UTF-8") from None
        if not self._verify_headers(headers, text, check_time=False):
            raise NotifyRejected("微信支付通知验签失败")
        try:
            env = json.loads(text)
        except ValueError:
            raise NotifyRejected("通知不是 JSON") from None
        return {"id": env.get("id", ""), "event_type": env.get("event_type", ""),
                "data": decrypt_resource(self._apiv3, env.get("resource") or {})}

    def parse_notify(self, headers, body: bytes) -> Notice:
        n = self._notify_payload(headers, body)
        d = n["data"]
        amount = d.get("amount") or {}
        return Notice(order_no=d.get("out_trade_no", ""), paid=d.get("trade_state") == "SUCCESS",
                      amount_cents=amount.get("total"), channel_trade_no=d.get("transaction_id"),
                      merchant_ok=d.get("mchid") == self.mchid and d.get("appid") == self.appid, event_key=n["id"],
                      currency_ok=amount.get("currency", "CNY") == "CNY")

    def parse_refund_notify(self, headers, body: bytes) -> Notice:
        n = self._notify_payload(headers, body)
        d = n["data"]
        return Notice(order_no=d.get("out_trade_no", ""), paid=False, kind="refund", refund_no=d.get("out_refund_no"),
                      refund_status=d.get("refund_status"), merchant_ok=d.get("mchid") == self.mchid,
                      event_key=n["id"], channel_trade_no=d.get("transaction_id"),
                      amount_cents=(d.get("amount") or {}).get("refund"))

    # ---- 查单、关单、退款 ----
    def query(self, order) -> Optional[Notice]:
        status, d = self._request("GET", f"/v3/pay/transactions/out-trade-no/{order['order_no']}?mchid={self.mchid}")
        if status == 404:
            return None
        if status >= 300:
            raise ChannelError(f"微信查单失败: {d.get('code') or status}")
        return Notice(order_no=order["order_no"], paid=d.get("trade_state") == "SUCCESS",
                      amount_cents=(d.get("amount") or {}).get("total"), channel_trade_no=d.get("transaction_id"),
                      merchant_ok=d.get("mchid") == self.mchid and d.get("appid") == self.appid, event_key="query")

    def close(self, order) -> None:
        status, d = self._request("POST", f"/v3/pay/transactions/out-trade-no/{order['order_no']}/close",
                                  {"mchid": self.mchid})
        # 已关闭（ORDER_CLOSED）、不存在都视为关单成功；成功应答是 204（官方「关闭订单_Native支付」）
        if status >= 300 and d.get("code") not in ("ORDER_NOT_EXIST", "ORDER_CLOSED"):
            raise ChannelError(f"微信关单失败: {d.get('code') or status}")

    @staticmethod
    def _refund_result(d: Dict[str, Any]) -> RefundResult:
        st = d.get("status")
        if st == "SUCCESS":
            return RefundResult("success", channel_refund_no=d.get("refund_id"))
        if st == "PROCESSING":
            return RefundResult("pending", channel_refund_no=d.get("refund_id"))
        return RefundResult("failed", channel_refund_no=d.get("refund_id"), reason=f"退款状态 {st}")

    # 这些应答不代表渠道没受理：按处理中记，之后用同一个退款单号查询或重新提交（微信对同一 out_refund_no 幂等）
    RETRYABLE = {"SYSTEM_ERROR", "FREQUENCY_LIMITED", "RESOURCE_ALREADY_EXISTS"}

    def refund(self, order, refund) -> RefundResult:
        payload = {"out_trade_no": order["order_no"], "out_refund_no": refund["refund_no"],
                   "notify_url": self.refund_notify_url,
                   "amount": {"refund": refund["amount_cents"], "total": order["paid_cents"], "currency": "CNY"}}
        if refund.get("reason"):
            payload["reason"] = refund["reason"][:80]
        try:
            status, d = self._request("POST", "/v3/refund/domestic/refunds", payload)
        except ChannelError as e:
            return RefundResult("pending", reason=str(e))
        if status >= 500 or status == 429 or d.get("code") in self.RETRYABLE:
            return RefundResult("pending", reason=f"{d.get('code') or status}")
        if status >= 300:
            return RefundResult("failed", reason=f"{d.get('code') or status}: {d.get('message') or ''}")
        return self._refund_result(d)

    def query_refund(self, order, refund) -> RefundResult:
        status, d = self._request("GET", f"/v3/refund/domestic/refunds/{refund['refund_no']}")
        if status == 404:
            return RefundResult("not_found")
        if status >= 300:
            raise ChannelError(f"微信退款查询失败: {d.get('code') or status}")
        return self._refund_result(d)
