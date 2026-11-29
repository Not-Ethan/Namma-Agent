"""HTTP routes for the locked rooms (Phases 12–13): the room catalogue, the
Learning Room studio (learner model + study shelf), and the Projects coding
agent (workspace, check commands, session changes with diff + revert).

Kept out of server/api.py, which is already the largest module in the app.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException


def room_info(service, session_id: str) -> dict:
    """``{room, questions}`` for a chat: which room agent owns it and the state
    of its question cards (answered / graded) so cards restore on reload."""
    from namma_agent.core import rooms
    rid = rooms.resolve(service.db, session_id, "")
    if not rid:
        return {"room": None}
    a = rooms.agent(rid) or {}
    out = {"room": {"id": rid, "role": a.get("role"), "title": a.get("title"),
                    "room": a.get("room"), "emblem": a.get("emblem"),
                    "description": a.get("description")}}
    try:
        out["questions"] = service.db.session_questions(session_id)
        # An answered, graded card may show the right answer (and why) again
        # after a reload — never before the learner has answered.
        from namma_agent.core import learning_model as lm
        for qid, entry in out["questions"].items():
            att = entry.get("attempt") or {}
            if entry.get("status") != "answered" or att.get("correct") is None:
                continue
            row = service.db.get_question(qid) or {}
            spec = row.get("spec") or {}
            g = lm.grade(spec, att.get("response"))
            if g.get("graded"):
                att["expected"] = g["expected"]
            if spec.get("explanation"):
                att["explanation"] = spec["explanation"]
    except Exception:  # noqa: BLE001
        out["questions"] = {}
    if a.get("room") == "learning":
        try:
            topic = service.db.get_topic_by_session(session_id)
            module = next((m for m in (topic or {}).get("plan") or []
                           if m.get("session_id") == session_id), None)
            if topic and module:
                out["lesson"] = service.db.get_lesson(topic["id"], module["id"])
        except Exception:  # noqa: BLE001
            pass
    return out


def register_rooms_routes(app: FastAPI, service) -> None:
    from namma_agent.core import learning_model as lm
    from namma_agent.core import rooms

    @app.get("/api/rooms/catalog")
    def rooms_catalog():
        return rooms.catalog(service.registry)

    # -- Learning Room studio ------------------------------------------------

    @app.get("/api/learning/{topic_id}/studio")
    def learning_studio(topic_id: str):
        topic = service.db.get_learning_topic(topic_id)
        if not topic:
            raise HTTPException(status_code=404, detail="no such topic")
        snap_fn = getattr(service.registry, "learning_snapshot", None)
        snap = snap_fn(topic) if callable(snap_fn) else {}
        objectives = [o for m in snap.get("modules", []) for o in m.get("objectives", [])]
        suggestions = lm.next_steps(
            objectives=[o for o in snap.get("objectives", [])],
            due=snap.get("reviews_due", []), misconceptions=snap.get("misconceptions", []),
            stats=snap.get("stats", {}))
        shelf = [a for a in service.db.list_artifacts_full(topic_id)]
        return {"stats": snap.get("stats", {}), "modules": snap.get("modules", []),
                "objectives": objectives, "reviews": snap.get("reviews", []),
                "reviews_due": snap.get("reviews_due", []),
                "misconceptions": snap.get("misconceptions", []),
                "pace": snap.get("pace"), "suggestions": suggestions,
                "attempts": service.db.list_attempts(topic_id, limit=60),
                "shelf": shelf}

    @app.post("/api/learning/{topic_id}/module/{module_id}/doubts")
    def open_doubt_desk(topic_id: str, module_id: str):
        """The module's side doubt chat (Interpres), created on first use."""
        topic = service.db.get_learning_topic(topic_id)
        if not topic or not any(m.get("id") == module_id for m in topic.get("plan") or []):
            raise HTTPException(status_code=404, detail="no such module")
        return {"session_id": service.db.doubt_session(topic_id, module_id),
                "doubts": service.db.module_doubts(topic_id, module_id)}

    @app.post("/api/learning/{topic_id}/misconceptions/{mid}/resolve")
    def resolve_misconception(topic_id: str, mid: int):
        return {"ok": service.db.resolve_misconception(topic_id, mid)}

    # -- Projects coding agent ------------------------------------------------

    def _project(pid: str) -> dict:
        p = service.db.get_project(pid)
        if not p:
            raise HTTPException(status_code=404, detail="no such project")
        return p

    @app.get("/api/projects/{project_id}/agent")
    def project_agent(project_id: str):
        from namma_agent.core.coding_tools import detect_stack, instructions_file
        from namma_agent.core.coding_tree import _git_brief
        _project(project_id)
        agent = service.db.project_agent(project_id)
        ws = agent.get("workspace") or ""
        info = {"stack": [], "checks": {}, "git": False}
        git = None
        agents_md = None
        if ws and Path(ws).is_dir():
            info = detect_stack(ws)
            if info["git"]:
                branch, dirty = _git_brief(ws)
                git = {"branch": branch, "changed": dirty}
            f = instructions_file(ws)
            agents_md = f.name if f else None
        return {"workspace": ws, "exists": bool(ws and Path(ws).is_dir()),
                "stack": info["stack"], "detected_checks": info["checks"],
                "checks": agent.get("checks") or {}, "git": git, "agents_md": agents_md,
                "last_plan": agent.get("last_plan"),
                "agents": [a for a in rooms.catalog(service.registry)["agents"]
                           if a["room"] == "projects"],
                "crew": rooms.catalog(service.registry)["crew"]}

    @app.post("/api/projects/{project_id}/agent")
    def set_project_agent(project_id: str, body: dict):
        _project(project_id)
        if "workspace" in body:
            ws = str(body.get("workspace") or "").strip().strip('"')
            if ws and not Path(ws).expanduser().is_dir():
                raise HTTPException(status_code=400, detail=f"folder not found: {ws}")
            service.db.set_project_workspace(project_id, str(Path(ws).expanduser().resolve()) if ws else "")
        if isinstance(body.get("checks"), dict):
            checks = {k: str(v).strip() for k, v in body["checks"].items()
                      if k in ("test", "lint", "types") and str(v or "").strip()}
            service.db.set_project_agent(project_id, checks=checks)
        return project_agent(project_id)

    @app.get("/api/sessions/{session_id}/changes")
    def session_changes(session_id: str):
        from namma_agent.core.coding_tools import change_diffs
        return {"changes": change_diffs(session_id)}

    @app.post("/api/sessions/{session_id}/changes/revert")
    def revert_session_change(session_id: str, body: dict):
        from namma_agent.core.coding_tools import revert_change
        path = str(body.get("path") or "")
        if not path:
            raise HTTPException(status_code=400, detail="path is required")
        return revert_change(session_id, path)
