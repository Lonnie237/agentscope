# -*- coding: utf-8 -*-
"""新增知识库用户级共享授权表（协作者只读/可编辑）。

Revision ID: 0004_workbench_rag_shares
Revises: 0003_workbench_rag
Create Date: 2026-12-18

说明：用户级共享按 subject_type + subject_id 授权，当前实现 subject_type=user；
组织级共享继续由 wb_knowledge_bases.visibility=org 表达，两者在访问策略中合并取最高权限。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_workbench_rag_shares"
down_revision: Union[str, None] = "0003_workbench_rag"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """创建用户级共享授权表及按主体/知识库查询的索引。"""
    op.create_table(
        "wb_knowledge_base_shares",
        sa.Column("knowledge_base_id", sa.String(length=64), nullable=False),
        sa.Column("subject_type", sa.String(length=16), nullable=False),
        sa.Column("subject_id", sa.String(length=128), nullable=False),
        sa.Column("permission", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("knowledge_base_id", "subject_type", "subject_id"),
    )
    # 访问策略按“主体（用户）→ 有效授权”反查
    op.create_index(
        "ix_wb_kb_shares_subject",
        "wb_knowledge_base_shares",
        ["subject_type", "subject_id", "status"],
    )
    # 共享管理弹窗按知识库列出全部协作者
    op.create_index(
        "ix_wb_kb_shares_kb",
        "wb_knowledge_base_shares",
        ["knowledge_base_id", "status"],
    )


def downgrade() -> None:
    """回滚迁移：删除共享授权表与索引。"""
    op.drop_index("ix_wb_kb_shares_kb", table_name="wb_knowledge_base_shares")
    op.drop_index("ix_wb_kb_shares_subject", table_name="wb_knowledge_base_shares")
    op.drop_table("wb_knowledge_base_shares")
