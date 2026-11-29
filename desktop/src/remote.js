// Remote mode (Phase 8): the desktop app as a client of an agent running
// somewhere else — a home server, an Oracle Cloud free-tier VM, a VPS — instead
// of starting the local Python engine.
//
// The desktop links like the phone app does: a one-time pairing code from the
// agent (Settings → Devices, `/pair` on Telegram, or `namma devices pair`) is
// exchanged for this computer's own device key, which every request then
// carries. RemoteBackend mirrors the parts of Backend the main process uses, so
// the rest of the shell (window, tray, event bus, deep links) is unchanged.
"use strict";

/** Accept what people type: "1.2.3.4:8000", "agent.example.com", full URLs. */
function normalizeUrl(raw) {
  let u = String(raw || "").trim().replace(/\/+$/, "");
  if (!u) return "";
  if (u.includes("://") && !/^https?:\/\//i.test(u)) return "";   // ftp://, file://, …
  if (!/^https?:\/\//i.test(u)) {
    const host = u.split("/")[0].split(":")[0];
    const local = /^\d+\.\d+\.\d+\.\d+$/.test(host) || host === "localhost" || /\.(local|lan)$/.test(host);
    u = `${local ? "http" : "https"}://${u}`;
  }
  try {
    const p = new URL(u);
    if (!/^https?:$/.test(p.protocol)) return "";
    return `${p.protocol}//${p.host}${p.pathname.replace(/\/+$/, "")}`;
  } catch {
    return "";
  }
}

async function call(url, { method = "GET", token, body, timeout = 10000, fetchImpl = globalThis.fetch } = {}) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeout);
  try {
    const res = await fetchImpl(url, {
      method,
      signal: ctl.signal,
      headers: {
        ...(token ? { "X-Namma-Token": token } : {}),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    const text = await res.text();
    let json = null;
    try { json = JSON.parse(text); } catch { /* not JSON */ }
    return { status: res.status, json, text };
  } finally {
    clearTimeout(timer);
  }
}

/** Exchange a pairing code for this computer's device key. */
async function pairRemote(rawUrl, code, name, { appVersion = "", fetchImpl } = {}) {
  const url = normalizeUrl(rawUrl);
  if (!url) return { ok: false, error: "Enter the agent's address, e.g. https://agent.example.com" };
  let info;
  try {
    info = await call(`${url}/api/gateway/info`, { fetchImpl });
  } catch (e) {
    return { ok: false, error: `Can't reach ${url} (${e.name === "AbortError" ? "timed out" : e.message}).` };
  }
  if (!info.json || info.json.product !== "namma-agent") {
    return { ok: false, error: "That address answered, but it isn't a Namma Agent." };
  }
  const r = await call(`${url}/api/devices/pair`, {
    method: "POST", fetchImpl,
    body: { code, name: name || "Desktop", platform: "desktop", app_version: appVersion },
  });
  if (r.status !== 200 || !r.json || !r.json.token) {
    return { ok: false, error: (r.json && r.json.error) || `Pairing failed (HTTP ${r.status}).` };
  }
  return { ok: true, url, token: r.json.token, deviceId: (r.json.device || {}).id || "", name: r.json.name || "" };
}

class RemoteBackend {
  constructor({ url, token, logFile = "", fetchImpl } = {}) {
    this.remoteUrl = normalizeUrl(url);
    this.token = token || "";
    this.logFile = logFile;
    this.fetchImpl = fetchImpl;
    this.ok = false;
    this.exitInfo = null;
    this.lastError = "";
    const p = new URL(this.remoteUrl);
    // isAppUrl() in main.js keys off `port`; a remote origin always has one.
    this.port = Number(p.port) || (p.protocol === "https:" ? 443 : 80);
    this.remote = true;
  }

  get url() { return this.remoteUrl; }
  tail() { return this.lastError; }
  alive() { return this.ok; }
  async start() { /* nothing to spawn */ }
  async stop() { this.ok = false; }

  api(pathname, opts = {}) {
    return call(`${this.remoteUrl}${pathname}`, { ...opts, token: this.token, fetchImpl: this.fetchImpl });
  }

  /** Reachable AND our key still works (a revoked device gets 401). */
  async waitHealthy(timeoutMs = 20000) {
    const until = Date.now() + timeoutMs;
    while (Date.now() < until) {
      try {
        const r = await this.api("/api/config", { timeout: 8000 });
        if (r.status === 200) { this.ok = true; return true; }
        if (r.status === 401 || r.status === 403) {
          this.lastError = "This computer's key was revoked on the agent. Pair it again.";
          this.exitInfo = { error: "unauthorized" };
          return false;
        }
        this.lastError = `The agent answered HTTP ${r.status}.`;
      } catch (e) {
        this.lastError = `Can't reach ${this.remoteUrl}: ${e.name === "AbortError" ? "timed out" : e.message}`;
      }
      await new Promise((res) => setTimeout(res, 1500));
    }
    return false;
  }

  /** URL patterns the main process injects the device key into. */
  requestFilter() {
    const ws = this.remoteUrl.replace(/^http/, "ws");
    return { urls: [`${this.remoteUrl}/*`, `${ws}/*`] };
  }
}

module.exports = { RemoteBackend, normalizeUrl, pairRemote, call };
