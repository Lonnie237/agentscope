# -*- coding: utf-8 -*-
"""Workbench router mounting whitelist of upstream AgentScope routers.

Phase 1 exposes the minimal vertical slice under the stable ``/wb/v1``
prefix. New upstream capabilities are added here explicitly, never by
mirroring the whole upstream app. Auth/me/preferences are owned by
workbench (see ``api/auth.py``); legacy root paths remain as aliases.
"""
from fastapi import APIRouter

from agentscope.app._extensions import ext_session_router
from agentscope.app._router import (
    agent_router,
    chat_router,
    credential_router,
    model_router,
    session_router,
)

UPSTREAM_ROUTERS = (
    ext_session_router,
    agent_router,
    session_router,
    chat_router,
    credential_router,
    model_router,
)


def include_upstream_routes(router: APIRouter) -> None:
    """Mount the Phase 1 upstream whitelist under the workbench router."""
    for upstream in UPSTREAM_ROUTERS:
        router.include_router(upstream)
