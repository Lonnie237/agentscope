# -*- coding: utf-8 -*-
"""Workbench file store abstraction (bytes layer)."""
import abc
from pathlib import Path


class FileStore(abc.ABC):
    """Provider port for binary file persistence."""

    @abc.abstractmethod
    def write(self, object_key: str, data: bytes) -> None:
        """Persist bytes under a logical object key."""

    @abc.abstractmethod
    def read(self, object_key: str) -> bytes:
        """Read bytes for a logical object key."""

    @abc.abstractmethod
    def delete(self, object_key: str) -> None:
        """Remove bytes for a logical object key."""


class LocalFileStore(FileStore):
    """Local filesystem implementation rooted under WORKBENCH_DATA_DIR/files."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, object_key: str) -> Path:
        key_path = Path(object_key)
        if key_path.is_absolute() or ".." in key_path.parts:
            raise ValueError("invalid_object_key")
        path = (self._root / key_path).resolve()
        if self._root not in path.parents:
            raise ValueError("invalid_object_key")
        return path

    def write(self, object_key: str, data: bytes) -> None:
        path = self._resolve(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_bytes(data)
        tmp.replace(path)

    def read(self, object_key: str) -> bytes:
        return self._resolve(object_key).read_bytes()

    def delete(self, object_key: str) -> None:
        path = self._resolve(object_key)
        path.unlink(missing_ok=True)
