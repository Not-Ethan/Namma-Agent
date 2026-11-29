"""WhatsApp channel — link your own number by QR (or a pairing code).

Unlike :mod:`namma_agent.comms.whatsapp` (the official Cloud API), this backend
links your *own* WhatsApp account exactly like WhatsApp Web / Linked Devices:
no Meta Business account, no template messages, no 24-hour window. The cost:
it drives an unofficial multi-device session through the ``neonize`` library
(bindings to whatsmeow), which is against WhatsApp's terms and can get a
number restricted. Best for personal use on your own number (docs/COMMS.md).

**Redesign (2026-11-27).** The session is an explicit state machine that the
Settings panel renders step by step, and it no longer waits for the messaging
gateway: *Link* opens the session at once. States:

  ``unavailable``  neonize isn't installed (a clear "install" message)
  ``idle``         not started (or unlinked)
  ``starting``     connecting to WhatsApp
  ``qr``           a QR is waiting to be scanned (it rotates; ``qr_expires_in``)
  ``pair_code``    an 8-character pairing code is waiting to be typed on the phone
  ``pairing``      the phone scanned/typed it; finishing the link
  ``connected``    linked and online — sends and receives
  ``reconnecting`` linked, connection dropped; whatsmeow is reconnecting
  ``qr_expired``   nobody scanned in time; *Show a new QR* restarts
  ``logged_out``   unlinked from the phone; link again
  ``error``        WhatsApp refused the session (outdated client, ban, failure)

Who may drive the agent: the configured ``NAMMA_WHATSAPP_TO`` number, or —
when it's empty — the linked account itself (your "Message yourself" chat).
Outbound notifications go to the same chat. Strangers and groups are ignored.

The linked session persists in ``~/.namma_agent/whatsapp_qr.sqlite3`` (the
desktop app's data folder under the Electron shell; see
:func:`session_db_path`); scan once, then it reconnects on its own.

Env:
  NAMMA_WHATSAPP_MODE   ``qr`` selects this backend (default ``cloud``)
  NAMMA_WHATSAPP_TO     optional recipient in E.164 digits; empty = yourself
"""
from __future__ import annotations

import importlib.util
import os
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, Optional

from namma_agent.comms._util import chunk_text, markdown_to_whatsapp
from namma_agent.comms.inbound import InboundBridge
from namma_agent.core.logger import logger

_MAX_CHARS = 4000  # under WhatsApp's ~4096 text body limit
# whatsmeow's QR rotation: the first code lives ~60 s, each next one ~20 s.
_QR_FIRST_TTL = 60
_QR_NEXT_TTL = 20
# No new QR for this long while waiting for a scan → the pairing window closed.
_QR_IDLE_TIMEOUT = 75
# Seconds to wait for a QR (or a connection) after starting before we call it
# a failure instead of spinning on "starting" forever.
_START_TIMEOUT = 45
_MIN_NEONIZE = (0, 12)  # older bundles carry a whatsmeow that WhatsApp rejects (405)

STATES = ("unavailable", "idle", "starting", "qr", "pair_code", "pairing", "connected",
          "reconnecting", "qr_expired", "logged_out", "error")


def session_db_path() -> Path:
    """Where the linked session is stored.

    ``NAMMA_WHATSAPP_SESSION`` wins (the test suite points it at a temp file so
    runs never touch the developer's linked session). Under the desktop app it
    lives in the per-user data folder with the rest of the app's state, so
    "Uninstall everything" removes it too. Otherwise ``~/.namma_agent``.
    """
    override = os.environ.get("NAMMA_WHATSAPP_SESSION", "").strip()
    if override:
        return Path(override).expanduser()
    from namma_agent.core import desktop
    if desktop.enabled():
        from namma_agent.config import data_dir
        return Path(data_dir()) / "whatsapp_qr.sqlite3"
    return Path("~/.namma_agent/whatsapp_qr.sqlite3").expanduser()


