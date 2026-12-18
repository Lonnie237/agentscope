# -*- coding: utf-8 -*-
"""Workbench Phase 4: local FileStore + metadata repository under /wb/v1/files."""
import base64
import os
import tempfile
from pathlib import Path
from typing import Any
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import fakeredis.aioredis
from fastapi.testclient import TestClient

from agentscope.app import create_app
from agentscope.app.message_bus import RedisMessageBus
from agentscope.app.storage import RedisStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope_workbench.config import API_PREFIX
from workbench_test_utils import TEST_PASSWORD, prepare_workbench_database


class WorkbenchFilesTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        workdir = self.enterContext(tempfile.TemporaryDirectory())
        await prepare_workbench_database(self, workdir)
        self.data_dir = self.enterContext(tempfile.TemporaryDirectory())
        redis = fakeredis.aioredis.FakeRedis(decode_responses=True)

        class _Storage(RedisStorage):
            async def __aenter__(self) -> Any:
                self._client = redis
                return self

            async def aclose(self) -> None:
                self._client = None

        class _Bus(RedisMessageBus):
            async def __aenter__(self) -> Any:
                self._client = redis
                return self

            async def aclose(self) -> None:
                self._client = None

        app = create_app(
            storage=_Storage(),
            message_bus=_Bus(),
            workspace_manager=LocalWorkspaceManager(workdir),
            enable_index_worker=False,
        )
        self.client = self.enterContext(TestClient(app))
        self.env = patch.dict(os.environ, {"WORKBENCH_DATA_DIR": self.data_dir})
        self.env.start()
        self.addCleanup(self.env.stop)

    def _login(self, user_id: str = "alice") -> dict[str, str]:
        res = self.client.post(
            f"{API_PREFIX}/auth/login",
            json={"userId": user_id, "password": TEST_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    def test_upload_list_download_delete_and_key_layout(self) -> None:
        headers = self._login("alice")
        raw = b"hello workbench file"
        uploaded = self.client.post(
            f"{API_PREFIX}/files",
            headers=headers,
            json={
                "filename": "../../etc/passwd",
                "mime_type": "text/plain",
                "content_base64": base64.b64encode(raw).decode(),
            },
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        record = uploaded.json()
        self.assertEqual(record["filename"], "passwd")
        self.assertEqual(record["owner_id"], "alice")
        self.assertEqual(record["scope"], "personal")
        self.assertEqual(record["visibility"], "private")
        self.assertEqual(record["size"], len(raw))
        self.assertEqual(record["storage_provider"], "local")

        # Bytes are stored under data_dir/files with no user filename in path.
        blob_files = list((Path(self.data_dir) / "files").rglob("*"))
        regular = [p for p in blob_files if p.is_file()]
        self.assertEqual(len(regular), 1)
        self.assertNotIn("passwd", str(regular[0]))
        self.assertEqual(regular[0].read_bytes(), raw)

        listed = self.client.get(f"{API_PREFIX}/files", headers=headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual([item["id"] for item in listed.json()["items"]], [record["id"]])

        meta = self.client.get(f"{API_PREFIX}/files/{record['id']}", headers=headers)
        self.assertEqual(meta.status_code, 200, meta.text)
        self.assertEqual(meta.json()["sha256"], record["sha256"])

        download = self.client.get(
            f"{API_PREFIX}/files/{record['id']}/download",
            headers=headers,
        )
        self.assertEqual(download.status_code, 200, download.text)
        self.assertEqual(download.content, raw)
        self.assertIn("passwd", download.headers.get("content-disposition", ""))

        deleted = self.client.delete(f"{API_PREFIX}/files/{record['id']}", headers=headers)
        self.assertEqual(deleted.status_code, 204, deleted.text)
        after = self.client.get(f"{API_PREFIX}/files", headers=headers)
        self.assertEqual(after.json()["items"], [])
        missing = self.client.get(f"{API_PREFIX}/files/{record['id']}", headers=headers)
        self.assertEqual(missing.status_code, 404, missing.text)

    def test_file_validation_and_user_isolation(self) -> None:
        headers = self._login("alice")
        bad_name = self.client.post(
            f"{API_PREFIX}/files",
            headers=headers,
            json={"filename": "  ", "content_base64": ""},
        )
        self.assertEqual(bad_name.status_code, 422, bad_name.text)
        self.assertEqual(bad_name.json()["detail"], "filename_required")

        bad_content = self.client.post(
            f"{API_PREFIX}/files",
            headers=headers,
            json={"filename": "a.txt", "content_base64": "not-base64!!"},
        )
        self.assertEqual(bad_content.status_code, 422, bad_content.text)
        self.assertEqual(bad_content.json()["detail"], "invalid_file_content")

        uploaded = self.client.post(
            f"{API_PREFIX}/files",
            headers=headers,
            json={
                "filename": "a.txt",
                "content_base64": base64.b64encode(b"alice").decode(),
            },
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        file_id = uploaded.json()["id"]

        bob_headers = self._login("bob")
        bob_get = self.client.get(f"{API_PREFIX}/files/{file_id}", headers=bob_headers)
        self.assertEqual(bob_get.status_code, 404, bob_get.text)
        bob_list = self.client.get(f"{API_PREFIX}/files", headers=bob_headers)
        self.assertEqual(bob_list.json()["items"], [])
