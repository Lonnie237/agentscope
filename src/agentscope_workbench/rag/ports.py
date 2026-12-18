# -*- coding: utf-8 -*-
"""RAG provider 端口定义（Workbench 对上层知识库服务的抽象边界）。

HTTP 层与归属策略只依赖本端口的语义；当前默认由
``AgentScopeRagProvider`` 适配上游 ``KnowledgeBaseService``，
后续接外部 RAG 服务时只需实现同一端口。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, IO, AsyncIterator


class RagProvider(ABC):
    """Workbench 知识库 HTTP 层使用的最小 provider 契约。

    所有方法都以调用方 ``user_id`` 作为身份视图，具体鉴权/共享规则由
    provider 实现内部复用上游 ResourceAccessService 完成。
    """

    #: provider 标识，写入 Workbench 归属映射表，便于后续多 provider 路由
    name: str

    @abstractmethod
    async def create_knowledge_base(
        self,
        *,
        user_id: str,
        name: str,
        description: str,
        embedding_model_config: Any,
        chunker_config: Any,
    ) -> Any:
        """为指定用户创建知识库并返回包含 ``id`` 的记录对象。"""
        ...

    @abstractmethod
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
        """列出调用方可见的知识库视图（含共享只读资源）及过滤后的总数。"""
        ...

    @abstractmethod
    async def update_knowledge_base(
        self,
        *,
        user_id: str,
        knowledge_base_id: str,
        name: str | None,
        description: str | None,
    ) -> Any:
        """更新知识库可变字段（名称、描述）；无权限时由实现抛出 HTTP 异常。"""
        ...

    @abstractmethod
    async def delete_knowledge_base(self, *, user_id: str, knowledge_base_id: str) -> None:
        """删除知识库及其向量集合、文档记录和 blob（Workbench 映射由调用方清理）。"""
        ...

    @abstractmethod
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
        """把上传流写入 blob、登记 pending 文档并投递索引任务。"""
        ...

    @abstractmethod
    async def delete_document(
        self,
        *,
        user_id: str,
        knowledge_base_id: str,
        document_id: str,
    ) -> None:
        """删除文档对应的向量、存储记录与 blob。"""
        ...

    @abstractmethod
    async def stream_document_content(
        self,
        *,
        user_id: str,
        knowledge_base_id: str,
        document_id: str,
    ) -> tuple[Any, int | None, AsyncIterator[bytes]]:
        """返回 ``(文档记录, 字节数, 异步字节流)``，供原文预览/下载使用。"""
        ...

    @abstractmethod
    def status(self) -> dict[str, Any]:
        """返回当前 provider 的非敏感运行状态。"""
        ...
