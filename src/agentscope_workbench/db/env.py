# -*- coding: utf-8 -*-
"""Workbench 自有表的 Alembic 运行环境配置。

关键点：
- 使用独立版本表 ``workbench_alembic_version``，与上游 AgentScope 的
  ``alembic_version`` 共存于同一物理库；
- SQLite 启用 ``render_as_batch`` 以支持后续 ALTER 类迁移；
- 未在配置里显式提供 URL 时回退读取 ``WORKBENCH_DATABASE_URL``。
"""
import asyncio
import os

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from agentscope_workbench.db.base import Base
from agentscope_workbench.db_url import normalize_database_url

config = context.config

# 环境变量兜底：URL 中的 % 需转义为 %% 以适配 ConfigParser 插值
url_from_env = os.getenv("WORKBENCH_DATABASE_URL")
if url_from_env and not config.get_main_option("sqlalchemy.url"):
    config.set_main_option(
        "sqlalchemy.url",
        normalize_database_url(url_from_env).replace("%", "%%"),
    )

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式：只根据 URL 生成/执行 SQL，不建立数据库连接。"""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=(url or "").startswith("sqlite"),
        version_table="workbench_alembic_version",
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """在线模式同步回调：在已建立的异步连接上执行迁移。"""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=connection.dialect.name == "sqlite",
        version_table="workbench_alembic_version",
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """在线模式：创建异步引擎并在线程桥接中运行迁移。"""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
