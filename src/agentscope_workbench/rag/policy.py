# -*- coding: utf-8 -*-
"""Ownership policy: org-visible knowledge bases are read-only for same-org members."""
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
    """Cross-owner sharing policy for Workbench knowledge bases only."""

    async def list_accessible(
        self,
        viewer_id: str,
        kind: ResourceKind,
        storage: StorageBase,
    ) -> list[ResourceRef]:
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
            record = await storage.get_knowledge_base(row["owner_id"], row["id"])
            if record is not None:
                refs.append(
                    ResourceRef(
                        kind=kind,
                        owner_id=row["owner_id"],
                        resource_id=row["id"],
                        permission=ResourcePermission.READ,
                    )
                )
        return refs
