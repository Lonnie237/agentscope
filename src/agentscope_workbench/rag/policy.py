# -*- coding: utf-8 -*-
"""Workbench 资源访问策略：同组织可见 KB 只读 + 用户级协作者授权。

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
from ..repositories.rag import SqlRagMappingRepository, SqlRagShareRepository
from ..repositories.sql import SqlUserRepository
from ..security import DEFAULT_ORG_ID


class WorkbenchResourceAccessPolicy(ResourceAccessPolicyBase):
    """跨 owner 访问策略：组织可见只读，用户级共享按 read/edit 授权。"""

    async def list_accessible(
        self,
        viewer_id: str,
        kind: ResourceKind,
        storage: StorageBase,
    ) -> list[ResourceRef]:
        """返回 ``viewer_id`` 可访问的跨 owner 知识库引用列表。

        合并两类来源并取最高权限（EDIT > READ）：
        1. 同组织下 ``visibility=org`` 且 active 的知识库 → READ；
        2. ``wb_knowledge_base_shares`` 中显式授予该用户的授权 → read/edit；
        两类都要求 KB 映射仍有效、与当前用户同组织、且上游真实记录存在。
        """
        if kind != ResourceKind.KNOWLEDGE_BASE:
            return []
        factory = await get_workbench_session_factory()
        user = await SqlUserRepository(factory).get(viewer_id)
        org_id = str((user or {}).get("org_id") or DEFAULT_ORG_ID)
        mapping_repo = SqlRagMappingRepository(factory)
        share_repo = SqlRagShareRepository(factory)

        # key = (owner_id, kb_id)，同一条目可能同时来自组织共享和用户授权
        refs: dict[tuple[str, str], ResourceRef] = {}

        # 1) 组织级只读共享
        for row in await mapping_repo.list_org_shared(
            org_id,
            exclude_owner_id=viewer_id,
        ):
            # 映射表可能领先于上游删除（异常中断时），这里以真实 KB 记录为准
            record = await storage.get_knowledge_base(row["owner_id"], row["id"])
            if record is not None:
                refs[(row["owner_id"], row["id"])] = ResourceRef(
                    kind=kind,
                    owner_id=row["owner_id"],
                    resource_id=row["id"],
                    permission=ResourcePermission.READ,
                )

        # 2) 用户级协作者授权（read / edit）
        for share in await share_repo.list_for_user(viewer_id):
            mapping = await mapping_repo.get_kb(share["knowledge_base_id"])
            if mapping is None or mapping["status"] != "active":
                continue
            # 只对仍同组织且非 owner 的授权生效；用户调组织后旧授权自动失效
            if mapping["org_id"] != org_id or mapping["owner_id"] == viewer_id:
                continue
            record = await storage.get_knowledge_base(mapping["owner_id"], mapping["id"])
            if record is None:
                continue
            permission = (
                ResourcePermission.EDIT
                if share["permission"] == "edit"
                else ResourcePermission.READ
            )
            key = (mapping["owner_id"], mapping["id"])
            existing = refs.get(key)
            # 组织只读 + 用户协作者可编辑时，提升为 EDIT
            if existing is None or (
                permission == ResourcePermission.EDIT
                and existing.permission != ResourcePermission.EDIT
            ):
                refs[key] = ResourceRef(
                    kind=kind,
                    owner_id=mapping["owner_id"],
                    resource_id=mapping["id"],
                    permission=permission,
                )

        return list(refs.values())
