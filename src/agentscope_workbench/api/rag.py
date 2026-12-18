# -*- coding: utf-8 -*-
"""Workbench 知识库 / RAG HTTP 接口（``/wb/v1/knowledge_bases`` 与 ``/wb/v1/rag``）。

设计说明：
- Workbench 自有路由先于上游知识库路由挂载，覆盖创建、列表、更新、删除、
  文档上传/删除/状态/原文下载等核心路径，用来强制写入归属元数据、隔离
  provider 边界并保证删除清理；
- 上游 ``knowledge_base_router`` 通过过滤后的 adapter 挂载，继续提供
  embedding_models、chunkers、search、download_token 等剩余能力；
- 所有实际知识库操作都经 ``RagProvider`` 端口转发，默认由
  ``AgentScopeRagProvider`` 兜底，方便后续替换外部 RAG 服务。
"""
from __future__ import annotations

from typing import Literal
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agentscope.app._router._media_types import INLINE_MEDIA_TYPES
from agentscope.app._router._schema import (
    CreateKnowledgeBaseRequest,
    CreateKnowledgeBaseResponse,
    KnowledgeDocumentView,
    ListKnowledgeDocumentStatusResponse,
    UpdateKnowledgeBaseRequest,
    UploadKnowledgeDocumentResponse,
)
from agentscope.app._service import KnowledgeBaseView, verify_download_token
from agentscope.app.deps import get_current_user_id, get_download_secret

from ..config import get_rag_settings
from ..db.runtime import get_workbench_db
from ..rag.agentscope_provider import AgentScopeRagProvider
from ..rag.maintenance import RagReconciliationService
from ..repositories.rag import SqlRagMappingRepository, SqlRagShareRepository
from ..repositories.sql import SqlUserRepository
from ..security import DEFAULT_ORG_ID, identity_from_headers, verify_token

rag_router = APIRouter(tags=["workbench-rag"])


class WorkbenchCreateKnowledgeBaseRequest(CreateKnowledgeBaseRequest):
    """创建知识库请求：在上游字段基础上增加 Workbench 归属字段。"""

    # scope=personal 时只允许 private；scope=org 时可见性可为 private 或 org
    scope: Literal["personal", "org"] = "personal"
    visibility: Literal["private", "org"] = "private"


class WorkbenchUpdateKnowledgeBaseRequest(UpdateKnowledgeBaseRequest):
    """更新知识库请求：可同时修改名称、描述以及归属可见性（仅 owner）。"""

    scope: Literal["personal", "org"] | None = None
    visibility: Literal["private", "org"] | None = None


class WorkbenchKnowledgeBaseView(KnowledgeBaseView):
    """知识库响应视图：在上游视图上补齐 Workbench 侧归属与 provider 信息。"""

    org_id: str = ""
    scope: str = "personal"
    visibility: str = "private"
    provider: str = "agentscope"
    # 前端只读提示需要展示所有者姓名；owner_id 仍只在服务端映射表中保留
    owner: str | None = None
    # 仅 owner 或管理员可管理归属与用户共享；协作者即使 editable=true 也不能改归属
    can_manage: bool = False
    # 是否为知识库所有者（用于区分 owner 与仅具备管理入口的管理员）
    is_owner: bool = False


class WorkbenchListKnowledgeBasesResponse(BaseModel):
    """知识库分页列表响应（带 Workbench 归属元数据）。"""

    knowledge_bases: list[WorkbenchKnowledgeBaseView]
    total: int
    page: int = 1
    page_size: int = 30


class RagMappingCounts(BaseModel):
    """Workbench 归属映射表中的 KB / 文档数量。"""

    knowledge_bases: int = 0
    documents: int = 0


class RagStatusResponse(BaseModel):
    """RAG 运行配置与映射状态（不返回 API Key 等敏感信息）。"""

    enabled: bool
    provider: str
    provider_supported: bool
    vector_mode: str
    qdrant_path: str | None = None
    qdrant_url: str | None = None
    blob_dir: str
    index_worker: bool
    upstream_available: bool
    mappings: RagMappingCounts = Field(default_factory=RagMappingCounts)


