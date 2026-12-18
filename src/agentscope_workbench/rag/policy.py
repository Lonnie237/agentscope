# -*- coding: utf-8 -*-
"""Workbench 资源访问策略：仅对同组织可见知识库授予只读共享。

上游 ``ResourceAccessService`` 通过本策略获取跨 owner 资源引用；
其他资源类型（凭证、员工）保持默认拒绝，不扩大原有权限面。
"""
from __future__ import annotations

from agentscope.app.access import (
    ResourceAccessPolicyBase,
    ResourceKind,
    ResourcePermission,
    ResourceRef,
)
from agentscope.app.storage import StorageBase

from ..db.runtime import get_workbench_session_factory
from ..repositories.rag import SqlRagMappingRepository
from ..repositories.sql import SqlUserRepository
from ..security import DEFAULT_ORG_ID


class WorkbenchResourceAccessPolicy(ResourceAccessPolicyBase):
    """跨 owner 访问策略：同组织 org 可见的 KB 为只读，其余一律不可见。"""

    async def list_accessible(
        self,
        viewer_id: str,
        kind: ResourceKind,
        storage: StorageBase,
    ) -> list[ResourceRef]:
        """返回 ``viewer_id`` 可读的跨 owner 知识库引用列表。

        仅在 kind 为 knowledge_base 时查 Workbench 归属映射表；通过
        ``org_id + visibility=org + status=active`` 筛选共享 KB，并回查
        上游存储确认记录仍存在，避免已删除资源留下幽灵引用。
        """
        if kind != ResourceKind.KNOWLEDGE_BASE:
            return []
        factory = await get_workbench_session_factory()
        user = await SqlUserRepository(factory).get(viewer_id)
        org_id = str((user or {}).get("org_id") or DEFAULT_ORG_ID)
        rows = await SqlRagMappingRepository(factory).list_org_shared(
            org_id,
            exclude_owner_id=viewer_id,
        )
        refs: list[ResourceRef] = []
        for row in rows:
            # 映射表可能领先于上游删除（异常中断时），这里以真实 KB 记录为准
            record = await storage.get_knowledge_base(row["owner_id"], row["id"])
            if record is not None:
                refs.append(
                    ResourceRef(
                        kind=kind,
                        owner_id=row["owner_id"],
                        resource_id=row["id"],
                        # 组织可见只授予 READ；编辑/删除仍由 owner 自己完成
                        permission=ResourcePermission.READ,
                    )
                )
        return refs
