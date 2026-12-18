# -*- coding: utf-8 -*-
"""独立 RAG 索引 worker 启动脚本（多实例部署用）。

用法：
    WORKBENCH_RAG_INDEX_WORKER=0 .venv/bin/python scripts/workbench_service.py  # API 进程关闭内嵌 worker
    .venv/bin/python scripts/rag_index_worker.py                                # 独立 worker 进程

环境变量与 API 进程保持一致：WORKBENCH_DATA_DIR / WORKBENCH_DATABASE_URL /
AGENTSCOPE_DATABASE_URL / REDIS_HOST / REDIS_PORT / REDIS_DB /
WORKBENCH_RAG_PROVIDER / WORKBENCH_RAG_QDRANT_PATH|URL / WORKBENCH_RAG_BLOB_DIR。
"""
import os

# 默认使用 Workbench 的 bootstrap 装配器；也可由部署方显式覆盖
os.environ.setdefault(
    "AGENTSCOPE_WORKER_BOOTSTRAP",
    "agentscope_workbench.rag.worker:bootstrap_worker",
)

from agentscope.app.rag.index_worker.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()
