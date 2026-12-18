# -*- coding: utf-8 -*-
"""Fork-local token auth helpers (stdlib HMAC tokens for dev/real-mode slice).

Production deployments can replace ``issue_token`` / ``verify_token`` with
OIDC-issued JWTs; the rest of the app only depends on ``sub`` (user id),
``org_id`` and ``role`` claims.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

DEFAULT_ORG_ID = os.getenv("AGENTSCOPE_ORG_ID", "org-finance")
DEFAULT_ORG_NAME = os.getenv("AGENTSCOPE_ORG_NAME", "财务共享中心")
TOKEN_TTL_SECS = int(os.getenv("AGENTSCOPE_TOKEN_TTL", "3600"))
_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(48)
_ADMIN_IDS_DEFAULT = {"admin", "mock-admin"}
DISPLAY_NAMES = {"mock-user": "周老师", "mock-admin": "管理员", "admin": "管理员"}

# Canonical provider keys used by policies/entitlements; upstream credential
# schema discriminators carry a ``_credential`` suffix.
PROVIDER_KEYS = {
    "openai_credential": "openai",
    "deepseek_credential": "deepseek",
    "dashscope_credential": "dashscope",
    "anthropic_credential": "anthropic",
    "gemini_credential": "gemini",
    "moonshot_credential": "moonshot",
    "zhipu_credential": "zhipu",
    "minimax_credential": "minimax",
    "ollama_credential": "ollama",
    "xai_credential": "xai",
    "volcengine_credential": "volcengine",
}


def provider_for_credential_type(credential_type: str) -> str:
    """Map a credential schema ``type`` to its policy provider key."""
    if credential_type in PROVIDER_KEYS:
        return PROVIDER_KEYS[credential_type]
    if credential_type.endswith("_credential"):
        return credential_type[: -len("_credential")]
    return credential_type


def credential_type_for_provider(provider: str) -> str:
    """Resolve a policy provider key back to its credential schema type."""
    for credential_type, key in PROVIDER_KEYS.items():
        if key == provider:
            return credential_type
    return provider if provider.endswith("_credential") else f"{provider}_credential"


_PASSWORD_ITERATIONS = 120_000


def hash_password(password: str, iterations: int = _PASSWORD_ITERATIONS) -> str:
    """Hash a plaintext password with PBKDF2-HMAC-SHA256."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return (
        f"pbkdf2_sha256${iterations}$"
        f"{base64.b64encode(salt).decode('ascii')}$"
        f"{base64.b64encode(digest).decode('ascii')}"
    )


def verify_password(password: str, encoded: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2 hash."""
    try:
        algorithm, iterations_text, salt_b64, digest_b64 = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_text)
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(digest_b64.encode("ascii"))
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


def _auth_secret() -> str:
    configured = os.getenv("AGENTSCOPE_AUTH_SECRET", "").strip()
    if configured:
        return configured
    env = os.getenv("AGENTSCOPE_ENV", "development").lower()
    if env in {"prod", "production"}:
        raise RuntimeError(
            "AGENTSCOPE_AUTH_SECRET must be set in production environments",
        )
    return _EPHEMERAL_DEV_SECRET


def admin_ids() -> set[str]:
    raw = os.getenv("AGENTSCOPE_ADMIN_IDS", "").strip()
    if not raw:
        return set(_ADMIN_IDS_DEFAULT)
    return {item.strip() for item in raw.split(",") if item.strip()}


def default_org() -> dict[str, str]:
    return {"id": DEFAULT_ORG_ID, "name": DEFAULT_ORG_NAME}


def role_for(user_id: str) -> str:
    return "admin" if user_id in admin_ids() else "user"


def display_name_for(user_id: str) -> str:
    return DISPLAY_NAMES.get(user_id, user_id)


def title_for(user_id: str, role: str) -> str:
    if role == "admin":
        return "系统管理员"
    return "资金岗" if user_id == "mock-user" else "业务岗"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _sign(body: str) -> str:
    digest = hmac.new(
        _auth_secret().encode("utf-8"),
        body.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return _b64url(digest)


def issue_token(user_id: str, org_id: str = DEFAULT_ORG_ID, role: str | None = None) -> str:
    payload: dict[str, Any] = {
        "sub": user_id,
        "org_id": org_id,
        "role": role or role_for(user_id),
        "exp": int(time.time()) + TOKEN_TTL_SECS,
        "iat": int(time.time()),
    }
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_sign(body)}"


def verify_token(token: str) -> dict[str, Any] | None:
    try:
        body, sig = token.split(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(sig, _sign(body)):
        return None
    try:
        payload = json.loads(_b64url_decode(body).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict) or not payload.get("sub"):
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    return payload


def identity_from_headers(headers: Any) -> dict[str, str] | None:
    """Resolve (user_id, org_id, role) from Bearer token or legacy header."""
    auth = headers.get("authorization") or headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        payload = verify_token(auth[7:].strip())
        if payload:
            user_id = str(payload["sub"])
            org_id = str(payload.get("org_id") or DEFAULT_ORG_ID)
            role = str(payload.get("role") or role_for(user_id))
            return {"user_id": user_id, "org_id": org_id, "role": role}
        return None
    x_user = headers.get("x-user-id") or headers.get("X-User-ID") or ""
    if x_user:
        return {
            "user_id": x_user,
            "org_id": DEFAULT_ORG_ID,
            "role": role_for(x_user),
        }
    return None
