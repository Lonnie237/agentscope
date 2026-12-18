# -*- coding: utf-8 -*-
"""Workbench auth services: login payload, capabilities, /me and preferences."""
import os

from ..repositories.sql import SqlPreferenceRepository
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
