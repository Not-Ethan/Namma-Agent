"""WhatsApp channel — the official WhatsApp Business Cloud API (Meta).

Stdlib-only (urllib) against Meta's Graph API. Configuration is read from the
environment *live*, so a value saved in Settings applies without a restart:

  NAMMA_WHATSAPP_TOKEN         access token (Meta app → WhatsApp → API Setup;
                               a System User token for anything long-lived)
  NAMMA_WHATSAPP_PHONE_ID      the sender's phone-number ID (NOT the number)
  NAMMA_WHATSAPP_TO            your number in E.164 digits, e.g. 919876543210
  NAMMA_WHATSAPP_VERIFY_TOKEN  any string; Meta echoes it in the webhook handshake
  NAMMA_WHATSAPP_APP_SECRET    optional; when set, webhook POSTs must carry a
                               valid X-Hub-Signature-256

**Redesign (2026-11-27).**
- :meth:`WhatsAppChannel.verify` checks the token and phone-number ID against
  Graph and returns the business number and verified name, or Meta's own
  error message with a plain-language fix.
- :meth:`WhatsAppChannel.send_now` sends synchronously and reports the
  outcome. Outside the 24-hour customer-service window Meta refuses free-form
  text (error 131047); the test then falls back to the ``hello_world``
  template every new app has, so a first test always arrives.
- Inbound webhooks only accept messages *from* ``NAMMA_WHATSAPP_TO``: anyone
  else who messages the business number can no longer drive the agent.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
import urllib.error
import urllib.request
from typing import Callable, Optional

from namma_agent.comms._util import chunk_text, markdown_to_whatsapp
from namma_agent.comms.inbound import InboundBridge
from namma_agent.core.logger import logger

_MAX_CHARS = 4000  # under WhatsApp's ~4096 text body limit
GRAPH = "https://graph.facebook.com/v21.0"
WEBHOOK_PATH = "/webhooks/whatsapp"

# Meta error codes worth explaining (developers.facebook.com/docs/whatsapp/cloud-api/support/error-codes).
_HINTS = {
    190: "The access token is invalid or expired. Temporary tokens last 24 hours; create a "
         "System User token in Meta Business settings for a permanent one.",
    100: "The phone-number ID is wrong (it's the long numeric ID under API Setup, not the phone number).",
    131030: "Your number isn't on the test recipient list. In the Meta app, API Setup → 'To' → "
            "Manage phone number list, add and verify your number.",
    131047: "More than 24 hours since you last messaged the business number, so Meta only "
            "allows template messages. Send any message to the business number to reopen the window.",
    131026: "WhatsApp couldn't deliver to that number (not on WhatsApp, or an old app version).",
    133010: "The business phone number isn't registered with the Cloud API yet.",
    10: "The token lacks the whatsapp_business_messaging permission.",
    4: "Meta rate-limited this app. Wait a minute and try again.",
}


def normalize_number(value: str) -> str:
    """E.164 digits only: '+91 93985-42229' → '919398542229'."""
    return re.sub(r"\D", "", value or "")


def _env(name: str) -> str:
    return (os.environ.get(name, "") or "").strip()


def explain_graph_error(body: str, status: int = 0) -> dict:
    """Meta's error JSON → {code, message, hint}."""
    try:
        err = (json.loads(body or "{}") or {}).get("error") or {}
    except ValueError:
        err = {}
    code = err.get("code") or 0
    sub = (err.get("error_data") or {}).get("details") or ""
    message = err.get("message") or (f"HTTP {status}" if status else "unknown error")
    if sub and sub not in message:
        message = f"{message} — {sub}"
    return {"code": code, "message": message, "hint": _HINTS.get(code, "")}


