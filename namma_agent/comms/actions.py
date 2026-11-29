"""What a chat channel can do beyond plain turns (Phase 8 Telegram revamp).

:class:`ChannelActions` is a thin facade over the service, so every messenger
bridge — Telegram, Signal, Discord, Slack, WhatsApp, the console — can reach
chats, Projects, the Learning Room, personas, memory, automations and device
pairing with the same commands the app has. Each method returns plain data;
bridges decide how to present it.
"""
from __future__ import annotations

from typing import Optional

BUILD_PATH_PROMPT = (
    "[build path] Design the complete learning path for this topic now at the target depth and call "
    "set_learning_plan with 5–9 focused modules (each a title + a one-line summary). "
    "Do not teach a module yet — just create the path, then reply with one short sentence.")

DEPTHS = ("curious", "solid", "deep", "expert")


class ChannelActions:
    def __init__(self, service):
        self.svc = service

    @property
    def db(self):
        return self.svc.db

    # -- chats -------------------------------------------------------------

    def recent_chats(self, limit: int = 8) -> list[dict]:
        rows = self.db.list_sessions(project_id="") or []
        return [{"id": r["id"], "title": (r.get("title") or "").strip() or "Untitled chat",
                 "updated_at": r.get("updated_at", "")} for r in rows[:limit]]

    def session_label(self, session_id: str) -> str:
        meta = self.db.get_session(session_id) or {}
        return (meta.get("title") or "").strip() or "Untitled chat"

    # -- projects ----------------------------------------------------------

    def projects(self) -> list[dict]:
        return [{"id": p["id"], "name": p["name"], "chats": p.get("chat_count", 0),
                 "description": p.get("description") or ""} for p in (self.db.list_projects() or [])]

    def create_project(self, name: str, description: str = "") -> dict:
        return self.db.create_project(name.strip()[:80], description)

    def project(self, project_id: str) -> Optional[dict]:
        return self.db.get_project(project_id)

    def project_session(self, project_id: str, fresh: bool = False) -> str:
        """The project's most recent chat, or a new one."""
        if not fresh:
            rows = self.db.list_sessions(project_id=project_id) or []
            if rows:
                return rows[0]["id"]
        sid = self.db.create_session_in(project_id=project_id)
        summarize = getattr(self.svc, "summarize_project_sessions", None)
        if callable(summarize):
            import threading
            threading.Thread(target=summarize, args=(project_id,), daemon=True).start()
        return sid

    def add_project_note(self, project_id: str, text: str) -> None:
        self.db.add_scope_memory("project", project_id, text)

    # -- learning room -----------------------------------------------------

    def topics(self) -> list[dict]:
        out = []
        for t in self.db.list_learning_topics() or []:
            prog = t.get("progress") or {}
            out.append({"id": t["id"], "title": t["title"], "depth": t.get("depth", ""),
                        "done": prog.get("done", 0), "total": prog.get("total", 0)})
        return out

    def topic(self, topic_id: str) -> Optional[dict]:
        return self.db.get_learning_topic(topic_id)

    def create_topic(self, title: str, depth: str = "solid") -> dict:
        depth = depth if depth in DEPTHS else "solid"
        return self.db.create_learning_topic(title.strip()[:120], depth)

    def current_module(self, topic: dict) -> Optional[dict]:
        plan = topic.get("plan") or []
        cur = (topic.get("progress") or {}).get("current_module")
        return next((m for m in plan if m.get("id") == cur), None) or \
            next((m for m in plan if (m.get("status") or "todo") != "done"), None)

    def module_session(self, topic_id: str, module_id: str) -> Optional[str]:
        sid = self.db.module_session(topic_id, module_id)
        if sid and not self.db.session_turns(sid):
            topic = self.db.get_learning_topic(topic_id)
            module = next((m for m in (topic or {}).get("plan") or [] if m.get("id") == module_id), None)
            try:
                from namma_agent.server.api import _module_intro
                self.db.add_turn(sid, "assistant", _module_intro(topic, module))
            except Exception:  # noqa: BLE001 — the intro is a nicety
                pass
        return sid

    def path_session(self, topic_id: str) -> Optional[str]:
        topic = self.db.get_learning_topic(topic_id)
        return topic["session_id"] if topic else None

    # -- personas ----------------------------------------------------------

    def personas(self) -> tuple[list[dict], str]:
        from namma_agent.config import assistant_name
        from namma_agent.core.persona import list_personas
        return list_personas(assistant_name(self.svc.config)), self.svc.persona.id

    def set_persona(self, persona_id: str) -> str:
        from namma_agent.config import update_config
        self.svc.set_persona(persona_id)
        update_config({"persona": persona_id})
        personas, _ = self.personas()
        return next((p["name"] for p in personas if p["id"] == persona_id), persona_id)

    # -- memory ------------------------------------------------------------

    def recall(self, query: str, k: int = 6) -> list[dict]:
        res = self.svc.memory_recall(query, k=k)
        return res.get("results") or [] if res.get("ok") else []

    def remember(self, text: str) -> dict:
        return self.svc.memory_remember(text)

    # -- automations / status ------------------------------------------------

    def routines(self) -> list[dict]:
        return self.svc.list_routines() or []

    def watchers(self) -> list[dict]:
        return self.svc.list_watchers() or []

    def run_routine(self, routine_id: int) -> Optional[str]:
        return self.svc.run_routine_now(routine_id)

    def status_text(self) -> str:
        from namma_agent.config import assistant_name
        from namma_agent.version import __version__
        info = self.svc.info() or {}
        bg = {}
        try:
            bg = self.svc.background_status() or {}
        except Exception:  # noqa: BLE001
            pass
        r = bg.get("routines") or {}
        w = bg.get("watchers") or {}
        usage = (bg.get("usage") or {}).get("total") or {}
        lines = [f"**{assistant_name(self.svc.config)}** · v{__version__}",
                 f"Model: {info.get('model') or '?'}",
                 f"Persona: {self.svc.persona.name}",
                 f"Routines: {r.get('enabled', 0)}/{r.get('total', 0)} on · Watchers: {w.get('enabled', 0)}/{w.get('total', 0)} on"]
        if usage:
            lines.append(f"Usage: {usage.get('turns', 0)} turns · {usage.get('tokens', 0):,} tokens")
        try:
            lines.append(f"Linked devices: {self.svc.devices.count()}")
        except Exception:  # noqa: BLE001
            pass
        return "\n".join(lines)

    # -- linked devices ------------------------------------------------------

    def pairing(self) -> dict:
        """Mint a pairing code for a phone / another desktop."""
        from namma_agent.core.devices import gateway_urls, pairing_link, pairing_qr_link
        code = self.svc.devices.create_code("Telegram")
        urls = gateway_urls(self.svc.config)
        best = urls["best"]
        link = pairing_link(best, code["code"]) if best else ""
        qr_link = pairing_qr_link(best, code["code"]) if best else ""
        return {**code, "url": best, "link": link, "qr_link": qr_link, "urls": urls}

    def devices(self) -> list[dict]:
        return self.svc.devices.list()

    # -- export --------------------------------------------------------------

    def export_chat(self, session_id: str) -> Optional[tuple[str, bytes]]:
        from namma_agent.config import assistant_name
        from namma_agent.core.chat_export import build_chat_zip
        meta = self.db.get_session(session_id)
        if not meta:
            return None
        return build_chat_zip(self.db.session_turns(session_id), meta, assistant_name(self.svc.config))
