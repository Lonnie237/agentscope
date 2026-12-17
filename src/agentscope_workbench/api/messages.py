# -*- coding: utf-8 -*-
"""Workbench-owned B10 message operations (/wb/v1/sessions/.../messages/...)."""
from fastapi import APIRouter, Depends, HTTPException, Query, status

from agentscope.app.deps import get_current_user_id, get_storage
from agentscope.app.storage import StorageBase

from ..contracts import FeedbackRequest, FeedbackResponse

messages_router = APIRouter(tags=["workbench-messages"])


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
