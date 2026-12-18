# -*- coding: utf-8 -*-
"""Workbench 数据层包：ORM 模型、异步引擎、Alembic 迁移与进程级运行时。

导入本包时会注册 Gauss/达梦方言兼容 shim（gauss_dialect / dm_dialect），
保证上层使用统一 SQLAlchemy 异步接口。
"""
from . import gauss_dialect  # noqa: F401  导入即注册 postgresql+gauss_psycopg 方言
from .dm_dialect import patch_dm_async_dialect
from .base import Base, utcnow

# 尝试应用达梦 dmSQLAlchemy 异步方言兼容补丁（未安装驱动时安全跳过）
patch_dm_async_dialect()
from .engine import (
    create_session_factory,
    create_workbench_database,
    create_workbench_engine,
)
from .migrate import (
    alembic_config,
    downgrade_base,
    downgrade_base_async,
    upgrade_head,
    upgrade_head_async,
)
from .models import FileRecordRow, MemoryEntryRow, UserPreferenceRow, UserRow
from .runtime import (
    get_workbench_db,
    get_workbench_session_factory,
    reset_workbench_runtime,
)

__all__ = [
    "Base",
    "FileRecordRow",
    "MemoryEntryRow",
    "UserPreferenceRow",
    "UserRow",
    "alembic_config",
    "create_session_factory",
    "create_workbench_database",
    "create_workbench_engine",
    "downgrade_base",
    "downgrade_base_async",
    "get_workbench_db",
    "get_workbench_session_factory",
    "reset_workbench_runtime",
    "upgrade_head",
    "upgrade_head_async",
    "utcnow",
]
