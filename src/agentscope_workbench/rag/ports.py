# -*- coding: utf-8 -*-
"""RAG provider port (Workbench-owned boundary above upstream KB services)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, IO, AsyncIterator


class RagProvider(ABC):
    """Minimal provider contract used by the Workbench RAG HTTP layer."""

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
        ...

    @abstractmethod
    async def delete_knowledge_base(self, *, user_id: str, knowledge_base_id: str) -> None:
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
        ...

    @abstractmethod
    async def delete_document(
        self,
        *,
        user_id: str,
        knowledge_base_id: str,
        document_id: str,
    ) -> None:
        ...

    @abstractmethod
    async def stream_document_content(
        self,
        *,
        user_id: str,
        knowledge_base_id: str,
        document_id: str,
    ) -> tuple[Any, int | None, AsyncIterator[bytes]]:
        ...

    @abstractmethod
    def status(self) -> dict[str, Any]:
        ...
