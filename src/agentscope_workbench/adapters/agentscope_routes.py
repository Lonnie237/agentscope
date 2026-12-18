# -*- coding: utf-8 -*-
"""Workbench 路由挂载白名单：只显式暴露需要的上游 AgentScope 路由。

Phase 1 最小垂直链路统一挂在稳定的 ``/wb/v1`` 前缀下；
新增上游能力时在这里显式加入，绝不整包镜像上游应用。
认证/偏好等由 Workbench 自有路由处理（见 ``api/auth.py``），
旧根路径仍保留作为兼容别名。
"""
from fastapi import APIRouter
from fastapi.routing import APIRoute

from agentscope.app._extensions import ext_session_router
from agentscope.app._router import (
    agent_router,
    chat_router,
    credential_router,
    knowledge_base_router,
    model_router,
    session_router,
)

# 知识库核心路径由 ``agentscope_workbench.api.rag`` 接管；
# 这里记录已被覆盖的「方法 + 相对路径」，用于过滤上游路由，避免重复注册与 OpenAPI 冲突。
# adapter 仅继续暴露 embedding_models、chunkers、search、download_token、retry 等剩余能力。
_KB_OVERRIDDEN = {
    ("POST", "/"),
    ("GET", "/"),
    ("PATCH", "/{knowledge_base_id}"),
    ("DELETE", "/{knowledge_base_id}"),
    ("GET", "/{knowledge_base_id}/documents/{document_id}"),
    ("GET", "/{knowledge_base_id}/documents/status"),
    ("POST", "/{knowledge_base_id}/documents"),
    ("DELETE", "/{knowledge_base_id}/documents/{document_id}"),
}


def _build_kb_adapter_router() -> APIRouter:
    """构造过滤后的上游知识库 router：跳过 Workbench 已接管的接口。"""
    adapter = APIRouter(tags=["knowledge_base_adapter"])
    for route in knowledge_base_router.routes:
        if not isinstance(route, APIRoute):
            continue
        # 上游路由的 path 已带 /knowledge_bases 前缀，先还原成相对路径再匹配
        relative = route.path.removeprefix("/knowledge_bases") or "/"
        methods = set(route.methods or ())
        if methods and all((method, relative) in _KB_OVERRIDDEN for method in methods):
            continue
        adapter.routes.append(route)
    return adapter


# 在导入阶段一次性构建过滤结果，供下方 UPSTREAM_ROUTERS 使用
KB_ADAPTER_ROUTER = _build_kb_adapter_router()

UPSTREAM_ROUTERS = (
    ext_session_router,
    agent_router,
    session_router,
    chat_router,
    credential_router,
    model_router,
    KB_ADAPTER_ROUTER,
)


def include_upstream_routes(router: APIRouter) -> None:
    """把白名单中的上游路由挂载到 Workbench 路由器。"""
    for upstream in UPSTREAM_ROUTERS:
        router.include_router(upstream)
