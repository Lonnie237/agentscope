# -*- coding: utf-8 -*-
"""Fork extension Slice A: token auth, /me, B9 global sessions."""
import tempfile
from typing import Any
from unittest import IsolatedAsyncioTestCase

import fakeredis.aioredis
from fastapi.testclient import TestClient

from agentscope.agent import ContextConfig, ReActConfig
from agentscope.app import create_app
from agentscope.app.message_bus import RedisMessageBus
from agentscope.app.storage import AgentData, AgentRecord, RedisStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from workbench_test_utils import TEST_PASSWORD, prepare_workbench_database

HEADERS = {"X-User-ID": "alice"}


class ExtAuthTest(IsolatedAsyncioTestCase):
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
        self.storage = app.state.storage
        self.agent_a = await self._seed_agent("alice", "ann")
        self.agent_b = await self._seed_agent("alice", "bob")

    async def _seed_agent(self, user_id: str, name: str) -> str:
        return await self.storage.upsert_agent(
            user_id,
            AgentRecord(
                user_id=user_id,
                data=AgentData(
                    name=name,
                    system_prompt=f"You are {name}.",
                    context_config=ContextConfig(),
                    react_config=ReActConfig(),
                ),
            ),
        )

    def test_login_issues_token_and_me_accepts_bearer_only(self) -> None:
        login = self.client.post("/auth/login", json={"userId": "mock-user", "password": TEST_PASSWORD})
        self.assertEqual(login.status_code, 200)
        payload = login.json()
        self.assertEqual(payload["id"], "mock-user")
        self.assertEqual(payload["role"], "user")
        self.assertEqual(payload["org_id"], "org-finance")
        self.assertEqual(payload["token_type"], "Bearer")
        self.assertTrue(payload["access_token"])

        me = self.client.get(
            "/me",
            headers={"Authorization": f"Bearer {payload['access_token']}"},
        )
        self.assertEqual(me.status_code, 200)
        body = me.json()
        self.assertEqual(body["user"]["id"], "mock-user")
        self.assertEqual(body["user"]["org_id"], "org-finance")
        self.assertEqual(body["org"]["id"], "org-finance")
        self.assertEqual(body["role"], "user")
        self.assertIn("chat", body["capabilities"])
        self.assertNotIn("admin:access", body["capabilities"])
        self.assertEqual(body["preferences"]["uiMode"], "professional")

        pref = self.client.patch(
            "/me/preferences",
            headers={"Authorization": f"Bearer {payload['access_token']}"},
            json={"uiMode": "normal"},
        )
        self.assertEqual(pref.status_code, 200)
        self.assertEqual(pref.json()["uiMode"], "normal")

        persisted = self.client.get(
            "/me",
            headers={"Authorization": f"Bearer {payload['access_token']}"},
        )
        self.assertEqual(persisted.status_code, 200)
        self.assertEqual(persisted.json()["preferences"]["uiMode"], "normal")

    def test_provider_keys_map_to_credential_schema_types(self) -> None:
        from agentscope.app._extensions._auth_core import (
            credential_type_for_provider,
            provider_for_credential_type,
        )

        self.assertEqual(provider_for_credential_type("openai_credential"), "openai")
        self.assertEqual(provider_for_credential_type("deepseek_credential"), "deepseek")
        self.assertEqual(credential_type_for_provider("openai"), "openai_credential")
        self.assertEqual(credential_type_for_provider("deepseek"), "deepseek_credential")

    def test_admin_login_gets_admin_capabilities(self) -> None:
        login = self.client.post("/auth/login", json={"username": "mock-admin", "password": TEST_PASSWORD})
        self.assertEqual(login.status_code, 200)
        token = login.json()["access_token"]
        me = self.client.get(
            "/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["role"], "admin")
        self.assertIn("admin:access", me.json()["capabilities"])

    def test_invalid_token_rejected_and_legacy_header_still_works(self) -> None:
        bad = self.client.get(
            "/agent/",
            headers={"Authorization": "Bearer not-a-token"},
        )
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(bad.json()["detail"], "invalid_or_expired_token")
        legacy = self.client.get("/agent/", headers=HEADERS)
        self.assertEqual(legacy.status_code, 200)

    def test_global_sessions_list_without_agent_id(self) -> None:
        created_a = self.client.post(
            "/sessions/",
            headers=HEADERS,
            json={"agent_id": self.agent_a, "name": "a-session"},
        )
        created_b = self.client.post(
            "/sessions/",
            headers=HEADERS,
            json={"agent_id": self.agent_b, "name": "b-session"},
        )
        self.assertEqual(created_a.status_code, 201)
        self.assertEqual(created_b.status_code, 201)

        listed = self.client.get("/sessions/", headers=HEADERS)
        self.assertEqual(listed.status_code, 200)
        data = listed.json()
        self.assertEqual(data["total"], 2)
        agent_ids = {view["session"]["agent_id"] for view in data["sessions"]}
        self.assertEqual(agent_ids, {self.agent_a, self.agent_b})

        filtered = self.client.get(
            "/sessions/",
            params={"agent_id": self.agent_a},
            headers=HEADERS,
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.json()["total"], 1)
        self.assertEqual(
            filtered.json()["sessions"][0]["session"]["agent_id"],
            self.agent_a,
        )
