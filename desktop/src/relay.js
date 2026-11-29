// Phone relay for hosted-agent mode (Phase 8 follow-up).
//
// When the desktop is an interface to a hosted agent, a phone on the same Wi-Fi
// can link through the desktop instead of needing the VPS to be reachable from
// the internet: the relay listens on the LAN (port 8765) and forwards every
// HTTP request and the /ws WebSocket to the hosted agent (over the SSH tunnel or
// its public address).
//
// The relay adds no credentials of its own. Each phone pairs with the hosted
// agent and carries its own device key; the relay marks requests as forwarded
// (X-Forwarded-For), so the agent treats the phone as remote and requires that
// key. It also answers the app's "find agents on this Wi-Fi" broadcast.
"use strict";

const dgram = require("dgram");
const http = require("http");
const https = require("https");
const net = require("net");
const os = require("os");

const DEFAULT_PORT = 8765;
const DISCOVERY_PORT = 48765;
const DISCOVER_MSG = "NAMMA_DISCOVER";
const HOP = new Set(["connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade", "te", "trailer"]);

/** This computer's IPv4 addresses a phone on the LAN could use (most likely first). */
function lanAddresses(ifaces = os.networkInterfaces()) {
  const out = [];
  for (const [name, list] of Object.entries(ifaces || {})) {
    for (const a of list || []) {
      if (a.family !== "IPv4" && a.family !== 4) continue;
      if (a.internal || a.address.startsWith("169.254.")) continue;
      const virtual = /vEthernet|VirtualBox|VMware|WSL|Hyper-V|docker|br-|veth|tailscale|ZeroTier/i.test(name);
      out.push({ address: a.address, score: (virtual ? 2 : 0) + (/^192\.168\./.test(a.address) ? 0 : 1) });
    }
  }
  return out.sort((x, y) => x.score - y.score).map((x) => x.address);
}

/** Headers to send upstream: drop hop-by-hop ones, mark the hop, fix Host. */
function upstreamHeaders(headers, target, clientIp) {
  const out = {};
  for (const [k, v] of Object.entries(headers || {})) {
    if (!HOP.has(k.toLowerCase())) out[k] = v;
  }
  const prior = headers["x-forwarded-for"];
  out["x-forwarded-for"] = prior ? `${prior}, ${clientIp}` : clientIp;
  out["x-forwarded-proto"] = "http";
  out.host = target.host;
  return out;
}

class PhoneRelay {
  constructor({ getTarget, name = "Namma Agent", version = "", log = () => {} } = {}) {
    this.getTarget = getTarget;          // () => "http://127.0.0.1:53211" | "https://agent.example.com"
    this.name = name;
    this.version = version;
    this.log = log;
    this.server = null;
    this.udp = null;
    this.port = 0;
    this.error = "";
  }

  get running() { return !!this.server; }

  urls() {
    return this.running ? lanAddresses().map((ip) => `http://${ip}:${this.port}`) : [];
  }

  status() {
    return { enabled: this.running, port: this.port || DEFAULT_PORT, urls: this.urls(), error: this.error, discovery: !!this.udp };
  }

  async start(port = DEFAULT_PORT) {
    if (this.running && this.port === port) return this.status();
    await this.stop();
    this.error = "";
    const server = http.createServer((req, res) => this._forward(req, res));
    server.on("upgrade", (req, socket, head) => this._upgrade(req, socket, head));
    server.on("clientError", (_e, sock) => { try { sock.destroy(); } catch { /* gone */ } });
    this.sockets = new Set();
    server.on("connection", (sock) => { this.sockets.add(sock); sock.on("close", () => this.sockets.delete(sock)); });
    const ok = await new Promise((resolve) => {
      server.once("error", (e) => {
        this.error = e.code === "EADDRINUSE" ? `Port ${port} is already in use on this computer. Pick another.` : `Couldn't open port ${port}: ${e.message}`;
        resolve(false);
      });
      server.listen(port, "0.0.0.0", () => resolve(true));
    });
    if (!ok) return this.status();
    this.server = server;
    this.port = port;
    this.log(`relay: phones on this network reach the hosted agent through port ${port}`);
    this._startDiscovery();
    return this.status();
  }

