# -*- coding: utf-8 -*-
"""Workbench 分层记忆域服务（用户级 / 员工级）。

仓储为 SQL 真相库；本服务只负责把创建输入规范化（来源文案、关联会话/消息）
以及更新/软删的状态处理。
"""
from datetime import datetime, timezone
from typing import Any

from ..repositories.sql import SqlMemoryRepository


def _today() -> str:
    """返回 UTC 日期字符串，用于“手动添加”来源标记。"""
    return datetime.now(timezone.utc).date().isoformat()


def build_entry_payload(
    body: dict[str, Any],
    content: str,
    agent_id: str | None,
) -> dict[str, Any]:
    """把创建请求规范化为仓储字段：来源文案、员工绑定与关联 id。"""
    session_id = body.get("source_session_id")
    # 有会话来源时标记会话前缀；否则标记手动添加日期
    source = (
        f"会话 · {str(session_id)[:12]}" if session_id else f"手动添加 · {_today()}"
    )
    return {
        "scope": body["scope"],
        # 只有员工级记忆才保存 agent_id，用户级强制清空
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
    """用户级/员工级分层记忆应用服务。"""

    def __init__(self, session_factory: Any) -> None:
        self._repo = SqlMemoryRepository(session_factory)

    async def list(
        self,
        org_id: str,
        user_id: str,
        scope: str | None = None,
        agent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """按 org/user 隔离列出未删除记忆，可选按 scope 与 agent_id 过滤。"""
        return await self._repo.list(org_id, user_id, scope=scope, agent_id=agent_id)

    async def create(
        self,
        org_id: str,
        user_id: str,
        body: dict[str, Any],
        content: str,
        agent_id: str | None,
    ) -> dict[str, Any]:
        """规范化输入后创建记忆条目。"""
        payload = build_entry_payload(body, content, agent_id)
        return await self._repo.create(org_id, user_id, payload)

    async def update(
        self,
        org_id: str,
        user_id: str,
        entry_id: str,
        patch: dict[str, Any],
    ) -> dict[str, Any] | None:
        """局部更新内容或状态；记录不存在返回 None。"""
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
        """软删除记忆：状态置 deleted，记录保留以便恢复。"""
        record = await self._repo.get(org_id, user_id, entry_id)
        if record is None:
            return False
        record["status"] = "deleted"
        await self._repo.save(org_id, user_id, record)
        return True
