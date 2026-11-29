"""Learning Room tools (Phase 12): what Magister (module teacher) and Paedagogus
(path guide) act with. Registered by the service next to the original learning
tools (core/builtins.register_learning_tools).

Scope comes from the turn-local session (the topic and module whose thread is
running). Questions render as real answer fields in the chat (a ```question
fence the web UI turns into a card); the learner's answer comes back as a
``[answer q=…]`` message that the learning behaviour tree grades before the
model sees it (core/learning_tree.py).
"""
from __future__ import annotations

import json
import re
from typing import Optional

from namma_agent.core import learning_model as lm
from namma_agent.core.tools import ToolRegistry, ToolResult


def question_fence(public: dict) -> str:
    return "```question\n" + json.dumps(public, ensure_ascii=False) + "\n```"


_STOP = set("""a an the and or of to in on for with by is are was were be been it its this that
these those as at from into than then so if can could should would will just also each every
their there they them which what when where who why how not no yes our your you we i""".split())


def _content_words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in _STOP}


def give_away(q: dict, turn_text: str) -> str:
    """Why this check is a give-away — its answer is (nearly) a sentence of the
    explanation just above it, or it re-attaches the picture already shown — or ""
    when it makes the learner think. Owner's third live lesson: "the answer is
    present in the turn itself, what is the point"."""
    text = turn_text or ""
    if not text.strip():
        return ""
    url = (q.get("visual") or {}).get("url") or ""
    if url and url in text:
        return ("this visual question re-attaches the picture already shown above — give it its own "
                "figure (visual.mermaid: a new case, or the diagram with a part replaced by \"?\")")
    answers: list[str] = []
    opts = q.get("options") or []
    if q.get("qtype") == "single" and isinstance(q.get("answer"), int):
        answers = [opts[q["answer"]]]
    elif q.get("qtype") == "multi":
        answers = [opts[i] for i in q.get("answer") or [] if i < len(opts)]
    elif q.get("qtype") in ("short", "descriptive"):
        answers = [q.get("rubric") or ""]
    sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    for ans in answers:
        need = _content_words(ans)
        if len(need) < 5:
            continue
        for sent in sentences:
            if len(need & _content_words(sent)) / len(need) >= 0.8:
                return (f"its answer is already written in your explanation (\"{sent.strip()[:120]}\")")
    return ""


