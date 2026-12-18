# -*- coding: utf-8 -*-
"""SQL repository for Workbench RAG ownership mappings."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.base import utcnow
from ..db.models import KnowledgeBaseMappingRow, RagDocumentMappingRow


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _kb_dict(row: KnowledgeBaseMappingRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "provider": row.provider,
        "provider_ref": row.provider_ref,
        "org_id": row.org_id,
        "owner_id": row.owner_id,
        "scope": row.scope,
        "visibility": row.visibility,
        "status": row.status,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "deleted_at": _iso(row.deleted_at),
    }


def _doc_dict(row: RagDocumentMappingRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "knowledge_base_id": row.knowledge_base_id,
        "provider": row.provider,
        "provider_ref": row.provider_ref,
        "org_id": row.org_id,
        "owner_id": row.owner_id,
        "scope": row.scope,
        "visibility": row.visibility,
        "filename": row.filename,
        "status": row.status,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "deleted_at": _iso(row.deleted_at),
    }


class SqlRagMappingRepository:
    """Persistence for KB/document ownership and provider mapping."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def upsert_kb(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utcnow()
        async with self._session_factory() as session:
            row = await session.get(KnowledgeBaseMappingRow, data["id"])
            if row is None:
                row = KnowledgeBaseMappingRow(
                    id=data["id"],
                    provider=data.get("provider", "agentscope"),
                    provider_ref=data.get("provider_ref", data["id"]),
                    org_id=data["org_id"],
                    owner_id=data["owner_id"],
                    scope=data.get("scope", "personal"),
                    visibility=data.get("visibility", "private"),
                    status=data.get("status", "active"),
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.provider = data.get("provider", row.provider)
                row.provider_ref = data.get("provider_ref", row.provider_ref)
                row.org_id = data.get("org_id", row.org_id)
                row.owner_id = data.get("owner_id", row.owner_id)
                row.scope = data.get("scope", row.scope)
                row.visibility = data.get("visibility", row.visibility)
                row.status = data.get("status", row.status)
                row.deleted_at = None
                row.updated_at = now
            await session.commit()
            return _kb_dict(row)

    async def get_kb(self, kb_id: str) -> dict[str, Any] | None:
        async with self._session_factory() as session:
            row = await session.get(KnowledgeBaseMappingRow, kb_id)
            return _kb_dict(row) if row is not None else None

    async def list_org_shared(
        self,
        org_id: str,
        *,
        exclude_owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = select(KnowledgeBaseMappingRow).where(
            KnowledgeBaseMappingRow.org_id == org_id,
            KnowledgeBaseMappingRow.visibility == "org",
            KnowledgeBaseMappingRow.status == "active",
        )
        if exclude_owner_id is not None:
            stmt = stmt.where(KnowledgeBaseMappingRow.owner_id != exclude_owner_id)
        async with self._session_factory() as session:
            rows = (await session.scalars(stmt)).all()
            return [_kb_dict(row) for row in rows]

    async def update_kb(self, kb_id: str, **fields: Any) -> dict[str, Any] | None:
        async with self._session_factory() as session:
            row = await session.get(KnowledgeBaseMappingRow, kb_id)
            if row is None:
                return None
            for key, value in fields.items():
                if value is not None and hasattr(row, key):
                    setattr(row, key, value)
            row.updated_at = utcnow()
            await session.commit()
            return _kb_dict(row)

    async def delete_kb(self, kb_id: str) -> bool:
        async with self._session_factory() as session:
            row = await session.get(KnowledgeBaseMappingRow, kb_id)
            if row is None:
                return False
            await session.execute(
                delete(RagDocumentMappingRow).where(
                    RagDocumentMappingRow.knowledge_base_id == kb_id
                )
            )
            await session.delete(row)
            await session.commit()
            return True

    async def upsert_doc(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utcnow()
        async with self._session_factory() as session:
            row = await session.get(RagDocumentMappingRow, data["id"])
            if row is None:
                row = RagDocumentMappingRow(
                    id=data["id"],
                    knowledge_base_id=data["knowledge_base_id"],
                    provider=data.get("provider", "agentscope"),
                    provider_ref=data.get("provider_ref", data["id"]),
                    org_id=data["org_id"],
                    owner_id=data["owner_id"],
                    scope=data.get("scope", "personal"),
                    visibility=data.get("visibility", "private"),
                    filename=data.get("filename", ""),
                    status=data.get("status", "active"),
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.org_id = data.get("org_id", row.org_id)
                row.owner_id = data.get("owner_id", row.owner_id)
                row.scope = data.get("scope", row.scope)
                row.visibility = data.get("visibility", row.visibility)
                row.filename = data.get("filename", row.filename)
                row.status = data.get("status", row.status)
                row.deleted_at = None
                row.updated_at = now
            await session.commit()
            return _doc_dict(row)

    async def get_doc(self, document_id: str) -> dict[str, Any] | None:
        async with self._session_factory() as session:
            row = await session.get(RagDocumentMappingRow, document_id)
            return _doc_dict(row) if row is not None else None

    async def list_docs_for_kb(self, kb_id: str) -> list[dict[str, Any]]:
        stmt = select(RagDocumentMappingRow).where(
            RagDocumentMappingRow.knowledge_base_id == kb_id,
        )
        async with self._session_factory() as session:
            rows = (await session.scalars(stmt)).all()
            return [_doc_dict(row) for row in rows]

    async def update_docs_access(
        self,
        kb_id: str,
        *,
        scope: str,
        visibility: str,
    ) -> None:
        async with self._session_factory() as session:
            rows = (
                await session.scalars(
                    select(RagDocumentMappingRow).where(
                        RagDocumentMappingRow.knowledge_base_id == kb_id
                    )
                )
            ).all()
            now = utcnow()
            for row in rows:
                row.scope = scope
                row.visibility = visibility
                row.updated_at = now
            await session.commit()

    async def delete_doc(self, document_id: str) -> bool:
        async with self._session_factory() as session:
            row = await session.get(RagDocumentMappingRow, document_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def counts(self) -> dict[str, int]:
        from sqlalchemy import func

        async with self._session_factory() as session:
            kb_total = await session.scalar(
                select(func.count()).select_from(KnowledgeBaseMappingRow)
            )
            doc_total = await session.scalar(
                select(func.count()).select_from(RagDocumentMappingRow)
            )
        return {"knowledge_bases": int(kb_total or 0), "documents": int(doc_total or 0)}
