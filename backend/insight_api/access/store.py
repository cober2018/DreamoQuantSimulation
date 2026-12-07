"""SQLite 仓储 (单节点)。所有 SQL 参数化；密码/邀请码/刷新令牌只存哈希。

仓储方法同步执行 (SQLite 本地文件, 事务极短)；FastAPI 里直接调用即可。
换服务端数据库时只需替换本模块。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

BUILTIN_ROLES = {
    "free": "免费用户",
    "vip": "VIP",
    "svip": "SVIP",
    "admin": "管理员",
    # ZS-145：小程序免登录公开接口用的等级。不能分配给任何账号；没单独配置时权限照免费档
    "public": "小程序公开（不分配给账号）",
}
# 不能分配给账号的等级（改账号、邀请码、后台开通、套餐、代金券、试用都拒绝）
UNASSIGNABLE_ROLES = frozenset({"public"})

PAGE_PERMS = ["page.overview", "page.participation", "page.industries", "page.themes", "page.history", "page.calendar"]
# 数值型权限点: 值是数字; 其余为布尔 (存在即授予)
NUMERIC_PERMS = {"data.history_days": (1, 250), "max_sessions": (1, 20)}
# client.mcp：个人 MCP 令牌（ZS-141）；data.export：看板数据导出 CSV（ZS-141）
ALL_PERMS = PAGE_PERMS + ["data.detail", "data.members", "data.export", "client.web", "client.mp", "client.mcp",
                          "admin.console"] + list(NUMERIC_PERMS)

DEFAULT_ROLE_PERMS: Dict[str, Dict[str, int]] = {
    "free": {"page.overview": 1, "page.calendar": 1, "client.web": 1, "client.mp": 1,
             "data.history_days": 5, "max_sessions": 2},
    "vip": {"page.overview": 1, "page.calendar": 1, "page.participation": 1, "page.industries": 1,
            "page.themes": 1, "client.web": 1, "client.mp": 1, "data.history_days": 30, "max_sessions": 2},
    "svip": {**{p: 1 for p in PAGE_PERMS}, "data.detail": 1, "data.members": 1, "data.export": 1, "client.web": 1,
             "client.mp": 1, "client.mcp": 1, "data.history_days": 250, "max_sessions": 3},
    "admin": {**{p: 1 for p in PAGE_PERMS}, "data.detail": 1, "data.members": 1, "data.export": 1, "client.web": 1,
              "client.mp": 1, "client.mcp": 1, "admin.console": 1, "data.history_days": 250, "max_sessions": 5},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  base_role TEXT NOT NULL DEFAULT 'free', member_role TEXT, member_expires_at REAL,
  token_version INTEGER NOT NULL DEFAULT 1, must_change_password INTEGER NOT NULL DEFAULT 0,
  disabled INTEGER NOT NULL DEFAULT 0, terms_accepted_at REAL, wechat_openid TEXT UNIQUE,
  created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS roles(name TEXT PRIMARY KEY, label TEXT NOT NULL, builtin INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS role_permissions(role TEXT NOT NULL, perm TEXT NOT NULL, value INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY(role, perm));
CREATE TABLE IF NOT EXISTS invite_codes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, code_hash TEXT UNIQUE NOT NULL, code_hint TEXT NOT NULL, role TEXT NOT NULL,
  duration_days INTEGER NOT NULL, max_uses INTEGER NOT NULL, used_count INTEGER NOT NULL DEFAULT 0,
  expires_at REAL, status TEXT NOT NULL DEFAULT 'active', note TEXT, created_by INTEGER, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS redemptions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, invite_id INTEGER NOT NULL, user_id INTEGER NOT NULL, role TEXT NOT NULL,
  expires_at REAL NOT NULL, at REAL NOT NULL, ip TEXT);
CREATE TABLE IF NOT EXISTS refresh_tokens(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, token_hash TEXT UNIQUE NOT NULL, client TEXT NOT NULL,
  created_at REAL NOT NULL, expires_at REAL NOT NULL, used INTEGER NOT NULL DEFAULT 0, revoked INTEGER NOT NULL DEFAULT 0,
  ip TEXT);
CREATE TABLE IF NOT EXISTS login_attempts(key TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_login_attempts ON login_attempts(key, at);
CREATE TABLE IF NOT EXISTS redeem_attempts(key TEXT NOT NULL, at REAL NOT NULL, ok INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_redeem_attempts ON redeem_attempts(key, at);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, actor TEXT, action TEXT NOT NULL, target TEXT,
  detail TEXT, ip TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS email_send_daily(day TEXT PRIMARY KEY, sent INTEGER NOT NULL DEFAULT 0,
  failed INTEGER NOT NULL DEFAULT 0, alerted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS email_codes(email TEXT PRIMARY KEY, code_hash TEXT NOT NULL, expires_at REAL NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, sent_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS plans(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, role TEXT NOT NULL, duration_days INTEGER NOT NULL,
  price_cents INTEGER NOT NULL, listed INTEGER NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0, note TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS membership_grants(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, role TEXT, days INTEGER NOT NULL DEFAULT 0,
  expires_before REAL, expires_after REAL, source TEXT NOT NULL, plan_id INTEGER, amount_cents INTEGER NOT NULL DEFAULT 0,
  channel TEXT, note TEXT, ref_id INTEGER, actor TEXT, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_grants_at ON membership_grants(at);
CREATE TABLE IF NOT EXISTS role_policy_versions(
  version INTEGER PRIMARY KEY, policy TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL,
  created_by TEXT NOT NULL, created_at REAL NOT NULL, approved_by TEXT, approved_at REAL, activated_at REAL,
  based_on INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS ux_policy_active ON role_policy_versions(status) WHERE status='active';
CREATE TABLE IF NOT EXISTS end_user_refs(user_id INTEGER PRIMARY KEY, ref TEXT UNIQUE NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS upstream_route_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, request_id TEXT NOT NULL, user_id INTEGER NOT NULL,
  end_user_ref TEXT NOT NULL, role_at_request TEXT NOT NULL, account TEXT, rule_version INTEGER, client TEXT NOT NULL,
  service_key TEXT NOT NULL, view TEXT, cache_hit INTEGER NOT NULL, result TEXT NOT NULL, upstream_status INTEGER,
  latency_ms INTEGER);
CREATE INDEX IF NOT EXISTS ix_route_log_at ON upstream_route_log(at);
CREATE INDEX IF NOT EXISTS ix_route_log_user ON upstream_route_log(user_id, at);
CREATE TABLE IF NOT EXISTS mcp_tokens(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, token_hash TEXT UNIQUE NOT NULL,
  prefix TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', token_version INTEGER NOT NULL, created_at REAL NOT NULL,
  expires_at REAL, last_used_at REAL, revoked_at REAL);
CREATE INDEX IF NOT EXISTS ix_mcp_tokens_user ON mcp_tokens(user_id);
CREATE TABLE IF NOT EXISTS mcp_call_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, request_id TEXT NOT NULL, user_id INTEGER NOT NULL,
  token_prefix TEXT NOT NULL, role_at_request TEXT NOT NULL, tool TEXT NOT NULL, params_hash TEXT NOT NULL,
  result TEXT NOT NULL, latency_ms INTEGER);
CREATE INDEX IF NOT EXISTS ix_mcp_call_log_at ON mcp_call_log(at);
-- MB-001 会员导出：按人聚合 30 天活跃、详情按用户名查登录记录（登录记录里的用户名是用户输入的原样，所以不分大小写）
CREATE INDEX IF NOT EXISTS ix_refresh_user_created ON refresh_tokens(user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_mcp_call_log_user ON mcp_call_log(user_id, at);
CREATE INDEX IF NOT EXISTS ix_audit_actor_at ON audit_log(actor COLLATE NOCASE, at);
"""


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path: str | Path):
        self._path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self._path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        with self._lock:
            self._conn.executescript(SCHEMA)
            cols = [r["name"] for r in self._conn.execute("PRAGMA table_info(users)")]
            if "email" not in cols:
                self._conn.execute("ALTER TABLE users ADD COLUMN email TEXT")
            pcols = [r["name"] for r in self._conn.execute("PRAGMA table_info(plans)")]
            if "test_only" not in pcols:  # ZS-140：上线门槛测试专用套餐（只对 INSIGHT_PAY_TEST_USERS 名单可见，永不上架）
                self._conn.execute("ALTER TABLE plans ADD COLUMN test_only INTEGER NOT NULL DEFAULT 0")
            if "terms_version" not in cols:  # ZS-143：同意的协议版本。老账号按线上现行版本记，之后改版本时会被请求重新确认
                self._conn.execute("ALTER TABLE users ADD COLUMN terms_version TEXT")
                self._conn.execute("UPDATE users SET terms_version='2026-12-01' WHERE terms_accepted_at IS NOT NULL")
            if "deleted_at" not in cols:  # ZS-140：注销后账号行保留为「墓碑」，用于记账关联
                self._conn.execute("ALTER TABLE users ADD COLUMN deleted_at REAL")
            ecols = [r["name"] for r in self._conn.execute("PRAGMA table_info(email_send_daily)")]
            if "failed" not in ecols:  # ZS-152：当天发信失败次数、是否已告警（sent 仍是计入每日上限的尝试次数）
                self._conn.execute("ALTER TABLE email_send_daily ADD COLUMN failed INTEGER NOT NULL DEFAULT 0")
                self._conn.execute("ALTER TABLE email_send_daily ADD COLUMN alerted INTEGER NOT NULL DEFAULT 0")
            self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email ON users(email) WHERE email IS NOT NULL")
            if "last_login_at" not in cols:
                # MB-001：最近一次登录成功（密码、微信都写）。历史数据回填一次：取登录记录和会话记录里最晚的时间。
                # 会话记录分不出新登录和刷新轮换，回填只能这样近似；以后的值都是真正的登录时间
                self._conn.execute("ALTER TABLE users ADD COLUMN last_login_at REAL")
                self._conn.execute(
                    "UPDATE users SET last_login_at=(SELECT MAX(t) FROM ("
                    " SELECT MAX(at) t FROM audit_log WHERE actor=users.username COLLATE NOCASE AND action='login'"
                    " UNION ALL SELECT MAX(created_at) FROM refresh_tokens WHERE user_id=users.id)) "
                    "WHERE deleted_at IS NULL")
        self._seed()

    # ---- 基础 ----
    @contextmanager
    def tx(self):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def q(self, sql: str, args: Iterable[Any] = ()) -> List[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(args)).fetchall()

    def q1(self, sql: str, args: Iterable[Any] = ()) -> Optional[sqlite3.Row]:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args: Iterable[Any] = ()) -> int:
        """INSERT 返回新行 id；UPDATE/DELETE 等返回影响行数。
        sqlite3 的 lastrowid 在 UPDATE/DELETE 后不归零，所以只有 INSERT 才取它。"""
        with self._lock:
            cur = self._conn.execute(sql, tuple(args))
            if sql.lstrip()[:6].upper() == "INSERT":
                return cur.lastrowid or cur.rowcount
            return cur.rowcount

    def _seed(self) -> None:
        with self.tx() as c:
            for role, label in BUILTIN_ROLES.items():
                c.execute("INSERT OR IGNORE INTO roles(name,label,builtin) VALUES(?,?,1)", (role, label))
                if role in DEFAULT_ROLE_PERMS and \
                        c.execute("SELECT COUNT(*) FROM role_permissions WHERE role=?", (role,)).fetchone()[0] == 0:
                    for perm, val in DEFAULT_ROLE_PERMS[role].items():
                        c.execute("INSERT INTO role_permissions(role,perm,value) VALUES(?,?,?)", (role, perm, val))
            c.execute("INSERT OR IGNORE INTO meta(key,value) VALUES('role_version','1')")
            # 一次性迁移（ZS-133）：新增权限点 data.members（成分股统计）。已有库里，原来有 data.detail 的角色各补一条；
            # 只做一次，之后管理员在后台的增减不会被改回去
            if not c.execute("SELECT 1 FROM meta WHERE key='perm_seed_data_members'").fetchone():
                c.execute("INSERT OR IGNORE INTO role_permissions(role,perm,value) "
                          "SELECT role,'data.members',1 FROM role_permissions WHERE perm='data.detail'")
                c.execute("INSERT INTO meta(key,value) VALUES('perm_seed_data_members','1')")
                c.execute("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='role_version'")
            # 一次性迁移（ZS-141）：新增 client.mcp、data.export，已有库里只给内置的 svip、admin 补上；
            # 只做一次，之后管理员在后台的增减不会被改回去
            if not c.execute("SELECT 1 FROM meta WHERE key='perm_seed_mcp_export'").fetchone():
                for role in ("svip", "admin"):
                    for perm in ("client.mcp", "data.export"):
                        c.execute("INSERT OR IGNORE INTO role_permissions(role,perm,value) VALUES(?,?,1)", (role, perm))
                c.execute("INSERT INTO meta(key,value) VALUES('perm_seed_mcp_export','1')")
                c.execute("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='role_version'")

    # ---- 权限版本 (角色/权限变更即递增, 缓存据此失效) ----
    def role_version(self) -> int:
        return int(self.q1("SELECT value FROM meta WHERE key='role_version'")["value"])

    def bump_role_version(self) -> None:
        self.x("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='role_version'")

    # ---- 审计 ----
    def audit(self, actor: Optional[str], action: str, target: Optional[str] = None,
              detail: Optional[Dict[str, Any]] = None, ip: Optional[str] = None) -> None:
        self.x("INSERT INTO audit_log(at,actor,action,target,detail,ip) VALUES(?,?,?,?,?,?)",
               (time.time(), actor, action, target, json.dumps(detail or {}, ensure_ascii=False), ip))
