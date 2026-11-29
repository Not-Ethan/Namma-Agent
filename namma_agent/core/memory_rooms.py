"""Storage for the locked rooms (Phase 12 Learning Room, Phase 13 Projects).

Mixed into :class:`namma_agent.core.memory.Database`. Tables (created in
``memory._SCHEMA``):

* ``learning_lessons``   — per module: the lesson state the learning behaviour
  tree drives (phase, objectives with BKT mastery, the open question, counters).
* ``learning_questions`` — every question the teacher posed (full spec, so the
  card re-renders and grades identically after a reload).
* ``learning_attempts``  — every answer: response, grade, confidence, time.
* ``learning_reviews``   — Leitner spaced-review cards per concept.
* ``learning_misconceptions`` — misconceptions the teacher diagnosed.
* ``projects.workspace`` / ``projects.agent`` — a project's folder and its
  coding-agent settings (build/plan, test/lint commands).
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

ROOMS_SCHEMA = """
CREATE TABLE IF NOT EXISTS learning_lessons (
    topic_id     TEXT NOT NULL,
    module_id    TEXT NOT NULL,
    state        TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (topic_id, module_id)
);
CREATE TABLE IF NOT EXISTS learning_questions (
    id           TEXT PRIMARY KEY,
    topic_id     TEXT,
    module_id    TEXT,
    session_id   TEXT,
    spec         TEXT NOT NULL,
    status       TEXT DEFAULT 'open',
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_attempts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id     TEXT,
    module_id    TEXT,
    question_id  TEXT,
    qtype        TEXT,
    objective    TEXT,
    response     TEXT,
    correct      INTEGER,
    score        REAL,
    confidence   TEXT,
    elapsed_ms   INTEGER,
    hinted       INTEGER DEFAULT 0,
    feedback     TEXT,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_reviews (
    topic_id     TEXT NOT NULL,
    concept      TEXT NOT NULL,
    module_id    TEXT,
    box          INTEGER DEFAULT 1,
    due_at       TEXT NOT NULL,
    last_result  INTEGER,
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (topic_id, concept)
);
CREATE TABLE IF NOT EXISTS learning_misconceptions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id     TEXT NOT NULL,
    module_id    TEXT,
    text         TEXT NOT NULL,
    evidence     TEXT,
    resolved     INTEGER DEFAULT 0,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_lesson_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id     TEXT NOT NULL,
    module_id    TEXT NOT NULL,
    at           TEXT NOT NULL,
    state        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lesson_history ON learning_lesson_history(topic_id, module_id, at);
CREATE INDEX IF NOT EXISTS idx_attempts_topic ON learning_attempts(topic_id, id);
CREATE INDEX IF NOT EXISTS idx_questions_session ON learning_questions(session_id);
"""

ROOMS_MIGRATIONS = [
    "ALTER TABLE projects ADD COLUMN workspace TEXT",
    "ALTER TABLE projects ADD COLUMN agent TEXT",
    # Inline artifacts (flashcard decks, cheat sheets) keep their content here.
    "ALTER TABLE learning_artifacts ADD COLUMN data TEXT",
]


_clock_lock = threading.Lock()
_last_stamp: Optional[datetime] = None


def _now() -> str:
    """UTC ISO timestamp, strictly increasing within the process.

    Lesson rewinds compare these ("recorded after the snapshot"). Windows clocks before
    Python 3.13 tick in ~15 ms steps, so a snapshot and the answer graded right after it
    got the same stamp and the answer survived a rewind (CI, 2026-11-29). A repeat is
    bumped by a microsecond, which keeps every ordering by time correct.
    """
    global _last_stamp
    with _clock_lock:
        now = datetime.now(timezone.utc)
        if _last_stamp is not None and now <= _last_stamp:
            now = _last_stamp + timedelta(microseconds=1)
        _last_stamp = now
    return now.isoformat()


def blank_lesson() -> dict:
    return {"phase": "warmup", "objectives": [], "open_question": None,
            "turns": 0, "visuals": 0, "checks": 0, "correct": 0, "streak": 0,
            "hints": 0, "gate_asked": False}


class RoomsStoreMixin:
    """Learning Room + Projects storage (needs ``self.conn`` and ``self._lock``)."""

    # -- lessons -----------------------------------------------------------

    def get_lesson(self, topic_id: str, module_id: str) -> dict:
        with self._lock:
            row = self.conn.execute(
                "SELECT state FROM learning_lessons WHERE topic_id=? AND module_id=?",
                (topic_id, module_id or "")).fetchone()
        state = blank_lesson()
        if row:
            try:
                state.update(json.loads(row[0]) or {})
            except ValueError:
                pass
        return state

    def save_lesson(self, topic_id: str, module_id: str, state: dict) -> dict:
        with self._lock:
            self.conn.execute(
                "INSERT INTO learning_lessons (topic_id, module_id, state, updated_at) "
                "VALUES (?,?,?,?) ON CONFLICT(topic_id, module_id) DO UPDATE SET "
                "state=excluded.state, updated_at=excluded.updated_at",
                (topic_id, module_id or "", json.dumps(state), _now()))
            self.conn.commit()
        return state

    def list_lessons(self, topic_id: str) -> dict:
        with self._lock:
            rows = self.conn.execute(
                "SELECT module_id, state FROM learning_lessons WHERE topic_id=?",
                (topic_id,)).fetchall()
        out = {}
        for mid, raw in rows:
            try:
                out[mid] = {**blank_lesson(), **(json.loads(raw) or {})}
            except ValueError:
                continue
        return out

    # -- questions & attempts ---------------------------------------------

    def add_question(self, spec: dict, *, topic_id: str = "", module_id: str = "",
                     session_id: str = "") -> str:
        qid = "q" + uuid.uuid4().hex[:10]
        with self._lock:
            self.conn.execute(
                "INSERT INTO learning_questions (id, topic_id, module_id, session_id, spec, "
                "status, created_at) VALUES (?,?,?,?,?,?,?)",
                (qid, topic_id or None, module_id or None, session_id or None,
                 json.dumps(spec), "open", _now()))
            self.conn.commit()
        return qid

    def get_question(self, qid: str) -> Optional[dict]:
        with self._lock:
            row = self.conn.execute(
                "SELECT id, topic_id, module_id, session_id, spec, status, created_at "
                "FROM learning_questions WHERE id=?", (qid,)).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["spec"] = json.loads(d["spec"])
        except ValueError:
            d["spec"] = {}
        return d

    def set_question_status(self, qid: str, status: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE learning_questions SET status=? WHERE id=?", (status, qid))
            self.conn.commit()

    def add_attempt(self, *, topic_id: str, module_id: str, question_id: str, qtype: str,
                    objective: str = "", response=None, correct=None, score=None,
                    confidence: str = "", elapsed_ms: int = 0, hinted: bool = False,
                    feedback: str = "") -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO learning_attempts (topic_id, module_id, question_id, qtype, "
                "objective, response, correct, score, confidence, elapsed_ms, hinted, feedback, "
                "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (topic_id, module_id, question_id, qtype, objective,
                 json.dumps(response), None if correct is None else int(bool(correct)),
                 score, confidence or None, int(elapsed_ms or 0), int(bool(hinted)),
                 feedback or None, _now()))
            self.conn.commit()
            return int(cur.lastrowid)

    def grade_attempt(self, attempt_id: int, correct: bool, score: float, feedback: str = "") -> None:
        """Teacher-graded types: the model's verdict lands on the attempt row."""
        with self._lock:
            self.conn.execute(
                "UPDATE learning_attempts SET correct=?, score=?, feedback=? WHERE id=?",
                (int(bool(correct)), float(score), feedback or None, int(attempt_id)))
            self.conn.commit()

    def list_attempts(self, topic_id: str, limit: int = 500) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM learning_attempts WHERE topic_id=? ORDER BY id DESC LIMIT ?",
                (topic_id, int(limit))).fetchall()
        out = []
        for r in rows[::-1]:
            d = dict(r)
            try:
                d["response"] = json.loads(d.get("response") or "null")
            except ValueError:
                pass
            d["correct"] = None if d.get("correct") is None else bool(d["correct"])
            d["hinted"] = bool(d.get("hinted"))
            out.append(d)
        return out

    def ungraded_attempt(self, topic_id: str, module_id: str) -> Optional[dict]:
        """The newest teacher-graded answer still waiting for the model's verdict."""
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM learning_attempts WHERE topic_id=? AND module_id=? AND correct IS NULL "
                "ORDER BY id DESC LIMIT 1", (topic_id, module_id)).fetchone()
        return dict(row) if row else None

    def session_questions(self, session_id: str) -> dict:
        """``{question_id: {status, attempt}}`` for a chat — lets cards restore their
        answered/graded state on reload."""
        with self._lock:
            qs = self.conn.execute(
                "SELECT id, status FROM learning_questions WHERE session_id=?",
                (session_id,)).fetchall()
            out = {}
            for qid, status in qs:
                att = self.conn.execute(
                    "SELECT response, correct, score, feedback, confidence FROM learning_attempts "
                    "WHERE question_id=? ORDER BY id DESC LIMIT 1", (qid,)).fetchone()
                entry = {"status": status}
                if att:
                    try:
                        resp = json.loads(att[0] or "null")
                    except ValueError:
                        resp = att[0]
                    entry["attempt"] = {"response": resp,
                                        "correct": None if att[1] is None else bool(att[1]),
                                        "score": att[2], "feedback": att[3], "confidence": att[4]}
                out[qid] = entry
        return out

    # -- spaced review -----------------------------------------------------

    def upsert_review(self, topic_id: str, concept: str, box: int, due_at: str,
                      last_result: Optional[bool] = None, module_id: str = "") -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO learning_reviews (topic_id, concept, module_id, box, due_at, "
                "last_result, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT(topic_id, concept) "
                "DO UPDATE SET box=excluded.box, due_at=excluded.due_at, "
                "last_result=excluded.last_result, updated_at=excluded.updated_at",
                (topic_id, concept.strip()[:200], module_id or None, int(box), due_at,
                 None if last_result is None else int(bool(last_result)), _now()))
            self.conn.commit()

    def get_review(self, topic_id: str, concept: str) -> Optional[dict]:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM learning_reviews WHERE topic_id=? AND concept=?",
                (topic_id, concept.strip()[:200])).fetchone()
        return dict(row) if row else None

    def list_reviews(self, topic_id: str) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM learning_reviews WHERE topic_id=? ORDER BY due_at",
                (topic_id,)).fetchall()
        return [dict(r) for r in rows]

    # -- misconceptions ----------------------------------------------------

    def add_misconception(self, topic_id: str, text: str, module_id: str = "",
                          evidence: str = "") -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO learning_misconceptions (topic_id, module_id, text, evidence, "
                "created_at) VALUES (?,?,?,?,?)",
                (topic_id, module_id or None, text.strip()[:400], evidence.strip()[:600] or None,
                 _now()))
            self.conn.commit()
            return int(cur.lastrowid)

    def resolve_misconception(self, topic_id: str, mid: int) -> bool:
        with self._lock:
            cur = self.conn.execute(
                "UPDATE learning_misconceptions SET resolved=1 WHERE topic_id=? AND id=?",
                (topic_id, int(mid)))
            self.conn.commit()
        return cur.rowcount > 0

    def list_misconceptions(self, topic_id: str) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM learning_misconceptions WHERE topic_id=? ORDER BY id",
                (topic_id,)).fetchall()
        return [{**dict(r), "resolved": bool(r["resolved"])} for r in rows]

    def delete_room_learning_rows(self, topic_id: str) -> None:
        with self._lock:
            for table in ("learning_lessons", "learning_questions", "learning_attempts",
                          "learning_reviews", "learning_misconceptions", "learning_lesson_history"):
                self.conn.execute(f"DELETE FROM {table} WHERE topic_id=?", (topic_id,))
            self.conn.commit()

    # -- rewind (regenerate / edit in a lesson) -------------------------------
    # Owner report 2026-11-28: after a regenerate the lesson kept the deleted
    # reply's side effects — the answered card stayed "answered" (so the re-sent
    # answer was "already counted") and the deleted reply's question stayed open,
    # invisible. Each lesson turn snapshots the lesson first; a rewind restores
    # the snapshot taken just before the earliest deleted turn and removes the
    # questions, answers and misconceptions recorded after it.

    def snapshot_lesson(self, topic_id: str, module_id: str, state: dict) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO learning_lesson_history (topic_id, module_id, at, state) VALUES (?,?,?,?)",
                (topic_id, module_id, _now(), json.dumps(state)))
            # keep the last 60 per module
            self.conn.execute(
                "DELETE FROM learning_lesson_history WHERE topic_id=? AND module_id=? AND id NOT IN "
                "(SELECT id FROM learning_lesson_history WHERE topic_id=? AND module_id=? "
                "ORDER BY id DESC LIMIT 60)", (topic_id, module_id, topic_id, module_id))
            self.conn.commit()

    def turn_created_at(self, session_id: str, turn_id: int) -> Optional[str]:
        with self._lock:
            row = self.conn.execute("SELECT created_at FROM turns WHERE session_id=? AND id=?",
                                    (session_id, int(turn_id))).fetchone()
        return row[0] if row else None

    def rewind_learning(self, session_id: str, since: str) -> bool:
        """Undo a lesson's side effects from ``since`` (the created_at of the earliest
        deleted turn) onwards. Returns True when a snapshot was restored."""
        if not since:
            return False
        try:
            topic = self.get_topic_by_session(session_id)
        except Exception:  # noqa: BLE001
            topic = None
        module = next((m for m in (topic or {}).get("plan") or []
                       if m.get("session_id") == session_id), None)
        if not topic or not module:
            return False
        tid, mid = topic["id"], module["id"]
        with self._lock:
            snap = self.conn.execute(
                "SELECT id, at, state FROM learning_lesson_history WHERE topic_id=? AND module_id=? "
                "AND at <= ? ORDER BY id DESC LIMIT 1", (tid, mid, since)).fetchone()
            if not snap:
                return False
            at = snap["at"]
            self.conn.execute("DELETE FROM learning_questions WHERE session_id=? AND created_at > ?",
                              (session_id, at))
            self.conn.execute("DELETE FROM learning_attempts WHERE topic_id=? AND module_id=? "
                              "AND created_at > ?", (tid, mid, at))
            self.conn.execute("DELETE FROM learning_misconceptions WHERE topic_id=? AND module_id=? "
                              "AND created_at > ?", (tid, mid, at))
            # a card whose answer was just removed is open again
            self.conn.execute(
                "UPDATE learning_questions SET status='open' WHERE session_id=? AND status='answered' "
                "AND id NOT IN (SELECT question_id FROM learning_attempts WHERE question_id IS NOT NULL)",
                (session_id,))
            self.conn.execute("DELETE FROM learning_lesson_history WHERE topic_id=? AND module_id=? "
                              "AND id >= ?", (tid, mid, snap["id"]))
            self.conn.commit()
        try:
            state = json.loads(snap["state"]) or {}
        except ValueError:
            state = {}
        self.save_lesson(tid, mid, state)
        return True

    # -- the doubt desk (a side chat per module, Phase 12) -------------------
    # Its own row ("<module>#doubts"), never the lesson's, so a doubt asked while a
    # lesson turn is running can't race the lesson state.

    def _doubt_row(self, topic_id: str, module_id: str) -> dict:
        return self.get_lesson(topic_id, f"{module_id}#doubts")

    def doubt_session(self, topic_id: str, module_id: str) -> str:
        """The module's doubt-desk session, created on first use."""
        row = self._doubt_row(topic_id, module_id)
        sid = row.get("session") or ""
        if sid and self.get_session(sid):
            return sid
        sid = self.create_session_in(kind="doubt")
        with self._lock:
            self.conn.execute("UPDATE sessions SET meta=? WHERE id=?",
                              (json.dumps({"topic_id": topic_id, "module_id": module_id}), sid))
            self.conn.commit()
        self.save_lesson(topic_id, f"{module_id}#doubts",
                         {"session": sid, "doubts": row.get("doubts") or []})
        return sid

    def doubt_scope(self, session_id: str) -> tuple[Optional[dict], Optional[dict]]:
        """(topic, module) a doubt-desk session belongs to."""
        sess = self.get_session(session_id) or {}
        if (sess.get("kind") or "") != "doubt":
            return None, None
        try:
            meta = json.loads(sess.get("meta") or "{}") or {}
        except ValueError:
            return None, None
        topic = self.get_learning_topic(meta.get("topic_id") or "")
        module = next((m for m in (topic or {}).get("plan") or []
                       if m.get("id") == meta.get("module_id")), None)
        return topic, module

    def add_doubt(self, topic_id: str, module_id: str, text: str) -> None:
        row = self._doubt_row(topic_id, module_id)
        doubts = [*(row.get("doubts") or []), {"text": text.strip()[:300], "at": _now()}][-12:]
        self.save_lesson(topic_id, f"{module_id}#doubts",
                         {"session": row.get("session") or "", "doubts": doubts})

    def module_doubts(self, topic_id: str, module_id: str) -> list[dict]:
        return list(self._doubt_row(topic_id, module_id).get("doubts") or [])

    def doubt_session_ids(self, topic_id: str) -> list[str]:
        return [st.get("session") for mid, st in self.list_lessons(topic_id).items()
                if mid.endswith("#doubts") and st.get("session")]

    # -- inline artifacts + topic meta --------------------------------------

    def add_inline_artifact(self, topic_id: str, kind: str, title: str, data: dict,
                            module_id: str = "") -> str:
        aid = uuid.uuid4().hex[:12]
        with self._lock:
            self.conn.execute(
                "INSERT INTO learning_artifacts (topic_id, module_id, kind, title, url, data, "
                "created_at) VALUES (?,?,?,?,?,?,?)",
                (topic_id, module_id or None, kind, title, f"inline:{kind}:{aid}",
                 json.dumps(data), _now()))
            self.conn.commit()
        return aid

    def list_artifacts_full(self, topic_id: str) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT kind, title, url, module_id, data, created_at FROM learning_artifacts "
                "WHERE topic_id=? ORDER BY id", (topic_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["data"] = json.loads(d["data"]) if d.get("data") else None
            except ValueError:
                d["data"] = None
            out.append(d)
        return out

    def topic_meta(self, topic_id: str) -> dict:
        """Topic-wide settings that aren't columns (study pace, …)."""
        st = self.get_lesson(topic_id, "_topic")
        return st.get("meta") or {}

    def set_topic_meta(self, topic_id: str, **fields) -> dict:
        st = self.get_lesson(topic_id, "_topic")
        meta = {**(st.get("meta") or {}), **{k: v for k, v in fields.items() if v is not None}}
        self.save_lesson(topic_id, "_topic", {"meta": meta})
        return meta

    # -- project workspace + agent settings --------------------------------

    def set_project_workspace(self, project_id: str, workspace: str) -> Optional[dict]:
        with self._lock:
            self.conn.execute("UPDATE projects SET workspace=?, updated_at=? WHERE id=?",
                              (workspace or None, _now(), project_id))
            self.conn.commit()
        return self.get_project(project_id)

    def project_agent(self, project_id: str) -> dict:
        with self._lock:
            row = self.conn.execute("SELECT workspace, agent FROM projects WHERE id=?",
                                    (project_id,)).fetchone()
        if not row:
            return {}
        try:
            agent = json.loads(row[1] or "{}") or {}
        except ValueError:
            agent = {}
        return {"workspace": row[0] or "", **agent}

    def set_project_agent(self, project_id: str, **fields) -> dict:
        cur = self.project_agent(project_id)
        cur.pop("workspace", None)
        for k, v in fields.items():
            if v is None:
                continue
            cur[k] = v
        with self._lock:
            self.conn.execute("UPDATE projects SET agent=?, updated_at=? WHERE id=?",
                              (json.dumps(cur), _now(), project_id))
            self.conn.commit()
        return self.project_agent(project_id)
