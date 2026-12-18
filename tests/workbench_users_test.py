# -*- coding: utf-8 -*-
"""Account/password login and admin user creation tests."""
import tempfile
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


class WorkbenchUsersTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        workdir = self.enterContext(tempfile.TemporaryDirectory())
        self.env = patch.dict(
            "os.environ",
            {
                "AGENTSCOPE_DEFAULT_ADMIN_USERNAME": "admin",
                "AGENTSCOPE_DEFAULT_ADMIN_PASSWORD": "Admin@123456",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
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

    def _admin_headers(self) -> dict[str, str]:
        res = self.client.post(
            f"{API_PREFIX}/auth/login",
            json={"username": "admin", "password": "Admin@123456"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["role"], "admin")
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    def _login(self, username: str, password: str) -> Any:
        return self.client.post(
            f"{API_PREFIX}/auth/login",
            json={"username": username, "password": password},
        )

    def test_default_admin_and_create_user_password_login(self) -> None:
        admin = self._admin_headers()

        denied = self.client.get(
            f"{API_PREFIX}/admin/users",
            headers={"Authorization": f"Bearer {self._login('mock-user', TEST_PASSWORD).json()['access_token']}"},
        )
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(denied.json()["detail"], "admin_required")

        created = self.client.post(
            f"{API_PREFIX}/admin/users",
            headers=admin,
            json={
                "username": "new-user",
                "password": "NewPass@123",
                "name": "新同事",
                "title": "出纳岗",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        body = created.json()
        self.assertEqual(body["id"], "new-user")
        self.assertEqual(body["name"], "新同事")
        self.assertEqual(body["role"], "user")
        self.assertEqual(body["status"], "active")
        self.assertNotIn("password_hash", body)
        self.assertNotIn("password", body)

        duplicate = self.client.post(
            f"{API_PREFIX}/admin/users",
            headers=admin,
            json={"username": "new-user", "password": "NewPass@123"},
        )
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        self.assertEqual(duplicate.json()["detail"], "username_exists")

        invalid = self.client.post(
            f"{API_PREFIX}/admin/users",
            headers=admin,
            json={"username": "bad user", "password": "NewPass@123"},
        )
        self.assertEqual(invalid.status_code, 422, invalid.text)
        short = self.client.post(
            f"{API_PREFIX}/admin/users",
            headers=admin,
            json={"username": "short-pass", "password": "123"},
        )
        self.assertEqual(short.status_code, 422, short.text)
        self.assertEqual(short.json()["detail"], "password_too_short")

        listed = self.client.get(f"{API_PREFIX}/admin/users", headers=admin)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertTrue(any(item["id"] == "new-user" for item in listed.json()["users"]))

        login_ok = self._login("new-user", "NewPass@123")
        self.assertEqual(login_ok.status_code, 200, login_ok.text)
        self.assertEqual(login_ok.json()["name"], "新同事")
        self.assertEqual(login_ok.json()["role"], "user")

        wrong = self._login("new-user", "wrong-password")
        self.assertEqual(wrong.status_code, 401, wrong.text)
        self.assertEqual(wrong.json()["detail"], "invalid_credentials")
        missing = self.client.post(
            f"{API_PREFIX}/auth/login",
            json={"username": "new-user"},
        )
        self.assertEqual(missing.status_code, 422, missing.text)
        self.assertEqual(missing.json()["detail"], "password_required")

        self_change = self.client.patch(
            f"{API_PREFIX}/admin/users/admin",
            headers=admin,
            json={"role": "user"},
        )
        self.assertEqual(self_change.status_code, 422, self_change.text)
        self.assertEqual(self_change.json()["detail"], "cannot_modify_self")

        disabled = self.client.patch(
            f"{API_PREFIX}/admin/users/new-user",
            headers=admin,
            json={"status": "disabled"},
        )
        self.assertEqual(disabled.status_code, 200, disabled.text)
        blocked = self._login("new-user", "NewPass@123")
        self.assertEqual(blocked.status_code, 403, blocked.text)
        self.assertEqual(blocked.json()["detail"], "user_disabled")

        enabled = self.client.patch(
            f"{API_PREFIX}/admin/users/new-user",
            headers=admin,
            json={"status": "active"},
        )
        self.assertEqual(enabled.status_code, 200, enabled.text)
        self.assertEqual(self._login("new-user", "NewPass@123").status_code, 200)
