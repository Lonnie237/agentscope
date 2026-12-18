# -*- coding: utf-8 -*-
"""Slice A smoke: real backend auth + session + chat SSE + history.

Runs a local OpenAI-compatible fake model server and the real AgentScope app
(uvicorn) with Redis storage, then drives the real HTTP API end to end.
"""
import json
import os
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import uvicorn
from fastapi.middleware import Middleware
from fastapi.middleware.cors import CORSMiddleware

from agentscope.app import create_app
from agentscope.app.message_bus import RedisMessageBus
from agentscope.app.storage import AsyncSQLAlchemyStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope.message import UserMsg
from agentscope_workbench.config import get_agentscope_database_url
from agentscope_workbench.db.migrate import upgrade_head

REPLY_TEXT = "你好，我是真实后端模型，这是流式回复。"
LLM_PORT = int(os.getenv("SLICE_A_LLM_PORT", "32501"))
API_PORT = int(os.getenv("SLICE_A_API_PORT", "32500"))


class FakeLLMHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def do_POST(self):
        length = int(self.headers.get("content-length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        stream = bool(body.get("stream"))
        if not self.path.endswith("/chat/completions"):
            self.send_response(404)
            self.end_headers()
            return
        if stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            pieces = [REPLY_TEXT[i : i + 4] for i in range(0, len(REPLY_TEXT), 4)]
            for index, piece in enumerate(pieces):
                chunk = {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": body.get("model", "fake-model"),
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"role": "assistant", "content": piece}
                            if index == 0
                            else {"content": piece},
                            "finish_reason": None,
                        }
                    ],
                }
                self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
                self.wfile.flush()
            done = {
                "id": "chatcmpl-fake",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": body.get("model", "fake-model"),
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            }
            self.wfile.write(f"data: {json.dumps(done)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        else:
            payload = {
                "id": "chatcmpl-fake",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": body.get("model", "fake-model"),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": REPLY_TEXT},
                        "finish_reason": "stop",
                    }
                ],
            }
            data = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    def do_GET(self):
        if self.path.endswith("/models"):
            data = json.dumps({"object": "list", "data": [{"id": "fake-model", "object": "model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(404)
        self.end_headers()


def main() -> None:
    llm_server = ThreadingHTTPServer(("127.0.0.1", LLM_PORT), FakeLLMHandler)
    threading.Thread(target=llm_server.serve_forever, daemon=True).start()

    workdir = tempfile.mkdtemp(prefix="slice-a-")
    os.environ.setdefault("WORKBENCH_DATA_DIR", workdir)
    os.environ.setdefault(
        "WORKBENCH_DATABASE_URL",
        f"sqlite+aiosqlite:///{os.path.join(workdir, 'workbench.db')}",
    )
    upgrade_head()
    app = create_app(
        storage=AsyncSQLAlchemyStorage(
            get_agentscope_database_url(),
            auto_migrate=True,
        ),
        message_bus=RedisMessageBus(host="localhost", port=6379),
        workspace_manager=LocalWorkspaceManager(workdir),
        enable_index_worker=False,
        extra_middlewares=[
            Middleware(
                CORSMiddleware,
                allow_origins=["*"],
                allow_methods=["*"],
                allow_headers=["*"],
            )
        ],
    )
    config = uvicorn.Config(app, host="127.0.0.1", port=API_PORT, log_level="warning")
    server = uvicorn.Server(config)
    threading.Thread(target=lambda: server.run(), daemon=True).start()

    base = f"http://127.0.0.1:{API_PORT}"
    with httpx.Client(base_url=base, timeout=20.0) as client:
        for _ in range(80):
            try:
                if client.get("/openapi.json").status_code == 200:
                    break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("backend did not start")

        admin_username = os.getenv("AGENTSCOPE_DEFAULT_ADMIN_USERNAME", "admin")
        admin_password = os.getenv("AGENTSCOPE_DEFAULT_ADMIN_PASSWORD", "Admin@123456")
        admin_login = client.post(
            "/auth/login",
            json={"username": admin_username, "password": admin_password},
        )
        assert admin_login.status_code == 200, admin_login.text
        admin_headers = {
            "Authorization": f"Bearer {admin_login.json()['access_token']}",
        }
        user = f"slice-user-{uuid.uuid4().hex[:8]}"
        user_password = "SlicePass@123"
        created_user = client.post(
            "/wb/v1/admin/users",
            headers=admin_headers,
            json={"username": user, "password": user_password, "name": "Slice 用户"},
        )
        assert created_user.status_code == 201, created_user.text
        login = client.post(
            "/auth/login",
            json={"userId": user, "password": user_password},
        )
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        me = client.get("/me", headers=headers)
        assert me.status_code == 200 and me.json()["user"]["id"] == user, me.text
        assert me.json()["user"]["org_id"] == "org-finance"
        pref = client.patch("/me/preferences", headers=headers, json={"uiMode": "normal"})
        assert pref.status_code == 200 and pref.json()["uiMode"] == "normal", pref.text
        me_pref = client.get("/me", headers=headers)
        assert me_pref.status_code == 200 and me_pref.json()["preferences"]["uiMode"] == "normal", me_pref.text

        schemas = client.get("/credential/schemas", headers=headers).json()["schemas"]
        openai_schema = next((s for s in schemas if "openai" in str(s.get("title", "")).lower()), None)
        if openai_schema is None:
            raise RuntimeError(f"openai credential schema missing: {[s.get('title') for s in schemas]}")
        provider = openai_schema["properties"]["type"]["const"]
        models = client.get("/model/", params={"provider": provider}, headers=headers).json()["models"]
        model_card = models[0]
        cred = client.post(
            "/credential/",
            headers=headers,
            json={
                "data": {
                    "type": provider,
                    "name": "Slice A Fake OpenAI",
                    "api_key": "sk-local-fake",
                    "base_url": f"http://127.0.0.1:{LLM_PORT}/v1",
                }
            },
        )
        assert cred.status_code == 201, cred.text
        credential_id = cred.json()["credential_id"]

        agent = client.post(
            "/agent/",
            headers=headers,
            json={"name": "Slice 对话员工", "system_prompt": "你是真实后端测试员工。"},
        )
        assert agent.status_code == 201, agent.text
        agent_id = agent.json()["agent_id"]

        created = client.post(
            "/sessions/",
            headers=headers,
            json={
                "agent_id": agent_id,
                "name": "Slice A 真实对话",
                "chat_model_config": {
                    "type": provider,
                    "credential_id": credential_id,
                    "model": model_card["name"],
                    "model_class": model_card.get("model_class") or "",
                    "parameters": {},
                },
            },
        )
        assert created.status_code == 201, created.text
        session_id = created.json()["session_id"]

        listed = client.get("/sessions/", headers=headers)
        assert listed.status_code == 200 and listed.json()["total"] == 1, listed.text

        user_msg = UserMsg(name=user, content="你好，真实后端").model_dump(mode="json")
        chat = client.post(
            "/chat/",
            headers=headers,
            json={"agent_id": agent_id, "session_id": session_id, "input": user_msg, "mode": "chat"},
        )
        assert chat.status_code == 200, chat.text

        stream_text = ""
        with client.stream(
            "GET",
            f"/sessions/{session_id}/stream",
            params={"agent_id": agent_id},
            headers=headers,
            timeout=30.0,
        ) as events:
            for line in events.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "TEXT_BLOCK_DELTA":
                    stream_text += event.get("delta", "")
                if event.get("type") == "REPLY_END" and REPLY_TEXT in stream_text:
                    break
        assert REPLY_TEXT in stream_text, f"stream missing reply: {stream_text!r}"

        deadline = time.time() + 10
        history_text = ""
        while time.time() < deadline:
            msgs = client.get(
                f"/sessions/{session_id}/messages",
                params={"agent_id": agent_id},
                headers=headers,
            )
            assert msgs.status_code == 200, msgs.text
            history_text = json.dumps(msgs.json()["messages"], ensure_ascii=False)
            if REPLY_TEXT in history_text:
                break
            time.sleep(0.2)
        assert REPLY_TEXT in history_text, "reply not persisted in history"

        history_msgs = msgs.json()["messages"]
        assistant_msg = next(
            m for m in reversed(history_msgs) if m.get("role") == "assistant"
        )
        regenerated = client.post(
            f"/wb/v1/sessions/{session_id}/messages/{assistant_msg['id']}/regenerate",
            params={"agent_id": agent_id},
            headers=headers,
        )
        assert regenerated.status_code == 200 and regenerated.json()["ok"], regenerated.text
        assert regenerated.json()["reply_id"], regenerated.text

        history_msgs = client.get(
            f"/wb/v1/sessions/{session_id}/messages",
            params={"agent_id": agent_id},
            headers=headers,
        ).json()["messages"]
        user_msg = next(m for m in history_msgs if m.get("role") == "user")
        edited = client.post(
            f"/wb/v1/sessions/{session_id}/messages/{user_msg['id']}/edit-resend",
            params={"agent_id": agent_id},
            headers=headers,
            json={"text": "编辑重发：你好"},
        )
        assert edited.status_code == 200 and edited.json()["ok"], edited.text
        edited_history = client.get(
            f"/wb/v1/sessions/{session_id}/messages",
            params={"agent_id": agent_id},
            headers=headers,
        )
        assert edited_history.status_code == 200, edited_history.text
        edited_text = json.dumps(edited_history.json()["messages"], ensure_ascii=False)
        assert "编辑重发：你好" in edited_text and REPLY_TEXT in edited_text, edited_text

        clone = client.post(
            f"/sessions/{session_id}/clone",
            params={"agent_id": agent_id},
            headers=headers,
            json={"name": "Slice A 分支"},
        )
        assert clone.status_code == 200, clone.text

        print(json.dumps({
            "ok": True,
            "user": user,
            "provider": provider,
            "model": model_card["name"],
            "agent_id": agent_id,
            "session_id": session_id,
            "stream_contains_reply": True,
            "history_contains_reply": True,
            "clone_id": clone.json()["session_id"],
        }, ensure_ascii=False))

        for sid in [session_id, clone.json()["session_id"]]:
            client.delete(f"/sessions/{sid}", params={"agent_id": agent_id}, headers=headers)
        client.delete(f"/agent/{agent_id}", headers=headers)
        client.delete(f"/credential/{credential_id}", headers=headers)

    llm_server.shutdown()
    server.should_exit = True


if __name__ == "__main__":
    main()
