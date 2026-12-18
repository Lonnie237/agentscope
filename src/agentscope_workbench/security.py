# -*- coding: utf-8 -*-
"""Workbench 本地认证与安全工具（标准库 HMAC token / PBKDF2 密码哈希）。

- 生产环境可将 ``issue_token`` / ``verify_token`` 替换为 OIDC 签发的 JWT，
  其余代码只依赖 payload 中的 ``sub``（用户 ID）、``org_id``、``role``；
- 开发态未配置 ``AGENTSCOPE_AUTH_SECRET`` 时使用进程级随机密钥（重启后 token 失效），
  生产环境（AGENTSCOPE_ENV=production）缺少密钥会直接拒绝签发；
- 密码使用 PBKDF2-HMAC-SHA256 + 随机盐存储，格式：``pbkdf2_sha256$iterations$salt$digest``。
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

# 默认组织与 token 有效期（均支持环境变量覆盖）
DEFAULT_ORG_ID = os.getenv("AGENTSCOPE_ORG_ID", "org-finance")
DEFAULT_ORG_NAME = os.getenv("AGENTSCOPE_ORG_NAME", "财务共享中心")
TOKEN_TTL_SECS = int(os.getenv("AGENTSCOPE_TOKEN_TTL", "3600"))
# 开发态兜底签名密钥：进程重启即变化，旧 token 自动失效
_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(48)
# 未配置 AGENTSCOPE_ADMIN_IDS 时默认的管理员账号
_ADMIN_IDS_DEFAULT = {"admin", "mock-admin"}
DISPLAY_NAMES = {"mock-user": "周老师", "mock-admin": "管理员", "admin": "管理员"}

# 权益/策略使用的标准 provider 键；上游凭证 schema 的 type 带 ``_credential`` 后缀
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
    """把上游凭证 schema type 映射为策略 provider 键。"""
    if credential_type in PROVIDER_KEYS:
        return PROVIDER_KEYS[credential_type]
    if credential_type.endswith("_credential"):
        return credential_type[: -len("_credential")]
    return credential_type


def credential_type_for_provider(provider: str) -> str:
    """把策略 provider 键反向映射回凭证 schema type。"""
    for credential_type, key in PROVIDER_KEYS.items():
        if key == provider:
            return credential_type
    return provider if provider.endswith("_credential") else f"{provider}_credential"


# PBKDF2 迭代次数：兼顾安全与登录响应速度
_PASSWORD_ITERATIONS = 120_000


def hash_password(password: str, iterations: int = _PASSWORD_ITERATIONS) -> str:
    """用 PBKDF2-HMAC-SHA256 + 16 字节随机盐生成可存储的密码哈希。"""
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
    """校验明文密码与存储哈希是否匹配；格式异常一律视为不匹配。"""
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
    # 使用常量时间比较，避免时序侧信道
    return hmac.compare_digest(actual, expected)


def _auth_secret() -> str:
    """获取 token 签名密钥；生产环境未配置时直接报错。"""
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
    """解析管理员账号集合（AGENTSCOPE_ADMIN_IDS 逗号分隔，缺省用内置列表）。"""
    raw = os.getenv("AGENTSCOPE_ADMIN_IDS", "").strip()
    if not raw:
        return set(_ADMIN_IDS_DEFAULT)
    return {item.strip() for item in raw.split(",") if item.strip()}


def default_org() -> dict[str, str]:
    """返回默认组织信息（用于 /me 等只读展示）。"""
    return {"id": DEFAULT_ORG_ID, "name": DEFAULT_ORG_NAME}


def role_for(user_id: str) -> str:
    """按管理员名单推断用户角色（未入库的兼容身份使用）。"""
    return "admin" if user_id in admin_ids() else "user"


def display_name_for(user_id: str) -> str:
    """已知演示账号的显示名映射，其他账号直接回显 ID。"""
    return DISPLAY_NAMES.get(user_id, user_id)


def title_for(user_id: str, role: str) -> str:
    """按角色/演示账号返回默认岗位名称。"""
    if role == "admin":
        return "系统管理员"
    return "资金岗" if user_id == "mock-user" else "业务岗"


def _b64url(data: bytes) -> str:
    """URL 安全 base64 编码并去掉填充。"""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    """URL 安全 base64 解码（补齐缺失的 = 填充）。"""
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _sign(body: str) -> str:
    """对 token body 计算 HMAC-SHA256 签名（URL 安全 base64）。"""
    digest = hmac.new(
        _auth_secret().encode("utf-8"),
        body.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return _b64url(digest)


def issue_token(user_id: str, org_id: str = DEFAULT_ORG_ID, role: str | None = None) -> str:
    """签发 ``body.signature`` 形式的 Bearer token（payload 含 sub/org/role/exp/iat）。"""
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
    """校验签名、结构与过期时间；任何失败返回 None（不抛异常）。"""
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
    """从 Authorization Bearer 或 X-User-ID 兼容头解析 (user_id, org_id, role)。

    Bearer token 存在但无效时返回 None（不继续回退到 X-User-ID，避免伪造绕过）；
    X-User-ID 仅作为开发/旧调用方兼容路径，组织固定为默认组织。
    """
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
