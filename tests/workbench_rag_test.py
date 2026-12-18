# -*- coding: utf-8 -*-
"""RAG-1 ~ RAG-4 端到端测试：路由收口、持久化、provider 切换与归属策略。

测试内使用本地假 embedding HTTP 服务（确定性词袋向量），避免依赖真实云端模型；
覆盖 openGauss/DM8 验证之外的 SQLite + 本地 Qdrant + 本地 blob 全链路。
"""
from __future__ import annotations

import json
import math
import sqlite3
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from agentscope.app import create_app
from agentscope.app.message_bus import InMemoryMessageBus
from agentscope.app.storage import AsyncSQLAlchemyStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope_workbench.config import API_PREFIX, get_workbench_paths
from agentscope_workbench.rag.policy import WorkbenchResourceAccessPolicy
from agentscope_workbench.rag.wiring import build_rag_runtime
from workbench_test_utils import TEST_PASSWORD, prepare_workbench_database

DIMS = 32


def _embed(text: str, dims: int = DIMS) -> list[float]:
    """把文本按词哈希成 dims 维归一化向量，保证相同词在检索时能命中。"""
    vector = [0.0] * dims
    for index, word in enumerate(text.lower().replace("\n", " ").split()):
        bucket = sum((pos + 1) * ord(ch) for pos, ch in enumerate(word)) + index
        vector[bucket % dims] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


