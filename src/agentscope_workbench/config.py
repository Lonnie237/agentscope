# -*- coding: utf-8 -*-
"""Workbench configuration and data-layout paths."""
from dataclasses import dataclass
import os
from pathlib import Path

from .db_url import normalize_database_url

SERVICE_NAME = "agentscope-workbench"
API_VERSION = "v1"
API_PREFIX = f"/wb/{API_VERSION}"

_DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "var" / "workbench"


@dataclass(frozen=True)
class WorkbenchPaths:
    """Physical storage roots derived from ``WORKBENCH_DATA_DIR``."""

    root: Path

    @property
    def files(self) -> Path:
        return self.root / "files"

    @property
    def exports(self) -> Path:
        return self.root / "exports"

    @property
    def agentscope_workspaces(self) -> Path:
        return self.root / "agentscope" / "workspaces"

    @property
    def tmp(self) -> Path:
        return self.root / "tmp"

    def ensure(self) -> "WorkbenchPaths":
        for path in (
            self.root,
            self.files,
            self.exports,
            self.agentscope_workspaces,
            self.tmp,
        ):
            path.mkdir(parents=True, exist_ok=True)
        return self


def get_workbench_paths(data_dir: str | os.PathLike[str] | None = None) -> WorkbenchPaths:
    """Resolve workbench data roots from an explicit dir or env."""
    configured = data_dir or os.getenv("WORKBENCH_DATA_DIR")
    root = Path(configured).expanduser() if configured else _DEFAULT_DATA_DIR
    return WorkbenchPaths(root=root.resolve())


def get_database_url(data_dir: str | os.PathLike[str] | None = None) -> str:
    """Resolve the Workbench SQL database URL.

    ``WORKBENCH_DATABASE_URL`` wins; otherwise a local SQLite database lives
    under the workbench data root (``var/workbench/workbench.db`` by default).
    """
    configured = os.getenv("WORKBENCH_DATABASE_URL", "").strip()
    if configured:
        return normalize_database_url(configured)
    paths = get_workbench_paths(data_dir).ensure()
    return f"sqlite+aiosqlite:///{paths.root.as_posix()}/workbench.db"


def get_cache_url() -> str:
    """Resolve the cache/lock backend URL (not a system of record)."""
    return os.getenv("WORKBENCH_CACHE_URL", "redis://localhost:6379/0")


def get_agentscope_database_url() -> str:
    """Resolve the SQL URL for AgentScope core storage.

    Defaults to the same database as Workbench. Workbench uses its own
    Alembic version table (``workbench_alembic_version``), so both
    migration histories can coexist in one physical database.
    """
    configured = os.getenv("AGENTSCOPE_DATABASE_URL", "").strip()
    if configured:
        return normalize_database_url(configured)
    return get_database_url()
