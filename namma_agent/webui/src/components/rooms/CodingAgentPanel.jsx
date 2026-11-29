import { useEffect, useState } from "react";
import { getProjectAgent, newProjectSession, setProjectAgent } from "../../api.js";
import RoleEmblem from "../RoleEmblem.jsx";
import Toolkit from "./Toolkit.jsx";

// Phase 13: the project's coding agent — Faber (build) and Mensor (plan) work
// in the project's workspace folder. Here the user points them at the folder,
// sees what was detected (stack, git, AGENTS.md, check commands), overrides the
// check commands, and starts the fixed workflows (/init, /review, /test).
export default function CodingAgentPanel({ projectId, openChat, sendToSession, onChanged }) {
  const [info, setInfo] = useState(null);
  const [ws, setWs] = useState("");
  const [checks, setChecks] = useState({ test: "", lint: "", types: "" });
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const load = () => getProjectAgent(projectId).then((r) => {
    if (!r || r.detail) return;
    setInfo(r);
    setWs(r.workspace || "");
    setChecks({ test: "", lint: "", types: "", ...(r.checks || {}) });
  });
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [projectId]);
  if (!info) return null;

  async function saveWorkspace() {
    setSaving(true); setErr("");
    const r = await setProjectAgent(projectId, { workspace: ws.trim() });
    setSaving(false);
    if (!r || r.detail) { setErr(r?.detail || "Couldn't save the folder."); return; }
    setInfo(r); onChanged?.();
  }
  async function saveChecks() {
    const r = await setProjectAgent(projectId, { checks });
    if (r && !r.detail) setInfo(r);
  }
  async function runCommand(cmd) {
    const r = await newProjectSession(projectId);
    if (!r?.session_id) return;
    openChat(r.session_id);
    // Let the chat open, then send the command into it (as Faber).
    setTimeout(() => sendToSession?.(r.session_id, cmd, "build"), 400);
  }

  const detected = info.detected_checks || {};
  return (
    <section className="rounded-2xl border border-border bg-surface-raised p-4" data-testid="coding-agent">
      <div className="flex items-center gap-2 mb-1">
        <RoleEmblem role="faber" size={18} className="text-accent" />
        <h2 className="font-medium">Coding agent</h2>
        <span className="text-xs text-fg-subtle">Faber builds · Mensor plans</span>
      </div>
      <p className="text-sm text-fg-subtle mb-3">
        Point the agents at your code folder. Chats in this project are locked to them: they read the repo,
        edit precisely, run your checks and show every change (with revert).
      </p>

      <label className="block text-sm text-fg-muted mb-1">Workspace folder</label>
      <div className="flex gap-2">
        <input value={ws} onChange={(e) => setWs(e.target.value)} aria-label="Workspace folder"
               placeholder="e.g. D:\code\my-app"
               className="flex-1 rounded-lg px-3 py-2 text-sm font-mono bg-surface-sunken border border-border outline-none focus:border-brand" />
        <button onClick={saveWorkspace} disabled={saving || ws === (info.workspace || "")}
                className="px-3 py-2 rounded-lg bg-brand text-white hover:bg-brand-deep disabled:opacity-50 text-sm">
          {saving ? "Saving…" : "Save"}
        </button>
      </div>
      {err && <div className="text-sm text-danger mt-1.5">{err}</div>}

      {info.exists && (
        <>
          <div className="mt-3 flex flex-wrap gap-1.5 text-xs">
            {(info.stack || []).map((s) => <span key={s} className="rounded-full bg-surface-sunken px-2.5 py-1">{s}</span>)}
            {info.git
              ? <span className="rounded-full bg-surface-sunken px-2.5 py-1">git · {info.git.branch} · {info.git.changed} changed</span>
              : <span className="rounded-full bg-surface-sunken px-2.5 py-1 text-fg-subtle">not a git repo</span>}
            <span className={`rounded-full px-2.5 py-1 ${info.agents_md ? "bg-success/15 text-success" : "bg-warning/15 text-warning"}`}>
              {info.agents_md ? `${info.agents_md} found` : "no AGENTS.md yet"}
            </span>
          </div>

          <div className="mt-3 flex flex-wrap gap-2">
            {!info.agents_md && (
              <button onClick={() => runCommand("/init")} className="px-3 py-1.5 rounded-full bg-brand text-white text-sm hover:bg-brand-deep">
                Generate AGENTS.md
              </button>
            )}
            <button onClick={() => runCommand("/review")} className="px-3 py-1.5 rounded-full border border-border text-sm hover:border-brand">Review changes</button>
            <button onClick={() => runCommand("/test")} className="px-3 py-1.5 rounded-full border border-border text-sm hover:border-brand">Run checks</button>
          </div>

          <div className="mt-4">
            <div className="text-sm text-fg-muted mb-1.5">Check commands <span className="text-fg-subtle">(blank = auto-detected)</span></div>
            <div className="grid sm:grid-cols-3 gap-2">
              {["test", "lint", "types"].map((k) => (
                <label key={k} className="text-xs text-fg-subtle">
                  {k}
                  <input value={checks[k] || ""} onChange={(e) => setChecks((c) => ({ ...c, [k]: e.target.value }))}
                         onBlur={saveChecks} placeholder={detected[k] || "none detected"}
                         className="mt-0.5 w-full rounded-lg px-2.5 py-1.5 text-sm font-mono bg-surface-sunken border border-border outline-none focus:border-brand" />
                </label>
              ))}
            </div>
          </div>

          {info.last_plan && (
            <div className="mt-3 text-sm text-fg-muted">
              Latest plan (Mensor): <b className="text-fg">{info.last_plan.title}</b> — <code className="text-xs">{info.last_plan.path}</code>
            </div>
          )}
        </>
      )}

      <Toolkit agents={info.agents} crew={info.crew} className="mt-4" />
    </section>
  );
}
