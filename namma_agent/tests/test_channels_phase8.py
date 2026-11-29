"""Phase 8 — messaging channels as full clients: projects, Learning Room,
question cards, pickers, personas, pairing, Telegram buttons, live status and
in-chat approvals."""
from __future__ import annotations

import json
import threading

import pytest

from namma_agent.comms.actions import ChannelActions
from namma_agent.comms.inbound import InboundBridge
from namma_agent.comms.rich import answer_message, letters_to_response, question_text, split_rich
from namma_agent.comms.telegram import TelegramChannel, TelegramInbound
from namma_agent.core.devices import DeviceStore
from namma_agent.core.memory import Database
from namma_agent.core.providers.base import LLMResponse, Provider
from namma_agent.core.tools import ToolRegistry
from namma_agent.service import NammaAgentService

Q = {"id": "q1a2b3c4", "qtype": "single", "prompt": "2 + 2 = ?", "options": ["3", "4", "5"]}


class _Provider(Provider):
    name = "scripted"

    def __init__(self):
        super().__init__(model="scripted")

    def is_available(self):
        return True

    def generate(self, messages, tools=None, stream=False, on_token=None, on_thinking=None):
        return LLMResponse(content="ok")


@pytest.fixture
def svc(tmp_path):
    s = NammaAgentService(config={"persona": "core", "conversation": {}}, provider=_Provider(),
                          registry=ToolRegistry(), db=Database(":memory:"))
    s.__dict__["_devices"] = DeviceStore(tmp_path / "d.sqlite3")
    return s


class FakeBridge(InboundBridge):
    def __init__(self, on_message):
        super().__init__(on_message)
        self.out: list[str] = []
        self.menus: list[tuple[str, list]] = []
        self.questions: list[dict] = []

    def _say(self, text):
        self.out.append(text)

    def _say_menu(self, text, buttons):
        self.out.append(text)
        self.menus.append((text, buttons))

    def _send_question(self, q):
        self.questions.append(q)
        self.out.append(question_text(q))


def _bridge(svc, reply="ok"):
    calls = []

    def on_msg(text, sid, mode, askpass=None, model=None):
        calls.append((text, sid))
        return (reply(text) if callable(reply) else reply), sid or "plain-sid"
    b = FakeBridge(on_msg)
    b.actions = ChannelActions(svc)
    return b, calls


# ── rich replies ────────────────────────────────────────────────────────────

def test_split_rich_extracts_question_and_replies():
    reply = ("Nice work.\n\n```question\n" + json.dumps(Q) + "\n```\n"
             "```replies\n[\"Yes, I'm confident\", \"Not yet\"]\n```")
    r = split_rich(reply)
    assert r.text == "Nice work."
    assert r.questions[0]["id"] == Q["id"]
    assert r.replies == ["Yes, I'm confident", "Not yet"]
    # Ordinary code blocks survive.
    assert split_rich("```python\nprint(1)\n```").text.startswith("```python")


def test_question_text_and_letter_answers():
    t = question_text(Q)
    assert "A. 3" in t and "B. 4" in t and "letter" in t
    assert letters_to_response(Q, "b") == 1
    assert letters_to_response(Q, "four") is None
    multi = {**Q, "qtype": "multi"}
    assert letters_to_response(multi, "A, C") == [0, 2]
    assert answer_message(Q, 1) == '[answer q=q1a2b3c4] {"response": 1}'


def test_typed_letter_answers_the_open_card(svc):
    b, calls = _bridge(svc, reply="Let's check:\n```question\n" + json.dumps(Q) + "\n```")
    b.handle_text("quiz me")
    assert b.questions and b._open_question["id"] == Q["id"]
    b._deliver = lambda reply, ref=None: None      # don't open a new card
    b.handle_text("B")
    assert calls[-1][0] == '[answer q=q1a2b3c4] {"response": 1}'
    assert b._open_question is None


# ── projects ────────────────────────────────────────────────────────────────

def test_project_new_enters_project_chat(svc):
    b, calls = _bridge(svc)
    b.handle_text("/project new Website")
    assert b._context["kind"] == "project" and b._context["label"] == "Website"
    pid = b._context["id"]
    sid = b._session_id
    assert svc.db.get_session(sid)["project_id"] == pid
    b.handle_text("what's next?")
    assert calls[-1] == ("what's next?", sid)
    b.handle_text("/note We deploy on Fridays")
    assert any("Fridays" in m["content"] for m in svc.db.list_scope_memory("project", pid))
    b.handle_text("/new")                        # fresh chat, same project
    assert b._context["kind"] == "project" and b._session_id != sid
    b.handle_text("/home")
    assert b._context["kind"] == "chat" and b._session_id is None


