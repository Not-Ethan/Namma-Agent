"""The Learning Room planner: a behaviour tree in front of the teacher model
(Phase 12) — the same hybrid as core/setup_tree.py.

Why: a tutor that is "just a model" drifts. Evidence from AI-tutor trials
(Google LearnLM's framework; the 2025 classroom RCTs) is consistent: guardrailed,
Socratic tutors help, while answer-dumping tutors hurt unassisted learning. So
the parts of teaching that are mechanical are done by the app, deterministically:

* **Grading.** An answer from a question card (``[answer q=…] {json}``) is graded
  here for objective types (``learning_model.grade``) and written to the learner
  model (attempt row, BKT mastery, Leitner review card) BEFORE the model sees
  the turn. The model is told the verdict; it never grades its own question.
* **Lesson state.** Each module runs warm-up → teach → check → feedback /
  remediate → gate → done. The phase, the objectives and their mastery, the open
  question and counters live in ``learning_lessons`` and steer every turn.
* **Guardrails.** One open question at a time; never reveal an answer before an
  attempt; check after at most two teaching turns; a visual for every objective;
  off-topic requests redirected; the module only completes through the
  mastery + confidence gate.

The model still writes every reply, picks the examples and draws the visuals.
The tree only decides the step and hands over a short planner note and the
tools that step needs. Path chats (Paedagogus) get their own small tree.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Optional

from namma_agent.core import learning_model as lm
from namma_agent.core.behavior_tree import SUCCESS, Action, Condition, Selector, Sequence
from namma_agent.core.setup_tree import PlannerOutcome

# Any card id: real ones are q + hex, but a stale card from a failed reply may
# carry anything, and it must still be recognised as an answer.
ANSWER_RE = re.compile(r"^\s*\[answer q=(q[\w-]{2,60})\]\s*(.*)$", re.S | re.I)
_YES = re.compile(r"^\s*(yes|yep|yeah|yup|sure|i am|i'm (confident|ready|good)|confident|ready|"
                  r"definitely|absolutely|i think so|ok(ay)?|let'?s (go|move on))\b", re.I)
_NO = re.compile(r"^\s*(no|nope|not (yet|really|sure)|kind of|sort of|i'?m not|unsure|"
                 r"maybe|a bit|confused)\b", re.I)
_OFF_TOPIC = re.compile(
    r"\b(send (an? )?(e-?mail|message|whatsapp|text)|remind me|set (a|an) (reminder|alarm|timer)|"
    r"book (a|an)|order (a|an|me)|play (music|a song|youtube)|open (the )?(app|browser|spotify)|"
    r"weather|stock price|my calendar|schedule a meeting|commit (my|the) code|"
    r"fix (my|the) (bug|repo|project)|deploy)\b", re.I)
_DOUBT = re.compile(r"\?\s*$|^\s*(why|how|what|wait|but|can you explain|i don'?t (get|understand))\b", re.I)
_HELP = re.compile(r"\b(hint|stuck|help me|i don'?t know|no idea|give up|show me the answer|"
                   r"just tell me)\b", re.I)

# Path chat signals
_RESHAPE = re.compile(r"\b(add|remove|drop|delete|split|merge|reorder|move|rename|shorter|longer|"
                      r"skip|insert|swap|change (the )?(path|module|order)|more modules|fewer modules)\b", re.I)
_PREF = re.compile(r"\b(from now on|always|never|i prefer|i'?d prefer|prefer|use (more )?\w+ examples|"
                   r"be more|be less|teach me (with|using)|explain (with|using)|research every)\b", re.I)
_PACE = re.compile(r"\b(minutes?|hours?) (a|per|each) day\b|\b(per|a) week\b|\bschedule\b|"
                   r"\bremind(er)?s?\b|\bdeadline\b|\bby (next|the end)\b|\bpace\b", re.I)
_PROGRESS = re.compile(r"\b(how am i doing|progress|my (score|mastery|stats)|weak(est)?|strong(est)?|"
                       r"what('?s| is) next|where am i|report|analytics|review due)\b", re.I)
_DEPTH = re.compile(r"\b(curious|solid|deep(er)?|expert|depth|harder|easier|simpler|more advanced)\b", re.I)
_LESSON_ASK = re.compile(r"^\s*(teach me|explain|start (the )?(lesson|module)|let'?s (learn|start))\b", re.I)

VISUAL_TOOLS = {"render_diagram", "fetch_image", "render_simulation"}

#: Quick replies under the confidence-gate question (owner: "I had to type yes").
GATE_REPLIES = '\n```replies\n["Yes, I\'m confident", "Not yet — let\'s review"]\n```'
TEACH_TOOLS = set()        # None = the agent's full room toolset (filled lazily)

#: Human labels for the activity timeline.
LABELS = {
    "lesson.graded": "graded the answer",
    "lesson.stale_answer": "an answer to an old card",
    "lesson.reshow": "showed the question again",
    "doubt.answer": "a doubt about the module",
    "doubt.off_topic": "outside the module",
    "lesson.to_grade": "an answer for you to grade",
    "lesson.open_question": "a question is still open",
    "lesson.help": "the learner asked for help",
    "lesson.off_topic": "outside the lesson",
    "lesson.start": "starting the module",
    "lesson.gate": "every objective mastered — confidence check",
    "lesson.complete": "learner is confident — completing the module",
    "lesson.not_yet": "learner isn't confident yet",
    "lesson.check_due": "time for a check",
    "lesson.visual_due": "an objective still needs a visual",
    "lesson.teach": "teaching",
    "lesson.done_review": "module already complete — review only",
    "path.build": "designing the path",
    "path.reshape": "reshaping the path",
    "path.preference": "a standing teaching preference",
    "path.pace": "study pace",
    "path.depth": "topic depth",
    "path.progress": "progress report",
    "path.lesson_redirect": "lessons happen in module chats",
    "path.answer": "the learner answered",
    "path.default": "path desk",
}


def parse_answer(text: str) -> Optional[dict]:
    """``[answer q=ID] {json}`` → {qid, response, confidence, elapsed_ms, hinted}."""
    m = ANSWER_RE.match(text or "")
    if not m:
        return None
    raw = m.group(2).strip()
    payload: dict = {}
    if raw.startswith("{"):
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {"response": raw}
    else:
        payload = {"response": raw}
    conf = str(payload.get("confidence") or "").lower()
    return {"qid": m.group(1), "response": payload.get("response"),
            "confidence": conf if conf in lm.CONFIDENCE else "",
            "elapsed_ms": int(payload.get("elapsed_ms") or 0),
            "hinted": bool(payload.get("hinted"))}


# ── Magister: the module lesson ─────────────────────────────────────────────

def _out(bb, branch: str, note: str, tools: Optional[set] = None, fact: str = "") -> str:
    bb["out"] = PlannerOutcome(branch=branch, note=note, tools=tools, fact=fact or note)
    return SUCCESS


def _is_answer(bb) -> bool:
    bb["answer"] = parse_answer(bb["text"])
    return bb["answer"] is not None


def _grade_answer(bb):
    ans, db, lesson = bb["answer"], bb["db"], bb["lesson"]
    topic, module = bb["topic"], bb["module"]
    row = db.get_question(ans["qid"])
    open_q = db.get_question(lesson.get("open_question") or "") if lesson.get("open_question") else None
    if not row or row.get("session_id") not in (bb["session_id"], None):
        where = (f" The open question is still \"{open_q['spec'].get('prompt', '')[:160]}\" — "
                 "invite them to answer it in its card." if open_q and open_q.get("status") == "open"
                 else " Pick the lesson up where it was.")
        return _out(bb, "lesson.stale_answer",
                    "That answer came from an old card that no longer exists (an earlier reply did not "
                    "finish). In ONE short sentence say so, without blaming them." + where
                    + " No new question, no diagram.", tools=set())
    q = row["spec"]
    said = lm.describe_response(q, ans["response"])
    verdict = lm.grade(q, ans["response"])
    if row.get("status") != "open":
        return _out(bb, "lesson.stale_answer",
                    f"The learner re-sent an answer (\"{said}\") to a question that was already "
                    "answered. In one short sentence say it's already counted, then continue the lesson "
                    "from where it was.", tools=set())
    hinted = ans["hinted"] or lesson.get("hinted_question") == ans["qid"]
    attempt_id = db.add_attempt(
        topic_id=topic["id"], module_id=(module or {}).get("id", ""), question_id=ans["qid"],
        qtype=q["qtype"], objective=q.get("objective", ""), response=ans["response"],
        correct=verdict["correct"] if verdict["graded"] else None, score=verdict["score"],
        confidence=ans["confidence"], elapsed_ms=ans["elapsed_ms"], hinted=hinted)
    db.set_question_status(ans["qid"], "answered")
    conf = f" (confidence: {ans['confidence']})" if ans["confidence"] else ""
    head = f"The learner answered the question \"{q['prompt'][:200]}\" with: \"{said}\"{conf}."
    if not verdict["graded"]:
        lesson["phase"] = "check"
        bb["save"] = True
        nxt = _next_objective(lesson, exclude=q.get("objective", ""), assume_right=True)
        return _out(bb, "lesson.to_grade", head + (
            f" This is a {lm.QUESTION_TYPES[q['qtype']]['label'].lower()} answer for YOU to grade "
            f"against the rubric: \"{q.get('rubric', '')}\". FIRST call grade_answer (correct, score "
            "0–1, one-line feedback, a misconception if it showed one). Then, in the SAME turn: "
            "if it was right — one or two sentences of specific praise, then " + _advance_step(nxt)
            + " If it was wrong or partial — name the exact gap, re-teach THAT piece from a fresh "
            "angle with a new visual, then end with ask_question: a DIFFERENT question on the same idea."),
            tools=None)
    apply = getattr(bb["registry"], "learning_apply_result", None)
    if callable(apply):
        apply(topic, module, lesson, q.get("objective", ""), bool(verdict["correct"]),
              lm.guess_rate(q))
    if hinted:
        lesson["hinted_question"] = None
    bb["save"] = True
    bb["emit"]("question_graded", {"session_id": bb["session_id"], "question_id": ans["qid"],
                                   "correct": verdict["correct"], "score": verdict["score"],
                                   "expected": verdict["expected"],
                                   "explanation": q.get("explanation", "")})
    _ = attempt_id
    gate = lesson.get("phase") == "gate"
    if verdict["correct"]:
        tail = (" It is CORRECT (graded by the app). In one or two sentences praise specifically "
                "(what reasoning was right) and say why it's right"
                + (f" ({q['explanation']})" if q.get("explanation") else "") + ".")
        if ans["confidence"] == "low":
            tail += " They felt unsure even though they were right — tell them their reasoning holds."
        if not gate:
            tail += " Then, in this SAME turn, " + _advance_step(
                _next_objective(lesson, exclude=q.get("objective", "")), just=q.get("objective", ""))
    else:
        tail = (f" It is NOT correct (graded by the app; expected: {verdict['expected']}). Do not just "
                "state the right answer: work out from their pick which wrong idea led there, name it, "
                "show why it fails with a visual, then the right model. End the turn with "
                "ask_question: a DIFFERENT question on the same idea.")
        if ans["confidence"] == "high":
            tail += (" They were CONFIDENT and wrong — a misconception: record it with "
                     "note_misconception and address it head-on.")
    if gate:
        tail += (" Every objective of this module is now mastered: after the feedback, ask the "
                 "confidence gate in one line — \"Before we move on, do you feel confident about "
                 "this module?\" — and stop: no new question card, no diagram (the app shows "
                 "Yes / Not yet buttons under your message).")
        lesson["gate_asked"] = True
        bb["save"] = True
        bb["after"] = GATE_REPLIES
    return _out(bb, "lesson.graded", head + tail)


def _next_objective(lesson: dict, exclude: str = "", assume_right: bool = False) -> Optional[dict]:
    """The next objective to teach: the first (in order) not yet mastered, skipping
    the one just checked when it's now solid (or, before the teacher has graded a
    written answer, when that answer turns out right: ``assume_right``)."""
    objs = lesson.get("objectives") or []
    unmastered = lambda o: (o.get("p_known") or 0) < lm.MASTERED  # noqa: E731
    idx = next((i for i, o in enumerate(objs) if o.get("id") == exclude), None)
    if idx is None:
        return next((o for o in objs if unmastered(o)), None)
    here = objs[idx]
    # One right answer is enough to move on (warm-ups and later checks revisit
    # it); below 0.6 it may have been a lucky guess on a choice — stay on it.
    if not assume_right and (here.get("p_known") or 0) < 0.6:
        return here
    # Keep moving forward through the module; wrap round to anything left behind.
    for o in [*objs[idx + 1:], *objs[:idx]]:
        if unmastered(o):
            return o
    return None


def _advance_step(nxt: Optional[dict], just: str = "") -> str:
    """The teach → visual → check micro-cycle for the next objective."""
    if nxt is None:
        return ("review the module's ideas briefly with a fresh visual and end with ask_question: "
                "a harder, varied check across them.")
    if nxt.get("id") == just or int(nxt.get("attempts") or 0) > 0:
        # Already taught: practise it — never re-explain or redraw it (owner's
        # third live lesson: the tree wrapped round and re-taught every objective).
        return (f"PRACTISE objective {nxt['id']} \"{nxt['text']}\" — it was ALREADY TAUGHT, so do "
                "NOT re-explain it and do NOT draw it again. With at most one short lead-in sentence, "
                "call ask_question with a harder APPLICATION question: new numbers, a new scenario, or "
                "a prediction, in a DIFFERENT format from the last one.")
    return (f"TEACH THE NEXT IDEA — objective {nxt['id']} \"{nxt['text']}\": explain it in small "
            "steps with the running example (a ```mermaid diagram in your text only if structure "
            "or flow is the point and it shows something new), then END the turn with ask_question "
            f"on it (objective \"{nxt['id']}\") — an application question whose answer is not "
            "written in your explanation. Do not just preview what comes next — teach it now.")


def _module_done(bb) -> bool:
    return (bb.get("module") or {}).get("status") == "done"


def _done_review(bb):
    return _out(bb, "lesson.done_review",
                "This module is already complete. Answer brief review questions about its ideas "
                "only; for anything new, point the learner to the next module on the path.",
                tools={"ask_question", "recall_facts", "learner_snapshot"})


def _open_question(bb) -> bool:
    qid = bb["lesson"].get("open_question")
    if not qid:
        return False
    row = bb["db"].get_question(qid)
    if not row or row.get("status") != "open":
        bb["lesson"]["open_question"] = None
        bb["save"] = True
        return False
    bb["open_q"] = row
    return True


def _wants_help(bb) -> bool:
    return bool(_HELP.search(bb["text"]))


def _help_on_open(bb):
    q = bb["open_q"]["spec"]
    hint = f" The question carries this hint you may adapt: \"{q['hint']}\"." if q.get("hint") else ""
    return _out(bb, "lesson.help",
                f"The learner is stuck on the open question \"{q['prompt'][:200]}\". Do NOT reveal the "
                "answer. Call give_hint and give ONE small hint or a simpler sub-question (scaffold), "
                f"then invite them to answer in the card again.{hint}",
                tools={"give_hint"})


_RESHOW = re.compile(r"\b(ask|show|repeat|give)\b.{0,30}\b(again|question|card)\b|"
                     r"\bwhat('?s| is| was) the question\b|\b(where|which) (is )?the (question|card)\b", re.I)
_META = re.compile(r"\b(what next|next|skip|continue|hint|help|explain|again|repeat|show|ask|question|"
                   r"card|stuck|don'?t know)\b", re.I)


def _reshow_card(bb):
    """"Ask the question again" — put the real card back at the end of the reply
    (same id, so answering it still grades)."""
    from namma_agent.core.learning_room_tools import question_fence
    row = bb["open_q"]
    bb["after"] = question_fence(lm.public_question(row["spec"], row["id"]))
    return _out(bb, "lesson.reshow",
                "The learner asked to see the open question again. The app shows its card again at "
                "the end of your message: say so in ONE short line. Don't restate the question or "
                "answer it.", tools=set())


def _as_typed_answer(bb) -> bool:
    """A short, plain reply to the open question is its answer (not a doubt or a
    request) — graded exactly like a card answer."""
    text = (bb["text"] or "").strip()
    if not text or len(text) > 600 or _DOUBT.search(text) or _META.search(text):
        return False
    row = bb["open_q"]
    q = row["spec"]
    response: object = text
    if q.get("qtype") in ("multi", "ordering"):
        response = [p.strip() for p in re.split(r"[,;]|\band\b|→|->", text) if p.strip()]
    bb["answer"] = {"qid": row["id"], "response": response, "confidence": "",
                    "elapsed_ms": 0, "hinted": False}
    return True


def _typed_instead(bb):
    q = bb["open_q"]["spec"]
    graded = lm.QUESTION_TYPES[q["qtype"]]["objective"]
    if _RESHOW.search(bb["text"]):
        return _reshow_card(bb)
    if _as_typed_answer(bb):
        # Typed instead of using the card: grade it the same way (the owner typed
        # "7100 surplus" and nothing could grade it).
        return _grade_answer(bb)
    if _DOUBT.search(bb["text"]):
        return _out(bb, "lesson.open_question",
                    f"There is an open question card (\"{q['prompt'][:160]}\"). The learner raised a "
                    "doubt instead of answering — welcome it: answer the doubt well (it shows their "
                    "exact gap) WITHOUT giving away the card's answer, then invite them back to the card.",
                    tools={"fetch_image", "render_simulation", "give_hint",
                           "web_search", "web_extract"})
    how = ("If the message answers it in words, say you've read it, and ask them to submit it in the "
           "card so it's graded." if graded else
           "If the message answers it in words, treat it as their answer: grade it with grade_answer "
           f"against the rubric \"{q.get('rubric', '')}\", then give feedback.")
    return _out(bb, "lesson.open_question",
                f"There is an open question card (\"{q['prompt'][:160]}\"). {how} Don't ask a new question "
                "until it's answered.", tools={"grade_answer", "give_hint"})


def _off_topic(bb) -> bool:
    return bool(_OFF_TOPIC.search(bb["text"]))


def _redirect(bb):
    return _out(bb, "lesson.off_topic",
                "This request is outside the lesson. In one or two warm sentences say the Learning Room "
                "only teaches — Agent mode (Imperator) handles tasks and Projects (Faber) handles code "
                "work — then bring them back to where the lesson was.", tools=set())


def _no_objectives(bb) -> bool:
    return not bb["lesson"].get("objectives")


def _start_module(bb):
    plan = bb["topic"].get("plan") or []
    module = bb["module"] or {}
    idx = next((i for i, m in enumerate(plan) if m.get("id") == module.get("id")), 0)
    due = lm.due_reviews(bb["db"].list_reviews(bb["topic"]["id"]))
    lines = [f"Starting module {idx + 1}: \"{module.get('title', '')}\"."]
    if idx > 0 or due:
        concepts = ", ".join(c["concept"] for c in due[:3]) or plan[idx - 1]["title"]
        lines.append(f"Open with a 30-second warm-up: ONE retrieval question via ask_question on "
                     f"{concepts} (spaced review). Keep it short.")
    else:
        lines.append("Open with a short hook: why this topic matters to THIS learner (their goal), "
                     "then a picture of the big idea.")
    lines.append("In this same turn call set_lesson_objectives with 3–6 concrete, checkable "
                 "objectives for this module (what they'll be able to DO), then teach the FIRST one "
                 "(small steps, the running example; a ```mermaid diagram in your text only where "
                 "structure or flow is the point) and END the "
                 "turn with ask_question on it, tagged objective \"o1\". Every teaching turn follows "
                 "this cycle: teach one idea -> visual -> check.")
    if idx > 0 and bb["lesson"].get("phase") == "warmup":
        lines.append("If you ask the warm-up question, end the turn there and teach after the answer.")
    return _out(bb, "lesson.start", " ".join(lines))


def _at_gate(bb) -> bool:
    return bb["lesson"].get("phase") == "gate"


def _said_yes(bb) -> bool:
    return bool(bb["lesson"].get("gate_asked") and _YES.search(bb["text"]))


def _said_no(bb) -> bool:
    return bool(bb["lesson"].get("gate_asked") and _NO.search(bb["text"]))


def _complete(bb):
    return _out(bb, "lesson.complete",
                "The learner mastered every objective and says they're confident. Call "
                "mark_module_complete NOW with a recap (concepts, the running example, how they did), "
                "offer make_flashcards or make_cheatsheet for the module, congratulate them and name the "
                "next module. Do not start teaching it here.",
                tools={"mark_module_complete", "make_flashcards", "make_cheatsheet",
                       "record_understanding", "remember_learning_note", "schedule_review"})


def _not_yet(bb):
    bb["lesson"]["phase"] = "remediate"
    bb["lesson"]["gate_asked"] = False
    bb["save"] = True
    return _out(bb, "lesson.not_yet",
                "The learner isn't confident yet. Ask which idea feels shaky (or use ask_question with "
                "the objectives as options, multi-select), re-teach it from a new angle with a fresh "
                "visual, and check it again.")


def _ask_gate(bb):
    bb["lesson"]["gate_asked"] = True
    bb["save"] = True
    objs = ", ".join(o["text"] for o in bb["lesson"].get("objectives") or [])
    bb["after"] = GATE_REPLIES
    return _out(bb, "lesson.gate",
                f"Every objective is mastered ({objs}). Ask ONLY the confidence question, in one "
                "line: \"Before we move on — do you feel confident about this module?\" No new "
                "question card, no diagram; the app shows Yes / Not yet buttons under it.",
                tools={"record_understanding"})


def _check_due(bb) -> bool:
    return int(bb["lesson"].get("since_check") or 0) >= 1 and bool(bb["lesson"].get("objectives"))


def _ask_check(bb):
    nxt = _next_objective(bb["lesson"])
    tgt = f" on {nxt['id']} \"{nxt['text']}\" (tag it with objective \"{nxt['id']}\")" if nxt else ""
    doubt = (" First answer the learner's message well (it maps their gap)." if _DOUBT.search(bb["text"])
             else " First respond to the learner's message in a sentence or two.")
    return _out(bb, "lesson.check_due",
                "Your last teaching turn ended without a check, so no learning was measured." + doubt
                + f" Then END this turn with ask_question{tgt} — vary the type (a visual question, "
                "ordering, or explain-in-your-words beat another multiple choice). If they said they're "
                "ready to go on, teach the next idea with a visual first, then ask about it.")


def _teach(bb):
    lesson = bb["lesson"]
    objs = lesson.get("objectives") or []
    focus = _next_objective(lesson) if objs else None
    phase = lesson.get("phase") or "teach"
    parts = [f"Lesson phase: {phase}."]
    if focus:
        parts.append(f"Focus objective: {focus['id']} \"{focus['text']}\" "
                     f"({lm.mastery_label(focus.get('p_known'))}).")
    if phase == "remediate":
        parts.append("The last answer was wrong: re-teach that idea from a different angle (new "
                     "example, new visual) before moving on.")
    if _DOUBT.search(bb["text"]):
        parts.append("The learner asked a doubt: answer it well — it maps their gap — then return "
                     "to the thread.")
    parts.append("One idea per step: teach it with the running example and a visual, then END the "
                 "turn with ask_question on it" + (f" (objective \"{focus['id']}\")" if focus else "")
                 + " — never end a teaching turn without a check.")
    return _out(bb, "lesson.teach", " ".join(parts))


def build_lesson_tree() -> Selector:
    return Selector(
        "lesson",
        Sequence("answer", Condition("is_answer", _is_answer), Action("grade", _grade_answer)),
        Sequence("done_module", Condition("module_done", _module_done), Action("review_only", _done_review)),
        Sequence("off_topic", Condition("off_topic", _off_topic), Action("redirect", _redirect)),
        Sequence("open_question", Condition("question_open", _open_question),
                 Selector("open_q", Sequence("help", Condition("wants_help", _wants_help),
                                             Action("hint", _help_on_open)),
                          Action("typed_instead", _typed_instead))),
        Sequence("start", Condition("no_objectives", _no_objectives), Action("start_module", _start_module)),
        Sequence("gate", Condition("at_gate", _at_gate),
                 Selector("gate_reply",
                          Sequence("yes", Condition("said_yes", _said_yes), Action("complete", _complete)),
                          Sequence("no", Condition("said_no", _said_no), Action("not_yet", _not_yet)),
                          Action("ask_gate", _ask_gate))),
        Sequence("check", Condition("check_due", _check_due), Action("ask_check", _ask_check)),
        Action("teach", _teach),
    )


# ── Paedagogus: the path chat ───────────────────────────────────────────────

PATH_BUILD_TOOLS = {"set_learning_plan", "web_search", "web_extract", "read_document", "path_overview"}


def _no_plan(bb) -> bool:
    return not (bb["topic"].get("plan") or [])


def _match(rx) -> Callable[[dict], bool]:
    return lambda bb: bool(rx.search(bb["text"]))


def _progress_facts(bb) -> str:
    snap_fn = getattr(bb["registry"], "learning_snapshot", None)
    if not callable(snap_fn):
        return ""
    try:
        snap = snap_fn(bb["topic"])
    except Exception:  # noqa: BLE001
        return ""
    s = snap["stats"]
    mods = "; ".join(f"{m['title']} ({m['status']}"
                     + ("" if m["mastery"] is None else f", {m['mastery']:.0%}") + ")"
                     for m in snap["modules"])
    acc = "—" if s["accuracy"] is None else f"{s['accuracy']:.0%}"
    due = ", ".join(c["concept"] for c in snap["reviews_due"][:4]) or "none"
    mis = "; ".join(m["text"] for m in snap["misconceptions"] if not m["resolved"]) or "none"
    return (f"Live progress (from the learner model): modules: {mods}. {s['answered']} answers, "
            f"accuracy {acc}. Reviews due: {due}. Open misconceptions: {mis}.")


def build_path_tree() -> Selector:
    def t(branch, note, tools=None, with_facts=False):
        def act(bb):
            facts = (" " + _progress_facts(bb)) if with_facts else ""
            return _out(bb, branch, note + facts, tools)
        return act

    path_edit = {"edit_module", "set_learning_plan", "path_overview", "web_search", "web_extract"}
    return Selector(
        "path",
        Sequence("answer", Condition("is_answer", _is_answer),
                 Action("path_answer", lambda bb: _out(bb, "path.answer",
                        "The learner answered your question card: " + json.dumps(bb["answer"]["response"])
                        + ". Act on their choice with your path tools now."))),
        Sequence("build", Condition("no_plan", _no_plan),
                 Action("plan_build", t("path.build",
                        "No learning path exists yet. Design it now: 5–9 focused modules at the target "
                        "depth, each a title and a one-line summary, ordered so each builds on the last; "
                        "call set_learning_plan, then reply in one short sentence. Use web_search only "
                        "if the topic is unfamiliar.", PATH_BUILD_TOOLS))),
        Sequence("lesson_redirect", Condition("asks_lesson", _match(_LESSON_ASK)),
                 Action("redirect", t("path.lesson_redirect",
                        "The learner wants a lesson. Lessons happen in the module chats with Magister: "
                        "name the current module and tell them to open it from the path (Continue "
                        "learning). Answer a quick high-level doubt if there is one.", set(),
                        with_facts=True))),
        Sequence("reshape", Condition("reshape", _match(_RESHAPE)),
                 Action("plan_reshape", t("path.reshape",
                        "The learner wants to reshape the path. One change → edit_module; several → "
                        "set_learning_plan with the FULL list (keep ids and statuses). Never remove a "
                        "completed module. Confirm the new order in one line.", path_edit))),
        Sequence("preference", Condition("preference", _match(_PREF)),
                 Action("plan_pref", t("path.preference",
                        "A standing teaching preference: save it with set_teaching_preference as a crisp "
                        "imperative (Magister applies it in every module), or remove one with "
                        "remove_teaching_preference. Confirm in one sentence.",
                        {"set_teaching_preference", "remove_teaching_preference", "path_overview"}))),
        Sequence("pace", Condition("pace", _match(_PACE)),
                 Action("plan_pace", t("path.pace",
                        "Study pace: save it with set_study_pace (minutes_per_day, days_per_week, "
                        "reminders, goal_date). If there's a goal date, say whether the path fits it.",
                        {"set_study_pace", "path_overview"}, with_facts=True))),
        Sequence("depth", Condition("depth", _match(_DEPTH)),
                 Action("plan_depth", t("path.depth",
                        "Depth change: set_topic_depth, then offer to adjust the modules to match "
                        "(edit_module / set_learning_plan).", {"set_topic_depth", *path_edit}))),
        Sequence("progress", Condition("progress", _match(_PROGRESS)),
                 Action("plan_progress", t("path.progress",
                        "Report progress honestly and briefly from the live facts below; end with the "
                        "single best next step (suggest_next_step shows it as chips).",
                        {"suggest_next_step", "learner_snapshot"}, with_facts=True))),
        Action("default", t("path.default",
               "Path desk: answer questions about the path, reshape it, or tune preferences/pace with "
               "your tools. Keep it short.", None, with_facts=True)),
    )


_LESSON = build_lesson_tree()
_PATH = build_path_tree()


def plan_turn(*, agent_id: str, text: str, session_id: str, db, registry,
              emit: Optional[Callable[[str, dict], None]] = None) -> Optional[PlannerOutcome]:
    """Tick the Learning Room planner for one turn (Magister or Paedagogus)."""
    try:
        topic = db.get_topic_by_session(session_id)
    except Exception:  # noqa: BLE001
        topic = None
    if not topic:
        return None
    module = next((m for m in topic.get("plan") or [] if m.get("session_id") == session_id), None)
    if agent_id == "magister" and module is None:
        return None
    mkey = (module or {}).get("id") or "_path"
    lesson = db.get_lesson(topic["id"], mkey)
    if agent_id == "magister":
        # Snapshot before this turn changes anything, so a regenerate / edit can
        # rewind the lesson with the chat (memory_rooms.rewind_learning).
        db.snapshot_lesson(topic["id"], mkey, json.loads(json.dumps(lesson)))
    bb = {"text": text or "", "session_id": session_id, "db": db, "registry": registry,
          "topic": topic, "module": module, "lesson": lesson, "emit": emit or (lambda *_a: None),
          "save": False}
    tree = _LESSON if agent_id == "magister" else _PATH
    status = tree.tick(bb)
    out: Optional[PlannerOutcome] = bb.get("out")
    if agent_id == "magister":
        lesson["turns"] = int(lesson.get("turns") or 0) + 1
        if not bb.get("answer"):
            lesson["since_check"] = int(lesson.get("since_check") or 0) + 1
        bb["save"] = True
    if bb.get("save"):
        db.save_lesson(topic["id"], mkey, lesson)
    if status != SUCCESS or out is None:
        return None
    out.trace = list(bb.get("trace") or [])
    out.after = bb.get("after", "")
    if out.branch == "lesson.graded" or out.branch == "lesson.to_grade":
        out.actions = ["grade"]
    if agent_id == "magister" and out.branch in TEACHING_BRANCHES and "confidence gate" not in out.note:
        out.note += " " + format_hint(db, topic["id"], (module or {}).get("id", ""), lesson)
    (emit or (lambda *_a: None))("lesson_state", {
        "topic_id": topic["id"], "module_id": (module or {}).get("id"), "session_id": session_id,
        "phase": lesson.get("phase"), "objectives": lesson.get("objectives") or [],
        "branch": out.branch})
    return out


# ── Interpres: the doubt desk ─────────────────────────────────────────────

_TRIVIAL = re.compile(r"^\s*(hi|hello|hey|thanks?|thank you|ok(ay)?|cool|got it|great)\b[\s!.]*$", re.I)


def plan_doubt(*, text: str, session_id: str, db, emit=None) -> Optional[PlannerOutcome]:
    """One tick for a doubt-desk turn: record the doubt for the lesson, and hand
    Interpres the module's scope and what the lesson is on right now."""
    topic, module = db.doubt_scope(session_id)
    if not topic or not module:
        return None
    lesson = db.get_lesson(topic["id"], module["id"])
    if _OFF_TOPIC.search(text or ""):
        return PlannerOutcome(branch="doubt.off_topic", tools=set(),
                              note="Not about the module: in one line say the doubt desk only "
                                   "answers questions about this module, and Agent mode handles tasks.")
    if not _TRIVIAL.search(text or ""):
        db.add_doubt(topic["id"], module["id"], text)
        (emit or (lambda *_a: None))("learning_insights", {"topic_id": topic["id"]})
    focus = _next_objective(lesson) if lesson.get("objectives") else None
    parts = [f"Doubt about module \"{module.get('title', '')}\"."]
    if focus:
        parts.append(f"The lesson is currently on objective {focus['id']} \"{focus['text']}\".")
    oq = lesson.get("open_question")
    if oq:
        row = db.get_question(oq)
        if row and row.get("status") == "open":
            parts.append(f"A lesson question is open in the main chat (\"{row['spec'].get('prompt', '')[:140]}\") "
                         "— do NOT answer it for them; a hint at most.")
    parts.append("Answer the doubt directly and briefly with an example; no quiz.")
    return PlannerOutcome(branch="doubt.answer", note=" ".join(parts))


