"""在线购买接口（design §8）。付费开关关闭时用户侧接口全部 403；渠道已配置时通知接口照常处理；后台订单接口始终可用。"""
from __future__ import annotations

import html
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel

from ..access.gate import Gate
from ..access.service import AccessError
from .orders import OrderService


class OrderIn(BaseModel):
    plan_id: int
    channel: str
    scene: str
    confirm_upgrade: bool = False          # 升级下单：用户已勾选「原等级剩余时长结束、已付部分折抵本单」（ZS-143）
    voucher_id: Optional[int] = None        # 用哪张代金券（ZS-143 二期）；不传就不用


class RefundIn(BaseModel):
    amount_cents: int
    deduct_days: int = 0
    reason: str = ""
    request_key: Optional[str] = None      # 前端每次打开退款对话框生成一个，防止重复提交退两次
    source_cents: int = 0                   # 升级订单：超出实付上限的部分从来源订单原路退回（ZS-143 保底）


class ResolveIn(BaseModel):
    action: str                           # retry | mark_failed
    note: str = ""


class VoucherIn(BaseModel):
    name: str
    face_cents: int
    min_cents: int = 0
    roles: str = ""
    min_days: int = 0
    valid_days: Optional[int] = None
    valid_until: Optional[float] = None
    issue_until: Optional[float] = None
    per_user: int = 1
    total: Optional[int] = None
    status: str = "active"
    auto_register: bool = False
    note: str = ""


class IssueIn(BaseModel):
    usernames: list[str]


class CodesIn(BaseModel):
    count: int = 1
    max_uses: int = 1
    expires_at: Optional[float] = None


class RedeemCodeIn(BaseModel):
    code: str


class ConfirmIn(BaseModel):
    confirm: str = ""


class InvoiceIn(BaseModel):
    invoiced: bool
    note: str = ""


def _err(e: AccessError) -> HTTPException:
    return HTTPException(e.status, e.detail, headers=e.headers or None)


