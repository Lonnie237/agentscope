# -*- coding: utf-8 -*-
"""SQLAlchemy dialect for openGauss / GaussDB (PostgreSQL compatible).

openGauss reports a version string like ``(openGauss 6.0.0 build ...)`` which
the stock PostgreSQL dialect cannot parse in ``_get_server_version_info``.
This subclass reuses psycopg's async dialect and parses openGauss versions.
"""
import re

from sqlalchemy.dialects import registry
from sqlalchemy.dialects.postgresql.psycopg import PGDialectAsync_psycopg

_OPENGAUSS_VERSION = re.compile(
    r"openGauss\s+(\d+)(?:\.(\d+))?(?:\.(\d+))?",
    re.IGNORECASE,
)


class OpenGaussPsycopgDialect(PGDialectAsync_psycopg):
    """psycopg async dialect with openGauss version parsing."""

    driver = "gauss_psycopg"
    supports_statement_cache = True

    @classmethod
    def get_async_dialect_cls(cls, url):
        return cls

    def _get_server_version_info(self, connection):
        value = connection.exec_driver_sql(
            "select pg_catalog.version()",
        ).scalar()
        match = _OPENGAUSS_VERSION.search(str(value or ""))
        if match:
            return tuple(int(part) for part in match.groups() if part is not None)
        return super()._get_server_version_info(connection)


registry.register(
    "postgresql.gauss_psycopg",
    __name__,
    "OpenGaussPsycopgDialect",
)