def register_learning_room_tools(registry: ToolRegistry, db) -> None:
    from namma_agent.core.interactive import emit_event, get_current_session

    # ── scope ──────────────────────────────────────────────────────────────
    def _scope() -> tuple[Optional[dict], Optional[dict], str]:
        sid = get_current_session() or ""
        try:
            topic = db.get_topic_by_session(sid) if sid else None
        except Exception:  # noqa: BLE001
            topic = None
        module = None
        for m in (topic or {}).get("plan") or []:
            if m.get("session_id") == sid:
                module = m
                break
        return topic, module, sid

    def _need_topic():
        topic, module, sid = _scope()
        if not topic:
            return None, None, sid, ToolResult(ok=False, content="",
                                               error="Not in a Learning-Room topic.")
        return topic, module, sid, None

    def _lesson(topic, module) -> dict:
        return db.get_lesson(topic["id"], (module or {}).get("id") or "_path")

    def _save(topic, module, state) -> None:
        db.save_lesson(topic["id"], (module or {}).get("id") or "_path", state)
        emit_event("lesson_state", {"topic_id": topic["id"],
                                    "module_id": (module or {}).get("id"),
                                    "session_id": get_current_session(),
                                    "phase": state.get("phase"),
                                    "objectives": state.get("objectives") or []})

    # ── questions ──────────────────────────────────────────────────────────
    def ask_question(args: dict) -> ToolResult:
        topic, module, sid = _scope()
        q, err = lm.normalize_question(args, graded=bool(topic))
        if err:
            return ToolResult(ok=False, content="", error=err)
        if topic:
            lesson = _lesson(topic, module)
            objs = lesson.get("objectives") or []
            if module and objs and not _objective_for(lesson, q.get("objective", "")):
                # An untagged (or mis-tagged) check is about the idea being taught
                # now: the first objective not yet mastered — so the answer still
                # moves mastery instead of being lost.
                focus = next((o for o in objs if (o.get("p_known") or 0) < lm.MASTERED), objs[-1])
                q["objective"] = focus["id"]
            if module:
                from namma_agent.core.interactive import get_turn_text
                why = give_away(q, get_turn_text())
                if why:
                    # A quality check, not a failure: reported as an OK step ("rewrite
                    # the question") so the learner doesn't see an error in the
                    # activity while Magister writes a better one.
                    return ToolResult(ok=True, data={"refused": True}, content=(
                        f"Not shown — rewrite this check: {why}. Ask a question that makes the "
                        "learner APPLY the idea — new numbers, a new scenario, a prediction (\"what "
                        "happens if…\"), or one step further than you explained — and call "
                        "ask_question again. Don't mention this to the learner."))
            if lesson.get("open_question"):
                prev = db.get_question(lesson["open_question"])
                if prev and prev.get("status") == "open":
                    return ToolResult(ok=False, content="", error=(
                        "A question is already waiting for the learner's answer. Ask ONE "
                        "question at a time — wait for their reply."))
        qid = db.add_question(q, topic_id=(topic or {}).get("id", ""),
                              module_id=(module or {}).get("id", ""), session_id=sid)
        if topic:
            lesson["open_question"] = qid
            lesson["checks"] = int(lesson.get("checks") or 0) + 1
            if module:
                lesson["phase"] = "check"
            _save(topic, module, lesson)
        public = lm.public_question(q, qid)
        fence = question_fence(public)
        label = lm.QUESTION_TYPES[q["qtype"]]["label"]
        return ToolResult(
            ok=True,
            content=(f"(Done: a \"{label}\" question card [{qid}] will be shown at the END of your "
                     "message, after everything you write. Do NOT repeat the question or its "
                     "options, and do not mention the card (no \"the card above/below\", no "
                     "\"answer in the card\"). If your explanation isn't written yet, write it now; "
                     "otherwise you may stop with no further text. The answer arrives as the next "
                     "message.)"),
            data={"inline": fence, "question_id": qid})

    def grade_answer(args: dict) -> ToolResult:
        topic, module, _sid, bad = _need_topic()
        if bad:
            return bad
        att = db.ungraded_attempt(topic["id"], (module or {}).get("id") or "")
        if not att:
            return ToolResult(ok=False, content="", error="No answer is waiting for a grade.")
        try:
            score = max(0.0, min(1.0, float(args.get("score"))))
        except (TypeError, ValueError):
            score = 1.0 if args.get("correct") else 0.0
        correct = bool(args.get("correct")) if args.get("correct") is not None else score >= 0.7
        feedback = str(args.get("feedback") or "").strip()
        db.grade_attempt(att["id"], correct, score, feedback)
        lesson = _lesson(topic, module)
        _apply_result(topic, module, lesson, att.get("objective") or "", correct, guess=0.05)
        if str(args.get("misconception") or "").strip():
            db.add_misconception(topic["id"], args["misconception"], (module or {}).get("id", ""),
                                 evidence=str(att.get("response") or "")[:300])
        _save(topic, module, lesson)
        emit_event("question_graded", {"session_id": get_current_session(),
                                       "question_id": att.get("question_id"),
                                       "correct": correct, "score": score, "feedback": feedback})
        return ToolResult(ok=True, content=(f"Graded {'correct' if correct else 'not yet right'} "
                                            f"({score:.0%}). Mastery updated."))

    def give_hint(args: dict) -> ToolResult:
        topic, module, _sid, bad = _need_topic()
        if bad:
            return bad
        lesson = _lesson(topic, module)
        lesson["hints"] = int(lesson.get("hints") or 0) + 1
        lesson["hinted_question"] = lesson.get("open_question")
        _save(topic, module, lesson)
        hint = str(args.get("hint") or "").strip()
        return ToolResult(ok=True, content=("Hint logged (it counts as a scaffold in the learner "
                                            "model). Give it now, in one or two sentences: " + hint))

    # ── lesson structure ───────────────────────────────────────────────────
    def set_lesson_objectives(args: dict) -> ToolResult:
        topic, module, _sid, bad = _need_topic()
        if bad:
            return bad
        if not module:
            return ToolResult(ok=False, content="",
                              error="Objectives belong to a module chat, not the path chat.")
        raw = [str(o).strip() for o in (args.get("objectives") or []) if str(o).strip()]
        if not 1 <= len(raw) <= 8:
            return ToolResult(ok=False, content="", error="give 1–8 concrete objectives")
        lesson = _lesson(topic, module)
        old = {o.get("text"): o for o in lesson.get("objectives") or []}
        lesson["objectives"] = [
            {"id": f"o{i+1}", "text": t, "p_known": (old.get(t) or {}).get("p_known"),
             "attempts": (old.get(t) or {}).get("attempts", 0)} for i, t in enumerate(raw)]
        if lesson.get("phase") in ("warmup", "", None):
            lesson["phase"] = "teach"
        _save(topic, module, lesson)
        return ToolResult(ok=True, content=(
            "Objectives set: " + "; ".join(f"{o['id']} {o['text']}" for o in lesson["objectives"])
            + ". Tag each question with its objective id so mastery is tracked."))

    def _objective_for(lesson: dict, tag: str) -> Optional[dict]:
        tag = (tag or "").strip().lower()
        for o in lesson.get("objectives") or []:
            if tag and (o["id"].lower() == tag or o["text"].lower() == tag
                        or tag in o["text"].lower()):
                return o
        return None

    def _apply_result(topic, module, lesson, objective_tag: str, correct: bool, guess: float):
        lesson["correct"] = int(lesson.get("correct") or 0) + (1 if correct else 0)
        lesson["streak"] = (int(lesson.get("streak") or 0) + 1) if correct else 0
        obj = _objective_for(lesson, objective_tag)
        if obj is None and len(lesson.get("objectives") or []) == 1:
            obj = lesson["objectives"][0]
        if obj is not None:
            obj["p_known"] = lm.bkt_update(obj.get("p_known"), correct, guess=guess)
            obj["attempts"] = int(obj.get("attempts") or 0) + 1
            concept = obj["text"]
            card = db.get_review(topic["id"], concept)
            box, due = lm.review_after((card or {}).get("box", 0), correct)
            db.upsert_review(topic["id"], concept, box, due, correct, (module or {}).get("id", ""))
        lesson["open_question"] = None
        if module:
            objs = lesson.get("objectives") or []
            if objs and all((o.get("p_known") or 0) >= lm.MASTERED for o in objs):
                lesson["phase"] = "gate"
            else:
                lesson["phase"] = "feedback" if correct else "remediate"

    # Exposed for the behaviour tree (grades objective answers before the model).
    registry.learning_apply_result = _apply_result  # type: ignore[attr-defined]

    def note_misconception(args: dict) -> ToolResult:
        topic, module, _sid, bad = _need_topic()
        if bad:
            return bad
        if args.get("resolved_id"):
            ok = db.resolve_misconception(topic["id"], int(args["resolved_id"]))
            return ToolResult(ok=ok, content="Marked resolved." if ok else "",
                              error="" if ok else "no such misconception")
        text = str(args.get("text") or "").strip()
        if not text:
            return ToolResult(ok=False, content="", error="'text' is required")
        mid = db.add_misconception(topic["id"], text, (module or {}).get("id", ""),
                                   str(args.get("evidence") or ""))
        emit_event("learning_insights", {"topic_id": topic["id"]})
        return ToolResult(ok=True, content=(f"Misconception #{mid} recorded. Address it head-on: "
                                            "show why the wrong idea fails, then the right model."))

    def schedule_review(args: dict) -> ToolResult:
        topic, module, _sid, bad = _need_topic()
        if bad:
            return bad
        concept = str(args.get("concept") or "").strip()
        if not concept:
            return ToolResult(ok=False, content="", error="'concept' is required")
        card = db.get_review(topic["id"], concept)
        result = args.get("result")
        if result is None:
            box, due = lm.review_after(1, False)        # a new card starts in box 1 (1 day)
        else:
            box, due = lm.review_after((card or {}).get("box", 1), bool(result))
        db.upsert_review(topic["id"], concept, box, due, result, (module or {}).get("id", ""))
        return ToolResult(ok=True, content=f"Review of \"{concept}\" scheduled (box {box}, due {due[:10]}).")

    # ── observing the learner ──────────────────────────────────────────────
    def _snapshot(topic) -> dict:
        attempts = db.list_attempts(topic["id"])
        lessons = db.list_lessons(topic["id"])
        objectives = [o for mid, st in lessons.items() if not mid.startswith("_")
                      for o in st.get("objectives") or []]
        reviews = db.list_reviews(topic["id"])
        mis = db.list_misconceptions(topic["id"])
        stats = lm.analytics(attempts)
        plan = topic.get("plan") or []
        modules = []
        for m in plan:
            st = lessons.get(m["id"]) or {}
            objs = st.get("objectives") or []
            known = [o.get("p_known") for o in objs if o.get("p_known") is not None]
            modules.append({"id": m["id"], "title": m["title"], "status": m.get("status"),
                            "phase": st.get("phase") if st else None,
                            "mastery": round(sum(known) / len(known), 2) if known else None,
                            "objectives": [{"text": o["text"],
                                            "mastery": lm.mastery_label(o.get("p_known"))}
                                           for o in objs]})
        return {"stats": stats, "modules": modules, "objectives": objectives,
                "reviews_due": lm.due_reviews(reviews), "reviews": reviews,
                "misconceptions": mis, "insights": topic.get("insights") or {},
                "pace": db.topic_meta(topic["id"]).get("pace")}

    registry.learning_snapshot = _snapshot  # type: ignore[attr-defined]

    def learner_snapshot(_args: dict) -> ToolResult:
        topic, _module, _sid, bad = _need_topic()
        if bad:
            return bad
        snap = _snapshot(topic)
        s = snap["stats"]
        acc = "—" if s["accuracy"] is None else f"{s['accuracy']:.0%}"
        lines = [f"Answered {s['answered']} questions; accuracy {acc}."]
        for m in snap["modules"]:
            mast = "—" if m["mastery"] is None else f"{m['mastery']:.0%}"
            lines.append(f"- {m['title']} [{m['status']}] mastery {mast}"
                         + (f"; {', '.join(o['text'] + ': ' + o['mastery'] for o in m['objectives'])}"
                            if m["objectives"] else ""))
        if s["by_type"]:
            lines.append("By question type: " + "; ".join(
                f"{lm.QUESTION_TYPES.get(k, {}).get('label', k)} {v['accuracy']:.0%} (n={v['n']})"
                for k, v in s["by_type"].items() if v["accuracy"] is not None))
        if s["calibration"]:
            lines.append("Calibration (confidence → accuracy): " + "; ".join(
                f"{k} {v['accuracy']:.0%}" for k, v in s["calibration"].items()))
        if snap["reviews_due"]:
            lines.append("Reviews due: " + ", ".join(c["concept"] for c in snap["reviews_due"][:6]))
        open_mis = [m for m in snap["misconceptions"] if not m["resolved"]]
        if open_mis:
            lines.append("Open misconceptions: " + "; ".join(f"#{m['id']} {m['text']}" for m in open_mis))
        return ToolResult(ok=True, content="\n".join(lines), data=snap)

    def suggest_next_step(_args: dict) -> ToolResult:
        topic, module, _sid, bad = _need_topic()
        if bad:
            return bad
        snap = _snapshot(topic)
        lesson = _lesson(topic, module) if module else {}
        steps = lm.next_steps(objectives=(lesson.get("objectives") if module else snap["objectives"]) or [],
                              due=snap["reviews_due"], misconceptions=snap["misconceptions"],
                              stats=snap["stats"], module_title=(module or {}).get("title", ""),
                              phase=lesson.get("phase", ""))
        emit_event("learning_suggestions", {"topic_id": topic["id"], "session_id": get_current_session(),
                                            "suggestions": steps})
        if not steps:
            return ToolResult(ok=True, content="No specific suggestion — keep going with the lesson.")
        return ToolResult(ok=True, content="\n".join(f"- [{s['kind']}] {s['text']}" for s in steps),
                          data={"suggestions": steps})

    # ── study artifacts ────────────────────────────────────────────────────
    def make_flashcards(args: dict) -> ToolResult:
        topic, module, _sid, bad = _need_topic()
        if bad:
            return bad
        cards = [{"front": str(c.get("front") or "").strip(), "back": str(c.get("back") or "").strip()}
                 for c in (args.get("cards") or []) if isinstance(c, dict)]
        cards = [c for c in cards if c["front"] and c["back"]][:30]
        if len(cards) < 2:
            return ToolResult(ok=False, content="", error="give at least 2 cards, each {front, back}")
        title = str(args.get("title") or f"{(module or topic)['title']} — flashcards").strip()
        aid = db.add_inline_artifact(topic["id"], "flashcards", title, {"cards": cards},
                                     (module or {}).get("id", ""))
        fence = "```flashcards\n" + json.dumps({"id": aid, "title": title, "cards": cards},
                                               ensure_ascii=False) + "\n```"
        emit_event("learning_insights", {"topic_id": topic["id"]})
        return ToolResult(ok=True, content=f"Deck \"{title}\" ({len(cards)} cards) is shown and saved "
                                           "to the topic's study shelf.", data={"inline": fence})

    def make_cheatsheet(args: dict) -> ToolResult:
        topic, module, _sid, bad = _need_topic()
        if bad:
            return bad
        body = str(args.get("markdown") or "").strip()
        if len(body) < 40:
            return ToolResult(ok=False, content="", error="'markdown' must hold the cheat sheet")
        title = str(args.get("title") or f"{(module or topic)['title']} — cheat sheet").strip()
        aid = db.add_inline_artifact(topic["id"], "cheatsheet", title, {"markdown": body},
                                     (module or {}).get("id", ""))
        fence = "```cheatsheet\n" + json.dumps({"id": aid, "title": title, "markdown": body},
                                               ensure_ascii=False) + "\n```"
        emit_event("learning_insights", {"topic_id": topic["id"]})
        return ToolResult(ok=True, content=f"Cheat sheet \"{title}\" is shown and saved to the study "
                                           "shelf.", data={"inline": fence})

    # ── path tools (Paedagogus) ────────────────────────────────────────────
    def edit_module(args: dict) -> ToolResult:
        topic, _module, _sid, bad = _need_topic()
        if bad:
            return bad
        plan = [dict(m) for m in topic.get("plan") or []]
        action = str(args.get("action") or "").lower()
        mid = str(args.get("module_id") or "").strip()
        idx = next((i for i, m in enumerate(plan) if m["id"] == mid), None)
        if idx is None and mid:
            num = re.search(r"\d+", mid)
            if num and 0 < int(num.group()) <= len(plan):
                idx = int(num.group()) - 1
        title = str(args.get("title") or "").strip()
        summary = str(args.get("summary") or "").strip()
        used = {m["id"] for m in plan}

        def new_id():
            n = len(plan) + 1
            while f"m{n}" in used:
                n += 1
            used.add(f"m{n}")
            return f"m{n}"

        if action == "add":
            if not title:
                return ToolResult(ok=False, content="", error="'title' is required to add a module")
            pos = args.get("position")
            pos = len(plan) if pos is None else max(0, min(int(pos) - 1, len(plan)))
            plan.insert(pos, {"id": new_id(), "title": title, "summary": summary, "status": "todo"})
        elif idx is None:
            return ToolResult(ok=False, content="", error="'module_id' doesn't match a module")
        elif action == "rename":
            plan[idx]["title"] = title or plan[idx]["title"]
            if summary:
                plan[idx]["summary"] = summary
        elif action == "summary":
            plan[idx]["summary"] = summary
        elif action == "remove":
            if plan[idx].get("status") == "done":
                return ToolResult(ok=False, content="", error="a completed module can't be removed")
            plan.pop(idx)
        elif action == "move":
            pos = max(0, min(int(args.get("position") or 1) - 1, len(plan) - 1))
            plan.insert(pos, plan.pop(idx))
        elif action == "split":
            parts = [str(p).strip() for p in (args.get("into") or []) if str(p).strip()]
            if len(parts) < 2:
                return ToolResult(ok=False, content="", error="'into' needs at least 2 new titles")
            first = dict(plan[idx], title=parts[0])
            rest = [{"id": new_id(), "title": p, "summary": "", "status": "todo"} for p in parts[1:]]
            plan[idx:idx + 1] = [first, *rest]
        else:
            return ToolResult(ok=False, content="",
                              error="action must be add, rename, summary, remove, move or split")
        if plan and not any(m.get("status") == "current" for m in plan):
            nxt = next((m for m in plan if m.get("status") != "done"), None)
            if nxt:
                nxt["status"] = "current"
        db.set_learning_plan(topic["id"], plan)
        emit_event("learning_plan_updated", {"topic_id": topic["id"]})
        return ToolResult(ok=True, content="Path updated: " + " → ".join(m["title"] for m in plan))

    def set_topic_depth(args: dict) -> ToolResult:
        topic, _m, _sid, bad = _need_topic()
        if bad:
            return bad
        from namma_agent.core.learning import DEPTHS
        depth = str(args.get("depth") or "").lower()
        if depth not in DEPTHS:
            return ToolResult(ok=False, content="", error="depth must be one of " + ", ".join(DEPTHS))
        db._save_topic_fields(topic["id"], depth=depth)
        emit_event("learning_plan_updated", {"topic_id": topic["id"]})
        return ToolResult(ok=True, content=f"Depth set to {depth}: {DEPTHS[depth]}")

    def set_study_pace(args: dict) -> ToolResult:
        topic, _m, _sid, bad = _need_topic()
        if bad:
            return bad
        pace = {k: args.get(k) for k in ("minutes_per_day", "days_per_week", "reminders", "goal_date")
                if args.get(k) is not None}
        if not pace:
            return ToolResult(ok=False, content="", error="give minutes_per_day, days_per_week, "
                                                          "reminders or goal_date")
        meta = db.set_topic_meta(topic["id"], pace={**(db.topic_meta(topic["id"]).get("pace") or {}), **pace})
        emit_event("learning_insights", {"topic_id": topic["id"]})
        return ToolResult(ok=True, content=f"Study pace saved: {json.dumps(meta['pace'])}")

    def remove_teaching_preference(args: dict) -> ToolResult:
        topic, _m, _sid, bad = _need_topic()
        if bad:
            return bad
        prefs = topic.get("preferences") or []
        idx = args.get("index")
        text = str(args.get("text") or "").strip().lower()
        if idx is None and text:
            idx = next((i + 1 for i, p in enumerate(prefs) if text in p.lower()), None)
        try:
            i = int(idx) - 1
        except (TypeError, ValueError):
            i = -1
        if not 0 <= i < len(prefs):
            return ToolResult(ok=False, content="", error="no such preference")
        db.remove_teaching_preference(topic["id"], i)
        emit_event("learning_insights", {"topic_id": topic["id"]})
        return ToolResult(ok=True, content=f"Removed: {prefs[i]}")

    def path_overview(_args: dict) -> ToolResult:
        topic, _m, _sid, bad = _need_topic()
        if bad:
            return bad
        snap = _snapshot(topic)
        prog = topic.get("progress") or {}
        lines = [f"\"{topic['title']}\" — depth {topic.get('depth')}, "
                 f"{prog.get('done', 0)}/{prog.get('total', 0)} modules done."]
        for i, m in enumerate(snap["modules"], 1):
            mast = "" if m["mastery"] is None else f", mastery {m['mastery']:.0%}"
            lines.append(f"{i}. [{m['id']}] {m['title']} — {m['status']}{mast}")
        if topic.get("preferences"):
            lines.append("Preferences: " + "; ".join(f"{i}. {p}" for i, p in
                                                    enumerate(topic["preferences"], 1)))
        if snap.get("pace"):
            lines.append(f"Pace: {json.dumps(snap['pace'])}")
        return ToolResult(ok=True, content="\n".join(lines), data=snap)

    # ── registration ───────────────────────────────────────────────────────
    qprops = {
        "qtype": {"type": "string", "enum": list(lm.QUESTION_TYPES),
                  "description": "single=choose one, multi=choose all that apply, true_false, "
                                 "numeric, fill_blank, ordering=put options in the right order, "
                                 "short / descriptive=explain in words, code=write code"},
        "prompt": {"type": "string", "description": "the question, markdown"},
        "options": {"type": "array", "items": {"type": "string"},
                    "description": "single / multi / ordering: 2–8 options (ordering: in ANY order)"},
        "answer": {"description": "single/true_false: 0-based index; multi: list of indexes; "
                                  "ordering: indexes in the right order; numeric: the number; "
                                  "fill_blank: accepted answers; short/descriptive/code: the key "
                                  "points (or use rubric)"},
        "tolerance": {"type": "number", "description": "numeric: accepted ± error"},
        "rubric": {"type": "string", "description": "short/descriptive/code: what a good answer must contain"},
        "objective": {"type": "string", "description": "the lesson objective id this checks (o1, o2…)"},
        "visual": {"type": "object", "description": "makes it a VISUAL question: {url} of an image "
                                                    "from render_diagram/fetch_image, or {mermaid} code",
                   "properties": {"url": {"type": "string"}, "mermaid": {"type": "string"},
                                  "caption": {"type": "string"}}},
        "code": {"type": "string", "description": "a code snippet the question refers to"},
        "hint": {"type": "string", "description": "a hint the learner can reveal"},
        "explanation": {"type": "string", "description": "why the answer is right (shown after grading)"},
    }
    reg = registry.register
    reg("ask_question",
        "Put a real question card with an answer field in the chat — choose one, choose many, "
        "true/false, number, fill in the blank, put in order, short answer, explain in your words, "
        "or write code; add `visual` (an image url or Mermaid code) for a visual question. The "
        "learner answers in the card; their answer arrives as the next message (objective types "
        "already graded). Ask ONE at a time and end your turn after asking. In a project chat it "
        "asks the user a clarifying question (no answer key needed).",
        {"type": "object", "properties": qprops, "required": ["qtype", "prompt"]}, ask_question)
    reg("grade_answer",
        "Grade the learner's latest short / descriptive / code answer against the rubric: "
        "correct (bool), score 0–1, one-line feedback, and a misconception if the answer revealed one.",
        {"type": "object", "properties": {"correct": {"type": "boolean"}, "score": {"type": "number"},
                                          "feedback": {"type": "string"},
                                          "misconception": {"type": "string"}},
         "required": ["correct"]}, grade_answer)
    reg("give_hint", "Log that you're giving a hint for the open question (a scaffold the learner "
                     "model accounts for), then give it.",
        {"type": "object", "properties": {"hint": {"type": "string"}}, "required": ["hint"]}, give_hint)
    reg("set_lesson_objectives",
        "Set this module's 3–6 concrete, checkable learning objectives (what the learner will be "
        "able to DO). Mastery is tracked per objective from the questions you tag with them.",
        {"type": "object", "properties": {"objectives": {"type": "array", "items": {"type": "string"}}},
         "required": ["objectives"]}, set_lesson_objectives)
    reg("note_misconception",
        "Record a misconception the learner showed (text + the evidence), or mark one resolved "
        "(resolved_id). Open misconceptions are revisited until fixed.",
        {"type": "object", "properties": {"text": {"type": "string"}, "evidence": {"type": "string"},
                                          "resolved_id": {"type": "integer"}}}, note_misconception)
    reg("schedule_review",
        "Put a concept on the spaced-review schedule (Leitner boxes: 1, 2, 4, 8, 16, 32 days). "
        "Pass result true/false after reviewing it to move it up or back.",
        {"type": "object", "properties": {"concept": {"type": "string"}, "result": {"type": "boolean"}},
         "required": ["concept"]}, schedule_review)
    reg("learner_snapshot",
        "The learner model for this topic: mastery per module and objective, accuracy by "
        "question type, confidence calibration, reviews due, open misconceptions, pace.",
        {"type": "object", "properties": {}}, learner_snapshot)
    reg("suggest_next_step",
        "Recommend the learner's next best step (review due, misconception to fix, weakest "
        "objective, format to practise, ready to advance) — also shown to them as chips.",
        {"type": "object", "properties": {}}, suggest_next_step)
    reg("make_flashcards",
        "Make a flip-card deck (front/back) for what was just learned; shown inline and saved to "
        "the topic's study shelf.",
        {"type": "object", "properties": {"title": {"type": "string"}, "cards": {"type": "array", "items": {
            "type": "object", "properties": {"front": {"type": "string"}, "back": {"type": "string"}}}}},
         "required": ["cards"]}, make_flashcards)
    reg("make_cheatsheet",
        "Make a one-page cheat sheet (markdown: key ideas, formulas/syntax, the running example, "
        "pitfalls); shown inline and saved to the study shelf.",
        {"type": "object", "properties": {"title": {"type": "string"}, "markdown": {"type": "string"}},
         "required": ["markdown"]}, make_cheatsheet)
    reg("edit_module",
        "Change ONE thing in the learning path: action add (title, summary, position), rename "
        "(module_id, title), summary (module_id, summary), remove, move (module_id, position "
        "1-based) or split (module_id, into: [titles]).",
        {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["add", "rename", "summary", "remove", "move", "split"]},
            "module_id": {"type": "string"}, "title": {"type": "string"}, "summary": {"type": "string"},
            "position": {"type": "integer"}, "into": {"type": "array", "items": {"type": "string"}}},
         "required": ["action"]}, edit_module)
    reg("set_topic_depth", "Change the topic's target depth: curious, solid, deep or expert.",
        {"type": "object", "properties": {"depth": {"type": "string",
                                                    "enum": ["curious", "solid", "deep", "expert"]}},
         "required": ["depth"]}, set_topic_depth)
    reg("set_study_pace",
        "Save the learner's study pace: minutes_per_day, days_per_week, reminders (bool), goal_date.",
        {"type": "object", "properties": {"minutes_per_day": {"type": "integer"},
                                          "days_per_week": {"type": "integer"},
                                          "reminders": {"type": "boolean"},
                                          "goal_date": {"type": "string"}}}, set_study_pace)
    reg("remove_teaching_preference",
        "Remove a standing teaching preference by its 1-based index or matching text.",
        {"type": "object", "properties": {"index": {"type": "integer"}, "text": {"type": "string"}}},
        remove_teaching_preference)
    reg("path_overview",
        "The whole path: modules with status and mastery, depth, preferences and pace.",
        {"type": "object", "properties": {}}, path_overview)
