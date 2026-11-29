// Hosted-agent mode over SSH (Phase 8 follow-up).
//
// A VPS agent (Oracle Cloud free tier, any Linux box) listens on 127.0.0.1 only.
// The desktop reaches it through an SSH port forward, the same way you'd run
// `ssh -L 8000:localhost:8000 ubuntu@IP` by hand: no open ports, no domain, no
// HTTPS certificate, and the traffic is encrypted by SSH. The desktop then pairs
// like any device (a pairing code minted over SSH with `namma devices pair --json`),
// so it holds its own revocable key even when the server has a master token.
//
// Uses the system's OpenSSH client (built into Windows 10+, macOS and Linux) and
// your existing SSH key / ssh-agent / ~/.ssh/config. It never asks for or stores
// a password: BatchMode is on, so a key that needs a passphrase must be in the agent.
"use strict";

const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const net = require("net");
const os = require("os");
const path = require("path");

const IS_WIN = process.platform === "win32";

/** "ubuntu@1.2.3.4", "ubuntu@host:2222", "myvps" (a ~/.ssh/config alias). */
function parseTarget(raw) {
  const s = String(raw || "").trim().replace(/^ssh:\/\//i, "");
  if (!s || /\s/.test(s) || s.startsWith("-")) return null;
  const m = /^(?:([^@:/]+)@)?(\[[^\]]+\]|[^@:/]+)(?::(\d{1,5}))?$/.exec(s);
  if (!m) return null;
  const port = m[3] ? Number(m[3]) : 22;
  if (port < 1 || port > 65535) return null;
  return { user: m[1] || "", host: m[2].replace(/^\[|\]$/g, ""), port };
}

function targetString(t) {
  return `${t.user ? `${t.user}@` : ""}${t.host}${t.port && t.port !== 22 ? `:${t.port}` : ""}`;
}

/** The OpenSSH client: Windows' built-in one, else `ssh` on PATH. */
function findSsh({ exists = fs.existsSync, env = process.env } = {}) {
  if (IS_WIN) {
    const root = env.SystemRoot || "C:\\Windows";
    for (const p of [path.join(root, "System32", "OpenSSH", "ssh.exe"), path.join(root, "Sysnative", "OpenSSH", "ssh.exe")]) {
      if (exists(p)) return p;
    }
  }
  const r = spawnSync(IS_WIN ? "where" : "which", ["ssh"], { encoding: "utf8", windowsHide: true });
  const first = (r.stdout || "").split(/\r?\n/).find(Boolean);
  return first ? first.trim() : "";
}

/** Common options: never prompt, fail fast, keep the connection alive. */
function baseArgs(t, keyFile) {
  const a = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=12", "-o", "ServerAliveInterval=20",
    "-o", "ServerAliveCountMax=3", "-o", "StrictHostKeyChecking=accept-new"];
  if (t.port && t.port !== 22) a.push("-p", String(t.port));
  if (keyFile) a.push("-i", keyFile, "-o", "IdentitiesOnly=yes");
  return a;
}

function tunnelArgs(t, { keyFile = "", localPort, remotePort = 8000 } = {}) {
  return [...baseArgs(t, keyFile), "-N", "-T", "-o", "ExitOnForwardFailure=yes",
    "-L", `127.0.0.1:${localPort}:127.0.0.1:${remotePort}`, targetString({ ...t, port: 22 })];
}

