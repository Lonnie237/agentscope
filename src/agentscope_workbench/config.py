# -*- coding: utf-8 -*-
"""Workbench configuration and data-layout paths."""
from dataclasses import dataclass
import os
from pathlib import Path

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
