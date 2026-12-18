# -*- coding: utf-8 -*-
"""Workbench database package: models, engine, and Alembic migrations."""
from . import gauss_dialect  # noqa: F401  (registers postgresql+gauss_psycopg)
from .dm_dialect import patch_dm_async_dialect
from .base import Base, utcnow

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
