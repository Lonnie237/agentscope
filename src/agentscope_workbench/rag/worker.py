# -*- coding: utf-8 -*-
"""独立 RAG 索引 worker 的后端装配入口。

多实例/生产部署时，API 进程应设置 ``WORKBENCH_RAG_INDEX_WORKER=0``，
由独立 worker 进程消费消息总线上的索引任务（避免每个 API 副本都启动
内嵌 IndexWorker，也避免本地 Qdrant 多进程写冲突时误用本地模式）。

启动方式（见 ``scripts/rag_index_worker.py``）：
    AGENTSCOPE_WORKER_BOOTSTRAP=agentscope_workbench.rag.worker:bootstrap_worker \\
        .venv/bin/python -m agentscope.app.rag.index_worker

本模块复用 Workbench 的数据库、Redis 总线、Qdrant、blob 目录配置，
保证 API 与 worker 指向同一套持久化后端。
"""
from __future__ import annotations

import os
from typing import Any


def bootstrap_worker() -> dict[str, Any]:
    """返回上游 ``run_worker`` 所需的 kwargs（storage/message_bus/blob/manager/parsers）。"""
    from agentscope.app.message_bus import RedisMessageBus
    from agentscope.app.storage import AsyncSQLAlchemyStorage
    from agentscope.rag import TextParser

    from ..config import get_agentscope_database_url, get_workbench_paths
    from .wiring import build_rag_runtime

    # 确保工作目录存在；迁移由复用同一 SQLite/外部库的 API 入口或本进程 auto_migrate 保证
    get_workbench_paths().ensure()
    storage = AsyncSQLAlchemyStorage(
        get_agentscope_database_url(),
        auto_migrate=True,
    )
    # 复用与 API 完全一致的 RAG 运行时配置（向量库路径/远程 URL、blob 目录）
    runtime = build_rag_runtime(storage)
    if runtime.get("knowledge_base_manager") is None or runtime.get("blob_store") is None:
        raise RuntimeError(
            "RAG 运行时未启用或 provider 不受支持，无法启动独立索引 worker",
        )
    redis_host = os.getenv("REDIS_HOST", "localhost")
    redis_port = int(os.getenv("REDIS_PORT", "6379"))
    redis_db = int(os.getenv("REDIS_DB", "0"))
    return {
        "storage": storage,
        "message_bus": RedisMessageBus(
            host=redis_host,
            port=redis_port,
            db=redis_db,
        ),
        "blob_store": runtime["blob_store"],
        "knowledge_base_manager": runtime["knowledge_base_manager"],
        # 与 API create_app 默认解析器保持一致（纯文本解析）
        "parsers": [TextParser()],
        "chunkers": runtime.get("knowledge_chunkers"),
    }
