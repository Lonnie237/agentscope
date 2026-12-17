# -*- coding: utf-8 -*-
"""Response contracts for the Workbench API v1."""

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
    """Developer login payload."""

    userId: str | None = Field(default=None, description="User id (login username).")
    username: str | None = Field(default=None, description="Alias for userId.")


class PreferencesPatch(BaseModel):
    """UI preference update."""

    uiMode: str = Field(description="normal | professional")
