# -*- coding: utf-8 -*-
"""Local development entry for the workbench backend (BFF + upstream).

Usage:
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
    resource_access_policy=WorkbenchResourceAccessPolicy(),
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