// Finds the agent on the server and mints a one-time pairing code as JSON. The
// standard install (deploy/install.sh) runs as the `namma` user in
// /opt/namma-agent, so the command runs as whoever owns its data folder.
const PAIR_SCRIPT = [
  'd=""; for c in "${NAMMA_INSTALL_DIR:-}" /opt/namma-agent "$HOME/namma-agent" "$HOME/Namma-Agent" "$HOME/AGI"; do',
  '  if [ -n "$c" ] && [ -x "$c/.venv/bin/python" ]; then d="$c"; break; fi; done;',
  'if [ -n "$d" ]; then cd "$d" || exit 3; o=$(stat -c %U "$d/data" 2>/dev/null || id -un);',
  '  if [ "$o" != "$(id -un)" ]; then sudo -n -u "$o" "$d/.venv/bin/python" -m namma_agent devices pair --json;',
  '  else "$d/.venv/bin/python" -m namma_agent devices pair --json; fi;',
  'elif command -v namma >/dev/null 2>&1; then namma devices pair --json;',
  'else echo \'{"error":"Namma Agent was not found on this server."}\'; fi',
].join(" ");

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.once("error", reject);
    srv.listen(0, "127.0.0.1", () => { const { port } = srv.address(); srv.close(() => resolve(port)); });
  });
}

function portOpen(port, timeout = 800) {
  return new Promise((resolve) => {
    const s = net.connect({ port, host: "127.0.0.1" });
    const done = (ok) => { s.destroy(); resolve(ok); };
    s.setTimeout(timeout, () => done(false));
    s.once("connect", () => done(true));
    s.once("error", () => done(false));
  });
}

/** Turn ssh's stderr into something a person can act on. */
function explain(stderr) {
  const e = String(stderr || "");
  if (/Permission denied/i.test(e)) return "The server refused the SSH key. Pick the key you use for this server (the .key / .pem file), or add it to ssh-agent.";
  if (/Could not resolve hostname/i.test(e)) return "That server name doesn't resolve. Check the address.";
  if (/Connection timed out|Operation timed out|timed out/i.test(e)) return "The server didn't answer on the SSH port. Is it running, and is port 22 open?";
  if (/Connection refused/i.test(e)) return "The server refused the SSH connection (wrong port?).";
  if (/Host key verification failed|REMOTE HOST IDENTIFICATION HAS CHANGED/i.test(e)) return "The server's SSH host key changed. If you rebuilt it, remove the old entry from ~/.ssh/known_hosts.";
  if (/bad permissions|UNPROTECTED PRIVATE KEY/i.test(e)) return "SSH won't use that key because other users can read it. Restrict the file's permissions to your account.";
  if (/forwarding failed|cannot listen/i.test(e)) return "SSH couldn't set up the port forward.";
  const last = e.trim().split(/\r?\n/).filter(Boolean).pop();
  return last ? `SSH: ${last}` : "SSH failed.";
}

class SshTunnel {
  constructor({ target, keyFile = "", remotePort = 8000, log = () => {}, sshPath } = {}) {
    this.target = typeof target === "string" ? parseTarget(target) : target;
    this.keyFile = keyFile;
    this.remotePort = Number(remotePort) || 8000;
    this.log = log;
    this.ssh = sshPath || findSsh();
    this.proc = null;
    this.localPort = 0;
    this.stderr = "";
    this.stopped = false;
    this.restarts = 0;
    this.onDrop = null;          // called when the tunnel dies unexpectedly
  }

  get url() { return `http://127.0.0.1:${this.localPort}`; }

  /** Open the forward; resolves {ok} or {ok:false, error}. */
  async start(timeoutMs = 20000) {
    if (!this.target) return { ok: false, error: "Enter the server as user@host, e.g. ubuntu@203.0.113.7" };
    if (!this.ssh) return { ok: false, error: "No SSH client found. On Windows: Settings → System → Optional features → OpenSSH Client." };
    if (this.keyFile && !fs.existsSync(this.keyFile)) return { ok: false, error: `Key file not found: ${this.keyFile}` };
    this.stopped = false;
    if (!this.localPort) this.localPort = await freePort();
    const args = tunnelArgs(this.target, { keyFile: this.keyFile, localPort: this.localPort, remotePort: this.remotePort });
    this.log(`ssh: tunnel 127.0.0.1:${this.localPort} -> ${targetString(this.target)}:127.0.0.1:${this.remotePort}`);
    this.stderr = "";
    const proc = spawn(this.ssh, args, { windowsHide: true, stdio: ["ignore", "ignore", "pipe"] });
    this.proc = proc;
    proc.stderr.setEncoding("utf8");
    proc.stderr.on("data", (c) => { this.stderr = (this.stderr + c).slice(-4000); });
    let exited = false;
    proc.on("exit", (code) => {
      exited = true;
      if (this.proc === proc) this.proc = null;
      if (!this.stopped) {
        this.log(`ssh: tunnel exited (${code}) ${this.stderr.trim().split(/\r?\n/).pop() || ""}`);
        this._reconnect();
      }
    });
    const until = Date.now() + timeoutMs;
    while (Date.now() < until) {
      if (exited) return { ok: false, error: explain(this.stderr) };
      if (await portOpen(this.localPort)) return { ok: true, url: this.url };
      await new Promise((r) => setTimeout(r, 300));
    }
    this.stop();
    return { ok: false, error: explain(this.stderr) || "The SSH tunnel didn't come up in time." };
  }

