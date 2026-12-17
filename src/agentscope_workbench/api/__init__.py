# -*- coding: utf-8 -*-
"""Workbench BFF FastAPI routers."""

from .admin_router import api_catalog_router
from .auth import auth_router
from .router import workbench_router

__all__ = ["api_catalog_router", "auth_router", "workbench_router"]