class KnowledgeBaseShareItem(BaseModel):
    """单条用户级共享授权（已补充用户姓名与岗位，便于前端展示）。"""

    user_id: str
    name: str
    title: str = ""
    permission: Literal["read", "edit"]


class KnowledgeBaseShareCandidate(BaseModel):
    """可被添加为协作者的同组织用户。"""

    id: str
    name: str
    title: str = ""


class KnowledgeBaseSharesResponse(BaseModel):
    """知识库归属与用户共享管理弹窗数据。"""

    knowledge_base_id: str
    owner_id: str | None = None
    owner: str | None = None
    scope: str = "personal"
    visibility: str = "private"
    can_manage: bool = False
    shares: list[KnowledgeBaseShareItem] = Field(default_factory=list)
    candidates: list[KnowledgeBaseShareCandidate] = Field(default_factory=list)


class SaveKnowledgeBaseShareRequest(BaseModel):
    """新增或调整用户级共享授权请求。"""

    user_id: str = Field(min_length=1, description="被授权用户 ID")
    permission: Literal["read", "edit"] = "read"


class AdminKnowledgeBaseAccessResponse(BaseModel):
    """管理员组织级发布/下架后的归属可见性结果。"""

    knowledge_base_id: str
    owner_id: str
    scope: str
    visibility: str


class RagReconcileResponse(BaseModel):
    """管理员对账/清理结果：修复的映射数量与清理的孤儿 blob 数量。"""

    removed_kb_mappings: int = 0
    removed_doc_mappings: int = 0
    restored_kb_mappings: int = 0
    restored_doc_mappings: int = 0
    removed_orphan_blobs: int = 0
    dangling_blob_refs: int = 0
    checked_knowledge_bases: int = 0
    checked_documents: int = 0


async def _is_admin(db, user_id: str) -> bool:
    """以账号表 role 为准判断管理员身份（避免只信任请求头）。"""
    user = await SqlUserRepository(db).get(user_id)
    return bool(user and user.get("role") == "admin")


async def get_rag_provider(request: Request) -> AgentScopeRagProvider:
    """解析当前生效的 RAG provider；未启用或不支持时直接返回 503。"""
    settings = get_rag_settings()
    if not settings.enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="rag_disabled",
        )
    if settings.provider != "agentscope":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"rag_provider_unavailable:{settings.provider}",
        )
    return AgentScopeRagProvider.from_request(request, settings)


def _validate_access(scope: str, visibility: str) -> None:
    """校验 scope 与 visibility 的合法组合，避免出现越权可见配置。"""
    if scope == "personal" and visibility != "private":
        raise HTTPException(
            status_code=422,
            detail="personal_scope_requires_private_visibility",
        )
    if visibility == "org" and scope != "org":
        raise HTTPException(
            status_code=422,
            detail="org_visibility_requires_org_scope",
        )


async def _caller_org(request: Request, user_id: str, db) -> str:
    """解析调用方所属组织：优先取账号表中的 org_id，其次回退到 token/默认组织。"""
    identity = identity_from_headers(request.headers)
    org_id = str(identity["org_id"]) if identity else DEFAULT_ORG_ID
    user = await SqlUserRepository(db).get(user_id)
    if user and user.get("org_id"):
        org_id = str(user["org_id"])
    return org_id


