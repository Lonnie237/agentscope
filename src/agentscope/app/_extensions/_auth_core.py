# -*- coding: utf-8 -*-
"""Compatibility shim: auth primitives now live in agentscope_workbench."""
from agentscope_workbench.security import (  # noqa: F401
    DEFAULT_ORG_ID,
    DEFAULT_ORG_NAME,
    PROVIDER_KEYS,
    TOKEN_TTL_SECS,
    admin_ids,
    credential_type_for_provider,
    default_org,
    display_name_for,
    identity_from_headers,
    issue_token,
    provider_for_credential_type,
    role_for,
    title_for,
    verify_token,
)

__all__ = [
    "DEFAULT_ORG_ID",
    "DEFAULT_ORG_NAME",
    "PROVIDER_KEYS",
    "TOKEN_TTL_SECS",
    "admin_ids",
    "credential_type_for_provider",
    "default_org",
    "display_name_for",
    "identity_from_headers",
    "issue_token",
    "provider_for_credential_type",
    "role_for",
    "title_for",
    "verify_token",
]
