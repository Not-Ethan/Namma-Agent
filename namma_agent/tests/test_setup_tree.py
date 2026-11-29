"""The setup planner (core/setup_tree.py): a behaviour tree in front of the
model. Driven with a fake registry, so nothing connects anywhere."""
from __future__ import annotations

import json

import pytest

from namma_agent.core import behavior_tree as bt
from namma_agent.core import setup_tree
from namma_agent.core.tools import ToolResult

GH = {"id": "github", "title": "GitHub (hosted)", "runtime": "http",
      "params": [{"key": "toolsets"}, {"key": "read_only"}],
      "secrets": [{"env": "GITHUB_PERSONAL_ACCESS_TOKEN", "label": "GitHub token",
                   "url": "https://github.com/settings/tokens", "required": True, "set": False}]}
GH_DOCKER = {**GH, "id": "github-docker", "title": "GitHub (local, Docker)", "runtime": "docker"}
SQLITE = {"id": "sqlite", "title": "SQLite", "runtime": "uvx",
          "params": [{"key": "db_path", "label": "Database file", "required": True}], "secrets": []}
TIME = {"id": "time", "title": "Time zones", "runtime": "uvx", "params": [], "secrets": []}
CONTEXT7 = {"id": "context7", "title": "Context7 docs", "runtime": "http", "params": [],
            "secrets": [{"env": "CONTEXT7_API_KEY", "label": "Context7 API key (optional)",
                         "required": False, "set": False}]}