def whatsapp_mode() -> str:
    """Selected WhatsApp backend: ``qr`` or ``cloud`` (the default)."""
    mode = (os.environ.get("NAMMA_WHATSAPP_MODE") or "cloud").strip().lower()
    return mode if mode in ("qr", "cloud", "off") else "cloud"


def normalize_number(value: str) -> str:
    """E.164 digits only: '+91 93985-42229' → '919398542229'. '' when empty."""
    return re.sub(r"\D", "", value or "")


def _neonize_installed() -> bool:
    """True if ``neonize`` is importable, without loading its native library.
    Retries after invalidating the import caches so a package installed while
    the server runs is picked up without a restart."""
    try:
        if importlib.util.find_spec("neonize") is not None:
            return True
        importlib.invalidate_caches()
        return importlib.util.find_spec("neonize") is not None
    except Exception:  # noqa: BLE001 — a broken install shouldn't crash startup
        return False


def neonize_version() -> str:
    try:
        from importlib.metadata import version
        return version("neonize")
    except Exception:  # noqa: BLE001
        return ""


def _version_tuple(v: str) -> tuple:
    return tuple(int(p) for p in re.findall(r"\d+", v or "")[:2]) or (0, 0)


def _jid_user(jid) -> str:
    """The bare user part of a JID (digits), stripped of any ``+``. '' if absent."""
    return (getattr(jid, "User", "") or "").lstrip("+")


def _extract_text(message) -> str:
    """Plain text out of a neonize ``MessageEv`` (conversation or extended text)."""
    body = message.Message
    text = getattr(body, "conversation", "") or ""
    if not text:
        ext = getattr(body, "extendedTextMessage", None)
        text = getattr(ext, "text", "") if ext is not None else ""
    return (text or "").strip()


def _friendly_error(kind: str, detail: str = "") -> str:
    """Plain-language explanation + the fix for each failure WhatsApp reports."""
    detail = (detail or "").strip()
    if kind == "outdated":
        return ("WhatsApp rejected this client as outdated (error 405). Update the WhatsApp "
                "library: pip install -U neonize, then restart the app.")
    if kind == "ban":
        return ("WhatsApp has temporarily restricted this number for linked devices"
                + (f" ({detail})" if detail else "") + ". Wait it out before linking again.")
    if kind == "replaced":
        return ("Another copy of the app took over this WhatsApp session. Close the other copy, "
                "then press Reconnect.")
    if kind == "multidevice":
        return "The phone that scanned has no multi-device support. Update WhatsApp on the phone."
    if kind == "pair_code":
        return ("WhatsApp didn't accept that phone number for a pairing code"
                + (f": {detail}" if detail else "") + ". Use the full number with the country code.")
    if kind == "start_timeout":
        return ("WhatsApp didn't answer in time. Check the internet connection (or a firewall "
                "blocking web.whatsapp.com), then try again.")
    return "WhatsApp refused the connection" + (f": {detail}" if detail else ".")


