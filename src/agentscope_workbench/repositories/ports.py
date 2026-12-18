# -*- coding: utf-8 -*-
"""Workbench 自有数据仓储端口（协议定义）。

Service 只依赖这些 Protocol，不直接依赖具体数据库驱动；
SQLAlchemy 实现在 ``repositories/sql.py``，契约测试见
``tests/workbench_repository_contract_test.py``（可注入外部库 URL）。
RAG 归属映射与共享授权另见 ``repositories/rag.py``。
"""
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class PreferenceRepository(Protocol):
    """界面偏好仓储：按 org + user 读写 uiMode。"""

    async def load(self, org_id: str, user_id: str) -> dict[str, str] | None: ...

    async def save(
        self, org_id: str, user_id: str, prefs: dict[str, str]
    ) -> dict[str, str]: ...


@runtime_checkable
class UserRepository(Protocol):
    """用户账号仓储：查询、创建、更新与按组织列出。"""

    async def get(self, user_id: str, org_id: str | None = None) -> dict[str, Any] | None: ...

    async def create(self, data: dict[str, Any]) -> dict[str, Any]: ...

    async def save(self, data: dict[str, Any]) -> dict[str, Any]: ...

    async def list(self, org_id: str | None = None) -> list[dict[str, Any]]: ...


@runtime_checkable
class MemoryRepository(Protocol):
    """分层记忆仓储：按 org/user/scope/agent 查询，支持软删与恢复。"""

    async def list(
        self,
        org_id: str,
        user_id: str,
        scope: str | None = None,
        agent_id: str | None = None,
    ) -> list[dict[str, Any]]: ...

    async def create(
        self,
        org_id: str,
        user_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]: ...

    async def get(
        self,
        org_id: str,
        user_id: str,
        entry_id: str,
    ) -> dict[str, Any] | None: ...

    async def save(
        self,
        org_id: str,
        user_id: str,
        record: dict[str, Any],
    ) -> dict[str, Any]: ...


@runtime_checkable
class FileRepository(Protocol):
    """文件元数据仓储：按 org/user 隔离保存、读取与列表。"""

    async def save(
        self,
        org_id: str,
        user_id: str,
        record: dict[str, Any],
    ) -> dict[str, Any]: ...

    async def get(
        self,
        org_id: str,
        user_id: str,
        file_id: str,
    ) -> dict[str, Any] | None: ...

    async def list(self, org_id: str, user_id: str) -> list[dict[str, Any]]: ...