  async stop() {
    if (this.udp) { try { this.udp.close(); } catch { /* closed */ } this.udp = null; }
    if (this.server) {
      const s = this.server;
      this.server = null;
      const closed = new Promise((r) => s.close(() => r()));
      // Kept-alive phone connections and open /ws pipes would hold close() open.
      if (typeof s.closeAllConnections === "function") s.closeAllConnections();
      for (const sock of this.sockets || []) { try { sock.destroy(); } catch { /* gone */ } }
      this.sockets = new Set();
      await closed;
    }
    return this.status();
  }

  _target() {
    const raw = this.getTarget && this.getTarget();
    try { return raw ? new URL(raw) : null; } catch { return null; }
  }

  _forward(req, res) {
    const t = this._target();
    if (!t) { res.writeHead(503, { "content-type": "application/json" }); res.end('{"error":"The hosted agent is not connected."}'); return; }
    const lib = t.protocol === "https:" ? https : http;
    const up = lib.request({
      protocol: t.protocol, hostname: t.hostname, port: t.port || (t.protocol === "https:" ? 443 : 80),
      method: req.method, path: (t.pathname.replace(/\/$/, "") || "") + req.url,
      headers: upstreamHeaders(req.headers, t, req.socket.remoteAddress || ""),
    }, (ur) => {
      const headers = {};
      for (const [k, v] of Object.entries(ur.headers)) if (!HOP.has(k.toLowerCase())) headers[k] = v;
      res.writeHead(ur.statusCode || 502, headers);
      ur.pipe(res);
    });
    up.on("error", (e) => {
      if (!res.headersSent) res.writeHead(502, { "content-type": "application/json" });
      res.end(JSON.stringify({ error: `The hosted agent didn't answer (${e.code || e.message}).` }));
    });
    req.pipe(up);
  }

  _upgrade(req, socket, head) {
    const t = this._target();
    if (!t) { socket.destroy(); return; }
    const secure = t.protocol === "https:";
    const port = Number(t.port) || (secure ? 443 : 80);
    const connect = secure
      ? () => require("tls").connect({ host: t.hostname, port, servername: t.hostname })
      : () => net.connect({ host: t.hostname, port });
    const up = connect();
    const headers = upstreamHeaders(req.headers, t, req.socket.remoteAddress || "");
    headers.connection = "Upgrade";
    headers.upgrade = req.headers.upgrade || "websocket";
    up.once(secure ? "secureConnect" : "connect", () => {
      const lines = [`${req.method} ${(t.pathname.replace(/\/$/, "") || "") + req.url} HTTP/1.1`];
      for (const [k, v] of Object.entries(headers)) {
        for (const one of Array.isArray(v) ? v : [v]) lines.push(`${k}: ${one}`);
      }
      up.write(lines.join("\r\n") + "\r\n\r\n");
      if (head && head.length) up.write(head);
      up.pipe(socket);
      socket.pipe(up);
    });
    const kill = () => { try { up.destroy(); } catch { /* */ } try { socket.destroy(); } catch { /* */ } };
    up.on("error", kill);
    socket.on("error", kill);
    up.on("close", kill);
    socket.on("close", kill);
  }

  _startDiscovery() {
    if (this.udp) return;
    const sock = dgram.createSocket({ type: "udp4", reuseAddr: true });
    sock.on("error", (e) => { this.log(`relay: discovery off (${e.message})`); try { sock.close(); } catch { /* */ } if (this.udp === sock) this.udp = null; });
    sock.on("message", (msg, rinfo) => {
      if (!String(msg).startsWith(DISCOVER_MSG)) return;
      const ip = localIpTowards(rinfo.address) || lanAddresses()[0] || "";
      const reply = Buffer.from(JSON.stringify({ product: "namma-agent", name: this.name, version: this.version,
        url: ip ? `http://${ip}:${this.port}` : "", via: "desktop" }));
      sock.send(reply, rinfo.port, rinfo.address);
    });
    sock.bind(DISCOVERY_PORT, "0.0.0.0");
    this.udp = sock;
  }
}

/** The address on the interface in the same subnet as `remote` (best effort, /24). */
function localIpTowards(remote) {
  const prefix = String(remote || "").split(".").slice(0, 3).join(".");
  return lanAddresses().find((a) => a.startsWith(prefix + ".")) || "";
}

module.exports = { PhoneRelay, lanAddresses, upstreamHeaders, DEFAULT_PORT };