class WhatsAppQRChannel:
    """Owner of the single linked WhatsApp session (one ``neonize`` client).

    Outbound sends and the inbound bridge share this client. The inbound
    callback is attached and detached at any time with
    :meth:`set_message_handler` — the session keeps running when the gateway
    stops (outbound notifications still work), and stops only on
    :meth:`stop`, :meth:`unlink` or app exit.
    """

    def __init__(self, to: Optional[str] = None, db_path: Optional[Path] = None):
        # An explicit `to` (tests) pins the recipient; otherwise it's read from
        # the environment live, so a Settings change applies at once.
        self._to_override = normalize_number(to) if to is not None else None
        self._db_path = db_path or session_db_path()
        self._client = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()
        self._state = "idle"
        self._since = time.time()
        self._error = ""
        self._error_code = ""
        self._qr_uri: Optional[str] = None
        self._qr_expires = 0.0
        self._qr_count = 0
        self._pair_code = ""
        self._me = ""                 # the linked account's own number
        self._msg_cb: Optional[Callable[[str], None]] = None
        self._want_pair_phone = ""
        self._generation = 0          # bumps on every (re)start; stale callbacks are ignored
        # IDs of messages we sent, so their echoes on the linked account aren't
        # mistaken for user input (the assistant would answer itself).
        self._sent_ids: "deque[str]" = deque(maxlen=256)
        self._last_send_error = ""

    # -- availability -----------------------------------------------------

    @property
    def installed(self) -> bool:
        return _neonize_installed()

    @property
    def available(self) -> bool:
        """Selected (QR mode) and installed. A configured-but-unlinked channel
        is "available": its ``send`` returns False until linked."""
        return whatsapp_mode() == "qr" and self.installed

    def _recipient(self) -> str:
        if self._to_override is not None:
            return self._to_override
        return normalize_number(os.environ.get("NAMMA_WHATSAPP_TO", ""))

    @property
    def recipient(self) -> str:
        """Where messages go and whose messages count: the configured number,
        else the linked account itself."""
        return self._recipient() or self._me

    @property
    def linked(self) -> bool:
        return self._state in ("connected", "reconnecting")

    @property
    def qr_uri(self) -> Optional[str]:
        return self._qr_uri

    @property
    def state(self) -> str:
        if not self.installed:
            return "unavailable"
        self._check_timeouts()
        return self._state

    # -- state machine ----------------------------------------------------

    def _set(self, state: str, *, error: str = "", code: str = "") -> None:
        with self._lock:
            if state != self._state:
                logger.info("[whatsapp-qr] %s → %s%s", self._state, state, f" ({code})" if code else "")
            self._state = state
            self._since = time.time()
            self._error, self._error_code = error, code
            if state not in ("qr",):
                self._qr_uri = None
            if state not in ("pair_code",):
                self._pair_code = ""

    def _check_timeouts(self) -> None:
        """Turn a silent hang into an explicit state the user can act on."""
        now = time.time()
        with self._lock:
            if self._state == "qr" and now - self._since > _QR_IDLE_TIMEOUT and now > self._qr_expires:
                self._set("qr_expired")
                self._shutdown_client()
            elif self._state == "pair_code" and now > self._qr_expires:
                self._set("qr_expired")
                self._shutdown_client()
            elif self._state == "starting" and now - self._since > _START_TIMEOUT:
                self._set("error", error=_friendly_error("start_timeout"), code="start_timeout")
                self._shutdown_client()

    def status(self) -> dict:
        state = self.state
        qr_left = max(0, int(self._qr_expires - time.time())) if state == "qr" else 0
        version = neonize_version() if self.installed else ""
        return {
            "mode": "qr",
            "state": state,
            "available": self.available,
            "installed": self.installed,
            "neonize": self.installed,         # legacy key (older UIs)
            "neonize_version": version,
            "outdated": bool(version) and _version_tuple(version) < _MIN_NEONIZE,
            "linked": self.linked,
            "qr": self._qr_uri if state == "qr" else None,
            "qr_expires_in": qr_left,
            "pair_code": self._pair_code if state == "pair_code" else "",
            "me": self._me,
            "recipient": self.recipient,
            "recipient_set": bool(self.recipient),
            "recipient_is_self": bool(self._me) and self.recipient == self._me,
            "inbound": self._msg_cb is not None,
            "error": self._error,
            "error_code": self._error_code,
            "last_send_error": self._last_send_error,
            "since": int(self._since),
            "session_saved": self._db_path.exists(),
        }

    # -- wiring -----------------------------------------------------------

    def set_message_handler(self, cb: Optional[Callable[[str], None]]) -> None:
        """Attach (or with None, detach) the inbound callback. Safe any time."""
        self._msg_cb = cb

    # -- lifecycle --------------------------------------------------------

    def start(self, pair_phone: str = "") -> bool:
        """Open the session (idempotent). With ``pair_phone`` the link uses an
        8-character pairing code typed on the phone instead of a QR. Returns
        False when neonize is missing."""
        if not self.installed:
            self._set("unavailable", error="The WhatsApp library isn't installed (pip install neonize).",
                      code="not_installed")
            return False
        pair_phone = normalize_number(pair_phone)
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                if pair_phone and not self.linked:
                    self._request_pair_code(pair_phone)
                return True
            self._generation += 1
            gen = self._generation
            self._want_pair_phone = pair_phone
            self._qr_count = 0
            self._set("starting")
            self._thread = threading.Thread(target=self._run, args=(gen,), name="WhatsAppQR", daemon=True)
            self._thread.start()
        return True

    def _stale(self, gen: int) -> bool:
        return gen != self._generation

    def _run(self, gen: int) -> None:
        try:
            from neonize import events as ev
            from neonize.client import NewClient
        except Exception as exc:  # noqa: BLE001
            logger.warning("[whatsapp-qr] neonize unavailable: %s", exc)
            self._set("error", error=f"The WhatsApp library failed to load: {exc}", code="load_failed")
            return

        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            client = NewClient(str(self._db_path))
        except Exception as exc:  # noqa: BLE001
            self._set("error", error=_friendly_error("failure", str(exc)), code="client_failed")
            return
        with self._lock:
            if self._stale(gen):
                return
            self._client = client
        client.event.qr(lambda _c, data: self._on_qr(gen, data))

        def on(evname: str, fn):
            evcls = getattr(ev, evname, None)
            if evcls is not None:
                client.event(evcls)(lambda _c, e: None if self._stale(gen) else fn(e))

        on("ConnectedEv", lambda _e: self._on_connected(client))
        on("PairStatusEv", self._on_pair_status)
        on("LoggedOutEv", lambda _e: self._on_logged_out())
        on("DisconnectedEv", lambda _e: self._linked_state("reconnecting"))
        on("KeepAliveTimeoutEv", lambda _e: self._linked_state("reconnecting"))
        on("KeepAliveRestoredEv", lambda _e: self._linked_state("connected"))
        on("ClientOutdatedEv", lambda _e: self._fail("outdated"))
        on("TemporaryBanEv", lambda e: self._fail("ban", str(getattr(e, "Code", "") or "")))
        on("StreamReplacedEv", lambda _e: self._fail("replaced"))
        on("QRScannedWithoutMultideviceEv", lambda _e: self._fail("multidevice"))
        on("ConnectFailureEv", lambda e: self._fail(
            "failure", str(getattr(e, "Message", "") or getattr(e, "Reason", "") or "")))

        @client.event(ev.MessageEv)
        def _on_message(_c, message):  # noqa: ANN001
            if self._stale(gen):
                return
            # Off the neonize event thread: the agent turn is slow and replies
            # call back into the client — inline it would block the Go bridge.
            threading.Thread(target=self._handle_incoming, args=(message,),
                             name="WhatsAppQR-msg", daemon=True).start()

        if self._want_pair_phone:
            # A pairing code needs a live socket; request it shortly after connect starts.
            threading.Timer(2.5, lambda: None if self._stale(gen) else
                            self._request_pair_code(self._want_pair_phone)).start()
        try:
            client.connect()  # blocks until the session is stopped
        except Exception as exc:  # noqa: BLE001
            logger.warning("[whatsapp-qr] connect ended: %s", exc)
            if not self._stale(gen) and self._state in ("starting", "qr", "pair_code", "pairing"):
                self._set("error", error=_friendly_error("failure", str(exc)), code="connect_failed")

    # -- event handlers ---------------------------------------------------

    def _on_qr(self, gen: int, data) -> None:
        if self._stale(gen) or self.linked or self._state == "pair_code":
            return
        try:
            import segno
            uri = segno.make_qr(data).svg_data_uri(scale=6, border=2)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[whatsapp-qr] failed to render QR: %s", exc)
            self._set("error", error=f"Couldn't draw the QR code: {exc}", code="qr_render")
            return
        with self._lock:
            ttl = _QR_FIRST_TTL if self._qr_count == 0 else _QR_NEXT_TTL
            self._qr_count += 1
            self._set("qr")
            self._qr_uri = uri
            self._qr_expires = time.time() + ttl
        logger.info("[whatsapp-qr] QR %d ready — scan it in Settings → Messaging", self._qr_count)

    def _on_pair_status(self, e) -> None:
        err = str(getattr(e, "Error", "") or "")
        if err:
            self._fail("failure", err)
        else:
            self._set("pairing")

    def _on_connected(self, client) -> None:
        me = ""
        try:
            me = _jid_user(getattr(client.get_me(), "JID", None))
        except Exception:  # noqa: BLE001 — the number is a nicety, not a requirement
            pass
        with self._lock:
            self._me = normalize_number(me) or self._me
            self._set("connected")
        logger.info("[whatsapp-qr] linked and connected")

    def _linked_state(self, state: str) -> None:
        if self._state in ("connected", "reconnecting"):
            self._set(state)

    def _on_logged_out(self) -> None:
        self._set("logged_out", error="This device was unlinked from the phone. Link again to reconnect.",
                  code="logged_out")
        self._forget_session()

    def _fail(self, kind: str, detail: str = "") -> None:
        self._set("error", error=_friendly_error(kind, detail), code=kind)

    def _request_pair_code(self, phone: str) -> None:
        client = self._client
        if client is None or not phone:
            return
        try:
            code = client.PairPhone(phone, True)
        except Exception as exc:  # noqa: BLE001
            self._fail("pair_code", str(exc))
            return
        with self._lock:
            self._set("pair_code")
            self._pair_code = str(code or "")
            self._qr_expires = time.time() + 160
        logger.info("[whatsapp-qr] pairing code issued")

    # -- user actions -----------------------------------------------------

    def _shutdown_client(self) -> None:
        client = self._client
        self._client = None
        self._thread = None
        self._generation += 1      # every callback from the old client is now stale
        if client is not None:
            threading.Thread(target=self._quiet_disconnect, args=(client,), daemon=True).start()

    @staticmethod
    def _quiet_disconnect(client) -> None:
        try:
            client.disconnect()
        except Exception:  # noqa: BLE001
            pass

    def _forget_session(self) -> None:
        self._me = ""
        for suffix in ("", "-wal", "-shm"):
            try:
                Path(str(self._db_path) + suffix).unlink(missing_ok=True)
            except Exception:  # noqa: BLE001 — a locked db is fine; logout already cleared it
                pass

    def stop(self) -> None:
        """Close the session but keep the link (it resumes on the next start)."""
        with self._lock:
            self._shutdown_client()
            if self.installed:
                self._set("idle")

    def unlink(self) -> bool:
        """Log this device out of the phone and forget the session."""
        client = self._client
        if client is not None:
            try:
                client.logout()
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            self._shutdown_client()
            self._forget_session()
            self._set("idle" if self.installed else "unavailable")
        return True

    def relink(self, pair_phone: str = "") -> bool:
        """Unlink and start again, so a fresh QR (or pairing code) is issued."""
        if not self.installed:
            return False
        self.unlink()
        return self.start(pair_phone=pair_phone)

    def retry(self) -> bool:
        """After an expired QR or an error: start over, keeping any saved link."""
        with self._lock:
            self._shutdown_client()
        return self.start()

    # -- outbound ---------------------------------------------------------

    def send(self, text: str) -> bool:
        """Queue a message to the recipient. False (nothing queued) when not
        linked, no recipient is known, or the text is empty."""
        if not self.available or not self.linked or not self.recipient or not text:
            return False
        threading.Thread(target=self._send_sync, args=(text,), daemon=True).start()
        return True

    def send_now(self, text: str) -> dict:
        """Send synchronously and report the outcome (Settings → Send test)."""
        if not self.installed:
            return {"ok": False, "error": "The WhatsApp library isn't installed (pip install neonize)."}
        if not self.linked:
            return {"ok": False, "error": "WhatsApp isn't linked yet. Scan the QR first."}
        if not self.recipient:
            return {"ok": False, "error": "No recipient: set your number, or link to message yourself."}
        err = self._send_sync(text)
        return {"ok": not err, "error": err, "to": self.recipient}

    def _send_sync(self, text: str) -> str:
        client = self._client
        to = self.recipient
        if client is None or not to:
            return "not connected"
        try:
            from neonize.utils import build_jid
            jid = build_jid(to)
        except Exception as exc:  # noqa: BLE001
            self._last_send_error = f"bad recipient {to!r}: {exc}"
            logger.warning("[whatsapp-qr] %s", self._last_send_error)
            return self._last_send_error
        for chunk in chunk_text(markdown_to_whatsapp(text), _MAX_CHARS):
            try:
                res = client.send_message(jid, chunk)
                mid = getattr(res, "ID", "") or ""
                if mid:
                    self._sent_ids.append(mid)  # so the echo isn't treated as user input
            except Exception as exc:  # noqa: BLE001
                self._last_send_error = str(exc)
                logger.warning("[whatsapp-qr] send error: %s", exc)
                return self._last_send_error
        self._last_send_error = ""
        return ""

    # -- inbound ----------------------------------------------------------

    def _resolve_pn(self, jid) -> str:
        """A LID JID's phone-number user part, via the server ('' otherwise)."""
        client = self._client
        if client is None or jid is None:
            return ""
        if (getattr(jid, "Server", "") or "").lower() != "lid":
            return ""
        try:
            return _jid_user(client.get_pn_from_lid(jid))
        except Exception:  # noqa: BLE001
            return ""

    def _handle_incoming(self, message) -> None:
        info = message.Info
        src = info.MessageSource
        if src.IsGroup:
            return  # never act on group chatter
        mid = getattr(info, "ID", "") or ""
        if mid and mid in self._sent_ids:
            return  # our own outgoing message echoed back
        # You reach the assistant from the linked account ("Message yourself",
        # IsFromMe) or from the configured number. WhatsApp may address the
        # counterparty by phone number or by a privacy LID with the other form
        # in the *Alt field, so match the allowed number against both.
        if src.IsFromMe:
            primary, alt = src.Chat, getattr(src, "RecipientAlt", None)
        else:
            primary, alt = src.Sender, getattr(src, "SenderAlt", None)
        party_ids = {_jid_user(primary), _jid_user(alt)}
        party_ids.discard("")
        allowed = self.recipient
        if not allowed:
            logger.info("[whatsapp-qr] ignoring message: no recipient known yet")
            return
        if allowed not in party_ids:
            resolved = self._resolve_pn(primary) or self._resolve_pn(alt)
            if resolved:
                party_ids.add(resolved)
            if allowed not in party_ids:
                logger.info("[whatsapp-qr] ignoring message; ids=%s allowed=%s from_me=%s",
                            sorted(party_ids) or ["?"], allowed, src.IsFromMe)
                return
        text = _extract_text(message)
        if not text:
            return
        cb = self._msg_cb
        if cb is None:
            logger.info("[whatsapp-qr] message received while the gateway is stopped; not answered")
            return
        logger.info("[whatsapp-qr] handling inbound (from_me=%s)", src.IsFromMe)
        cb(text)


