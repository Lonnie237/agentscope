# -*- coding: utf-8 -*-
"""Fork-local extensions, kept apart from upstream routers.

Everything in this package is owned by this fork. Upstream code should
only be touched at the one registration line in ``_app.py`` so rebases
stay conflict-free.
"""
from ._ext_auth import ext_auth_router
from ._ext_session import ext_session_router

__all__ = ["ext_session_router", "ext_auth_router"]
