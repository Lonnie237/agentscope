# -*- coding: utf-8 -*-
"""Workbench 稳定 API v1 路由入口（统一挂在 ``/wb/v1`` 下）。"""
from fastapi import APIRouter

from ..adapters.agentscope import upstream_version
from ..adapters.agentscope_routes import include_upstream_routes
from ..config import API_PREFIX, API_VERSION, SERVICE_NAME
from ..contracts import WorkbenchHealthResponse, WorkbenchMetaResponse
from .admin_router import api_catalog_router
from .auth import auth_router
from .files import files_router
from .memory import memory_router
from .messages import messages_router
from .rag import rag_router

workbench_router = APIRouter(prefix=API_PREFIX, tags=["workbench"])
# 自有业务路由优先注册，保证与上游同路径时由 Workbench 实现生效
workbench_router.include_router(auth_router)
workbench_router.include_router(memory_router)
workbench_router.include_router(files_router)
workbench_router.include_router(messages_router)
workbench_router.include_router(api_catalog_router)
# RAG 路由必须先于上游知识库 adapter 挂载（覆盖创建/列表/上传/下载等核心路径）
workbench_router.include_router(rag_router)
include_upstream_routes(workbench_router)


@workbench_router.get(
    "/health",
    response_model=WorkbenchHealthResponse,
    summary="Workbench BFF liveness",
)
async def workbench_health() -> WorkbenchHealthResponse:
    """Report that the workbench BFF router is reachable."""
    return WorkbenchHealthResponse(
        status="ok",
        service=SERVICE_NAME,
        api_version=API_VERSION,
    )


@workbench_router.get(
    "/meta",
    response_model=WorkbenchMetaResponse,
    summary="Workbench and upstream baseline metadata",
)
async def workbench_meta() -> WorkbenchMetaResponse:
    """Expose non-sensitive service and data-layout metadata."""
    return WorkbenchMetaResponse(
        service=SERVICE_NAME,
        api_version=API_VERSION,
        upstream_version=upstream_version(),
        data_layout=[
            "files",
            "exports",
            "agentscope/workspaces",
            "rag/qdrant",
            "rag/blobs",
            "tmp",
        ],
    )
