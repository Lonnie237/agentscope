# -*- coding: utf-8 -*-
"""Workbench 认证 / 当前身份 / 偏好设置 API 路由（/wb/v1/auth、/wb/v1/me）。

说明：
- 账号密码登录由 SQL 用户表校验并签发 HMAC Bearer token；
- OIDC 当前仅提供配置读取与 501 占位，真实 IdP 尚未接入；
- 身份优先从 token 解析，缺失时按已认证 user_id 回退到默认组织与角色。
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status

from agentscope.app.deps import get_current_user_id

from ..contracts import LoginRequest, PreferencesPatch
from ..db.runtime import get_workbench_db
from ..security import DEFAULT_ORG_ID, identity_from_headers, role_for
from ..services import auth as auth_service
from ..services.auth import AuthError

auth_router = APIRouter(tags=["workbench-auth"])


@auth_router.get("/auth/accounts", summary="开发环境账号列表")
async def list_accounts() -> list[dict]:
    """返回非敏感的演示账号信息，便于开发环境选择登录身份。"""
    return auth_service.accounts_payload()


@auth_router.post("/auth/login", summary="账号密码登录并签发 Bearer token")
async def login(
    body: LoginRequest,
    db=Depends(get_workbench_db),
) -> dict:
    """兼容 userId/username 两种字段名，校验密码后返回会话与 token。"""
    username = (body.userId or body.username or "").strip()
    try:
        user = await auth_service.authenticate_user(db, username, body.password)
    except AuthError as exc:
        # 领域异常转成统一的 HTTP 错误响应（401/403/422）
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        ) from exc
    return auth_service.session_payload(user)


@auth_router.get("/auth/oidc/config", summary="读取 OIDC 配置")
async def oidc_config() -> dict:
    """返回 OIDC issuer/client_id 等配置；未配置时 enabled=false。"""
    return auth_service.oidc_config()


@auth_router.post("/auth/oidc/start", summary="发起 OIDC 授权")
async def oidc_start() -> dict:
    """真实 OIDC 桥接尚未启用：未配置返回 501 oidc_not_configured。"""
    config = await oidc_config()
    if not config["enabled"]:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="oidc_not_configured",
        )
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="oidc_provider_bridge_not_enabled",
    )


@auth_router.post("/auth/oidc/callback", summary="OIDC 回调换取会话")
async def oidc_callback() -> dict:
    """真实 OIDC 桥接尚未启用，固定返回 501 占位。"""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="oidc_provider_bridge_not_enabled",
    )


@auth_router.get("/me", summary="当前用户身份、能力与偏好")
async def get_me(
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> dict:
    """解析当前身份、组织、角色、能力列表与持久化偏好。"""
    # token 缺失或解析失败时回退到默认组织/角色，保证只读兼容
    identity = identity_from_headers(request.headers) or {
        "user_id": user_id,
        "org_id": DEFAULT_ORG_ID,
        "role": role_for(user_id),
    }
    user = await auth_service.get_user(db, user_id)
    org_id = user.get("org_id", identity["org_id"]) if user else identity["org_id"]
    prefs = await auth_service.load_preferences(db, org_id, user_id)
    return auth_service.me_payload(
        user,
        user_id,
        identity["role"],
        org_id,
        prefs,
    )


@auth_router.patch("/me/preferences", summary="更新界面模式偏好")
async def update_me_preferences(
    request: Request,
    body: PreferencesPatch,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> dict:
    """仅允许 normal / professional 两种界面模式，并写入 SQL 偏好表。"""
    if body.uiMode not in ("normal", "professional"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="invalid_ui_mode",
        )
    identity = identity_from_headers(request.headers) or {
        "user_id": user_id,
        "org_id": DEFAULT_ORG_ID,
        "role": role_for(user_id),
    }
    prefs = {"uiMode": body.uiMode}
    await auth_service.save_preferences(db, identity["org_id"], user_id, prefs)
    return prefs
