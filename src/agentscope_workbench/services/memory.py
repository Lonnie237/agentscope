# -*- coding: utf-8 -*-
"""Workbench-owned memory domain services."""
from datetime import datetime, timezone
from typing import Any

from ..repositories.sql import SqlMemoryRepository


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def build_entry_payload(
    body: dict[str, Any],
    content: str,
    agent_id: str | None,
) -> dict[str, Any]:
    """Normalize create input into repository fields."""
    session_id = body.get("source_session_id")
    source = (
        f"会话 · {str(session_id)[:12]}" if session_id else f"手动添加 · {_today()}"
    )
    return {
        "scope": body["scope"],
        "agent_id": agent_id if body["scope"] == "agent" else None,
        "content": content,
        "source": source,
        "source_session_id": session_id if isinstance(session_id, str) else None,
        "source_message_id": (
            body.get("source_message_id")
            if isinstance(body.get("source_message_id"), str)
            else None
        ),
    }


class MemoryService:
    """Application service for user/agent layered memory."""

    def __init__(self, session_factory: Any) -> None:
        self._repo = SqlMemoryRepository(session_factory)

    async def list(
        self,
        org_id: str,
        user_id: str,
        scope: str | None = None,
        agent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        return await self._repo.list(org_id, user_id, scope=scope, agent_id=agent_id)

    async def create(
        self,
        org_id: str,
        user_id: str,
        body: dict[str, Any],
        content: str,
        agent_id: str | None,
    ) -> dict[str, Any]:
        payload = build_entry_payload(body, content, agent_id)
        return await self._repo.create(org_id, user_id, payload)

    async def update(
        self,
        org_id: str,
        user_id: str,
        entry_id: str,
        patch: dict[str, Any],
    ) -> dict[str, Any] | None:
        record = await self._repo.get(org_id, user_id, entry_id)
        if record is None:
            return None
        if "content" in patch:
            record["content"] = patch["content"]
        if "status" in patch:
            record["status"] = patch["status"]
        return await self._repo.save(org_id, user_id, record)

    async def soft_delete(
        self,
        org_id: str,
        user_id: str,
        entry_id: str,
    ) -> bool:
        record = await self._repo.get(org_id, user_id, entry_id)
        if record is None:
            return False
        record["status"] = "deleted"
        await self._repo.save(org_id, user_id, record)
        return True