_CARD_RE = re.compile(r"```(question|replies)[ \t]*\n(.*?)```", re.S | re.I)
_IMG_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")


def _lesson_line(turn: dict, questions: dict) -> str:
    """One lesson message as Interpres should read it: Magister's teaching with
    its diagrams kept (Mermaid code is the picture), images as their captions,
    question cards as "[asked: …]" and the learner's card answers in words."""
    role, body = turn.get("role"), turn.get("content") or ""
    if role == "user":
        ans = parse_answer(body)
        if ans:
            q = (questions.get(ans["qid"]) or {}).get("spec") or {}
            said = lm.describe_response(q, ans["response"]) if q else str(ans["response"])
            return f"LEARNER answered \"{(q.get('prompt') or 'a question')[:140]}\": {said}"
        return f"LEARNER: {body.strip()[:500]}"

    def card(m):
        if m.group(1).lower() == "replies":
            return ""
        try:
            spec = json.loads(m.group(2))
        except ValueError:
            return "[asked a question]"
        return f"[asked ({spec.get('qtype', '?')}): {str(spec.get('prompt', ''))[:200]}]"

    body = _IMG_RE.sub(lambda m: f"[picture: {m.group(1)}]", _CARD_RE.sub(card, body))
    return f"MAGISTER: {body.strip()}"