# One session per process: rebuilding the comms channels (a Settings change,
# a gateway restart) must never orphan a running WhatsApp session.
_SHARED: Optional[WhatsAppQRChannel] = None
_SHARED_LOCK = threading.Lock()


def shared_channel() -> WhatsAppQRChannel:
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            _SHARED = WhatsAppQRChannel()
        return _SHARED


class WhatsAppQRInbound(InboundBridge):
    """Two-way bridge over the linked session. It dials out (no public URL),
    so it lives with the pollable bridges. Starting it opens the session if it
    isn't already; stopping it only detaches the inbound handler — the link
    stays up for outbound notifications."""

    def __init__(self, channel: WhatsAppQRChannel,
                 on_message: Callable[..., tuple],
                 get_models: Optional[Callable[[], list]] = None):
        super().__init__(on_message, get_models)
        self._channel = channel

    @property
    def available(self) -> bool:
        return self._channel.available

    @property
    def channel_name(self) -> str:
        return "whatsapp"

    def _say(self, text: str) -> None:
        self._channel.send(text)

    def _run_loop(self) -> None:
        self._channel.set_message_handler(self.handle_text)
        self._channel.start()
        self._stop.wait()

    def stop(self) -> None:
        super().stop()
        self._channel.set_message_handler(None)
