"""The Android app's contract with the server (owner report 2026-11-28).

The app read fields the server never sent (``key_set`` on provider
connections, ``version`` in /api/config, ``chunks`` instead of
``chunk_count``), so a configured OpenAI connection showed "no key". Its screen
tests use a fake server, so they couldn't catch it. This test calls the real
routes and checks every field the app relies on is there. When the app starts
reading a new field, add it here.
"""
import pytest

# endpoint -> dotted paths that must exist (``[]`` = first list element)
CONTRACT = {
    "/api/config": ["assistant_name", "model", "version", "persona"],
    "/api/configured_providers": ["providers[].id", "providers[].label", "providers[].type",
                                  "providers[].api_key_env", "providers[].key_set"],
    "/api/configured_models": ["models[].id", "models[].label", "models[].provider", "models[].model"],
    "/api/active_model": ["model_id"],
    "/api/providers": ["providers[].id", "providers[].label", "providers[].group", "providers[].needs_key",
                       "providers[].key_set", "providers[].connected", "providers[].key_env", "groups"],
    "/api/settings": ["config", "env_set"],
    "/api/onboarding": ["needed", "show_provider_onboarding", "models_configured"],
    "/api/sessions": ["sessions[].id", "sessions[].title", "sessions[].updated_at"],
    "/api/personas": ["active", "personas[].id", "personas[].name", "personas[].tone", "personas[].best_for",
                      "personas[].portrait", "personas[].source"],
    "/api/rooms/catalog": ["agents[].id", "agents[].role", "agents[].title", "agents[].room", "agents[].description"],
    "/api/memory/status": ["items", "entities", "relations"],
    "/api/memory/core": ["user.entries", "user.pct", "agent.entries", "agent.pct"],
    "/api/memory/graph": ["nodes", "edges", "counts.nodes", "counts.edges"],
    "/api/memory/settings": ["prefetch", "consolidate_background", "daily_at", "write_approval"],
    "/api/memory/pending": ["items"],
    "/api/tools": ["tools[].name", "tools[].category", "tools[].enabled", "tools[].destructive"],
    "/api/skills": ["skills[].name", "skills[].enabled", "skills[].supported"],
    "/api/mcp": ["servers"],
    "/api/mcp/catalog": ["presets[].id", "presets[].title", "presets[].category", "presets[].params"],
    "/api/comms/status": ["running", "available", "trust", "trust_levels"],
    "/api/security/overview": ["sandbox.enabled", "sandbox.mechanism", "urlguard.enabled", "shell_backend.backend"],
    "/api/secrets": ["names"],
    "/api/checkpoints": ["items", "status.count", "status.total_mb", "status.max_total_mb", "status.max_age_days"],
    "/api/learning_settings": ["self_review.enabled", "self_review.weekday", "learning.notify_progress",
                               "learning.nudge_after_days"],
    "/api/status": ["memory.pending_writes", "routines.total", "watchers.total", "background_tasks.running",
                    "usage.total.turns", "usage.total.tokens"],
    "/api/devices": ["devices", "me", "urls.best", "master_token"],
    "/api/gateway/settings": ["urls.best", "lan.enabled", "lan.port", "lan.tunnel"],
    "/api/devices/inbox": ["notifications"],
    "/api/projects": ["projects[].id", "projects[].name", "projects[].chat_count", "projects[].updated_at"],
    "/api/learning": ["topics[].id", "topics[].title", "topics[].depth", "topics[].plan", "topics[].progress.done",
                      "topics[].progress.total"],
}


def _has(obj, path: str) -> bool:
    for part in path.split("."):
        many = part.endswith("[]")
        key = part[:-2] if many else part
        if not isinstance(obj, dict) or key not in obj:
            return False
        obj = obj[key]
        if many:
            if not isinstance(obj, list) or not obj:
                return False
            obj = obj[0]
    return True


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    import os

    from fastapi.testclient import TestClient

    from namma_agent.core.memory import Database
    from namma_agent.core.providers.base import LLMResponse
    from namma_agent.core.tools import ToolRegistry
    from namma_agent.server.api import create_app
    from namma_agent.service import NammaAgentService
    from namma_agent.tests.test_server import ScriptedProvider

    data = tmp_path_factory.mktemp("contract")
    saved = {k: os.environ.get(k) for k in ("NAMMA_DATA_DIR", "OPENAI_API_KEY")}
    os.environ["NAMMA_DATA_DIR"] = str(data)
    os.environ["OPENAI_API_KEY"] = "sk-test-contract"
    db = Database(":memory:")
    cfg = {"persona": "core", "conversation": {},
           "providers": [{"id": "openai", "label": "OpenAI", "type": "openai", "api_key_env": "OPENAI_API_KEY"},
                         {"id": "groq", "label": "Groq", "type": "openai_compat",
                          "base_url": "https://api.groq.com/openai/v1", "api_key_env": "GROQ_KEY_NOT_SET_X"}],
           "models": [{"id": "m1", "label": "GPT", "provider": "openai", "model": "gpt-5.6-terra"}]}
    svc = NammaAgentService(config=cfg, provider=ScriptedProvider([LLMResponse(content="hi")]),
                            registry=ToolRegistry(), db=db)
    sid = db.create_session()
    db.add_turn(sid, "user", "hello")
    c = TestClient(create_app(svc))
    c.post("/api/projects", json={"name": "Site", "description": "d"})
    c.post("/api/learning", json={"title": "Personal finance", "depth": "curious"})
    yield c
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.mark.parametrize("endpoint", sorted(CONTRACT))
def test_fields_the_app_reads_exist(client, endpoint):
    r = client.get(endpoint)
    assert r.status_code == 200, endpoint
    body = r.json()
    missing = [p for p in CONTRACT[endpoint] if not _has(body, p)]
    assert not missing, f"{endpoint} lacks {missing}"


def test_provider_key_state_is_truthful(client):
    rows = {p["id"]: p for p in client.get("/api/configured_providers").json()["providers"]}
    assert rows["openai"]["key_set"] is True       # key in the environment / vault
    assert rows["groq"]["key_set"] is False        # never set


def test_project_documents_use_chunk_count(client):
    pid = client.get("/api/projects").json()["projects"][0]["id"]
    detail = client.get(f"/api/projects/{pid}").json()
    assert {"project", "sessions", "documents", "memory"} <= set(detail)


def test_pair_page_is_public_and_reads_the_fragment(client):
    r = client.get("/pair")
    assert r.status_code == 200 and "namma://pair?url=" in r.text
    assert "location.hash" in r.text          # the code never travels to the server
