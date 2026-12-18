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
from agentscope.app.message_bus import InMemoryMessageBus
from agentscope.app.storage import RedisStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope_workbench.config import get_workbench_paths
from agentscope_workbench.db.migrate import upgrade_head

paths = get_workbench_paths().ensure()
upgrade_head()

app = create_app(
    storage=RedisStorage(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
    ),
    message_bus=InMemoryMessageBus(),
    workspace_manager=LocalWorkspaceManager(str(paths.agentscope_workspaces)),
    enable_index_worker=False,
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
