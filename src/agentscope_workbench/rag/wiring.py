# -*- coding: utf-8 -*-
"""Build the upstream KB manager, persistent vector store and blob store."""
from __future__ import annotations

from typing import Any

from ..config import get_rag_settings


def build_rag_runtime(storage: Any, data_dir: str | None = None) -> dict[str, Any]:
    """Return ``create_app`` keyword arguments for the configured RAG mode."""
    settings = get_rag_settings(data_dir)
    if not settings.enabled or settings.provider != "agentscope":
        return {
            "knowledge_base_manager": None,
            "blob_store": None,
            "enable_index_worker": False,
        }

    from agentscope.app.rag.blob_store import LocalBlobStore
    from agentscope.app.rag.knowledge_base_manager import CollectionPerKbManager
    from agentscope.rag import ApproxTokenChunker, QdrantStore

    if settings.vector_mode == "remote":
        vector_store = QdrantStore(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
        )
    elif settings.vector_mode == "memory":
        vector_store = QdrantStore(location=":memory:")
    else:
        assert settings.qdrant_path is not None
        settings.qdrant_path.mkdir(parents=True, exist_ok=True)
        vector_store = QdrantStore(path=str(settings.qdrant_path))

    settings.blob_dir.mkdir(parents=True, exist_ok=True)
    return {
        "knowledge_base_manager": CollectionPerKbManager(
            storage=storage,
            vector_store=vector_store,
        ),
        "knowledge_chunkers": [ApproxTokenChunker],
        "blob_store": LocalBlobStore(root_dir=str(settings.blob_dir)),
        "enable_index_worker": settings.index_worker,
    }
