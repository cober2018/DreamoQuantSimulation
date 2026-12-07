"""运行配置：全部来自环境变量，启动时一次性校验。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .tier_routing import account_keys

PAGES = frozenset({"overview", "participation", "industries", "themes", "history", "calendar"})
_USERNAME_RE = re.compile(r"^[a-z0-9_.@-]{3,32}$")
FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures"


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    env: str
    data_mode: str
    upstream_base_url: str
    upstream_api_key: str
    upstream_timeout: float
    access_token: str
    cache_ttl: int
    fixture_dir: Path
    auth_mode: str = "required"        # required | off (production 禁止 off)
    jwt_secrets: tuple = ()
    db_path: str = "data/insight.sqlite3"
    registration: str = "open"         # open | invite_only
    bootstrap_admin_user: str = ""
    bootstrap_admin_password: str = ""
    allowed_origins: tuple = ()
    wechat_appid: str = ""
    wechat_secret: str = ""
    mp_mock_login: bool = False
    # 小程序微信登录总开关（ZS-145）：默认关闭，关闭时 /auth/wechat 和 /auth/wechat/bind 一律 503，不看 APPID
    mp_login_enabled: bool = False
    # 过渡期旧 Key：只用于 review-*；未设置时 review-* 沿用 INSIGHT_UPSTREAM_API_KEY（切换前的兼容）
    legacy_api_key: str = ""
    # 等级账号名 → Key（D2）：insight-svip 用 INSIGHT_UPSTREAM_API_KEY，其余用 INSIGHT_UPSTREAM_API_KEY_<后缀>
    account_keys: tuple = ()
    # 小程序公开接口单独的取数 Key（ZS-147，中台账号 miniprogram）。故意不用 INSIGHT_UPSTREAM_API_KEY_* 前缀：
    # 那个前缀会变成可给等级路由的账号。没配置时公开接口一律 503，不回退到任何等级账号
    mp_upstream_api_key: str = ""
    policy_require_second_approver: bool = False
    # 已切到 public-* 事实视图的页面 (D4)：overview,participation,industries,themes,history,calendar
    public_pages: frozenset = frozenset()
    # DK2：上线先免费试用、不开支付。付费入口（套餐、带金额/套餐的开通）默认关闭，=1 才打开
    payment_enabled: bool = False
    # 全站试用：截止日（北京时间当天结束）之前，非管理员用户的生效等级至少为 trial_role；不写库
    trial_role: str = ""
    trial_until: float = 0.0
    email_verify: bool = False
    email_daily_cap: int = 300
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = ""
    ops_feishu_webhook_url: str = ""    # 运维告警飞书群机器人（ZS-152）；空则只记 warning
    ops_feishu_secret: str = ""
    # MCP 内部封闭测试：=1 才挂 /mcp 与令牌接口；名单外只有管理员可用
    mcp_enabled: bool = False
    mcp_users: frozenset = frozenset()
    # MB-001 会员总览导出接口：服务令牌的 sha256（十六进制，可写两个用于轮换）。没配时导出接口回 503
    memberhub_token_sha256: tuple = ()
    # 公安联网备案号（如「浙公网安备33010602000000号」）。没填时页面不显示；备案下来后填上并重启即可
    psb_record: str = ""
    # 微信服务号名称（客服渠道）。没填时页面和协议只显示邮箱
    service_wechat: str = ""
    # 上线门槛测试名单：名单里的账号在付费开关关闭时也能购买「测试套餐」；名单外行为不变。测试完必须清空并重启
    pay_test_users: frozenset = frozenset()
    # 上游缓存的内存上限（ZS-144）：按估算的实际内存算，超过就淘汰最久没用的
    cache_max_mb: int = 200
    # 注册自动发券记下的邮箱摘要保留天数（ZS-143 二期审查 1），防止注销后用同一邮箱重复领
    voucher_email_keep_days: int = 365
    # 在线支付（ZS-140 第二部分）。渠道参数只有名字进仓库，值和密钥文件由用户在服务器上填
    pay_channels: tuple = ()
    pay_public_base: str = ""
    alipay_app_id: str = ""
    alipay_seller_id: str = ""
    alipay_private_key_file: str = ""
    alipay_public_key_file: str = ""
    alipay_gateway: str = "https://openapi.alipay.com/gateway.do"
    wxpay_mchid: str = ""
    wxpay_appid: str = ""
    wxpay_cert_serial: str = ""
    wxpay_private_key_file: str = ""
    wxpay_apiv3_key_file: str = ""
    wxpay_public_key_id: str = ""
    wxpay_public_key_file: str = ""


_CN = timezone(timedelta(hours=8))


def _trial_until(value: str) -> float:
    """YYYY-MM-DD → 该日北京时间 24:00 的时间戳；空串 → 0（不启用）。"""
    if not value:
        return 0.0
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise ConfigError("INSIGHT_TRIAL_UNTIL 格式为 YYYY-MM-DD") from None
    return datetime(day.year, day.month, day.day, tzinfo=_CN).timestamp() + 86400


PAY_CHANNELS = {"alipay", "wechat", "mock"}
DEV_ENVS = {"development", "test"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}
ALIPAY_PROD_GATEWAY = "https://openapi.alipay.com/gateway.do"
_PAY_REQUIRED = {
    "alipay": ("alipay_app_id", "alipay_seller_id", "alipay_private_key_file", "alipay_public_key_file"),
    "wechat": ("wxpay_mchid", "wxpay_appid", "wxpay_cert_serial", "wxpay_private_key_file", "wxpay_apiv3_key_file",
               "wxpay_public_key_id", "wxpay_public_key_file"),
}
_PAY_FILES = ("alipay_private_key_file", "alipay_public_key_file", "wxpay_private_key_file", "wxpay_apiv3_key_file",
              "wxpay_public_key_file")


def _check_payment(settings: "Settings") -> None:
    """渠道配置启动校验：只看名字是否齐全、文件是否存在且权限不宽于 0640；报错里不出现任何值。"""
    unknown = set(settings.pay_channels) - PAY_CHANNELS
    if unknown:
        raise ConfigError(f"INSIGHT_PAY_CHANNELS 含未知渠道: {', '.join(sorted(unknown))}")
    if "mock" in settings.pay_channels:
        # 模拟渠道的支付页不需要登录：只在「明确写了」开发/测试环境、且回调地址是本机时才允许（审查 8）
        raw_env = os.environ.get("INSIGHT_ENV", "").strip().lower()
        host = (urlsplit(settings.pay_public_base).hostname or "").lower()
        if raw_env not in DEV_ENVS or not (host in LOCAL_HOSTS or host.endswith((".local", ".test"))):
            raise ConfigError("模拟支付渠道只允许在明确设置 INSIGHT_ENV=development/test、且 INSIGHT_PAY_PUBLIC_BASE 为本机地址时启用")
    if "alipay" in settings.pay_channels and settings.env not in DEV_ENVS and settings.alipay_gateway != ALIPAY_PROD_GATEWAY:
        raise ConfigError("非开发环境的 INSIGHT_ALIPAY_GATEWAY 只能是支付宝生产网关（不能指向沙箱）")
    if settings.pay_channels and not settings.pay_public_base.startswith(("https://", "http://")):
        raise ConfigError("启用支付渠道时必须设置 INSIGHT_PAY_PUBLIC_BASE（如 https://dk.dreamotech.cn）")
    if settings.env == "production" and settings.pay_channels and not settings.pay_public_base.startswith("https://"):
        raise ConfigError("production 环境 INSIGHT_PAY_PUBLIC_BASE 必须是 https")
    for ch in settings.pay_channels:
        for field in _PAY_REQUIRED.get(ch, ()):
            if not getattr(settings, field):
                raise ConfigError(f"启用 {ch} 渠道时必须设置 INSIGHT_{field.upper()}")
            if field in _PAY_FILES:
                path = Path(getattr(settings, field))
                if not path.is_file():
                    raise ConfigError(f"INSIGHT_{field.upper()} 指向的文件不存在")
                if path.stat().st_mode & 0o137:
                    raise ConfigError(f"INSIGHT_{field.upper()} 指向的文件权限过宽（应不宽于 0640）")


def load_settings() -> Settings:
    settings = Settings(
        env=os.getenv("INSIGHT_ENV", "development").strip().lower(),
        data_mode=os.getenv("INSIGHT_DATA_MODE", "live").strip().lower(),
        upstream_base_url=os.getenv("INSIGHT_UPSTREAM_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
        upstream_api_key=os.getenv("INSIGHT_UPSTREAM_API_KEY", ""),
        upstream_timeout=float(os.getenv("INSIGHT_UPSTREAM_TIMEOUT", "15")),
        access_token=os.getenv("INSIGHT_ACCESS_TOKEN", ""),
        cache_ttl=int(os.getenv("INSIGHT_CACHE_TTL", "60")),
        cache_max_mb=int(os.getenv("INSIGHT_CACHE_MAX_MB", "200") or 200),
        fixture_dir=Path(os.getenv("INSIGHT_FIXTURE_DIR", str(FIXTURE_DIR))),
        auth_mode=os.getenv("INSIGHT_AUTH_MODE", "required").strip().lower(),
        jwt_secrets=tuple(x for x in (os.getenv("INSIGHT_JWT_SECRET", ""), os.getenv("INSIGHT_JWT_SECRET_PREVIOUS", "")) if x),
        db_path=os.getenv("INSIGHT_DB_PATH", "data/insight.sqlite3"),
        registration=os.getenv("INSIGHT_REGISTRATION", "open").strip().lower(),
        bootstrap_admin_user=os.getenv("INSIGHT_BOOTSTRAP_ADMIN_USER", "").strip(),
        bootstrap_admin_password=os.getenv("INSIGHT_BOOTSTRAP_ADMIN_PASSWORD", ""),
        allowed_origins=tuple(x.strip() for x in os.getenv("INSIGHT_ALLOWED_ORIGINS", "").split(",") if x.strip()),
        wechat_appid=os.getenv("INSIGHT_WECHAT_APPID", "").strip(),
        wechat_secret=os.getenv("INSIGHT_WECHAT_SECRET", "").strip(),
        mp_mock_login=os.getenv("INSIGHT_MP_MOCK_LOGIN", "") == "1",
        mp_login_enabled=os.getenv("INSIGHT_MP_LOGIN_ENABLED", "") == "1",
        mp_upstream_api_key=os.getenv("INSIGHT_MP_UPSTREAM_API_KEY", ""),
        legacy_api_key=os.getenv("INSIGHT_UPSTREAM_LEGACY_API_KEY", ""),
        account_keys=tuple(sorted(account_keys(os.getenv("INSIGHT_UPSTREAM_API_KEY", ""), dict(os.environ)).items())),
        policy_require_second_approver=os.getenv("INSIGHT_POLICY_REQUIRE_SECOND_APPROVER", "") == "1",
        public_pages=frozenset(x.strip() for x in os.getenv("INSIGHT_PUBLIC_PAGES", "").split(",") if x.strip()),
        payment_enabled=os.getenv("INSIGHT_PAYMENT_ENABLED", "") == "1",
        trial_role=os.getenv("INSIGHT_TRIAL_ROLE", "").strip().lower(),
        trial_until=_trial_until(os.getenv("INSIGHT_TRIAL_UNTIL", "").strip()),
        email_verify=os.getenv("INSIGHT_EMAIL_VERIFY", "") == "1",
        email_daily_cap=int(os.getenv("INSIGHT_EMAIL_DAILY_CAP", "300") or 300),
        smtp_host=os.getenv("INSIGHT_SMTP_HOST", "").strip(),
        smtp_port=int(os.getenv("INSIGHT_SMTP_PORT", "465") or 465),
        smtp_user=os.getenv("INSIGHT_SMTP_USER", "").strip(),
        smtp_password=os.getenv("INSIGHT_SMTP_PASSWORD", ""),
        mail_from=os.getenv("INSIGHT_MAIL_FROM", "").strip(),
        ops_feishu_webhook_url=os.getenv("INSIGHT_OPS_FEISHU_WEBHOOK_URL", "").strip(),
        ops_feishu_secret=os.getenv("INSIGHT_OPS_FEISHU_SECRET", "").strip(),
        mcp_enabled=os.getenv("INSIGHT_MCP_ENABLED", "") == "1",
        psb_record=os.getenv("INSIGHT_PSB_RECORD", "").strip(),
        service_wechat=os.getenv("INSIGHT_SERVICE_WECHAT", "").strip(),
        pay_test_users=frozenset(x.strip().lower() for x in os.getenv("INSIGHT_PAY_TEST_USERS", "").split(",") if x.strip()),
        voucher_email_keep_days=int(os.getenv("INSIGHT_VOUCHER_EMAIL_KEEP_DAYS", "365") or 365),
        pay_channels=tuple(x.strip().lower() for x in os.getenv("INSIGHT_PAY_CHANNELS", "").split(",") if x.strip()),
        pay_public_base=os.getenv("INSIGHT_PAY_PUBLIC_BASE", "").strip().rstrip("/"),
        alipay_app_id=os.getenv("INSIGHT_ALIPAY_APP_ID", "").strip(),
        alipay_seller_id=os.getenv("INSIGHT_ALIPAY_SELLER_ID", "").strip(),
        alipay_private_key_file=os.getenv("INSIGHT_ALIPAY_PRIVATE_KEY_FILE", "").strip(),
        alipay_public_key_file=os.getenv("INSIGHT_ALIPAY_PUBLIC_KEY_FILE", "").strip(),
        alipay_gateway=os.getenv("INSIGHT_ALIPAY_GATEWAY", "").strip() or "https://openapi.alipay.com/gateway.do",
        wxpay_mchid=os.getenv("INSIGHT_WXPAY_MCHID", "").strip(),
        wxpay_appid=os.getenv("INSIGHT_WXPAY_APPID", "").strip() or os.getenv("INSIGHT_WECHAT_APPID", "").strip(),
        wxpay_cert_serial=os.getenv("INSIGHT_WXPAY_CERT_SERIAL", "").strip(),
        wxpay_private_key_file=os.getenv("INSIGHT_WXPAY_PRIVATE_KEY_FILE", "").strip(),
        wxpay_apiv3_key_file=os.getenv("INSIGHT_WXPAY_APIV3_KEY_FILE", "").strip(),
        wxpay_public_key_id=os.getenv("INSIGHT_WXPAY_PUBLIC_KEY_ID", "").strip(),
        wxpay_public_key_file=os.getenv("INSIGHT_WXPAY_PUBLIC_KEY_FILE", "").strip(),
        mcp_users=frozenset(x.strip().lower() for x in os.getenv("INSIGHT_MCP_USERS", "").split(",") if x.strip()),
        memberhub_token_sha256=tuple(x.strip().lower() for x in os.getenv("MEMBERHUB_EXPORT_TOKEN_SHA256", "").split(",")
                                     if x.strip()),
    )
    # 只报格式，不打印值
    if len(settings.memberhub_token_sha256) > 2 or \
            any(not re.fullmatch(r"[0-9a-f]{64}", h) for h in settings.memberhub_token_sha256):
        raise ConfigError("MEMBERHUB_EXPORT_TOKEN_SHA256 须是一到两个 64 位十六进制 sha256，用逗号分隔")
    if settings.email_verify and not (settings.smtp_host and settings.smtp_user and settings.smtp_password and settings.mail_from):
        raise ConfigError("INSIGHT_EMAIL_VERIFY=1 时必须设置 INSIGHT_SMTP_HOST / USER / PASSWORD 和 INSIGHT_MAIL_FROM")
    if settings.ops_feishu_webhook_url and not settings.ops_feishu_webhook_url.startswith("https://"):
        raise ConfigError("INSIGHT_OPS_FEISHU_WEBHOOK_URL 须是 https:// 地址")
    if not 1 <= settings.cache_max_mb <= 4096:
        raise ConfigError("INSIGHT_CACHE_MAX_MB 须在 1 到 4096 之间")
    if not 30 <= settings.voucher_email_keep_days <= 3650:
        raise ConfigError("INSIGHT_VOUCHER_EMAIL_KEEP_DAYS 须在 30 到 3650 之间")
    if bool(settings.trial_role) != bool(settings.trial_until):
        raise ConfigError("INSIGHT_TRIAL_ROLE 与 INSIGHT_TRIAL_UNTIL 必须同时设置或同时不设")
    if settings.trial_role in {"admin", "free"}:
        raise ConfigError("INSIGHT_TRIAL_ROLE 不能是 admin 或 free")
    if settings.data_mode not in {"live", "fixture"}:
        raise ConfigError("INSIGHT_DATA_MODE 只允许 live / fixture")
    # 夹具含合成数据，绝不能出现在对外环境
    if settings.env == "production" and settings.data_mode == "fixture":
        raise ConfigError("production 环境禁止启用 fixture 数据模式")
    if settings.auth_mode not in {"required", "off"}:
        raise ConfigError("INSIGHT_AUTH_MODE 只允许 required / off")
    if settings.registration not in {"open", "invite_only"}:
        raise ConfigError("INSIGHT_REGISTRATION 只允许 open / invite_only")
    if settings.env == "production":
        if settings.auth_mode == "off":
            raise ConfigError("production 环境禁止关闭鉴权")
        if not settings.jwt_secrets or len(settings.jwt_secrets[0]) < 32:
            raise ConfigError("production 必须配置至少 32 位的 INSIGHT_JWT_SECRET")
        if settings.mp_mock_login:
            raise ConfigError("production 环境禁止启用小程序模拟登录")
    unknown_pages = settings.public_pages - PAGES
    if unknown_pages:
        raise ConfigError(f"INSIGHT_PUBLIC_PAGES 含未知页面: {', '.join(sorted(unknown_pages))}")
    if settings.psb_record and not re.search(r"\d{6,}", settings.psb_record):
        raise ConfigError("INSIGHT_PSB_RECORD 应包含备案编号数字，如「浙公网安备33010602000000号」")
    _check_payment(settings)
    if settings.mcp_enabled and settings.auth_mode != "required":
        raise ConfigError("INSIGHT_MCP_ENABLED 需要 INSIGHT_AUTH_MODE=required（令牌要落到具体用户）")
    bad_testers = [u for u in settings.pay_test_users if not _USERNAME_RE.match(u)]
    if bad_testers:
        raise ConfigError(f"INSIGHT_PAY_TEST_USERS 含 {len(bad_testers)} 个格式不合法的用户名")
    bad_users = sorted(u for u in settings.mcp_users if not _USERNAME_RE.match(u))
    if bad_users:
        raise ConfigError(f"INSIGHT_MCP_USERS 含非法用户名: {', '.join(bad_users)}")
    if settings.data_mode == "live" and not settings.upstream_api_key:
        raise ConfigError("live 模式必须配置 INSIGHT_UPSTREAM_API_KEY")
    return settings
