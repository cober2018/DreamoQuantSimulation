"""FastAPI 组合根：`uvicorn insight_api.main:app --host 127.0.0.1 --port 8090`。"""

from __future__ import annotations

import asyncio
import hmac
import re
import logging
from contextlib import asynccontextmanager
from typing import Literal, Optional

import os
import secrets as _secrets
import json
import time
from collections import OrderedDict
from dataclasses import replace

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response

from .access.gate import Gate, client_ip
from .access.routes import build_router
from .access.service import AccessService, Principal
from .access.store import Store
from .mcp import McpPages, build_mcp_router
from .ops_alert import FeishuAlert

from . import modules, mp_pages, public_modules
from .config import ConfigError, load_settings
from .content_scope import CONTENT_SCOPE, DISCLAIMER, ContentGuardViolation, validate_registry
from .indicator_catalog import PAGES
from .upstream import VISIBLE_CUTOFF, Upstream, UpstreamError
from .access.policy import UpstreamScope, trim
from .tier_routing import (MP_ACCOUNT, PolicyService, RequestContext, RouteLog, RouteRejected, TierRouter, end_user_ref,
                           new_request_id, set_context)

logger = logging.getLogger("insight_api")

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
# ZS-141：公开价格接口每个 IP 每分钟上限、缓存秒数；数据导出每个账号 (每分钟, 滚动 24 小时) 上限
PRICING_PER_MIN = 60
PRICING_CACHE_SECONDS = 30
EXPORT_LIMITS = (10, 200)
# 小程序免登录公开接口（ZS-145）：按 public 等级裁剪、用小程序自己的账号取数（ZS-147）；每 IP、全站各有每分钟上限；整份响应缓存 5 分钟
PUBLIC_PER_IP_MIN = 60
PUBLIC_GLOBAL_PER_MIN = 1200
PUBLIC_CACHE_SECONDS = 300
PUBLIC_CACHE_MAX = 1000
# 开盘五分钟（history）不公开；参与度和补充数据小程序不用，ZS-147 起也不公开
PUBLIC_PAGES = ("overview", "industries", "themes", "calendar")
# 只给最新可见日（用户 12-02）：不接受 trade_date
_public_cache: "OrderedDict[str, tuple]" = OrderedDict()
IdxType = Literal["行业板块", "概念板块", "地域板块"]


def _build_mailer(settings):
    # SMTP 配置齐全就建（注册验证、绑定邮箱、找回密码共用）；INSIGHT_EMAIL_VERIFY 只决定注册是否必须验证邮箱
    if not (settings.smtp_host and settings.smtp_user and settings.smtp_password and settings.mail_from):
        return None
    from .access.mailer import SmtpMailer
    return SmtpMailer(settings.smtp_host, settings.smtp_port, settings.smtp_user, settings.smtp_password, settings.mail_from)


