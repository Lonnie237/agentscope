# -*- coding: utf-8 -*-
"""Admin read-only API catalog routes (Phase 2)."""
from fastapi import APIRouter, Depends, HTTPException, Request, status

from agentscope.app.deps import get_current_user_id

from ..api_manifest import API_SERVICES, get_api_catalog
from ..contracts import ApiCatalogResponse
from ..security import DEFAULT_ORG_ID, identity_from_headers, role_for

api_catalog_router = APIRouter(tags=["workbench-admin"])


def _require_admin(request: Request, user_id: str) -> None:
    identity = identity_from_headers(request.headers) or {
        "user_id": user_id,
        "org_id": DEFAULT_ORG_ID,
        "role": role_for(user_id),
    }
    if identity["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="admin_required",
        )


@api_catalog_router.get(
    "/admin/api-catalog",
    response_model=ApiCatalogResponse,
    summary="Read-only workbench API service catalog",
)
async def list_api_catalog(
    request: Request,
    user_id: str = Depends(get_current_user_id),
) -> ApiCatalogResponse:
    _require_admin(request, user_id)
    return ApiCatalogResponse.model_validate(get_api_catalog())


@api_catalog_router.get(
    "/admin/api-catalog/{service_id}",
    summary="Read one service from the API catalog",
)
async def get_api_catalog_service(
    service_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
) -> dict:
    _require_admin(request, user_id)
    service = next((item for item in API_SERVICES if item["id"] == service_id), None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="service_not_found",
        )
    return dict(service)
