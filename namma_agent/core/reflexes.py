"""Reflexes — the deterministic decision layer around the model.

Game NPCs feel smart because most of their behaviour isn't "thought": cheap,
deterministic rules (behaviour trees, utility scores, state machines) fire on
clear signals in microseconds and only the open-ended part is left to a
planner. This module is that layer for the agent loop (see
docs/DECISION_LAYER.md for the research and the roadmap).

A reflex is a small, pure decision with three properties:

1. **Clear trigger** — it fires on an unambiguous signal in the turn's state
   (the user named a service whose token isn't stored; the plan's last step is
   still marked running when the turn ends), never on a guess about intent.
2. **Cheap** — no model call, no I/O beyond what the decision needs; it adds
   nothing measurable to a turn.
3. **Safe to be wrong in one direction only** — when it misfires the cost is
   a secure field the user ignores or a checkbox ticked, never a destructive
   action or a leaked secret.

Each reflex returns a decision; the agent loop applies it and records it as a
``reflex`` step in the activity timeline, so the user can see when the layer,
not the model, made the call.
"""
from __future__ import annotations

import re
from typing import Callable, Iterable, Optional

# "I want to set up / connect / configure X" — or the user is talking about
# the credential itself. Without one of these words a mention of a service
# ("what is the GitHub MCP?") never opens a secure field.
_SETUP_INTENT = re.compile(
    r"\b(configur\w*|config|set\s*up|setup|connect\w*|add|install\w*|enabl\w*|integrat\w*|"
    r"regist\w*|link|hook\s*up|use|token|api[\s_-]*key|key|credential\w*|secret|pat|password)\b",
    re.IGNORECASE)
# Words that mean "the credential" — they let a follow-up turn ("I can give
# you the token") inherit the service named a few turns earlier.
_SECRET_WORDS = re.compile(
    r"\b(token|api[\s_-]*key|key|credential\w*|secret|pat|password|access\s+code)\b", re.IGNORECASE)

# How many earlier user turns a credential follow-up may look back through.
_LOOKBACK = 4


def secure_field_card(user_input: str,
                      finder: Optional[Callable[[str], Optional[dict]]],
                      earlier_user_turns: Iterable[str] = ()) -> Optional[dict]:
    """The secure-field reflex.

    Fires when the user is setting up a known service (an MCP preset) whose
    required secret isn't stored, and returns the ``request_secret`` arguments
    for it. Two triggers:

    - this message names the service with setup intent ("configure the GitHub
      MCP server");
    - this message talks about the credential ("I can give you the token") and
      one of the last few user turns named the service.

    ``finder(text)`` maps text to the first missing secret of the preset it
    names (``setup_tools.missing_secret_for``). Returns None when nothing fires.
    """
    if not callable(finder):
        return None
    text = (user_input or "").strip()
    if not text or not _SETUP_INTENT.search(text):
        return None
    try:
        card = finder(text)
        if card:
            return card
        if _SECRET_WORDS.search(text):
            for earlier in list(earlier_user_turns)[-_LOOKBACK:][::-1]:
                card = finder(f"{earlier}\n{text}")
                if card:
                    return card
    except Exception:  # noqa: BLE001 — a reflex never breaks a turn
        return None
    return None


def secure_field_applies(*, mode: str, trust: str, remote_channel: bool,
                         tools_used: Iterable[str]) -> bool:
    """Where the secure-field reflex may run: an owner's turn in the app (the
    card only renders in the web/desktop UI, never on Telegram & co.), in Agent
    or Setup mode, when the model didn't already open a field itself."""
    return ((mode or "agent").lower() in ("agent", "setup")
            and trust == "owner"
            and not remote_channel
            and "request_secret" not in set(tools_used or ()))


def finish_plan(todos: list, exit_reason: str) -> Optional[list]:
    """The plan-closing reflex.

    The todo tool tells the model not to spend a round trip ticking the last
    step ("your final answer shows it's finished"), so a finished turn often
    leaves that step marked in progress and the panel spinning forever (owner
    report, 2026-11-27). When a turn ends normally and the step still running
    is the ONLY unfinished one, the plan is done: tick it (and its subtasks).

    Anything else is left alone — pending steps the model never reached stay
    pending, and a stopped or cut-off turn keeps its marker (the UI shows it as
    paused once no turn is running). Returns the new list, or None when nothing
    changes.
    """
    if exit_reason != "completed" or not todos:
        return None
    unfinished = [t for t in todos if t.get("status") != "done"]
    if len(unfinished) != 1 or unfinished[0].get("status") != "in_progress":
        return None
    out = []
    for t in todos:
        if t is unfinished[0]:
            t = {**t, "status": "done"}
            if t.get("subtasks"):
                t["subtasks"] = [{**s, "status": "done"} for s in t["subtasks"]]
        out.append(t)
    return out
