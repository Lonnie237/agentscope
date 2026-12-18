# -*- coding: utf-8 -*-
"""静态 Workbench API 服务目录（管理员只读 API 目录接口的数据源）。

各服务条目记录 id、名称、归属（owned/adapter/external）、provider、
契约版本、阶段状态与端点列表；新增域时同步在此登记。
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
            "/wb/v1/knowledge_bases/{id}/shares",
            "/wb/v1/admin/knowledge-bases/{id}/publish",
            "/wb/v1/admin/knowledge-bases/{id}/unpublish",
            "/wb/v1/admin/rag/reconcile",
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
    """返回带当前上游版本的 API 目录载荷（深拷贝条目，避免调用方修改常量）。"""
    return {
        "api_version": API_VERSION,
        "upstream_version": upstream_version(),
        "services": [dict(item) for item in API_SERVICES],
    }
