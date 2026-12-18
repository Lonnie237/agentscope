# -*- coding: utf-8 -*-
"""Repository ports for Workbench-owned persistence.

Services depend on these protocols, not on a concrete database driver.
SQLAlchemy implementations live in ``repositories/sql.py``; the legacy
Redis-backed implementations remain transitional until M1.
"""
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class PreferenceRepository(Protocol):
    async def load(self, org_id: str, user_id: str) -> dict[str, str] | None: ...

    async def save(
        self, org_id: str, user_id: str, prefs: dict[str, str]
    ) -> dict[str, str]: ...


@runtime_checkable
class UserRepository(Protocol):
    async def get(self, user_id: str, org_id: str | None = None) -> dict[str, Any] | None: ...

    async def create(self, data: dict[str, Any]) -> dict[str, Any]: ...

    async def save(self, data: dict[str, Any]) -> dict[str, Any]: ...

    async def list(self, org_id: str | None = None) -> list[dict[str, Any]]: ...


@runtime_checkable
class MemoryRepository(Protocol):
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
