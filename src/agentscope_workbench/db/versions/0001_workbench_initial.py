# -*- coding: utf-8 -*-
"""Workbench 初始自有表结构：偏好、分层记忆、文件元数据。

Revision ID: 0001_workbench_initial
Revises:
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_workbench_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """创建偏好、记忆与文件元数据三张表及其查询索引。"""
    # 偏好表：联合主键 (org_id, user_id)，按组织隔离
    op.create_table(
        "wb_user_preferences",
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("ui_mode", sa.String(length=16), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("org_id", "user_id"),
    )

    # 分层记忆表：scope=user/agent，deleted_at 记录软删时间
    op.create_table(
        "wb_memory_entries",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("agent_id", sa.String(length=128), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column("source_session_id", sa.String(length=128), nullable=True),
        sa.Column("source_message_id", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_wb_memory_entries_org_id", "wb_memory_entries", ["org_id"])
    op.create_index("ix_wb_memory_entries_owner_id", "wb_memory_entries", ["owner_id"])
    op.create_index(
        "ix_wb_memory_owner_scope",
        "wb_memory_entries",
        ["org_id", "owner_id", "scope", "agent_id", "status"],
    )

    # 文件元数据表：字节内容由 FileStore 保存，这里仅存 object_key 等元信息
    op.create_table(
        "wb_file_records",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("visibility", sa.String(length=16), nullable=False),
        sa.Column("storage_provider", sa.String(length=32), nullable=False),
        sa.Column("object_key", sa.String(length=512), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_wb_file_records_org_id", "wb_file_records", ["org_id"])
    op.create_index("ix_wb_file_records_owner_id", "wb_file_records", ["owner_id"])
    op.create_index("ix_wb_files_owner_status", "wb_file_records", ["org_id", "owner_id", "status"])


def downgrade() -> None:
    """按依赖逆序回滚三张表及索引。"""
    op.drop_index("ix_wb_files_owner_status", table_name="wb_file_records")
    op.drop_index("ix_wb_file_records_owner_id", table_name="wb_file_records")
    op.drop_index("ix_wb_file_records_org_id", table_name="wb_file_records")
    op.drop_table("wb_file_records")

    op.drop_index("ix_wb_memory_owner_scope", table_name="wb_memory_entries")
    op.drop_index("ix_wb_memory_entries_owner_id", table_name="wb_memory_entries")
    op.drop_index("ix_wb_memory_entries_org_id", table_name="wb_memory_entries")
    op.drop_table("wb_memory_entries")

    op.drop_table("wb_user_preferences")
