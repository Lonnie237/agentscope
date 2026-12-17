# -*- coding: utf-8 -*-
"""Workbench-owned memory repository (Redis-backed, provider-swappable).

Keys live in the workbench namespace so AgentScope storage internals stay
untouched and a future external memory service can replace this adapter.
"""
import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

_DOC_KEY = "agentscope:workbench:memory:{org_id}:{user_id}:{entry_id}"
_INDEX_KEY = "agentscope:workbench:memory_index:{org_id}:{user_id}"
# Fallback for storage backends without a Redis client (e.g. test fakes).
_MEMORY: dict[str, dict[str, Any]] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _redis_client(storage: Any):
    getter = getattr(storage, "get_client", None)
    if getter is None:
        return None
    try:
        return getter()
    except Exception:
        return None


class MemoryRepository:
    """Persistence for memory entries scoped by org and owner."""

    def __init__(self, storage: Any) -> None:
        self._storage = storage

    async def list(
        self,
        org_id: str,
        user_id: str,
        scope: str | None = None,
        agent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        client = _redis_client(self._storage)
        if client is None:
            records = [
                item
                for key, item in _MEMORY.items()
                if key.startswith(f"{org_id}:{user_id}:")
            ]
        else:
            ids = await client.smembers(_INDEX_KEY.format(org_id=org_id, user_id=user_id))
            records = []
            for entry_id in ids:
                raw = await client.get(
                    _DOC_KEY.format(org_id=org_id, user_id=user_id, entry_id=entry_id),
                )
                if raw:
                    records.append(json.loads(raw))
        items = [
            item
            for item in records
            if item.get("status", "active") != "deleted"
            and (not scope or item.get("scope") == scope)
            and (scope != "agent" or item.get("agent_id") == agent_id)
        ]
        items.sort(key=lambda item: item.get("created_at", ""), reverse=True)
        return items

    async def create(self, org_id: str, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        entry_id = f"mem-{uuid4().hex[:16]}"
        record = {
            "id": entry_id,
            "org_id": org_id,
            "owner_id": user_id,
            "scope": data["scope"],
            "agent_id": data.get("agent_id"),
            "content": data["content"],
            "source": data["source"],
            "source_session_id": data.get("source_session_id"),
            "source_message_id": data.get("source_message_id"),
            "status": "active",
            "created_at": now,
            "updated_at": now,
        }
        client = _redis_client(self._storage)
        if client is None:
            _MEMORY[f"{org_id}:{user_id}:{entry_id}"] = record
            return record
        await client.set(
            _DOC_KEY.format(org_id=org_id, user_id=user_id, entry_id=entry_id),
            json.dumps(record, ensure_ascii=False),
        )
        await client.sadd(_INDEX_KEY.format(org_id=org_id, user_id=user_id), entry_id)
        return record

    async def get(self, org_id: str, user_id: str, entry_id: str) -> dict[str, Any] | None:
        client = _redis_client(self._storage)
        if client is None:
            return _MEMORY.get(f"{org_id}:{user_id}:{entry_id}")
        raw = await client.get(
            _DOC_KEY.format(org_id=org_id, user_id=user_id, entry_id=entry_id),
        )
        return json.loads(raw) if raw else None

    async def save(self, org_id: str, user_id: str, record: dict[str, Any]) -> dict[str, Any]:
        record["updated_at"] = _now()
        client = _redis_client(self._storage)
        if client is None:
            _MEMORY[f"{org_id}:{user_id}:{record['id']}"] = record
            return record
        await client.set(
            _DOC_KEY.format(org_id=org_id, user_id=user_id, entry_id=record["id"]),
            json.dumps(record, ensure_ascii=False),
        )
        return record
