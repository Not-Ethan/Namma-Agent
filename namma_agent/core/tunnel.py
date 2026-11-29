"""Expose a locally running agent to your phone for testing (Phase 8).

``namma serve --tunnel cloudflared`` (or ``ngrok``) starts the web server plus
a tunnel, so the Android app can reach an agent you run straight from source —
no router setup, no hosting. ``namma serve --lan`` is the no-tunnel option for
a phone on the same Wi-Fi.

Both modes switch on ``NAMMA_REMOTE_REQUIRES_KEY``: every caller that isn't
this machine must present a device key (or the master token), so the brief
window before you pair a phone is never an open door to the internet.

Tunnels are external binaries; when one is missing this returns a clear
"install X" message instead of failing.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from typing import Optional

TUNNELS = ("cloudflared", "ngrok")
_CF_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

INSTALL_HINTS = {
    "cloudflared": ("Install cloudflared (free, no account needed for quick tunnels):\n"
                    "  Windows:  winget install --id Cloudflare.cloudflared\n"
                    "  macOS:    brew install cloudflared\n"
                    "  Linux:    https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"),
    "ngrok": ("Install ngrok and add your authtoken (free account):\n"
              "  https://ngrok.com/download  then  ngrok config add-authtoken <token>"),
}


class Tunnel:
    def __init__(self, kind: str, proc: subprocess.Popen, url: str):
        self.kind, self.proc, self.url = kind, proc, url

    def stop(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                self.proc.kill()
            except Exception:  # noqa: BLE001
                pass


def find_tunnel_binary(kind: str) -> Optional[str]:
    return shutil.which(kind) or shutil.which(f"{kind}.exe")


def parse_cloudflared_line(line: str) -> Optional[str]:
    m = _CF_URL.search(line or "")
    return m.group(0) if m else None


def parse_ngrok_api(payload: dict) -> Optional[str]:
    for t in (payload or {}).get("tunnels") or []:
        url = str(t.get("public_url") or "")
        if url.startswith("https://"):
            return url
    return None


def start_tunnel(kind: str, port: int, timeout: float = 45.0) -> tuple[Optional[Tunnel], str]:
    """Start a tunnel to ``http://127.0.0.1:<port>``. Returns ``(tunnel, error)``."""
    kind = (kind or "").lower()
    if kind not in TUNNELS:
        return None, f"Unknown tunnel {kind!r}. Use one of: {', '.join(TUNNELS)}."
    exe = find_tunnel_binary(kind)
    if not exe:
        return None, f"{kind} isn't installed.\n{INSTALL_HINTS[kind]}"
    target = f"http://127.0.0.1:{port}"
    if kind == "cloudflared":
        cmd = [exe, "tunnel", "--no-autoupdate", "--url", target]
    else:
        cmd = [exe, "http", str(port), "--log", "stdout"]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        return None, f"Couldn't start {kind}: {exc}"

    found: dict = {}
    if kind == "cloudflared":
        def read():
            for line in proc.stdout:            # type: ignore[union-attr]
                url = parse_cloudflared_line(line)
                if url and "url" not in found:
                    found["url"] = url
        threading.Thread(target=read, daemon=True).start()
    else:
        def drain():
            for _ in proc.stdout:               # type: ignore[union-attr]
                pass
        threading.Thread(target=drain, daemon=True).start()

    deadline = time.time() + timeout
    while time.time() < deadline and proc.poll() is None:
        if kind == "ngrok":
            try:
                with urllib.request.urlopen("http://127.0.0.1:4040/api/tunnels", timeout=2) as r:  # noqa: S310
                    url = parse_ngrok_api(json.load(r))
                    if url:
                        found["url"] = url
            except Exception:  # noqa: BLE001 — the local API isn't up yet
                pass
        if found.get("url"):
            return Tunnel(kind, proc, found["url"]), ""
        time.sleep(0.5)
    code = proc.poll()
    tunnel = Tunnel(kind, proc, "")
    tunnel.stop()
    return None, (f"{kind} exited (code {code}) before giving an address." if code is not None
                  else f"{kind} didn't report a public address within {int(timeout)} s.")