async def _enrich_view(
    view: KnowledgeBaseView,
    mapping: dict | None,
    *,
    org_id: str,
    owner: str | None = None,
    can_manage: bool = False,
    is_owner: bool = False,
) -> WorkbenchKnowledgeBaseView:
    """把 Workbench 归属映射合并进上游知识库视图；老数据无映射时按私有资源兜底。"""
    data = view.model_dump()
    # 上游模型把 owner_id 设为 exclude=True，这里校验子类模型时必须显式补回
    data["owner_id"] = mapping["owner_id"] if mapping else view.owner_id
    data["owner"] = owner
    data["can_manage"] = can_manage
    data["is_owner"] = is_owner
    if mapping:
        data.update(
            {
                "org_id": mapping["org_id"],
                "scope": mapping["scope"],
                "visibility": mapping["visibility"],
                "provider": mapping["provider"],
            }
        )
    else:
        data.update({"org_id": org_id, "scope": "personal", "visibility": "private"})
    return WorkbenchKnowledgeBaseView.model_validate(data)


@rag_router.get("/rag/status", response_model=RagStatusResponse, summary="查看 RAG 运行状态")
async def rag_status(request: Request, db=Depends(get_workbench_db)) -> RagStatusResponse:
    """返回当前 RAG provider、向量库/blob 持久化模式、索引 worker 与映射数量。"""
    settings = get_rag_settings()
    counts = await SqlRagMappingRepository(db).counts()
    return RagStatusResponse(
        enabled=settings.enabled,
        provider=settings.provider,
        provider_supported=settings.provider == "agentscope",
        vector_mode=settings.vector_mode,
        qdrant_path=str(settings.qdrant_path) if settings.qdrant_path else None,
        qdrant_url=settings.qdrant_url,
        blob_dir=str(settings.blob_dir),
        index_worker=settings.index_worker,
        upstream_available=getattr(request.app.state, "knowledge_base_service", None) is not None,
        mappings=RagMappingCounts(**counts),
    )