def lesson_transcript(db, module_session_id: str, budget: int = 7000) -> list[str]:
    """The lesson so far, newest kept first within ``budget`` characters, in order."""
    turns = [t for t in db.recent_turns(module_session_id, limit=24)
             if t.get("role") in ("user", "assistant")]
    questions: dict = {}
    for t in turns:
        ans = parse_answer(t.get("content") or "") if t.get("role") == "user" else None
        if ans and ans["qid"] not in questions:
            questions[ans["qid"]] = db.get_question(ans["qid"]) or {}
    out, used = [], 0
    for t in reversed(turns):
        line = _lesson_line(t, questions)
        if used + len(line) > budget:
            if not out:                       # always keep the latest message, trimmed
                out.append(line[-budget:])
            break
        out.append(line)
        used += len(line)
    return list(reversed(out))


def doubt_block(db, session_id: str) -> str:
    """System context for Interpres (owner: "the doubt chat should have the context
    of what Magister is teaching"). Rebuilt on every doubt turn, so it is current
    even mid-lesson: the lesson's own context (module scope, learner model, topic
    memory with the running example, preferences), the lesson state (phase,
    objectives with mastery, what's being taught now, the open question), and the
    lesson transcript itself — Magister's explanations with their diagrams and the
    learner's answers."""
    topic, module = db.doubt_scope(session_id)
    if not topic or not module:
        return ""
    from namma_agent.core.learning import learning_block
    lines = [f"DOUBT DESK for module \"{module.get('title', '')}\" of \"{topic['title']}\". Magister "
             "is teaching this module in the main chat; everything below is that lesson, so your "
             "answers match exactly what was taught (same running example, same terms, same "
             "diagrams). You are not running the lesson."]
    msid = module.get("session_id")
    if not msid:
        lines.append("The lesson hasn't started yet — answer from the module summary.")
        if (module.get("summary") or "").strip():
            lines.append(f"Module summary: {module['summary'].strip()}")
        return "\n".join(lines)
    lines.append(learning_block(db, topic, msid, contract=False))
    lesson = db.get_lesson(topic["id"], module["id"])
    state = [f"LESSON STATE — phase: {lesson.get('phase') or 'not started'}."]
    objs = lesson.get("objectives") or []
    if objs:
        state.append("Objectives (mastery so far):")
        state.extend(f"  {o['id']}. {o['text']} — {lm.mastery_label(o.get('p_known'))}" for o in objs)
        focus = _next_objective(lesson)
        if focus:
            state.append(f"Being taught now: {focus['id']} \"{focus['text']}\".")
    oq = lesson.get("open_question")
    row = db.get_question(oq) if oq else None
    if row and row.get("status") == "open":
        state.append(f"OPEN lesson question (do not answer it for them): \"{row['spec'].get('prompt', '')[:200]}\"")
    lines.append("\n".join(state))
    transcript = lesson_transcript(db, msid)
    if transcript:
        lines.append("THE LESSON SO FAR (oldest first; MAGISTER = the teacher, LEARNER = this learner):")
        lines.extend(transcript)
    return "\n\n".join(lines)