def build_payment_router(orders: OrderService, gate: Gate, settings) -> APIRouter:
    r = APIRouter(prefix="/api/v1")

    def buyer(request: Request, signed: bool = True):
        p = gate.principal(request, require_signature=signed)
        if not orders.access.can_buy(p.username):
            raise HTTPException(403, "会员购买暂未开放")
        return p

    def admin(request: Request):
        p = gate.principal(request, require_signature=True)
        if p.client != "web" or not p.can("admin.console"):
            raise HTTPException(403, "无权访问")
        return p

    def limit(key: str, n: int, window: int):
        ok, wait = gate.limiter.hit(key, n, window)
        if not ok:
            raise HTTPException(429, "操作过于频繁，请稍后再试", headers={"Retry-After": str(wait)})

    def call(fn, *args, **kw):
        try:
            return fn(*args, **kw)
        except AccessError as e:
            raise _err(e)

    # ---------------- 用户侧 ----------------
    @r.get("/pay/channels")
    def pay_channels(request: Request):
        p = buyer(request, signed=False)
        if p.client == "mp":
            return {"items": {}, "detail": "请到网页端购买"}
        return {"items": orders.available()}

    @r.post("/orders")
    def order_create(body: OrderIn, request: Request):
        p = buyer(request)
        limit(f"order-create:{p.user_id}", 10, 60)        # 每次下单都可能外呼渠道：按用户限流（审查 13）
        return call(orders.create, p.user_id, p.client, body.plan_id, body.channel, body.scene,
                    tester=orders.access.is_pay_tester(p.username), formal=settings.payment_enabled,
                    confirm_upgrade=body.confirm_upgrade, voucher_id=body.voucher_id)

    @r.get("/orders/quote")
    def order_quote(plan_id: int, request: Request, voucher_id: Optional[int] = None):
        """下单前报价：标价、升级折抵（来源订单与天数）、可用的代金券、应付。"""
        p = buyer(request)
        limit(f"order-quote:{p.user_id}", 30, 60)
        return call(orders.quote, p.user_id, plan_id, tester=orders.access.is_pay_tester(p.username),
                    formal=settings.payment_enabled, voucher_id=voucher_id)

    # ---------------- 代金券（用户侧）：付费开关关着时也能看、能兑换（开通当天之前就可能发券）----------------
    @r.get("/vouchers")
    def my_vouchers(request: Request):
        p = gate.principal(request, require_signature=True)
        return {"items": orders.vouchers.mine(p.user_id)}

    @r.post("/vouchers/redeem")
    def voucher_redeem(body: RedeemCodeIn, request: Request):
        p = gate.principal(request, require_signature=True)
        from ..access.gate import client_ip
        return call(orders.vouchers.redeem_code, p.user_id, body.code, client_ip(request))

    @r.get("/orders")
    def order_list(request: Request):
        p = buyer(request)
        return {"items": orders.list_mine(p.user_id)}

    @r.get("/orders/{order_no}")
    def order_get(order_no: str, request: Request):
        p = buyer(request)
        return call(orders.get_mine, p.user_id, order_no)

    @r.post("/orders/{order_no}/cancel")
    def order_cancel(order_no: str, request: Request):
        p = buyer(request)
        limit(f"order-cancel:{p.user_id}", 10, 60)
        return call(orders.cancel, p.user_id, order_no)

    @r.get("/account/paid-orders")
    def paid_orders(request: Request):
        """注销确认页用（与付费开关无关）：已支付且未退完的订单数。"""
        p = gate.principal(request, require_signature=True)
        return {"count": orders.pending_paid_orders(p.user_id)}

    # ---------------- 渠道通知（不鉴权，靠渠道签名）----------------
    @r.post("/pay/notify/wechat-refund")
    async def notify_wechat_refund(request: Request):
        status, ctype, body = orders.handle_notify("wechat", request.headers, await request.body(), refund=True)
        return Response(content=body, status_code=status, media_type=ctype)

    @r.post("/pay/notify/{channel}")
    async def notify(channel: str, request: Request):
        status, ctype, body = orders.handle_notify(channel, request.headers, await request.body())
        return Response(content=body, status_code=status, media_type=ctype)

    # ---------------- 模拟支付页（只在启用 mock 渠道时挂载）----------------
    if "mock" in orders.channels:
        mock = orders.channels["mock"]

        @r.get("/pay/mock/{order_no}", response_class=HTMLResponse)
        def mock_page(order_no: str):
            o = orders._order(order_no)
            if not o:
                raise HTTPException(404, "订单不存在")
            no = html.escape(order_no)
            return (f"<!doctype html><meta charset=utf-8><title>模拟支付</title><body style='font:15px system-ui;padding:40px'>"
                    f"<h1>模拟支付（仅开发环境）</h1><p>订单 {no} · {html.escape(o['plan_name'])} · ¥{o['amount_cents'] / 100:.2f}</p>"
                    f"<form method=post action='/api/v1/pay/mock/{no}/pay?mode=ok'><button>模拟支付成功</button></form><br>"
                    f"<form method=post action='/api/v1/pay/mock/{no}/pay?mode=mismatch'><button>模拟金额不符（付 0.01）</button></form>")

        @r.post("/pay/mock/{order_no}/pay")
        def mock_pay(order_no: str, mode: str = "ok"):
            o = orders._order(order_no)
            if not o:
                raise HTTPException(404, "订单不存在")
            try:
                headers, body = mock.make_notify(order_no, o["amount_cents"] if mode == "ok" else 1)
            except ValueError as e:
                raise HTTPException(409, str(e))
            orders.handle_notify("mock", headers, body)
            return RedirectResponse(f"/pay/result?order={order_no}", status_code=303)

    # ---------------- 后台 ----------------
    @r.get("/admin/orders")
    def admin_orders(request: Request, status: Optional[str] = None, username: Optional[str] = None,
                     held: bool = False, invoiced: Optional[bool] = None, test: Optional[bool] = None):
        admin(request)
        return {"items": orders.admin_list(status=status or None, username=username or None, held=held, invoiced=invoiced,
                                           test=test)}

    @r.get("/admin/orders/{order_no}")
    def admin_order(order_no: str, request: Request):
        admin(request)
        return call(orders.admin_detail, order_no)

    @r.post("/admin/orders/{order_no}/sync")
    def admin_sync(order_no: str, request: Request):
        admin(request)
        call(orders.sync, order_no)
        return call(orders.admin_detail, order_no)

    @r.post("/admin/orders/{order_no}/refund")
    def admin_refund(order_no: str, body: RefundIn, request: Request):
        p = admin(request)
        return call(orders.refund, order_no, body.amount_cents, body.deduct_days, body.reason, p.username,
                    request_key=body.request_key, source_cents=body.source_cents)

    @r.post("/admin/refunds/{refund_no}/resolve")
    def admin_refund_resolve(refund_no: str, body: ResolveIn, request: Request):
        p = admin(request)
        return call(orders.resolve_refund, refund_no, body.action, p.username, body.note)

    # ---------------- 代金券与结束试用（后台）----------------
    @r.get("/admin/vouchers")
    def admin_vouchers(request: Request):
        admin(request)
        return {"items": orders.vouchers.list_types()}

    @r.post("/admin/vouchers")
    def admin_voucher_create(body: VoucherIn, request: Request):
        p = admin(request)
        vid = call(orders.vouchers.save, None, body.model_dump(), p.username)
        return {"id": vid, "warning": orders.vouchers.auto_warning(vid)}

    @r.put("/admin/vouchers/{voucher_id}")
    def admin_voucher_update(voucher_id: int, body: VoucherIn, request: Request):
        p = admin(request)
        vid = call(orders.vouchers.save, voucher_id, body.model_dump(), p.username)
        return {"id": vid, "warning": orders.vouchers.auto_warning(vid)}

    @r.post("/admin/vouchers/{voucher_id}/issue")
    def admin_voucher_issue(voucher_id: int, body: IssueIn, request: Request):
        p = admin(request)
        return call(orders.vouchers.issue_to, voucher_id, body.usernames, p.username)

    @r.post("/admin/vouchers/{voucher_id}/issue-all")
    def admin_voucher_issue_all(voucher_id: int, body: ConfirmIn, request: Request):
        p = admin(request)
        if body.confirm != "发给全部":
            raise HTTPException(422, "请输入「发给全部」确认")
        return call(orders.vouchers.issue_all, voucher_id, p.username)

    @r.post("/admin/vouchers/{voucher_id}/codes")
    def admin_voucher_codes(voucher_id: int, body: CodesIn, request: Request):
        p = admin(request)
        return {"codes": call(orders.vouchers.create_codes, voucher_id, body.count, body.max_uses, body.expires_at, p.username)}

    @r.post("/admin/vouchers/{voucher_id}/void-unused")
    def admin_voucher_void(voucher_id: int, body: ConfirmIn, request: Request):
        p = admin(request)
        if body.confirm != "作废":
            raise HTTPException(422, "请输入「作废」确认")
        return {"voided": call(orders.vouchers.void_unused, voucher_id, p.username)}

    @r.get("/admin/trial")
    def admin_trial(request: Request):
        admin(request)
        return orders.access.trial_status()

    @r.post("/admin/trial/end")
    def admin_trial_end(body: ConfirmIn, request: Request):
        p = admin(request)
        if body.confirm != "结束试用":
            raise HTTPException(422, "请输入「结束试用」确认")
        return call(orders.access.end_trial, p.username)

    @r.get("/admin/payment-anomalies")
    def admin_anomalies(request: Request):
        admin(request)
        return {"items": orders.anomalies()}

    @r.post("/admin/orders/{order_no}/fulfill")
    def admin_fulfill(order_no: str, request: Request):
        p = admin(request)
        return call(orders.fulfill, order_no, p.username)

    @r.post("/admin/orders/{order_no}/close-held-zero")
    def admin_close_held_zero(order_no: str, body: ConfirmIn, request: Request):
        p = admin(request)
        if body.confirm != "关闭":
            raise HTTPException(422, "请输入「关闭」确认")
        return call(orders.close_held_zero, order_no, p.username)

    @r.post("/admin/orders/{order_no}/invoice")
    def admin_invoice(order_no: str, body: InvoiceIn, request: Request):
        p = admin(request)
        return call(orders.set_invoice, order_no, body.invoiced, body.note, p.username)

    return r


