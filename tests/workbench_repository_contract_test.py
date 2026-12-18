# -*- coding: utf-8 -*-
"""M0：Workbench SQL 仓储契约与 Alembic 迁移检查。

默认跑 SQLite；设置 ``WORKBENCH_TEST_EXTERNAL_DATABASE_URL``（或
``WORKBENCH_TEST_GAUSS_DATABASE_URL`` / ``WORKBENCH_TEST_DM_DATABASE_URL``）
后额外在 PostgreSQL / MySQL / openGauss / DM8 上运行同一套仓储契约与 RAG 映射契约。
"""
import os
import sqlite3
import tempfile
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from uuid import uuid4

from agentscope_workbench.db.engine import create_workbench_engine, create_session_factory
from agentscope_workbench.db.migrate import (
    downgrade_base_async,
    upgrade_head_async,
)
from agentscope_workbench.db_url import normalize_database_url
from agentscope_workbench.repositories.ports import (
    FileRepository as FileRepositoryPort,
)
from agentscope_workbench.repositories.ports import (
    MemoryRepository as MemoryRepositoryPort,
)
from agentscope_workbench.repositories.ports import (
    PreferenceRepository as PreferenceRepositoryPort,
)
from agentscope_workbench.repositories.rag import (
    SqlRagMappingRepository,
    SqlRagShareRepository,
)
from agentscope_workbench.repositories.sql import (
    SqlFileRepository,
    SqlMemoryRepository,
    SqlPreferenceRepository,
)