  _reconnect() {
    if (this.stopped || this._timer) return;
    const delay = Math.min(30000, 1000 * 2 ** Math.min(this.restarts, 5));
    this.restarts += 1;
    if (this.onDrop) { try { this.onDrop(); } catch { /* ignore */ } }
    this._timer = setTimeout(async () => {
      this._timer = null;
      if (this.stopped) return;
      const r = await this.start();
      if (r.ok) this.restarts = 0;
    }, delay);
  }

  stop() {
    this.stopped = true;
    if (this._timer) { clearTimeout(this._timer); this._timer = null; }
    if (this.proc) { try { this.proc.kill(); } catch { /* gone */ } }
    this.proc = null;
  }

  /** Run one command on the server; resolves {code, stdout, stderr}. */
  run(command, timeoutMs = 30000) {
    return new Promise((resolve) => {
      if (!this.ssh || !this.target) { resolve({ code: -1, stdout: "", stderr: "no ssh" }); return; }
      const args = [...baseArgs(this.target, this.keyFile), "-T", targetString({ ...this.target, port: 22 }), command];
      const p = spawn(this.ssh, args, { windowsHide: true });
      let out = ""; let err = "";
      p.stdout.setEncoding("utf8"); p.stderr.setEncoding("utf8");
      p.stdout.on("data", (c) => { out += c; });
      p.stderr.on("data", (c) => { err += c; });
      const t = setTimeout(() => { try { p.kill(); } catch { /* gone */ } }, timeoutMs);
      p.on("close", (code) => { clearTimeout(t); resolve({ code, stdout: out, stderr: err }); });
      p.on("error", (e) => { clearTimeout(t); resolve({ code: -1, stdout: out, stderr: String(e.message) }); });
    });
  }

  /** Mint a pairing code on the server over SSH. {ok, code} or {ok:false, error}. */
  async mintCode() {
    const r = await this.run(PAIR_SCRIPT);
    const line = (r.stdout || "").split(/\r?\n/).reverse().find((l) => l.trim().startsWith("{"));
    if (line) {
      try {
        const j = JSON.parse(line);
        if (j.code) return { ok: true, code: j.code };
        if (j.error) return { ok: false, error: j.error };
      } catch { /* fall through */ }
    }
    if (/sudo: a password is required/i.test(r.stderr)) {
      return { ok: false, error: "Couldn't make a pairing code automatically (sudo needs a password). Run `namma devices pair` on the server and enter the code." };
    }
    return { ok: false, error: r.code === 0 ? "The server didn't return a pairing code." : explain(r.stderr) };
  }
}

/** Default private keys to offer in the picker (only those that exist). */
function defaultKeys(home = os.homedir(), exists = fs.existsSync) {
  return ["id_ed25519", "id_ecdsa", "id_rsa"].map((n) => path.join(home, ".ssh", n)).filter((p) => exists(p));
}

module.exports = { SshTunnel, parseTarget, targetString, tunnelArgs, findSsh, explain, defaultKeys, PAIR_SCRIPT };
