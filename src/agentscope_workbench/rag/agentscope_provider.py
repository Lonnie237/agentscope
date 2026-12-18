# -*- coding: utf-8 -*-
"""基于 AgentScope 上游知识库服务的默认 RAG provider（兜底实现）。"""
from __future__ import annotations

from typing import IO, Any, AsyncIterator

from fastapi import HTTPException, Request, status

from ..config import RagSettings
from .ports import RagProvider


class AgentScopeRagProvider(RagProvider):
    """``RagProvider`` 的 AgentScope 适配器。

    本身不保存业务状态，只把请求转发给 ``app.state.knowledge_base_service``；
    归属映射、可见性校验等 Workbench 侧逻辑留在 HTTP 层与 policy 中。
    """

    name = "agentscope"

    def __init__(self, service: Any, settings: RagSettings) -> None:
        self._service = service
        self._settings = settings

    @classmethod
    def from_request(cls, request: Request, settings: RagSettings) -> "AgentScopeRagProvider":
        """从应用状态取知识库服务；未装配时返回 503，而不是抛 AttributeError。"""
        service = getattr(request.app.state, "knowledge_base_service", None)
        if service is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="rag_unavailable",
            )
        return cls(service, settings)

    async def create_knowledge_base(
        self,
        *,
        user_id: str,
        name: str,
        description: str,
        embedding_model_config: Any,
        chunker_config: Any,
    ) -> Any:
        # 上游会分配向量集合、校验维度策略并持久化 KnowledgeBaseRecord
        return await self._service.create_knowledge_base(
            user_id=user_id,
            name=name,
            description=description,
            embedding_model_config=embedding_model_config,
            chunker_config=chunker_config,
        )

    async def list_knowledge_base_views(
        self,
        user_id: str,
        *,
        knowledge_base_id: str | None = None,
        name: str | None = None,
        page: int = 1,
        page_size: int = 30,
        orderby: str = "create_time",
        desc: bool = True,
    ) -> tuple[list[Any], int]:
        # 上游通过 ResourceAccessService 合并“自己的 KB + 共享可见 KB”
        return await self._service.list_knowledge_base_views(
            user_id,
            knowledge_base_id=knowledge_base_id,
            name=name,
            page=page,
            page_size=page_size,
            orderby=orderby,
            desc=desc,
        )

    async def update_knowledge_base(
        self,
        *,
        user_id: str,
        knowledge_base_id: str,
        name: str | None,
        description: str | None,
    ) -> Any:
        return await self._service.update_knowledge_base(
            user_id=user_id,
            knowledge_base_id=knowledge_base_id,
            name=name,
            description=description,
        )

    async def delete_knowledge_base(self, *, user_id: str, knowledge_base_id: str) -> None:
        # 上游按“向量集合 → 存储记录 → blob”顺序清理；失败时保留原文件以便重试
        await self._service.delete_knowledge_base(user_id, knowledge_base_id)

    async def register_document(
        self,
        *,
        user_id: str,
        knowledge_base_id: str,
        filename: str,
        stream: IO[bytes],
        size: int,
        content_type: str | None,
    ) -> Any:
        # 上游负责写 blob、持久化 pending 记录并经消息总线投递索引任务
        return await self._service.register_document(
            user_id=user_id,
            knowledge_base_id=knowledge_base_id,
            filename=filename,
            stream=stream,
            size=size,
            content_type=content_type,
        )

    async def delete_document(
        self,
        *,
        user_id: str,
        knowledge_base_id: str,
        document_id: str,
    ) -> None:
        await self._service.delete_document(user_id, knowledge_base_id, document_id)

    async def stream_document_content(
        self,
        *,
        user_id: str,
        knowledge_base_id: str,
        document_id: str,
    ) -> tuple[Any, int | None, AsyncIterator[bytes]]:
        return await self._service.stream_document_content(
            user_id=user_id,
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
        )

    def status(self) -> dict[str, Any]:
        """仅返回 provider 与存储模式等非敏感状态。"""
        return {
            "provider": self.name,
            "vector_mode": self._settings.vector_mode,
            "index_worker": self._settings.index_worker,
        }
