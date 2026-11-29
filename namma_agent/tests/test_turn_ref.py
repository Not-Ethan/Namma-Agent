"""Stop → edit / regenerate (owner bug, 2026-11-28): every event of a turn carries
the client's ``turn_ref``, and a turn whose prompt was rewound while it wound
down does not save an orphan reply after the new prompt."""
from __future__ import annotations

from fastapi.testclient import TestClient

from namma_agent.core.memory import Database
from namma_agent.server.api import create_app
from namma_agent.tests.test_event_protocol import _Streaming, _svc, _until


def test_every_turn_event_carries_the_turn_ref():
    svc = _svc(_Streaming("a b c"))
    sid = svc.db.create_session()
    client = TestClient(create_app(svc))
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "user_input", "text": "hi", "session_id": sid, "turn_ref": "t42"})
        events = _until(ws, "turn_result")
    turn = [e for e in events if e["type"] in ("session_started", "token", "turn_result",
                                               "turn_started", "prompt_saved")]
    assert turn and all(e.get("turn_ref") == "t42" for e in turn), turn


def test_a_turn_without_a_ref_still_works():
    svc = _svc(_Streaming("a b"))
    client = TestClient(create_app(svc))
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "user_input", "text": "hi"})
        events = _until(ws, "turn_result")
    assert "turn_ref" not in events[-1]


def test_turn_exists():
    db = Database(":memory:")
    sid = db.create_session()
    tid = db.add_turn(sid, "user", "hello")
    assert db.turn_exists(sid, tid)
    db.delete_turns_from(sid, tid)
    assert not db.turn_exists(sid, tid)


def test_a_rewound_stopped_turn_saves_no_orphan_reply():
    """Stop, then edit: the client truncates the prompt while the old turn is
    still winding down. The old turn must not append its reply afterwards."""
    svc = _svc(_Streaming("x"))
    sid = svc.db.create_session()
    real_add = svc.db.add_turn
    state = {"cancel": False}

    def add_turn(session_id, role, content, *a, **k):
        tid = real_add(session_id, role, content, *a, **k)
        if role == "user":
            # The user edits the prompt (rewind) and the Stop lands.
            svc.db.delete_turns_from(session_id, tid)
            state["cancel"] = True
        return tid

    svc.db.add_turn = add_turn
    result = svc.run_turn("old prompt", sid, should_cancel=lambda: state["cancel"])
    svc.db.add_turn = real_add
    assert result.exit_reason == "cancelled"
    assert result.assistant_turn_id is None
    assert [t["role"] for t in svc.db.recent_turns(sid, limit=10)] == []


def test_a_stopped_turn_whose_prompt_survives_is_still_saved():
    svc = _svc(_Streaming("x"))
    sid = svc.db.create_session()
    result = svc.run_turn("prompt", sid, should_cancel=lambda: True)
    assert result.exit_reason == "cancelled"
    assert result.assistant_turn_id is not None
