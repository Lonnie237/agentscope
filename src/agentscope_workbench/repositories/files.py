# -*- coding: utf-8 -*-
"""Workbench file store abstraction and metadata repository.

Bytes live behind :class:`FileStore` (local filesystem now, object storage
later); metadata lives in the workbench Redis namespace keyed by org/user.
"""
import abc
import json
from pathlib import Path
from typing import Any

_DOC_KEY = "agentscope:workbench:files:{org_id}:{user_id}:{file_id}"
_INDEX_KEY = "agentscope:workbench:file_index:{org_id}:{user_id}"
_FILES: dict[str, dict[str, Any]] = {}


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


def _redis_client(storage: Any):
    getter = getattr(storage, "get_client", None)
    if getter is None:
        return None
    try:
        return getter()
    except Exception:
        return None


class FileRepository:
    """Redis metadata store for workbench files."""

    def __init__(self, storage: Any) -> None:
        self._storage = storage

    async def save(self, org_id: str, user_id: str, record: dict[str, Any]) -> dict[str, Any]:
        client = _redis_client(self._storage)
        if client is None:
            _FILES[f"{org_id}:{user_id}:{record['id']}"] = record
            return record
        await client.set(
            _DOC_KEY.format(org_id=org_id, user_id=user_id, file_id=record["id"]),
            json.dumps(record, ensure_ascii=False),
        )
        await client.sadd(_INDEX_KEY.format(org_id=org_id, user_id=user_id), record["id"])
        return record

    async def get(self, org_id: str, user_id: str, file_id: str) -> dict[str, Any] | None:
        client = _redis_client(self._storage)
        if client is None:
            return _FILES.get(f"{org_id}:{user_id}:{file_id}")
        raw = await client.get(
            _DOC_KEY.format(org_id=org_id, user_id=user_id, file_id=file_id),
        )
        return json.loads(raw) if raw else None

    async def list(self, org_id: str, user_id: str) -> list[dict[str, Any]]:
        client = _redis_client(self._storage)
        if client is None:
            records = [
                item
                for key, item in _FILES.items()
                if key.startswith(f"{org_id}:{user_id}:")
            ]
        else:
            ids = await client.smembers(_INDEX_KEY.format(org_id=org_id, user_id=user_id))
            records = []
            for file_id in ids:
                raw = await client.get(
                    _DOC_KEY.format(org_id=org_id, user_id=user_id, file_id=file_id),
                )
                if raw:
                    records.append(json.loads(raw))
        items = [item for item in records if item.get("status", "active") != "deleted"]
        items.sort(key=lambda item: item.get("created_at", ""), reverse=True)
        return items
