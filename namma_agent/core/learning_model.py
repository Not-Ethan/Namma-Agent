"""The learner model behind the Learning Room (Phase 12): pure functions, no I/O.

What a strong human tutor tracks in their head, made explicit and testable:

* **Mastery per objective** — Bayesian Knowledge Tracing (Corbett & Anderson,
  1995). Each lesson objective holds P(known); every graded answer updates it
  with the classic four-parameter model (prior, learn, slip, guess). Mastered at
  ≥ 0.95, the conventional BKT threshold.
* **Spaced review** — a Leitner box per concept (intervals 1, 2, 4, 8, 16, 32
  days). A right answer moves the card up a box; a wrong one sends it back to
  box 1. Due cards become warm-up questions (retrieval practice).
* **Grading** — objective question types (single / multiple choice, true/false,
  numeric, ordering, fill-in) are graded here, deterministically, so the model
  never marks its own homework. Descriptive answers are graded by the teacher
  model against a rubric the question carried.
* **Calibration** — the learner rates confidence (low / medium / high) on every
  answer; confident-and-wrong is the strongest misconception signal there is.
* **Suggestions** — the next best step from mastery, due reviews, misconceptions
  and pace (``next_steps``).
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

# ── question types ───────────────────────────────────────────────────────────

#: Every question type the Learning Room can pose. ``objective`` types are graded
#: by :func:`grade`; the rest by the teacher against the question's rubric.
QUESTION_TYPES = {
    "single": {"label": "Choose one", "objective": True},
    "multi": {"label": "Choose all that apply", "objective": True},
    "true_false": {"label": "True or false", "objective": True},
    "numeric": {"label": "Number", "objective": True},
    "fill_blank": {"label": "Fill in the blank", "objective": True},
    "ordering": {"label": "Put in order", "objective": True},
    "short": {"label": "Short answer", "objective": False},
    "descriptive": {"label": "Explain in your words", "objective": False},
    "code": {"label": "Write code", "objective": False},
}
CONFIDENCE = ("low", "medium", "high")


def normalize_question(spec: dict, *, graded: bool = True) -> tuple[Optional[dict], str]:
    """Validate a question the teacher wants to ask. Returns ``(question, error)``.

    The returned question is what the card renders and what grading reads:
    ``{qtype, prompt, options?, answer?, tolerance?, rubric?, objective?,
    visual?, hint?, explanation?}``. Visual questions are any type with a
    ``visual`` (an image url from render_diagram / fetch_image, or Mermaid code).
    """
    q = dict(spec or {})
    qtype = str(q.get("qtype") or q.get("type") or "").strip().lower().replace("-", "_")
    aliases = {"mcq": "single", "choose_one": "single", "radio": "single",
               "choose_many": "multi", "checkbox": "multi", "multiple": "multi",
               "tf": "true_false", "boolean": "true_false", "number": "numeric",
               "blank": "fill_blank", "order": "ordering", "sequence": "ordering",
               "open": "descriptive", "explain": "descriptive", "essay": "descriptive"}
    qtype = aliases.get(qtype, qtype)
    if qtype not in QUESTION_TYPES:
        return None, (f"unknown qtype {qtype!r}; use one of: " + ", ".join(QUESTION_TYPES))
    prompt = str(q.get("prompt") or q.get("question") or "").strip()
    if not prompt:
        return None, "'prompt' is required — the question text the learner reads"
    out: dict = {"qtype": qtype, "prompt": prompt}
    for key in ("objective", "hint", "explanation", "rubric", "code"):
        if str(q.get(key) or "").strip():
            out[key] = str(q[key]).strip()
    visual = q.get("visual")
    if isinstance(visual, dict) and (visual.get("url") or visual.get("mermaid")):
        out["visual"] = {k: str(v) for k, v in visual.items()
                         if k in ("url", "mermaid", "alt", "caption") and v}
    elif isinstance(visual, str) and visual.strip():
        v = visual.strip()
        out["visual"] = {"url": v} if v.startswith(("/api/media/", "http")) else {"mermaid": v}
    options = [str(o).strip() for o in (q.get("options") or []) if str(o).strip()]

    if qtype == "true_false":
        options = ["True", "False"]
    if qtype in ("single", "multi", "true_false", "ordering"):
        if len(options) < 2:
            return None, f"a {qtype} question needs at least 2 'options'"
        if len(options) > 8:
            return None, "at most 8 options"
        out["options"] = options
    answer = q.get("answer")
    if not graded and (answer is None or answer == "" or answer == []):
        # A plain question to the user (a project's clarifying question, a path
        # choice): no answer key, nothing to grade.
        out["survey"] = True
        return out, ""
    if qtype == "single" or qtype == "true_false":
        idx = _option_index(answer, options)
        if idx is None:
            return None, "'answer' must be the 0-based index (or the text) of the right option"
        out["answer"] = idx
    elif qtype == "multi":
        raw = answer if isinstance(answer, list) else [answer]
        idxs = sorted({i for i in (_option_index(a, options) for a in raw) if i is not None})
        if not idxs:
            return None, "'answer' must list the 0-based indexes of every right option"
        out["answer"] = idxs
    elif qtype == "ordering":
        raw = answer if isinstance(answer, list) and answer else list(range(len(options)))
        idxs = [_option_index(a, options) for a in raw]
        if None in idxs or sorted(idxs) != list(range(len(options))):
            return None, "'answer' must be every option index in the right order"
        out["answer"] = idxs
    elif qtype == "numeric":
        try:
            out["answer"] = float(answer)
        except (TypeError, ValueError):
            return None, "'answer' must be a number"
        try:
            out["tolerance"] = abs(float(q.get("tolerance") or 0))
        except (TypeError, ValueError):
            out["tolerance"] = 0.0
    elif qtype == "fill_blank":
        accepted = answer if isinstance(answer, list) else [answer]
        accepted = [str(a).strip() for a in accepted if str(a or "").strip()]
        if not accepted:
            return None, "'answer' must give the accepted answer(s)"
        out["answer"] = accepted
    else:  # short / descriptive / code — teacher-graded
        if not out.get("rubric") and str(answer or "").strip():
            out["rubric"] = str(answer).strip()
        if not out.get("rubric"):
            return None, (f"a {qtype} question needs a 'rubric' (the key points a good "
                          "answer must contain) so it can be graded fairly")
    return out, ""


def _option_index(value, options: list[str]) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value < len(options) else None
    text = str(value or "").strip()
    low = text.lower()
    exact = [i for i, o in enumerate(options) if o.strip().lower() == low]
    if re.fullmatch(r"\d+", text):
        i = int(text)
        if 0 <= i < len(options) and not exact:
            return i
        if exact:            # options that are numbers themselves ("3", "4")
            return exact[0]
        return None
    if len(text) == 1 and text.isalpha():         # "B"
        i = ord(text.upper()) - ord("A")
        if 0 <= i < len(options):
            return i
    low = text.lower()
    for i, o in enumerate(options):
        if o.strip().lower() == low:
            return i
    return None


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s.-]", "", str(s or "").lower())).strip()


def public_question(q: dict, qid: str) -> dict:
    """What the card may see: never the answer key or the rubric."""
    return {"id": qid, **{k: v for k, v in q.items()
                          if k not in ("answer", "rubric", "tolerance", "explanation")}}


def grade(question: dict, response) -> dict:
    """Grade a learner response. Returns ``{graded, correct, score, expected}``;
    ``graded`` is False for teacher-graded types (the BT hands those to the model)."""
    qtype = question.get("qtype")
    if question.get("survey"):
        return {"graded": False, "correct": None, "score": None, "expected": None}
    if not QUESTION_TYPES.get(qtype, {}).get("objective"):
        return {"graded": False, "correct": None, "score": None, "expected": question.get("rubric")}
    options = question.get("options") or []
    ans = question.get("answer")
    if qtype in ("single", "true_false"):
        picked = _option_index(response if not isinstance(response, list) else
                               (response[0] if response else None), options)
        ok = picked == ans
        return {"graded": True, "correct": ok, "score": 1.0 if ok else 0.0,
                "expected": options[ans] if isinstance(ans, int) and ans < len(options) else ans}
    if qtype == "multi":
        raw = response if isinstance(response, list) else [response]
        picked = {i for i in (_option_index(r, options) for r in raw) if i is not None}
        right = set(ans or [])
        hits = len(picked & right)
        wrong = len(picked - right)
        # Partial credit: hits minus false picks, over the right set.
        score = max(0.0, (hits - wrong) / max(1, len(right)))
        return {"graded": True, "correct": picked == right, "score": round(score, 2),
                "expected": [options[i] for i in sorted(right)]}
    if qtype == "ordering":
        raw = response if isinstance(response, list) else []
        picked = [_option_index(r, options) for r in raw]
        ok = picked == list(ans or [])
        # Partial credit: positions in the right place.
        same = sum(1 for a, b in zip(picked, ans or []) if a == b)
        return {"graded": True, "correct": ok, "score": round(same / max(1, len(ans or [])), 2),
                "expected": [options[i] for i in ans or []]}
    if qtype == "numeric":
        try:
            val = float(str(response).replace(",", "").strip())
        except (TypeError, ValueError):
            return {"graded": True, "correct": False, "score": 0.0, "expected": ans}
        tol = float(question.get("tolerance") or 0)
        ok = math.isclose(val, float(ans), abs_tol=max(tol, 1e-9))
        return {"graded": True, "correct": ok, "score": 1.0 if ok else 0.0, "expected": ans}
    if qtype == "fill_blank":
        got = _norm_text(response if not isinstance(response, list) else " ".join(map(str, response)))
        ok = any(got == _norm_text(a) for a in ans or [])
        return {"graded": True, "correct": ok, "score": 1.0 if ok else 0.0,
                "expected": (ans or [""])[0]}
    return {"graded": False, "correct": None, "score": None, "expected": None}


def describe_response(question: dict, response) -> str:
    """The learner's answer in words (for the chat bubble and the model)."""
    options = question.get("options") or []
    if question.get("qtype") in ("single", "true_false", "multi", "ordering"):
        raw = response if isinstance(response, list) else [response]
        names = []
        for r in raw:
            i = _option_index(r, options)
            names.append(options[i] if i is not None else str(r))
        sep = " → " if question.get("qtype") == "ordering" else "; "
        return sep.join(names)
    return str(response if not isinstance(response, list) else " ".join(map(str, response)))


