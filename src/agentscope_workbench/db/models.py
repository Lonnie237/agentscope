# -*- coding: utf-8 -*-
"""Workbench 自有 SQLAlchemy ORM 表定义（各业务域的真相库结构）。

表清单：
- wb_user_preferences：界面偏好（org + user 联合主键）
- wb_users：登录账号（密码哈希、角色、岗位、组织、状态）
- wb_memory_entries：用户级/员工级分层记忆
- wb_file_records：工作台文件元数据（字节在 FileStore）
- wb_knowledge_bases / wb_rag_documents：RAG 归属映射
- wb_knowledge_base_shares：知识库用户级共享授权（read/edit）
"""
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, utcnow


class UserPreferenceRow(Base):
    """用户界面偏好表（normal/professional 模式）。"""

    __tablename__ = "wb_user_preferences"

    org_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    ui_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="professional")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class UserRow(Base):
    """登录账号表（用户名/ID + PBKDF2 密码哈希 + 角色/组织）。"""

    __tablename__ = "wb_users"

    # id 同时作为登录用户名；密码仅保存带盐哈希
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
    """分层记忆表（scope=user/agent，软删通过 status/deleted_at 表达）。"""

    __tablename__ = "wb_memory_entries"
    __table_args__ = (
        # 常用查询：按 org + owner + scope + agent + 状态过滤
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


class KnowledgeBaseShareRow(Base):
    """知识库用户级共享授权：给同组织指定用户授予只读（read）或协作编辑（edit）权限。"""

    __tablename__ = "wb_knowledge_base_shares"
    __table_args__ = (
        # 访问策略按主体反查授权；共享管理弹窗按知识库列出协作者
        Index("ix_wb_kb_shares_subject", "subject_type", "subject_id", "status"),
        Index("ix_wb_kb_shares_kb", "knowledge_base_id", "status"),
    )

    # 联合主键：一个知识库对同一主体只保留一条授权记录（重复共享走 upsert）
    knowledge_base_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # 主体类型当前仅支持 user；预留 team 等扩展
    subject_type: Mapped[str] = mapped_column(String(16), primary_key=True, default="user")
    subject_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    # permission: read（只读）/ edit（可上传、删除文档及编辑名称描述，不能改归属/删除 KB）
    permission: Mapped[str] = mapped_column(String(16), nullable=False, default="read")
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class FileRecordRow(Base):
    """工作台文件元数据表（文件字节保存在 FileStore / wb_file_records 之外）。"""

    __tablename__ = "wb_file_records"
    __table_args__ = (
        Index("ix_wb_files_owner_status", "org_id", "owner_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="personal")
    visibility: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    # 字节层 provider 与对象键（本地目录/后续对象存储共用同一套元数据）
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
