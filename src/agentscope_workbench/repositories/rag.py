# -*- coding: utf-8 -*-
"""Workbench RAG 归属映射仓储（知识库 / 文档与 provider 的对应关系）。

表与上游 AgentScope 存储解耦：
- ``wb_knowledge_bases`` 记录 KB 属于哪个组织、哪个用户、可见范围与 provider；
- ``wb_rag_documents`` 记录文档归属，删除知识库时级联清理；
- 跨组织共享策略（policy）直接查询本仓储的 org 可见映射，不依赖上游表结构。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.base import utcnow
from ..db.models import (
    KnowledgeBaseMappingRow,
    KnowledgeBaseShareRow,
    RagDocumentMappingRow,
)


def _iso(value: datetime | None) -> str | None:
    """把数据库时间统一格式化为 UTC ISO 字符串（Z 结尾）。"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _kb_dict(row: KnowledgeBaseMappingRow) -> dict[str, Any]:
    """把知识库映射 ORM 行转换为普通字典，隔离调用方与 ORM 会话。"""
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
    """把文档映射 ORM 行转换为普通字典。"""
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


def _share_dict(row: KnowledgeBaseShareRow) -> dict[str, Any]:
    """把共享授权 ORM 行转换为普通字典。"""
    return {
        "knowledge_base_id": row.knowledge_base_id,
        "subject_type": row.subject_type,
        "subject_id": row.subject_id,
        "permission": row.permission,
        "created_by": row.created_by,
        "status": row.status,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


class SqlRagMappingRepository:
    """知识库/文档归属映射的 SQL 仓储。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def upsert_kb(self, data: dict[str, Any]) -> dict[str, Any]:
        """插入或更新知识库归属映射；更新时恢复为 active 并清空 deleted_at。"""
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
                # 未传入的字段保持原值，避免局部更新覆盖已有归属信息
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
        """按知识库 ID 读取归属映射；不存在返回 None。"""
        async with self._session_factory() as session:
            row = await session.get(KnowledgeBaseMappingRow, kb_id)
            return _kb_dict(row) if row is not None else None

    async def list_all_kbs(self) -> list[dict[str, Any]]:
        """列出全部知识库归属映射（对账/清理任务使用）。"""
        async with self._session_factory() as session:
            rows = (await session.scalars(select(KnowledgeBaseMappingRow))).all()
            return [_kb_dict(row) for row in rows]

    async def list_org_shared(
        self,
        org_id: str,
        *,
        exclude_owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """列出同组织内设置为 ``visibility=org`` 且有效的知识库映射。

        ``exclude_owner_id`` 用于排除调用方自己的知识库，仅返回跨 owner 共享项。
        """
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
        """局部更新知识库映射字段（如 scope/visibility/status）；记录不存在返回 None。"""
        async with self._session_factory() as session:
            row = await session.get(KnowledgeBaseMappingRow, kb_id)
            if row is None:
                return None
            for key, value in fields.items():
                # 仅允许更新 ORM 行上已有属性，且 None 视为“保持原值”
                if value is not None and hasattr(row, key):
                    setattr(row, key, value)
            row.updated_at = utcnow()
            await session.commit()
            return _kb_dict(row)

    async def delete_kb(self, kb_id: str) -> bool:
        """硬删除知识库映射，并级联删除该 KB 下所有文档映射与用户级共享授权。"""
        async with self._session_factory() as session:
            row = await session.get(KnowledgeBaseMappingRow, kb_id)
            if row is None:
                return False
            # Workbench 自有映射不保留软删行，避免共享策略误用历史数据
            await session.execute(
                delete(RagDocumentMappingRow).where(
                    RagDocumentMappingRow.knowledge_base_id == kb_id
                )
            )
            # 知识库删除后用户级共享授权一并清理，避免留下指向不存在 KB 的授权
            await session.execute(
                delete(KnowledgeBaseShareRow).where(
                    KnowledgeBaseShareRow.knowledge_base_id == kb_id
                )
            )
            await session.delete(row)
            await session.commit()
            return True

    async def upsert_doc(self, data: dict[str, Any]) -> dict[str, Any]:
        """插入或更新文档归属映射；更新时保持知识库关联并恢复 active。"""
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
        """按文档 ID 读取归属映射；不存在返回 None。"""
        async with self._session_factory() as session:
            row = await session.get(RagDocumentMappingRow, document_id)
            return _doc_dict(row) if row is not None else None

    async def list_docs_for_kb(self, kb_id: str) -> list[dict[str, Any]]:
        """列出某个知识库下的全部文档归属映射。"""
        stmt = select(RagDocumentMappingRow).where(
            RagDocumentMappingRow.knowledge_base_id == kb_id,
        )
        async with self._session_factory() as session:
            rows = (await session.scalars(stmt)).all()
            return [_doc_dict(row) for row in rows]

    async def list_all_docs(self) -> list[dict[str, Any]]:
        """列出全部文档归属映射（对账/清理任务使用）。"""
        async with self._session_factory() as session:
            rows = (await session.scalars(select(RagDocumentMappingRow))).all()
            return [_doc_dict(row) for row in rows]

    async def update_docs_access(
        self,
        kb_id: str,
        *,
        scope: str,
        visibility: str,
    ) -> None:
        """知识库归属/可见性变化时，把其下所有文档映射同步为相同配置。"""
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
        """硬删除文档归属映射；返回是否存在并成功删除。"""
        async with self._session_factory() as session:
            row = await session.get(RagDocumentMappingRow, document_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def counts(self) -> dict[str, int]:
        """返回映射表中的知识库与文档总数，供 /rag/status 观测使用。"""
        from sqlalchemy import func

        async with self._session_factory() as session:
            kb_total = await session.scalar(
                select(func.count()).select_from(KnowledgeBaseMappingRow)
            )
            doc_total = await session.scalar(
                select(func.count()).select_from(RagDocumentMappingRow)
            )
        return {"knowledge_bases": int(kb_total or 0), "documents": int(doc_total or 0)}


class SqlRagShareRepository:
    """知识库用户级共享授权仓储（owner 管理协作者，策略读取授权）。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def upsert_share(
        self,
        *,
        knowledge_base_id: str,
        subject_id: str,
        permission: str,
        created_by: str,
        subject_type: str = "user",
    ) -> dict[str, Any]:
        """新增或调整某个用户对知识库的权限（read/edit）。"""
        now = utcnow()
        key = (knowledge_base_id, subject_type, subject_id)
        async with self._session_factory() as session:
            row = await session.get(KnowledgeBaseShareRow, key)
            if row is None:
                row = KnowledgeBaseShareRow(
                    knowledge_base_id=knowledge_base_id,
                    subject_type=subject_type,
                    subject_id=subject_id,
                    permission=permission,
                    created_by=created_by,
                    status="active",
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.permission = permission
                row.status = "active"
                row.updated_at = now
            await session.commit()
            return _share_dict(row)

    async def list_for_kb(
        self,
        knowledge_base_id: str,
        *,
        subject_type: str = "user",
    ) -> list[dict[str, Any]]:
        """列出某个知识库下的有效共享授权（供 owner 管理弹窗使用）。"""
        stmt = (
            select(KnowledgeBaseShareRow)
            .where(
                KnowledgeBaseShareRow.knowledge_base_id == knowledge_base_id,
                KnowledgeBaseShareRow.subject_type == subject_type,
                KnowledgeBaseShareRow.status == "active",
            )
            .order_by(KnowledgeBaseShareRow.created_at.asc())
        )
        async with self._session_factory() as session:
            rows = (await session.scalars(stmt)).all()
            return [_share_dict(row) for row in rows]

    async def list_for_user(self, user_id: str) -> list[dict[str, Any]]:
        """按用户反查其被授予的全部有效知识库权限（访问策略调用）。"""
        stmt = select(KnowledgeBaseShareRow).where(
            KnowledgeBaseShareRow.subject_type == "user",
            KnowledgeBaseShareRow.subject_id == user_id,
            KnowledgeBaseShareRow.status == "active",
        )
        async with self._session_factory() as session:
            rows = (await session.scalars(stmt)).all()
            return [_share_dict(row) for row in rows]

    async def delete_share(
        self,
        *,
        knowledge_base_id: str,
        subject_id: str,
        subject_type: str = "user",
    ) -> bool:
        """撤销共享授权；不存在返回 False。"""
        key = (knowledge_base_id, subject_type, subject_id)
        async with self._session_factory() as session:
            row = await session.get(KnowledgeBaseShareRow, key)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True
