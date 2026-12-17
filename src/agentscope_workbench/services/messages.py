# -*- coding: utf-8 -*-
"""Workbench-owned B10 message operations: regenerate and edit-resend."""
from typing import Any

from agentscope.message import Msg, TextBlock
from agentscope.app.message_bus import MessageBus, MessageBusKeys

from ..contracts import MessageOpResponse


class MessageOperationError(Exception):
    """Domain error carrying an HTTP status and detail code."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def _collect_messages(storage: Any, user_id: str, session_id: str) -> list[Msg]:
    pages: list[list[Msg]] = []
    cursor: str | None = None
    while True:
        page, has_more = await storage.list_messages(
            user_id,
            session_id,
            limit=200,
            before=cursor,
        )
        pages.append(page)
        if not has_more or not page:
            break
        cursor = page[0].id
    return [msg for page in reversed(pages) for msg in page]


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class MessageOpsService:
    """Service for message regenerate / edit-resend operations."""

    def __init__(self, storage: Any, message_bus: MessageBus, chat_service: Any) -> None:
        self._storage = storage
        self._message_bus = message_bus
        self._chat_service = chat_service

    async def _load_session(self, user_id: str, agent_id: str, session_id: str) -> Any:
        session = await self._storage.get_session(user_id, agent_id, session_id)
        if session is None:
            raise MessageOperationError(404, f"Session '{session_id}' not found.")
        return session

    async def _ensure_idle(self, session_id: str) -> None:
        if await self._message_bus.is_locked(MessageBusKeys.session_lock(session_id)):
            raise MessageOperationError(409, "session_running")

    async def _save_truncated_state(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        session: Any,
        excluded_ids: set[str],
    ) -> None:
        state = session.state.model_copy(deep=True)
        state.context = [msg for msg in state.context if msg.id not in excluded_ids]
        state.reply_context = state.reply_context.__class__()
        await self._storage.update_session_state(user_id, agent_id, session_id, state)

    async def _run_and_find_reply(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        input_msg: Msg,
    ) -> str:
        await self._chat_service.run(
            user_id=user_id,
            session_id=session_id,
            agent_id=agent_id,
            input_msg=input_msg,
            input_persisted=True,
        )
        messages = await _collect_messages(self._storage, user_id, session_id)
        for msg in reversed(messages):
            if msg.role == "assistant":
                return msg.id
        raise MessageOperationError(502, "chat_run_failed")

    async def regenerate(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        message_id: str,
    ) -> MessageOpResponse:
        session = await self._load_session(user_id, agent_id, session_id)
        await self._ensure_idle(session_id)
        if session.config.chat_model_config is None:
            raise MessageOperationError(422, "chat_model_not_configured")
        messages = await _collect_messages(self._storage, user_id, session_id)
        index = next((i for i, m in enumerate(messages) if m.id == message_id), -1)
        if index < 0:
            raise MessageOperationError(404, "message_not_found")
        target = messages[index]
        if target.role != "assistant":
            raise MessageOperationError(422, "only_assistant_message_can_regenerate")
        previous_user = next(
            (m for m in reversed(messages[:index]) if m.role == "user"),
            None,
        )
        if previous_user is None:
            raise MessageOperationError(422, "previous_user_message_required")

        removed = messages[index:]
        for msg in removed:
            await self._storage.delete_message(user_id, session_id, msg.id)
        excluded = {m.id for m in removed} | {previous_user.id}
        await self._save_truncated_state(
            user_id,
            agent_id,
            session_id,
            session,
            excluded,
        )
        reply_id = await self._run_and_find_reply(
            user_id,
            agent_id,
            session_id,
            previous_user.model_copy(deep=True),
        )
        return MessageOpResponse(ok=True, reply_id=reply_id)

    async def edit_resend(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        message_id: str,
        text: str,
    ) -> MessageOpResponse:
        if not text.strip():
            raise MessageOperationError(422, "text_required")
        session = await self._load_session(user_id, agent_id, session_id)
        await self._ensure_idle(session_id)
        if session.config.chat_model_config is None:
            raise MessageOperationError(422, "chat_model_not_configured")
        messages = await _collect_messages(self._storage, user_id, session_id)
        index = next((i for i, m in enumerate(messages) if m.id == message_id), -1)
        if index < 0:
            raise MessageOperationError(404, "message_not_found")
        target = messages[index]
        if target.role != "user":
            raise MessageOperationError(422, "only_user_message_can_edit")

        removed_after = messages[index + 1 :]
        for msg in removed_after:
            await self._storage.delete_message(user_id, session_id, msg.id)

        now = _now()
        edited = target.model_copy(deep=True)
        edited_blocks = [TextBlock(text=text.strip())]
        edited_blocks.extend(
            block for block in edited.content if getattr(block, "type", None) != "text"
        )
        edited.content = edited_blocks
        edited.finished_at = now
        await self._storage.upsert_message(user_id, session_id, edited)
        await self._save_truncated_state(
            user_id,
            agent_id,
            session_id,
            session,
            {target.id} | {m.id for m in removed_after},
        )
        reply_id = await self._run_and_find_reply(
            user_id,
            agent_id,
            session_id,
            edited.model_copy(deep=True),
        )
        return MessageOpResponse(ok=True, reply_id=reply_id)