@rag_router.post(
    "/knowledge_bases/",
    response_model=CreateKnowledgeBaseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建知识库并写入归属映射",
)
async def create_knowledge_base(
    request: Request,
    body: WorkbenchCreateKnowledgeBaseRequest,
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> CreateKnowledgeBaseResponse:
    """先校验归属组合，再调用 provider 创建 KB，最后落 Workbench 归属映射。

    映射写入失败时尽力回滚上游 KB，避免出现“上游存在但 Workbench 无归属记录”的孤儿资源。
    """
    _validate_access(body.scope, body.visibility)
    record = await provider.create_knowledge_base(
        user_id=user_id,
        name=body.name,
        description=body.description,
        embedding_model_config=body.embedding_model_config,
        chunker_config=body.chunker_config,
    )
    try:
        await SqlRagMappingRepository(db).upsert_kb(
            {
                "id": record.id,
                "provider": provider.name,
                "provider_ref": record.id,
                "org_id": await _caller_org(request, user_id, db),
                "owner_id": user_id,
                "scope": body.scope,
                "visibility": body.visibility,
                "status": "active",
            }
        )
    except Exception:
        # 归属映射没写成功就回收刚创建的上游资源，保持两边一致
        try:
            await provider.delete_knowledge_base(
                user_id=user_id,
                knowledge_base_id=record.id,
            )
        except Exception:
            pass
        raise
    return CreateKnowledgeBaseResponse(knowledge_base_id=record.id)


@rag_router.get(
    "/knowledge_bases/",
    response_model=WorkbenchListKnowledgeBasesResponse,
    summary="列出可见知识库并补充归属元数据",
)
async def list_knowledge_bases(
    request: Request,
    id: str | None = Query(default=None),
    name: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=128),
    orderby: str = Query(default="create_time", pattern="^(create_time|update_time)$"),
    desc: bool = Query(default=True),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> WorkbenchListKnowledgeBasesResponse:
    """调用 provider 获取可见 KB（含同组织只读共享），再合并 Workbench 归属与 owner 姓名。"""
    views, total = await provider.list_knowledge_base_views(
        user_id,
        knowledge_base_id=id,
        name=name,
        page=page,
        page_size=page_size,
        orderby=orderby,
        desc=desc,
    )
    repo = SqlRagMappingRepository(db)
    org_id = await _caller_org(request, user_id, db)
    users = SqlUserRepository(db)
    admin = await _is_admin(db, user_id)
    enriched = []
    for view in views:
        mapping = await repo.get_kb(view.id)
        owner_id = mapping["owner_id"] if mapping else view.owner_id
        owner_record = await users.get(owner_id)
        enriched.append(
            await _enrich_view(
                view,
                mapping,
                org_id=org_id,
                owner=(owner_record or {}).get("name") or owner_id,
                # 仅 owner 或管理员可进入归属/共享管理；协作者只隐藏“共享”入口
                can_manage=(owner_id == user_id or admin),
                is_owner=(owner_id == user_id),
            )
        )
    return WorkbenchListKnowledgeBasesResponse(
        knowledge_bases=enriched,
        total=total,
        page=page,
        page_size=page_size,
    )


@rag_router.patch(
    "/knowledge_bases/{knowledge_base_id}",
    response_model=WorkbenchKnowledgeBaseView,
    summary="更新知识库信息与归属可见性",
)
async def update_knowledge_base(
    request: Request,
    body: WorkbenchUpdateKnowledgeBaseRequest,
    knowledge_base_id: str = Path(description="知识库 ID"),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> WorkbenchKnowledgeBaseView:
    """更新知识库信息与归属可见性。

    权限分层：
    - owner / 管理员可改名称、描述以及 scope/visibility；
    - 被授予 edit 权限的协作者只能改名称、描述（上游 provider 校验编辑权）；
    - 只读共享成员由上游 provider 返回 403。
    """
    repo = SqlRagMappingRepository(db)
    mapping = await repo.get_kb(knowledge_base_id)
    admin = await _is_admin(db, user_id)
    is_owner = mapping is None or mapping["owner_id"] == user_id
    wants_access_change = body.scope is not None or body.visibility is not None
    # 协作者不能改归属/可见性，也不能借 PATCH 越权；仅允许修改元数据
    if not is_owner and not admin and wants_access_change:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="knowledge_base_owner_required",
        )
    current_scope = mapping["scope"] if mapping else "personal"
    current_visibility = mapping["visibility"] if mapping else "private"
    next_scope = body.scope or current_scope
    next_visibility = body.visibility or current_visibility
    if is_owner or admin:
        _validate_access(next_scope, next_visibility)

    record = await provider.update_knowledge_base(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id,
        name=body.name,
        description=body.description,
    )
    if mapping is None:
        # 兼容迁移前创建的老 KB：首次更新时补建 Workbench 归属映射
        mapping = await repo.upsert_kb(
            {
                "id": knowledge_base_id,
                "provider": provider.name,
                "provider_ref": knowledge_base_id,
                "org_id": await _caller_org(request, user_id, db),
                "owner_id": user_id,
                "scope": next_scope,
                "visibility": next_visibility,
                "status": "active",
            }
        )
    elif is_owner or admin:
        mapping = await repo.update_kb(
            knowledge_base_id,
            scope=next_scope,
            visibility=next_visibility,
        ) or mapping
        # 文档归属跟随所属知识库同步变化，避免 KB 与文档映射权限不一致
        await repo.update_docs_access(
            knowledge_base_id,
            scope=next_scope,
            visibility=next_visibility,
        )

    views, _ = await provider.list_knowledge_base_views(
        user_id,
        knowledge_base_id=knowledge_base_id,
    )
    view = views[0] if views else KnowledgeBaseView.model_validate(
        {**record.model_dump(), "editable": True}
    )
    owner_record = await SqlUserRepository(db).get(mapping["owner_id"])
    return await _enrich_view(
        view,
        mapping,
        org_id=mapping["org_id"],
        owner=(owner_record or {}).get("name") or mapping["owner_id"],
        can_manage=(mapping["owner_id"] == user_id or admin),
        is_owner=(mapping["owner_id"] == user_id),
    )


@rag_router.delete(
    "/knowledge_bases/{knowledge_base_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除知识库及其 Workbench 归属映射",
)
async def delete_knowledge_base(
    knowledge_base_id: str = Path(description="知识库 ID"),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> None:
    """仅 owner 可删除知识库；先删上游资源，成功后级联清理归属映射、共享与文档映射。"""
    repo = SqlRagMappingRepository(db)
    mapping = await repo.get_kb(knowledge_base_id)
    if mapping is not None and mapping["owner_id"] != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="knowledge_base_owner_required",
        )
    await provider.delete_knowledge_base(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id,
    )
    await repo.delete_kb(knowledge_base_id)


async def _load_manageable_mapping(
    provider: AgentScopeRagProvider,
    repo: SqlRagMappingRepository,
    request: Request,
    db,
    *,
    knowledge_base_id: str,
    user_id: str,
    admin: bool,
) -> dict:
    """读取归属映射并校验共享管理权限；老 KB 无映射时由 owner 首次访问补建。"""
    mapping = await repo.get_kb(knowledge_base_id)
    if mapping is None:
        views, _ = await provider.list_knowledge_base_views(
            user_id,
            knowledge_base_id=knowledge_base_id,
        )
        if not views:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="knowledge_base_not_found",
            )
        mapping = await repo.upsert_kb(
            {
                "id": knowledge_base_id,
                "provider": provider.name,
                "provider_ref": knowledge_base_id,
                "org_id": await _caller_org(request, user_id, db),
                "owner_id": user_id,
                "scope": "personal",
                "visibility": "private",
                "status": "active",
            }
        )
    if mapping["owner_id"] != user_id and not admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="knowledge_base_owner_required",
        )
    return mapping


