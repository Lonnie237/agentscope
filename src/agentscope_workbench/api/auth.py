# -*- coding: utf-8 -*-
"""Workbench auth / me / preferences API routes."""
from fastapi import APIRouter, Depends, HTTPException, Request, status

from agentscope.app.deps import get_current_user_id

from ..contracts import LoginRequest, PreferencesPatch
from ..db.runtime import get_workbench_db
from ..security import DEFAULT_ORG_ID, identity_from_headers, role_for
from ..services import auth as auth_service
from ..services.auth import AuthError

auth_router = APIRouter(tags=["workbench-auth"])


@auth_router.get("/auth/accounts", summary="Development login accounts")
async def list_accounts() -> list[dict]:
    return auth_service.accounts_payload()


@auth_router.post("/auth/login", summary="Account/password login: issue Bearer token")
async def login(
    body: LoginRequest,
    db=Depends(get_workbench_db),
) -> dict:
    username = (body.userId or body.username or "").strip()
    try:
        user = await auth_service.authenticate_user(db, username, body.password)
    except AuthError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        ) from exc
    return auth_service.session_payload(user)


@auth_router.get("/auth/oidc/config", summary="OIDC provider configuration")
async def oidc_config() -> dict:
    return auth_service.oidc_config()


@auth_router.post("/auth/oidc/start", summary="Start OIDC authorization")
async def oidc_start() -> dict:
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


@auth_router.post("/auth/oidc/callback", summary="OIDC callback exchange")
async def oidc_callback() -> dict:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="oidc_provider_bridge_not_enabled",
    )


@auth_router.get("/me", summary="Current identity, capabilities and preferences")
async def get_me(
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> dict:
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


@auth_router.patch("/me/preferences", summary="Update UI preferences")
async def update_me_preferences(
    request: Request,
    body: PreferencesPatch,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> dict:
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