# ── Bayesian Knowledge Tracing ───────────────────────────────────────────────

BKT = {"prior": 0.25, "learn": 0.15, "slip": 0.10, "guess": 0.20}
MASTERED = 0.95


def bkt_update(p_known: Optional[float], correct: bool, *, guess: Optional[float] = None,
               params: Optional[dict] = None) -> float:
    """One BKT step: posterior given the answer, then the learning transition.
    ``guess`` overrides the guess rate (a 4-option question guesses 0.25, a
    true/false 0.5, a typed answer ~0.05)."""
    p = dict(BKT, **(params or {}))
    if guess is not None:
        p["guess"] = guess
    pk = p["prior"] if p_known is None else min(max(float(p_known), 0.0), 1.0)
    if correct:
        num = pk * (1 - p["slip"])
        den = num + (1 - pk) * p["guess"]
    else:
        num = pk * p["slip"]
        den = num + (1 - pk) * (1 - p["guess"])
    post = num / den if den else pk
    return round(post + (1 - post) * p["learn"], 4)


def guess_rate(question: dict) -> float:
    qtype = question.get("qtype")
    n = len(question.get("options") or []) or 1
    if qtype in ("single", "true_false"):
        return 1.0 / n
    if qtype == "multi":
        return 1.0 / (2 ** n - 1) if n < 8 else 0.01
    if qtype == "ordering":
        return 1.0 / math.factorial(min(n, 8))
    return 0.05                       # typed answers are rarely a lucky guess


