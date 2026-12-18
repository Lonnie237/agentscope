# -*- coding: utf-8 -*-
"""Workbench-owned B5 memory API (/wb/v1/memory)."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from agentscope.app.deps import get_current_user_id, get_storage
from agentscope.app.storage import StorageBase

from ..contracts import (
    CreateMemoryRequest,
    MemoryEntryResponse,
    MemoryListResponse,
    UpdateMemoryRequest,
)
from ..db.runtime import get_workbench_db
from ..security import DEFAULT_ORG_ID, identity_from_headers
from ..services.memory import MemoryService

memory_router = APIRouter(tags=["workbench-memory"])


def _org_id(request: Request) -> str:
    identity = identity_from_headers(request.headers)
    return str(identity["org_id"]) if identity else DEFAULT_ORG_ID


@memory_router.get(
    "/memory",
    response_model=MemoryListResponse,
    summary="List active memory entries",
)
async def list_memory(
    request: Request,
    scope: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> MemoryListResponse:
    if scope is not None and scope not in ("user", "agent"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="invalid_memory_scope",
        )
    if scope == "agent" and not agent_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="agent_id_required",
        )
    service = MemoryService(db)
    items = await service.list(_org_id(request), user_id, scope=scope, agent_id=agent_id)
    return MemoryListResponse(items=items)


@memory_router.post(
    "/memory",
    response_model=MemoryEntryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a memory entry",
)
async def create_memory(
    request: Request,
    body: CreateMemoryRequest,
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
    db=Depends(get_workbench_db),
) -> MemoryEntryResponse:
    content = body.content.strip()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="memory_content_required",
        )
    if body.scope not in ("user", "agent"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="invalid_memory_scope",
        )
    agent_id = body.agent_id
    if body.scope == "agent":
        if not agent_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="agent_id_required",
            )
        agent = await storage.get_agent(user_id, agent_id)
        if agent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="agent_not_found",
            )
    service = MemoryService(db)
    record = await service.create(
        _org_id(request),
        user_id,
        body.model_dump(),
        content,
        agent_id,
    )
    return MemoryEntryResponse.model_validate(record)


@memory_router.patch(
    "/memory/{entry_id}",
    response_model=MemoryEntryResponse,
    summary="Update or restore a memory entry",
)
async def update_memory(
    entry_id: str,
    request: Request,
    body: UpdateMemoryRequest,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> MemoryEntryResponse:
    patch: dict[str, str] = {}
    if body.content is not None:
        content = body.content.strip()
        if not content:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="memory_content_required",
            )
        patch["content"] = content
    if body.status is not None:
        if body.status not in ("active", "deleted"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="invalid_memory_status",
            )
        patch["status"] = body.status
    service = MemoryService(db)
    record = await service.update(_org_id(request), user_id, entry_id, patch)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="memory_not_found",
        )
    return MemoryEntryResponse.model_validate(record)


@memory_router.delete(
    "/memory/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Soft delete a memory entry",
)
async def delete_memory(
    entry_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> None:
    service = MemoryService(db)
    deleted = await service.soft_delete(_org_id(request), user_id, entry_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="memory_not_found",
        )
