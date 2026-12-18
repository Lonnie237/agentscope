# -*- coding: utf-8 -*-
"""Workbench Phase 5: B10 message feedback under /wb/v1."""
import tempfile
from typing import Any
from unittest import IsolatedAsyncioTestCase

import fakeredis.aioredis
from fastapi.testclient import TestClient

from agentscope.app import create_app
from agentscope.app.message_bus import RedisMessageBus
from agentscope.app.storage import RedisStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope.message import UserMsg
from agentscope_workbench.config import API_PREFIX
from workbench_test_utils import TEST_PASSWORD, prepare_workbench_database


class WorkbenchMessagesTest(IsolatedAsyncioTestCase):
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
        self.app = app
        self.client = self.enterContext(TestClient(app))
        self.storage = app.state.storage

    def _login(self, user_id: str = "alice") -> dict[str, str]:
        res = self.client.post(
            f"{API_PREFIX}/auth/login",
            json={"userId": user_id, "password": TEST_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    async def _seed(self, headers: dict[str, str]) -> tuple[str, str]:
        agent = self.client.post(
            f"{API_PREFIX}/agent/",
            headers=headers,
            json={"name": "反馈员工", "system_prompt": "你是反馈测试员工。"},
        )
        self.assertEqual(agent.status_code, 201, agent.text)
        agent_id = agent.json()["agent_id"]
        session = self.client.post(
            f"{API_PREFIX}/sessions/",
            headers=headers,
            json={"agent_id": agent_id, "name": "反馈会话"},
        )
        self.assertEqual(session.status_code, 201, session.text)
        session_id = session.json()["session_id"]
        message = UserMsg("alice", "你好", id="fb-msg-1")
        await self.storage.upsert_message("alice", session_id, message)
        return agent_id, session_id

    async def test_feedback_sets_and_clears_metadata(self) -> None:
        headers = self._login("alice")
        agent_id, session_id = await self._seed(headers)
        url = f"{API_PREFIX}/sessions/{session_id}/messages/fb-msg-1/feedback"

        up = self.client.patch(
            url,
            headers=headers,
            params={"agent_id": agent_id},
            json={"value": "up"},
        )
        self.assertEqual(up.status_code, 200, up.text)
        self.assertEqual(up.json()["value"], "up")
        stored = await self.storage.get_message("alice", session_id, "fb-msg-1")
        self.assertEqual(stored.metadata.get("feedback"), "up")

        cleared = self.client.patch(
            url,
            headers=headers,
            params={"agent_id": agent_id},
            json={"value": None},
        )
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertIsNone(cleared.json()["value"])
        stored = await self.storage.get_message("alice", session_id, "fb-msg-1")
        self.assertNotIn("feedback", stored.metadata)

        invalid = self.client.patch(
            url,
            headers=headers,
            params={"agent_id": agent_id},
            json={"value": "meh"},
        )
        self.assertEqual(invalid.status_code, 422, invalid.text)
        self.assertEqual(invalid.json()["detail"], "invalid_feedback_value")

    async def test_feedback_not_found_and_owner_isolation(self) -> None:
        headers = self._login("alice")
        agent_id, session_id = await self._seed(headers)
        url = f"{API_PREFIX}/sessions/{session_id}/messages/missing/feedback"
        missing = self.client.patch(
            url,
            headers=headers,
            params={"agent_id": agent_id},
            json={"value": "down"},
        )
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(missing.json()["detail"], "message_not_found")

        bob_headers = self._login("bob")
        denied = self.client.patch(
            f"{API_PREFIX}/sessions/{session_id}/messages/fb-msg-1/feedback",
            headers=bob_headers,
            params={"agent_id": agent_id},
            json={"value": "up"},
        )
        self.assertEqual(denied.status_code, 404, denied.text)
