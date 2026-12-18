# -*- coding: utf-8 -*-
"""Workbench 自有 B5 分层记忆 API（/wb/v1/memory）。

- scope=user 为用户级记忆；scope=agent 必须带 agent_id 且校验该员工归属当前用户；
- 列表过滤已删除记录；PATCH 可改内容或恢复 active；DELETE 为软删。
"""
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
    """解析调用方组织 ID（token/请求头），缺失时使用默认组织。"""
    identity = identity_from_headers(request.headers)
    return str(identity["org_id"]) if identity else DEFAULT_ORG_ID


@memory_router.get(
    "/memory",
    response_model=MemoryListResponse,
    summary="列出有效记忆条目",
)
async def list_memory(
    request: Request,
    scope: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> MemoryListResponse:
    """按可选 scope / agent_id 过滤，仅返回当前用户未删除的记忆。"""
    if scope is not None and scope not in ("user", "agent"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="invalid_memory_scope",
        )
    # 员工级记忆必须指定 agent_id，避免列出范围不明确的数据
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
    summary="创建记忆条目",
)
async def create_memory(
    request: Request,
    body: CreateMemoryRequest,
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
    db=Depends(get_workbench_db),
) -> MemoryEntryResponse:
    """校验内容/范围/员工归属后创建记忆条目。"""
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
        # 员工级记忆必须绑定当前用户自己的员工，避免越权绑定他人资源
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
    summary="修改或恢复记忆条目",
)
async def update_memory(
    entry_id: str,
    request: Request,
    body: UpdateMemoryRequest,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> MemoryEntryResponse:
    """支持改内容（不可为空）与改状态（active 恢复 / deleted 软删）。"""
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
    summary="软删除记忆条目",
)
async def delete_memory(
    entry_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> None:
    """把记录状态置为 deleted，后续可通过 PATCH status=active 恢复。"""
    service = MemoryService(db)
    deleted = await service.soft_delete(_org_id(request), user_id, entry_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="memory_not_found",
        )
