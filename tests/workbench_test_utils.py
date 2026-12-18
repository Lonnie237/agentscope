# -*- coding: utf-8 -*-
"""Shared test helper: isolated SQLite DB + Alembic upgrade per test."""
import os
from pathlib import Path
from unittest.mock import patch

from agentscope_workbench.db.migrate import upgrade_head_async
from agentscope_workbench.db.runtime import reset_workbench_runtime


async def prepare_workbench_database(testcase, tempdir: str) -> str:
    """Point Workbench DB at a temp SQLite file and apply migrations."""
    db_path = Path(tempdir) / "workbench.db"
    url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    env = patch.dict(os.environ, {"WORKBENCH_DATABASE_URL": url})
    env.start()

    async def _cleanup() -> None:
        await reset_workbench_runtime()
        env.stop()

    testcase.addAsyncCleanup(_cleanup)
    await upgrade_head_async(url)
    return url
