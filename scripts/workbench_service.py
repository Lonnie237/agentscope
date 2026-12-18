# -*- coding: utf-8 -*-
"""Workbench 后端本地开发入口（BFF + 上游 AgentScope 应用）。

启动前会确保工作目录存在并执行 Workbench 自有 Alembic 迁移；
随后装配 SQL 存储、Redis 消息总线、默认拒绝策略与 RAG 运行时配置。

用法：
    .venv/bin/python scripts/workbench_service.py
"""
import os

import uvicorn
from fastapi.middleware import Middleware
from fastapi.middleware.cors import CORSMiddleware

from agentscope.app import create_app
from agentscope.app.message_bus import RedisMessageBus
from agentscope.app.storage import AsyncSQLAlchemyStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope_workbench.config import (
    get_agentscope_database_url,
    get_workbench_paths,
)
from agentscope_workbench.db.migrate import upgrade_head
from agentscope_workbench.rag.policy import WorkbenchResourceAccessPolicy
from agentscope_workbench.rag.wiring import build_rag_runtime

paths = get_workbench_paths().ensure()
upgrade_head()

redis_host = os.getenv("REDIS_HOST", "localhost")
redis_port = int(os.getenv("REDIS_PORT", "6379"))
redis_db = int(os.getenv("REDIS_DB", "0"))
storage = AsyncSQLAlchemyStorage(
    get_agentscope_database_url(),
    auto_migrate=True,
)

app = create_app(
    storage=storage,
    message_bus=RedisMessageBus(host=redis_host, port=redis_port, db=redis_db),
    workspace_manager=LocalWorkspaceManager(str(paths.agentscope_workspaces)),
    # 资源策略：仅允许同组织可见知识库只读共享，其余资源保持默认拒绝
    resource_access_policy=WorkbenchResourceAccessPolicy(),
    # RAG 运行时：Qdrant 本地/远程、blob 目录与索引 worker 均由环境变量决定
    **build_rag_runtime(storage),
    extra_middlewares=[
        Middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_methods=["*"],
            allow_headers=["*"],
        ),
    ],
)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.getenv("WORKBENCH_HOST", "127.0.0.1"),
        port=int(os.getenv("WORKBENCH_PORT", "32500")),
        log_level=os.getenv("WORKBENCH_LOG_LEVEL", "info"),
    )
