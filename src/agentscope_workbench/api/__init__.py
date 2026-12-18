# -*- coding: utf-8 -*-
"""Workbench BFF 的 FastAPI 路由导出。"""

from .admin_router import api_catalog_router
from .auth import auth_router
from .router import workbench_router

__all__ = ["api_catalog_router", "auth_router", "workbench_router"]
