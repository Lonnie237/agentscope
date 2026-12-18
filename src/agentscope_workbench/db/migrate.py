# -*- coding: utf-8 -*-
"""Workbench 数据库的程序化 Alembic 迁移入口（同步与异步封装）。"""
import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config

from ..config import get_database_url
from ..db_url import normalize_database_url


def alembic_config(url: str | None = None) -> Config:
    """构建指向打包内迁移脚本的 Alembic 配置（隐藏密码转义 %）。"""
    resolved = normalize_database_url(url or get_database_url())
    alembic_dir = Path(__file__).resolve().parent
    cfg = Config(str(alembic_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(alembic_dir))
    cfg.set_main_option("sqlalchemy.url", resolved.replace("%", "%%"))
    return cfg


def upgrade_head(url: str | None = None) -> None:
    """把 Workbench 迁移升级到最新版本。"""
    command.upgrade(alembic_config(url), "head")


def downgrade_base(url: str | None = None) -> None:
    """回滚全部 Workbench 迁移到 base。"""
    command.downgrade(alembic_config(url), "base")


async def upgrade_head_async(url: str | None = None) -> None:
    """在已运行的事件循环内升级（转线程执行，避免嵌套 loop）。"""
    await asyncio.to_thread(upgrade_head, url)


async def downgrade_base_async(url: str | None = None) -> None:
    """在已运行的事件循环内回滚（转线程执行）。"""
    await asyncio.to_thread(downgrade_base, url)
