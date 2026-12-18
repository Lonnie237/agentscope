# -*- coding: utf-8 -*-
"""新增 Workbench RAG 知识库/文档归属映射表。

Revision ID: 0003_workbench_rag
Revises: 0002_workbench_users
Create Date: 2026-12-18

说明：本迁移只建 Workbench 自有映射表，不动上游 AgentScope 表结构；
已在 SQLite / openGauss / DM8 实库验证。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_workbench_rag"
down_revision: Union[str, None] = "0002_workbench_users"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """创建知识库归属映射表与文档归属映射表及其查询索引。"""
    # 知识库归属：owner_id/org_id 决定资源归属，scope/visibility 决定是否同组织只读共享
    op.create_table(
        "wb_knowledge_bases",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_ref", sa.String(length=128), nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("visibility", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_wb_knowledge_bases_org_id", "wb_knowledge_bases", ["org_id"])
    op.create_index("ix_wb_knowledge_bases_owner_id", "wb_knowledge_bases", ["owner_id"])
    op.create_index("ix_wb_kb_owner", "wb_knowledge_bases", ["owner_id", "status"])
    op.create_index(
        "ix_wb_kb_org_visibility",
        "wb_knowledge_bases",
        ["org_id", "visibility", "status"],
    )
    # 文档归属：上传文档继承所属 KB 的 org/owner/scope/visibility
    op.create_table(
        "wb_rag_documents",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("knowledge_base_id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_ref", sa.String(length=128), nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("visibility", sa.String(length=16), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_wb_rag_documents_knowledge_base_id",
        "wb_rag_documents",
        ["knowledge_base_id"],
    )
    op.create_index("ix_wb_rag_documents_org_id", "wb_rag_documents", ["org_id"])
    op.create_index("ix_wb_rag_documents_owner_id", "wb_rag_documents", ["owner_id"])
    op.create_index(
        "ix_wb_rag_docs_kb_status",
        "wb_rag_documents",
        ["knowledge_base_id", "status"],
    )
    op.create_index("ix_wb_rag_docs_owner", "wb_rag_documents", ["owner_id", "status"])


def downgrade() -> None:
    """回滚迁移：先删文档映射表及其索引，再删知识库映射表。"""
    op.drop_index("ix_wb_rag_docs_owner", table_name="wb_rag_documents")
    op.drop_index("ix_wb_rag_docs_kb_status", table_name="wb_rag_documents")
    op.drop_index("ix_wb_rag_documents_owner_id", table_name="wb_rag_documents")
    op.drop_index("ix_wb_rag_documents_org_id", table_name="wb_rag_documents")
    op.drop_index(
        "ix_wb_rag_documents_knowledge_base_id",
        table_name="wb_rag_documents",
    )
    op.drop_table("wb_rag_documents")
    op.drop_index("ix_wb_kb_org_visibility", table_name="wb_knowledge_bases")
    op.drop_index("ix_wb_kb_owner", table_name="wb_knowledge_bases")
    op.drop_index("ix_wb_knowledge_bases_owner_id", table_name="wb_knowledge_bases")
    op.drop_index("ix_wb_knowledge_bases_org_id", table_name="wb_knowledge_bases")
    op.drop_table("wb_knowledge_bases")
