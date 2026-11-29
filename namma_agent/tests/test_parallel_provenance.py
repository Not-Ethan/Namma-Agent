"""Parallel tool calls keep their results on their own steps (2026-11-27 run
review: the Runs trail showed Milvus results under a Qdrant query because a
finished call was matched to the NEWEST running step of the same tool).

The model always got the right results (keyed by call id); this guards the
activity timeline and the sub-agent trail the user reads."""
from __future__ import annotations

import time

from namma_agent.core.agent import Agent, _record_step
from namma_agent.core.memory import Database
from namma_agent.core.persona import load_persona
from namma_agent.core.providers.base import LLMResponse, Provider, ToolCall
from namma_agent.core.tools import ToolRegistry, ToolResult

QUERIES = ["qdrant releases", "milvus licence", "weaviate hybrid"]


def _slow_search(args):
    q = args["query"]
    time.sleep({"qdrant releases": 0.15, "milvus licence": 0.0, "weaviate hybrid": 0.07}[q])
    return ToolResult(ok=True, content=f"results for {q}")


class _P(Provider):
    name = "scripted"

    def __init__(self):
        super().__init__(model="scripted")
        self.calls = 0

    def is_available(self):
        return True

    def generate(self, messages, tools=None, stream=False, on_token=None, on_thinking=None):
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(content="", tool_calls=[ToolCall(id=f"c{i}", name="web_search", args={"query": q})
                                                       for i, q in enumerate(QUERIES)])
        return LLMResponse(content="done")


def test_timeline_keeps_each_parallel_result_on_its_call():
    reg = ToolRegistry()
    reg.register("web_search", "Search.", {"type": "object", "properties": {"query": {"type": "string"}}},
                 _slow_search)
    agent = Agent(_P(), reg, Database(":memory:"), persona=load_persona("core"))
    res = agent.process_turn("compare them")
    tools = [s for s in res.steps if s.get("kind") == "tool"]
    assert len(tools) == 3
    for st in tools:
        assert st["summary"] == f"results for {st['args']['query']}"


def test_record_step_without_call_ids_matches_the_oldest_running_step():
    steps: list = []
    for q in QUERIES:
        _record_step(steps, "tool_started", {"tool": "web_search", "args": {"query": q}})
    for q in QUERIES:                       # results arrive in call order
        _record_step(steps, "tool_finished", {"tool": "web_search", "ok": True, "summary": q})
    assert [s["summary"] for s in steps] == QUERIES


def test_subagent_trail_keeps_each_parallel_result_on_its_call(tmp_path):
    from namma_agent.tests.test_delegation import _wire

    def script(goal, messages, tools):
        if not any(m.get("role") == "tool" for m in messages):
            return LLMResponse(content="", tool_calls=[ToolCall(id=f"c{i}", name="web_search", args={"query": q})
                                                       for i, q in enumerate(QUERIES)])
        return LLMResponse(content="report")

    reg, _, _, _, events, _ = _wire(script, tmp_path=tmp_path)
    reg.get("web_search").handler = _slow_search
    reg.execute("delegate_task", {"goal": "compare", "toolsets": ["web"]})
    trail = [p["run"] for e, p in events if e == "subagent"][-1]["meta"]["trail"]
    assert len(trail) == 3
    for st in trail:
        assert st["result"].endswith(st["args"].split('"query": "')[1].split('"')[0])
