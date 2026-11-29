"""WhatsApp redesign (2026-11-27): the QR session's state machine, the Cloud
API's verify / test / webhook scoping, live backend switching and the panel's
API. No network: neonize and Meta's Graph API are faked."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import types

import pytest

from namma_agent.comms import whatsapp as cloud_mod
from namma_agent.comms import whatsapp_qr as qr_mod
from namma_agent.comms.manager import CommsManager
from namma_agent.comms.whatsapp import WhatsAppChannel, WhatsAppInbound
from namma_agent.comms.whatsapp_qr import WhatsAppQRChannel


@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(qr_mod, "_neonize_installed", lambda: True)
    monkeypatch.setenv("NAMMA_WHATSAPP_MODE", "qr")
    # Earlier tests may have loaded a developer .env into the process.
    monkeypatch.delenv("NAMMA_WHATSAPP_TO", raising=False)


def _msg(text, *, sender, chat, from_me=False, mid="m"):
    jid = lambda u: types.SimpleNamespace(User=u)  # noqa: E731
    src = types.SimpleNamespace(IsFromMe=from_me, IsGroup=False, Sender=jid(sender), Chat=jid(chat),
                                SenderAlt=None, RecipientAlt=None)
    return types.SimpleNamespace(Info=types.SimpleNamespace(MessageSource=src, ID=mid),
                                 Message=types.SimpleNamespace(conversation=text, extendedTextMessage=None))


# ── QR: numbers, states, errors ─────────────────────────────────────────────

def test_normalize_number():
    assert qr_mod.normalize_number("+91 93985-42229") == "919398542229"
    assert qr_mod.normalize_number("") == ""
    assert cloud_mod.normalize_number("(1) 555 000 1111") == "15550001111"


def test_state_is_unavailable_without_neonize(monkeypatch, tmp_path):
    monkeypatch.setattr(qr_mod, "_neonize_installed", lambda: False)
    ch = WhatsAppQRChannel(db_path=tmp_path / "s.db")
    assert ch.state == "unavailable"
    assert ch.start() is False
    st = ch.status()
    assert st["state"] == "unavailable" and "pip install" in st["error"]


def test_qr_then_connected_flow(installed, tmp_path):
    ch = WhatsAppQRChannel(db_path=tmp_path / "s.db")
    gen = ch._generation
    ch._on_qr(gen, b"2@abc,def")
    st = ch.status()
    assert st["state"] == "qr" and st["qr"].startswith("data:image/svg+xml")
    assert 50 <= st["qr_expires_in"] <= 60            # the first code lives ~60 s
    ch._on_qr(gen, b"2@next")
    assert ch.status()["qr_expires_in"] <= 20          # the rotated ones ~20 s

    client = types.SimpleNamespace(get_me=lambda: types.SimpleNamespace(JID=types.SimpleNamespace(User="919000000001")))
    ch._on_connected(client)
    st = ch.status()
    assert st["state"] == "connected" and st["linked"] and st["qr"] is None
    assert st["me"] == "919000000001"
    # No NAMMA_WHATSAPP_TO → the linked account itself ("Message yourself").
    assert st["recipient"] == "919000000001" and st["recipient_is_self"]


def test_stale_callbacks_from_an_old_session_are_ignored(installed, tmp_path):
    ch = WhatsAppQRChannel(db_path=tmp_path / "s.db")
    old = ch._generation
    ch._generation += 1
    ch._on_qr(old, b"2@late")
    assert ch.state == "idle"


def test_qr_expires_into_an_explicit_state(installed, tmp_path):
    ch = WhatsAppQRChannel(db_path=tmp_path / "s.db")
    ch._on_qr(ch._generation, b"2@abc")
    ch._since = time.time() - 120
    ch._qr_expires = time.time() - 1
    assert ch.state == "qr_expired"


def test_starting_that_never_answers_becomes_an_error(installed, tmp_path):
    ch = WhatsAppQRChannel(db_path=tmp_path / "s.db")
    ch._set("starting")
    ch._since = time.time() - 120
    st = ch.status()
    assert st["state"] == "error" and st["error_code"] == "start_timeout"
    assert "internet" in st["error"]


@pytest.mark.parametrize("kind,needle", [("outdated", "pip install -U neonize"),
                                          ("ban", "restricted"), ("replaced", "Another copy"),
                                          ("multidevice", "Update WhatsApp")])
def test_failures_are_explained(installed, tmp_path, kind, needle):
    ch = WhatsAppQRChannel(db_path=tmp_path / "s.db")
    ch._fail(kind)
    st = ch.status()
    assert st["state"] == "error" and st["error_code"] == kind and needle in st["error"]


def test_logout_forgets_the_session(installed, tmp_path):
    db = tmp_path / "s.db"
    db.write_text("x")
    ch = WhatsAppQRChannel(db_path=db)
    ch._me = "919000000001"
    ch._set("connected")
    ch._on_logged_out()
    assert ch.state == "logged_out" and not db.exists() and ch.status()["me"] == ""


def test_outdated_neonize_is_flagged(installed, tmp_path, monkeypatch):
    monkeypatch.setattr(qr_mod, "neonize_version", lambda: "0.3.18.post0")
    assert WhatsAppQRChannel(db_path=tmp_path / "s.db").status()["outdated"] is True
    monkeypatch.setattr(qr_mod, "neonize_version", lambda: "0.12.4")
    assert WhatsAppQRChannel(db_path=tmp_path / "s.db").status()["outdated"] is False


def test_inbound_defaults_to_your_own_chat(installed, tmp_path, monkeypatch):
    monkeypatch.delenv("NAMMA_WHATSAPP_TO", raising=False)
    ch = WhatsAppQRChannel(db_path=tmp_path / "s.db")
    seen: list[str] = []
    ch.set_message_handler(seen.append)
    ch._handle_incoming(_msg("before link", sender="919000000001", chat="919000000001", from_me=True))
    assert seen == []                                  # nobody known yet → ignore
    ch._me = "919000000001"
    ch._handle_incoming(_msg("hi me", sender="919000000001", chat="919000000001", from_me=True, mid="a"))
    ch._handle_incoming(_msg("stranger", sender="15550001111", chat="15550001111", mid="b"))
    assert seen == ["hi me"]


def test_messages_while_the_gateway_is_stopped_are_not_answered(installed, tmp_path):
    ch = WhatsAppQRChannel(to="919000000001", db_path=tmp_path / "s.db")
    ch.set_message_handler(None)
    ch._handle_incoming(_msg("hello", sender="919000000001", chat="919000000001"))  # no crash, no reply


def test_send_now_explains_why_it_cannot_send(installed, tmp_path):
    ch = WhatsAppQRChannel(db_path=tmp_path / "s.db")
    r = ch.send_now("hi")
    assert not r["ok"] and "isn't linked" in r["error"]


def test_inbound_bridge_stop_keeps_the_link(installed, tmp_path):
    from namma_agent.comms.whatsapp_qr import WhatsAppQRInbound
    ch = WhatsAppQRChannel(db_path=tmp_path / "s.db")
    ch._set("connected")
    bridge = WhatsAppQRInbound(ch, lambda *a, **k: ("", "s"))
    ch.set_message_handler(bridge.handle_text)
    bridge.stop()
    assert ch._msg_cb is None and ch.state == "connected"


def test_manager_shares_one_qr_session_and_stops_it_on_switch(monkeypatch):
    monkeypatch.setattr(qr_mod, "_neonize_installed", lambda: True)
    monkeypatch.setenv("NAMMA_WHATSAPP_MODE", "qr")
    a, b = CommsManager(), CommsManager()
    assert a.whatsapp is b.whatsapp is qr_mod.shared_channel()
    stopped = []
    monkeypatch.setattr(a.whatsapp, "stop", lambda: stopped.append(True))
    monkeypatch.setenv("NAMMA_WHATSAPP_MODE", "cloud")
    a.switch_whatsapp()
    assert isinstance(a.whatsapp, WhatsAppChannel) and stopped == [True]


# ── Cloud API ───────────────────────────────────────────────────────────────

def test_cloud_reads_config_live(monkeypatch):
    for k in ("NAMMA_WHATSAPP_TOKEN", "NAMMA_WHATSAPP_PHONE_ID", "NAMMA_WHATSAPP_TO"):
        monkeypatch.delenv(k, raising=False)
    ch = WhatsAppChannel()
    assert not ch.available and len(ch.missing()) == 3
    monkeypatch.setenv("NAMMA_WHATSAPP_TOKEN", "t")
    monkeypatch.setenv("NAMMA_WHATSAPP_PHONE_ID", "123")
    monkeypatch.setenv("NAMMA_WHATSAPP_TO", "+91 90000 00001")
    assert ch.available and ch.recipient == "919000000001"


def test_cloud_verify_reports_the_business_number(monkeypatch):
    ch = WhatsAppChannel(token="t", phone_id="123", to="9")
    monkeypatch.setattr(ch, "_request", lambda *a, **k: {"ok": True, "status": 200, "data": {
        "display_phone_number": "+1 555 0100", "verified_name": "Test Biz"}})
    r = ch.verify()
    assert r["ok"] and r["verified_name"] == "Test Biz" and ch.status()["verified"]["ok"]


def test_cloud_verify_explains_meta_errors(monkeypatch):
    ch = WhatsAppChannel(token="t", phone_id="123", to="9")
    monkeypatch.setattr(ch, "_request", lambda *a, **k: {"ok": False, "status": 401,
                                                          "error": "Invalid OAuth access token", "code": 190,
                                                          "hint": cloud_mod._HINTS[190]})
    r = ch.verify()
    assert not r["ok"] and "System User" in r["hint"]
    assert WhatsAppChannel(token="", phone_id="", to="").verify()["ok"] is False


def test_graph_error_parsing():
    body = json.dumps({"error": {"message": "Recipient not allowed", "code": 131030,
                                 "error_data": {"details": "not in list"}}})
    info = cloud_mod.explain_graph_error(body, 400)
    assert info["code"] == 131030 and "not in list" in info["message"] and "Manage phone number list" in info["hint"]
    assert cloud_mod.explain_graph_error("not json", 502)["message"] == "HTTP 502"


def test_cloud_test_falls_back_to_the_template_outside_the_window(monkeypatch):
    ch = WhatsAppChannel(token="t", phone_id="123", to="919000000001")
    sent = []

    def fake(payload):
        sent.append(payload["type"])
        if payload["type"] == "text":
            return {"ok": False, "code": 131047, "error": "Re-engagement message", "hint": ""}
        return {"ok": True, "status": 200, "data": {}}

    monkeypatch.setattr(ch, "_post_message", fake)
    r = ch.send_now("hello")
    assert r["ok"] and r["template"] == "hello_world" and sent == ["text", "template"]


def test_cloud_webhook_only_obeys_your_number():
    seen = []
    bridge = WhatsAppInbound(WhatsAppChannel(token="t", phone_id="p", to="919000000001"),
                             lambda *a, **k: ("", "s"))
    bridge.handle_text = seen.append
    bridge.handle_message("15550001111", "drive the agent")
    bridge.handle_message("+91 90000 00001", "hello")
    assert seen == ["hello"]
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"from": "919000000001", "type": "text", "text": {"body": "hi"}}]}}]}]}
    assert cloud_mod.extract_messages(payload) == [("919000000001", "hi")]


def test_webhook_signature_and_handshake(monkeypatch):
    body = b'{"x":1}'
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert cloud_mod.valid_signature("s3cret", body, sig)
    assert not cloud_mod.valid_signature("s3cret", body, "sha256=00")
    assert not cloud_mod.valid_signature("s3cret", body, "")
    assert cloud_mod.valid_signature("", body, "")          # no secret configured → not enforced
    monkeypatch.setenv("NAMMA_WHATSAPP_VERIFY_TOKEN", "V")
    assert cloud_mod.verify_handshake("subscribe", "V", "C") == "C"
    assert cloud_mod.verify_handshake("subscribe", "x", "C") is None
    monkeypatch.delenv("NAMMA_WHATSAPP_VERIFY_TOKEN")
    assert cloud_mod.verify_handshake("subscribe", "", "C") is None


# ── the panel's API ─────────────────────────────────────────────────────────

def _client():
    from fastapi.testclient import TestClient

    from namma_agent.core.memory import Database
    from namma_agent.core.providers.base import LLMResponse, Provider
    from namma_agent.core.tools import ToolRegistry
    from namma_agent.server.api import create_app
    from namma_agent.service import NammaAgentService

    class _P(Provider):
        name = "scripted"

        def __init__(self):
            super().__init__(model="scripted")

        def is_available(self):
            return True

        def generate(self, *a, **k):
            return LLMResponse(content="ok")

    svc = NammaAgentService(config={"persona": "core", "conversation": {}}, provider=_P(),
                            registry=ToolRegistry(), db=Database(":memory:"))
    return TestClient(create_app(svc)), svc


def test_api_status_mode_and_number(monkeypatch, tmp_path):
    monkeypatch.setattr(qr_mod, "_neonize_installed", lambda: True)
    monkeypatch.setenv("NAMMA_ENV_FILE", str(tmp_path / ".env"))
    saved = {}
    monkeypatch.setattr("namma_agent.core.secrets.save_settings_env",
                        lambda upd: (saved.update(upd), [monkeypatch.setenv(k, v) for k, v in upd.items()],
                                     {"vault": [], "env": list(upd)})[-1])
    client, _svc = _client()
    r = client.post("/api/whatsapp/mode", json={"mode": "qr"}).json()
    assert r["ok"] and r["mode"] == "qr" and r["qr"]["state"] in ("idle", "unavailable")
    assert saved["NAMMA_WHATSAPP_MODE"] == "qr"
    assert client.post("/api/whatsapp/mode", json={"mode": "telegram"}).json()["ok"] is False
    assert client.post("/api/whatsapp/number", json={"number": "12"}).json()["ok"] is False
    r = client.post("/api/whatsapp/number", json={"number": "+91 90000 00001"}).json()
    assert r["ok"] and saved["NAMMA_WHATSAPP_TO"] == "919000000001"
    r = client.post("/api/whatsapp/mode", json={"mode": "cloud"}).json()
    assert r["mode"] == "cloud" and r["cloud"]["webhook_path"] == "/webhooks/whatsapp"
    assert client.get("/api/whatsapp/status").json()["mode"] == "cloud"
    r = client.post("/api/whatsapp/test", json={}).json()
    assert r["ok"] is False                                   # not configured: explained, not crashed


def test_api_webhook_rejects_bad_signatures_and_strangers(monkeypatch):
    monkeypatch.setenv("NAMMA_WHATSAPP_APP_SECRET", "s3cret")
    client, _svc = _client()
    body = json.dumps({"entry": []}).encode()
    assert client.post("/webhooks/whatsapp", content=body,
                       headers={"X-Hub-Signature-256": "sha256=bad"}).status_code == 401
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert client.post("/webhooks/whatsapp", content=body,
                       headers={"X-Hub-Signature-256": sig}).status_code == 200
    monkeypatch.setenv("NAMMA_WHATSAPP_VERIFY_TOKEN", "V")
    r = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "V",
                                                 "hub.challenge": "42"})
    assert r.status_code == 200 and r.text == "42"            # works with the gateway stopped
