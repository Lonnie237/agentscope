# -*- coding: utf-8 -*-
"""Fork extension: session cloning.

Implements ``POST /sessions/{id}/clone`` (spec B1) as a standalone
router. The only upstream touchpoint is the registration line in
``_app.py``.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from ..._utils._common import _generate_id
from ...message import Msg
from ..deps import get_current_user_id, get_message_bus, get_storage
from ..message_bus import MessageBus, MessageBusKeys
from ..storage import SessionNaming, StorageBase

ext_session_router = APIRouter(tags=["extensions"])

_PAGE_SIZE = 200


class CloneSessionRequest(BaseModel):
    """Body for ``POST /sessions/{id}/clone``."""

    up_to_message_id: str | None = Field(
        default=None,
        description=(
            "Copy history up to and including this message. Omit to "
            "clone the whole session."
        ),
    )
    name: str | None = Field(
        default=None,
        description=(
            "Display name for the copy; defaults to '<source> (副本)'."
        ),
    )


class CloneSessionResponse(BaseModel):
    """The created clone."""

    session_id: str
    created_at: datetime
    source_session_id: str
    message_count: int


async def _collect_messages(
    storage: StorageBase,
    user_id: str,
    session_id: str,
    up_to_message_id: str | None,
) -> list[Msg] | None:
    """Page the transcript backwards, then return it chronologically.

    ``None`` means ``up_to_message_id`` was given but not found.
    """
    pages: list[list[Msg]] = []
    cursor: str | None = None
    while True:
        page, has_more = await storage.list_messages(
            user_id,
            session_id,
            limit=_PAGE_SIZE,
            before=cursor,
        )
        if up_to_message_id is not None:
            ids = [msg.id for msg in page]
            if up_to_message_id in ids:
                pages.append(page[: ids.index(up_to_message_id) + 1])
                break
        pages.append(page)
        if not has_more or not page:
            if up_to_message_id is not None:
                return None
            break
        cursor = page[0].id
    return [msg for page in reversed(pages) for msg in page]


@ext_session_router.post(
    "/sessions/{session_id}/clone",
    response_model=CloneSessionResponse,
    summary="Clone a session, optionally truncated at a message",
)
async def clone_session(
    session_id: str,
    body: CloneSessionRequest | None = None,
    agent_id: str = Query(description="Agent the session belongs to."),
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
    message_bus: MessageBus = Depends(get_message_bus),
) -> CloneSessionResponse:
    """Copy a session into an independent one (spec B1).

    Copies the transcript, agent memory (optionally truncated at
    ``up_to_message_id``) and the replay cursor. Run state and the
    pending queue stay with the source: a source that is running is
    rejected with 409 instead of being stopped.
    """
    body = body or CloneSessionRequest()

    source = await storage.get_session(user_id, agent_id, session_id)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session '{session_id}' not found.",
        )
    if await message_bus.is_locked(
        MessageBusKeys.session_lock(session_id),
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="session_running",
        )

    messages = await _collect_messages(
        storage,
        user_id,
        session_id,
        body.up_to_message_id,
    )
    if messages is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Message '{body.up_to_message_id}' not found.",
        )

    new_id = _generate_id()
    config = source.config.model_copy(deep=True)
    config.name = body.name or f"{source.config.name} (副本)"
    config.naming = SessionNaming(auto=False)

    # Copy agent memory too, so the next turn continues the conversation.
    # A truncated clone keeps only the context of the copied messages.
    state = source.state.model_copy(deep=True)
    state.session_id = new_id
    if body.up_to_message_id is not None:
        kept = {msg.id for msg in messages}
        state.context = [msg for msg in state.context if msg.id in kept]

    record = await storage.upsert_session(
        user_id=user_id,
        agent_id=source.agent_id,
        config=config,
        state=state,
        session_id=new_id,
    )
    for msg in messages:
        await storage.upsert_message(user_id, new_id, msg)

    # Carry the replay cursor over so the clone starts where the source
    # stood instead of replaying the source's event log.
    cursor = await message_bus.registry_get(
        MessageBusKeys.session_event_checkpoint(session_id),
        MessageBusKeys.SESSION_EVENT_CURSOR_FIELD,
    )
    if cursor is not None:
        await message_bus.registry_set(
            MessageBusKeys.session_event_checkpoint(new_id),
            MessageBusKeys.SESSION_EVENT_CURSOR_FIELD,
            cursor,
        )

    if source.current_agent_id is not None:
        await storage.set_session_current_agent_id(
            user_id,
            new_id,
            source.current_agent_id,
        )
        record.current_agent_id = source.current_agent_id

    return CloneSessionResponse(
        session_id=record.id,
        created_at=record.created_at,
        source_session_id=source.id,
        message_count=len(messages),
    )
