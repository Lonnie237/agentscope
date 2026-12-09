# -*- coding: utf-8 -*-
"""Fork extensions: B1 session clone and B2 execution-employee binding."""
import tempfile
from typing import Any
from unittest import IsolatedAsyncioTestCase

import fakeredis.aioredis
from fastapi.testclient import TestClient

from agentscope.agent import ContextConfig, ReActConfig
from agentscope.app import create_app
from agentscope.app.message_bus import MessageBusKeys, RedisMessageBus
from agentscope.app.storage import (
    AgentData,
    AgentRecord,
    RedisStorage,
)
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope.message import UserMsg

HEADERS = {"X-User-ID": "alice"}


class ExtSessionTest(IsolatedAsyncioTestCase):
    """Exercise B1 clone and B2 current_agent_id against fakeredis."""

    async def asyncSetUp(self) -> None:
        """Start an app with two agents and one three-message session."""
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

        self.bus = _Bus()
        app = create_app(
            storage=_Storage(),
            message_bus=self.bus,
            workspace_manager=LocalWorkspaceManager(workdir),
            enable_index_worker=False,
        )
        self.client = self.enterContext(TestClient(app))
        self.storage = app.state.storage

        self.agent_a = await self._seed_agent("ann")
        self.agent_b = await self._seed_agent("bob")

        created = self.client.post(
            "/sessions/",
            headers=HEADERS,
            json={"agent_id": self.agent_a, "name": "source"},
        )
        self.assertEqual(created.status_code, 201)
        self.session_id = created.json()["session_id"]

        self.msgs = [
            UserMsg(name="alice", content=f"message {index}")
            for index in range(3)
        ]
        for msg in self.msgs:
            await self.storage.upsert_message(
                "alice",
                self.session_id,
                msg,
            )
        record = await self.storage.get_session(
            "alice",
            self.agent_a,
            self.session_id,
        )
        record.state.context = list(self.msgs)
        await self.storage.update_session_state(
            user_id="alice",
            agent_id=self.agent_a,
            session_id=self.session_id,
            state=record.state,
        )

    async def _seed_agent(self, name: str) -> str:
        """Create one user-owned agent and return its id."""
        return await self.storage.upsert_agent(
            "alice",
            AgentRecord(
                user_id="alice",
                data=AgentData(
                    name=name,
                    system_prompt=f"You are {name}.",
                    context_config=ContextConfig(),
                    react_config=ReActConfig(),
                ),
            ),
        )

    def _patch(self, body: dict, agent_id: str | None = None) -> Any:
        return self.client.patch(
            f"/sessions/{self.session_id}",
            params={"agent_id": agent_id or self.agent_a},
            headers=HEADERS,
            json=body,
        )

    def _messages(self, session_id: str) -> list[dict]:
        response = self.client.get(
            f"/sessions/{session_id}/messages",
            params={"agent_id": self.agent_a},
            headers=HEADERS,
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["messages"]

    # ------------------------------------------------------------------
    # B2: PATCH current_agent_id
    # ------------------------------------------------------------------

    def test_patch_sets_clears_and_keeps_current_agent(self) -> None:
        """Set, omit, and explicitly null the execution employee."""
        response = self._patch({"current_agent_id": self.agent_b})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["current_agent_id"], self.agent_b)

        # Omitted → unchanged.
        response = self._patch({"name": "renamed"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["current_agent_id"], self.agent_b)

        # Surfaced by the list view too.
        listed = self.client.get(
            "/sessions/",
            params={"agent_id": self.agent_a},
            headers=HEADERS,
        ).json()["sessions"]
        match = [v for v in listed if v["session"]["id"] == self.session_id]
        self.assertEqual(match[0]["session"]["current_agent_id"], self.agent_b)

        # Explicit null → back to the owning agent.
        response = self._patch({"current_agent_id": None})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["current_agent_id"])

    def test_patch_unknown_agent_is_404(self) -> None:
        """An invisible execution employee fails the whole PATCH."""
        response = self._patch({"current_agent_id": "no-such-agent"})
        self.assertEqual(response.status_code, 404)
        record = self.client.get(
            "/sessions/",
            params={"agent_id": self.agent_a},
            headers=HEADERS,
        ).json()["sessions"]
        match = [v for v in record if v["session"]["id"] == self.session_id]
        self.assertIsNone(match[0]["session"]["current_agent_id"])

    # ------------------------------------------------------------------
    # B1: POST /sessions/{id}/clone
    # ------------------------------------------------------------------

    def _clone(self, body: dict | None = None) -> Any:
        return self.client.post(
            f"/sessions/{self.session_id}/clone",
            params={"agent_id": self.agent_a},
            headers=HEADERS,
            json=body or {},
        )

    def test_clone_copies_transcript_and_cursor(self) -> None:
        """Full clone: same messages, independent session, source intact."""
        response = self._clone()
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["source_session_id"], self.session_id)
        self.assertEqual(payload["message_count"], 3)

        copied = self._messages(payload["session_id"])
        self.assertEqual(
            [m["id"] for m in copied],
            [m.id for m in self.msgs],
        )
        # Source untouched.
        self.assertEqual(
            [m["id"] for m in self._messages(self.session_id)],
            [m.id for m in self.msgs],
        )

    def test_clone_truncates_at_message(self) -> None:
        """``up_to_message_id`` keeps only the prefix, inclusive."""
        response = self._clone({"up_to_message_id": self.msgs[1].id})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["message_count"], 2)
        copied = self._messages(payload["session_id"])
        self.assertEqual(
            [m["id"] for m in copied],
            [m.id for m in self.msgs[:2]],
        )

    def test_clone_unknown_message_is_404(self) -> None:
        response = self._clone({"up_to_message_id": "no-such-message"})
        self.assertEqual(response.status_code, 404)

    def test_clone_copies_execution_employee(self) -> None:
        """A session running under B clones into a session running under B."""
        self._patch({"current_agent_id": self.agent_b})
        response = self._clone()
        self.assertEqual(response.status_code, 200)
        record = self.client.get(
            "/sessions/",
            params={"agent_id": self.agent_a},
            headers=HEADERS,
        ).json()["sessions"]
        match = [
            v
            for v in record
            if v["session"]["id"] == response.json()["session_id"]
        ]
        self.assertEqual(match[0]["session"]["current_agent_id"], self.agent_b)

    async def test_clone_running_session_is_409(self) -> None:
        """A running source is rejected, not stopped."""
        async with self.bus.acquire_lock(
            MessageBusKeys.session_lock(self.session_id),
            ttl_secs=30,
        ):
            response = self._clone()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "session_running")
