// Hosted-agent profile logic (pure, no Electron) — owner request 2026-11-29:
//
//  1. Once a hosted agent is set up, the app keeps it. Switching to "This
//     computer" and back needs no re-setup, and a dropped network or a server
//     that is restarting never sends you back to the setup page: the app keeps
//     retrying on its own. Only a login that really fails (the SSH key is
//     refused, the server's host key changed, this computer's device key was
//     revoked) asks you to reconfigure.
//  2. The same agent can be reached several ways ("routes"): over SSH from any
//     network, at its public address (HTTPS / a tunnel), or at a LAN address
//     when you're home. The device key works on every route — it's the same
//     server — so the app tries the route that worked last, then the others.
"use strict";

/** Errors that mean "your login/credentials don't work" → reconfigure. Everything else is transient. */
const AUTH_PATTERNS = [
  /refused the SSH key/i, /Permission denied/i, /host key changed/i, /Host key verification failed/i,
  /REMOTE HOST IDENTIFICATION HAS CHANGED/i, /won't use that key/i, /UNPROTECTED PRIVATE KEY/i,
  /Key file not found/i, /No SSH client found/i, /revoked/i, /unauthori[sz]ed/i, /Pair it again/i,
  /isn't a Namma Agent/i, /Enter the server as user@host/i,
];

function classifyFailure(text) {
  const s = String(text || "");
  return AUTH_PATTERNS.some((re) => re.test(s)) ? "auth" : "unreachable";
}

const isLoopback = (u) => /^https?:\/\/(127\.|localhost|\[::1\])/i.test(String(u || ""));

/**
 * Extra addresses for the same agent, from its `gateway_urls()` payload
 * ({public, lan: [...]}): public first (works from anywhere), then LAN.
 * Loopback addresses are dropped: on the server they mean "only the server".
 */
function altUrlsFrom(urls) {
  if (!urls || typeof urls !== "object") return [];
  const out = [];
  const add = (u) => {
    const s = String(u || "").trim().replace(/\/+$/, "");
    if (/^https?:\/\//i.test(s) && !isLoopback(s) && !out.includes(s)) out.push(s);
  };
  add(urls.public);
  for (const u of Array.isArray(urls.lan) ? urls.lan : []) add(u);
  return out;
}

const routeKey = (r) => (r.via === "ssh" ? `ssh:${(r.ssh || {}).target || ""}` : `direct:${r.url}`);

/**
 * Every way to reach the saved hosted agent, most likely first: the route that
 * worked last, then the one it was set up with, then the learned alternatives.
 * An SSH profile's stored `url` is the old tunnel's loopback port — never a
 * direct route of its own.
 */
function routeOrder(remote) {
  if (!remote) return [];
  const routes = [];
  if (remote.via === "ssh" && remote.ssh && remote.ssh.target) routes.push({ via: "ssh", ssh: remote.ssh });
  if (remote.url && !isLoopback(remote.url)) routes.push({ via: "direct", url: remote.url });
  for (const u of remote.alt || []) if (!isLoopback(u)) routes.push({ via: "direct", url: u });
  const seen = new Set();
  const unique = routes.filter((r) => { const k = routeKey(r); if (seen.has(k)) return false; seen.add(k); return true; });
  const last = remote.lastRoute;
  if (last) unique.sort((a, b) => (routeKey(b) === last) - (routeKey(a) === last));
  return unique;
}

/** Which mode to boot in. Older settings (a remote saved, no mode) meant "hosted". */
function bootMode(store) {
  const mode = store.hostMode;
  if (mode === "local" || mode === "hosted") return mode === "hosted" && !store.remote ? "local" : mode;
  return store.remote ? "hosted" : "local";
}

/** Seconds before the next automatic reconnect: 3, 6, 12, 24, then every 30. */
function retryDelay(attempt) {
  return Math.min(30, 3 * 2 ** Math.max(0, Math.min(attempt, 4)));
}

module.exports = { classifyFailure, altUrlsFrom, routeOrder, routeKey, bootMode, retryDelay, isLoopback };
