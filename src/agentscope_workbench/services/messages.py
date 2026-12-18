# -*- coding: utf-8 -*-
"""Workbench 自有 B10 消息操作服务：重新生成与编辑重发。

流程约束：
- 会话必须属于当前用户与 agent_id，且当前未处于运行中（消息总线 session 锁）；
- 会话必须已配置 chat_model_config；
- 操作会删除目标消息之后的历史、截断会话 state.context 与 reply_context，
  再复用 ChatService 生成新回复；当前为同步执行（长回复会占用请求）。
"""
from typing import Any

from agentscope.message import Msg, TextBlock
from agentscope.app.message_bus import MessageBus, MessageBusKeys

from ..contracts import MessageOpResponse


class MessageOperationError(Exception):
    """消息操作领域错误，携带 HTTP 状态码与错误码 detail。"""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def _collect_messages(storage: Any, user_id: str, session_id: str) -> list[Msg]:
    """按分页倒序拉取并合并为按时间正序排列的完整消息列表。"""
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
        # 没有更多或返回空页即停止，避免游标异常时死循环
        if not has_more or not page:
            break
        cursor = page[0].id
    return [msg for page in reversed(pages) for msg in page]


def _now() -> str:
    """返回 UTC ISO 时间字符串（Z 结尾）。"""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class MessageOpsService:
    """消息重新生成 / 编辑重发应用服务。"""

    def __init__(self, storage: Any, message_bus: MessageBus, chat_service: Any) -> None:
        self._storage = storage
        self._message_bus = message_bus
        self._chat_service = chat_service

    async def _load_session(self, user_id: str, agent_id: str, session_id: str) -> Any:
        """按用户 + 员工归属读取会话；不存在按 404 处理。"""
        session = await self._storage.get_session(user_id, agent_id, session_id)
        if session is None:
            raise MessageOperationError(404, f"Session '{session_id}' not found.")
        return session

    async def _ensure_idle(self, session_id: str) -> None:
        """会话运行中时拒绝消息操作，避免与流式生成冲突（409 session_running）。"""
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
        """按需移除上下文中的指定消息并清空 reply_context，再回写会话状态。"""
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
        """复用 ChatService 执行一次对话，并返回最新助手消息 ID。"""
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
        """重新生成助手回复：删除目标及之后消息，保留上一条用户消息重跑。"""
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
        # 找到该助手回复对应的上一条用户消息作为重跑输入
        previous_user = next(
            (m for m in reversed(messages[:index]) if m.role == "user"),
            None,
        )
        if previous_user is None:
            raise MessageOperationError(422, "previous_user_message_required")

        # 删除目标助手回复及之后的所有消息
        removed = messages[index:]
        for msg in removed:
            await self._storage.delete_message(user_id, session_id, msg.id)
        # 上下文中同时剔除被删消息与待重跑的用户消息，避免重复注入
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
        """编辑用户消息文本，删除其后历史并重新生成助手回复。"""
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

        # 删除待编辑用户消息之后的全部历史
        removed_after = messages[index + 1 :]
        for msg in removed_after:
            await self._storage.delete_message(user_id, session_id, msg.id)

        # 保留非文本块（如附件/多模态块），只替换第一个文本块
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
