# -*- coding: utf-8 -*-
"""数据库 URL 归一化：把国产库别名转成 SQLAlchemy 异步驱动 URL。

业务与仓储始终只见标准 SQLAlchemy URL；友好厂商协议
（``gauss://`` / ``opengauss://`` / ``dm://`` / ``dameng://``）在这里统一转换：
- ``gauss://...#...`` / ``opengauss://...`` / ``gaussdb://...``
  → ``postgresql+<driver>://...``（默认自定义 ``gauss_psycopg``，可由``WORKBENCH_GAUSS_DRIVER``覆盖）；
- ``dm://...`` / ``dameng://...`` / ``dm8://...``
  → ``dm+<driver>://...``（默认 ``dmAsync``，可由 ``WORKBENCH_DM_DRIVER`` 覆盖；
  dmSQLAlchemy 需要 SQLAlchemy 2.0.x，2.1 不兼容）；
- 标准 SQLAlchemy URL 默认原样返回；除非 ``WORKBENCH_DB_VENDOR`` 显式指定 gauss/dm。
"""
import os

# 识别为 GaussDB/openGauss 的 scheme 集合
_GAUSS_SCHEMES = {"gauss", "opengauss", "gaussdb"}
# 识别为达梦的 scheme 集合
_DM_SCHEMES = {"dm", "dm8", "dameng"}

# 显式 driver 别名映射：psycopg/psycopg2 都落到自定义 gauss_psycopg 方言
_PROVIDER_DRIVER_MAP = {
    "psycopg": "psycopg",
    "psycopg2": "psycopg2",
    "asyncpg": "asyncpg",
}


def normalize_database_url(url: str, *, vendor: str | None = None) -> str:
    """把友好数据库协议归一化为 SQLAlchemy 异步驱动 URL（幂等）。"""
    if not url:
        return url
    scheme, sep, rest = url.partition("://")
    if not sep:
        return url
    # base 用于判断厂商；explicit_driver 保留用户显式写的 +driver 部分
    base = scheme.split("+", 1)[0].lower()
    explicit_driver = scheme.split("+", 1)[1] if "+" in scheme else ""
    vendor_hint = (vendor or os.getenv("WORKBENCH_DB_VENDOR", "")).strip().lower()

    is_gauss = base in _GAUSS_SCHEMES or vendor_hint in {"gauss", "opengauss", "gaussdb"}
    is_dm = base in _DM_SCHEMES or vendor_hint in {"dm", "dameng", "dm8"}

    if is_gauss and (base in _GAUSS_SCHEMES or base in {"postgres", "postgresql"}):
        driver = (explicit_driver or os.getenv("WORKBENCH_GAUSS_DRIVER", "")).strip()
        if not driver:
            driver = "gauss_psycopg"
        elif driver in {"psycopg", "psycopg2"}:
            # 走自定义方言以正确解析 openGauss 版本字符串
            driver = "gauss_psycopg"
        else:
            driver = _PROVIDER_DRIVER_MAP.get(driver, driver)
        return f"postgresql+{driver}://{rest}"

    if is_dm and (base in _DM_SCHEMES or base in {"dm", "dameng", "dm8"}):
        # 达梦默认使用 dmAsync 异步驱动（需 dmSQLAlchemy + dmPython + dmAsync）
        driver = (explicit_driver or os.getenv("WORKBENCH_DM_DRIVER", "")).strip() or "dmAsync"
        return f"dm+{driver}://{rest}"

    # 非国产库别名且无强制 vendor hint：保持原 URL 不变
    return url
