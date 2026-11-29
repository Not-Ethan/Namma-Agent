"""Let phones reach a desktop agent (Phase 8 follow-up).

The desktop app's engine listens on 127.0.0.1 only, so a pairing QR had no
address a phone could use. :class:`LanAccess` fixes that from the UI:

* **Allow phones on this Wi-Fi** — a second listener on ``0.0.0.0:<lan_port>``
  (default 8765) in the same process, serving the same app. While it is on,
  every caller that isn't this machine must present a device key
  (``NAMMA_REMOTE_REQUIRES_KEY``), so the LAN never sees an open agent.
* **Find agents on this Wi-Fi** — a tiny UDP responder (port 48765): the app
  broadcasts ``NAMMA_DISCOVER`` and every agent answers with its name and
  address, so nobody has to type an IP.
* **Share over the internet** — a cloudflared / ngrok tunnel to the listener,
  started and stopped from Settings → Devices; its address goes into the QR.

Persisted as ``server.lan_access`` / ``server.lan_port`` so it comes back on
the next start. Stdlib + uvicorn (already a dependency).
"""
from __future__ import annotations

import json
import os
import socket
import threading
from typing import Optional

from namma_agent.core.logger import logger

DISCOVERY_PORT = 48765
DISCOVER_MSG = b"NAMMA_DISCOVER"
DEFAULT_LAN_PORT = 8765


class LanAccess:
    def __init__(self, discovery_port: int = DISCOVERY_PORT):
        self.discovery_port = discovery_port
        self._server = None              # uvicorn.Server
        self._thread: Optional[threading.Thread] = None
        self._udp: Optional[socket.socket] = None
        self._udp_thread: Optional[threading.Thread] = None
        self.port: int = 0
        self.error: str = ""
        self.tunnel = None               # core.tunnel.Tunnel
        self.tunnel_error: str = ""
        self._name = "Namma Agent"
        self._lock = threading.Lock()

    # -- listener ------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._server is not None and self._thread is not None and self._thread.is_alive()

    def start(self, app, port: int = DEFAULT_LAN_PORT, name: str = "") -> dict:
        """Serve ``app`` on 0.0.0.0:port too. Idempotent."""
        with self._lock:
            if name:
                self._name = name
            if self.running and self.port == port:
                return self.status()
            self._stop_listener()
            os.environ["NAMMA_REMOTE_REQUIRES_KEY"] = "1"
            self.error = ""
            if not _port_free(port):
                self.error = f"Port {port} is already in use on this computer — pick another."
                return self.status()
            try:
                import uvicorn
                cfg = uvicorn.Config(app, host="0.0.0.0", port=port, log_level="warning",  # noqa: S104 — opt-in LAN listener
                                     access_log=False, lifespan="off")
                server = uvicorn.Server(cfg)
                server.install_signal_handlers = lambda: None   # not the main thread
                t = threading.Thread(target=server.run, name="NammaLan", daemon=True)
                t.start()
                self._server, self._thread, self.port = server, t, port
                logger.info("[lan] phones on this network can reach the agent at port %d (pairing required)", port)
            except Exception as exc:  # noqa: BLE001
                self.error = f"Couldn't open port {port}: {exc}"
                return self.status()
            self.start_discovery(name or self._name)
            return self.status()

    def _stop_listener(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
            if self._thread is not None:
                self._thread.join(timeout=5)
        self._server, self._thread = None, None

    def stop(self) -> dict:
        with self._lock:
            self.stop_tunnel()
            self._stop_listener()
            self.stop_discovery()
            self.port = 0
            return self.status()

    # -- discovery -------------------------------------------------------------

    def start_discovery(self, name: str = "") -> None:
        if name:
            self._name = name
        if self._udp is not None:
            return
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", self.discovery_port))  # noqa: S104 — answers discovery broadcasts only
            s.settimeout(1.0)
        except OSError as exc:
            logger.info("[lan] discovery unavailable: %s", exc)
            return
        self._udp = s
        self._udp_thread = threading.Thread(target=self._discovery_loop, name="NammaDiscovery", daemon=True)
        self._udp_thread.start()

    def _discovery_loop(self) -> None:
        from namma_agent.version import __version__
        while self._udp is not None:
            try:
                data, addr = self._udp.recvfrom(256)
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                break
            if not data.startswith(DISCOVER_MSG):
                continue
            ip = _local_ip_towards(addr[0])
            port = self.port or self._main_port()
            reply = json.dumps({"product": "namma-agent", "name": self._name, "version": __version__,
                                "url": f"http://{ip}:{port}" if ip else ""}).encode()
            try:
                self._udp.sendto(reply, addr)
            except OSError:
                pass

    @staticmethod
    def _main_port() -> int:
        from namma_agent.config import server_bind
        return server_bind()[1]

    def stop_discovery(self) -> None:
        s, self._udp = self._udp, None
        if s is not None:
            try:
                s.close()
            except OSError:
                pass

    # -- tunnel ------------------------------------------------------------------

    def start_tunnel(self, kind: str) -> dict:
        from namma_agent.core.tunnel import start_tunnel
        self.stop_tunnel()
        port = self.port or self._main_port()
        os.environ["NAMMA_REMOTE_REQUIRES_KEY"] = "1"
        tunnel, err = start_tunnel(kind, port)
        self.tunnel, self.tunnel_error = tunnel, err
        if tunnel:
            os.environ["NAMMA_PUBLIC_URL"] = tunnel.url
            logger.info("[lan] %s tunnel open: %s", kind, tunnel.url)
        return self.status()

    def stop_tunnel(self) -> None:
        if self.tunnel is not None:
            if os.environ.get("NAMMA_PUBLIC_URL") == self.tunnel.url:
                os.environ.pop("NAMMA_PUBLIC_URL", None)
            self.tunnel.stop()
        self.tunnel = None

    # -- status --------------------------------------------------------------------

    def urls(self) -> list[str]:
        from namma_agent.core.devices import lan_addresses
        return [f"http://{ip}:{self.port}" for ip in lan_addresses()] if self.running else []

    def status(self) -> dict:
        from namma_agent.core.tunnel import TUNNELS, find_tunnel_binary
        return {"enabled": self.running, "port": self.port or DEFAULT_LAN_PORT, "urls": self.urls(),
                "error": self.error, "discovery": self._udp is not None,
                "tunnel": {"url": self.tunnel.url if self.tunnel else "", "kind": self.tunnel.kind if self.tunnel else "",
                           "error": self.tunnel_error,
                           "available": [k for k in TUNNELS if find_tunnel_binary(k)]}}


def _port_free(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("0.0.0.0", port))  # noqa: S104 — just probing
        return True
    except OSError:
        return False
    finally:
        s.close()


def _local_ip_towards(remote: str) -> str:
    """This machine's address on the interface that reaches ``remote``."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((remote, 9))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


_LAN: Optional[LanAccess] = None


def lan() -> LanAccess:
    global _LAN
    if _LAN is None:
        _LAN = LanAccess()
    return _LAN