async def _shares_payload(
    db,
    mapping: dict,
    *,
    viewer_id: str,
    admin: bool,
) -> KnowledgeBaseSharesResponse:
    """组装共享管理弹窗数据：当前协作者 + 可添加的同组织候选用户。"""
    users_repo = SqlUserRepository(db)
    shares_repo = SqlRagShareRepository(db)
    share_rows = await shares_repo.list_for_kb(mapping["id"])
    shared_ids = {row["subject_id"] for row in share_rows}
    shares: list[KnowledgeBaseShareItem] = []
    for row in share_rows:
        user = await users_repo.get(row["subject_id"])
        shares.append(
            KnowledgeBaseShareItem(
                user_id=row["subject_id"],
                name=(user or {}).get("name") or row["subject_id"],
                title=(user or {}).get("title") or "",
                permission=row["permission"],
            )
        )
    candidates: list[KnowledgeBaseShareCandidate] = []
    for user in await users_repo.list(org_id=mapping["org_id"]):
        if user.get("status") != "active":
            continue
        # 不能共享给 owner 自己，也不重复列出已有协作者
        if user["id"] == mapping["owner_id"] or user["id"] in shared_ids:
            continue
        candidates.append(
            KnowledgeBaseShareCandidate(
                id=user["id"],
                name=user.get("name") or user["id"],
                title=user.get("title") or "",
            )
        )
    owner_user = await users_repo.get(mapping["owner_id"])
    return KnowledgeBaseSharesResponse(
        knowledge_base_id=mapping["id"],
        owner_id=mapping["owner_id"],
        owner=(owner_user or {}).get("name") or mapping["owner_id"],
        scope=mapping["scope"],
        visibility=mapping["visibility"],
        can_manage=(mapping["owner_id"] == viewer_id or admin),
        shares=shares,
        candidates=candidates,
    )


async def _require_admin(db, user_id: str) -> None:
    """管理员接口统一门禁：非管理员返回 403 admin_required。"""
    if not await _is_admin(db, user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="admin_required",
        )


