"""A failed turn is saved (owner report 2026-11-27): after switching chats or a
reload, the prompt and its error are still there, and the error never reaches
the model's history."""
from __future__ import annotations

from fastapi.testclient import TestClient

from namma_agent.core.memory import Database
from namma_agent.core.providers.base import LLMResponse, Provider
from namma_agent.core.tools import ToolRegistry
from namma_agent.server.api import create_app
from namma_agent.service import NammaAgentService


class _Broken(Provider):
    name = "broken"

    def __init__(self):
        super().__init__(model="broken")

    def is_available(self):
        return True

    def generate(self, *a, **k):
        raise RuntimeError("No LLM provider is available: openai: no API key")


class _Ok(_Broken):
    def generate(self, messages, tools=None, stream=False, on_token=None, on_thinking=None):
        self.seen = messages
        return LLMResponse(content="fine now")


def _svc(provider):
    svc = NammaAgentService(config={"persona": "core", "conversation": {}}, provider=provider,
                            registry=ToolRegistry(), db=Database(":memory:"))
    svc.auto_title = lambda _sid: None
    return svc


def test_record_turn_error_saves_the_prompt_once_and_the_error():
    svc = _svc(_Broken())
    sid = svc.db.create_session()
    svc.record_turn_error(sid, "hello there", "boom")
    turns = svc.db.session_turns(sid)
    assert [(t["role"], t["content"]) for t in turns] == [("user", "hello there"), ("error", "boom")]
    # The prompt already saved by the turn isn't saved twice.
    sid2 = svc.db.create_session()
    svc.db.add_turn(sid2, "user", "hi")
    svc.record_turn_error(sid2, "hi", "boom")
    assert [t["role"] for t in svc.db.session_turns(sid2)] == ["user", "error"]


def test_a_pasted_key_in_a_failed_prompt_is_redacted():
    svc = _svc(_Broken())
    sid = svc.db.create_session()
    svc.record_turn_error(sid, "my key sk-proj-" + "A1b2C3d4" * 6, "boom")
    assert "A1b2C3d4" not in svc.db.session_turns(sid)[0]["content"]


def test_failed_first_turn_survives_a_reload_and_lists_the_chat():
    svc = _svc(_Broken())
    client = TestClient(create_app(svc))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "user_input", "text": "hello there", "client_ref": "ref1"})
        sid = None
        while True:
            msg = ws.receive_json()
            if msg.get("type") == "session_started":
                sid = msg["session_id"]
            if msg.get("type") == "error":
                assert "no API key" in msg["message"]
                break
    history = client.get(f"/api/sessions/{sid}").json()["turns"]
    assert [t["role"] for t in history] == ["user", "error"]
    assert "no API key" in history[1]["content"]
    assert any(s["id"] == sid for s in client.get("/api/sessions").json()["sessions"])


def test_error_turns_never_reach_the_model():
    svc = _svc(_Ok())
    sid = svc.db.create_session()
    svc.db.add_turn(sid, "user", "first try")
    svc.record_turn_error(sid, "first try", "provider exploded")
    svc.run_turn("second try", session_id=sid)
    sent = " ".join(str(m.get("content")) for m in svc.provider.seen)
    assert "provider exploded" not in sent and "first try" in sent
