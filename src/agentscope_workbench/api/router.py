# -*- coding: utf-8 -*-
"""Stable Workbench API v1 router (scaffold)."""
from fastapi import APIRouter

from ..adapters.agentscope import upstream_version
from ..config import API_PREFIX, API_VERSION, SERVICE_NAME
from ..contracts import WorkbenchHealthResponse, WorkbenchMetaResponse

workbench_router = APIRouter(prefix=API_PREFIX, tags=["workbench"])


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
        data_layout=["files", "exports", "agentscope/workspaces", "tmp"],
    )