def test_projects_picker_opens_project(svc):
    svc.db.create_project("Alpha", "")
    svc.db.create_project("Beta", "")
    b, _ = _bridge(svc)
    b.handle_text("/projects")
    text, buttons = b.menus[-1]
    assert "Alpha" in text and buttons[0][1] == "pick:1"
    label = [lb for lb, _ in buttons if "Beta" in lb][0]
    idx = [lb for lb, _ in buttons].index(label) + 1
    b.handle_text(str(idx))
    assert b._context["kind"] == "project" and b._context["label"] == "Beta"


def test_picker_text_moves_on(svc):
    svc.db.create_project("Alpha", "")
    b, calls = _bridge(svc)
    b.handle_text("/projects")
    b.handle_text("never mind, tell me a joke")
    assert b._picker is None and calls[-1][0] == "never mind, tell me a joke"


# ── learning room ───────────────────────────────────────────────────────────

def test_learn_topic_modules_and_lesson(svc):
    t = svc.db.create_learning_topic("Rust", "solid")
    svc.db.set_learning_plan(t["id"], [{"title": "Ownership", "summary": "who owns data"},
                                       {"title": "Borrowing", "summary": "references"}])
    b, calls = _bridge(svc)
    b.handle_text("/learn")
    assert "Rust" in b.menus[-1][0]
    b.handle_text("1")                            # the topic → its modules
    assert "Ownership" in b.menus[-1][0]
    b.handle_text("1")                            # the first module → a lesson
    assert b._context["kind"] == "lesson" and "Ownership" in b._context["label"]
    lesson_sid = b._session_id
    assert calls[-1] == ("Let's start the lesson.", lesson_sid)
    assert svc.db.get_topic_by_session(lesson_sid)["id"] == t["id"]


def test_learn_new_topic_builds_path(svc):
    b, calls = _bridge(svc)
    b.handle_text("/learn Quantum computing deep")
    topics = svc.db.list_learning_topics()
    assert topics[0]["title"] == "Quantum computing" and topics[0]["depth"] == "deep"
    assert calls[0][0].startswith("[build path]")
    assert calls[0][1] == topics[0]["session_id"]


# ── personas, memory, pairing ───────────────────────────────────────────────

def test_persona_picker_switches_persona(svc, monkeypatch):
    import namma_agent.config as cfg
    monkeypatch.setattr(cfg, "update_config", lambda patch: {})
    b, _ = _bridge(svc)
    b.handle_text("/persona")
    text, buttons = b.menus[-1]
    target = next(i for i, (lb, _) in enumerate(buttons, 1) if lb.startswith("Seneca"))
    b.handle_text(str(target))
    assert svc.persona.id == "seneca" and "Seneca" in b.out[-1]


def test_pair_command_mints_code(svc):
    b, _ = _bridge(svc)
    b.handle_text("/pair")
    assert "Pairing code" in b.out[-1]
    assert svc.devices.pending_codes() == 1


def test_pair_refused_for_non_owner(svc):
    b, _ = _bridge(svc)
    b.trust = "trusted"
    b.handle_text("/pair")
    assert "Only the owner" in b.out[-1] and svc.devices.pending_codes() == 0


def test_chat_only_bridge_has_no_room_commands():
    b = FakeBridge(lambda t, s, m, a=None, model=None: ("ok", s))
    seen = []
    b._process = lambda text, ref=None: seen.append(text)
    b.handle_text("/projects")
    assert seen == ["/projects"]                  # not consumed without actions


# ── Telegram transport ──────────────────────────────────────────────────────

def _tg(svc, reply="ok"):
    ch = TelegramChannel(token="t", chat_id="42")
    sent, menus, posts = [], [], []
    ch.send = lambda text, reply_to=None: sent.append(text) or True
    ch.send_menu = lambda text, markup: (sent.append(text), menus.append(markup)) and True
    ch.post_sync = lambda method, body: posts.append((method, body)) or {"ok": True, "result": {"message_id": 77}}
    calls = []
    tg = TelegramInbound(ch, lambda t, s, m, a=None, model=None: (calls.append(t) or (reply(t) if callable(reply) else reply), s or "sid"))
    tg.actions = ChannelActions(svc)
    tg._bg = lambda fn, *args: fn(*args)            # run "background" work inline
    return tg, sent, menus, posts, calls


