# -*- coding: utf-8 -*-
"""Response contracts for the Workbench API v1."""

from typing import Literal

from pydantic import BaseModel, Field


class WorkbenchHealthResponse(BaseModel):
    """Liveness payload for the workbench BFF."""

    status: str = Field(description="ok when the workbench router is serving.")
    service: str
    api_version: str


class WorkbenchMetaResponse(BaseModel):
    """Non-sensitive metadata about the workbench and upstream baseline."""

    service: str
    api_version: str
    upstream_version: str
    data_layout: list[str]


class ApiServiceSummary(BaseModel):
    """One service entry in the workbench API catalog."""

    id: str
    name: str
    ownership: str = Field(description="owned | adapter | external")
    provider: str
    contract_version: str
    status: str
    endpoints: list[str]


class ApiCatalogResponse(BaseModel):
    """Admin read-only API catalog payload."""

    api_version: str
    upstream_version: str
    services: list[ApiServiceSummary]


class LoginRequest(BaseModel):
    """Account/password login payload."""

    userId: str | None = Field(default=None, description="User id (login username).")
    username: str | None = Field(default=None, description="Alias for userId.")
    password: str | None = Field(default=None, description="Account password.")


class CreateUserRequest(BaseModel):
    """Admin create-user payload."""

    username: str = Field(description="Login username / user id.")
    password: str = Field(description="Initial password.")
    name: str | None = None
    role: Literal["user", "admin"] = "user"
    title: str | None = None


class UpdateUserRequest(BaseModel):
    """Admin user update payload."""

    role: Literal["user", "admin"] | None = None
    status: Literal["active", "disabled"] | None = None
    title: str | None = None


class UserResponse(BaseModel):
    """Public account view (never includes password hash)."""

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
    """Admin user list payload."""

    users: list[UserResponse]
    total: int


class PreferencesPatch(BaseModel):
    """UI preference update."""

    uiMode: str = Field(description="normal | professional")


class MemoryEntryResponse(BaseModel):
    """One user/agent layered memory entry."""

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
    """Memory list payload."""

    items: list[MemoryEntryResponse]


class CreateMemoryRequest(BaseModel):
    """Create memory input."""

    scope: str
    agent_id: str | None = None
    content: str
    source_session_id: str | None = None
    source_message_id: str | None = None


class UpdateMemoryRequest(BaseModel):
    """Patch memory input."""

    content: str | None = None
    status: str | None = None


class CreateFileRequest(BaseModel):
    """Base64 upload input for workbench file store."""

    filename: str
    content_base64: str
    mime_type: str | None = None


class FileRecordResponse(BaseModel):
    """Metadata for a workbench-owned stored file."""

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
    """Workbench file list payload."""

    items: list[FileRecordResponse]


class FeedbackRequest(BaseModel):
    """Message feedback payload."""

    value: str | None = None


class FeedbackResponse(BaseModel):
    """Message feedback result."""

    value: Literal["up", "down"] | None = None


class EditResendRequest(BaseModel):
    """Edit-resend payload."""

    text: str


class MessageOpResponse(BaseModel):
    """Response for regenerate / edit-resend."""

    ok: bool
    reply_id: str
