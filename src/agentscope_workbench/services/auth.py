# -*- coding: utf-8 -*-
"""Workbench 认证服务：账号密码校验、登录返回、/me 组装与偏好读写。

- 账号真相源为 SQL 表 ``wb_users``（PBKDF2 密码哈希）；
- 首次登录/鉴权时确保默认管理员账号存在（开发环境引导）；
- token 由 ``security.py`` 用 HMAC 签发，payload 仅含 sub/org_id/role/exp/iat。
"""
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

# 新用户未设置偏好时的默认界面模式
DEFAULT_PREFERENCES = {"uiMode": "professional"}
# 用户名规则：字母数字开头，允许点/下划线/中划线，最长 64 位
_USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class AuthError(Exception):
    """认证/用户领域错误，携带 HTTP 状态码与稳定错误码 detail。"""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def default_admin_username() -> str:
    """默认管理员账号名（可用 AGENTSCOPE_DEFAULT_ADMIN_USERNAME 覆盖）。"""
    return os.getenv("AGENTSCOPE_DEFAULT_ADMIN_USERNAME", "admin").strip() or "admin"


def default_admin_password() -> str:
    """默认管理员初始密码（可用 AGENTSCOPE_DEFAULT_ADMIN_PASSWORD 覆盖）。"""
    return os.getenv("AGENTSCOPE_DEFAULT_ADMIN_PASSWORD", "Admin@123456")


async def load_preferences(
    session_factory,
    org_id: str,
    user_id: str,
) -> dict[str, str]:
    """从 SQL 真相库读取界面偏好；不存在时返回默认偏好。"""
    repo = SqlPreferenceRepository(session_factory)
    stored = await repo.load(org_id, user_id)
    return stored or dict(DEFAULT_PREFERENCES)


async def save_preferences(
    session_factory,
    org_id: str,
    user_id: str,
    prefs: dict[str, str],
) -> dict[str, str]:
    """把界面偏好写入 SQL 真相库并返回规范化结果。"""
    repo = SqlPreferenceRepository(session_factory)
    return await repo.save(org_id, user_id, prefs)


async def get_user(session_factory, user_id: str) -> dict[str, Any] | None:
    """按账号 ID 读取公开用户信息（不含密码哈希）。"""
    return await SqlUserRepository(session_factory).get(user_id)


async def ensure_default_admin(session_factory) -> dict[str, Any]:
    """确保引导管理员账号存在；已存在则直接返回，不覆盖密码。"""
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
    """校验账号密码，返回去掉密码哈希的用户记录；失败抛出 AuthError。"""
    if not username:
        raise AuthError(422, "username_required")
    if not password:
        raise AuthError(422, "password_required")
    # 确保默认管理员可用，随后再用统一密码校验流程验证
    await ensure_default_admin(session_factory)
    repo = SqlUserRepository(session_factory)
    record = await repo.get_with_password(username)
    # 账号不存在与密码错误统一返回 invalid_credentials，避免账号枚举
    if record is None or not verify_password(password, record.get("password_hash", "")):
        raise AuthError(401, "invalid_credentials")
    if record.get("status") != "active":
        raise AuthError(403, "user_disabled")
    record.pop("password_hash", None)
    return record


def session_payload(user: dict[str, Any]) -> dict:
    """组装登录响应：账号信息 + access/id token + 过期秒数。"""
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
    """按角色返回能力列表；管理员额外拥有管理与只读治理能力。"""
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
    """开发环境账号列表（仅非敏感字段，用于登录页快捷展示）。"""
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
    """组装 /me 响应：用户、组织、角色、能力、偏好与前端权益矩阵。"""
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
        # 权益字段保持与前端 Mock 契约一致，当前为默认组织策略快照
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
    """从环境变量读取 OIDC 配置；issuer/client_id 同时存在才视为启用。"""
    issuer = os.getenv("AGENTSCOPE_OIDC_ISSUER", "")
    client_id = os.getenv("AGENTSCOPE_OIDC_CLIENT_ID", "")
    return {
        "enabled": bool(issuer and client_id),
        "issuer": issuer,
        "client_id": client_id,
        "redirect_uri": os.getenv("AGENTSCOPE_OIDC_REDIRECT_URI", "/login"),
    }


async def list_users(session_factory, org_id: str) -> list[dict[str, Any]]:
    """列出指定组织下的全部用户（公开字段）。"""
    return await SqlUserRepository(session_factory).list(org_id)


async def create_user(
    session_factory,
    org_id: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    """管理员创建用户：校验用户名/密码/角色并哈希密码后落库。"""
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
    # 未指定岗位时按角色给默认值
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
    """管理员更新用户角色/状态/岗位；禁止管理员修改自己的角色或状态。"""
    repo = SqlUserRepository(session_factory)
    target = await repo.get(target_id, org_id)
    if target is None:
        raise AuthError(404, "user_not_found")
    if body.get("role") is not None and body["role"] not in ("user", "admin"):
        raise AuthError(422, "invalid_role")
    if body.get("status") is not None and body["status"] not in ("active", "disabled"):
        raise AuthError(422, "invalid_status")
    # 防止管理员把自己降权/禁用导致失联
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
