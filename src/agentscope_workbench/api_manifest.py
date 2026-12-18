# -*- coding: utf-8 -*-
"""Static Workbench API service catalog.

This is the source of truth for the read-only admin API catalog endpoint.
"""
from .adapters.agentscope import upstream_version
from .config import API_VERSION

API_SERVICES: tuple[dict, ...] = (
    {
        "id": "workbench-core",
        "name": "Workbench 自有核心",
        "ownership": "owned",
        "provider": "workbench",
        "contract_version": "v1",
        "status": "phase-1",
        "endpoints": ["/wb/v1/health", "/wb/v1/meta"],
    },
    {
        "id": "agentscope-upstream",
        "name": "AgentScope 原生服务（兜底）",
        "ownership": "adapter",
        "provider": "agentscope",
        "contract_version": "v1",
        "status": "phase-1",
        "endpoints": [
            "/wb/v1/auth/*",
            "/wb/v1/me",
            "/wb/v1/me/preferences",
            "/wb/v1/agent/*",
            "/wb/v1/sessions/*",
            "/wb/v1/chat/*",
            "/wb/v1/credential/*",
            "/wb/v1/model/*",
        ],
    },
    {
        "id": "workbench-memory",
        "name": "Workbench 记忆（自有域）",
        "ownership": "owned",
        "provider": "workbench",
        "contract_version": "v1",
        "status": "phase-3",
        "endpoints": ["/wb/v1/memory", "/wb/v1/memory/{entry_id}"],
    },
    {
        "id": "workbench-files",
        "name": "Workbench 文件存储（自有域）",
        "ownership": "owned",
        "provider": "workbench",
        "contract_version": "v1",
        "status": "phase-4",
        "endpoints": [
            "/wb/v1/files",
            "/wb/v1/files/{file_id}",
            "/wb/v1/files/{file_id}/download",
        ],
    },
    {
        "id": "workbench-messages",
        "name": "Workbench 消息操作（自有域）",
        "ownership": "owned",
        "provider": "workbench",
        "contract_version": "v1",
        "status": "phase-5",
        "endpoints": [
            "/wb/v1/sessions/{session_id}/messages/{message_id}/feedback",
            "/wb/v1/sessions/{session_id}/messages/{message_id}/regenerate",
            "/wb/v1/sessions/{session_id}/messages/{message_id}/edit-resend",
        ],
    },
    # RAG 域由 Workbench 自有路由 + 归属映射 + RagProvider 端口组成
    {
        "id": "workbench-rag",
        "name": "Workbench 知识库 / RAG（provider 端口 + 归属策略）",
        "ownership": "owned",
        "provider": "agentscope",
        "contract_version": "v1",
        "status": "rag-4",
        "endpoints": [
            "/wb/v1/knowledge_bases/*",
            "/wb/v1/rag/status",
        ],
    },
    {
        "id": "external-services",
        "name": "OIDC / MCP / 渠道 / 语音",
        "ownership": "external",
        "provider": "config",
        "contract_version": "v1",
        "status": "disabled",
        "endpoints": ["/wb/v1/auth/oidc/*"],
    },
)


def get_api_catalog() -> dict:
    """Return the catalog payload with current upstream baseline."""
    return {
        "api_version": API_VERSION,
        "upstream_version": upstream_version(),
        "services": [dict(item) for item in API_SERVICES],
    }
