# -*- coding: utf-8 -*-
"""Fork extension: real-mode dev auth, /me and user preferences.

Provides a real HTTP login that issues HMAC-signed Bearer tokens so the
workbench can run with ``VITE_USE_MOCKS=0`` before OIDC is wired up.
OIDC endpoints expose configuration; issuer integration can replace the
dev login without changing the token contract (``sub/org_id/role``).
"""
import json
import os

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from ._auth_core import (
    DEFAULT_ORG_ID,
    TOKEN_TTL_SECS,
    default_org,
    display_name_for,
    identity_from_headers,
    issue_token,
    role_for,
    title_for,
)
from ..deps import get_current_user_id, get_storage
from ..storage import StorageBase

ext_auth_router = APIRouter(tags=["extensions-auth"])

_DEFAULT_PREFERENCES = {"uiMode": "professional"}
_PREFERENCES_KEY = "agentscope:user_prefs:{user_id}"
# Fallback for storage backends without a Redis client (e.g. fakes in tests).
_PREFERENCES: dict[str, dict[str, str]] = {}


def _redis_client(storage: StorageBase):
    getter = getattr(storage, "get_client", None)
    if getter is None:
        return None
    try:
        return getter()
    except Exception:
        return None


async def _load_preferences(storage: StorageBase, user_id: str) -> dict[str, str]:
    client = _redis_client(storage)
    if client is None:
        return dict(_PREFERENCES.get(user_id, _DEFAULT_PREFERENCES))
    raw = await client.get(_PREFERENCES_KEY.format(user_id=user_id))
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("uiMode") in ("normal", "professional"):
                return {"uiMode": data["uiMode"]}
        except (TypeError, ValueError):
            pass
    return dict(_DEFAULT_PREFERENCES)


async def _save_preferences(
    storage: StorageBase,
    user_id: str,
    prefs: dict[str, str],
) -> None:
    client = _redis_client(storage)
    if client is None:
        _PREFERENCES[user_id] = dict(prefs)
        return
    await client.set(_PREFERENCES_KEY.format(user_id=user_id), json.dumps(prefs))


class LoginRequest(BaseModel):
    userId: str | None = Field(default=None, description="User id (login username).")
    username: str | None = Field(default=None, description="Alias for userId.")


class PreferencesPatch(BaseModel):
    uiMode: str = Field(description="normal | professional")


def _user_role(user_id: str) -> str:
    return role_for(user_id)


def _session_payload(user_id: str, org_id: str, role: str) -> dict:
    return {
        "id": user_id,
        "name": display_name_for(user_id),
        "role": role,
        "title": title_for(user_id, role),
        "org_id": org_id,
        "access_token": issue_token(user_id, org_id, role),
        "id_token": issue_token(user_id, org_id, role),
        "token_type": "Bearer",
        "expires_in": TOKEN_TTL_SECS,
    }


def _capabilities(user_id: str, role: str) -> list[str]:
    base = ["chat", "employees", "resources", "memory", "schedule"]
    caps = list(base) + ["mode:professional"]
    if role == "admin":
        caps += [
            "admin:access",
            "admin:users:read",
            "admin:resources:read",
            "admin:audit:read",
            "admin:policies:read",
        ]
    return caps


@ext_auth_router.get("/auth/accounts", summary="Development login accounts")
async def list_accounts() -> list[dict]:
    org_id = DEFAULT_ORG_ID
    accounts = ["mock-admin", "mock-user", "user-li"]
    return [
        {
            "id": uid,
            "name": display_name_for(uid),
            "role": _user_role(uid),
            "title": title_for(uid, _user_role(uid)),
            "org_id": org_id,
        }
        for uid in accounts
    ]


@ext_auth_router.post("/auth/login", summary="Dev login: issue Bearer token")
async def login(body: LoginRequest) -> dict:
    user_id = (body.userId or body.username or "").strip()
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="username_required",
        )
    org_id = DEFAULT_ORG_ID
    role = _user_role(user_id)
    return _session_payload(user_id, org_id, role)


@ext_auth_router.get("/auth/oidc/config", summary="OIDC provider configuration")
async def oidc_config() -> dict:
    issuer = os.getenv("AGENTSCOPE_OIDC_ISSUER", "")
    client_id = os.getenv("AGENTSCOPE_OIDC_CLIENT_ID", "")
    return {
        "enabled": bool(issuer and client_id),
        "issuer": issuer,
        "client_id": client_id,
        "redirect_uri": os.getenv("AGENTSCOPE_OIDC_REDIRECT_URI", "/login"),
    }


@ext_auth_router.post("/auth/oidc/start", summary="Start OIDC authorization")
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


@ext_auth_router.post("/auth/oidc/callback", summary="OIDC callback exchange")
async def oidc_callback() -> dict:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="oidc_provider_bridge_not_enabled",
    )


@ext_auth_router.get("/me", summary="Current identity, capabilities and preferences")
async def get_me(
    request: Request,
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
) -> dict:
    identity = identity_from_headers(request.headers) or {
        "user_id": user_id,
        "org_id": DEFAULT_ORG_ID,
        "role": _user_role(user_id),
    }
    role = identity["role"]
    org_id = identity["org_id"]
    prefs = await _load_preferences(storage, user_id)
    org = default_org()
    org = {"id": org_id, "name": org["name"] if org_id == DEFAULT_ORG_ID else org_id}
    return {
        "user": {
            "id": user_id,
            "name": display_name_for(user_id),
            "org_id": org_id,
        },
        "org": org,
        "role": role,
        "capabilities": _capabilities(user_id, role),
        "preferences": prefs,
        "entitlements": {
            "credentials": {
                "orgProvided": False,
                "personalAllowed": True,
                "allowedProviders": ["openai"],
                "maxPersonal": 2,
                "personalCount": 0,
            },
            "channels": {
                "orgProvided": False,
                "personalAllowed": False,
                "allowedTypes": [],
                "maxPersonal": 0,
                "personalCount": 0,
            },
            "mcp": {
                "orgProvided": False,
                "personalAllowed": False,
                "maxPersonal": 0,
                "personalCount": 0,
            },
            "voice": {
                "orgProvided": False,
                "personalAllowed": False,
                "maxPersonal": 0,
                "personalCount": 0,
            },
        },
    }


@ext_auth_router.patch("/me/preferences", summary="Update UI preferences")
async def update_me_preferences(
    body: PreferencesPatch,
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
) -> dict:
    if body.uiMode not in ("normal", "professional"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="invalid_ui_mode",
        )
    prefs = {"uiMode": body.uiMode}
    await _save_preferences(storage, user_id, prefs)
    return prefs
