# -*- coding: utf-8 -*-
"""Compatibility shim: auth routes now live in agentscope_workbench.

Legacy root ``/auth/*`` and ``/me`` paths are still registered by
``_app.py`` for callers not yet migrated to ``/wb/v1``.
"""
from agentscope_workbench.api.auth import auth_router as ext_auth_router

__all__ = ["ext_auth_router"]
