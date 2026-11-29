"""The deterministic decision layer (core/reflexes.py): the secure-field
reflex's triggers and the plan-closing reflex."""
from __future__ import annotations

from namma_agent.core import reflexes
from namma_agent.tools import todo


def _finder(text: str):
    return {"name": "GITHUB_PERSONAL_ACCESS_TOKEN"} if "github" in text.lower() else None


def test_secure_field_needs_setup_intent():
    assert reflexes.secure_field_card("configure the GitHub MCP", _finder)
    assert reflexes.secure_field_card("connect github please", _finder)
    assert reflexes.secure_field_card("what is github?", _finder) is None
    assert reflexes.secure_field_card("", _finder) is None
    assert reflexes.secure_field_card("configure github", None) is None


def test_secure_field_follow_up_looks_back_a_few_turns():
    earlier = ["hello", "I would like to configure GitHub Mcp server"]
    assert reflexes.secure_field_card("I can give you the token", _finder, earlier)
    # Setup intent without a credential word doesn't inherit history.
    assert reflexes.secure_field_card("ok add it", _finder, earlier) is None
    # Only the last few user turns count.
    old = ["configure github"] + ["chit chat"] * 6
    assert reflexes.secure_field_card("here is the token", _finder, old) is None


def test_secure_field_finder_errors_never_break_a_turn():
    def boom(_t):
        raise RuntimeError("catalog down")
    assert reflexes.secure_field_card("configure github", boom) is None


def test_secure_field_applies_only_to_owner_app_turns():
    ok = dict(mode="agent", trust="owner", remote_channel=False, tools_used=[])
    assert reflexes.secure_field_applies(**ok)
    assert reflexes.secure_field_applies(**{**ok, "mode": "setup"})
    assert not reflexes.secure_field_applies(**{**ok, "mode": "chat"})
    assert not reflexes.secure_field_applies(**{**ok, "trust": "untrusted"})
    assert not reflexes.secure_field_applies(**{**ok, "remote_channel": True})
    assert not reflexes.secure_field_applies(**{**ok, "tools_used": ["request_secret"]})


def test_finish_plan_ticks_only_a_lone_running_step():
    plan = [{"text": "a", "status": "done"}, {"text": "b", "status": "done"},
            {"text": "verify", "status": "in_progress",
             "subtasks": [{"text": "ping", "status": "in_progress"}]}]
    out = reflexes.finish_plan(plan, "completed")
    assert [t["status"] for t in out] == ["done", "done", "done"]
    assert out[2]["subtasks"][0]["status"] == "done"
    assert plan[2]["status"] == "in_progress"          # the input isn't mutated


def test_finish_plan_leaves_unfinished_work_alone():
    running_and_pending = [{"text": "a", "status": "in_progress"}, {"text": "b", "status": "pending"}]
    assert reflexes.finish_plan(running_and_pending, "completed") is None
    lone = [{"text": "a", "status": "done"}, {"text": "b", "status": "in_progress"}]
    for reason in ("cancelled", "step_limit", "token_budget", "error"):
        assert reflexes.finish_plan(lone, reason) is None
    assert reflexes.finish_plan([{"text": "a", "status": "done"}], "completed") is None
    assert reflexes.finish_plan([], "completed") is None


def test_finish_turn_plan_updates_the_session_list():
    sid = "reflex-test-session"
    with todo._LOCK:
        todo._TODOS[sid] = [{"text": "check", "status": "done"}, {"text": "verify", "status": "in_progress"}]
    try:
        assert todo.finish_turn_plan(sid, "completed")
        assert [t["status"] for t in todo.todos_for(sid)] == ["done", "done"]
        assert todo.finish_turn_plan(sid, "completed") is None   # nothing left to do
    finally:
        with todo._LOCK:
            todo._TODOS.pop(sid, None)


def test_agent_turn_closes_the_plan():
    """End to end: the model plans 3 steps, marks 2 done and the 3rd running,
    then answers without ticking it (as the tool's own guidance says). The
    turn ends with all 3 done and a reflex notice in the persisted steps."""
    from namma_agent.core.agent import Agent
    from namma_agent.core.memory import Database
    from namma_agent.core.persona import load_persona
    from namma_agent.core.providers.base import LLMResponse, Provider, ToolCall
    from namma_agent.core.tools import ToolRegistry

    class _P(Provider):
        name = "scripted"

        def __init__(self):
            super().__init__(model="scripted")
            self.replies = [
                LLMResponse(content="", tool_calls=[ToolCall(id="1", name="update_todos", args={"todos": [
                    {"text": "Check", "status": "done"}, {"text": "Register", "status": "done"},
                    {"text": "Verify", "status": "in_progress"}]})]),
                LLMResponse(content="All set: GitHub MCP is connected."),
            ]

        def is_available(self):
            return True

        def generate(self, messages, tools=None, stream=False, on_token=None, on_thinking=None):
            return self.replies.pop(0)

    reg = ToolRegistry()
    todo.register(reg)
    events = []
    agent = Agent(_P(), reg, Database(":memory:"), persona=load_persona("core"))
    res = agent.process_turn("connect github", emit=lambda e, p: events.append((e, p)))
    assert [t["status"] for t in todo.todos_for(res.session_id)] == ["done", "done", "done"]
    assert any(e == "reflex" and p["name"] == "finish_plan" for e, p in events)
    assert any(s.get("kind") == "notice" and "Decision layer" in s.get("text", "") for s in res.steps)