def create_app() -> FastAPI:
    settings = load_settings()
    validate_registry()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.upstream = Upstream(settings, router, RouteLog(store))
        sweeper = asyncio.create_task(_order_sweeper()) if orders else None
        yield
        if sweeper:
            sweeper.cancel()
        await app.state.upstream.close()

    docs = settings.env != "production"
    app = FastAPI(title="知数星耀量化平台 数据 API", version="0.2.0", lifespan=lifespan,
                  docs_url="/api/docs" if docs else None, openapi_url="/api/openapi.json" if docs else None,
                  redoc_url=None)

    # 日历等列表接口响应可达数百 KB，启用 gzip 传输压缩
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    # ---- 账号/权限 ----
    access = None
    if settings.auth_mode == "required":
        secrets_list = list(settings.jwt_secrets) or [_secrets.token_urlsafe(48)]
        if not settings.jwt_secrets:
            logger.warning("未配置 INSIGHT_JWT_SECRET，使用进程内随机密钥，重启后全部登录失效 (仅限开发)")
        os.makedirs(os.path.dirname(settings.db_path) or ".", exist_ok=True)
        access = AccessService(Store(settings.db_path), secrets_list, registration=settings.registration,
                               payment_enabled=settings.payment_enabled, trial_role=settings.trial_role,
                               trial_until=settings.trial_until, email_verify=settings.email_verify,
                               email_daily_cap=settings.email_daily_cap, pay_test_users=settings.pay_test_users,
                               mailer=_build_mailer(settings),
                               ops_alert=FeishuAlert(settings.ops_feishu_webhook_url, settings.ops_feishu_secret, settings.env))
        if settings.pay_test_users:
            # 只打数量，不打用户名
            logger.warning("INSIGHT_PAY_TEST_USERS 已设置（%d 个账号）：上线门槛测试模式，测试完请清空并重启", len(settings.pay_test_users))
        if settings.trial_role == "public":
            raise ConfigError("INSIGHT_TRIAL_ROLE 不能是 public（小程序公开等级）")
        if settings.trial_role and not access.store.q1("SELECT 1 FROM roles WHERE name=?", (settings.trial_role,)):
            raise ConfigError(f"INSIGHT_TRIAL_ROLE 不存在: {settings.trial_role}")
        if settings.bootstrap_admin_user and settings.bootstrap_admin_password:
            access.bootstrap_admin(settings.bootstrap_admin_user, settings.bootstrap_admin_password)
    gate = Gate(access, auth_off=settings.auth_mode == "off")
    app.state.gate = gate

    # ---- 等级路由 (D7) ----
    store = access.store if access else None
    if not settings.legacy_api_key and settings.data_mode == "live":
        logger.warning("未配置 INSIGHT_UPSTREAM_LEGACY_API_KEY，review-* 暂用 INSIGHT_UPSTREAM_API_KEY（切换前兼容）")
    router = TierRouter(store, dict(settings.account_keys), settings.legacy_api_key or settings.upstream_api_key,
                        require_keys=settings.data_mode == "live",
                        dev_fallback=store is None and settings.env != "production",
                        mp_key=settings.mp_upstream_api_key)
    # 后台给 public 勾指标时要查 miniprogram 账号的上游授权，所以这里带上它的 Key（只用于查授权范围）
    scope = UpstreamScope(settings, {**dict(settings.account_keys), MP_ACCOUNT: settings.mp_upstream_api_key})

    def _policy_activated():
        # 角色策略生效：权限缓存按 role_version 失效
        store.bump_role_version()

    policies = PolicyService(store, router, settings.policy_require_second_approver, scope=scope,
                             on_activate=_policy_activated) if store else None
    if access:
        access.policy_roles = lambda: router.active_roles
    if access:
        app.include_router(build_router(access, gate, settings, policies, scope))
        # MB-001：会员总览的只读导出接口（只从 Tailscale 入口进；没配令牌时 503）
        from .memberhub_export import install as install_memberhub_export
        install_memberhub_export(app, access, settings)
    # ---- 在线购买（ZS-140 第二部分）：付费开关只管用户侧；渠道配置在就处理通知 ----
    orders = None
    if access:
        from .payments.orders import OrderService
        from .payments.routes import build_channels, build_payment_router
        orders = OrderService(access, build_channels(settings))
        orders.vouchers.email_keep_days = settings.voucher_email_keep_days
        app.include_router(build_payment_router(orders, gate, settings))

    async def _order_sweeper():
        # 单进程（见 systemd 说明），每 60 秒：超时关单（先查单）、同步处理中的退款
        while True:
            await asyncio.sleep(60)
            try:
                await asyncio.to_thread(orders.sweep)
            except Exception:
                logger.exception("order sweep failed")

    if not access:
        @app.get("/api/v1/auth/me")
        async def _dev_me():
            return {"role": "dev", "permissions": ["*"], "history_days": 250, "username": "anonymous-dev"}

    @app.middleware("http")
    async def access_token(request: Request, call_next):
        path = request.url.path
        if settings.access_token and path.startswith("/api/v1/") and path != "/api/v1/health":
            supplied = request.headers.get("authorization", "")
            if not hmac.compare_digest(supplied, f"Bearer {settings.access_token}"):
                return JSONResponse(status_code=401, content={"detail": "未授权"})
        return await call_next(request)

    @app.exception_handler(UpstreamError)
    async def upstream_error(_: Request, exc: UpstreamError):
        logger.warning("upstream_error %s", exc)
        return JSONResponse(status_code=502, content={
            "status": "upstream_error", "data": {}, "detail": "数据服务暂不可用",
            "data_mode": settings.data_mode, "disclaimer": DISCLAIMER,
        })

    @app.exception_handler(RouteRejected)
    async def route_rejected(_: Request, exc: RouteRejected):
        logger.warning("route_rejected %s", exc)
        return JSONResponse(status_code=403, content={"detail": "当前账号等级暂无数据权限", "disclaimer": DISCLAIMER})

    @app.exception_handler(ContentGuardViolation)
    async def guard_violation(_: Request, exc: ContentGuardViolation):
        # 守卫命中说明投影有缺陷：失败关闭，只记录日志，不回显任何数据
        logger.error("content_guard_violation %s", exc)
        return JSONResponse(status_code=500, content={"status": "content_guard_violation", "data": {},
                                                      "disclaimer": DISCLAIMER})

    def src(page: str, p=None):
        """按页切换 (D4)：同一页全部模块走同一条链路。小程序公开接口（ZS-147）单独走 mp_pages：只要小程序显示的字段。"""
        if p is not None and p.client == "public":
            return mp_pages
        return public_modules if page in settings.public_pages else modules

    def up(request: Request) -> Upstream:
        return request.app.state.upstream

    TradeDate = Query(None, pattern=DATE_PATTERN, description="交易日 YYYY-MM-DD，缺省为最新")

    @app.get("/api/v1/health")
    async def health():
        version = router.active_version()
        return {"status": "ok", "data_mode": settings.data_mode,
                "route_rule": {"active_version": version, "ok": version is not None}}

    @app.get("/api/v1/meta/trial")
    async def trial():
        # 介绍页、价格页未登录可读；只给截止时间和试用等级的显示名（价格页公测条用，ZS-163），不含其他配置
        active = bool(access and access.trial_active())
        return {"until": access.trial_until if active else None,
                "role_label": access.role_label(access.trial_role) if active else None,
                "email_verify": bool(access and access.email_verify)}

    @app.get("/api/v1/meta/site")
    async def site_meta():
        # 页脚未登录可读：公安备案号（没填时为 null，页面不显示）
        rec = settings.psb_record
        code = re.search(r"\d{6,}", rec).group(0) if rec else None
        return {"psb_record": rec or None, "psb_code": code, "service_wechat": settings.service_wechat or None}

    # 公开价格页（ZS-141）：免登录只读；按 IP 限流，短缓存。付费开关只决定页面按钮，不影响这里列出的内容
    pricing_cache: dict = {"at": 0.0, "body": None}

    @app.get("/api/v1/meta/pricing")
    async def pricing(request: Request):
        ok, wait = gate.limiter.hit(f"pricing:{client_ip(request)}", PRICING_PER_MIN, 60)
        if not ok:
            raise HTTPException(429, "请求过于频繁", headers={"Retry-After": str(wait)})
        now = time.monotonic()
        if pricing_cache["body"] is None or now - pricing_cache["at"] > PRICING_CACHE_SECONDS:
            body = access.public_pricing() if access else {"plans": [], "tiers": []}
            for t in body["tiers"]:
                t["mcp"] = t["mcp"] and settings.mcp_enabled      # MCP 总开关关着时不算已有权益
            body["payment_enabled"] = settings.payment_enabled
            body["service_wechat"] = settings.service_wechat or None
            pricing_cache.update(at=now, body=body)
        return pricing_cache["body"]

    @app.get("/api/v1/meta/visible-date")
    async def visible_date(request: Request):
        # 日期选择器能选到的最晚一天（上海时间 21:30 前为昨天）；时刻也从这里给，前端不另写
        return {"max_date": up(request).date_cap(), "cutoff": VISIBLE_CUTOFF.strftime("%H:%M")}

    @app.get("/api/v1/meta/content-scope")
    async def content_scope():
        return {"items": CONTENT_SCOPE, "disclaimer": DISCLAIMER}

    def bind(p, trade_date: Optional[str] = None):
        """取数前的共同一步（网页与 MCP 共用）：历史范围校验 + 路由上下文。"""
        gate.check_trade_date(p, trade_date)
        app.state.upstream.follow_latest(trade_date)
        set_context(RequestContext(request_id=new_request_id(), user_id=p.user_id,
                                   end_user_ref=end_user_ref(store, p.user_id), role=p.role, client=p.client))
        return p

    def entitled(request: Request, perm: str, trade_date: Optional[str] = None):
        return bind(gate.require(request, perm), trade_date)

    def out_for(page: str, out, p):
        """D9：按角色 × 看板 × 指标统一裁剪（唯一入口），再打溯源标记。"""
        return gate.stamp(trim(page, out, p.extra.get("indicators")), p)

    def series_ok(p) -> bool:
        ind = p.extra.get("indicators")
        return p.can("data.detail") if ind is None else any(i.startswith("industries.series.") for i in ind)

    def members_ok(p) -> bool:
        """成分股统计（CNT-039）：独立权限点 data.members，只在网页端提供；小程序和 MCP 不带出。"""
        if p.client != "web":
            return False
        ind = p.extra.get("indicators")
        return p.can("data.members") if ind is None else "industries.members.list" in ind

    # ---- 各页取数 + 裁剪：网页路由与 MCP 工具都只调这里，口径不分叉 ----
    async def load_overview(u: Upstream, p, trade_date=None):
        return out_for("overview", await src("overview", p).overview(u, trade_date), p)

    async def load_participation(u: Upstream, p, trade_date=None):
        return out_for("participation", await src("participation").participation(u, trade_date), p)

    async def load_industries(u: Upstream, p, trade_date=None, idx_type="行业板块"):
        return out_for("industries", await src("industries", p).industries(u, trade_date, idx_type), p)

    async def load_industry_series(u: Upstream, p, sector_code, end_date=None, days=5, idx_type=None):
        if not series_ok(p):
            raise HTTPException(403, "板块序列属于下钻明细，需要更高等级")
        out = await src("industries").industry_series(u, sector_code, end_date, min(days, p.history_days), idx_type)
        return gate.stamp(trim("industries", out, p.extra.get("indicators"), only_module="series"), p)

    async def load_industry_members(u: Upstream, p, sector_code, trade_date=None, idx_type="行业板块",
                                    sort_by="stock_code", sort_order="asc", limit=50, offset=0):
        if not members_ok(p):
            raise HTTPException(403, "成分股统计需要更高等级")
        if sort_by not in public_modules.MEMBER_SORT_FIELDS:
            raise HTTPException(422, "不支持按这一列排序")
        out = await public_modules.industry_members(u, sector_code, trade_date, idx_type, sort_by, sort_order, limit, offset)
        return gate.stamp(out, p)

    async def load_themes(u: Upstream, p, trade_date=None):
        out = await src("themes", p).themes(u, trade_date)
        data = out.get("data") or {}
        if p.client != "web":
            # 涨跌停个股名单（CNT-038）只在网页端提供：小程序、MCP 的返回里去掉名单，家数照常
            for t in data.get("board_tiers") or []:
                t.pop("stocks", None)
            data.pop("limit_down_tiers", None)
            data.pop("stock_list_scope", None)
        ind = p.extra.get("indicators")
        if (not p.can("data.detail")) if ind is None else ("themes.seal_time.seal_time_buckets" not in ind):
            for t in data.get("themes", []):
                t.pop("seal_time_buckets", None)
            data.pop("seal_time_buckets", None)
            data["detail_locked"] = True
        if data.get("history"):
            data["history"] = data["history"][-p.history_days:]
        return out_for("themes", out, p)

    async def load_history(u: Upstream, p, trade_date=None, idx_type="行业板块", period="1d"):
        return out_for("history", await src("history").history(u, trade_date, idx_type, period), p)

    async def load_calendar(u: Upstream, p, trade_date=None, days=14):
        # 小程序日历（ZS-148）按中台的事件类别显示，不再按标题关键词过滤；网页日历不变
        return out_for("calendar", await src("calendar", p).calendar(u, trade_date, days), p)

    @app.get("/api/v1/overview")
    async def overview(request: Request, trade_date: Optional[str] = TradeDate):
        p = entitled(request, "page.overview", trade_date)
        return await load_overview(up(request), p, trade_date)

    @app.get("/api/v1/participation")
    async def participation(request: Request, trade_date: Optional[str] = TradeDate):
        p = entitled(request, "page.participation", trade_date)
        return await load_participation(up(request), p, trade_date)

    @app.get("/api/v1/industries")
    async def industries(request: Request, trade_date: Optional[str] = TradeDate, idx_type: IdxType = "行业板块"):
        p = entitled(request, "page.industries", trade_date)
        return await load_industries(up(request), p, trade_date, idx_type)

    @app.get("/api/v1/industries/{sector_code}/series")
    async def industry_series(
        request: Request,
        sector_code: str = Path(..., pattern=r"^[A-Za-z0-9._-]{1,32}$"),
        end_date: Optional[str] = Query(None, pattern=DATE_PATTERN),
        days: int = Query(5, ge=2, le=20),
        # 中台 12-07 起 series 按 idx_type 区分代码空间：概念板块的代码不带类型查出来是 0 行。不填时由中台按默认「行业板块」解析
        idx_type: Optional[IdxType] = Query(None),
    ):
        p = entitled(request, "page.industries", end_date)
        return await load_industry_series(up(request), p, sector_code, end_date, days, idx_type)

    @app.get("/api/v1/industries/{sector_code}/members")
    async def industry_members(
        request: Request,
        sector_code: str = Path(..., pattern=r"^[A-Za-z0-9._-]{1,32}$"),
        trade_date: Optional[str] = TradeDate,
        idx_type: IdxType = "行业板块",
        sort_by: str = Query("stock_code", pattern=r"^[a-z0-9_]{1,40}$"),
        sort_order: Literal["asc", "desc"] = "asc",
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0, le=5000),
    ):
        p = entitled(request, "page.industries", trade_date)
        return await load_industry_members(up(request), p, sector_code, trade_date, idx_type, sort_by, sort_order, limit, offset)

    @app.get("/api/v1/themes")
    async def themes(request: Request, trade_date: Optional[str] = TradeDate):
        p = entitled(request, "page.themes", trade_date)
        return await load_themes(up(request), p, trade_date)

    @app.get("/api/v1/history")
    async def history(
        request: Request,
        trade_date: Optional[str] = TradeDate,
        idx_type: IdxType = "行业板块",
        period: Literal["1d", "5d", "20d"] = "1d",
    ):
        p = entitled(request, "page.history", trade_date)
        return await load_history(up(request), p, trade_date, idx_type, period)

    @app.get("/api/v1/supplement/{name}")
    async def supplement(request: Request, name: str = Path(..., pattern=r"^[a-z0-9_]{1,40}$"),
                         trade_date: Optional[str] = TradeDate):
        from . import supplement as sup
        if name not in sup.SUPPLEMENT:
            raise HTTPException(404, "没有这个补充数据")
        spec = sup.SUPPLEMENT[name]
        p = entitled(request, spec["perm"], trade_date)
        got = await sup.load(up(request), name, trade_date)
        out = {"status": "ok" if got["rows"] is not None else "upstream_error", "name": name,
               "trade_date": trade_date, "reason": got["reason"], "rows": sup.strip_fields(name, got["rows"] or [], p.can)}
        return gate.stamp(out, p)

    async def dataset_out(u: Upstream, ds, p):
        """mp_datasets 里的一个数据集：按表里的服务、视图、字段取数并改名（公开接口和登录后的 /markets 共用）。"""
        from .mp_datasets import normalize
        try:
            got = []
            for part in ds.parts:
                base = {"view": part.view, "fields": ",".join(part.fields), **part.params}
                reqs = [{**base, part.each[0]: v} for v in part.each[1]] if part.each else [base]
                res = await asyncio.gather(*[u.fetch(part.service, q, visible_cap=ds.a_share) for q in reqs])
                got.append([r for x in res for r in x.rows])
        except (UpstreamError, RouteRejected):
            return {"status": "upstream_error", "dataset": ds.key, "rows": []}     # 公开接口不进缓存
        rows = normalize(ds, got)
        return gate.stamp({"status": "ok" if rows else "empty", "dataset": ds.key, "rows": rows}, p)

    @app.get("/api/v1/markets/{dataset}")
    async def markets(request: Request, dataset: str = Path(..., pattern=r"^[a-z_]{1,30}$")):
        """ZS-173 R11：登录后的外围和宏观（VIP 起），走用户等级的账号；只给最新，不接受日期参数。"""
        from .mp_datasets import LOGIN_DATASETS, MARKETS_PERM
        ds = LOGIN_DATASETS.get(dataset)
        if ds is None:
            raise HTTPException(404, "没有这个数据")
        if request.query_params:
            raise HTTPException(400, "这个接口只提供最新数据，不接受参数")
        p = entitled(request, MARKETS_PERM)
        return await dataset_out(up(request), ds, p)

    @app.get("/api/v1/calendar")
    async def calendar(
        request: Request,
        trade_date: Optional[str] = TradeDate,
        days: int = Query(14, ge=1, le=60, description="自数据日起的前瞻事件天数窗口"),
    ):
        p = entitled(request, "page.calendar", trade_date)
        return await load_calendar(up(request), p, trade_date, days)

    # ---- 小程序免登录公开接口（ZS-145）：public 等级 = 后台给它勾的指标；没单独配置时照免费档。
    # 裁剪走上面同一组 load_*（同一个 trim）；取数走 mp_pages，用 miniprogram 账号、只要小程序显示的字段（ZS-147）。
    # 下钻、导出、MCP 都没有公开入口；21:30 规则照旧（同一个 date_cap）
    if access:
        def public_principal() -> Principal:
            # 历史天数固定为 1：策略里配多少都只给最新可见日
            perms = {**access.role_permissions("public"), "data.history_days": 1}
            return Principal(user_id=0, username="public", role="public", perms=perms,
                             client="public", session="", sign_key="",
                             extra={"indicators": access.role_indicators("public")})

        def public_gate(request: Request, perm: Optional[str]):
            # ZS-147：小程序账号没配置就整体不可用，不借用任何等级账号
            if not router.mp_key:
                raise HTTPException(503, "小程序数据暂未开通")
            if "trade_date" in request.query_params:
                raise HTTPException(400, "公开接口只提供最新数据，不接受日期参数")
            ip = client_ip(request)
            ok, wait = gate.limiter.hit(f"pub:{ip}", PUBLIC_PER_IP_MIN, 60)
            if ok:
                ok, wait = gate.limiter.hit("pub:all", PUBLIC_GLOBAL_PER_MIN, 60)
                if not ok:
                    gate.limiter.undo(f"pub:{ip}")
            if not ok:
                raise HTTPException(429, "请求过于频繁，请稍后再试", headers={"Retry-After": str(wait)})
            p = public_principal()
            if perm and not p.can(perm):
                raise HTTPException(403, "这部分数据暂未开放")
            return bind(p, None)

        async def public_cached(request: Request, parts, produce):
            # 键里有可见日、权限版本、路由规则版本：跨过 21:30 或后台改了勾选，都是新键
            key = json.dumps([MP_ACCOUNT, parts, request.app.state.upstream.date_cap(), access.store.role_version(),
                              router.active_version()], ensure_ascii=False, sort_keys=True)
            now = time.monotonic()
            hit = _public_cache.get(key)
            headers = {"Cache-Control": "public, max-age=60"}
            if hit and now < hit[0]:
                _public_cache.move_to_end(key)
                return JSONResponse(hit[1], headers=headers)
            out = jsonable_encoder(await produce())
            if isinstance(out, dict) and out.get("status") != "upstream_error":
                _public_cache[key] = (now + PUBLIC_CACHE_SECONDS, out)
                while len(_public_cache) > PUBLIC_CACHE_MAX:
                    _public_cache.popitem(last=False)
            return JSONResponse(out, headers=headers)

        @app.get("/api/v1/public/mp/{dataset}")
        async def public_mp(request: Request, dataset: str = Path(..., pattern=r"^[a-z_]{1,30}$")):
            """小程序二期数据集（ZS-146）：服务名、字段、单位、是否按 21:30 都只看 mp_datasets 表。不接受任何参数。"""
            from .mp_datasets import DATASETS
            ds = DATASETS.get(dataset)
            if ds is None:
                raise HTTPException(404, "没有这个公开数据")
            if request.query_params:
                raise HTTPException(400, "公开接口只提供最新数据，不接受参数")
            p = public_gate(request, None)          # 限流和一期共用；二期数据集不按看板勾选，白名单在表里

            async def produce():
                return await dataset_out(up(request), ds, p)
            return await public_cached(request, ["mp", dataset], produce)

        @app.get("/daily/{day}")
        async def daily_page(request: Request, day: str = Path(..., pattern=DATE_PATTERN)):
            """每日盘后快照（12-09）：不用登录的纯 HTML，nginx 只把 /daily/日期 转到这里。取数、限流和小程序公开接口
            同一套（miniprogram 账号）；只开近约 60 个交易日，范围由 daily.in_window 管，不走 data.history_days。"""
            from . import daily
            if request.query_params:
                raise HTTPException(400, "这个页面不接受参数")
            public_gate(request, None)
            u = up(request)
            u.follow_latest(day)        # 按所选日期取，当天没数据就是没有，不往前找
            status, body = await daily.render(u, day)
            return Response(body, status_code=status, media_type="text/html; charset=utf-8",
                            headers={"Cache-Control": "public, max-age=300", "X-Robots-Tag": "noindex"})

        @app.get("/api/v1/public/{page}")
        async def public_page(request: Request, page: str = Path(..., pattern=r"^[a-z]{1,20}$"),
                              idx_type: IdxType = "行业板块", days: int = Query(14, ge=1, le=60)):
            if page not in PUBLIC_PAGES:
                raise HTTPException(404, "没有这个公开数据")
            p = public_gate(request, f"page.{page}")
            u = up(request)
            trade_date = None

            async def produce():
                if page == "overview":
                    return await load_overview(u, p, trade_date)
                if page == "industries":
                    return await load_industries(u, p, trade_date, idx_type)
                if page == "themes":
                    return await load_themes(u, p, trade_date)
                return await load_calendar(u, p, trade_date, days)
            parts = [page, idx_type if page == "industries" else None, days if page == "calendar" else None]
            return await public_cached(request, parts, produce)

    # ---- 数据导出 CSV（ZS-141）：权限点 data.export（默认 svip、admin）；只在签名网页会话里用。
    # 取数走上面同一组 load_* 和 bind()，裁剪与网页一致；涨跌停个股名单（CNT-038）不导出，按非网页端处理
    def export_principal(request: Request, perm: str, trade_date: Optional[str]):
        p = gate.require(request, perm)
        if p.client != "web":
            raise HTTPException(403, "请在网页端导出")
        if not p.can("data.export"):
            raise HTTPException(403, "数据导出需要 SVIP")
        per_min, per_day = EXPORT_LIMITS
        for key, limit, window, text in ((f"export:d:{p.user_id}", per_day, 86400, f"已达 24 小时导出上限（{per_day} 次）"),
                                         (f"export:m:{p.user_id}", per_min, 60, f"导出过于频繁（每分钟最多 {per_min} 次）")):
            ok, wait = gate.limiter.hit(key, limit, window)
            if not ok:
                raise HTTPException(429, f"{text}，请 {wait} 秒后再试", headers={"Retry-After": str(wait)})
        return bind(p, trade_date)

    def csv_response(request: Request, p, dataset: str, title: str, out, params: dict):
        from .export import to_csv
        from urllib.parse import quote
        day = out.get("trade_date") or params.get("trade_date") or ""
        if access:
            access.store.audit(p.username, "data_export", dataset, {"trade_date": day, **params}, ip=client_ip(request))
        name = f"知数星耀-{title}-{day or 'latest'}.csv"
        return Response(content=to_csv(title, out, params, page=dataset), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename=\"export.csv\"; filename*=UTF-8''{quote(name)}",
                                 "Cache-Control": "no-store"})

    @app.get("/api/v1/export/{dataset}")
    async def export_dataset(
        request: Request,
        dataset: str = Path(..., pattern=r"^[a-z]{1,20}$"),
        trade_date: Optional[str] = TradeDate,
        idx_type: IdxType = "行业板块",
        period: Literal["1d", "5d", "20d"] = "1d",
        days: int = Query(14, ge=1, le=60),
    ):
        if dataset not in PAGES:
            raise HTTPException(404, "没有这个数据集")
        p = export_principal(request, f"page.{dataset}", trade_date)
        u, pe = up(request), replace(p, client="export")
        params = {"trade_date": trade_date}
        if dataset == "overview":
            out = await load_overview(u, pe, trade_date)
        elif dataset == "participation":
            out = await load_participation(u, pe, trade_date)
        elif dataset == "industries":
            out, params["idx_type"] = await load_industries(u, pe, trade_date, idx_type), idx_type
        elif dataset == "themes":
            out = await load_themes(u, pe, trade_date)
        elif dataset == "history":
            out = await load_history(u, pe, trade_date, idx_type, period)
            params.update(idx_type=idx_type, period=period)
        else:
            out, params["days"] = await load_calendar(u, pe, trade_date, days), days
        return csv_response(request, p, dataset, PAGES[dataset], out, params)

    @app.get("/api/v1/export/industries/{sector_code}/members")
    async def export_members(
        request: Request,
        sector_code: str = Path(..., pattern=r"^[A-Za-z0-9._-]{1,32}$"),
        trade_date: Optional[str] = TradeDate,
        idx_type: IdxType = "行业板块",
    ):
        p = export_principal(request, "page.industries", trade_date)
        out = await load_industry_members(up(request), p, sector_code, trade_date, idx_type, limit=500)
        return csv_response(request, p, "industry_members", "行业成分股统计", out,
                            {"trade_date": trade_date, "idx_type": idx_type, "sector_code": sector_code})

    # ---- MCP（内部封闭测试）：关闭时不挂路由，/mcp 与令牌接口均 404 ----
    if access and settings.mcp_enabled:
        app.include_router(build_mcp_router(access, gate, settings, McpPages(
            bind=bind, series_ok=series_ok, overview=load_overview, participation=load_participation,
            industries=load_industries, industry_series=load_industry_series, themes=load_themes,
            history=load_history, calendar=load_calendar)))

    return app


app = create_app()
