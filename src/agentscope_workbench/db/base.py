# -*- coding: utf-8 -*-
"""Base declarative class for Workbench-owned SQL tables."""
from datetime import datetime, timezone

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base for the Workbench schema."""


def utcnow() -> datetime:
    """Return timezone-aware UTC now."""
    return datetime.now(timezone.utc)
