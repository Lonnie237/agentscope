# -*- coding: utf-8 -*-
"""Workbench Round 6: B10 regenerate / edit-resend message operations."""
import tempfile
from typing import Any
from unittest import IsolatedAsyncioTestCase

import fakeredis.aioredis
from fastapi.testclient import TestClient

from agentscope.app import create_app
from agentscope.app.deps import get_chat_service
from agentscope.app.message_bus import RedisMessageBus
from agentscope.app.storage import RedisStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope.message import AssistantMsg, TextBlock, UserMsg
from agentscope_workbench.config import API_PREFIX
from workbench_test_utils import TEST_PASSWORD, prepare_workbench_database


class _FakeChatService:
    def __init__(self, storage: Any) -> None:
        self._storage = storage
        self.calls: list[dict[str, Any]] = []

    async def run(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)
        n = len(self.calls)
        input_msg = kwargs["input_msg"]
        text = input_msg.get_text_content() if hasattr(input_msg, "get_text_content") else "ok"
        await self._storage.upsert_message(
            kwargs["user_id"],
            kwargs["session_id"],
            AssistantMsg(
                id=f"reply-{n}",
                name="agent",
                content=[TextBlock(text=f"重答：{text}")],
            ),
        )


class WorkbenchMessageOpsTest(IsolatedAsyncioTestCase):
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
        self.storage = app.state.storage
        self.fake_chat = _FakeChatService(self.storage)
        app.dependency_overrides[get_chat_service] = lambda: self.fake_chat
        self.client = self.enterContext(TestClient(app))

    def _login(self, user_id: str = "alice") -> dict[str, str]:
        res = self.client.post(
            f"{API_PREFIX}/auth/login",
            json={"userId": user_id, "password": TEST_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    async def _seed(self, headers: dict[str, str]) -> tuple[str, str, str]:
        cred = self.client.post(
            f"{API_PREFIX}/credential/",
            headers=headers,
            json={"data": {"type": "openai_credential", "name": "测试凭证", "api_key": "sk-test"}},
        )
        self.assertEqual(cred.status_code, 201, cred.text)
        credential_id = cred.json()["credential_id"]
        agent = self.client.post(
            f"{API_PREFIX}/agent/",
            headers=headers,
            json={"name": "重答员工", "system_prompt": "你是重答测试员工。"},
        )
        self.assertEqual(agent.status_code, 201, agent.text)
        agent_id = agent.json()["agent_id"]
        session = self.client.post(
            f"{API_PREFIX}/sessions/",
            headers=headers,
            json={
                "agent_id": agent_id,
                "name": "B10 会话",
                "chat_model_config": {
                    "type": "openai_credential",
                    "credential_id": credential_id,
                    "model": "o4-mini",
                    "model_class": "OpenAIChatModel",
                    "parameters": {},
                },
            },
        )
        self.assertEqual(session.status_code, 201, session.text)
        session_id = session.json()["session_id"]
        user_msg = UserMsg("alice", "原问题", id="m-user")
        assistant_msg = AssistantMsg(
            id="m-assist",
            name="重答员工",
            content=[TextBlock(text="原回复")],
        )
        await self.storage.upsert_message("alice", session_id, user_msg)
        await self.storage.upsert_message("alice", session_id, assistant_msg)
        session_record = await self.storage.get_session("alice", agent_id, session_id)
        assert session_record is not None
        state = session_record.state.model_copy(deep=True)
        state.context = [user_msg, assistant_msg]
        await self.storage.update_session_state("alice", agent_id, session_id, state)
        return agent_id, session_id, credential_id

    async def test_regenerate_assistant_message(self) -> None:
        headers = self._login("alice")
        agent_id, session_id, _ = await self._seed(headers)
        url = f"{API_PREFIX}/sessions/{session_id}/messages/m-assist/regenerate"
        res = self.client.post(url, headers=headers, params={"agent_id": agent_id})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json(), {"ok": True, "reply_id": "reply-1"})
        self.assertEqual(len(self.fake_chat.calls), 1)
        self.assertTrue(self.fake_chat.calls[0]["input_persisted"])
        messages = await self.storage.list_messages("alice", session_id)
        ids = [msg.id for msg in messages[0]]
        self.assertEqual(ids, ["m-user", "reply-1"])
        session = await self.storage.get_session("alice", agent_id, session_id)
        assert session is not None
        self.assertEqual(session.state.context, [])

        wrong_role = self.client.post(
            f"{API_PREFIX}/sessions/{session_id}/messages/m-user/regenerate",
            headers=headers,
            params={"agent_id": agent_id},
        )
        self.assertEqual(wrong_role.status_code, 422, wrong_role.text)
        self.assertEqual(wrong_role.json()["detail"], "only_assistant_message_can_regenerate")

    async def test_edit_resend_user_message(self) -> None:
        headers = self._login("alice")
        agent_id, session_id, _ = await self._seed(headers)
        url = f"{API_PREFIX}/sessions/{session_id}/messages/m-user/edit-resend"
        empty = self.client.post(
            url,
            headers=headers,
            params={"agent_id": agent_id},
            json={"text": "   "},
        )
        self.assertEqual(empty.status_code, 422, empty.text)
        self.assertEqual(empty.json()["detail"], "text_required")

        res = self.client.post(
            url,
            headers=headers,
            params={"agent_id": agent_id},
            json={"text": "新问题"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json(), {"ok": True, "reply_id": "reply-1"})
        messages = (await self.storage.list_messages("alice", session_id))[0]
        self.assertEqual([m.id for m in messages], ["m-user", "reply-1"])
        self.assertEqual(messages[0].get_text_content(), "新问题")
        self.assertEqual(messages[1].get_text_content(), "重答：新问题")

        wrong_role = self.client.post(
            f"{API_PREFIX}/sessions/{session_id}/messages/reply-1/edit-resend",
            headers=headers,
            params={"agent_id": agent_id},
            json={"text": "x"},
        )
        self.assertEqual(wrong_role.status_code, 422, wrong_role.text)
        self.assertEqual(wrong_role.json()["detail"], "only_user_message_can_edit")

    async def test_regenerate_missing_message_and_user_isolation(self) -> None:
        headers = self._login("alice")
        agent_id, session_id, _ = await self._seed(headers)
        missing = self.client.post(
            f"{API_PREFIX}/sessions/{session_id}/messages/nope/regenerate",
            headers=headers,
            params={"agent_id": agent_id},
        )
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(missing.json()["detail"], "message_not_found")

        bob_headers = self._login("bob")
        denied = self.client.post(
            f"{API_PREFIX}/sessions/{session_id}/messages/m-assist/regenerate",
            headers=bob_headers,
            params={"agent_id": agent_id},
        )
        self.assertEqual(denied.status_code, 404, denied.text)
