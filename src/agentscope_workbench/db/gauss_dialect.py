# -*- coding: utf-8 -*-
"""openGauss / GaussDB 的 SQLAlchemy 方言（复用 PostgreSQL 兼容协议）。

openGauss 的版本字符串形如 ``(openGauss 6.0.0 build ...)``，原生 PostgreSQL
方言在 ``_get_server_version_info`` 中无法解析会直接报错；本子类复用
psycopg 异步方言并补充 openGauss 版本解析，注册为 ``postgresql+gauss_psycopg``。
"""
import re

from sqlalchemy.dialects import registry
from sqlalchemy.dialects.postgresql.psycopg import PGDialectAsync_psycopg

# 匹配 openGauss 版本号，如 openGauss 6.0.0
_OPENGAUSS_VERSION = re.compile(
    r"openGauss\s+(\d+)(?:\.(\d+))?(?:\.(\d+))?",
    re.IGNORECASE,
)


class OpenGaussPsycopgDialect(PGDialectAsync_psycopg):
    """支持 openGauss 版本解析的 psycopg 异步方言。"""

    driver = "gauss_psycopg"
    supports_statement_cache = True

    @classmethod
    def get_async_dialect_cls(cls, url):
        """显式声明自身即异步方言，避免回退到同步方言适配。"""
        return cls

    def _get_server_version_info(self, connection):
        """优先按 openGauss 版本格式解析；解析不到再交回父类 PostgreSQL 逻辑。"""
        value = connection.exec_driver_sql(
            "select pg_catalog.version()",
        ).scalar()
        match = _OPENGAUSS_VERSION.search(str(value or ""))
        if match:
            return tuple(int(part) for part in match.groups() if part is not None)
        return super()._get_server_version_info(connection)


# 导入本模块即完成方言注册
registry.register(
    "postgresql.gauss_psycopg",
    __name__,
    "OpenGaussPsycopgDialect",
)
