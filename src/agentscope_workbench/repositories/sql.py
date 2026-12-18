# -*- coding: utf-8 -*-
"""Workbench 仓储端口的 SQLAlchemy 实现（用户、偏好、记忆、文件元数据）。

约定：
- 所有 ORM 行离开会话前都转换为普通 dict（时间统一转为 UTC ISO 字符串）；
- 每次操作使用独立 AsyncSession，写操作显式 commit；
- 查询统一带 org_id + owner_id 过滤，防止跨组织/跨用户数据泄露。
"""
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.base import utcnow
from ..db.models import FileRecordRow, MemoryEntryRow, UserPreferenceRow, UserRow


def _iso(value: datetime | None) -> str | None:
    """把数据库时间统一转为带 Z 的 UTC ISO 字符串。"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _dt(value: datetime | str | None, default: datetime | None = None) -> datetime | None:
    """把 ISO 字符串/时间对象解析为 datetime；None 时回退默认值。"""
    if value is None:
        return default
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _memory_dict(row: MemoryEntryRow) -> dict[str, Any]:
    """记忆 ORM 行转公开字典。"""
    return {
        "id": row.id,
        "org_id": row.org_id,
        "owner_id": row.owner_id,
        "scope": row.scope,
        "agent_id": row.agent_id,
        "content": row.content,
        "source": row.source,
        "source_session_id": row.source_session_id,
        "source_message_id": row.source_message_id,
        "status": row.status,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "deleted_at": _iso(row.deleted_at),
    }


def _file_dict(row: FileRecordRow) -> dict[str, Any]:
    """文件元数据 ORM 行转公开字典。"""
    return {
        "id": row.id,
        "org_id": row.org_id,
        "owner_id": row.owner_id,
        "scope": row.scope,
        "visibility": row.visibility,
        "storage_provider": row.storage_provider,
        "object_key": row.object_key,
        "filename": row.filename,
        "mime_type": row.mime_type,
        "size": row.size,
        "sha256": row.sha256,
        "status": row.status,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "deleted_at": _iso(row.deleted_at),
    }


def _user_dict(row: UserRow) -> dict[str, Any]:
    """用户 ORM 行转公开字典（不包含 password_hash）。"""
    return {
        "id": row.id,
        "username": row.id,
        "name": row.name,
        "role": row.role,
        "title": row.title,
        "org_id": row.org_id,
        "status": row.status,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


class SqlUserRepository:
    """登录账号的 SQL 仓储。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get_with_password(self, user_id: str) -> dict[str, Any] | None:
        """仅供认证服务使用：读取包含密码哈希的用户记录。"""
        async with self._session_factory() as session:
            row = await session.get(UserRow, user_id)
            if row is None:
                return None
            data = _user_dict(row)
            data["password_hash"] = row.password_hash
            return data

    async def get(self, user_id: str, org_id: str | None = None) -> dict[str, Any] | None:
        """读取公开用户信息；传入 org_id 时校验组织归属。"""
        async with self._session_factory() as session:
            row = await session.get(UserRow, user_id)
            if row is None or (org_id is not None and row.org_id != org_id):
                return None
            return _user_dict(row)

    async def create(self, data: dict[str, Any]) -> dict[str, Any]:
        """创建账号；缺失字段使用默认值（普通用户/默认组织/active）。"""
        now = utcnow()
        row = UserRow(
            id=data["id"],
            password_hash=data["password_hash"],
            name=data.get("name") or data["id"],
            role=data.get("role", "user"),
            title=data.get("title") or ("系统管理员" if data.get("role") == "admin" else "业务岗"),
            org_id=data.get("org_id", "org-finance"),
            status=data.get("status", "active"),
            created_at=utcnow(),
            updated_at=now,
        )
        async with self._session_factory() as session:
            session.add(row)
            await session.commit()
            return _user_dict(row)

    async def save(self, data: dict[str, Any]) -> dict[str, Any]:
        """按 id 插入或局部更新账号字段（未传字段保持原值）。"""
        async with self._session_factory() as session:
            row = await session.get(UserRow, data["id"])
            if row is None:
                row = UserRow(
                    id=data["id"],
                    password_hash=data["password_hash"],
                    name=data.get("name") or data["id"],
                    role=data.get("role", "user"),
                    title=data.get("title") or "业务岗",
                    org_id=data.get("org_id", "org-finance"),
                    status=data.get("status", "active"),
                    created_at=utcnow(),
                )
                session.add(row)
            else:
                if "password_hash" in data:
                    row.password_hash = data["password_hash"]
                if "name" in data:
                    row.name = data["name"]
                if "role" in data:
                    row.role = data["role"]
                if "title" in data:
                    row.title = data["title"]
                if "org_id" in data:
                    row.org_id = data["org_id"]
                if "status" in data:
                    row.status = data["status"]
            row.updated_at = utcnow()
            await session.commit()
            return _user_dict(row)

    async def list(self, org_id: str | None = None) -> list[dict[str, Any]]:
        """按创建时间升序列出用户；可按组织过滤。"""
        stmt = select(UserRow)
        if org_id is not None:
            stmt = stmt.where(UserRow.org_id == org_id)
        stmt = stmt.order_by(UserRow.created_at.asc())
        async with self._session_factory() as session:
            rows = (await session.scalars(stmt)).all()
            return [_user_dict(row) for row in rows]