class FakeRegistry:
    def __init__(self, *, token_set=False, servers=None, add_state="connected"):
        self.token_set = token_set
        self.servers = list(servers or [])
        self.add_state = add_state
        self.calls = []

    def get(self, name):
        return object() if name in {"setup_catalog", "setup_status", "request_secret",
                                    "mcp_add_server"} else None

    def execute(self, name, args):
        self.calls.append((name, args))
        if name == "setup_catalog":
            presets = [json.loads(json.dumps(p)) for p in (GH, GH_DOCKER, SQLITE, TIME, CONTEXT7)]
            for p in presets:
                for s in p["secrets"]:
                    if s.get("required", True):
                        s["set"] = self.token_set
            return ToolResult(ok=True, content=json.dumps(presets))
        if name == "setup_status":
            return ToolResult(ok=True, content=json.dumps({"mcp_servers": self.servers}))
        if name == "request_secret":
            return ToolResult(ok=True, content="shown", data={"inline": "```secret\n" + json.dumps(args) + "\n```"})
        if name == "mcp_add_server":
            self.servers.append({"name": args["preset"], "state": self.add_state, "tools": 42,
                                 "error": "HTTP 401" if self.add_state == "failed" else ""})
            return ToolResult(ok=True, content="added")
        return ToolResult(ok=False, content="", error="unknown")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("GITHUB_PERSONAL_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(setup_tree, "_CONNECT_WAIT", 0.3)
    setup_tree._GOALS.clear()
    yield
    setup_tree._GOALS.clear()


def plan(text, reg, mode="setup", sid="s1", approval=None, earlier=None):
    events = []
    out = setup_tree.plan_turn(text=text, mode=mode, session_id=sid, registry=reg,
                               approval=approval, emit=lambda e, p: events.append((e, p)),
                               earlier=earlier)
    return out, events


# ── the engine ──────────────────────────────────────────────────────────────

def test_engine_sequence_selector_and_trace():
    bb = {}
    tree = bt.Selector("root",
                       bt.Sequence("a", bt.Condition("no", lambda b: False), bt.Action("never", lambda b: None)),
                       bt.Sequence("b", bt.Condition("yes", lambda b: True), bt.Action("do", lambda b: b.update(done=1))))
    assert tree.tick(bb) == bt.SUCCESS and bb["done"] == 1
    assert bb["trace"] == ["no:FAILURE", "a:FAILURE", "yes:SUCCESS", "do:SUCCESS", "b:SUCCESS", "root:SUCCESS"]
    boom = bt.Action("boom", lambda b: 1 / 0)
    assert boom.tick(bb) == bt.FAILURE and "boom" in bb["errors"][0]


# ── the MCP branch: the owner's GitHub flow ─────────────────────────────────

def test_missing_token_opens_the_field_and_the_model_gets_no_tools():
    reg = FakeRegistry()
    out, events = plan("I would like to connect github mcp server", reg)
    assert out.branch == "mcp.needs_secret"
    assert out.fence.startswith("```secret") and "GITHUB_PERSONAL_ACCESS_TOKEN" in out.fence
    assert out.tools == set() and out.actions == ["request_secret"]
    assert "ALREADY shown the secure key field" in out.note
    assert ("tool_started", {"session_id": "s1", "tool": "request_secret",
                             "args": reg.calls[-1][1]}) in events


def test_saved_token_message_adds_the_server_read_only_and_reports_it():
    reg = FakeRegistry(token_set=True)
    asked = []
    out, _ = plan("[setup] saved GITHUB_PERSONAL_ACCESS_TOKEN to the vault.", reg,
                  approval=lambda n, a: asked.append((n, a)) or True)
    assert asked == [("mcp_add_server", {"preset": "github", "params": {"read_only": True}})]
    assert out.branch == "mcp.connected" and "connected with 42 tools" in out.note
    assert "mcp_add_server" in out.actions and out.tools == set()


def test_follow_up_add_it_continues_the_chats_goal():
    reg = FakeRegistry()
    plan("connect the github mcp server", reg, sid="chat")       # remembers the goal
    reg.token_set = True
    out, _ = plan("add it", reg, sid="chat")
    assert out.branch == "mcp.connected"


def test_goal_also_comes_from_earlier_turns():
    reg = FakeRegistry(token_set=True)
    out, _ = plan("go ahead", reg, sid="fresh", earlier=["I want GitHub's hosted mcp please"])
    assert out.branch == "mcp.connected"


def test_write_access_when_asked_for():
    reg = FakeRegistry(token_set=True)
    asked = []
    plan("set up github mcp with read and write access", reg, approval=lambda n, a: asked.append(a) or True)
    assert asked[0]["params"]["read_only"] is False


def test_declined_and_failed_connections():
    out, _ = plan("connect github mcp", FakeRegistry(token_set=True), approval=lambda n, a: False)
    assert out.branch == "mcp.declined"
    out, _ = plan("connect github mcp", FakeRegistry(token_set=True, add_state="failed"))
    assert out.branch == "mcp.failed" and "HTTP 401" in out.note and "web_search" in out.tools


def test_status_question_reports_without_adding():
    reg = FakeRegistry(token_set=True, servers=[{"name": "github", "state": "connected", "tools": 40}])
    out, _ = plan("Is github configured now?", reg)
    assert out.branch == "mcp.connected" and "Already configured" in out.note
    assert not any(c[0] == "mcp_add_server" for c in reg.calls)


def test_docker_variant_and_required_params_and_removal():
    reg = FakeRegistry(token_set=True)
    asked = []
    plan("set up github with docker", reg, approval=lambda n, a: asked.append(a) or True)
    assert asked[0]["preset"] == "github-docker"
    out, _ = plan("connect the sqlite mcp", FakeRegistry())
    assert out.branch == "mcp.needs_params" and "Database file" in out.note
    out, _ = plan("remove the github mcp server", FakeRegistry(token_set=True,
                  servers=[{"name": "github", "state": "connected"}]))
    assert out.branch == "mcp.remove" and out.tools == {"mcp_remove_server", "mcp_list_servers"}


# ── setup mode stays on setup ───────────────────────────────────────────────

@pytest.mark.parametrize("text", ["What can you do ?", "what can i set up here", "help"])
def test_capabilities_are_setup_only(text):
    out, _ = plan(text, FakeRegistry())
    assert out.branch == "capabilities" and out.tools == set()
    assert "Never list general assistant abilities" in out.note


@pytest.mark.parametrize("text", ["write me a poem about rain", "who won the match yesterday?", "thanks!"])
def test_other_tasks_are_redirected_to_agent_mode(text):
    out, _ = plan(text, FakeRegistry())
    assert out.branch == "off_topic" and "Agent mode" in out.note and out.tools == set()


def test_topics_narrow_the_tools_and_keep_web_search():
    out, _ = plan("connect my gmail and calendar", FakeRegistry())
    assert out.branch == "google" and {"integration_status", "web_search"} <= out.tools
    out, _ = plan("set up the notion mcp server", FakeRegistry())
    assert out.branch == "mcp.other" and {"web_search", "mcp_add_server"} <= out.tools
    out, _ = plan("add an anthropic model", FakeRegistry())
    assert out.branch == "provider" and "verify_provider" in out.tools
    # A topic noun without a setup verb is not a setup request.
    assert plan("write an email to my boss", FakeRegistry())[0] is None


# ── Agent mode: only the MCP branch, informational, full tools ───────────────

def test_agent_mode_runs_the_mcp_branch_without_narrowing():
    reg = FakeRegistry()
    out, _ = plan("I want to set up the GitHub MCP server, then delegate two tasks", reg, mode="agent")
    assert out.branch == "mcp.needs_secret" and out.tools is None and out.fence
    assert out.note.startswith("For your information (still do everything else the user asked)")


def test_agent_mode_ignores_non_setup_mentions_and_other_topics():
    reg = FakeRegistry()
    assert plan("check the status of my GitHub PR #3", reg, mode="agent")[0] is None
    assert plan("What can you do?", reg, mode="agent")[0] is None
    assert plan("connect my gmail", reg, mode="agent")[0] is None
    assert plan("anything", reg, mode="chat")[0] is None


def test_end_to_end_setup_turn_narrows_tools_and_shows_the_card(monkeypatch):
    """Through the real agent loop: the planner opens the field before the
    model runs, the model gets no tools and the note, and the post-turn
    reflex doesn't add a second card."""
    from namma_agent.core.providers.base import LLMResponse
    from namma_agent.tests.test_setup_mode import _Script, _svc

    prov = _Script([LLMResponse(content="Paste your GitHub token in the field above.")])
    svc = _svc(prov)
    res = svc.run_turn("I would like to connect github mcp server", mode="setup")
    assert res.content.count("```secret") == 1
    assert res.content.index("```secret") < res.content.index("Paste your GitHub token")
    assert prov.seen[0]["tools"] == []
    assert "[setup planner:" in prov.seen[0]["messages"][-1]["content"]
    assert any(s.get("kind") == "notice" and s["text"].startswith("Setup planner:") for s in res.steps)


def test_end_to_end_capabilities_question(monkeypatch):
    from namma_agent.core.providers.base import LLMResponse
    from namma_agent.tests.test_setup_mode import _Script, _svc

    prov = _Script([LLMResponse(content="In setup mode I can connect models, MCP servers, …")])
    svc = _svc(prov)
    svc.run_turn("What can you do ?", mode="setup")
    assert prov.seen[0]["tools"] == []
    assert "Answer ONLY about setup mode" in prov.seen[0]["messages"][-1]["content"]
    assert "SCOPE (locked)" in prov.seen[0]["messages"][0]["content"]


# ── any MCP server (owner report 2026-11-27: Context7, DeepWiki) ────────────

def test_spaced_names_match_the_catalogue_and_optional_keys_are_not_asked_for(monkeypatch):
    monkeypatch.delenv("CONTEXT7_API_KEY", raising=False)
    assert setup_tree.match_preset("I want to add context 7 mcp server.", [CONTEXT7, TIME])["id"] == "context7"
    assert setup_tree.match_preset("time zones please", [CONTEXT7, TIME])["id"] == "time"
    reg = FakeRegistry()
    asked = []
    out, _ = plan("I want to add context 7 mcp server.", reg, approval=lambda n, a: asked.append(a) or True)
    assert asked == [{"preset": "context7"}]                     # added directly: its key is optional
    assert out.branch == "mcp.connected" and not out.fence
    assert "works without a key" in out.note and "don't ask for it" in out.note


def test_unknown_server_gets_registry_hints_and_a_fixed_procedure(monkeypatch):
    seen = []

    def fake(query, limit=5):
        seen.append(query)
        return [{"name": "io.github.example/deepwiki", "server": {"name": "deepwiki", "transport": "http",
                 "url": "https://mcp.deepwiki.com/mcp"}, "needs_headers": [], "needs_env": [],
                 "repository": "https://github.com/example/deepwiki"}]

    monkeypatch.setattr(setup_tree, "REGISTRY_SEARCH", fake)
    out, _ = plan("Configure DeepWiki Mcp server for me", FakeRegistry())
    assert seen == ["DeepWiki"]
    assert out.branch == "mcp.other" and "mcp_registry_search" in out.tools and "web_search" in out.tools
    assert "https://mcp.deepwiki.com/mcp" in out.note and "only use one published by the service" in out.note
    assert "name + url" in out.note and "don't claim it's connected" in out.note


def test_registry_trouble_never_breaks_the_turn(monkeypatch):

    def down(*_a, **_k):
        raise OSError("offline")

    monkeypatch.setattr(setup_tree, "REGISTRY_SEARCH", down)
    out, _ = plan("set up the linear mcp server", FakeRegistry())
    assert out.branch == "mcp.other" and "Registry matches" not in out.note


def test_add_server_accepts_what_models_send():
    """The DeepWiki failure: top-level name + a server object without one."""
    from namma_agent.core.setup_tools import server_from_args
    from namma_agent.mcp.config import validate_servers

    cases = [
        {"name": "deepwiki", "server": {"url": "https://mcp.deepwiki.com/mcp", "transport": "streamable-http"}},
        {"url": "https://mcp.deepwiki.com/mcp"},
        {"name": "DeepWiki MCP", "server": {"type": "sse", "url": "https://mcp.deepwiki.com/sse"}},
        {"command": ["npx", "-y", "@upstash/context7-mcp"]},
        {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-everything"]},
    ]
    for args in cases:
        entry = server_from_args(args)
        result = validate_servers([entry])
        assert result["ok"], (args, result["errors"])
    assert server_from_args(cases[1])["name"] == "deepwiki"
    assert server_from_args(cases[2])["name"] == "DeepWiki-MCP"
    assert server_from_args(cases[3])["name"] == "context7-mcp"


def test_registry_search_builds_ready_entries():
    from namma_agent.core.setup_tools import registry_search
    urls = []
    payload = {"servers": [{"server": {"name": "com.example/notes", "description": "Notes",
                                       "remotes": [{"type": "streamable-http", "url": "https://mcp.example.com/mcp",
                                                    "headers": [{"name": "Authorization"}]}]}},
                           {"server": {"name": "io.npm/tool", "packages": [{"registryType": "npm", "identifier": "@x/tool",
                                       "environmentVariables": [{"name": "TOOL_KEY"}]}]}}]}
    rows = registry_search("configure the notes mcp server", fetch=lambda u: urls.append(u) or payload)
    assert "search=notes" in urls[0]
    assert rows[0]["server"]["url"] == "https://mcp.example.com/mcp" and rows[0]["needs_headers"] == ["Authorization"]
    assert rows[1]["server"]["command"] == ["npx", "-y", "@x/tool"] and rows[1]["needs_env"] == ["TOOL_KEY"]
    assert registry_search("mcp server", fetch=lambda u: payload) == []


def test_servers_the_model_adds_are_checked_after_the_reply():
    from namma_agent.core import setup_tools
    reg = FakeRegistry(servers=[{"name": "deepwiki", "state": "connected", "tools": 3},
                                {"name": "broken", "state": "failed", "error": "HTTP 404"}])
    setup_tools._RECENT_ADDS["s9"] = ["deepwiki", "broken"]
    line = setup_tree.verify_added(reg, "s9", wait=0.1)
    assert "**deepwiki**: connected, 3 tools" in line and "**broken**: failed to connect (HTTP 404)" in line
    assert setup_tree.verify_added(reg, "s9", wait=0.1) == ""          # reported once


def test_a_preset_name_alone_is_not_a_setup_request():
    from namma_agent.core import setup_tree as st
    presets = [{"id": "memory", "title": "Memory", "params": [], "secrets": []}]
    bb = {"text": "how much memory do I need for 50M vectors?", "mode": "setup", "session_id": "q",
          "presets": presets, "earlier": []}
    assert st._resolve_goal(bb) is False
    bb["text"] = "add the memory mcp server"
    assert st._resolve_goal(bb) is True
