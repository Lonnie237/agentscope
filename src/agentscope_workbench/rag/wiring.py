# -*- coding: utf-8 -*-
"""根据配置组装上游知识库管理器、向量库、blob 存储与索引 worker。"""
from __future__ import annotations

import logging
from typing import Any

from ..config import get_rag_settings

logger = logging.getLogger(__name__)


def build_rag_runtime(storage: Any, data_dir: str | None = None) -> dict[str, Any]:
    """返回传给 ``create_app`` 的 RAG 运行时关键字参数。

    - 未启用或 provider 不是 ``agentscope`` 时，不装配上游 KB 服务，
      由 Workbench 的 ``rag/status`` 暴露不可用原因；
    - 向量库支持三种模式：远程 Qdrant、本地磁盘持久化 Qdrant、内存 Qdrant（仅测试用）；
    - blob 统一落 ``WORKBENCH_RAG_BLOB_DIR``（默认工作目录下 rag/blobs）；
    - 默认开启进程内 IndexWorker，上传后任务可自动被消费完成索引。
    """
    settings = get_rag_settings(data_dir)
    if not settings.enabled or settings.provider != "agentscope":
        return {
            "knowledge_base_manager": None,
            "blob_store": None,
            "enable_index_worker": False,
        }

    # 延迟导入上游组件，避免未启用 RAG 时也加载 qdrant / rag 依赖
    from agentscope.app.rag.blob_store import LocalBlobStore
    from agentscope.app.rag.knowledge_base_manager import CollectionPerKbManager
    from agentscope.rag import ApproxTokenChunker, QdrantStore

    if settings.vector_mode == "remote":
        # 远程 Qdrant：多实例/多 worker 部署时使用同一服务地址
        vector_store = QdrantStore(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
        )
    elif settings.vector_mode == "memory":
        # 仅内存：进程退出即丢，只适合测试或临时演示
        vector_store = QdrantStore(location=":memory:")
    else:
        assert settings.qdrant_path is not None
        settings.qdrant_path.mkdir(parents=True, exist_ok=True)
        # 本地磁盘模式：Qdrant 客户端把集合持久化到指定目录
        vector_store = QdrantStore(path=str(settings.qdrant_path))

    settings.blob_dir.mkdir(parents=True, exist_ok=True)
    if not settings.index_worker and settings.vector_mode == "local":
        # 本地 Qdrant 目录由 portalocker 独占加锁：API 与独立 worker 不能同时打开同一路径。
        # 多实例/独立 worker 部署应配置 WORKBENCH_RAG_QDRANT_URL 使用远程 Qdrant。
        logger.warning(
            "WORKBENCH_RAG_INDEX_WORKER=0 且 Qdrant 为本地目录模式：本地目录带独占锁，"
            "API 与独立 worker 进程无法同时访问；请设置 WORKBENCH_RAG_QDRANT_URL 使用远程 Qdrant，"
            "或仅在单进程内嵌 worker 模式运行。",
        )
    return {
        # 每个知识库对应一个向量集合，名称由上游分配
        "knowledge_base_manager": CollectionPerKbManager(
            storage=storage,
            vector_store=vector_store,
        ),
        "knowledge_chunkers": [ApproxTokenChunker],
        "blob_store": LocalBlobStore(root_dir=str(settings.blob_dir)),
        "enable_index_worker": settings.index_worker,
    }
