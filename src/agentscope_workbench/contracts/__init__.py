# -*- coding: utf-8 -*-
"""Workbench API v1 请求/响应契约（Pydantic 模型）。

集中定义自有域（认证、用户管理、记忆、文件、消息操作）的公开 DTO；
Chat/Agent/Session 等上游域仍由 AgentScope adapter 自己的 schema 负责。
字段描述保持与前端 TypeScript 类型一致。
"""

from typing import Literal

from pydantic import BaseModel, Field


class WorkbenchHealthResponse(BaseModel):
    """BFF 存活探针响应。"""

    status: str = Field(description="服务正常时为 ok")
    service: str
    api_version: str


class WorkbenchMetaResponse(BaseModel):
    """Workbench 与上游基线的非敏感元信息。"""

    service: str
    api_version: str
    upstream_version: str
    data_layout: list[str]


class ApiServiceSummary(BaseModel):
    """API 目录中的单个服务条目。"""

    id: str
    name: str
    ownership: str = Field(description="owned | adapter | external")
    provider: str
    contract_version: str
    status: str
    endpoints: list[str]


class ApiCatalogResponse(BaseModel):
    """管理员只读 API 目录响应。"""

    api_version: str
    upstream_version: str
    services: list[ApiServiceSummary]


class LoginRequest(BaseModel):
    """账号密码登录请求（兼容 userId/username 两种字段名）。"""

    userId: str | None = Field(default=None, description="用户 ID / 登录用户名")
    username: str | None = Field(default=None, description="userId 的别名")
    password: str | None = Field(default=None, description="账号密码")


class CreateUserRequest(BaseModel):
    """管理员创建用户请求。"""

    username: str = Field(description="登录用户名（同时作为用户 ID）")
    password: str = Field(description="初始密码（至少 6 位）")
    name: str | None = None
    role: Literal["user", "admin"] = "user"
    title: str | None = None


class UpdateUserRequest(BaseModel):
    """管理员修改用户请求（未传字段不改）。"""

    role: Literal["user", "admin"] | None = None
    status: Literal["active", "disabled"] | None = None
    title: str | None = None


class UserResponse(BaseModel):
    """公开用户视图（永不包含密码哈希）。"""

    id: str
    username: str | None = None
    name: str
    role: str
    title: str
    status: str
    org_id: str | None = None
    created_at: str
    updated_at: str | None = None


class UserListResponse(BaseModel):
    """管理员用户列表响应。"""

    users: list[UserResponse]
    total: int


class PreferencesPatch(BaseModel):
    """界面偏好更新请求。"""

    uiMode: str = Field(description="normal | professional")


class MemoryEntryResponse(BaseModel):
    """单条用户级/员工级记忆条目。"""

    id: str
    scope: str
    agent_id: str | None = None
    content: str
    source: str
    source_session_id: str | None = None
    source_message_id: str | None = None
    status: str
    created_at: str
    updated_at: str


class MemoryListResponse(BaseModel):
    """记忆列表响应。"""

    items: list[MemoryEntryResponse]


class CreateMemoryRequest(BaseModel):
    """创建记忆请求。"""

    scope: str
    agent_id: str | None = None
    content: str
    source_session_id: str | None = None
    source_message_id: str | None = None


class UpdateMemoryRequest(BaseModel):
    """修改/恢复记忆请求。"""

    content: str | None = None
    status: str | None = None


class CreateFileRequest(BaseModel):
    """Workbench 文件上传请求（base64）。"""

    filename: str
    content_base64: str
    mime_type: str | None = None


class FileRecordResponse(BaseModel):
    """Workbench 文件元数据视图。"""

    id: str
    org_id: str
    owner_id: str
    scope: str = "personal"
    visibility: str = "private"
    storage_provider: str = "local"
    filename: str
    mime_type: str
    size: int
    sha256: str
    status: str = "active"
    created_at: str
    updated_at: str


class FileListResponse(BaseModel):
    """Workbench 文件列表响应。"""

    items: list[FileRecordResponse]


class FeedbackRequest(BaseModel):
    """消息反馈请求：up / down / null（清除）。"""

    value: str | None = None


class FeedbackResponse(BaseModel):
    """消息反馈结果。"""

    value: Literal["up", "down"] | None = None


class EditResendRequest(BaseModel):
    """编辑重发请求。"""

    text: str


class MessageOpResponse(BaseModel):
    """重新生成 / 编辑重发响应。"""

    ok: bool
    reply_id: str