def mastery_label(p: Optional[float]) -> str:
    if p is None:
        return "not assessed"
    if p >= MASTERED:
        return "mastered"
    if p >= 0.7:
        return "nearly there"
    if p >= 0.4:
        return "developing"
    return "needs work"


# ── spaced review (Leitner) ──────────────────────────────────────────────────

LEITNER_DAYS = (1, 2, 4, 8, 16, 32)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def review_after(box: int, correct: bool, now: Optional[datetime] = None) -> tuple[int, str]:
    """The next box and due time for a concept card after a review."""
    now = now or _now()
    box = min(max(int(box or 1), 1), len(LEITNER_DAYS))
    box = min(box + 1, len(LEITNER_DAYS)) if correct else 1
    due = now + timedelta(days=LEITNER_DAYS[box - 1])
    return box, due.isoformat()


def due_reviews(cards: Iterable[dict], now: Optional[datetime] = None) -> list[dict]:
    now = now or _now()
    out = []
    for c in cards or []:
        try:
            due = datetime.fromisoformat(str(c.get("due_at")))
        except (TypeError, ValueError):
            continue
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        if due <= now:
            out.append(c)
    return sorted(out, key=lambda c: str(c.get("due_at")))


# ── analytics + suggestions ─────────────────────────────────────────────────

