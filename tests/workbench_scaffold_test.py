# -*- coding: utf-8 -*-
"""Workbench BFF scaffold: routes, manifest and data layout."""
import tempfile
from typing import Any
from unittest import IsolatedAsyncioTestCase

import fakeredis.aioredis
from fastapi.testclient import TestClient

from agentscope.app import create_app
from agentscope.app.message_bus import RedisMessageBus
from agentscope.app.storage import RedisStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope_workbench.api_manifest import API_SERVICES
from agentscope_workbench.config import API_PREFIX, get_workbench_paths


class WorkbenchScaffoldTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        workdir = self.enterContext(tempfile.TemporaryDirectory())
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

    def test_workbench_router_mounted_under_v1_prefix(self) -> None:
        health = self.client.get(f"{API_PREFIX}/health")
        self.assertEqual(health.status_code, 200, health.text)
        self.assertEqual(health.json()["status"], "ok")
        self.assertEqual(health.json()["api_version"], "v1")

        meta = self.client.get(f"{API_PREFIX}/meta")
        self.assertEqual(meta.status_code, 200, meta.text)
        body = meta.json()
        self.assertEqual(body["service"], "agentscope-workbench")
        self.assertEqual(body["api_version"], "v1")
        self.assertTrue(body["upstream_version"])
        self.assertIn("files", body["data_layout"])

    def test_manifest_lists_scaffold_endpoints(self) -> None:
        core = next(item for item in API_SERVICES if item["id"] == "workbench-core")
        self.assertIn(f"{API_PREFIX}/health", core["endpoints"])
        self.assertIn(f"{API_PREFIX}/meta", core["endpoints"])

    def test_data_layout_created_under_configured_root(self) -> None:
        root = self.enterContext(tempfile.TemporaryDirectory())
        paths = get_workbench_paths(root).ensure()
        self.assertTrue(paths.files.is_dir())
        self.assertTrue(paths.exports.is_dir())
        self.assertTrue(paths.agentscope_workspaces.is_dir())
        self.assertTrue(paths.tmp.is_dir())
