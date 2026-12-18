# -*- coding: utf-8 -*-
"""Workbench 自有 B10 消息操作 API（/wb/v1/sessions/{sid}/messages/{mid}/*）。

包括：
- 重新生成助手回复（regenerate）；
- 编辑用户消息并重发（edit-resend）；
- 消息反馈（feedback，写入 message.metadata.feedback）。
会话/消息均按当前用户 + agent_id 归属校验，越权统一按未找到处理。
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status

from agentscope.app.deps import (
    get_chat_service,
    get_current_user_id,
    get_message_bus,
    get_storage,
)
from agentscope.app.message_bus import MessageBus
from agentscope.app.storage import StorageBase

from ..contracts import (
    EditResendRequest,
    FeedbackRequest,
    FeedbackResponse,
    MessageOpResponse,
)
from ..services.messages import MessageOperationError, MessageOpsService

messages_router = APIRouter(tags=["workbench-messages"])


def _raise_message_op(exc: MessageOperationError) -> None:
    """把服务层领域异常转换为 HTTP 异常（保留状态码与错误码）。"""
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@messages_router.post(
    "/sessions/{session_id}/messages/{message_id}/regenerate",
    response_model=MessageOpResponse,
    summary="重新生成助手回复",
)
async def regenerate_message(
    session_id: str,
    message_id: str,
    agent_id: str = Query(description="会话所属员工 ID"),
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
    message_bus: MessageBus = Depends(get_message_bus),
    chat_service=Depends(get_chat_service),
) -> MessageOpResponse:
    """删除目标助手消息及之后消息，截断会话状态后复用 ChatService 重新生成。"""
    service = MessageOpsService(storage, message_bus, chat_service)
    try:
        return await service.regenerate(user_id, agent_id, session_id, message_id)
    except MessageOperationError as exc:
        _raise_message_op(exc)


@messages_router.post(
    "/sessions/{session_id}/messages/{message_id}/edit-resend",
    response_model=MessageOpResponse,
    summary="编辑用户消息并重发",
)
async def edit_resend_message(
    session_id: str,
    message_id: str,
    body: EditResendRequest,
    agent_id: str = Query(description="会话所属员工 ID"),
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
    message_bus: MessageBus = Depends(get_message_bus),
    chat_service=Depends(get_chat_service),
) -> MessageOpResponse:
    """更新用户消息文本、删除其后消息并重新触发生成。"""
    service = MessageOpsService(storage, message_bus, chat_service)
    try:
        return await service.edit_resend(
            user_id,
            agent_id,
            session_id,
            message_id,
            body.text,
        )
    except MessageOperationError as exc:
        _raise_message_op(exc)


@messages_router.patch(
    "/sessions/{session_id}/messages/{message_id}/feedback",
    response_model=FeedbackResponse,
    summary="设置或清除消息反馈",
)
async def set_message_feedback(
    session_id: str,
    message_id: str,
    body: FeedbackRequest,
    agent_id: str = Query(description="会话所属员工 ID"),
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
) -> FeedbackResponse:
    """value=up/down 写入 metadata.feedback，value=null 清除该字段。"""
    if body.value not in ("up", "down", None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="invalid_feedback_value",
        )
    # 先校验会话归属，再查消息，避免跨用户探测消息 ID
    session = await storage.get_session(user_id, agent_id, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session '{session_id}' not found.",
        )
    message = await storage.get_message(user_id, session_id, message_id)
    if message is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="message_not_found",
        )
    # 深拷贝后改写 metadata，避免原地修改缓存/上下文中的消息对象
    updated = message.model_copy(deep=True)
    metadata = dict(updated.metadata or {})
    if body.value is None:
        metadata.pop("feedback", None)
    else:
        metadata["feedback"] = body.value
    updated.metadata = metadata
    await storage.upsert_message(user_id, session_id, updated)
    return FeedbackResponse(value=body.value)