def test_telegram_question_buttons_and_tap_answer(svc):
    tg, sent, menus, posts, calls = _tg(svc, reply=lambda t: "```question\n" + json.dumps(Q) + "\n```" if t == "quiz" else "graded")
    tg.handle_text("quiz")
    kb = menus[-1]["inline_keyboard"]
    assert [b["callback_data"] for row in kb for b in row] == ["qa:0", "qa:1", "qa:2"]
    tg._dispatch({"callback_query": {"id": "c1", "data": "qa:1",
                                     "message": {"chat": {"id": 42}, "message_id": 5}}})
    assert calls[-1] == '[answer q=q1a2b3c4] {"response": 1}'
    assert ("answerCallbackQuery", {"callback_query_id": "c1"}) in posts


def test_telegram_pick_button_runs_picker(svc):
    svc.db.create_project("Alpha", "")
    tg, sent, menus, posts, calls = _tg(svc)
    tg.handle_text("/projects")
    tg._dispatch({"callback_query": {"id": "c2", "data": "pick:1", "message": {"chat": {"id": 42}, "message_id": 6}}})
    assert tg._context["kind"] == "project"


def test_telegram_callback_from_other_chat_ignored(svc):
    tg, sent, menus, posts, calls = _tg(svc)
    tg._dispatch({"callback_query": {"id": "x", "data": "cmd:/status", "message": {"chat": {"id": 1}}}})
    assert posts == [] and calls == []


def test_telegram_activity_status_line_is_edited_then_removed(svc):
    tg, sent, menus, posts, calls = _tg(svc)
    deleted = []
    tg._delete_message = lambda mid: deleted.append(mid)
    tg._activity("tool_started", {"tool": "web_search"})
    tg._activity("tool_started", {"tool": "read_document"})
    assert posts[0][0] == "sendMessage" and "Searching the web" in posts[0][1]["text"]
    assert posts[1][0] == "editMessageText" and posts[1][1]["message_id"] == 77
    tg._turn_finished()
    assert deleted == [77]


def test_telegram_approval_round_trip(svc):
    tg, sent, menus, posts, calls = _tg(svc)
    shown = []
    tg._channel.send_menu_html = lambda html, markup: shown.append(markup)
    result = {}
    t = threading.Thread(target=lambda: result.setdefault("ok", tg._approve("run_shell", {"command": "rm -rf build"})))
    t.start()
    for _ in range(100):
        if shown:
            break
        threading.Event().wait(0.01)
    data = shown[0]["inline_keyboard"][0][0]["callback_data"]       # ✅ Allow
    tg._dispatch({"callback_query": {"id": "a", "data": data, "message": {"chat": {"id": 42}, "message_id": 9}}})
    t.join(timeout=2)
    assert result["ok"] is True


# ── service wiring ──────────────────────────────────────────────────────────

def test_channel_turn_uses_interactive_approver_only_when_asked(svc, monkeypatch):
    from namma_agent.core import interactive
    from namma_agent.core.trust import allow_all, reset_message_trust, set_message_trust
    seen = {}

    class R:
        content, session_id = "ok", "s"
    monkeypatch.setattr(svc, "run_turn", lambda text, **kw: seen.update(kw) or R())
    approver = lambda tool, args: False  # noqa: E731
    tok = interactive.set_channel_approver(approver)
    ttok = set_message_trust("owner")
    try:
        svc._channel_turn("hi", None, "agent")
        assert seen["approval"] is allow_all                  # default: auto
        svc.config.setdefault("comms", {})["approvals"] = "ask"
        svc._channel_turn("hi", None, "agent")
        assert seen["approval"] is approver
    finally:
        reset_message_trust(ttok)
        interactive.reset_channel_approver(tok)


def test_channel_turn_forwards_tool_activity(svc, monkeypatch):
    from namma_agent.core import interactive
    events = []

    class R:
        content, session_id = "ok", "s"

    def fake_run(text, sink=None, **kw):
        sink("tool_started", {"tool": "web_search"})
        sink("token", {"text": "x"})
        return R()
    monkeypatch.setattr(svc, "run_turn", fake_run)
    tok = interactive.set_activity_sink(lambda e, p: events.append((e, p["tool"])))
    try:
        svc._channel_turn("hi", None, "agent")
    finally:
        interactive.reset_activity_sink(tok)
    assert events == [("tool_started", "web_search")]


def test_comms_manager_hands_actions_to_bridges(svc, monkeypatch):
    from namma_agent.comms.manager import CommsManager
    tg = TelegramChannel(token="t", chat_id="42")
    m = CommsManager(telegram=tg)
    monkeypatch.setattr(TelegramInbound, "start", lambda self: None)
    monkeypatch.setattr(TelegramInbound, "_say", lambda self, text: None)
    acts = ChannelActions(svc)
    m.start_inbound(lambda *a, **k: ("ok", "s"), actions=acts)
    assert m._inbound and m._inbound[0].actions is acts
    m.stop()
