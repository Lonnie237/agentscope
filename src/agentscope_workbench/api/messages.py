# -*- coding: utf-8 -*-
"""Workbench-owned B10 message operations (/wb/v1/sessions/.../messages/...)."""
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
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@messages_router.post(
    "/sessions/{session_id}/messages/{message_id}/regenerate",
    response_model=MessageOpResponse,
    summary="Regenerate an assistant reply in place",
)
async def regenerate_message(
    session_id: str,
    message_id: str,
    agent_id: str = Query(description="Agent the session belongs to."),
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
    message_bus: MessageBus = Depends(get_message_bus),
    chat_service=Depends(get_chat_service),
) -> MessageOpResponse:
    service = MessageOpsService(storage, message_bus, chat_service)
    try:
        return await service.regenerate(user_id, agent_id, session_id, message_id)
    except MessageOperationError as exc:
        _raise_message_op(exc)


@messages_router.post(
    "/sessions/{session_id}/messages/{message_id}/edit-resend",
    response_model=MessageOpResponse,
    summary="Edit a user message and regenerate from it",
)
async def edit_resend_message(
    session_id: str,
    message_id: str,
    body: EditResendRequest,
    agent_id: str = Query(description="Agent the session belongs to."),
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
    message_bus: MessageBus = Depends(get_message_bus),
    chat_service=Depends(get_chat_service),
) -> MessageOpResponse:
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
    summary="Set or clear feedback on a persisted message",
)
async def set_message_feedback(
    session_id: str,
    message_id: str,
    body: FeedbackRequest,
    agent_id: str = Query(description="Agent the session belongs to."),
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
) -> FeedbackResponse:
    if body.value not in ("up", "down", None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="invalid_feedback_value",
        )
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
    updated = message.model_copy(deep=True)
    metadata = dict(updated.metadata or {})
    if body.value is None:
        metadata.pop("feedback", None)
    else:
        metadata["feedback"] = body.value
    updated.metadata = metadata
    await storage.upsert_message(user_id, session_id, updated)
    return FeedbackResponse(value=body.value)
