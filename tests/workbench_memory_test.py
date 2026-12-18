# -*- coding: utf-8 -*-
"""Workbench Phase 3: B5 memory vertical slice under /wb/v1/memory."""
import tempfile
from typing import Any
from unittest import IsolatedAsyncioTestCase

import fakeredis.aioredis
from fastapi.testclient import TestClient

from agentscope.app import create_app
from agentscope.app.message_bus import RedisMessageBus
from agentscope.app.storage import RedisStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope_workbench.config import API_PREFIX
from workbench_test_utils import TEST_PASSWORD, prepare_workbench_database


class WorkbenchMemoryTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        workdir = self.enterContext(tempfile.TemporaryDirectory())
        await prepare_workbench_database(self, workdir)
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

    def _login(self, user_id: str = "mock-user") -> dict[str, str]:
        res = self.client.post(
            f"{API_PREFIX}/auth/login",
            json={"userId": user_id, "password": TEST_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    def test_user_and_agent_memory_crud(self) -> None:
        headers = self._login()
        empty = self.client.get(f"{API_PREFIX}/memory", params={"scope": "user"}, headers=headers)
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json()["items"], [])

        user_mem = self.client.post(
            f"{API_PREFIX}/memory",
            headers=headers,
            json={"scope": "user", "content": "偏好简洁回复"},
        )
        self.assertEqual(user_mem.status_code, 201, user_mem.text)
        user_entry = user_mem.json()
        self.assertEqual(user_entry["scope"], "user")
        self.assertIsNone(user_entry["agent_id"])
        self.assertEqual(user_entry["status"], "active")

        agent = self.client.post(
            f"{API_PREFIX}/agent/",
            headers=headers,
            json={"name": "记忆员工", "system_prompt": "你是记忆测试员工。"},
        )
        self.assertEqual(agent.status_code, 201, agent.text)
        agent_id = agent.json()["agent_id"]

        agent_mem = self.client.post(
            f"{API_PREFIX}/memory",
            headers=headers,
            json={"scope": "agent", "agent_id": agent_id, "content": "记住台账口径"},
        )
        self.assertEqual(agent_mem.status_code, 201, agent_mem.text)
        agent_entry = agent_mem.json()
        self.assertEqual(agent_entry["agent_id"], agent_id)

        listed = self.client.get(
            f"{API_PREFIX}/memory",
            params={"scope": "agent", "agent_id": agent_id},
            headers=headers,
        )
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual({item["id"] for item in listed.json()["items"]}, {agent_entry["id"]})

        updated = self.client.patch(
            f"{API_PREFIX}/memory/{user_entry['id']}",
            headers=headers,
            json={"content": "偏好极简中文回复"},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["content"], "偏好极简中文回复")

        deleted = self.client.delete(
            f"{API_PREFIX}/memory/{user_entry['id']}",
            headers=headers,
        )
        self.assertEqual(deleted.status_code, 204, deleted.text)
        after = self.client.get(f"{API_PREFIX}/memory", params={"scope": "user"}, headers=headers)
        self.assertEqual(after.json()["items"], [])
        missing = self.client.patch(
            f"{API_PREFIX}/memory/{user_entry['id']}",
            headers=headers,
            json={"status": "active"},
        )
        self.assertEqual(missing.status_code, 200, missing.text)

    def test_memory_validation_and_user_isolation(self) -> None:
        headers = self._login("alice")
        empty = self.client.post(
            f"{API_PREFIX}/memory",
            headers=headers,
            json={"scope": "user", "content": "   "},
        )
        self.assertEqual(empty.status_code, 422, empty.text)
        self.assertEqual(empty.json()["detail"], "memory_content_required")

        missing_agent = self.client.post(
            f"{API_PREFIX}/memory",
            headers=headers,
            json={"scope": "agent", "content": "x"},
        )
        self.assertEqual(missing_agent.status_code, 422, missing_agent.text)
        self.assertEqual(missing_agent.json()["detail"], "agent_id_required")

        bad_agent = self.client.post(
            f"{API_PREFIX}/memory",
            headers=headers,
            json={"scope": "agent", "agent_id": "missing", "content": "x"},
        )
        self.assertEqual(bad_agent.status_code, 404, bad_agent.text)
        self.assertEqual(bad_agent.json()["detail"], "agent_not_found")

        created = self.client.post(
            f"{API_PREFIX}/memory",
            headers=headers,
            json={"scope": "user", "content": "alice 的私有记忆"},
        )
        self.assertEqual(created.status_code, 201, created.text)

        bob_headers = self._login("bob")
        bob_list = self.client.get(f"{API_PREFIX}/memory", headers=bob_headers)
        self.assertEqual(bob_list.status_code, 200, bob_list.text)
        self.assertEqual(bob_list.json()["items"], [])
