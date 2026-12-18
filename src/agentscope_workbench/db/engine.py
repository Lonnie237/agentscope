# -*- coding: utf-8 -*-
"""Async engine/session-factory helpers for the Workbench database."""
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from ..config import get_database_url
from ..db_url import normalize_database_url


def _ensure_sqlite_parent(url: str) -> None:
    prefix = "sqlite+aiosqlite:///"
    if not url.startswith(prefix):
        return
    raw = url[len(prefix) :]
    if not raw or raw == ":memory:" or raw.startswith("file:"):
        return
    Path(raw).expanduser().parent.mkdir(parents=True, exist_ok=True)


def create_workbench_engine(
    url: str | None = None,
    *,
    echo: bool = False,
) -> AsyncEngine:
    """Create an async SQLAlchemy engine for a Workbench DB URL."""
    resolved = normalize_database_url(url or get_database_url())
    _ensure_sqlite_parent(resolved)
    return create_async_engine(resolved, echo=echo, future=True)


def create_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to ``engine``."""
    return async_sessionmaker(engine, expire_on_commit=False)


def create_workbench_database(
    url: str | None = None,
    *,
    echo: bool = False,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Return ``(engine, session_factory)`` for the Workbench database."""
    engine = create_workbench_engine(url, echo=echo)
    return engine, create_session_factory(engine)