def analytics(attempts: list[dict]) -> dict:
    """Accuracy overall / per type / per module, calibration, pace, hint use."""
    graded = [a for a in attempts if a.get("correct") is not None]
    def acc(rows):
        return round(sum(1 for r in rows if r.get("correct")) / len(rows), 2) if rows else None
    by_type: dict = {}
    for a in graded:
        by_type.setdefault(a.get("qtype") or "?", []).append(a)
    by_module: dict = {}
    for a in graded:
        by_module.setdefault(a.get("module_id") or "", []).append(a)
    calib: dict = {}
    for level in CONFIDENCE:
        rows = [a for a in graded if a.get("confidence") == level]
        if rows:
            calib[level] = {"n": len(rows), "accuracy": acc(rows)}
    overconfident = [a for a in graded if a.get("confidence") == "high" and not a.get("correct")]
    times = [int(a["elapsed_ms"]) for a in attempts if a.get("elapsed_ms")]
    return {
        "answered": len(attempts),
        "graded": len(graded),
        "accuracy": acc(graded),
        "by_type": {k: {"n": len(v), "accuracy": acc(v)} for k, v in by_type.items()},
        "by_module": {k: {"n": len(v), "accuracy": acc(v)} for k, v in by_module.items()},
        "calibration": calib,
        "overconfident": len(overconfident),
        "median_seconds": (round(sorted(times)[len(times) // 2] / 1000, 1) if times else None),
        "hints_used": sum(1 for a in attempts if a.get("hinted")),
    }


def next_steps(*, objectives: list[dict], due: list[dict], misconceptions: list[dict],
               stats: dict, module_title: str = "", phase: str = "") -> list[dict]:
    """Ranked suggestions for the learner (and the teacher): ``[{kind, text}]``."""
    out: list[dict] = []
    if due:
        names = ", ".join(c.get("concept", "") for c in due[:3])
        out.append({"kind": "review", "text": f"Quick review due: {names}."})
    open_mis = [m for m in misconceptions if not m.get("resolved")]
    if open_mis:
        out.append({"kind": "misconception",
                    "text": f"Clear up a misconception: {open_mis[0].get('text', '')}."})
    weak = sorted((o for o in objectives if (o.get("p_known") or 0) < 0.7),
                  key=lambda o: o.get("p_known") or 0)
    if weak:
        out.append({"kind": "practice",
                    "text": f"Practise \"{weak[0].get('text', '')}\" "
                            f"({mastery_label(weak[0].get('p_known'))})."})
    if stats.get("overconfident", 0) >= 2:
        out.append({"kind": "calibration",
                    "text": "Several confident answers were wrong — slow down and explain "
                            "each step before answering."})
    by_type = stats.get("by_type") or {}
    hard = [t for t, v in by_type.items() if v.get("n", 0) >= 2 and (v.get("accuracy") or 0) < 0.5]
    if hard:
        label = QUESTION_TYPES.get(hard[0], {}).get("label", hard[0])
        out.append({"kind": "format", "text": f"\"{label}\" questions are your weakest format "
                                              "— try a few more of those."})
    if objectives and all((o.get("p_known") or 0) >= MASTERED for o in objectives):
        out.append({"kind": "advance",
                    "text": f"You've mastered every objective of {module_title or 'this module'} "
                            "— ready for the confidence check and the next module."})
    elif not objectives and phase in ("", "warmup", "teach"):
        out.append({"kind": "start", "text": "Start the lesson — the first objective is waiting."})
    return out