def build_channels(settings) -> dict:
    """按配置构建渠道；密钥只从文件读取。"""
    from pathlib import Path
    out = {}
    for name in settings.pay_channels:
        if name == "mock":
            from .channels.mock import MockChannel
            out[name] = MockChannel(settings.pay_public_base)
        elif name == "alipay":
            from .channels.alipay import AlipayChannel
            out[name] = AlipayChannel(app_id=settings.alipay_app_id, seller_id=settings.alipay_seller_id,
                                      private_key_pem=Path(settings.alipay_private_key_file).read_bytes(),
                                      alipay_public_key_pem=Path(settings.alipay_public_key_file).read_bytes(),
                                      public_base=settings.pay_public_base, gateway=settings.alipay_gateway)
        elif name == "wechat":
            from .channels.wechat import WechatPayChannel
            out[name] = WechatPayChannel(mchid=settings.wxpay_mchid, appid=settings.wxpay_appid,
                                         cert_serial=settings.wxpay_cert_serial,
                                         private_key_pem=Path(settings.wxpay_private_key_file).read_bytes(),
                                         apiv3_key=Path(settings.wxpay_apiv3_key_file).read_bytes().strip(),
                                         public_key_id=settings.wxpay_public_key_id,
                                         public_key_pem=Path(settings.wxpay_public_key_file).read_bytes(),
                                         public_base=settings.pay_public_base)
    return out
