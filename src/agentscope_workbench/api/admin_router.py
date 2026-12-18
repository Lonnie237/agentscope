# -*- coding: utf-8 -*-
"""Admin API catalog and user management routes."""
from fastapi import APIRouter, Depends, HTTPException, Request, status

from agentscope.app.deps import get_current_user_id

from ..api_manifest import API_SERVICES, get_api_catalog
from ..contracts import (
    ApiCatalogResponse,
    CreateUserRequest,
    UpdateUserRequest,
    UserListResponse,
    UserResponse,
)
from ..db.runtime import get_workbench_db
from ..security import DEFAULT_ORG_ID, identity_from_headers, role_for
from ..services import auth as auth_service
from ..services.auth import AuthError

api_catalog_router = APIRouter(tags=["workbench-admin"])


def _identity(request: Request, user_id: str) -> dict:
    return identity_from_headers(request.headers) or {
        "user_id": user_id,
        "org_id": DEFAULT_ORG_ID,
        "role": role_for(user_id),
    }


def _require_admin(request: Request, user_id: str) -> dict:
    identity = _identity(request, user_id)
    if identity["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="admin_required",
        )
    return identity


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


@api_catalog_router.get(
    "/admin/users",
    response_model=UserListResponse,
    summary="List org users (admin)",
)
async def list_users(
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> UserListResponse:
    identity = _require_admin(request, user_id)
    users = await auth_service.list_users(db, identity["org_id"])
    items = [UserResponse.model_validate(item) for item in users]
    return UserListResponse(users=items, total=len(items))


@api_catalog_router.post(
    "/admin/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a user account (admin)",
)
async def create_user(
    request: Request,
    body: CreateUserRequest,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> UserResponse:
    identity = _require_admin(request, user_id)
    try:
        user = await auth_service.create_user(
            db,
            identity["org_id"],
            body.model_dump(),
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return UserResponse.model_validate(user)


@api_catalog_router.patch(
    "/admin/users/{target_id}",
    response_model=UserResponse,
    summary="Update a user account role/status/title (admin)",
)
async def update_user(
    target_id: str,
    request: Request,
    body: UpdateUserRequest,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> UserResponse:
    identity = _require_admin(request, user_id)
    try:
        user = await auth_service.update_user(
            db,
            identity["org_id"],
            target_id,
            body.model_dump(exclude_unset=True),
            identity["user_id"],
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return UserResponse.model_validate(user)
