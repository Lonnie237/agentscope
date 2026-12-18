# -*- coding: utf-8 -*-
"""Workbench-owned SQLAlchemy tables (truth store for Workbench domains)."""
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, utcnow


class UserPreferenceRow(Base):
    """User UI preferences (normal/professional)."""

    __tablename__ = "wb_user_preferences"

    org_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    ui_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="professional")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class UserRow(Base):
    """Login accounts (username/id + PBKDF2 password hash)."""

    __tablename__ = "wb_users"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    title: Mapped[str] = mapped_column(String(64), nullable=False, default="业务岗")
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MemoryEntryRow(Base):
    """Layered user/agent memory entries."""

    __tablename__ = "wb_memory_entries"
    __table_args__ = (
        Index(
            "ix_wb_memory_owner_scope",
            "org_id",
            "owner_id",
            "scope",
            "agent_id",
            "status",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    agent_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    source_session_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KnowledgeBaseMappingRow(Base):
    """知识库归属映射表（Workbench 自有，不随上游存储结构变化）。"""

    __tablename__ = "wb_knowledge_bases"
    __table_args__ = (
        # 按 owner 查个人 KB；按 org + visibility + status 查组织共享 KB
        Index("ix_wb_kb_owner", "owner_id", "status"),
        Index("ix_wb_kb_org_visibility", "org_id", "visibility", "status"),
    )

    # 主键与上游知识库 ID 保持一致（agentscope provider 下 provider_ref == id）
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # 实际承载 KB 的 provider 名称与外部引用 ID，便于后续切换外部 RAG
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="agentscope")
    provider_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    # 归属粒度：personal（个人）/ org（组织）；可见性：private / org（同组织只读）
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="personal")
    visibility: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RagDocumentMappingRow(Base):
    """知识库文档归属映射表（上传文档时继承所属 KB 的归属与可见性）。"""

    __tablename__ = "wb_rag_documents"
    __table_args__ = (
        # 删除知识库时按 kb_id 批量清理；同时支持按 owner 统计
        Index("ix_wb_rag_docs_kb_status", "knowledge_base_id", "status"),
        Index("ix_wb_rag_docs_owner", "owner_id", "status"),
    )

    # 主键为上游文档 ID；knowledge_base_id 关联 wb_knowledge_bases.id
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="agentscope")
    provider_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    # 文档的 scope/visibility 跟随 KB，KB 可见性变更时由仓储批量同步
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="personal")
    visibility: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FileRecordRow(Base):
    """Metadata for Workbench-owned files (bytes live in FileStore)."""

    __tablename__ = "wb_file_records"
    __table_args__ = (
        Index("ix_wb_files_owner_status", "org_id", "owner_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="personal")
    visibility: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    storage_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="local")
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
