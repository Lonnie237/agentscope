# -*- coding: utf-8 -*-
"""Workbench auth services: accounts/passwords, login payload, /me and prefs."""
import os
import re
from typing import Any

from ..repositories.sql import SqlPreferenceRepository, SqlUserRepository
from ..security import (
    DEFAULT_ORG_ID,
    TOKEN_TTL_SECS,
    default_org,
    display_name_for,
    hash_password,
    issue_token,
    role_for,
    title_for,
    verify_password,
)

DEFAULT_PREFERENCES = {"uiMode": "professional"}
_USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class AuthError(Exception):
    """Domain error carrying an HTTP status and detail code."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def default_admin_username() -> str:
    return os.getenv("AGENTSCOPE_DEFAULT_ADMIN_USERNAME", "admin").strip() or "admin"


def default_admin_password() -> str:
    return os.getenv("AGENTSCOPE_DEFAULT_ADMIN_PASSWORD", "Admin@123456")


async def load_preferences(
    session_factory,
    org_id: str,
    user_id: str,
) -> dict[str, str]:
    """Read persisted UI preferences from the SQL truth store."""
    repo = SqlPreferenceRepository(session_factory)
    stored = await repo.load(org_id, user_id)
    return stored or dict(DEFAULT_PREFERENCES)


async def save_preferences(
    session_factory,
    org_id: str,
    user_id: str,
    prefs: dict[str, str],
) -> dict[str, str]:
    """Persist UI preferences in the SQL truth store."""
    repo = SqlPreferenceRepository(session_factory)
    return await repo.save(org_id, user_id, prefs)


async def get_user(session_factory, user_id: str) -> dict[str, Any] | None:
    return await SqlUserRepository(session_factory).get(user_id)


async def ensure_default_admin(session_factory) -> dict[str, Any]:
    """Ensure the bootstrap admin account exists (dev/default credentials)."""
    repo = SqlUserRepository(session_factory)
    username = default_admin_username()
    existing = await repo.get(username)
    if existing is not None:
        return existing
    return await repo.create(
        {
            "id": username,
            "password_hash": hash_password(default_admin_password()),
            "name": "管理员",
            "role": "admin",
            "title": "系统管理员",
            "org_id": DEFAULT_ORG_ID,
            "status": "active",
        },
    )


async def authenticate_user(
    session_factory,
    username: str,
    password: str | None,
) -> dict[str, Any]:
    if not username:
        raise AuthError(422, "username_required")
    if not password:
        raise AuthError(422, "password_required")
    await ensure_default_admin(session_factory)
    repo = SqlUserRepository(session_factory)
    record = await repo.get_with_password(username)
    if record is None or not verify_password(password, record.get("password_hash", "")):
        raise AuthError(401, "invalid_credentials")
    if record.get("status") != "active":
        raise AuthError(403, "user_disabled")
    record.pop("password_hash", None)
    return record


def session_payload(user: dict[str, Any]) -> dict:
    """Build the login/session response for an account."""
    user_id = user["id"]
    org_id = user.get("org_id", DEFAULT_ORG_ID)
    role = user.get("role", "user")
    return {
        "id": user_id,
        "name": user.get("name") or display_name_for(user_id),
        "role": role,
        "title": user.get("title") or title_for(user_id, role),
        "org_id": org_id,
        "access_token": issue_token(user_id, org_id, role),
        "id_token": issue_token(user_id, org_id, role),
        "token_type": "Bearer",
        "expires_in": TOKEN_TTL_SECS,
    }


def capabilities(role: str) -> list[str]:
    """Return capability list for the given role."""
    caps = ["chat", "employees", "resources", "memory", "schedule", "mode:professional"]
    if role == "admin":
        caps += [
            "admin:access",
            "admin:users:read",
            "admin:resources:read",
            "admin:audit:read",
            "admin:policies:read",
        ]
    return caps


def accounts_payload() -> list[dict]:
    """Development account list (non-sensitive)."""
    accounts = ["mock-admin", "mock-user", "user-li"]
    return [
        {
            "id": uid,
            "name": display_name_for(uid),
            "role": role_for(uid),
            "title": title_for(uid, role_for(uid)),
            "org_id": DEFAULT_ORG_ID,
        }
        for uid in accounts
    ]


def me_payload(
    user: dict[str, Any] | None,
    user_id: str,
    role: str,
    org_id: str,
    preferences: dict[str, str],
) -> dict:
    """Build the /me response payload."""
    if user:
        user_id = user["id"]
        role = user.get("role", role)
        org_id = user.get("org_id", org_id)
        name = user.get("name") or display_name_for(user_id)
    else:
        name = display_name_for(user_id)
    org = default_org()
    return {
        "user": {
            "id": user_id,
            "name": name,
            "org_id": org_id,
        },
        "org": {"id": org_id, "name": org["name"] if org_id == DEFAULT_ORG_ID else org_id},
        "role": role,
        "capabilities": capabilities(role),
        "preferences": preferences,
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


def oidc_config() -> dict:
    """Read OIDC configuration from environment."""
    issuer = os.getenv("AGENTSCOPE_OIDC_ISSUER", "")
    client_id = os.getenv("AGENTSCOPE_OIDC_CLIENT_ID", "")
    return {
        "enabled": bool(issuer and client_id),
        "issuer": issuer,
        "client_id": client_id,
        "redirect_uri": os.getenv("AGENTSCOPE_OIDC_REDIRECT_URI", "/login"),
    }


async def list_users(session_factory, org_id: str) -> list[dict[str, Any]]:
    return await SqlUserRepository(session_factory).list(org_id)


async def create_user(
    session_factory,
    org_id: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    username = str(body.get("username") or body.get("userId") or "").strip()
    if not username:
        raise AuthError(422, "username_required")
    if not _USERNAME_RE.match(username):
        raise AuthError(422, "invalid_username")
    password = str(body.get("password") or "")
    if len(password) < 6:
        raise AuthError(422, "password_too_short")
    role = body.get("role") or "user"
    if role not in ("user", "admin"):
        raise AuthError(422, "invalid_role")
    repo = SqlUserRepository(session_factory)
    if await repo.get(username) is not None:
        raise AuthError(409, "username_exists")
    name = str(body.get("name") or username).strip() or username
    title = str(
        body.get("title") or ("系统管理员" if role == "admin" else "业务岗"),
    ).strip() or ("系统管理员" if role == "admin" else "业务岗")
    return await repo.create(
        {
            "id": username,
            "password_hash": hash_password(password),
            "name": name,
            "role": role,
            "title": title,
            "org_id": org_id,
            "status": "active",
        },
    )


async def update_user(
    session_factory,
    org_id: str,
    target_id: str,
    body: dict[str, Any],
    actor_id: str,
) -> dict[str, Any]:
    repo = SqlUserRepository(session_factory)
    target = await repo.get(target_id, org_id)
    if target is None:
        raise AuthError(404, "user_not_found")
    if body.get("role") is not None and body["role"] not in ("user", "admin"):
        raise AuthError(422, "invalid_role")
    if body.get("status") is not None and body["status"] not in ("active", "disabled"):
        raise AuthError(422, "invalid_status")
    if target_id == actor_id and (
        body.get("role") is not None or body.get("status") is not None
    ):
        raise AuthError(422, "cannot_modify_self")
    if body.get("role") is not None:
        target["role"] = body["role"]
    if body.get("status") is not None:
        target["status"] = body["status"]
    if body.get("title") is not None:
        target["title"] = str(body["title"]).strip() or target["title"]
    return await repo.save(target)