@rag_router.get(
    "/knowledge_bases/{knowledge_base_id}/shares",
    response_model=KnowledgeBaseSharesResponse,
    summary="查看知识库归属与用户共享设置（owner/管理员）",
)
async def list_knowledge_base_shares(
    request: Request,
    knowledge_base_id: str = Path(description="知识库 ID"),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> KnowledgeBaseSharesResponse:
    """返回知识库当前归属可见性、协作者列表与同组织候选用户。"""
    admin = await _is_admin(db, user_id)
    repo = SqlRagMappingRepository(db)
    mapping = await _load_manageable_mapping(
        provider,
        repo,
        request,
        db,
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
        admin=admin,
    )
    return await _shares_payload(db, mapping, viewer_id=user_id, admin=admin)


@rag_router.post(
    "/knowledge_bases/{knowledge_base_id}/shares",
    response_model=KnowledgeBaseSharesResponse,
    summary="新增/调整用户级共享授权（owner/管理员）",
)
async def save_knowledge_base_share(
    request: Request,
    body: SaveKnowledgeBaseShareRequest,
    knowledge_base_id: str = Path(description="知识库 ID"),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> KnowledgeBaseSharesResponse:
    """把同组织用户加入协作者（read 只读 / edit 可读写文档与元数据）。"""
    admin = await _is_admin(db, user_id)
    repo = SqlRagMappingRepository(db)
    mapping = await _load_manageable_mapping(
        provider,
        repo,
        request,
        db,
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
        admin=admin,
    )
    target = await SqlUserRepository(db).get(body.user_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="user_not_found",
        )
    if target.get("status") != "active":
        raise HTTPException(
            status_code=422,
            detail="user_disabled",
        )
    if target["id"] == mapping["owner_id"]:
        raise HTTPException(
            status_code=422,
            detail="cannot_share_with_owner",
        )
    # 当前只允许同组织内共享，跨组织授权直接拒绝
    if target.get("org_id") != mapping["org_id"]:
        raise HTTPException(
            status_code=422,
            detail="cross_org_share_not_allowed",
        )
    await SqlRagShareRepository(db).upsert_share(
        knowledge_base_id=knowledge_base_id,
        subject_id=body.user_id,
        permission=body.permission,
        created_by=user_id,
    )
    return await _shares_payload(db, mapping, viewer_id=user_id, admin=admin)


@rag_router.delete(
    "/knowledge_bases/{knowledge_base_id}/shares/{share_user_id}",
    response_model=KnowledgeBaseSharesResponse,
    summary="撤销用户级共享授权（owner/管理员）",
)
async def revoke_knowledge_base_share(
    request: Request,
    knowledge_base_id: str = Path(description="知识库 ID"),
    share_user_id: str = Path(description="被撤销授权的用户 ID"),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> KnowledgeBaseSharesResponse:
    """删除共享授权并返回更新后的协作者列表。"""
    admin = await _is_admin(db, user_id)
    repo = SqlRagMappingRepository(db)
    mapping = await _load_manageable_mapping(
        provider,
        repo,
        request,
        db,
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
        admin=admin,
    )
    deleted = await SqlRagShareRepository(db).delete_share(
        knowledge_base_id=knowledge_base_id,
        subject_id=share_user_id,
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="share_not_found",
        )
    return await _shares_payload(db, mapping, viewer_id=user_id, admin=admin)


@rag_router.post(
    "/admin/knowledge-bases/{knowledge_base_id}/publish",
    response_model=AdminKnowledgeBaseAccessResponse,
    summary="管理员发布知识库为组织级只读资源",
)
async def admin_publish_knowledge_base(
    knowledge_base_id: str = Path(description="知识库 ID"),
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> AdminKnowledgeBaseAccessResponse:
    """管理员发布：设置 scope=org、visibility=org，并同步其文档归属。"""
    await _require_admin(db, user_id)
    repo = SqlRagMappingRepository(db)
    mapping = await repo.get_kb(knowledge_base_id)
    if mapping is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="knowledge_base_not_found",
        )
    updated = await repo.update_kb(
        knowledge_base_id,
        scope="org",
        visibility="org",
    ) or mapping
    await repo.update_docs_access(knowledge_base_id, scope="org", visibility="org")
    return AdminKnowledgeBaseAccessResponse(
        knowledge_base_id=knowledge_base_id,
        owner_id=updated["owner_id"],
        scope=updated["scope"],
        visibility=updated["visibility"],
    )


@rag_router.post(
    "/admin/rag/reconcile",
    response_model=RagReconcileResponse,
    summary="管理员对账 RAG 映射与孤儿 blob",
)
async def admin_reconcile_rag(
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> RagReconcileResponse:
    """修复失效/缺失的 KB 与文档映射，清理未被引用的本地 blob 文件。

    仅管理员可调用；不处理非 local:// 对象存储与孤立向量集合。
    """
    await _require_admin(db, user_id)
    storage = getattr(request.app.state, "storage", None)
    blob_store = getattr(request.app.state, "blob_store", None)
    if storage is None or blob_store is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="rag_unavailable",
        )
    report = await RagReconciliationService(db, storage, blob_store).reconcile()
    return RagReconcileResponse.model_validate(report)


@rag_router.post(
    "/admin/knowledge-bases/{knowledge_base_id}/unpublish",
    response_model=AdminKnowledgeBaseAccessResponse,
    summary="管理员下架知识库，恢复为个人私有",
)
async def admin_unpublish_knowledge_base(
    knowledge_base_id: str = Path(description="知识库 ID"),
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> AdminKnowledgeBaseAccessResponse:
    """管理员下架：恢复 scope=personal、visibility=private，并同步其文档归属。"""
    await _require_admin(db, user_id)
    repo = SqlRagMappingRepository(db)
    mapping = await repo.get_kb(knowledge_base_id)
    if mapping is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="knowledge_base_not_found",
        )
    updated = await repo.update_kb(
        knowledge_base_id,
        scope="personal",
        visibility="private",
    ) or mapping
    await repo.update_docs_access(knowledge_base_id, scope="personal", visibility="private")
    return AdminKnowledgeBaseAccessResponse(
        knowledge_base_id=knowledge_base_id,
        owner_id=updated["owner_id"],
        scope=updated["scope"],
        visibility=updated["visibility"],
    )


@rag_router.post(
    "/knowledge_bases/{knowledge_base_id}/documents",
    response_model=UploadKnowledgeDocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="上传文档并写入 Workbench 归属映射",
)
async def upload_knowledge_document(
    request: Request,
    knowledge_base_id: str = Path(description="知识库 ID"),
    file: UploadFile = File(description="待索引文档（PDF/TXT/Markdown 等）"),
    content_type: str | None = Form(default=None),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> UploadKnowledgeDocumentResponse:
    """上传文档后继承所属 KB 的归属字段写入文档映射；映射失败则回收上游文档。"""
    record = await provider.register_document(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id,
        filename=file.filename or "uploaded_file",
        stream=file.file,
        size=file.size or 0,
        content_type=content_type or file.content_type,
    )
    repo = SqlRagMappingRepository(db)
    kb_mapping = await repo.get_kb(knowledge_base_id)
    owner_id = kb_mapping["owner_id"] if kb_mapping else user_id
    org_id = (
        kb_mapping["org_id"]
        if kb_mapping
        else await _caller_org(request, user_id, db)
    )
    # 文档默认继承知识库的 scope/visibility；老知识库无映射时按私有资源处理
    scope = kb_mapping["scope"] if kb_mapping else "personal"
    visibility = kb_mapping["visibility"] if kb_mapping else "private"
    try:
        await repo.upsert_doc(
            {
                "id": record.id,
                "knowledge_base_id": knowledge_base_id,
                "provider": provider.name,
                "provider_ref": record.id,
                "org_id": org_id,
                "owner_id": owner_id,
                "scope": scope,
                "visibility": visibility,
                "filename": record.data.filename,
                "status": "active",
            }
        )
    except Exception:
        # 文档映射写入失败时尽量删除刚注册的上游文档，避免孤儿文档
        try:
            await provider.delete_document(
                user_id=user_id,
                knowledge_base_id=knowledge_base_id,
                document_id=record.id,
            )
        except Exception:
            pass
        raise
    return UploadKnowledgeDocumentResponse(
        document_id=record.id,
        filename=record.data.filename,
        status=record.status,
    )


@rag_router.delete(
    "/knowledge_bases/{knowledge_base_id}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除文档及其 Workbench 映射",
)
async def delete_knowledge_document(
    knowledge_base_id: str = Path(description="知识库 ID"),
    document_id: str = Path(description="文档 ID"),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> None:
    """先删上游文档（向量/记录/blob），成功后删除 Workbench 文档归属映射。"""
    await provider.delete_document(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
    )
    await SqlRagMappingRepository(db).delete_doc(document_id)


@rag_router.get(
    "/knowledge_bases/{knowledge_base_id}/documents/status",
    response_model=ListKnowledgeDocumentStatusResponse,
    summary="批量查询文档索引状态",
)
async def list_knowledge_document_status(
    knowledge_base_id: str = Path(description="知识库 ID"),
    ids: str = Query(description="逗号分隔的文档 ID 列表"),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
) -> ListKnowledgeDocumentStatusResponse:
    """供前端轮询索引进度使用；显式定义在 ``{document_id}`` 路由之前，避免被原文下载路由吞掉。"""
    document_ids = [tok for tok in (part.strip() for part in ids.split(",")) if tok]
    # provider 端口未单独暴露状态批量查询，直接复用上游服务的同一实现
    records = await provider._service.get_document_status(  # noqa: SLF001
        user_id,
        knowledge_base_id,
        document_ids,
    )
    return ListKnowledgeDocumentStatusResponse(
        items=[KnowledgeDocumentView.from_record(record) for record in records],
    )


@rag_router.get(
    "/knowledge_bases/{knowledge_base_id}/documents/{document_id}",
    summary="下载/预览原始文档（支持 Bearer、X-User-ID 或 download token）",
)
async def read_knowledge_document(
    knowledge_base_id: str = Path(description="知识库 ID"),
    document_id: str = Path(description="文档 ID"),
    download: bool = Query(default=False),
    token: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    download_secret: str = Depends(get_download_secret),
) -> StreamingResponse:
    """按 download token → Bearer → X-User-ID 顺序鉴权并流式返回原文。

    上游原生路由只认 X-User-ID 或 token；这里补上 Bearer 分支，保证
    ``knowledgeBaseApi.fetchDocumentText`` 在真实登录态下可直接预览文本。
    """
    if token is not None:
        try:
            user_id = verify_download_token(
                download_secret,
                token,
                f"kb/{knowledge_base_id}/{document_id}",
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            ) from exc
    elif authorization and authorization.lower().startswith("bearer "):
        payload = verify_token(authorization[7:].strip())
        if payload is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid_or_expired_token",
            )
        user_id = str(payload["sub"])
    elif x_user_id:
        user_id = x_user_id
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization Bearer, X-User-ID header or download token is required.",
        )

    record, size, content = await provider.stream_document_content(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
    )
    data = record.data
    media_type = (data.content_type or "").split(";")[0].strip().lower() or "application/octet-stream"
    # 只有不可执行脚本的安全媒体类型允许内联预览，其余一律强制附件下载，防止 XSS
    inline = not download and media_type in INLINE_MEDIA_TYPES
    disposition = "inline" if inline else "attachment"
    filename = quote(data.filename or "download", safe="")
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}",
        "Cache-Control": "private, max-age=60",
        "X-Content-Type-Options": "nosniff",
    }
    if size is not None:
        headers["Content-Length"] = str(size)
    return StreamingResponse(content, media_type=media_type, headers=headers)