class WhatsAppChannel:
    def __init__(self, token: Optional[str] = None, phone_id: Optional[str] = None,
                 to: Optional[str] = None):
        # Explicit values (tests) pin the config; otherwise it's read live.
        self._token_pin = token
        self._phone_pin = phone_id
        self._to_pin = to
        self.last_verify: dict = {}
        self.last_send_error = ""

    # -- live config ------------------------------------------------------

    @property
    def token(self) -> str:
        return self._token_pin if self._token_pin is not None else _env("NAMMA_WHATSAPP_TOKEN")

    @property
    def phone_id(self) -> str:
        return self._phone_pin if self._phone_pin is not None else _env("NAMMA_WHATSAPP_PHONE_ID")

    @property
    def recipient(self) -> str:
        return normalize_number(self._to_pin if self._to_pin is not None else _env("NAMMA_WHATSAPP_TO"))

    def missing(self) -> list[str]:
        out = []
        if not self.token:
            out.append("NAMMA_WHATSAPP_TOKEN")
        if not self.phone_id:
            out.append("NAMMA_WHATSAPP_PHONE_ID")
        if not self.recipient:
            out.append("NAMMA_WHATSAPP_TO")
        return out

    @property
    def available(self) -> bool:
        return not self.missing()

    # -- Graph calls ------------------------------------------------------

    def _request(self, method: str, path: str, body: Optional[dict] = None, timeout: float = 15) -> dict:
        """One Graph call → {"ok", "status", "data"} or {"ok": False, error, hint, code}."""
        req = urllib.request.Request(
            f"{GRAPH}/{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — fixed Graph host
                raw = resp.read().decode("utf-8", "replace")
                return {"ok": True, "status": resp.status, "data": json.loads(raw or "{}")}
        except urllib.error.HTTPError as exc:
            info = explain_graph_error(exc.read().decode("utf-8", "replace"), exc.code)
            return {"ok": False, "status": exc.code, "error": info["message"], "hint": info["hint"],
                    "code": info["code"]}
        except Exception as exc:  # noqa: BLE001 — network down, DNS, TLS…
            return {"ok": False, "status": 0, "error": f"Couldn't reach Meta: {exc}",
                    "hint": "Check the internet connection.", "code": 0}

    def verify(self) -> dict:
        """Check the token and phone-number ID. Returns the business number and
        verified name, or Meta's error with a hint."""
        if not self.token or not self.phone_id:
            res = {"ok": False, "error": "Add the access token and the phone-number ID first.",
                   "hint": "", "missing": self.missing()}
        else:
            r = self._request("GET", f"{self.phone_id}?fields=display_phone_number,verified_name,"
                                     "quality_rating,code_verification_status")
            if r["ok"]:
                d = r["data"]
                res = {"ok": True, "display_phone_number": d.get("display_phone_number", ""),
                       "verified_name": d.get("verified_name", ""),
                       "quality_rating": d.get("quality_rating", ""),
                       "code_verification_status": d.get("code_verification_status", "")}
            else:
                res = {k: r.get(k) for k in ("ok", "error", "hint", "code")}
        self.last_verify = res
        return res

    def _post_message(self, payload: dict) -> dict:
        return self._request("POST", f"{self.phone_id}/messages",
                             {"messaging_product": "whatsapp", "to": self.recipient, **payload})

    def send_now(self, text: str, *, template_fallback: bool = True) -> dict:
        """Send synchronously and report what happened."""
        if not self.available:
            return {"ok": False, "error": "Missing: " + ", ".join(self.missing()), "hint": ""}
        r = None
        for chunk in chunk_text(markdown_to_whatsapp(text), _MAX_CHARS):
            r = self._post_message({"type": "text", "text": {"body": chunk, "preview_url": False}})
            if not r["ok"]:
                break
        if r and not r["ok"] and r.get("code") == 131047 and template_fallback:
            t = self._post_message({"type": "template",
                                    "template": {"name": "hello_world", "language": {"code": "en_US"}}})
            if t["ok"]:
                return {"ok": True, "template": "hello_world",
                        "note": "Outside the 24-hour window Meta only allows templates, so the "
                                "hello_world template was sent. Reply to it to reopen the window."}
        if r and not r["ok"]:
            self.last_send_error = r.get("error") or ""
            return {"ok": False, "error": r.get("error"), "hint": r.get("hint"), "code": r.get("code")}
        self.last_send_error = ""
        return {"ok": True}

    def send(self, text: str) -> bool:
        if not self.available or not text:
            return False
        threading.Thread(target=self._send_bg, args=(text,), daemon=True).start()
        return True

    def _send_bg(self, text: str) -> None:
        res = self.send_now(text, template_fallback=False)
        if not res["ok"]:
            logger.warning("[whatsapp] send failed: %s", res.get("error"))

    def status(self, *, inbound_ready: bool = False) -> dict:
        return {
            "mode": "cloud",
            "configured": self.available,
            "missing": self.missing(),
            "token_set": bool(self.token),
            "phone_id_set": bool(self.phone_id),
            "recipient": self.recipient,
            "verify_token_set": bool(_env("NAMMA_WHATSAPP_VERIFY_TOKEN")),
            "app_secret_set": bool(_env("NAMMA_WHATSAPP_APP_SECRET")),
            "webhook_path": WEBHOOK_PATH,
            "inbound_ready": inbound_ready,
            "verified": self.last_verify,
            "last_send_error": self.last_send_error,
        }


def extract_messages(payload: dict) -> list[tuple[str, str]]:
    """``(sender, text)`` pairs from a Cloud API webhook payload. Status
    callbacks (delivered/read) carry no ``messages`` and yield nothing; only
    ``type == 'text'`` messages are surfaced."""
    out: list[tuple[str, str]] = []
    for entry in (payload or {}).get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value") or {}
            for msg in value.get("messages", []) or []:
                if msg.get("type") == "text":
                    text = ((msg.get("text") or {}).get("body") or "").strip()
                    if text:
                        out.append((normalize_number(msg.get("from", "")), text))
    return out


def extract_texts(payload: dict) -> list[str]:
    """Just the texts (any sender). Kept for callers that don't scope."""
    return [t for _s, t in extract_messages(payload)]


def valid_signature(app_secret: str, raw_body: bytes, header: str) -> bool:
    """Meta's X-Hub-Signature-256 check (``sha256=<hex hmac of the raw body>``)."""
    if not app_secret:
        return True
    if not header or not header.startswith("sha256="):
        return False
    want = hmac.new(app_secret.encode(), raw_body or b"", hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header.split("=", 1)[1].strip())


def verify_handshake(mode: str, token: str, challenge: str,
                     expected: Optional[str] = None) -> Optional[str]:
    """Meta's GET handshake: echo the challenge iff the verify token matches.
    Works whether or not the gateway is running, so the webhook can be
    registered before the first start."""
    expected = expected if expected is not None else _env("NAMMA_WHATSAPP_VERIFY_TOKEN")
    if mode == "subscribe" and token and expected and hmac.compare_digest(token, expected):
        return challenge
    return None


class WhatsAppInbound(InboundBridge):
    """Webhook-driven WhatsApp bridge. Meta delivers messages to the server's
    ``/webhooks/whatsapp`` route, which calls :meth:`handle_message`; replies
    go back via the Cloud API to the configured number."""

    def __init__(self, channel: WhatsAppChannel,
                 on_message: Callable[..., tuple],
                 get_models: Optional[Callable[[], list]] = None,
                 verify_token: Optional[str] = None):
        super().__init__(on_message, get_models)
        self._channel = channel
        self._verify_token = verify_token

    @property
    def available(self) -> bool:
        return self._channel.available

    @property
    def channel_name(self) -> str:
        return "whatsapp"

    def verify(self, mode: str, token: str, challenge: str) -> Optional[str]:
        return verify_handshake(mode, token, challenge, self._verify_token)

    def accepts(self, sender: str) -> bool:
        """Only the configured number may drive the agent."""
        allowed = self._channel.recipient
        return bool(allowed) and normalize_number(sender) == allowed

    def handle_message(self, sender: str, text: str) -> None:
        if not self.accepts(sender):
            logger.info("[whatsapp] ignoring a message from a number that isn't NAMMA_WHATSAPP_TO")
            return
        self.handle_text(text)

    def _say(self, text: str) -> None:
        self._channel.send(text)
