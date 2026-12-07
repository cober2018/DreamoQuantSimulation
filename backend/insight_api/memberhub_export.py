"""MB-001 会员总览（MemberHub）的只读导出接口。

约定见 DreamoMemberHub 仓库 docs/export-api.md 第 1–5 节：
- GET /api/v1/internal/memberhub/v1/members          名单，游标分页
- GET /api/v1/internal/memberhub/v1/members/{id}/detail  单人登录记录和会员变动

规矩：
- 只从腾讯云 nginx 的 Tailscale server 块进来：那个块会设入口标记 ENTRY_HEADER；公网 server 块把这个头清空，
  并对 /api/v1/internal/ 直接 404。网关这边没有标记、或带公网反代的 X-Forwarded-Proto，一律 404，和不存在的路径一样。
- 令牌只存 sha256（MEMBERHUB_EXPORT_TOKEN_SHA256，可两个）；没配 503，不对 401，同一来源一分钟失败 5 次后 429。
- 查询单独开只读连接（mode=ro），不走 Store 的共用连接和全局锁，导出期间不挡登录和数据请求。
- 手机号（产品没有存）、完整 IP、openid、各种哈希、金额、行情查询参数都不出接口；IP 在这里打码成前两段。
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import sqlite3
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse

from .access.gate import client_ip
from .access.service import AccessService

PREFIX = "/api/v1/internal/memberhub/v1"
INTERNAL_PREFIX = "/api/v1/internal/"
# Tailscale server 块里：proxy_set_header X-Insight-Entry memberhub-tailscale;  公网块里清空成 ""
ENTRY_HEADER = "x-insight-entry"
ENTRY_VALUE = "memberhub-tailscale"
FAIL_LIMIT, FAIL_WINDOW = 5, 60.0
DEFAULT_LIMIT, MAX_LIMIT = 500, 1000
DAY, BJ_OFFSET = 86400, 8 * 3600
LOGIN_DAYS, LOGIN_MAX = 90, 200
USAGE_UNIT = "数据请求"
NO_STORE = {"Cache-Control": "no-store"}


def iso(ts: Optional[float]) -> Optional[str]:
    if ts is None:
        return None
    return datetime.fromtimestamp(float(ts), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ip_prefix(ip: Optional[str]) -> Optional[str]:
    """IPv4 只留前两段（101.35.*.*），IPv6 只留前两组（2408:8207:*）。认不出的给 None，不原样返回。"""
    if not ip:
        return None
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if isinstance(addr, ipaddress.IPv4Address):
        a, b, _, _ = str(addr).split(".")
        return f"{a}.{b}.*.*"
    g = addr.exploded.split(":")
    return f"{int(g[0], 16):x}:{int(g[1], 16):x}:*"


def window_start(now: float) -> float:
    """近 30 天 = 含今天在内的 30 个北京时间自然日，返回第一天 0 点的时间戳。"""
    today = int((now + BJ_OFFSET) // DAY)
    return (today - 29) * DAY - BJ_OFFSET


def _bj_day(ts: float) -> int:
    return int((ts + BJ_OFFSET) // DAY)


def _err(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status, headers=NO_STORE)


def entry_ok(request: Request) -> bool:
    return request.headers.get(ENTRY_HEADER, "") == ENTRY_VALUE and "x-forwarded-proto" not in request.headers


class FailureCounter:
    """每个来源最近 FAIL_WINDOW 秒内鉴权失败的次数。满 FAIL_LIMIT 次后这个来源回 429，直到最早一次过期。"""

    def __init__(self) -> None:
        self._hits: Dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, key: str, now: float) -> deque:
        q = self._hits[key]
        while q and q[0] <= now - FAIL_WINDOW:
            q.popleft()
        return q

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._trim(key, time.time())) >= FAIL_LIMIT

    def add(self, key: str) -> None:
        with self._lock:
            now = time.time()
            self._trim(key, now).append(now)


class ExportReader:
    """按请求开的只读连接。WAL 下读不阻塞网关的写。"""

    def __init__(self, db_path: str):
        self.uri = "file:" + quote(os.path.abspath(db_path)) + "?mode=ro"

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.uri, uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=1")
        return conn


class MemberExport:
    def __init__(self, access: AccessService, db_path: str):
        self.access = access
        self.reader = ExportReader(db_path)

    # ---------------------------------------------------------------- 名单
    def members(self, cursor: int, limit: int, now: Optional[float] = None) -> Dict[str, Any]:
        now = now or time.time()
        since = window_start(now)
        conn = self.reader.connect()
        try:
            labels = {r["name"]: r["label"] for r in conn.execute("SELECT name,label FROM roles")}
            # 三个「最近一次」用相关子查询：每个都是 (user_id, 时间) 索引上的一次 MAX 查找，不扫这个人的全部记录
            users = conn.execute(
                "SELECT u.id,u.username,u.email,u.base_role,u.member_role,u.member_expires_at,u.disabled,u.created_at,"
                " u.last_login_at, u.wechat_openid IS NOT NULL AS has_wechat,"
                " (SELECT MAX(created_at) FROM refresh_tokens t WHERE t.user_id=u.id) AS last_session,"
                " (SELECT MAX(at) FROM upstream_route_log r WHERE r.user_id=u.id) AS last_route,"
                " (SELECT MAX(at) FROM mcp_call_log m WHERE m.user_id=u.id) AS last_mcp "
                "FROM users u WHERE u.deleted_at IS NULL AND u.id>? ORDER BY u.id LIMIT ?",
                (cursor, limit + 1)).fetchall()
            more = len(users) > limit
            users = users[:limit]
            ids = [u["id"] for u in users]
            days: Dict[int, set] = {i: set() for i in ids}
            usage: Dict[int, int] = {i: 0 for i in ids}
            if ids:
                marks = ",".join("?" * len(ids))
                # 30 天聚合按页做：每张表一次 IN (...) + 时间范围，按人、按北京时间日期分组
                for table, col, count in (("upstream_route_log", "at", True), ("refresh_tokens", "created_at", False),
                                          ("mcp_call_log", "at", False)):
                    for r in conn.execute(
                            f"SELECT user_id, CAST(({col}+?)/? AS INTEGER) d, COUNT(*) n FROM {table} "
                            f"WHERE user_id IN ({marks}) AND {col}>=? GROUP BY user_id, d",
                            (BJ_OFFSET, DAY, *ids, since)):
                        days[r["user_id"]].add(r["d"])
                        if count:
                            usage[r["user_id"]] += r["n"]
        finally:
            conn.close()

        trial = self.access.trial_role if self.access.trial_active() else None
        ranks: Dict[str, int] = {}

        def rank(role: str) -> int:
            if role not in ranks:
                ranks[role] = self.access._rank(role)
            return ranks[role]

        items = []
        for u in users:
            role = self.access.actual_role(u)
            extra: Dict[str, Any] = {}
            if trial and role != "admin" and rank(trial) > rank(role):
                extra["trial_role"] = trial
            if u["has_wechat"]:
                extra["has_wechat"] = True
            # 产品没有按账号记「邮箱是否验证过」（只有全站开关 INSIGHT_EMAIL_VERIFY），按约定给 null
            extra["email_verified"] = None
            paid = bool(u["member_role"] and u["member_expires_at"] and u["member_expires_at"] > now
                        and u["member_role"] != "admin" and u["base_role"] != "admin")
            seen = [t for t in (u["last_login_at"], u["last_session"], u["last_route"], u["last_mcp"]) if t is not None]
            items.append({
                "product_user_id": str(u["id"]),
                "username": u["username"],
                "email": u["email"],
                "email_is_relay": False,
                "phone_last4": None,          # 知数星耀不存手机号
                "status": "disabled" if u["disabled"] else "active",
                "registered_at": iso(u["created_at"]),
                "tier": role,
                "tier_label": labels.get(role, role),
                "is_paid": paid,
                "member_expires_at": iso(u["member_expires_at"]),
                "last_login_at": iso(u["last_login_at"]),
                "last_active_at": iso(max(seen)) if seen else None,
                "active_days_30": len(days[u["id"]]),
                "usage_30d": usage[u["id"]],
                "usage_unit": USAGE_UNIT,
                "extra": extra,
            })
        return {"items": items, "next_cursor": str(users[-1]["id"]) if more else None, "generated_at": iso(now)}

    # ---------------------------------------------------------------- 详情
    def detail(self, user_id: int, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        now = now or time.time()
        conn = self.reader.connect()
        try:
            u = conn.execute("SELECT id, username FROM users WHERE id=? AND deleted_at IS NULL", (user_id,)).fetchone()
            if u is None:
                return None
            # 登录记录按用户名记（用户输入的原样），索引是 actor COLLATE NOCASE
            audit = conn.execute(
                "SELECT at, action, detail, ip FROM audit_log WHERE actor=? COLLATE NOCASE AND at>=? "
                "AND action IN ('login','login_failed','register','wechat_register') ORDER BY at DESC LIMIT ?",
                (u["username"], now - LOGIN_DAYS * DAY, LOGIN_MAX)).fetchall()
            grants = conn.execute(
                "SELECT at, source, role, days, expires_before, expires_after FROM membership_grants "
                "WHERE user_id=? ORDER BY at DESC", (user_id,)).fetchall()
            edits = conn.execute(
                "SELECT at, detail FROM audit_log WHERE action='user_update' AND target=? ORDER BY at DESC",
                (u["username"],)).fetchall()
        finally:
            conn.close()

        logins = [self._login_row(r) for r in audit]
        changes = [{"at": iso(g["at"]), "source": g["source"], "tier_from": None, "tier_to": g["role"],
                    "expires_before": iso(g["expires_before"]), "expires_after": iso(g["expires_after"]),
                    "days": g["days"]} for g in grants]
        for e in edits:
            d = _json(e["detail"])
            if not any(d.get(k) for k in ("base_role", "member_role", "member_expires_at", "clear_member")):
                continue      # 只改了禁用状态，不算会员变动
            to = None if d.get("clear_member") and not d.get("member_role") else (d.get("member_role") or d.get("base_role"))
            exp = d.get("member_expires_at")
            changes.append({"at": iso(e["at"]), "source": "admin_edit", "tier_from": None, "tier_to": to,
                            "expires_before": None, "expires_after": iso(exp) if isinstance(exp, (int, float)) else None,
                            "days": None})
        changes.sort(key=lambda c: c["at"] or "", reverse=True)
        return {"logins": logins, "membership_changes": changes, "devices": []}

    @staticmethod
    def _login_row(r: sqlite3.Row) -> Dict[str, Any]:
        d = _json(r["detail"])
        action = r["action"]
        if action == "wechat_register":
            kind, method, client = "register", "wechat", "mp"
        elif action == "register":
            kind, method, client = "register", "password", None
        elif action == "login_failed":
            kind, method, client = "login_failed", "password", None
        else:
            kind, method, client = "login", d.get("method") or "password", d.get("client")
        return {"at": iso(r["at"]), "kind": kind, "method": method,
                "client": client if client in ("web", "mp") else None, "app_version": None,
                "ip_prefix": ip_prefix(r["ip"])}


def _json(text: Optional[str]) -> Dict[str, Any]:
    try:
        v = json.loads(text or "{}")
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def _parse_int(value: Optional[str], default: int) -> Optional[int]:
    if value is None or value == "":
        return default
    if not value.isdigit() or len(value) > 12:
        return None
    return int(value)


def install(app: FastAPI, access: AccessService, settings) -> None:
    """挂上两个导出接口，以及 /api/v1/internal/ 的入口检查。"""
    export = MemberExport(access, settings.db_path)
    hashes: Iterable[str] = settings.memberhub_token_sha256
    failures = FailureCounter()

    @app.middleware("http")
    async def _internal_entry(request: Request, call_next):
        # 没有 Tailscale 入口标记的一律 404，和不存在的路径一样（不论方法）
        if request.url.path.startswith(INTERNAL_PREFIX) and not entry_ok(request):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return await call_next(request)

    def authorize(request: Request) -> Optional[JSONResponse]:
        if not hashes:
            return _err(503, "export_off")
        src = client_ip(request)
        if failures.blocked(src):
            return _err(429, "rate_limited")
        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header[:7].lower() == "bearer " else ""
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        ok = False
        for h in hashes:          # 每个都比，耗时不随哪个对上而变
            ok = hmac.compare_digest(digest, h) | ok
        if not token or not ok:
            failures.add(src)
            return _err(401, "unauthorized")
        return None

    r = APIRouter(prefix=PREFIX)

    @r.get("/members")
    def members(request: Request):
        denied = authorize(request)
        if denied:
            return denied
        cursor = _parse_int(request.query_params.get("cursor"), 0)
        limit = _parse_int(request.query_params.get("limit"), DEFAULT_LIMIT)
        if cursor is None or limit is None or not 1 <= limit <= MAX_LIMIT:
            return _err(400, "bad_request")
        out = export.members(cursor, limit)
        access.store.audit("memberhub", "memberhub_export", "members", {"rows": len(out["items"])}, client_ip(request))
        return JSONResponse(out, headers=NO_STORE)

    @r.get("/members/{product_user_id}/detail")
    def detail(product_user_id: str, request: Request):
        denied = authorize(request)
        if denied:
            return denied
        uid = _parse_int(product_user_id, -1)
        out = export.detail(uid) if uid is not None and uid > 0 else None
        if out is None:
            return _err(404, "not_found")
        access.store.audit("memberhub", "memberhub_export", "detail",
                           {"rows": len(out["logins"]) + len(out["membership_changes"])}, client_ip(request))
        return JSONResponse(out, headers=NO_STORE)

    app.include_router(r)
