# -*- coding: utf-8 -*-
"""Workbench auth services: login payload, capabilities, /me and preferences."""
import json
import os

from ..security import (
    DEFAULT_ORG_ID,
    TOKEN_TTL_SECS,
    default_org,
    display_name_for,
    issue_token,
    role_for,
    title_for,
)

DEFAULT_PREFERENCES = {"uiMode": "professional"}
PREFERENCES_KEY = "agentscope:user_prefs:{user_id}"
# Fallback for storage backends without a Redis client (e.g. in-memory fakes).
_PREFERENCES: dict[str, dict[str, str]] = {}


def redis_client(storage):
    """Return a Redis client when the storage backend exposes one."""
    getter = getattr(storage, "get_client", None)
    if getter is None:
        return None
    try:
        return getter()
    except Exception:
        return None


async def load_preferences(storage, user_id: str) -> dict[str, str]:
    """Read persisted UI preferences, falling back to defaults."""
    client = redis_client(storage)
    if client is None:
        return dict(_PREFERENCES.get(user_id, DEFAULT_PREFERENCES))
    raw = await client.get(PREFERENCES_KEY.format(user_id=user_id))
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("uiMode") in ("normal", "professional"):
                return {"uiMode": data["uiMode"]}
        except (TypeError, ValueError):
            pass
    return dict(DEFAULT_PREFERENCES)


async def save_preferences(storage, user_id: str, prefs: dict[str, str]) -> None:
    """Persist UI preferences."""
    client = redis_client(storage)
    if client is None:
        _PREFERENCES[user_id] = dict(prefs)
        return
    await client.set(PREFERENCES_KEY.format(user_id=user_id), json.dumps(prefs))


def session_payload(user_id: str, org_id: str, role: str) -> dict:
    """Build the login/session response for a user."""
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
    user_id: str,
    role: str,
    org_id: str,
    preferences: dict[str, str],
) -> dict:
    """Build the /me response payload."""
    org = default_org()
    return {
        "user": {
            "id": user_id,
            "name": display_name_for(user_id),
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