class _EmbeddingHandler(BaseHTTPRequestHandler):
    """最小 OpenAI 兼容 /embeddings 服务，供上游 OpenAIEmbeddingModel 调用。"""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.endswith("/embeddings"):
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or "{}")
        inputs = body.get("input") or []
        if isinstance(inputs, str):
            inputs = [inputs]
        dims = int(body.get("dimensions") or DIMS)
        payload = {
            "object": "list",
            "model": body.get("model", "text-embedding-3-small"),
            "data": [
                {
                    "object": "embedding",
                    "index": index,
                    "embedding": _embed(str(text), dims),
                }
                for index, text in enumerate(inputs)
            ],
            "usage": {"prompt_tokens": 1, "total_tokens": 1},
        }
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class WorkbenchRagTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.workdir = self.enterContext(tempfile.TemporaryDirectory())
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _EmbeddingHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_llm = f"http://127.0.0.1:{self.server.server_port}/v1"
        self.env = patch.dict(
            "os.environ",
            {
                "WORKBENCH_DATA_DIR": self.workdir,
                "WORKBENCH_RAG_PROVIDER": "agentscope",
                "WORKBENCH_RAG_ENABLED": "1",
                "WORKBENCH_RAG_INDEX_WORKER": "1",
                "AGENTSCOPE_AUTH_SECRET": "test-rag-secret",
                "AGENTSCOPE_DEFAULT_ADMIN_USERNAME": "admin",
                "AGENTSCOPE_DEFAULT_ADMIN_PASSWORD": "Admin@123456",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.server_close)
        self.db_url = await prepare_workbench_database(self, self.workdir)
        self.paths = get_workbench_paths(self.workdir).ensure()
        self.clients: list[Any] = []
        self.apps: list[Any] = []

    async def asyncTearDown(self) -> None:
        for cm in reversed(self.clients):
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass

    def _open_app(self) -> TestClient:
        storage = AsyncSQLAlchemyStorage(self.db_url, auto_migrate=True)
        app = create_app(
            storage=storage,
            message_bus=InMemoryMessageBus(),
            workspace_manager=LocalWorkspaceManager(str(self.paths.agentscope_workspaces)),
            resource_access_policy=WorkbenchResourceAccessPolicy(),
            enable_scheduler=False,
            **build_rag_runtime(storage, self.workdir),
        )
        self.apps.append(app)
        cm = TestClient(app)
        client = cm.__enter__()
        self.clients.append(cm)
        return client

    def _login(self, client: TestClient, username: str) -> dict[str, str]:
        res = client.post(
            f"{API_PREFIX}/auth/login",
            json={"username": username, "password": TEST_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    def _create_credential(self, client: TestClient, headers: dict[str, str]) -> dict[str, str]:
        schemas = client.get(f"{API_PREFIX}/credential/schemas", headers=headers).json()
        schema = next(item for item in schemas["schemas"] if "openai" in (item.get("title") or "").lower())
        provider = schema["properties"]["type"]["const"]
        res = client.post(
            f"{API_PREFIX}/credential/",
            headers=headers,
            json={
                "data": {
                    "type": provider,
                    "name": "RAG 测试 OpenAI",
                    "api_key": "sk-test",
                    "base_url": self.base_llm,
                }
            },
        )
        self.assertEqual(res.status_code in (200, 201), True, res.text)
        return {"type": provider, "credential_id": res.json()["credential_id"]}

    def _create_kb(self, client: TestClient, headers: dict[str, str], cred: dict[str, str], **extra: Any) -> str:
        body = {
            "name": "财务报表知识库",
            "description": "RAG 测试",
            "embedding_model_config": {
                "type": cred["type"],
                "credential_id": cred["credential_id"],
                "model": "text-embedding-3-small",
                "dimensions": DIMS,
                "parameters": {},
            },
            **extra,
        }
        res = client.post(f"{API_PREFIX}/knowledge_bases/", headers=headers, json=body)
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()["knowledge_base_id"]

    def _wait_ready(self, client: TestClient, headers: dict[str, str], kb_id: str, doc_id: str) -> dict[str, Any]:
        deadline = time.time() + 20
        last: dict[str, Any] = {}
        while time.time() < deadline:
            res = client.get(
                f"{API_PREFIX}/knowledge_bases/{kb_id}/documents/status",
                headers=headers,
                params={"ids": doc_id},
            )
            self.assertEqual(res.status_code, 200, res.text)
            items = res.json()["items"]
            if items:
                last = items[0]
                if last["status"] == "ready":
                    return last
                if last["status"] == "error":
                    self.fail(f"document indexing failed: {last}")
            time.sleep(0.2)
        self.fail(f"document did not reach ready: {last}")

    def test_rag_routes_persistence_provider_and_ownership(self) -> None:
        client = self._open_app()
        alice = self._login(client, "alice")
        bob = self._login(client, "bob")

        # ===== 基础路由 / 归属默认值 / provider 状态 =====
        status_res = client.get(f"{API_PREFIX}/rag/status", headers=alice)
        self.assertEqual(status_res.status_code, 200, status_res.text)
        rag_status = status_res.json()
        self.assertEqual(rag_status["provider"], "agentscope")
        self.assertTrue(rag_status["provider_supported"])
        self.assertEqual(rag_status["vector_mode"], "local")
        self.assertTrue(rag_status["index_worker"])
        self.assertTrue(rag_status["blob_dir"].startswith(str(self.paths.root)))
        self.assertEqual(rag_status["mappings"], {"knowledge_bases": 0, "documents": 0})

        empty = client.get(f"{API_PREFIX}/knowledge_bases/", headers=alice)
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json()["total"], 0)
        self.assertEqual(
            client.get(f"{API_PREFIX}/knowledge_bases/embedding_models", headers=alice).status_code,
            200,
        )

        cred = self._create_credential(client, alice)
        kb_id = self._create_kb(client, alice, cred)
        listed = client.get(f"{API_PREFIX}/knowledge_bases/", headers=alice)
        self.assertEqual(listed.status_code, 200, listed.text)
        body = listed.json()
        self.assertEqual(body["total"], 1)
        kb = body["knowledge_bases"][0]
        self.assertEqual(kb["id"], kb_id)
        self.assertEqual(kb["org_id"], "org-finance")
        self.assertEqual(kb["scope"], "personal")
        self.assertEqual(kb["visibility"], "private")
        self.assertEqual(kb["provider"], "agentscope")
        self.assertTrue(kb["editable"])
        db = sqlite3.connect(Path(self.workdir) / "workbench.db")
        self.addCleanup(db.close)
        self.assertEqual(
            db.execute(
                "select org_id, owner_id, scope, visibility, provider from wb_knowledge_bases where id=?",
                (kb_id,),
            ).fetchone(),
            ("org-finance", "alice", "personal", "private", "agentscope"),
        )

        self.assertEqual(client.get(f"{API_PREFIX}/knowledge_bases/", headers=bob).json()["total"], 0)
        self.assertEqual(
            client.get(f"{API_PREFIX}/knowledge_bases/{kb_id}/documents", headers=bob).status_code,
            404,
        )

        # ===== 私有知识库：上传、索引轮询、原文下载、检索 =====
        content = b"alpha beta gamma finance report knowledge base"
        upload = client.post(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/documents",
            headers=alice,
            files={"file": ("note.txt", content, "text/plain")},
        )
        self.assertEqual(upload.status_code, 201, upload.text)
        doc_id = upload.json()["document_id"]
        self._wait_ready(client, alice, kb_id, doc_id)
        self.assertEqual(
            db.execute(
                "select knowledge_base_id, org_id, owner_id, scope, visibility, provider "
                "from wb_rag_documents where id=?",
                (doc_id,),
            ).fetchone(),
            (kb_id, "org-finance", "alice", "personal", "private", "agentscope"),
        )

        docs = client.get(f"{API_PREFIX}/knowledge_bases/{kb_id}/documents", headers=alice)
        self.assertEqual(docs.status_code, 200, docs.text)
        self.assertEqual(docs.json()["total"], 1)

        raw = client.get(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/documents/{doc_id}",
            headers=alice,
        )
        self.assertEqual(raw.status_code, 200, raw.text)
        self.assertEqual(raw.content, content)

        token_res = client.post(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/documents/{doc_id}/download_token",
            headers=alice,
        )
        self.assertEqual(token_res.status_code, 200, token_res.text)
        token = token_res.json()["token"]
        tokened = client.get(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/documents/{doc_id}",
            params={"token": token},
        )
        self.assertEqual(tokened.status_code, 200, tokened.text)
        self.assertEqual(tokened.content, content)

        search = client.post(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/search",
            headers=alice,
            json={"query": "alpha", "top_k": 5},
        )
        self.assertEqual(search.status_code, 200, search.text)
        self.assertGreaterEqual(search.json()["total"], 1)
        self.assertIn("alpha", json.dumps(search.json(), ensure_ascii=False))

        self.assertEqual(
            client.get(f"{API_PREFIX}/rag/status", headers=alice).json()["mappings"],
            {"knowledge_bases": 1, "documents": 1},
        )

        # ===== 模拟服务重启：验证 SQL 记录、Qdrant 向量与 blob 均持久化 =====
        first_cm = self.clients[0]
        first_cm.__exit__(None, None, None)
        self.clients.pop(0)
        restarted = self._open_app()
        alice2 = self._login(restarted, "alice")
        listed2 = restarted.get(f"{API_PREFIX}/knowledge_bases/", headers=alice2)
        self.assertEqual(listed2.status_code, 200, listed2.text)
        self.assertEqual(listed2.json()["total"], 1)
        docs2 = restarted.get(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/documents/status",
            headers=alice2,
            params={"ids": doc_id},
        )
        self.assertEqual(docs2.status_code, 200, docs2.text)
        self.assertEqual(docs2.json()["items"][0]["status"], "ready")
        raw2 = restarted.get(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/documents/{doc_id}",
            headers=alice2,
        )
        self.assertEqual(raw2.status_code, 200, raw2.text)
        self.assertEqual(raw2.content, content)
        search2 = restarted.post(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/search",
            headers=alice2,
            json={"query": "finance", "top_k": 5},
        )
        self.assertEqual(search2.status_code, 200, search2.text)
        self.assertGreaterEqual(search2.json()["total"], 1)
        client = restarted

        # ===== RAG-4：org 可见性对同组织成员只读共享，编辑/删除仍限 owner =====
        invalid = client.patch(
            f"{API_PREFIX}/knowledge_bases/{kb_id}",
            headers=alice2,
            json={"visibility": "org"},
        )
        self.assertEqual(invalid.status_code, 422, invalid.text)
        shared = client.patch(
            f"{API_PREFIX}/knowledge_bases/{kb_id}",
            headers=alice2,
            json={"scope": "org", "visibility": "org"},
        )
        self.assertEqual(shared.status_code, 200, shared.text)
        self.assertEqual(shared.json()["visibility"], "org")
        self.assertEqual(shared.json()["scope"], "org")
        self.assertEqual(
            db.execute(
                "select scope, visibility from wb_knowledge_bases where id=?",
                (kb_id,),
            ).fetchone(),
            ("org", "org"),
        )
        self.assertEqual(
            db.execute(
                "select scope, visibility from wb_rag_documents where id=?",
                (doc_id,),
            ).fetchone(),
            ("org", "org"),
        )

        bob_list = client.get(f"{API_PREFIX}/knowledge_bases/", headers=bob)
        self.assertEqual(bob_list.status_code, 200, bob_list.text)
        self.assertEqual(bob_list.json()["total"], 1)
        shared_kb = bob_list.json()["knowledge_bases"][0]
        self.assertFalse(shared_kb["editable"])
        self.assertEqual(shared_kb["visibility"], "org")
        self.assertEqual(
            client.get(f"{API_PREFIX}/knowledge_bases/{kb_id}/documents", headers=bob).status_code,
            200,
        )
        self.assertEqual(
            client.post(
                f"{API_PREFIX}/knowledge_bases/{kb_id}/search",
                headers=bob,
                json={"query": "alpha", "top_k": 5},
            ).status_code,
            200,
        )
        denied_upload = client.post(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/documents",
            headers=bob,
            files={"file": ("hack.txt", b"no", "text/plain")},
        )
        self.assertEqual(denied_upload.status_code, 403, denied_upload.text)
        denied_patch = client.patch(
            f"{API_PREFIX}/knowledge_bases/{kb_id}",
            headers=bob,
            json={"visibility": "private", "scope": "personal"},
        )
        self.assertEqual(denied_patch.status_code, 403, denied_patch.text)
        self.assertEqual(denied_patch.json()["detail"], "knowledge_base_owner_required")
        denied_delete = client.delete(
            f"{API_PREFIX}/knowledge_bases/{kb_id}",
            headers=bob,
        )
        self.assertEqual(denied_delete.status_code, 403, denied_delete.text)

        # ===== RAG-3：provider 配置开关生效，不支持的 provider 返回 503 =====
        with patch.dict("os.environ", {"WORKBENCH_RAG_PROVIDER": "other-provider"}):
            unavailable = client.get(f"{API_PREFIX}/knowledge_bases/", headers=alice2)
            self.assertEqual(unavailable.status_code, 503, unavailable.text)
            self.assertEqual(unavailable.json()["detail"], "rag_provider_unavailable:other-provider")
            switched = client.get(f"{API_PREFIX}/rag/status", headers=alice2).json()
            self.assertEqual(switched["provider"], "other-provider")
            self.assertFalse(switched["provider_supported"])

        # ===== RAG-4 清理：删除 KB 同步移除映射与本地 blob，共享视图消失 =====
        deleted = client.delete(f"{API_PREFIX}/knowledge_bases/{kb_id}", headers=alice2)
        self.assertEqual(deleted.status_code, 204, deleted.text)
        self.assertEqual(client.get(f"{API_PREFIX}/knowledge_bases/", headers=bob).json()["total"], 0)
        self.assertEqual(
            client.get(f"{API_PREFIX}/knowledge_bases/{kb_id}/documents", headers=bob).status_code,
            404,
        )
        self.assertEqual(
            client.get(f"{API_PREFIX}/rag/status", headers=alice2).json()["mappings"],
            {"knowledge_bases": 0, "documents": 0},
        )
        blob_files = [path for path in Path(rag_status["blob_dir"]).rglob("*") if path.is_file()]
        self.assertEqual(blob_files, [])

    def test_document_delete_cleans_mapping_and_blob(self) -> None:
        """删除单个文档时同步清理文档映射与对应 blob 文件。"""
        client = self._open_app()
        alice = self._login(client, "alice")
        cred = self._create_credential(client, alice)
        kb_id = self._create_kb(client, alice, cred)
        upload = client.post(
            f"{API_PREFIX}/knowledge_bases/{kb_id}/documents",
            headers=alice,
            files={"file": ("remove.txt", b"delete me content", "text/plain")},
        )
        self.assertEqual(upload.status_code, 201, upload.text)
        doc_id = upload.json()["document_id"]
        self._wait_ready(client, alice, kb_id, doc_id)
        blob_dir = Path(client.get(f"{API_PREFIX}/rag/status", headers=alice).json()["blob_dir"])
        self.assertTrue(any(path.is_file() for path in blob_dir.rglob("*")))
        self.assertEqual(
            client.delete(
                f"{API_PREFIX}/knowledge_bases/{kb_id}/documents/{doc_id}",
                headers=alice,
            ).status_code,
            204,
        )
        self.assertEqual(
            client.get(f"{API_PREFIX}/rag/status", headers=alice).json()["mappings"],
            {"knowledge_bases": 1, "documents": 0},
        )
        self.assertEqual([path for path in blob_dir.rglob("*") if path.is_file()], [])
