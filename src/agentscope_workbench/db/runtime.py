# -*- coding: utf-8 -*-
"""Workbench SQL 数据库的进程级运行时（惰性创建引擎与会话工厂）。

工作流：
- 首次请求时按 ``WORKBENCH_DATABASE_URL`` 创建引擎，并在 URL 变化时自动重建；
- 迁移由服务入口或测试显式调用 ``db.migrate`` 执行，不在运行时隐式建表；
- 测试可调用 ``reset_workbench_runtime`` 释放引擎，避免事件循环/临时目录泄漏。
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
    """惰性创建当前事件循环下的全局锁（避免跨 loop 复用锁）。"""
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


async def get_workbench_session_factory() -> async_sessionmaker[AsyncSession]:
    """返回当前配置数据库对应的会话工厂（线程/协程安全的双重检查）。"""
    global _engine, _factory, _url
    url = get_database_url()
    if _factory is not None and _url == url:
        return _factory
    async with _get_lock():
        # 双检：并发首次调用只创建一次引擎
        if _factory is not None and _url == url:
            return _factory
        if _engine is not None:
            await _engine.dispose()
        engine, factory = create_workbench_database(url)
        _engine, _factory, _url = engine, factory, url
    return factory


async def get_workbench_db() -> async_sessionmaker[AsyncSession]:
    """FastAPI 依赖：注入 Workbench 会话工厂。"""
    return await get_workbench_session_factory()


async def reset_workbench_runtime() -> None:
    """释放当前引擎并清空运行时状态（测试或重载配置时使用）。"""
    global _engine, _factory, _url, _lock
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _factory = None
    _url = None
    _lock = None


def runtime_state() -> dict[str, Any]:
    """返回非敏感运行时状态（当前 URL 与是否已建引擎），用于诊断/测试。"""
    return {"url": _url, "has_engine": _engine is not None}
