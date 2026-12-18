# -*- coding: utf-8 -*-
"""Programmatic Alembic runner for the Workbench database."""
import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config

from ..config import get_database_url
from ..db_url import normalize_database_url


def alembic_config(url: str | None = None) -> Config:
    """Build an Alembic config pointed at the packaged Workbench migrations."""
    resolved = normalize_database_url(url or get_database_url())
    alembic_dir = Path(__file__).resolve().parent
    cfg = Config(str(alembic_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(alembic_dir))
    cfg.set_main_option("sqlalchemy.url", resolved.replace("%", "%%"))
    return cfg


def upgrade_head(url: str | None = None) -> None:
    """Apply all Workbench migrations up to head."""
    command.upgrade(alembic_config(url), "head")


def downgrade_base(url: str | None = None) -> None:
    """Revert all Workbench migrations."""
    command.downgrade(alembic_config(url), "base")


async def upgrade_head_async(url: str | None = None) -> None:
    """Apply migrations from inside an already-running asyncio loop."""
    await asyncio.to_thread(upgrade_head, url)


async def downgrade_base_async(url: str | None = None) -> None:
    """Revert migrations from inside an already-running asyncio loop."""
    await asyncio.to_thread(downgrade_base, url)
