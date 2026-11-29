"""The setup planner: a behaviour tree in front of the model (hybrid, not
fully deterministic).

Setup work is mostly fixed: name a service → its token → add the server →
check it connected. The model kept getting those fixed steps wrong (live,
gpt-5.6-terra, 2026-11-27): it answered "what can you do?" in Setup mode with
the general assistant's abilities, and after the GitHub token was saved it
promised to connect, then claimed `mcp_add_server` "isn't exposed" (it was).

So each setup turn first ticks a behaviour tree (core/behavior_tree.py) over
the live state. The tree:

1. **Decides the branch** from cheap signals (preset named in the message or
   the chat, the "[setup] saved NAME" message, follow-ups like "add it",
   setup vocabulary), never from a model call.
2. **Does the fixed steps itself** where the right action is known: opens the
   secure field when the token is missing; adds the preset server (through
   the normal approval card) once the token is saved; waits briefly and reads
   back whether it connected.
3. **Hands the rest to the model** with a short planner note (what is true,
   what was done, what to do next) and, in Setup mode, only the tools that
   branch needs (web search is kept for fixes and services outside the
   catalogue). The model still writes every reply and handles anything the
   tree didn't foresee.

Cost: no extra model calls (fewer tool schemas usually make the one call
cheaper); latency: milliseconds, plus up to a few seconds when the tree waits
for a freshly added server to connect.

Agent mode uses only the MCP branch (secure field / add server / status),
with no tool narrowing, so a mixed request still gets the full agent.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from namma_agent.core.behavior_tree import FAILURE, SUCCESS, Action, Condition, Selector, Sequence

# ── what the model may use per branch (Setup mode) ──────────────────────────
WEB = {"web_search", "web_extract"}
MCP_TOOLS = {"mcp_list_servers", "mcp_add_server", "mcp_remove_server", "mcp_detect",
             "mcp_registry_search", "request_secret", "setup_catalog"} | WEB
PROVIDER_TOOLS = {"setup_status", "setup_catalog", "save_provider", "save_model",
                  "verify_provider", "request_secret"} | WEB
GOOGLE_TOOLS = {"integration_status", "gws_auth_login", "setup_status"} | WEB
MAIL_TOOLS = {"setup_catalog", "mail_add_account", "mail_test_account", "request_secret",
              "integration_status"} | WEB
MESSAGING_TOOLS = {"integration_status", "setup_status", "request_secret"} | WEB
NO_TOOLS: set = set()

# ── signals ─────────────────────────────────────────────────────────────────
_CAPS = re.compile(r"\b(what|which)\s+(can|could|do)\s+(you|u)\s+(do|set\s*up|configure|help)|"
                   r"\bwhat\s+can\s+i\s+(set\s*up|configure|connect)|^\s*help\s*[?!.]*\s*$|\bcapabilit|"
                   r"\bwhat\s+(is|does)\s+setup\s+mode", re.I)
_SETUP_WORDS = re.compile(
    r"\b(configur\w*|set\s*up|setup|connect\w*|install\w*|add|remove|delete|enabl\w*|disabl\w*|"
    r"key|token|secret|vault|password|model|provider|mcp|server|tool|gmail|google|calendar|drive|"
    r"workspace|e-?mail|mail|imap|smtp|telegram|whatsapp|discord|slack|signal|messag\w*|"
    r"integrat\w*|verify|status|log\s*in|sign\s*in|fix|error|fail\w*|broken|not\s+working|"
    r"switch|default|api|openai|anthropic|claude|gemini|ollama|openrouter|github|docker|"
    r"configured|working|ready)\b", re.I)
_SAVED = re.compile(r"\[setup\]\s*saved\s+([A-Z][A-Z0-9_]{2,63})", re.I)
_FOLLOW_UP = re.compile(r"^\s*(yes|yep|yeah|ok(ay)?|sure|do\s+it|go\s+ahead|add\s+it|connect\s+it|"
                        r"set\s+it\s+up|continue|proceed|token\s+saved|saved|done|retry|try\s+again|"
                        r"please\s+do|finish(\s+it)?|complete\s+(it|the\s+setup))\b", re.I)
_SETUP_VERBS = re.compile(
    r"\b(configur\w*|set\s*up|setup|connect\w*|install\w*|add|remove|delete|enabl\w*|disabl\w*|"
    r"integrat\w*|regist\w*|link|hook\s*up|sign\s*in|log\s*in|verify|fix|switch|change|"
    r"update|status|working|ready|test)\b", re.I)
# Agent mode needs an explicit setup verb ("check my GitHub PR status" is not setup).
_AGENT_INTENT = re.compile(r"\b(configur\w*|set\s*up|setup|connect\w*|install\w*|add|enabl\w*|"
                           r"integrat\w*|regist\w*|link|hook\s*up)\b", re.I)
_STATUS_Q = re.compile(r"\b(configured|connected|working|status|ready|set\s*up)\b", re.I)
_REMOVE = re.compile(r"\b(remove|delete|disconnect|uninstall|drop)\b", re.I)
_WRITE = re.compile(r"\b(read[\s/-]*(and[\s-]*)?write|write\s+access|full\s+access|"
                    r"allow\s+(changes|writes)|create\s+(issues|prs?|pull\s+requests))\b", re.I)
_READ_ONLY = re.compile(r"\bread[\s-]*only\b|\breadonly\b", re.I)
_PROVIDER = re.compile(r"\b(model|provider|api\s*key|openai|anthropic|claude|gemini|ollama|"
                       r"openrouter|groq|deepseek|mistral|lm\s*studio|azure|bedrock|vertex)\b", re.I)
_GOOGLE = re.compile(r"\b(google|gmail|calendar|drive|workspace|gws)\b", re.I)
_MAIL = re.compile(r"\b(e-?mail|imap|smtp|outlook|yahoo|icloud|zoho|fastmail|app\s+password)\b", re.I)
_MESSAGING = re.compile(r"\b(telegram|whatsapp|discord|slack|signal)\b", re.I)
_MCP_GENERIC = re.compile(r"\b(mcp|server)\b", re.I)

# A chat's active setup goal, so "add it" or "[setup] saved X" continues it.
_GOAL_TTL = 30 * 60
_GOALS: dict[str, tuple[str, float]] = {}
_CONNECT_WAIT = 8.0


@dataclass
class PlannerOutcome:
    branch: str
    note: str = ""                       # Setup mode: the fact + how to reply
    tools: Optional[set] = None          # None = don't narrow
    fact: str = ""                       # what is true / what the planner did (Agent mode gets only this)
    fence: str = ""                      # secure-field card to show above the reply
    after: str = ""                      # a card / quick replies to show after the reply
    actions: list = field(default_factory=list)
    trace: list = field(default_factory=list)


# ── registry helpers (the tree drives the same tools the model would) ────────

def _json_tool(registry, name: str, args: dict):
    if registry.get(name) is None:
        return None
    res = registry.execute(name, args)
    if not getattr(res, "ok", False):
        return None
    try:
        return json.loads(res.content or "null")
    except (TypeError, ValueError):
        return None


def _presets(bb) -> list:
    if "presets" not in bb:
        bb["presets"] = _json_tool(bb["registry"], "setup_catalog", {"kind": "mcp"}) or []
    return bb["presets"]


def _servers(registry) -> list:
    st = _json_tool(registry, "setup_status", {"check_google": False}) or {}
    return st.get("mcp_servers") or []


def _grams(text: str) -> set:
    """Words of ``text`` plus every 2- and 3-word join, so "context 7" also
    reads as "context7" and "sequential thinking" as "sequentialthinking"."""
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    out = set(words)
    for n in (2, 3):
        out |= {"".join(words[i:i + n]) for i in range(len(words) - n + 1)}
    return out


def match_preset(text: str, presets: list) -> Optional[dict]:
    """The catalogue preset ``text`` names ("github", "context 7", "time
    zones"…). A Docker variant needs the word "docker"; otherwise the hosted
    one wins."""
    low = (text or "").lower()
    if not low.strip():
        return None
    grams = _grams(low)
    hits = []
    for p in presets:
        pid = str(p.get("id") or "").lower()
        if "docker" in pid and "docker" not in grams:
            continue
        words = [w for w in re.split(r"[^a-z0-9]+", pid) if w and w != "docker"]
        if not words:
            continue
        if all(w in grams for w in words) or "".join(words) in grams:
            hits.append(p)
    if not hits:
        return None
    hits.sort(key=lambda p: ("docker" in str(p.get("id"))) != ("docker" in grams))
    return hits[0]


def _missing_secret(preset: dict) -> Optional[dict]:
    import os
    for sec in preset.get("secrets") or []:
        env = sec.get("env")
        if env and sec.get("required", True) and not sec.get("set") and not os.environ.get(env):
            return sec
    return None


def _server_for(preset: dict, servers: list) -> Optional[dict]:
    pid = str(preset.get("id") or "").lower()
    for s in servers:
        if str(s.get("name") or "").lower() == pid:
            return s
    return None


def _run(bb, name: str, args: dict, *, destructive: bool = False):
    """Run one tool as the planner, with the turn's events and approval gate."""
    emit = bb["emit"]
    sid = bb["session_id"]
    if destructive:
        approval = bb.get("approval")
        if approval is not None and not approval(name, args):
            emit("tool_started", {"session_id": sid, "tool": name, "args": args})
            emit("tool_finished", {"session_id": sid, "tool": name, "ok": False, "summary": "declined"})
            bb["declined"] = name
            return None
    emit("tool_started", {"session_id": sid, "tool": name, "args": args})
    res = bb["registry"].execute(name, args)
    emit("tool_finished", {"session_id": sid, "tool": name, "ok": bool(res.ok),
                           "summary": (res.as_message_content() or "")[:200]})
    bb["actions"].append(name)
    return res


# ── conditions ──────────────────────────────────────────────────────────────

def _resolve_goal(bb) -> bool:
    """Which preset this turn is about: named now, named by a saved secret,
    or carried over from the chat for a follow-up."""
    text = bb["text"]
    presets = _presets(bb)
    goal = match_preset(text, presets)
    if goal is None:
        m = _SAVED.search(text)
        if m:
            env = m.group(1).upper()
            owners = [p for p in presets if any(s.get("env") == env for s in p.get("secrets") or [])]
            owners.sort(key=lambda p: "docker" in str(p.get("id")))
            goal = owners[0] if owners else None
    follow_up = bool(_FOLLOW_UP.search(text) or _SAVED.search(text)
                     or (_STATUS_Q.search(text) and re.search(r"\b(it|this|that|now)\b", text, re.I)))
    if goal is None and follow_up:
        remembered = _GOALS.get(bb["session_id"])
        if remembered and time.time() - remembered[1] < _GOAL_TTL:
            goal = next((p for p in presets if p.get("id") == remembered[0]), None)
        if goal is None:
            for earlier in list(bb.get("earlier") or [])[-3:][::-1]:
                goal = match_preset(earlier, presets)
                if goal:
                    break
    if goal is None:
        return False
    # A preset name alone isn't a setup request: "my GitHub PR", "how much
    # memory do I need?". Agent mode needs a setup verb; Setup mode a verb or
    # the words MCP/server.
    if not (_AGENT_INTENT.search(text) or follow_up or _REMOVE.search(text)
            or (bb["mode"] == "setup" and _MCP_GENERIC.search(text))):
        return False
    bb["goal"] = goal
    _GOALS[bb["session_id"]] = (goal["id"], time.time())
    return True


def _wants_removal(bb) -> bool:
    return bool(_REMOVE.search(bb["text"]))


def _secret_missing(bb) -> bool:
    bb["secret"] = _missing_secret(bb["goal"])
    return bb["secret"] is not None


def _not_configured(bb) -> bool:
    bb["server"] = _server_for(bb["goal"], _servers(bb["registry"]))
    return bb["server"] is None


def _params_ready(bb) -> bool:
    missing = [q.get("label") or q.get("key") for q in bb["goal"].get("params") or []
               if q.get("required")]
    bb["missing_params"] = missing
    return not missing


# ── actions ─────────────────────────────────────────────────────────────────

def _open_secure_field(bb):
    goal, sec = bb["goal"], bb["secret"]
    card = {"name": sec["env"], "label": sec.get("label") or sec["env"],
            "why": f"Connects {goal.get('title') or goal.get('id')}. " + (sec.get("help") or ""),
            "url": sec.get("url") or ""}
    res = _run(bb, "request_secret", card)
    fence = ((getattr(res, "data", None) or {}).get("inline") or "").strip() if res and res.ok else ""
    if not fence:
        return FAILURE
    bb["fence"] = fence
    fact = (f"{goal.get('title')} needs {sec['env']}, which isn't saved yet. The app has ALREADY "
            "shown the secure key field above your reply; once it's saved, the app adds the server "
            "automatically.")
    bb["out"] = PlannerOutcome(
        branch="mcp.needs_secret", tools=NO_TOOLS, fact=fact,
        note=fact + " In one or two short sentences, tell the user to paste it there (and what kind "
                    "of token, if useful). Do not ask them to paste it in the chat and do not say you "
                    "will request it later.")
    return SUCCESS


def _add_server(bb):
    goal = bb["goal"]
    params: dict = {}
    if any(q.get("key") == "read_only" for q in goal.get("params") or []) or goal.get("id", "").startswith("github"):
        params["read_only"] = not (_WRITE.search(bb["text"]) and not _READ_ONLY.search(bb["text"]))
    args = {"preset": goal["id"], **({"params": params} if params else {})}
    res = _run(bb, "mcp_add_server", args, destructive=True)
    if res is None:
        fact = f"The user declined adding the {goal.get('title')} server."
        bb["out"] = PlannerOutcome(branch="mcp.declined", tools=NO_TOOLS, fact=fact,
                                   note=fact + " Acknowledge in one line; they can ask again any time.")
        return SUCCESS
    if not res.ok:
        fact = f"Adding the {goal.get('title')} server failed: {res.error}."
        bb["out"] = PlannerOutcome(branch="mcp.add_failed", tools=MCP_TOOLS, fact=fact,
                                   note=fact + " Explain it plainly and fix what you can (search the "
                                               "web for the error if it's unfamiliar).")
        return SUCCESS
    _forget_recent_add(bb["session_id"])
    deadline = time.time() + _CONNECT_WAIT
    server = None
    while time.time() < deadline:
        server = _server_for(goal, _servers(bb["registry"]))
        if server and str(server.get("state") or "").lower() not in ("", "connecting", "starting", "pending"):
            break
        time.sleep(0.4)
    bb["server"] = server
    bb["out"] = _status_outcome(goal, server, just_added=True,
                                read_only=params.get("read_only"))
    return SUCCESS


def _status_outcome(goal: dict, server: Optional[dict], *, just_added: bool = False,
                    read_only=None) -> PlannerOutcome:
    title = goal.get("title") or goal.get("id")
    state = str((server or {}).get("state") or "unknown").lower()
    tools = (server or {}).get("tools") or 0
    access = "" if read_only is None else (" (read-only)" if read_only else " (read and write)")
    done = "The app just added" if just_added else "Already configured:"
    optional = [x.get("env") for x in goal.get("secrets") or []
                if x.get("env") and not x.get("required", True) and not x.get("set")]
    if state == "connected":
        fact = f"{done} the {title} MCP server{access}. Status: connected with {tools} tools."
        if optional:
            fact += (f" It works without a key; an optional {', '.join(optional)} only raises its "
                     "limits. Mention that once; don't ask for it.")
        return PlannerOutcome(branch="mcp.connected", tools=NO_TOOLS if just_added else MCP_TOOLS,
                              fact=fact, note=fact + " Report this in one or two lines (what it can "
                                                     "now do). Don't add anything else.")
    if state in ("failed", "error"):
        err = (server or {}).get("error") or "no reason given"
        fact = f"{done} the {title} MCP server{access}, but it failed to connect: {err}."
        return PlannerOutcome(
            branch="mcp.failed", tools=MCP_TOOLS, fact=fact,
            note=fact + " Diagnose it: an HTTP 401 means a bad token (call request_secret again for a "
                        "fresh field); a missing runtime means install it; otherwise search the web "
                        "for the error.")
    fact = f"{done} the {title} MCP server{access}; it is still connecting (state: {state})."
    return PlannerOutcome(branch="mcp.connecting", tools=MCP_TOOLS, fact=fact,
                          note=fact + " Call mcp_list_servers once to check, then report the result "
                                      "in one line.")


def _report_status(bb):
    bb["out"] = _status_outcome(bb["goal"], bb.get("server"))


def _need_params(bb):
    goal = bb["goal"]
    bb["out"] = PlannerOutcome(
        branch="mcp.needs_params", tools=MCP_TOOLS,
        fact=f"{goal.get('title')} needs: {', '.join(bb['missing_params'])}.",
        note=f"{goal.get('title')} needs: {', '.join(bb['missing_params'])}. If the message gives "
             f"them, call mcp_add_server with preset \"{goal['id']}\" and those params now; otherwise "
             "ask for them in one short question.")


def _removal(bb):
    goal = bb["goal"]
    bb["out"] = PlannerOutcome(
        branch="mcp.remove", tools={"mcp_remove_server", "mcp_list_servers"},
        fact=f"The user wants to remove the {goal.get('title')} server (name \"{goal['id']}\").",
        note=f"The user wants to remove the {goal.get('title')} server (name \"{goal['id']}\"). "
             "Call mcp_remove_server for it, then confirm in one line.")


def _topic(branch: str, tools: set, note: str) -> Callable[[dict], None]:
    def act(bb):
        bb["out"] = PlannerOutcome(branch=branch, tools=tools, note=note)
    return act


_STOP_WORDS = re.compile(
    r"\b(i|want|would|like|to|please|can|you|me|my|for|the|a|an|and|add|set\s*up|setup|"
    r"configure|connect|install|enable|integrate|mcp|server|servers|tool|tools|it|now)\b", re.I)


def _service_name(text: str) -> str:
    """"Configure DeepWiki Mcp server for me" → "deepwiki"."""
    return re.sub(r"\s+", " ", _STOP_WORDS.sub(" ", re.sub(r"[^\w\s.-]", " ", text or ""))).strip(" .-_")[:60]


def _plan_other_mcp(bb):
    """A server outside the catalogue: look it up in the official MCP Registry
    (one HTTP call, hints only) and hand the model a short, fixed procedure."""
    name = _service_name(bb["text"])
    hints = ""
    if name:
        try:
            from namma_agent.core.setup_tools import registry_search
            rows = (REGISTRY_SEARCH or registry_search)(name, 5)
        except Exception:  # noqa: BLE001 — offline / registry down: just skip the hints
            rows = []
        lines = []
        for r in rows[:3]:
            srv = r.get("server") or {}
            target = srv.get("url") or " ".join(srv.get("command") or [])
            needs = r.get("needs_headers") or r.get("needs_env") or []
            lines.append(f"- {r.get('name')}: {target}" + (f" (needs {', '.join(needs)})" if needs else "")
                         + (f" [{r.get('repository')}]" if r.get("repository") else ""))
        if lines:
            hints = (" MCP Registry matches for \"" + name + "\" (fuzzy; forks and paid wrappers "
                     "appear, so only use one published by the service itself):\n" + "\n".join(lines))
    procedure = (
        "Steps: (1) Find the OFFICIAL server: the registry hints below if one is clearly the "
        "service's own, otherwise web_search \"<service> MCP server\" and read its docs page. "
        "Prefer a remote https endpoint (no install). (2) If it needs a key, call request_secret "
        "with a NAME like SERVICE_API_KEY and reference it as ${NAME} in headers or env; if it "
        "needs none, don't ask for one. (3) Call mcp_add_server with name + url (remote) or "
        "name + command list (local). If it returns an error, fix the named field and retry once. "
        "(4) The app checks the connection after your reply; don't claim it's connected yourself.")
    bb["out"] = PlannerOutcome(
        branch="mcp.other", tools=MCP_TOOLS,
        fact=f"\"{name or 'that server'}\" isn't in the built-in catalogue.",
        note=f"\"{name or 'That server'}\" isn't in the built-in catalogue. " + procedure + hints)


# Test hook: replaces the live MCP Registry lookup (tests/conftest.py).
REGISTRY_SEARCH = None


def _forget_recent_add(session_id: str) -> None:
    try:
        from namma_agent.core.setup_tools import _RECENT_ADDS
        _RECENT_ADDS.pop(session_id or "", None)
    except Exception:  # noqa: BLE001
        pass


def verify_added(registry, session_id: str, wait: float = _CONNECT_WAIT) -> str:
    """After the model's reply: for every MCP server the MODEL added this turn,
    wait briefly and read its real status, so the user sees whether it
    connected (the claim check from docs/DECISION_LAYER.md). Returns a short
    markdown line, or "" when nothing was added."""
    try:
        from namma_agent.core.setup_tools import _RECENT_ADDS
        names = _RECENT_ADDS.pop(session_id or "", [])
    except Exception:  # noqa: BLE001
        return ""
    if not names:
        return ""
    deadline = time.time() + wait
    states: dict = {}
    while True:
        servers = {str(s.get("name") or "").lower(): s for s in _servers(registry)}
        states = {n: servers.get(n.lower()) for n in names}
        pending = [n for n, sv in states.items()
                   if not sv or str(sv.get("state") or "").lower() in ("", "connecting", "starting", "pending")]
        if not pending or time.time() >= deadline:
            break
        time.sleep(0.4)
    parts = []
    for n, sv in states.items():
        st = str((sv or {}).get("state") or "not found").lower()
        if st == "connected":
            parts.append(f"**{n}**: connected, {(sv or {}).get('tools') or 0} tools")
        elif st in ("failed", "error"):
            parts.append(f"**{n}**: failed to connect ({(sv or {}).get('error') or 'no reason given'}). "
                         "Ask me to fix it.")
        else:
            parts.append(f"**{n}**: still {st}; check Settings → MCP in a moment")
    return "Checked by the app — " + "; ".join(parts) + "."


def _is_setup_mode(bb) -> bool:
    return bb["mode"] == "setup"


def _match(rx) -> Callable[[dict], bool]:
    return lambda bb: bool(rx.search(bb["text"]))


def _topic_match(rx) -> Callable[[dict], bool]:
    """A topic noun plus a setup verb ("connect my Gmail", not "write an email")."""
    return lambda bb: bool(rx.search(bb["text"]) and _SETUP_VERBS.search(bb["text"]))


def _off_topic(bb) -> bool:
    return not _SETUP_WORDS.search(bb["text"]) and not _GOALS.get(bb["session_id"])


def build_tree() -> Selector:
    mcp = Sequence(
        "mcp_preset",
        Condition("names_a_preset", _resolve_goal),
        Selector(
            "mcp_state",
            Sequence("remove", Condition("wants_removal", _wants_removal), Action("plan_removal", _removal)),
            Sequence("needs_secret", Condition("secret_missing", _secret_missing),
                     Action("open_secure_field", _open_secure_field)),
            Sequence("add", Condition("not_configured", _not_configured),
                     Selector("add_or_ask",
                              Sequence("ready", Condition("params_ready", _params_ready),
                                       Action("add_server", _add_server)),
                              Action("ask_params", _need_params))),
            Action("report_status", _report_status),
        ),
    )
    setup_only = Sequence(
        "setup_mode_only",
        Condition("setup_mode", _is_setup_mode),
        Selector(
            "topic",
            Sequence("capabilities", Condition("asks_capabilities", _match(_CAPS)),
                     Action("plan_capabilities", _topic(
                         "capabilities", NO_TOOLS,
                         "The user asks what you can do. Answer ONLY about setup mode: what it can "
                         "configure (AI providers and models, MCP servers from the WHAT YOU CAN SET UP "
                         "list or any other MCP server found online, Google Workspace, email accounts, "
                         "messaging) and, in one line, what is set up now (CURRENT SETUP). End by "
                         "offering the most useful next step. Never list general assistant abilities "
                         "(writing, research, coding): those belong to Agent mode."))),
            Sequence("off_topic", Condition("outside_setup", _off_topic),
                     Action("plan_off_topic", _topic(
                         "off_topic", NO_TOOLS,
                         "This message isn't about configuring the app. If it's a greeting or thanks, "
                         "reply in one friendly line. If it's a task (writing, research, coding, "
                         "questions), say in one or two sentences that Setup mode only configures the "
                         "app and that Agent mode (Imperator) handles that, and offer something to set "
                         "up. Do not do the task."))),
            Sequence("provider", Condition("about_models", _topic_match(_PROVIDER)),
                     Action("plan_provider", _topic(
                         "provider", PROVIDER_TOOLS,
                         "Topic: AI providers and models. Use setup_status/setup_catalog, save_provider, "
                         "save_model and verify_provider; keys only through request_secret. Verify "
                         "before saying it works."))),
            Sequence("google", Condition("about_google", _topic_match(_GOOGLE)),
                     Action("plan_google", _topic(
                         "google", GOOGLE_TOOLS,
                         "Topic: Google Workspace (gws CLI). Start with integration_status id \"google\" "
                         "and do the next step it names."))),
            Sequence("mail", Condition("about_mail", _topic_match(_MAIL)),
                     Action("plan_mail", _topic(
                         "mail", MAIL_TOOLS,
                         "Topic: an IMAP/SMTP email account. Use the mail presets, mail_add_account, the "
                         "app password through request_secret, then mail_test_account."))),
            Sequence("messaging", Condition("about_messaging", _topic_match(_MESSAGING)),
                     Action("plan_messaging", _topic(
                         "messaging", MESSAGING_TOOLS,
                         "Topic: a messaging channel. Check integration_status; tokens through "
                         "request_secret. WhatsApp is linked in Settings → Messaging → WhatsApp (scan a "
                         "QR or use the Cloud API) — point the user there."))),
            Sequence("other_mcp", Condition("about_mcp", _topic_match(_MCP_GENERIC)),
                     Action("plan_other_mcp", _plan_other_mcp)),
        ),
    )
    return Selector("setup_planner", mcp, setup_only)


_TREE = build_tree()


def plan_turn(*, text: str, mode: str, session_id: str, registry, approval=None,
              emit: Optional[Callable[[str, dict], None]] = None,
              earlier: Optional[list] = None) -> Optional[PlannerOutcome]:
    """Tick the setup planner for one turn. Returns the outcome (note, tool
    scope, secure-field card, actions taken) or None to leave the turn to the
    model unchanged. Agent mode only gets the MCP branch."""
    mode = (mode or "agent").lower()
    if mode not in ("setup", "agent") or registry is None or registry.get("setup_catalog") is None:
        return None
    if mode == "agent" and not (_AGENT_INTENT.search(text or "") or _SAVED.search(text or "")
                                or _FOLLOW_UP.search(text or "") or _STATUS_Q.search(text or "")):
        return None
    bb = {"text": text or "", "mode": mode, "session_id": session_id or "", "registry": registry,
          "approval": approval, "emit": emit or (lambda *_a: None), "earlier": earlier or [],
          "actions": [], "fence": ""}
    tree = _TREE if mode == "setup" else _TREE.children[0]
    status = tree.tick(bb)
    out: Optional[PlannerOutcome] = bb.get("out")
    if status != SUCCESS or out is None:
        return None
    out.fence = bb.get("fence", "")
    out.actions = list(bb.get("actions") or [])
    out.trace = list(bb.get("trace") or [])
    if mode == "agent":
        # The full agent keeps its tools and the user's whole request: the
        # planner only reports what it found or did.
        out.tools = None
        out.note = ("For your information (still do everything else the user asked): "
                    + (out.fact or out.note))
    return out


def forget(session_id: str) -> None:
    _GOALS.pop(session_id or "", None)