class SqlPreferenceRepository:
    """界面偏好仓储（实现 ports.PreferenceRepository）。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def load(self, org_id: str, user_id: str) -> dict[str, str] | None:
        """按联合主键 (org_id, user_id) 读取 uiMode；不存在返回 None。"""
        async with self._session_factory() as session:
            row = await session.get(UserPreferenceRow, (org_id, user_id))
            return {"uiMode": row.ui_mode} if row is not None else None

    async def save(
        self,
        org_id: str,
        user_id: str,
        prefs: dict[str, str],
    ) -> dict[str, str]:
        """插入或更新偏好；缺省 uiMode 保持原值（新记录默认 professional）。"""
        async with self._session_factory() as session:
            row = await session.get(UserPreferenceRow, (org_id, user_id))
            if row is None:
                row = UserPreferenceRow(
                    org_id=org_id,
                    user_id=user_id,
                    ui_mode=prefs.get("uiMode", "professional"),
                    updated_at=utcnow(),
                )
                session.add(row)
            else:
                row.ui_mode = prefs.get("uiMode", row.ui_mode)
                row.updated_at = utcnow()
            await session.commit()
        return {"uiMode": row.ui_mode}


class SqlMemoryRepository:
    """分层记忆仓储（实现 ports.MemoryRepository）。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def list(
        self,
        org_id: str,
        user_id: str,
        scope: str | None = None,
        agent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """列出未删除记忆（新建在前）；支持按 scope 与员工过滤。"""
        stmt = select(MemoryEntryRow).where(
            MemoryEntryRow.org_id == org_id,
            MemoryEntryRow.owner_id == user_id,
            MemoryEntryRow.status != "deleted",
        )
        if scope:
            stmt = stmt.where(MemoryEntryRow.scope == scope)
        if scope == "agent" and agent_id:
            stmt = stmt.where(MemoryEntryRow.agent_id == agent_id)
        stmt = stmt.order_by(MemoryEntryRow.created_at.desc())
        async with self._session_factory() as session:
            rows = (await session.scalars(stmt)).all()
            return [_memory_dict(row) for row in rows]

    async def create(
        self,
        org_id: str,
        user_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        """创建记忆记录；未提供 id 时生成 mem- 前缀 ID。"""
        now = utcnow()
        row = MemoryEntryRow(
            id=data.get("id") or f"mem-{uuid4().hex[:16]}",
            org_id=org_id,
            owner_id=user_id,
            scope=data["scope"],
            agent_id=data.get("agent_id"),
            content=data["content"],
            source=data["source"],
            source_session_id=data.get("source_session_id"),
            source_message_id=data.get("source_message_id"),
            status=data.get("status", "active"),
            created_at=_dt(data.get("created_at"), now) or now,
            updated_at=_dt(data.get("updated_at"), now) or now,
            deleted_at=_dt(data.get("deleted_at")),
        )
        async with self._session_factory() as session:
            session.add(row)
            await session.commit()
            return _memory_dict(row)

    async def get(
        self,
        org_id: str,
        user_id: str,
        entry_id: str,
    ) -> dict[str, Any] | None:
        """按 ID 读取记忆；跨组织/跨用户一律视为不存在。"""
        async with self._session_factory() as session:
            row = await session.get(MemoryEntryRow, entry_id)
            if row is None or row.org_id != org_id or row.owner_id != user_id:
                return None
            return _memory_dict(row)

    async def save(
        self,
        org_id: str,
        user_id: str,
        record: dict[str, Any],
    ) -> dict[str, Any]:
        """插入或更新记忆；status=deleted 时写入 deleted_at，恢复 active 时清空。"""
        async with self._session_factory() as session:
            row = await session.get(MemoryEntryRow, record["id"])
            if row is None or row.org_id != org_id or row.owner_id != user_id:
                # 不存在或归属不匹配：按新记录写入并强制覆盖归属列，避免越权改他人数据
                row = MemoryEntryRow(
                    id=record["id"],
                    org_id=org_id,
                    owner_id=user_id,
                    scope=record["scope"],
                    agent_id=record.get("agent_id"),
                    content=record["content"],
                    source=record["source"],
                    status=record.get("status", "active"),
                    created_at=_dt(record.get("created_at"), utcnow()) or utcnow(),
                    updated_at=utcnow(),
                )
                session.add(row)
            else:
                row.scope = record.get("scope", row.scope)
                row.agent_id = record.get("agent_id", row.agent_id)
                row.content = record.get("content", row.content)
                row.source = record.get("source", row.source)
                row.source_session_id = record.get(
                    "source_session_id", row.source_session_id
                )
                row.source_message_id = record.get(
                    "source_message_id", row.source_message_id
                )
                row.status = record.get("status", row.status)
                row.updated_at = utcnow()
            row.deleted_at = (
                _dt(record.get("deleted_at"), utcnow())
                if record.get("status") == "deleted"
                else None
            )
            await session.commit()
            return _memory_dict(row)


class SqlFileRepository:
    """文件元数据仓储（实现 ports.FileRepository）。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def save(
        self,
        org_id: str,
        user_id: str,
        record: dict[str, Any],
    ) -> dict[str, Any]:
        """插入或更新文件元数据；归属不匹配时按新记录写入当前调用方名下。"""
        now = utcnow()
        async with self._session_factory() as session:
            row = await session.get(FileRecordRow, record["id"])
            if row is None or row.org_id != org_id or row.owner_id != user_id:
                row = FileRecordRow(
                    id=record["id"],
                    org_id=org_id,
                    owner_id=user_id,
                    scope=record.get("scope", "personal"),
                    visibility=record.get("visibility", "private"),
                    storage_provider=record.get("storage_provider", "local"),
                    object_key=record["object_key"],
                    filename=record["filename"],
                    mime_type=record["mime_type"],
                    size=record["size"],
                    sha256=record["sha256"],
                    status=record.get("status", "active"),
                    created_at=_dt(record.get("created_at"), now) or now,
                    updated_at=_dt(record.get("updated_at"), now) or now,
                    deleted_at=_dt(record.get("deleted_at")),
                )
                session.add(row)
            else:
                row.scope = record.get("scope", row.scope)
                row.visibility = record.get("visibility", row.visibility)
                row.storage_provider = record.get(
                    "storage_provider", row.storage_provider
                )
                row.object_key = record.get("object_key", row.object_key)
                row.filename = record.get("filename", row.filename)
                row.mime_type = record.get("mime_type", row.mime_type)
                row.size = record.get("size", row.size)
                row.sha256 = record.get("sha256", row.sha256)
                row.status = record.get("status", row.status)
                row.updated_at = _dt(record.get("updated_at"), now) or now
                row.deleted_at = _dt(record.get("deleted_at"))
            await session.commit()
            return _file_dict(row)

    async def get(
        self,
        org_id: str,
        user_id: str,
        file_id: str,
    ) -> dict[str, Any] | None:
        """按 ID 读取文件元数据；跨组织/跨用户返回 None。"""
        async with self._session_factory() as session:
            row = await session.get(FileRecordRow, file_id)
            if row is None or row.org_id != org_id or row.owner_id != user_id:
                return None
            return _file_dict(row)

    async def list(self, org_id: str, user_id: str) -> list[dict[str, Any]]:
        """列出当前用户未删除文件（新建在前）。"""
        stmt = (
            select(FileRecordRow)
            .where(
                FileRecordRow.org_id == org_id,
                FileRecordRow.owner_id == user_id,
                FileRecordRow.status != "deleted",
            )
            .order_by(FileRecordRow.created_at.desc())
        )
        async with self._session_factory() as session:
            rows = (await session.scalars(stmt)).all()
            return [_file_dict(row) for row in rows]
