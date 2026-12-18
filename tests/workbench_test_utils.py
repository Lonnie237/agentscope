# -*- coding: utf-8 -*-
"""Shared test helper: isolated SQLite DB + Alembic upgrade per test."""
import os
from pathlib import Path
from unittest.mock import patch

from agentscope_workbench.db.engine import (
    create_session_factory,
    create_workbench_engine,
)
from agentscope_workbench.db.migrate import upgrade_head_async
from agentscope_workbench.db.runtime import reset_workbench_runtime
from agentscope_workbench.repositories.sql import SqlUserRepository
from agentscope_workbench.security import hash_password

TEST_PASSWORD = "test-pass-123"


async def _seed_test_users(url: str) -> None:
    engine = create_workbench_engine(url)
    factory = create_session_factory(engine)
    repo = SqlUserRepository(factory)
    seeds = (
        ("mock-user", "周老师", "user", "资金岗"),
        ("mock-admin", "管理员", "admin", "系统管理员"),
        ("alice", "Alice", "user", "业务岗"),
        ("bob", "Bob", "user", "业务岗"),
        ("user-li", "李老师", "user", "业务岗"),
    )
    for username, name, role, title in seeds:
        if await repo.get(username) is None:
            await repo.create(
                {
                    "id": username,
                    "password_hash": hash_password(TEST_PASSWORD),
                    "name": name,
                    "role": role,
                    "title": title,
                    "org_id": "org-finance",
                    "status": "active",
                },
            )
    await engine.dispose()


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
    await _seed_test_users(url)
    return url
