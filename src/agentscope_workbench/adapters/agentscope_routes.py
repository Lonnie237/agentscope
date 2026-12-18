# -*- coding: utf-8 -*-
"""Workbench router mounting whitelist of upstream AgentScope routers.

Phase 1 exposes the minimal vertical slice under the stable ``/wb/v1``
prefix. New upstream capabilities are added here explicitly, never by
mirroring the whole upstream app. Auth/me/preferences are owned by
workbench (see ``api/auth.py``); legacy root paths remain as aliases.
"""
from fastapi import APIRouter
from fastapi.routing import APIRoute

from agentscope.app._extensions import ext_session_router
from agentscope.app._router import (
    agent_router,
    chat_router,
    credential_router,
    knowledge_base_router,
    model_router,
    session_router,
)

# Core KB paths are owned by ``agentscope_workbench.api.rag``; the adapter
# keeps the remaining upstream KB endpoints (embedding models, chunkers,
# document listing/chunks, search, retry, download token).
_KB_OVERRIDDEN = {
    ("POST", "/"),
    ("GET", "/"),
    ("PATCH", "/{knowledge_base_id}"),
    ("DELETE", "/{knowledge_base_id}"),
    ("GET", "/{knowledge_base_id}/documents/{document_id}"),
    ("GET", "/{knowledge_base_id}/documents/status"),
    ("POST", "/{knowledge_base_id}/documents"),
    ("DELETE", "/{knowledge_base_id}/documents/{document_id}"),
}


def _build_kb_adapter_router() -> APIRouter:
    adapter = APIRouter(tags=["knowledge_base_adapter"])
    for route in knowledge_base_router.routes:
        if not isinstance(route, APIRoute):
            continue
        relative = route.path.removeprefix("/knowledge_bases") or "/"
        methods = set(route.methods or ())
        if methods and all((method, relative) in _KB_OVERRIDDEN for method in methods):
            continue
        adapter.routes.append(route)
    return adapter


KB_ADAPTER_ROUTER = _build_kb_adapter_router()

UPSTREAM_ROUTERS = (
    ext_session_router,
    agent_router,
    session_router,
    chat_router,
    credential_router,
    model_router,
    KB_ADAPTER_ROUTER,
)


def include_upstream_routes(router: APIRouter) -> None:
    """Mount the Phase 1 upstream whitelist under the workbench router."""
    for upstream in UPSTREAM_ROUTERS:
        router.include_router(upstream)
