# -*- coding: utf-8 -*-
"""Workbench 自有 SQL 表的声明式基类与统一 UTC 时间工具。"""
from datetime import datetime, timezone

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Workbench ORM 声明式基类（供 models 与 Alembic target_metadata 使用）。"""


def utcnow() -> datetime:
    """返回带时区的 UTC 当前时间，避免不同数据库本地时区差异。"""
    return datetime.now(timezone.utc)
