# -*- coding: utf-8 -*-
"""Add Workbench user accounts.

Revision ID: 0002_workbench_users
Revises: 0001_workbench_initial
Create Date: 2026-12-18
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_workbench_users"
down_revision: Union[str, None] = "0001_workbench_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "wb_users",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=64), nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_wb_users_org_id", "wb_users", ["org_id"])


def downgrade() -> None:
    op.drop_index("ix_wb_users_org_id", table_name="wb_users")
    op.drop_table("wb_users")
