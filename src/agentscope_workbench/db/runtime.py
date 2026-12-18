# -*- coding: utf-8 -*-
"""Process-level runtime for the Workbench SQL database.

Engines are created lazily from ``WORKBENCH_DATABASE_URL``; schema
migrations are applied explicitly by service entrypoints (or tests) via
``agentscope_workbench.db.migrate``.
"""
import asyncio
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from ..config import get_database_url
from .engine import create_workbench_database

_lock: asyncio.Lock | None = None
_engine: AsyncEngine | None = None
_factory: async_sessionmaker[AsyncSession] | None = None
_url: str | None = None


def _get_lock() -> asyncio.Lock:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


async def get_workbench_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the lazily created session factory for the configured DB."""
    global _engine, _factory, _url
    url = get_database_url()
    if _factory is not None and _url == url:
        return _factory
    async with _get_lock():
        if _factory is not None and _url == url:
            return _factory
        if _engine is not None:
            await _engine.dispose()
        engine, factory = create_workbench_database(url)
        _engine, _factory, _url = engine, factory, url
    return factory


async def get_workbench_db() -> async_sessionmaker[AsyncSession]:
    """FastAPI dependency returning the Workbench session factory."""
    return await get_workbench_session_factory()


async def reset_workbench_runtime() -> None:
    """Dispose the current engine and clear runtime state (tests/reload)."""
    global _engine, _factory, _url, _lock
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _factory = None
    _url = None
    _lock = None


def runtime_state() -> dict[str, Any]:
    """Expose non-sensitive runtime state for diagnostics/tests."""
    return {"url": _url, "has_engine": _engine is not None}
