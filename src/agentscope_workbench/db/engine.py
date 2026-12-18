# -*- coding: utf-8 -*-
"""Workbench 数据库异步引擎与会话工厂工具。"""
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from ..config import get_database_url
from ..db_url import normalize_database_url


def _ensure_sqlite_parent(url: str) -> None:
    """SQLite 文件库自动创建父目录；内存库/file: URI 直接跳过。"""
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
    """创建异步 SQLAlchemy 引擎（URL 先经厂商别名归一化）。"""
    resolved = normalize_database_url(url or get_database_url())
    _ensure_sqlite_parent(resolved)
    return create_async_engine(resolved, echo=echo, future=True)


def create_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """基于引擎创建异步会话工厂；commit 后不过期对象，便于直接读取字段。"""
    return async_sessionmaker(engine, expire_on_commit=False)


def create_workbench_database(
    url: str | None = None,
    *,
    echo: bool = False,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """一次性返回 (engine, session_factory)。"""
    engine = create_workbench_engine(url, echo=echo)
    return engine, create_session_factory(engine)
