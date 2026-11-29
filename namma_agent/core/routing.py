"""Room routing for normal chats (Phases 12–13): notice when a plain Agent/Chat
conversation is really LEARNING or really BUILDING A PROJECT, and point the
user at the Learning Room (Magister) or Projects (Faber) with a banner.

Deterministic and cheap (no model call): a weighted signal score over the
current message plus the last few user turns, so the decision reads the
*behaviour* of the conversation — a run of "why / how does / explain step by
step" questions is learning; repeated "build / implement / my repo / fix this
bug" with code is project work — not one keyword. Each banner shows at most
once per chat per room (dismissals live in the client).
"""
from __future__ import annotations

import re
from typing import Optional

_LEARN = [
    (re.compile(r"\b(teach me|help me (understand|learn)|i want to learn|learn(ing)? (about|how)|"
                r"explain( it| this| that)?( to me)? (like|step by step|in detail|from scratch)|eli5|"
                r"i don'?t (understand|get) (how|why|what)|walk me through)\b", re.I), 3),
    (re.compile(r"\b(what is|what are|how does|how do|why does|why do|why is|difference between|"
                r"concept of|intuition (for|behind))\b", re.I), 1),
    (re.compile(r"\b(quiz me|test my understanding|practice (problems|questions)|exercises|"
                r"study (plan|guide)|exam|course|curriculum|beginner|fundamentals|basics of)\b", re.I), 2),
]
_PROJECT = [
    (re.compile(r"\b(build|create|make|scaffold|bootstrap|set up|code) (me )?(a|an|my|the)?\s*"
                r"(?:[\w-]+\s+){0,3}?(app|website|web ?app|api|backend|frontend|cli|bot|game|"
                r"extension|service|project|dashboard|library|plugin)\b", re.I), 3),
    (re.compile(r"\b(my (repo|repository|codebase|project|code)|this (repo|codebase)|refactor|"
                r"implement (the|a|this)|add (a )?feature|fix (the|this|a) bug|pull request|"
                r"unit tests?|failing tests?|stack ?trace|traceback|compile error|npm|pip install|"
                r"package\.json|pyproject|dockerfile)\b", re.I), 2),
    (re.compile(r"```|\b(def |class |function |const |import |#include|public static)\b", re.I), 1),
]
_TOPIC = re.compile(r"(?:teach me|learn(?:ing)? (?:about|how)?|understand|explain|what (?:is|are)|"
                    r"how (?:does|do)|basics of|fundamentals of|intuition (?:for|behind))\s+"
                    r"(?:to\s+|the\s+|a\s+|an\s+)?([A-Za-z0-9][\w\s+#.\-/]{2,60}?)(?:[?.!,]|$| works| work)",
                    re.I)
_PROJ_NAME = re.compile(r"(?:build|create|make|scaffold)\s+(?:me\s+)?(?:a|an|my|the)?\s*"
                        r"([\w\s\-]{3,40}?(?:app|website|api|bot|game|cli|dashboard|service|extension))",
                        re.I)


def _score(rules, text: str) -> int:
    return sum(w for rx, w in rules if rx.search(text or ""))


def classify(text: str, recent: Optional[list[str]] = None) -> Optional[dict]:
    """``{target: "learning"|"projects", label, score}`` or None.

    The current message counts double; up to three earlier user messages add
    their own score, so sustained behaviour tips the balance."""
    recent = [r for r in (recent or []) if r][-3:]
    learn = 2 * _score(_LEARN, text) + sum(_score(_LEARN, r) for r in recent)
    proj = 2 * _score(_PROJECT, text) + sum(_score(_PROJECT, r) for r in recent)
    if max(learn, proj) < 5:
        return None
    if learn >= proj:
        m = _TOPIC.search(text or "") or next((_TOPIC.search(r) for r in reversed(recent)
                                               if _TOPIC.search(r)), None)
        label = (m.group(1).strip() if m else "").strip(" .")
        label = re.sub(r"^(how|what|why|the|a|an)\s+", "", label, flags=re.I)
        return {"target": "learning", "label": label[:60], "score": learn}
    m = _PROJ_NAME.search(text or "")
    return {"target": "projects", "label": (m.group(1).strip() if m else "")[:60], "score": proj}


_SHOWN: dict[str, set] = {}


def suggest_once(session_id: str, text: str, recent: Optional[list[str]] = None) -> Optional[dict]:
    """``classify`` but at most once per chat per target."""
    hit = classify(text, recent)
    if not hit:
        return None
    seen = _SHOWN.setdefault(session_id or "", set())
    if hit["target"] in seen:
        return None
    seen.add(hit["target"])
    return hit
