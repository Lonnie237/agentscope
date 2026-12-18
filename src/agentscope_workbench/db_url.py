# -*- coding: utf-8 -*-
"""Database URL normalization for GaussDB/openGauss and Dameng aliases.

Business code always sees a standard SQLAlchemy async URL. Friendly vendor
schemes (``gauss://`` / ``opengauss://`` / ``dm://`` / ``dameng://``) are
normalized here so services and repositories stay dialect-agnostic.
"""
import os

_GAUSS_SCHEMES = {"gauss", "opengauss", "gaussdb"}
_DM_SCHEMES = {"dm", "dm8", "dameng"}

_PROVIDER_DRIVER_MAP = {
    "psycopg": "psycopg",
    "psycopg2": "psycopg2",
    "asyncpg": "asyncpg",
}


def normalize_database_url(url: str, *, vendor: str | None = None) -> str:
    """Map friendly DB vendor URLs to SQLAlchemy driver URLs.

    - ``gauss://...`` / ``opengauss://...`` / ``gaussdb://...``
      → ``postgresql+<driver>://...`` (default driver ``WORKBENCH_GAUSS_DRIVER``,
      default ``psycopg``)
    - ``dm://...`` / ``dameng://...`` / ``dm8://...``
      → ``dm+<driver>://...`` (default ``WORKBENCH_DM_DRIVER``, default ``dmAsync``; dmSQLAlchemy 需 SQLAlchemy <2.1)
    - Standard SQLAlchemy URLs are returned unchanged, except when
      ``WORKBENCH_DB_VENDOR`` explicitly forces ``gauss``/``dm``.
    """
    if not url:
        return url
    scheme, sep, rest = url.partition("://")
    if not sep:
        return url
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
            driver = "gauss_psycopg"
        else:
            driver = _PROVIDER_DRIVER_MAP.get(driver, driver)
        return f"postgresql+{driver}://{rest}"

    if is_dm and (base in _DM_SCHEMES or base in {"dm", "dameng", "dm8"}):
        driver = (explicit_driver or os.getenv("WORKBENCH_DM_DRIVER", "")).strip() or "dmAsync"
        return f"dm+{driver}://{rest}"

    return url
