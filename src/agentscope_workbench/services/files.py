# -*- coding: utf-8 -*-
"""Workbench 文件存储服务：元数据落 SQL、字节落 FileStore。

职责：
- 文件名清洗（去目录与控制字符，限制长度）；
- base64 严格解码与 10MB 大小上限；
- 对象键使用 ``orgs/{org}/users/{user}/files/{file_id}``，不以用户文件名做物理路径；
- 删除为软删（状态置 deleted），列表过滤已删除记录。
"""
import base64
import binascii
import hashlib
from datetime import datetime, timezone
from pathlib import PurePath
from typing import Any
from uuid import uuid4

from ..config import WorkbenchPaths, get_workbench_paths
from ..repositories.file_store import LocalFileStore
from ..repositories.sql import SqlFileRepository

# 单文件大小上限：10MB
MAX_FILE_BYTES = 10 * 1024 * 1024


class FileValidationError(ValueError):
    """上传输入非法（如 base64 不合法）时抛出的领域错误。"""


class FileTooLargeError(ValueError):
    """上传内容超过大小上限时抛出的领域错误。"""


def _now() -> str:
    """返回 UTC ISO 时间字符串（Z 结尾）。"""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sanitize_filename(filename: str) -> str:
    """清洗文件名：去掉路径部分与控制字符，最长 255 字符，空名回退 unnamed。"""
    name = PurePath(filename.replace("\\", "/")).name.strip()
    name = "".join(ch for ch in name if ch >= " " and ch != "\x7f")
    return name[:255] or "unnamed"


def decode_content(content_base64: str) -> bytes:
    """严格解码 base64 内容，非法输入转为 FileValidationError。"""
    try:
        return base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise FileValidationError("invalid_file_content") from exc


class FileService:
    """Workbench 文件读写应用服务。"""

    def __init__(
        self,
        session_factory: Any,
        paths: WorkbenchPaths | None = None,
    ) -> None:
        # 确保工作目录存在；字节层当前固定使用本地 FileStore 实现
        self._paths = (paths or get_workbench_paths()).ensure()
        self._store = LocalFileStore(self._paths.files)
        self._repo = SqlFileRepository(session_factory)

    async def upload(
        self,
        org_id: str,
        user_id: str,
        filename: str,
        content_base64: str,
        mime_type: str | None = None,
    ) -> dict[str, Any]:
        """校验并保存文件：先写字节，再写元数据，返回完整记录。"""
        safe_name = sanitize_filename(filename)
        data = decode_content(content_base64)
        if len(data) > MAX_FILE_BYTES:
            raise FileTooLargeError("file_too_large")
        file_id = f"file-{uuid4().hex[:16]}"
        # 对象键按组织/用户隔离，避免跨租户路径冲突与文件名注入
        object_key = f"orgs/{org_id}/users/{user_id}/files/{file_id}"
        await self._write_blob(object_key, data)
        now = _now()
        record = {
            "id": file_id,
            "org_id": org_id,
            "owner_id": user_id,
            "scope": "personal",
            "visibility": "private",
            "storage_provider": "local",
            "object_key": object_key,
            "filename": safe_name,
            "mime_type": mime_type or "application/octet-stream",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "status": "active",
            "created_at": now,
            "updated_at": now,
        }
        await self._repo.save(org_id, user_id, record)
        return record

    async def _write_blob(self, object_key: str, data: bytes) -> None:
        self._store.write(object_key, data)

    async def list(self, org_id: str, user_id: str) -> list[dict[str, Any]]:
        """列出当前用户未删除文件元数据。"""
        return await self._repo.list(org_id, user_id)

    async def get(self, org_id: str, user_id: str, file_id: str) -> dict[str, Any] | None:
        """读取未删除文件元数据；已删除视作不存在。"""
        record = await self._repo.get(org_id, user_id, file_id)
        if record is None or record.get("status") == "deleted":
            return None
        return record

    async def read(self, org_id: str, user_id: str, file_id: str) -> tuple[dict[str, Any], bytes] | None:
        """返回 (元数据, 字节内容)；不存在/已删除返回 None。"""
        record = await self.get(org_id, user_id, file_id)
        if record is None:
            return None
        return record, self._store.read(record["object_key"])

    async def delete(self, org_id: str, user_id: str, file_id: str) -> bool:
        """软删文件：仅更新状态与时间，字节保留等待清理策略。"""
        record = await self._repo.get(org_id, user_id, file_id)
        if record is None or record.get("status") == "deleted":
            return False
        record["status"] = "deleted"
        record["updated_at"] = _now()
        await self._repo.save(org_id, user_id, record)
        return True
