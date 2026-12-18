# -*- coding: utf-8 -*-
"""RAG 一致性对账与清理服务（管理员运维用）。

处理三类异常场景：
1. 映射失效：Workbench 有 KB/文档映射，但上游存储记录已不存在 → 删除映射（级联共享/文档）；
2. 映射缺失：上游存在 KB/文档（如早期数据/迁移中断），但 Workbench 无映射 → 补建默认归属映射；
3. 孤儿 blob：本地 blob 目录中的文件未被任何上游文档 record.data.blob_uri 引用 → 删除文件。

不处理：对象存储（非 local://）孤儿、孤立向量集合（需上层向量库提供列举/删除能力）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import get_rag_settings
from ..repositories.rag import SqlRagMappingRepository
from ..repositories.sql import SqlUserRepository
from ..security import DEFAULT_ORG_ID

_LOCAL_BLOB_SCHEME = "local://"


class RagReconciliationService:
    """对账并修复 Workbench 映射与上游知识库存储、本地 blob 之间的一致性。"""

    def __init__(self, session_factory: Any, storage: Any, blob_store: Any) -> None:
        self._repo = SqlRagMappingRepository(session_factory)
        self._users = SqlUserRepository(session_factory)
        self._storage = storage
        self._blob_store = blob_store
        self._settings = get_rag_settings()

    async def reconcile(self) -> dict[str, Any]:
        """执行一次全量对账，返回各项修复/清理计数。"""
        users = {user["id"]: user for user in await self._users.list()}
        kb_mappings = {row["id"]: row for row in await self._repo.list_all_kbs()}

        # 收集需要扫描上游存储的 owner：用户表全部账号 + 映射中出现的 owner
        owners = set(users.keys()) | {row["owner_id"] for row in kb_mappings.values()}
        upstream_kbs: dict[tuple[str, str], Any] = {}
        upstream_docs: dict[tuple[str, str, str], Any] = {}
        for owner in owners:
            for kb in await self._storage.list_knowledge_bases(owner):
                upstream_kbs[(owner, kb.id)] = kb
                for doc in await self._storage.list_knowledge_documents(owner, kb.id):
                    upstream_docs[(owner, kb.id, doc.id)] = doc

        # 1) 清理失效 KB 映射（上游已不存在）；delete_kb 级联清理文档映射与共享授权
        removed_kb_mappings = 0
        for kb_id, mapping in kb_mappings.items():
            if (mapping["owner_id"], kb_id) not in upstream_kbs:
                await self._repo.delete_kb(kb_id)
                removed_kb_mappings += 1

        # 2) 补建缺失 KB 映射（上游存在但 Workbench 无映射，默认按个人私有归属）
        current_kb_mappings = {row["id"]: row for row in await self._repo.list_all_kbs()}
        restored_kb_mappings = 0
        for (owner, kb_id), _record in upstream_kbs.items():
            if kb_id in current_kb_mappings:
                continue
            user = users.get(owner, {})
            mapping = await self._repo.upsert_kb(
                {
                    "id": kb_id,
                    "provider": "agentscope",
                    "provider_ref": kb_id,
                    "org_id": str(user.get("org_id") or DEFAULT_ORG_ID),
                    "owner_id": owner,
                    "scope": "personal",
                    "visibility": "private",
                    "status": "active",
                }
            )
            current_kb_mappings[kb_id] = mapping
            restored_kb_mappings += 1

        # 3) 清理失效文档映射（上游无对应文档，或所属 KB 已删除）
        removed_doc_mappings = 0
        for row in await self._repo.list_all_docs():
            key = (row["owner_id"], row["knowledge_base_id"], row["id"])
            if key not in upstream_docs:
                await self._repo.delete_doc(row["id"])
                removed_doc_mappings += 1

        # 4) 补建缺失文档映射（继承所属 KB 的归属与可见性）
        current_doc_mappings = {row["id"]: row for row in await self._repo.list_all_docs()}
        restored_doc_mappings = 0
        for (owner, kb_id, doc_id), doc_record in upstream_docs.items():
            if doc_id in current_doc_mappings:
                continue
            kb_mapping = current_kb_mappings.get(kb_id)
            if kb_mapping is None:
                # 极端情况：KB 映射补建失败或不属于该 owner，跳过避免误授权
                continue
            await self._repo.upsert_doc(
                {
                    "id": doc_id,
                    "knowledge_base_id": kb_id,
                    "provider": "agentscope",
                    "provider_ref": doc_id,
                    "org_id": kb_mapping["org_id"],
                    "owner_id": owner,
                    "scope": kb_mapping["scope"],
                    "visibility": kb_mapping["visibility"],
                    "filename": doc_record.data.filename,
                    "status": "active",
                }
            )
            restored_doc_mappings += 1

        # 5) 扫描本地 blob 目录：删除未被任何上游文档引用的孤儿文件
        blob_root = self._settings.blob_dir.resolve()
        referenced_paths: set[Path] = set()
        dangling_blob_refs = 0
        for doc in upstream_docs.values():
            uri = doc.data.blob_uri
            if not uri.startswith(_LOCAL_BLOB_SCHEME):
                continue
            path = (blob_root / uri[len(_LOCAL_BLOB_SCHEME) :]).resolve()
            referenced_paths.add(path)
            if not path.is_file():
                dangling_blob_refs += 1

        removed_orphan_blobs = 0
        if blob_root.exists():
            for path in blob_root.rglob("*"):
                if not path.is_file():
                    continue
                resolved = path.resolve()
                if resolved in referenced_paths:
                    continue
                uri = f"{_LOCAL_BLOB_SCHEME}{path.relative_to(blob_root).as_posix()}"
                try:
                    await self._blob_store.delete(uri)
                except Exception:
                    # 兜底：blob_store 删除失败时直接清理本地文件（仅 local 目录模式）
                    path.unlink(missing_ok=True)
                if not path.exists():
                    removed_orphan_blobs += 1

        return {
            "removed_kb_mappings": removed_kb_mappings,
            "removed_doc_mappings": removed_doc_mappings,
            "restored_kb_mappings": restored_kb_mappings,
            "restored_doc_mappings": restored_doc_mappings,
            "removed_orphan_blobs": removed_orphan_blobs,
            "dangling_blob_refs": dangling_blob_refs,
            "checked_knowledge_bases": len(upstream_kbs),
            "checked_documents": len(upstream_docs),
        }
