"""Phase 12 — the Learning Room as a locked, hybrid agent: the learner model
(grading, BKT, Leitner, analytics, suggestions), the question tools, the
lesson / path behaviour trees, and the room lock in the agent loop."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from namma_agent.core import learning_model as lm
from namma_agent.core import learning_tree, rooms
from namma_agent.core.interactive import set_current_session, set_event_sink
from namma_agent.core.memory import Database
from namma_agent.core.providers.base import LLMResponse, Provider, ToolCall
from namma_agent.core.tools import ToolRegistry
from namma_agent.service import NammaAgentService

# ── learner model ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("spec,response,correct", [
    ({"qtype": "single", "prompt": "2+2?", "options": ["3", "4"], "answer": 1}, 1, True),
    ({"qtype": "single", "prompt": "2+2?", "options": ["3", "4"], "answer": "4"}, "B", True),
    ({"qtype": "single", "prompt": "2+2?", "options": ["3", "4"], "answer": 1}, 0, False),
    ({"qtype": "true_false", "prompt": "Sky is blue", "answer": "True"}, "True", True),
    ({"qtype": "multi", "prompt": "Primes", "options": ["2", "4", "5"], "answer": [0, 2]}, [0, 2], True),
    ({"qtype": "numeric", "prompt": "pi", "answer": 3.14, "tolerance": 0.01}, "3.141", True),
    ({"qtype": "fill_blank", "prompt": "H2_", "answer": ["O", "oxygen"]}, " Oxygen ", True),
    ({"qtype": "ordering", "prompt": "Order", "options": ["b", "a", "c"], "answer": [1, 0, 2]},
     [1, 0, 2], True),
])
def test_objective_questions_are_graded_by_the_app(spec, response, correct):
    q, err = lm.normalize_question(spec)
    assert not err, err
    assert lm.grade(q, response)["correct"] is correct


def test_multi_choice_gives_partial_credit():
    q, _ = lm.normalize_question({"qtype": "multi", "prompt": "p", "options": ["a", "b", "c"],
                                  "answer": [0, 1]})
    g = lm.grade(q, [0])
    assert g["correct"] is False and g["score"] == 0.5


def test_descriptive_needs_a_rubric_and_is_teacher_graded():
    assert lm.normalize_question({"qtype": "descriptive", "prompt": "why?"})[1]
    q, err = lm.normalize_question({"qtype": "descriptive", "prompt": "why?", "rubric": "mentions x"})
    assert not err and lm.grade(q, "because")["graded"] is False


def test_visual_questions_and_the_public_view_hides_the_key():
    q, _ = lm.normalize_question({"qtype": "single", "prompt": "Which node is the root?",
                                  "options": ["A", "B"], "answer": 0,
                                  "visual": {"mermaid": "graph TD; A-->B"},
                                  "explanation": "A has no parent"})
    pub = lm.public_question(q, "q123")
    assert pub["visual"]["mermaid"].startswith("graph") and "answer" not in pub
    assert "explanation" not in pub and pub["id"] == "q123"


def test_survey_questions_need_no_answer_key():
    q, err = lm.normalize_question({"qtype": "single", "prompt": "Which DB?",
                                    "options": ["Postgres", "SQLite"]}, graded=False)
    assert not err and q["survey"] and lm.grade(q, 0)["graded"] is False


def test_bkt_rises_with_right_answers_and_falls_with_wrong():
    p = None
    for _ in range(6):
        p = lm.bkt_update(p, True, guess=0.25)
    assert p > lm.MASTERED - 0.1
    assert lm.bkt_update(0.8, False) < 0.8


def test_leitner_promotes_and_resets():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    box, due = lm.review_after(2, True, now)
    assert box == 3 and datetime.fromisoformat(due) == now + timedelta(days=4)
    assert lm.review_after(5, False, now)[0] == 1
    cards = [{"concept": "a", "due_at": (now - timedelta(days=1)).isoformat()},
             {"concept": "b", "due_at": (now + timedelta(days=1)).isoformat()}]
    assert [c["concept"] for c in lm.due_reviews(cards, now)] == ["a"]


def test_analytics_and_next_steps():
    attempts = [{"qtype": "single", "correct": False, "confidence": "high", "module_id": "m1"},
                {"qtype": "single", "correct": False, "confidence": "high", "module_id": "m1"},
                {"qtype": "numeric", "correct": True, "confidence": "low", "module_id": "m1"}]
    s = lm.analytics(attempts)
    assert s["overconfident"] == 2 and s["by_type"]["single"]["accuracy"] == 0.0
    steps = lm.next_steps(objectives=[{"text": "loops", "p_known": 0.3}], due=[],
                          misconceptions=[{"text": "x", "resolved": False}], stats=s)
    kinds = [x["kind"] for x in steps]
    assert "misconception" in kinds and "practice" in kinds and "calibration" in kinds


# ── a topic with tools ───────────────────────────────────────────────────────


class _Silent(Provider):
    name = "silent"

    def __init__(self, replies=None):
        super().__init__(model="silent")
        self.replies = list(replies or [])
        self.seen = []

    def is_available(self):
        return True

    def generate(self, messages, tools=None, stream=False, on_token=None, on_thinking=None):
        self.seen.append({"messages": list(messages), "tools": [t["name"] for t in tools or []]})
        if self.replies:
            return self.replies.pop(0)
        return LLMResponse(content="ok", tool_calls=[], usage={})


def _svc(provider=None):
    svc = NammaAgentService(config={"persona": "core", "conversation": {}},
                            provider=provider or _Silent(), registry=ToolRegistry(),
                            db=Database(":memory:"))
    svc.auto_title = lambda _sid: None
    return svc


def _topic(svc):
    topic = svc.db.create_learning_topic("Python loops")
    svc.db.set_learning_plan(topic["id"], [{"id": "m1", "title": "For loops"},
                                           {"id": "m2", "title": "While loops"}])
    sid = svc.db.module_session(topic["id"], "m1")
    return svc.db.get_learning_topic(topic["id"]), sid


def test_rooms_resolve_from_the_session_not_the_mode():
    svc = _svc()
    topic, sid = _topic(svc)
    assert rooms.resolve(svc.db, sid, "chat") == "magister"
    assert rooms.resolve(svc.db, topic["session_id"], "agent") == "paedagogus"
    proj = svc.db.create_project("App")
    psid = svc.db.create_session_in(project_id=proj["id"])
    assert rooms.resolve(svc.db, psid, "agent") == "faber"
    assert rooms.resolve(svc.db, psid, "plan") == "mensor"
    assert rooms.resolve(svc.db, svc.db.create_session(), "agent") is None


def test_ask_question_renders_a_card_and_one_question_at_a_time():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    events = []
    set_event_sink(lambda e, p: events.append((e, p)))
    r = svc.registry.execute("ask_question", {"qtype": "single", "prompt": "What does range(3) give?",
                                              "options": ["0,1,2", "1,2,3"], "answer": 0})
    assert r.ok and r.data["inline"].startswith("```question")
    card = json.loads(r.data["inline"].split("\n", 1)[1].rsplit("```", 1)[0])
    assert "answer" not in card and card["options"] == ["0,1,2", "1,2,3"]
    again = svc.registry.execute("ask_question", {"qtype": "true_false", "prompt": "x", "answer": 0})
    assert not again.ok and "ONE question" in again.error
    lesson = svc.db.get_lesson(topic["id"], "m1")
    assert lesson["open_question"] == r.data["question_id"] and lesson["phase"] == "check"
    set_event_sink(None)


def test_the_lesson_tree_grades_a_card_answer_before_the_model():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["iterate with range()"]})
    q = svc.registry.execute("ask_question", {"qtype": "single", "prompt": "range(3)?",
                                              "options": ["0,1,2", "1,2,3"], "answer": 0,
                                              "objective": "o1"})
    qid = q.data["question_id"]
    events = []
    out = learning_tree.plan_turn(
        agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
        emit=lambda e, p: events.append((e, p)),
        text=f'[answer q={qid}] {json.dumps({"response": 1, "confidence": "high"})}')
    assert out.branch == "lesson.graded" and "NOT correct" in out.note
    assert "misconception" in out.note.lower()          # confident + wrong
    attempts = svc.db.list_attempts(topic["id"])
    assert attempts[-1]["correct"] is False and attempts[-1]["confidence"] == "high"
    lesson = svc.db.get_lesson(topic["id"], "m1")
    assert lesson["open_question"] is None and lesson["phase"] == "remediate"
    assert lesson["objectives"][0]["p_known"] is not None
    assert any(e == "question_graded" and p["correct"] is False for e, p in events)
    assert svc.db.get_review(topic["id"], "iterate with range()")["box"] == 1


def test_descriptive_answers_go_to_the_teacher_with_the_rubric():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["explain loops"]})
    q = svc.registry.execute("ask_question", {"qtype": "descriptive", "prompt": "Why loop?",
                                              "rubric": "repeats work without copying code"})
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db,
                                  registry=svc.registry,
                                  text=f'[answer q={q.data["question_id"]}] {{"response": "to repeat"}}')
    assert out.branch == "lesson.to_grade" and "grade_answer" in out.note
    g = svc.registry.execute("grade_answer", {"correct": True, "score": 0.8, "feedback": "good"})
    assert g.ok and svc.db.list_attempts(topic["id"])[-1]["correct"] is True


def test_a_new_module_starts_with_objectives_and_stuck_learners_get_hints():
    svc = _svc()
    topic, sid = _topic(svc)
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db,
                                  registry=svc.registry, text="hi, let's start")
    assert out.branch == "lesson.start" and "set_lesson_objectives" in out.note
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["a"]})
    svc.registry.execute("ask_question", {"qtype": "numeric", "prompt": "1+1", "answer": 2})
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db,
                                  registry=svc.registry, text="I'm stuck, just tell me")
    assert out.branch == "lesson.help" and "Do NOT reveal" in out.note
    assert out.tools == {"give_hint"}


def test_mastery_leads_to_the_confidence_gate_and_completion():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["a"]})
    for _ in range(8):
        q = svc.registry.execute("ask_question", {"qtype": "numeric", "prompt": "1+1", "answer": 2,
                                                  "objective": "o1"})
        learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                                text=f'[answer q={q.data["question_id"]}] {{"response": 2}}')
    lesson = svc.db.get_lesson(topic["id"], "m1")
    assert lesson["phase"] == "gate" and lesson["gate_asked"]   # asked in the graded turn
    # The first "yes" counts (owner's third live lesson: it used to be ignored).
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db,
                                  registry=svc.registry, text="Yes, I'm confident")
    assert out.branch == "lesson.complete" and "mark_module_complete" in out.tools


def test_off_topic_requests_are_redirected_in_the_learning_room():
    svc = _svc()
    _topic_, sid = _topic(svc)
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db,
                                  registry=svc.registry, text="send an email to my boss")
    assert out.branch == "lesson.off_topic" and out.tools == set()


def test_path_tree_and_path_tools():
    svc = _svc()
    topic, _sid = _topic(svc)
    psid = topic["session_id"]
    out = learning_tree.plan_turn(agent_id="paedagogus", session_id=psid, db=svc.db,
                                  registry=svc.registry, text="add a module on list comprehensions")
    assert out.branch == "path.reshape" and "edit_module" in out.tools
    set_current_session(psid)
    r = svc.registry.execute("edit_module", {"action": "add", "title": "Comprehensions", "position": 2})
    assert r.ok
    plan = svc.db.get_learning_topic(topic["id"])["plan"]
    assert [m["title"] for m in plan] == ["For loops", "Comprehensions", "While loops"]
    assert svc.registry.execute("edit_module", {"action": "split", "module_id": "m2",
                                                "into": ["While basics", "Break/continue"]}).ok
    assert svc.registry.execute("set_study_pace", {"minutes_per_day": 20}).ok
    assert svc.db.topic_meta(topic["id"])["pace"]["minutes_per_day"] == 20
    out = learning_tree.plan_turn(agent_id="paedagogus", session_id=psid, db=svc.db,
                                  registry=svc.registry, text="how am I doing?")
    assert out.branch == "path.progress" and "Live progress" in out.note


def test_flashcards_and_cheatsheets_are_saved_to_the_shelf():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    r = svc.registry.execute("make_flashcards", {"cards": [{"front": "for", "back": "iterate"},
                                                           {"front": "range", "back": "numbers"}]})
    assert r.ok and r.data["inline"].startswith("```flashcards")
    r = svc.registry.execute("make_cheatsheet", {"markdown": "# Loops\n- for x in y: repeats the body\n- while c: until c is false"})
    assert r.ok
    kinds = [a["kind"] for a in svc.db.list_artifacts_full(topic["id"])]
    assert kinds == ["flashcards", "cheatsheet"]


def test_a_learning_turn_runs_locked_as_magister():
    """Even with mode=chat the module thread runs as Magister: its preamble, only
    its tools, and the lesson planner note on the message."""
    prov = _Silent()
    svc = _svc(prov)
    _topic_, sid = _topic(svc)
    svc.run_turn("hello", sid, mode="chat")
    seen = prov.seen[0]
    system = seen["messages"][0]["content"]
    assert "You are MAGISTER" in system and "assess through conversation" not in system.lower()
    assert "set_lesson_objectives" in seen["tools"] and "code_edit" not in seen["tools"]
    assert "[lesson planner:" in seen["messages"][-1]["content"]


def test_a_refused_tool_outside_the_room_is_not_run():
    prov = _Silent([LLMResponse(content="", tool_calls=[ToolCall(id="1", name="code_write",
                                                                 args={"path": "x", "content": "y"})],
                                usage={}),
                    LLMResponse(content="done", tool_calls=[], usage={})])
    svc = _svc(prov)
    _topic_, sid = _topic(svc)
    svc.run_turn("hello", sid)
    tool_msgs = [m for m in prov.seen[1]["messages"] if m.get("role") == "tool"]
    assert "isn't available to Magister" in tool_msgs[-1]["content"]


def test_catalog_lists_every_room_agent_and_the_crew():
    svc = _svc()
    cat = rooms.catalog(svc.registry)
    assert [a["role"] for a in cat["agents"]] == ["Magister", "Paedagogus", "Interpres", "Faber", "Mensor"]
    assert {c["name"] for c in cat["crew"]} == {"Explorator", "Censor", "Probator", "Scriptor"}
    magister = cat["agents"][0]
    assert any(t["name"] == "ask_question" and t["available"] for t in magister["tools"])


# ── owner report 2026-11-28: lesson flow, stray download line, mastery ────────

def test_surfaced_media_drops_the_download_link_but_keeps_the_caption():
    from namma_agent.core.agent import has_inline_visual, surface_media
    md = "![Big idea](/api/media/diagrams/x.png)\n\n*Big idea* · [⬇ Download diagram](/api/media/diagrams/x.png)"
    assert surface_media(md) == "![Big idea](/api/media/diagrams/x.png)\n\n*Big idea*"
    img = "![cat](/api/media/images/c.jpg)\n\nPhoto by A (CC BY) · [⬇ Download](/api/media/images/c.jpg)"
    assert surface_media(img).endswith("Photo by A (CC BY)")
    assert has_inline_visual("text\n```mermaid\nflowchart LR\n```") and not has_inline_visual("plain")


def test_a_right_answer_moves_on_to_teach_the_next_objective_and_check_it():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["input and output", "layers", "weights"]})
    q = svc.registry.execute("ask_question", {"qtype": "single", "prompt": "Input?",
                                              "options": ["pixels", "labels", "weights", "loss"],
                                              "answer": 0, "objective": "o1"})
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                                  text=f'[answer q={q.data["question_id"]}] {{"response": 0, "confidence": "high"}}')
    assert "TEACH THE NEXT IDEA" in out.note and 'o2 "layers"' in out.note and "ask_question" in out.note
    # A right pick out of only two options may be luck: stay on the idea, go deeper.
    q = svc.registry.execute("ask_question", {"qtype": "true_false", "prompt": "Layers stack?",
                                              "answer": 0, "objective": "o2"})
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                                  text=f'[answer q={q.data["question_id"]}] {{"response": 0, "confidence": "low"}}')
    assert 'PRACTISE objective o2 "layers"' in out.note and "do NOT re-explain" in out.note


def test_teacher_graded_answers_also_continue_to_the_next_idea():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["input and output", "layers"]})
    q = svc.registry.execute("ask_question", {"qtype": "short", "prompt": "Name the input",
                                              "rubric": "pixels", "objective": "o1"})
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                                  text=f'[answer q={q.data["question_id"]}] {{"response": "pixels"}}')
    assert out.branch == "lesson.to_grade" and "TEACH THE NEXT IDEA" in out.note
    assert "Don't ask another question" not in out.note


def test_untagged_questions_are_credited_to_the_focus_objective():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["a", "b"]})
    q = svc.registry.execute("ask_question", {"qtype": "numeric", "prompt": "1+1", "answer": 2})
    assert svc.db.get_question(q.data["question_id"])["spec"]["objective"] == "o1"
    learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                            text=f'[answer q={q.data["question_id"]}] {{"response": 2}}')
    assert svc.db.get_lesson(topic["id"], "m1")["objectives"][0]["p_known"] is not None


def test_a_teaching_turn_without_a_check_is_nudged_to_ask_one():
    """The model ends a lesson turn with no question → one nudge → it asks."""
    prov = _Silent([
        LLMResponse(content="Neurons sum weighted inputs.", tool_calls=[], usage={}),
        LLMResponse(content="", tool_calls=[ToolCall(id="q1", name="ask_question", args={
            "qtype": "true_false", "prompt": "A neuron sums its inputs.", "answer": 0})], usage={}),
        LLMResponse(content="Answer in the card.", tool_calls=[], usage={}),
    ])
    svc = _svc(prov)
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["neurons"]})
    result = svc.run_turn("I'm ready", sid)
    assert "ask_question" in result.tools_used
    assert any("ended without a check" in (m.get("content") or "") for m in prov.seen[1]["messages"])
    assert "Neurons sum weighted inputs." in result.content and "```question" in result.content


def test_inline_mermaid_counts_as_the_lesson_visual():
    svc = _svc()
    topic, sid = _topic(svc)
    learning_tree.after_turn(svc.db, sid, ["ask_question"], "x\n```mermaid\nflowchart LR\nA-->B\n```")
    assert svc.db.get_lesson(topic["id"], "m1")["visuals"] == 1


def test_module_intro_offers_an_im_ready_button():
    from namma_agent.server.api import _module_intro
    intro = _module_intro({"title": "NN", "plan": [{"id": "m1", "title": "What"}]}, {"id": "m1", "title": "What"})
    assert "```replies" in intro and "I'm ready" in intro


# ── owner's live lesson #2 (2026-11-28 11:00): the turn that failed ───────────

def test_an_empty_closing_reply_after_the_card_ends_the_turn_normally():
    """Magister graded, drew, asked — then said nothing more. That used to fail the
    whole turn ("empty response twice") and lose everything the learner had seen."""
    prov = _Silent([
        LLMResponse(content="Size 2 × +6 = +12, bedrooms 8 × −2 = −16.", tool_calls=[
            ToolCall(id="q1", name="ask_question", args={
                "qtype": "numeric", "prompt": "Total of +12 and −16?", "answer": -4})], usage={}),
        LLMResponse(content="", tool_calls=[], usage={}),
    ])
    svc = _svc(prov)
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["weighted sums"]})
    result = svc.run_turn("I'm ready", sid)
    assert result.assistant_turn_id is not None
    assert result.content.index("+12") < result.content.index("```question")
    saved = [t for t in svc.db.recent_turns(sid, limit=10) if t["role"] == "assistant"]
    assert saved and "```question" in saved[-1]["content"]


def test_the_card_goes_after_the_teaching_text_even_if_asked_first():
    prov = _Silent([
        LLMResponse(content="", tool_calls=[ToolCall(id="q1", name="ask_question", args={
            "qtype": "true_false", "prompt": "Bias shifts the score.", "answer": 0})], usage={}),
        LLMResponse(content="A bias is a starting offset added after the weighted sum.",
                    tool_calls=[], usage={}),
    ])
    svc = _svc(prov)
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["bias"]})
    result = svc.run_turn("I'm ready", sid)
    assert result.content.index("starting offset") < result.content.index("```question")


def test_a_question_block_typed_by_the_model_never_reaches_the_learner():
    fake = '```question\n{"id": "q_weight_signed_retry", "qtype": "single", "prompt": "x", "options": ["a", "b"]}\n```'
    prov = _Silent([
        LLMResponse(content=f"Good thinking.\n\n{fake}\n\nThe card is ready above.", tool_calls=[], usage={}),
        LLMResponse(content="", tool_calls=[ToolCall(id="q1", name="ask_question", args={
            "qtype": "true_false", "prompt": "Weights can be negative.", "answer": 0})], usage={}),
        LLMResponse(content="", tool_calls=[], usage={}),
    ])
    svc = _svc(prov)
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["signed weights"]})
    result = svc.run_turn("go on", sid)
    assert "q_weight_signed_retry" not in result.content
    assert result.content.count("```question") == 1


def test_an_answer_from_a_stale_card_gets_a_quiet_reply():
    svc = _svc()
    topic, sid = _topic(svc)
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                                  text='[answer q=q_weight_signed_retry] {"response": 0}')
    assert out.branch == "lesson.stale_answer" and out.tools == set()
    from namma_agent.core.agent import _CHECK_BRANCHES
    assert out.branch not in _CHECK_BRANCHES           # no forced diagram, no check nudge


def test_the_tree_varies_question_formats_and_suggests_a_simulation():
    svc = _svc()
    topic, sid = _topic(svc)
    for qtype in ("short", "single", "short"):
        svc.db.add_attempt(topic_id=topic["id"], module_id="m1", question_id="q", qtype=qtype)
    lesson = {"checks": 2, "visuals": 4, "sims": 0}
    hint = learning_tree.format_hint(svc.db, topic["id"], "m1", lesson)
    assert 'qtype "ordering"' in hint
    assert "VISUAL question" in hint                    # every third check
    assert "render_simulation" in hint
    assert "render_simulation" not in learning_tree.format_hint(svc.db, topic["id"], "m1",
                                                                {"checks": 0, "visuals": 4, "sims": 1})



# ── owner's third live lesson (2026-11-28 11:16–11:36) ──────────────────────

def test_rooms_never_force_a_picture():
    prov = _Silent([LLMResponse(content="A layer groups neurons at one stage of the network.",
                                tool_calls=[], usage={}),
                    LLMResponse(content="", tool_calls=[ToolCall(id="q1", name="ask_question", args={
                        "qtype": "numeric", "prompt": "Inputs 3 and 1, weights 2 and 4, bias 1: score?",
                        "answer": 11})], usage={}),
                    LLMResponse(content="", tool_calls=[], usage={})])
    svc = _svc(prov)
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["layers"]})
    result = svc.run_turn("I'm ready", sid)
    assert "render_diagram" not in result.tools_used and "![" not in result.content


def test_lessons_draw_inline_mermaid_not_pngs():
    assert "render_diagram" not in rooms.MAGISTER_TOOLS
    assert "render_diagram" not in rooms.PAEDAGOGUS_TOOLS
    assert "```mermaid" in rooms.MAGISTER_PREAMBLE and "NEVER redraw" in rooms.MAGISTER_PREAMBLE


def test_a_picture_made_before_any_text_goes_after_the_first_paragraph():
    from namma_agent.core.agent import _settle_lead_media
    out = _settle_lead_media(["![x](/api/media/images/x.jpg)\n\n*x*", "Intro line.\n\nMore."])
    assert out == ["Intro line.\n\n![x](/api/media/images/x.jpg)\n\n*x*\n\nMore."]


def test_give_away_questions_are_refused():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["hidden layers"]})
    from namma_agent.core.interactive import set_turn_text
    set_turn_text("The two middle neurons are together in one hidden layer because they receive "
                  "information from the same earlier stage and both send their results to the next stage.")
    bad = svc.registry.execute("ask_question", {
        "qtype": "short", "prompt": "Why are the two middle neurons in the same hidden layer?",
        "rubric": "they receive information from the same earlier stage and send results to the next stage"})
    assert bad.data["refused"] and "already written in your explanation" in bad.content
    good = svc.registry.execute("ask_question", {
        "qtype": "short", "prompt": "A third neuron takes the hidden outputs. Which layer is it in, and why?",
        "rubric": "output layer because it receives from the hidden layer and produces the final estimate"})
    assert good.ok
    set_turn_text("")


def test_already_taught_objectives_are_practised_not_re_taught():
    lesson = {"objectives": [{"id": "o1", "text": "a", "p_known": 0.7, "attempts": 1},
                             {"id": "o2", "text": "b", "p_known": 0.8, "attempts": 2}]}
    nxt = learning_tree._next_objective(lesson, exclude="o2")
    assert nxt["id"] == "o1"
    assert "PRACTISE" in learning_tree._advance_step(nxt, just="o2")


def test_the_confidence_question_comes_with_yes_and_not_yet_buttons():
    svc = _svc()
    topic, sid = _topic(svc)
    st = svc.db.get_lesson(topic["id"], "m1")
    st.update(phase="gate", objectives=[{"id": "o1", "text": "a", "p_known": 0.99}])
    svc.db.save_lesson(topic["id"], "m1", st)
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db,
                                  registry=svc.registry, text="ok")
    assert out.branch == "lesson.gate" and "```replies" in out.after and "Not yet" in out.after
    assert out.tools == {"record_understanding"}


# ── the side doubt desk (Interpres) ──────────────────────────────────────────

def test_each_module_gets_one_doubt_desk_run_by_interpres():
    svc = _svc()
    topic, sid = _topic(svc)
    d1 = svc.db.doubt_session(topic["id"], "m1")
    assert d1 == svc.db.doubt_session(topic["id"], "m1")          # reused
    assert d1 != svc.db.doubt_session(topic["id"], "m2")
    assert rooms.resolve(svc.db, d1, "agent") == "interpres"
    t, m = svc.db.doubt_scope(d1)
    assert t["id"] == topic["id"] and m["id"] == "m1"
    # Deleting the topic removes its doubt chats too.
    svc.db.delete_learning_topic(topic["id"])
    assert svc.db.get_session(d1) is None


def test_a_doubt_turn_leaves_the_lesson_alone_and_reaches_magister():
    prov = _Silent([LLMResponse(content="A bias shifts the whole score, like a base fare.",
                                tool_calls=[], usage={})])
    svc = _svc(prov)
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["bias"]})
    before = svc.db.get_lesson(topic["id"], "m1")
    dsid = svc.db.doubt_session(topic["id"], "m1")
    result = svc.run_turn("why do we even need a bias?", dsid)
    seen = prov.seen[0]
    assert "You are INTERPRES" in seen["messages"][0]["content"]
    assert "DOUBT DESK" in seen["messages"][0]["content"]
    assert "ask_question" not in seen["tools"] and "set_lesson_objectives" not in seen["tools"]
    assert "[doubt planner:" in seen["messages"][-1]["content"]
    assert result.content.startswith("A bias")
    after = svc.db.get_lesson(topic["id"], "m1")
    assert after["objectives"] == before["objectives"] and after["phase"] == before["phase"]
    assert [d["text"] for d in svc.db.module_doubts(topic["id"], "m1")] == ["why do we even need a bias?"]
    from namma_agent.core.learning import learning_block
    block = learning_block(svc.db, svc.db.get_learning_topic(topic["id"]), sid, contract=False)
    assert "side doubt desk" in block and "why do we even need a bias?" in block


def test_the_doubt_desk_never_answers_the_open_lesson_question():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["bias"]})
    svc.registry.execute("ask_question", {"qtype": "numeric", "prompt": "4 + bias -3 = ?", "answer": 1})
    dsid = svc.db.doubt_session(topic["id"], "m1")
    out = learning_tree.plan_doubt(text="what's the answer to the question?", session_id=dsid, db=svc.db)
    assert out.branch == "doubt.answer" and "do NOT answer it for them" in out.note
    assert learning_tree.plan_doubt(text="thanks!", session_id=dsid, db=svc.db) is not None
    assert len(svc.db.module_doubts(topic["id"], "m1")) == 1           # "thanks" isn't a doubt


def test_doubt_desk_api():
    from fastapi.testclient import TestClient

    from namma_agent.server.api import create_app
    svc = _svc()
    topic, _sid = _topic(svc)
    client = TestClient(create_app(svc))
    r = client.post(f"/api/learning/{topic['id']}/module/m1/doubts").json()
    assert r["session_id"] and r["doubts"] == []
    assert client.get(f"/api/sessions/{r['session_id']}").json()["room"]["role"] == "Interpres"
    assert client.post(f"/api/learning/{topic['id']}/module/nope/doubts").status_code == 404


def test_the_doubt_desk_sees_what_magister_is_teaching():
    """Owner: the doubt chat must have the context of what Magister is teaching."""
    prov = _Silent([LLMResponse(content="It's the same +6 weight from the lesson.", tool_calls=[], usage={})])
    svc = _svc(prov)
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["weighted sums", "bias"]})
    q = svc.registry.execute("ask_question", {"qtype": "numeric", "prompt": "Size 2 with weight +6 gives?",
                                              "answer": 12, "objective": "o1"})
    svc.db.add_turn(sid, "assistant",
                    "Running example: an apartment. Size 2 times weight +6 gives +12.\n\n"
                    "```mermaid\nflowchart LR\nS[Size 2] -->|x6| U[+12]\n```\n\n" + q.data["inline"])
    svc.db.add_turn(sid, "user", f'[answer q={q.data["question_id"]}] {{"response": "12"}}')
    dsid = svc.db.doubt_session(topic["id"], "m1")
    svc.run_turn("why multiply instead of add?", dsid)
    system = prov.seen[0]["messages"][0]["content"]
    assert "THE LESSON SO FAR" in system
    assert "MAGISTER: Running example: an apartment" in system
    assert "S[Size 2] -->|x6| U[+12]" in system                  # the diagram Magister drew
    assert '[asked (numeric): Size 2 with weight +6 gives?]' in system
    assert 'LEARNER answered "Size 2 with weight +6 gives?": 12' in system
    assert "o1. weighted sums" in system and "Being taught now:" in system
    assert '"id": "q' not in system                              # card JSON never leaks in


def test_the_lesson_transcript_keeps_the_newest_within_budget():
    svc = _svc()
    topic, sid = _topic(svc)
    for i in range(10):
        svc.db.add_turn(sid, "assistant", f"lesson part {i} " + "x" * 900)
    lines = learning_tree.lesson_transcript(svc.db, sid, budget=3000)
    assert lines and lines[-1].startswith("MAGISTER: lesson part 9") and len("".join(lines)) <= 3000


# ── owner report 2026-11-28 12:14: refused question → raw block → regenerate ──

def test_regenerate_rewinds_even_when_the_clock_does_not_tick(monkeypatch):
    """Windows clocks before Python 3.13 tick in ~15 ms steps: a lesson snapshot and the
    answer graded right after it shared one timestamp and the answer survived a rewind
    (CI failure, 2026-11-29). Freeze the clock to reproduce that on any OS."""
    from datetime import datetime as real_dt
    from datetime import timezone as tz

    from namma_agent.core import memory_rooms

    frozen = real_dt(2026, 11, 29, 12, 0, 0, tzinfo=tz.utc)

    class FrozenClock(real_dt):
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003 — same signature as datetime.now
            return frozen

    monkeypatch.setattr(memory_rooms, "datetime", FrozenClock)
    stamps = [memory_rooms._now() for _ in range(5)]
    assert stamps == sorted(stamps) and len(set(stamps)) == 5     # strictly increasing
    test_regenerate_rewinds_the_lesson_with_the_chat()


def test_regenerate_rewinds_the_lesson_with_the_chat():
    from fastapi.testclient import TestClient

    from namma_agent.server.api import create_app
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                            text="I'm ready")
    svc.db.add_turn(sid, "user", "I'm ready")
    svc.registry.execute("set_lesson_objectives", {"objectives": ["cash flow", "net worth"]})
    q1 = svc.registry.execute("ask_question", {"qtype": "numeric", "prompt": "48k in, 51.5k out: cash flow?",
                                               "answer": -3500, "objective": "o1"}).data["question_id"]
    svc.db.add_turn(sid, "assistant", "teaching + card")
    answer = f'[answer q={q1}] {{"response": "-3500"}}'
    learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry, text=answer)
    uid = svc.db.add_turn(sid, "user", answer)
    q2 = svc.registry.execute("ask_question", {"qtype": "numeric", "prompt": "Assets 3.2L, debts 4.1L?",
                                               "answer": -90000, "objective": "o2"}).data["question_id"]
    svc.db.add_turn(sid, "assistant", "next idea + card")
    assert svc.db.get_question(q1)["status"] == "answered" and len(svc.db.list_attempts(topic["id"])) == 1
    # Regenerate = truncate from the user's answer, then re-send it.
    client = TestClient(create_app(svc))
    assert client.post(f"/api/sessions/{sid}/truncate", json={"from_turn_id": uid}).json()["ok"]
    assert svc.db.get_question(q1)["status"] == "open"
    assert svc.db.get_question(q2) is None                     # the deleted reply's card is gone
    assert svc.db.list_attempts(topic["id"]) == []
    assert svc.db.get_lesson(topic["id"], "m1")["open_question"] == q1
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                                  text=answer)
    assert out.branch == "lesson.graded"                       # not "already counted"


def test_a_typed_reply_to_the_open_question_is_graded():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["cash flow"]})
    svc.registry.execute("ask_question", {"qtype": "numeric", "prompt": "Net effect?", "answer": 7100})
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                                  text="7100")
    assert out.branch == "lesson.graded" and "CORRECT" in out.note
    svc.registry.execute("ask_question", {"qtype": "short", "prompt": "Classify the refund",
                                          "rubric": "inflow because money comes back"})
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                                  text="the refund is an inflow")
    assert out.branch == "lesson.to_grade"                     # recorded for grade_answer
    assert svc.registry.execute("grade_answer", {"correct": True, "score": 1}).ok


def test_ask_the_question_again_reshows_the_real_card():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["cash flow"]})
    qid = svc.registry.execute("ask_question", {"qtype": "numeric", "prompt": "Net effect?",
                                                "answer": 7100}).data["question_id"]
    out = learning_tree.plan_turn(agent_id="magister", session_id=sid, db=svc.db, registry=svc.registry,
                                  text="ask the question again")
    assert out.branch == "lesson.reshow" and qid in out.after and "```question" in out.after
    assert '"answer"' not in out.after


def test_a_refused_give_away_is_a_neutral_retry_not_an_error():
    svc = _svc()
    topic, sid = _topic(svc)
    set_current_session(sid)
    svc.registry.execute("set_lesson_objectives", {"objectives": ["layers"]})
    from namma_agent.core.interactive import set_turn_text
    set_turn_text("A hidden layer turns the inputs into intermediate signals before the output layer.")
    r = svc.registry.execute("ask_question", {"qtype": "short", "prompt": "What does a hidden layer do?",
                                              "rubric": "turns the inputs into intermediate signals before the output layer"})
    set_turn_text("")
    assert r.ok and r.data["refused"] and "inline" not in r.data and "rewrite this check" in r.content


def test_question_json_typed_into_a_code_block_is_stripped():
    from namma_agent.core.agent import _room_text
    text = 'Try this.\n\n```json\n{"qtype": "short", "prompt": "Classify it"}\n```\n\n```json\n{"a": 1}\n```'
    out = _room_text(text, {"role": "Magister"})
    assert "qtype" not in out and '{"a": 1}' in out


def test_an_unclosed_typed_question_block_is_dropped():
    """2026-11-30 (gpt-5.4-mini, Learning Room): the model typed its own ```question
    block and never closed it, so the real ask_question card appended after it was
    swallowed into one code block and the check showed as raw JSON."""
    from namma_agent.core.agent import _room_text
    room = {"role": "Magister"}
    text = ('What happens here?\n\n```rust\nlet b = a;\n```\n\n```question\n'
            '{"qtype":"single","prompt":"After `let b = a;`…","options":["x","y"],"answer":1}\n')
    out = _room_text(text, room)
    assert "qtype" not in out and out.endswith("```rust\nlet b = a;\n```")
    assert out.count("```") % 2 == 0
    # An unclosed ```json holding a spec goes too; an unclosed code block that isn't a card stays.
    assert "qtype" not in _room_text('Look:\n\n```json\n{"qtype": "short", "prompt": "Why?"}', room)
    kept = _room_text("Run this:\n\n```bash\ncargo run", room)
    assert kept.endswith("```bash\ncargo run")


def test_inline_lesson_diagrams_reach_the_visuals_gallery():
    """2026-11-30: the teacher drew its diagrams inline (```mermaid), never via
    render_diagram, so the topic's "Visuals & demos" said "No diagrams yet"."""
    svc = _svc()
    topic, sid = _topic(svc)
    answer = ("Here's the picture:\n\n```mermaid\nflowchart LR\n  A[\"let s1 = String\"] --> B[\"let s2 = s1\"]\n"
              "  B --> C[\"s2 owns the String\"]\n```\n\nNow a check.")
    svc._record_inline_visuals(sid, answer)
    arts = svc.db.topic_insights(topic["id"])["artifacts"]
    assert [a["kind"] for a in arts] == ["lesson diagram"]
    assert arts[0]["title"] == "let s1 = String → let s2 = s1 → s2 owns the String"
    assert arts[0]["url"] == ""
    # Outside a learning topic, or without a diagram, nothing is recorded.
    svc._record_inline_visuals("not-a-topic-session", answer)
    svc._record_inline_visuals(sid, "No diagram in this one.")
    assert len(svc.db.topic_insights(topic["id"])["artifacts"]) == 1
