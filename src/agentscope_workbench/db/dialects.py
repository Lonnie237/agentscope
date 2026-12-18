# -*- coding: utf-8 -*-
"""数据库方言画像与预检（不真正连库，仅检查 SQLAlchemy 方言与驱动可用性）。"""
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url

from ..db_url import normalize_database_url

# URL scheme 分类：SQLite / PostgreSQL 兼容（含 Gauss）/ 达梦
_SQLITE_SCHEMES = {"sqlite"}
_POSTGRES_SCHEMES = {
    "postgres",
    "postgresql",
    "gauss",
    "opengauss",
    "gaussdb",
}
_DM_SCHEMES = {"dm", "dm8", "dameng"}


def detect_database_vendor(url: str) -> str:
    """根据原始 URL scheme 判断逻辑数据库家族（sqlite/postgresql/gauss/dm）。"""
    scheme = urlsplit(url).scheme or ""
    base = scheme.split("+", 1)[0].lower()
    if base in _SQLITE_SCHEMES:
        return "sqlite"
    if base in _POSTGRES_SCHEMES:
        return "gauss" if base in {"gauss", "opengauss", "gaussdb"} else "postgresql"
    if base in _DM_SCHEMES:
        return "dm"
    return base or "unknown"


def database_profile(url: str) -> dict:
    """返回归一化 URL、厂商、方言类、驱动可用性与异步能力。

    不建立真实连接，只检查 SQLAlchemy 方言类能否加载以及 DBAPI 是否可导入，
    便于部署预检在跑迁移前快速报出驱动/方言缺口。
    """
    normalized = normalize_database_url(url)
    vendor = detect_database_vendor(url)
    try:
        # 展示用 URL 隐藏密码，避免日志/终端泄露凭据
        display_url = make_url(normalized).render_as_string(hide_password=True)
    except Exception:
        display_url = normalized
    try:
        parsed = make_url(normalized)
        dialect_cls = parsed.get_dialect()
    except Exception as exc:  # pragma: no cover - depends on installed drivers
        return {
            "vendor": vendor,
            "normalized_url": display_url,
            "drivername": normalized.split("://", 1)[0],
            "status": "missing_dialect",
            "is_async": False,
            "detail": f"{type(exc).__name__}: {exc}",
        }

    is_async = False
    try:
        async_cls = dialect_cls.get_async_dialect_cls(parsed)
        is_async = bool(getattr(async_cls, "is_async", False))
    except Exception:
        async_cls = None
    try:
        dialect_cls.import_dbapi()
        dbapi_ok = True
        dbapi_detail = ""
    except Exception as exc:  # pragma: no cover - depends on installed drivers
        dbapi_ok = False
        dbapi_detail = f"{type(exc).__name__}: {exc}"

    # 预检状态优先级：驱动缺失 > 仅同步方言 > 可用
    if not dbapi_ok:
        status = "missing_driver"
    elif not is_async:
        status = "sync_dialect_only"
    else:
        status = "ok"
    return {
        "vendor": vendor,
        "normalized_url": display_url,
        "drivername": normalized.split("://", 1)[0],
        "dialect": dialect_cls.__name__,
        "async_dialect": getattr(async_cls, "__name__", None),
        "status": status,
        "is_async": is_async,
        "detail": dbapi_detail,
    }


def preflight_error_hint(profile: dict) -> str:
    """根据预检状态给出可操作的中文修复提示。"""
    status = profile.get("status")
    if status == "missing_driver":
        driver = profile.get("drivername", "")
        if "dm" in driver:
            return (
                "安装 dmSQLAlchemy + dmPython + dmAsync + async_timeout，"
                "并确保 SQLAlchemy 为 2.0.x（dmSQLAlchemy 2.0.17 与 SQLAlchemy 2.1 不兼容）；"
                "默认 URL 归一化为 dm+dmAsync。"
            )
        if "postgresql" in driver or "gauss" in profile.get("vendor", ""):
            return "安装 PostgreSQL 兼容驱动（如 pip install 'psycopg[binary]' 或 asyncpg）后重试。"
        return f"安装驱动后可重试：{driver}"
    if status == "missing_dialect":
        return (
            "未找到 SQLAlchemy 方言；高斯/达梦可安装对应方言/驱动，"
            "或改用已验证的兼容驱动 URL（GAUSS → postgresql+gauss_psycopg，DM → dm+dmAsync）。"
        )
    if status == "sync_dialect_only":
        return (
            "当前方言仅为同步驱动；Workbench/AgentScope 使用异步引擎，"
            "需要提供 is_async 方言或增加同步会话适配层。"
        )
    return ""
