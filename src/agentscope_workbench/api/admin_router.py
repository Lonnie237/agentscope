# -*- coding: utf-8 -*-
"""管理员接口：只读 API 目录与账号管理（/wb/v1/admin/*）。

所有接口先通过 ``_require_admin`` 校验管理员身份：
- API 目录展示 Workbench 各服务域与端点清单；
- 用户管理支持列表、创建（禁止重复用户名/弱密码）与角色/状态/岗位修改。
"""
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
    """从请求头解析身份，解析不到时回退到默认组织与本地角色规则。"""
    return identity_from_headers(request.headers) or {
        "user_id": user_id,
        "org_id": DEFAULT_ORG_ID,
        "role": role_for(user_id),
    }


def _require_admin(request: Request, user_id: str) -> dict:
    """管理员门禁：非 admin 角色直接返回 403 admin_required。"""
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
    summary="只读 API 服务目录",
)
async def list_api_catalog(
    request: Request,
    user_id: str = Depends(get_current_user_id),
) -> ApiCatalogResponse:
    """返回静态 manifest 汇总后的服务目录（含上游版本）。"""
    _require_admin(request, user_id)
    return ApiCatalogResponse.model_validate(get_api_catalog())


@api_catalog_router.get(
    "/admin/api-catalog/{service_id}",
    summary="查看单个 API 服务详情",
)
async def get_api_catalog_service(
    service_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
) -> dict:
    """按 service_id 返回单个服务条目，不存在返回 404。"""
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
    summary="列出当前组织用户（管理员）",
)
async def list_users(
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> UserListResponse:
    """只返回管理员所属组织的用户，响应不包含密码哈希。"""
    identity = _require_admin(request, user_id)
    users = await auth_service.list_users(db, identity["org_id"])
    items = [UserResponse.model_validate(item) for item in users]
    return UserListResponse(users=items, total=len(items))


@api_catalog_router.post(
    "/admin/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建用户账号（管理员）",
)
async def create_user(
    request: Request,
    body: CreateUserRequest,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> UserResponse:
    """在当前管理员所属组织下创建账号；校验失败映射为 409/422。"""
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
    summary="修改用户角色/状态/岗位（管理员）",
)
async def update_user(
    target_id: str,
    request: Request,
    body: UpdateUserRequest,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> UserResponse:
    """仅更新请求中显式提供的字段；禁止管理员修改自己的角色/状态。"""
    identity = _require_admin(request, user_id)
    try:
        user = await auth_service.update_user(
            db,
            identity["org_id"],
            target_id,
            # exclude_unset 保留“未传字段不改”的语义
            body.model_dump(exclude_unset=True),
            identity["user_id"],
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return UserResponse.model_validate(user)
