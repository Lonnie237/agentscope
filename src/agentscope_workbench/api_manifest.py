# -*- coding: utf-8 -*-
"""Static Workbench API service catalog.

This is the first draft of the API management manifest; HTTP endpoints for
the admin catalog page will read from this list in a later phase.
"""

API_SERVICES: tuple[dict, ...] = (
    {
        "id": "workbench-core",
        "name": "Workbench 自有核心",
        "ownership": "owned",
        "provider": "workbench",
        "contract_version": "v1",
        "status": "scaffold",
        "endpoints": ["/wb/v1/health", "/wb/v1/meta"],
    },
    {
        "id": "agentscope-upstream",
        "name": "AgentScope 原生服务（兜底）",
        "ownership": "adapter",
        "provider": "agentscope",
        "contract_version": "v1",
        "status": "fallback",
        "endpoints": [],
    },
    {
        "id": "external-services",
        "name": "OIDC / MCP / 渠道 / 语音",
        "ownership": "external",
        "provider": "config",
        "contract_version": "v1",
        "status": "disabled",
        "endpoints": [],
    },
)
