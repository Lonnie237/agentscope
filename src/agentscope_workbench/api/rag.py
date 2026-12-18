# -*- coding: utf-8 -*-
"""Workbench-owned RAG API under ``/wb/v1/knowledge_bases`` and ``/wb/v1/rag``.

The workbench router mounts the upstream knowledge-base router as an
adapter, while the endpoints here override the mutation/listing paths to
enforce ownership metadata, provider boundaries and cleanup.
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
from ..repositories.rag import SqlRagMappingRepository
from ..repositories.sql import SqlUserRepository
from ..security import DEFAULT_ORG_ID, identity_from_headers, verify_token

rag_router = APIRouter(tags=["workbench-rag"])


class WorkbenchCreateKnowledgeBaseRequest(CreateKnowledgeBaseRequest):
    scope: Literal["personal", "org"] = "personal"
    visibility: Literal["private", "org"] = "private"


class WorkbenchUpdateKnowledgeBaseRequest(UpdateKnowledgeBaseRequest):
    scope: Literal["personal", "org"] | None = None
    visibility: Literal["private", "org"] | None = None


class WorkbenchKnowledgeBaseView(KnowledgeBaseView):
    org_id: str = ""
    scope: str = "personal"
    visibility: str = "private"
    provider: str = "agentscope"
    owner: str | None = None


class WorkbenchListKnowledgeBasesResponse(BaseModel):
    knowledge_bases: list[WorkbenchKnowledgeBaseView]
    total: int
    page: int = 1
    page_size: int = 30


class RagMappingCounts(BaseModel):
    knowledge_bases: int = 0
    documents: int = 0


class RagStatusResponse(BaseModel):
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


async def get_rag_provider(request: Request) -> AgentScopeRagProvider:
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
) -> WorkbenchKnowledgeBaseView:
    data = view.model_dump()
    data["owner_id"] = mapping["owner_id"] if mapping else view.owner_id
    data["owner"] = owner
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


@rag_router.get("/rag/status", response_model=RagStatusResponse, summary="Workbench RAG runtime status")
async def rag_status(request: Request, db=Depends(get_workbench_db)) -> RagStatusResponse:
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
    summary="Create a knowledge base with Workbench ownership metadata",
)
async def create_knowledge_base(
    request: Request,
    body: WorkbenchCreateKnowledgeBaseRequest,
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> CreateKnowledgeBaseResponse:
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
    summary="List visible knowledge bases with ownership metadata",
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
    summary="Update knowledge base metadata and access visibility",
)
async def update_knowledge_base(
    request: Request,
    body: WorkbenchUpdateKnowledgeBaseRequest,
    knowledge_base_id: str = Path(description="The knowledge base id."),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> WorkbenchKnowledgeBaseView:
    repo = SqlRagMappingRepository(db)
    mapping = await repo.get_kb(knowledge_base_id)
    if mapping is not None and mapping["owner_id"] != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="knowledge_base_owner_required",
        )
    current_scope = mapping["scope"] if mapping else "personal"
    current_visibility = mapping["visibility"] if mapping else "private"
    next_scope = body.scope or current_scope
    next_visibility = body.visibility or current_visibility
    _validate_access(next_scope, next_visibility)

    record = await provider.update_knowledge_base(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id,
        name=body.name,
        description=body.description,
    )
    if mapping is None:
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
    else:
        mapping = await repo.update_kb(
            knowledge_base_id,
            scope=next_scope,
            visibility=next_visibility,
        ) or mapping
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
    )


@rag_router.delete(
    "/knowledge_bases/{knowledge_base_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a knowledge base and its Workbench mappings",
)
async def delete_knowledge_base(
    knowledge_base_id: str = Path(description="The knowledge base id."),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> None:
    await provider.delete_knowledge_base(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id,
    )
    await SqlRagMappingRepository(db).delete_kb(knowledge_base_id)


@rag_router.post(
    "/knowledge_bases/{knowledge_base_id}/documents",
    response_model=UploadKnowledgeDocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a document and record its Workbench ownership mapping",
)
async def upload_knowledge_document(
    request: Request,
    knowledge_base_id: str = Path(description="The knowledge base id."),
    file: UploadFile = File(description="The document to index (PDF, TXT, Markdown, …)."),
    content_type: str | None = Form(default=None),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> UploadKnowledgeDocumentResponse:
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
    summary="Delete a document and its Workbench mapping",
)
async def delete_knowledge_document(
    knowledge_base_id: str = Path(description="The knowledge base id."),
    document_id: str = Path(description="The document id."),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    db=Depends(get_workbench_db),
) -> None:
    await provider.delete_document(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
    )
    await SqlRagMappingRepository(db).delete_doc(document_id)


@rag_router.get(
    "/knowledge_bases/{knowledge_base_id}/documents/status",
    response_model=ListKnowledgeDocumentStatusResponse,
    summary="Batch-query indexing status of documents",
)
async def list_knowledge_document_status(
    knowledge_base_id: str = Path(description="The knowledge base id."),
    ids: str = Query(description="Comma-separated document ids."),
    user_id: str = Depends(get_current_user_id),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
) -> ListKnowledgeDocumentStatusResponse:
    document_ids = [tok for tok in (part.strip() for part in ids.split(",")) if tok]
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
    summary="Fetch the original uploaded file (Bearer, X-User-ID or download token)",
)
async def read_knowledge_document(
    knowledge_base_id: str = Path(description="The knowledge base id."),
    document_id: str = Path(description="The document id."),
    download: bool = Query(default=False),
    token: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    provider: AgentScopeRagProvider = Depends(get_rag_provider),
    download_secret: str = Depends(get_download_secret),
) -> StreamingResponse:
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
