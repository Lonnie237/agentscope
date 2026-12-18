# -*- coding: utf-8 -*-
"""Workbench Phase 1: vertical slice under /wb/v1."""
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


class WorkbenchPhase1Test(IsolatedAsyncioTestCase):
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

    def test_auth_me_and_preferences_under_workbench(self) -> None:
        headers = self._login()
        me = self.client.get(f"{API_PREFIX}/me", headers=headers)
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()["user"]["id"], "mock-user")

        pref = self.client.patch(
            f"{API_PREFIX}/me/preferences",
            headers=headers,
            json={"uiMode": "normal"},
        )
        self.assertEqual(pref.status_code, 200, pref.text)
        me2 = self.client.get(f"{API_PREFIX}/me", headers=headers)
        self.assertEqual(me2.json()["preferences"]["uiMode"], "normal")

    def test_admin_api_catalog_requires_admin_and_returns_services(self) -> None:
        user_headers = self._login("mock-user")
        denied = self.client.get(f"{API_PREFIX}/admin/api-catalog", headers=user_headers)
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(denied.json()["detail"], "admin_required")

        admin_headers = self._login("mock-admin")
        catalog = self.client.get(f"{API_PREFIX}/admin/api-catalog", headers=admin_headers)
        self.assertEqual(catalog.status_code, 200, catalog.text)
        body = catalog.json()
        self.assertEqual(body["api_version"], "v1")
        self.assertTrue(body["upstream_version"])
        ids = {item["id"] for item in body["services"]}
        self.assertIn("workbench-core", ids)
        self.assertIn("agentscope-upstream", ids)

        detail = self.client.get(
            f"{API_PREFIX}/admin/api-catalog/workbench-core",
            headers=admin_headers,
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["ownership"], "owned")
        missing = self.client.get(
            f"{API_PREFIX}/admin/api-catalog/not-a-service",
            headers=admin_headers,
        )
        self.assertEqual(missing.status_code, 404, missing.text)

    def test_conversation_vertical_slice_under_workbench(self) -> None:
        headers = self._login()
        schemas = self.client.get(f"{API_PREFIX}/credential/schemas", headers=headers)
        self.assertEqual(schemas.status_code, 200, schemas.text)
        self.assertTrue(schemas.json()["schemas"])

        agent = self.client.post(
            f"{API_PREFIX}/agent/",
            headers=headers,
            json={"name": "BFF 验收员工", "system_prompt": "你是验收员工。"},
        )
        self.assertEqual(agent.status_code, 201, agent.text)
        agent_id = agent.json()["agent_id"]

        listed = self.client.get(f"{API_PREFIX}/agent/", headers=headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertTrue(any(a["id"] == agent_id for a in listed.json()["agents"]))

        session = self.client.post(
            f"{API_PREFIX}/sessions/",
            headers=headers,
            json={"agent_id": agent_id, "name": "BFF 会话"},
        )
        self.assertEqual(session.status_code, 201, session.text)
        session_id = session.json()["session_id"]

        sessions = self.client.get(f"{API_PREFIX}/sessions/", headers=headers)
        self.assertEqual(sessions.status_code, 200, sessions.text)
        self.assertEqual(sessions.json()["total"], 1)

        # No chat model configured → upstream validation via BFF adapter.
        now = "2026-12-17T00:00:00Z"
        user_msg = UserMsg(
            "mock-user",
            "你好",
            id="wb-msg-1",
            created_at=now,
            finished_at=now,
        ).model_dump(mode="json")
        chat = self.client.post(
            f"{API_PREFIX}/chat/",
            headers=headers,
            json={
                "agent_id": agent_id,
                "session_id": session_id,
                "input": user_msg,
                "mode": "chat",
            },
        )
        self.assertEqual(chat.status_code, 422, chat.text)
        self.assertEqual(chat.json()["detail"], "chat_model_not_configured")

        cloned = self.client.post(
            f"{API_PREFIX}/sessions/{session_id}/clone",
            params={"agent_id": agent_id},
            headers=headers,
            json={"name": "BFF 分支"},
        )
        self.assertEqual(cloned.status_code, 200, cloned.text)
        self.assertEqual(cloned.json()["source_session_id"], session_id)