#: Branches where Magister teaches and ends with a check.
TEACHING_BRANCHES = {"lesson.start", "lesson.teach", "lesson.visual_due", "lesson.check_due",
                     "lesson.graded", "lesson.to_grade", "lesson.not_yet"}

#: The format rotation for checks: varied retrieval beats repeated multiple choice.
FORMAT_ROTATION = ("short", "single", "ordering", "multi", "numeric", "true_false",
                   "descriptive", "fill_blank")


def format_hint(db, topic_id: str, module_id: str, lesson: dict) -> str:
    """The behaviour tree picks the next check's FORMAT and the next artifact kind,
    so the lesson varies on purpose instead of repeating whatever the model likes:
    a type not used in the last three checks, every third check a visual question
    on the diagram just drawn, and an interactive simulation once a module has
    leaned on several static pictures."""
    try:
        recent = [a.get("qtype") for a in db.list_attempts(topic_id, limit=40)
                  if a.get("module_id") == module_id][-3:]
    except Exception:  # noqa: BLE001
        recent = []
    qtype = next((t for t in FORMAT_ROTATION if t not in recent), FORMAT_ROTATION[0])
    label = lm.QUESTION_TYPES[qtype]["label"].lower()
    parts = [f"Next check format: qtype \"{qtype}\" ({label})"]
    checks = int(lesson.get("checks") or 0)
    if checks and (checks + 1) % 3 == 0:
        parts.append("make it a VISUAL question with its OWN figure in `visual.mermaid` — a new "
                     "case, or a diagram with one part replaced by \"?\" to work out; never the "
                     "diagram already shown above")
    hint = "; ".join(parts) + "."
    if int(lesson.get("visuals") or 0) >= 3 and not int(lesson.get("sims") or 0):
        hint += (" This module has had several static diagrams and no hands-on demo: if the idea "
                 "involves numbers that change (weights, rates, sizes, steps), build a small "
                 "render_simulation with labelled sliders instead of another diagram, and tell them "
                 "what to try. Otherwise no new picture this turn unless it shows something new.")
    return hint


def after_turn(db, session_id: str, tools_used: list[str], content: str = "") -> None:
    """Bookkeeping after the model's turn: visuals drawn, checks asked."""
    try:
        topic = db.get_topic_by_session(session_id)
    except Exception:  # noqa: BLE001
        return
    if not topic:
        return
    module = next((m for m in topic.get("plan") or [] if m.get("session_id") == session_id), None)
    if not module:
        return
    lesson = db.get_lesson(topic["id"], module["id"])
    drew = sum(1 for t in tools_used if t in VISUAL_TOOLS)
    # Diagrams drawn inline (```mermaid / ```chart) count too.
    drew += len(re.findall(r"```(?:mermaid|chart|visual)\b", content or "", re.I))
    if drew:
        lesson["visuals"] = int(lesson.get("visuals") or 0) + drew
    if "render_simulation" in tools_used:
        lesson["sims"] = int(lesson.get("sims") or 0) + 1
    if "ask_question" in tools_used:
        lesson["since_check"] = 0
    if "mark_module_complete" in tools_used:
        lesson["phase"] = "done"
    db.save_lesson(topic["id"], module["id"], lesson)