class WorkbenchRepositoryContractTest(IsolatedAsyncioTestCase):
    async def _make_factory(self, url: str):
        engine = create_workbench_engine(url)
        self.addAsyncCleanup(engine.dispose)
        return create_session_factory(engine)

    async def _assert_contracts(self, session_factory) -> None:
        suffix = uuid4().hex[:8]
        org = f"org-{suffix}"
        alice = f"alice-{suffix}"
        bob = f"bob-{suffix}"

        prefs = SqlPreferenceRepository(session_factory)
        assert isinstance(prefs, PreferenceRepositoryPort)
        self.assertIsNone(await prefs.load(org, alice))
        self.assertEqual(
            await prefs.save(org, alice, {"uiMode": "normal"}),
            {"uiMode": "normal"},
        )
        self.assertEqual(await prefs.load(org, alice), {"uiMode": "normal"})
        self.assertEqual(
            await prefs.save(org, alice, {"uiMode": "professional"}),
            {"uiMode": "professional"},
        )
        self.assertIsNone(await prefs.load(org, bob))

        memory = SqlMemoryRepository(session_factory)
        assert isinstance(memory, MemoryRepositoryPort)
        user_entry = await memory.create(
            org,
            alice,
            {
                "scope": "user",
                "content": "偏好简洁回复",
                "source": "手动添加 · 2026-12-17",
            },
        )
        self.assertEqual(user_entry["scope"], "user")
        self.assertEqual(user_entry["status"], "active")
        agent_entry = await memory.create(
            org,
            alice,
            {
                "scope": "agent",
                "agent_id": "agent-1",
                "content": "记住台账口径",
                "source": "手动添加 · 2026-12-17",
            },
        )
        self.assertEqual(agent_entry["agent_id"], "agent-1")
        self.assertEqual(len(await memory.list(org, alice, scope="user")), 1)
        agent_items = await memory.list(org, alice, scope="agent", agent_id="agent-1")
        self.assertEqual([item["id"] for item in agent_items], [agent_entry["id"]])
        self.assertEqual(await memory.list(org, bob), [])

        record = await memory.get(org, alice, user_entry["id"])
        assert record is not None
        record["content"] = "偏好极简中文回复"
        updated = await memory.save(org, alice, record)
        self.assertEqual(updated["content"], "偏好极简中文回复")
        record["status"] = "deleted"
        await memory.save(org, alice, record)
        self.assertEqual(await memory.list(org, alice, scope="user"), [])

        files = SqlFileRepository(session_factory)
        assert isinstance(files, FileRepositoryPort)
        file_id = f"file-{suffix}"
        file_record = {
            "id": file_id,
            "scope": "personal",
            "visibility": "private",
            "storage_provider": "local",
            "object_key": f"orgs/{org}/users/{alice}/files/{file_id}",
            "filename": "report.txt",
            "mime_type": "text/plain",
            "size": 5,
            "sha256": "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
            "status": "active",
        }
        saved = await files.save(org, alice, file_record)
        self.assertEqual(saved["filename"], "report.txt")
        loaded = await files.get(org, alice, file_id)
        assert loaded is not None
        self.assertEqual(loaded["object_key"], file_record["object_key"])
        self.assertEqual(len(await files.list(org, alice)), 1)
        self.assertIsNone(await files.get(org, bob, file_id))
        self.assertEqual(await files.list(org, bob), [])
        saved["status"] = "deleted"
        await files.save(org, alice, saved)
        self.assertEqual(await files.list(org, alice), [])

        # RAG 归属映射契约：覆盖默认私有、组织共享查询、文档继承与级联删除
        rag = SqlRagMappingRepository(session_factory)
        kb_id = f"kb-{suffix}"
        kb = await rag.upsert_kb(
            {
                "id": kb_id,
                "provider": "agentscope",
                "provider_ref": kb_id,
                "org_id": org,
                "owner_id": alice,
                "scope": "personal",
                "visibility": "private",
                "status": "active",
            }
        )
        self.assertEqual(kb["owner_id"], alice)
        self.assertEqual(kb["scope"], "personal")
        self.assertEqual(kb["visibility"], "private")
        self.assertEqual((await rag.get_kb(kb_id))["org_id"], org)
        self.assertIsNone(await rag.get_kb(f"missing-{suffix}"))
        self.assertEqual(await rag.list_org_shared(org, exclude_owner_id=alice), [])
        updated_kb = await rag.update_kb(kb_id, scope="org", visibility="org")
        assert updated_kb is not None
        self.assertEqual((updated_kb["scope"], updated_kb["visibility"]), ("org", "org"))
        shared = await rag.list_org_shared(org, exclude_owner_id="bob")
        self.assertIn(kb_id, [row["id"] for row in shared])
        self.assertNotIn(
            kb_id,
            [row["id"] for row in await rag.list_org_shared(org, exclude_owner_id=alice)],
        )

        # 用户级共享授权契约：read → edit 权限调整，删除 KB 时级联清理
        share_repo = SqlRagShareRepository(session_factory)
        share = await share_repo.upsert_share(
            knowledge_base_id=kb_id,
            subject_id=bob,
            permission="read",
            created_by=alice,
        )
        self.assertEqual(share["permission"], "read")
        updated_share = await share_repo.upsert_share(
            knowledge_base_id=kb_id,
            subject_id=bob,
            permission="edit",
            created_by=alice,
        )
        self.assertEqual(updated_share["permission"], "edit")
        kb_shares = await share_repo.list_for_kb(kb_id)
        self.assertEqual(len(kb_shares), 1)
        self.assertEqual((kb_shares[0]["subject_id"], kb_shares[0]["permission"]), (bob, "edit"))
        user_shares = await share_repo.list_for_user(bob)
        self.assertIn(kb_id, [row["knowledge_base_id"] for row in user_shares])
        self.assertFalse(
            await share_repo.delete_share(
                knowledge_base_id=kb_id,
                subject_id="nobody",
            )
        )
        self.assertTrue(
            await share_repo.upsert_share(
                knowledge_base_id=kb_id,
                subject_id=alice,
                permission="read",
                created_by=alice,
            )
        )
        self.assertTrue(
            await share_repo.delete_share(
                knowledge_base_id=kb_id,
                subject_id=alice,
            )
        )

        doc_id = f"doc-{suffix}"
        doc = await rag.upsert_doc(
            {
                "id": doc_id,
                "knowledge_base_id": kb_id,
                "provider": "agentscope",
                "provider_ref": doc_id,
                "org_id": org,
                "owner_id": alice,
                "scope": "org",
                "visibility": "org",
                "filename": "rag-contract.txt",
                "status": "active",
            }
        )
        self.assertEqual(doc["knowledge_base_id"], kb_id)
        await rag.update_docs_access(kb_id, scope="org", visibility="org")
        docs = await rag.list_docs_for_kb(kb_id)
        self.assertEqual(len(docs), 1)
        self.assertEqual(
            (docs[0]["owner_id"], docs[0]["scope"], docs[0]["visibility"]),
            (alice, "org", "org"),
        )
        self.assertTrue(await rag.delete_doc(doc_id))
        self.assertFalse(await rag.delete_doc(doc_id))
        self.assertEqual(await rag.list_docs_for_kb(kb_id), [])

        doc_two = f"doc2-{suffix}"
        await rag.upsert_doc(
            {
                "id": doc_two,
                "knowledge_base_id": kb_id,
                "provider": "agentscope",
                "provider_ref": doc_two,
                "org_id": org,
                "owner_id": alice,
                "scope": "org",
                "visibility": "org",
                "filename": "rag-cascade.txt",
                "status": "active",
            }
        )
        self.assertTrue(await rag.delete_kb(kb_id))
        self.assertFalse(await rag.delete_kb(kb_id))
        self.assertIsNone(await rag.get_kb(kb_id))
        self.assertEqual(await rag.list_docs_for_kb(kb_id), [])
        self.assertEqual(await share_repo.list_for_kb(kb_id), [])
        self.assertNotIn(
            kb_id,
            [row["knowledge_base_id"] for row in await share_repo.list_for_user(bob)],
        )
        counts = await rag.counts()
        self.assertGreaterEqual(counts["knowledge_bases"], 0)
        self.assertGreaterEqual(counts["documents"], 0)

    async def test_contract_on_sqlite_after_alembic_upgrade(self) -> None:
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        db_path = Path(tmp) / "workbench.db"
        url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
        await upgrade_head_async(url)
        self.assertTrue(db_path.exists())
        with sqlite3.connect(db_path) as conn:
            tables = {row[0] for row in conn.execute("select name from sqlite_master where type='table'")}
        self.assertTrue(
            {
                "wb_user_preferences",
                "wb_memory_entries",
                "wb_file_records",
                "wb_knowledge_bases",
                "wb_rag_documents",
                "wb_knowledge_base_shares",
            }
            <= tables
        )
        factory = await self._make_factory(url)
        await self._assert_contracts(factory)
        await downgrade_base_async(url)
        with sqlite3.connect(db_path) as conn:
            after = {row[0] for row in conn.execute("select name from sqlite_master where type='table'")}
        self.assertFalse(any(name.startswith("wb_") for name in after))

    async def test_contract_on_external_sql_dialects(self) -> None:
        env_names = (
            "WORKBENCH_TEST_GAUSS_DATABASE_URL",
            "WORKBENCH_TEST_DM_DATABASE_URL",
            "WORKBENCH_TEST_EXTERNAL_DATABASE_URL",
        )
        configured = [
            (name, os.getenv(name, "").strip())
            for name in env_names
            if os.getenv(name, "").strip()
        ]
        if not configured:
            self.skipTest(
                "set WORKBENCH_TEST_GAUSS_DATABASE_URL / "
                "WORKBENCH_TEST_DM_DATABASE_URL / "
                "WORKBENCH_TEST_EXTERNAL_DATABASE_URL to run",
            )
        for name, url in configured:
            with self.subTest(database=name):
                resolved = normalize_database_url(url)
                await upgrade_head_async(resolved)
                factory = await self._make_factory(resolved)
                await self._assert_contracts(factory)
