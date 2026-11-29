import { useEffect, useState } from "react";
import { getSessionChanges, revertSessionChange } from "../../api.js";
import RoleEmblem from "../RoleEmblem.jsx";
import { IconChevronDown, IconChevronRight, IconX } from "@tabler/icons-react";

// Phase 12–13 chat furniture for the locked rooms.

// A normal chat that is really learning / project work → point at the room.
export function RouteBanner({ hint, onGo, onDismiss }) {
  if (!hint) return null;
  const learning = hint.target === "learning";
  return (
    <div role="status" data-testid="route-banner"
         className="mb-2 flex items-center gap-3 rounded-xl border border-brand-soft/60 bg-accent-wash px-3.5 py-2.5">
      <span className="grid place-items-center h-8 w-8 rounded-lg bg-surface-raised text-accent shrink-0">
        <RoleEmblem role={learning ? "magister" : "faber"} size={18} />
      </span>
      <div className="flex-1 min-w-0 text-sm">
        <div className="font-medium text-fg">
          {learning
            ? `Learning ${hint.label ? `“${hint.label}”` : "something"}? Magister can teach it properly.`
            : `Building ${hint.label ? `“${hint.label}”` : "a project"}? Faber can work in your code.`}
        </div>
        <div className="text-fg-muted text-xs mt-0.5">
          {learning
            ? "The Learning Room gives you a path, visuals, real questions with feedback, and tracks your mastery."
            : "Projects give a locked coding agent: reads your repo, edits, runs tests, shows every change."}
        </div>
      </div>
      <button type="button" onClick={onGo}
              className="shrink-0 px-3 py-1.5 rounded-full bg-brand text-white text-sm font-medium hover:bg-brand-deep">
        {learning ? "Open the Learning Room" : "Open Projects"}
      </button>
      <button type="button" onClick={onDismiss} aria-label="Dismiss" className="shrink-0 text-fg-subtle hover:text-fg">
        <IconX size={16} />
      </button>
    </div>
  );
}

const PHASE_LABEL = {
  warmup: "Warm-up", teach: "Teaching", check: "Checking", feedback: "Feedback",
  remediate: "Re-teaching", gate: "Confidence check", done: "Complete",
};

function masteryTone(p) {
  if (p == null) return "bg-surface-sunken text-fg-subtle";
  if (p >= 0.95) return "bg-success/15 text-success";
  if (p >= 0.7) return "bg-accent-wash text-accent";
  if (p >= 0.4) return "bg-warning/15 text-warning";
  return "bg-danger/15 text-danger";
}

// Magister's lesson state, live from the behaviour tree: phase + objectives
// with their mastery (BKT), plus the latest suggestions as chips.
export function LessonStrip({ lesson, suggestions, onSuggestion, onAskDoubt }) {
  const [open, setOpen] = useState(false);
  if (!lesson) return null;
  const objs = lesson.objectives || [];
  const mastered = objs.filter((o) => (o.p_known || 0) >= 0.95).length;
  const started = objs.filter((o) => o.p_known != null && o.p_known < 0.95).length;
  return (
    <div className="mb-2 rounded-xl border border-border bg-surface-raised/80 px-3 py-2" data-testid="lesson-strip">
      <div className="flex items-center gap-2">
      <button type="button" onClick={() => setOpen((o) => !o)} className="flex-1 min-w-0 flex items-center gap-2 text-sm">
        <RoleEmblem role="magister" size={15} className="text-accent" />
        <span className="font-medium text-fg">{PHASE_LABEL[lesson.phase] || "Lesson"}</span>
        {objs.length > 0 && (
          <span className="text-fg-muted text-xs">
            · {mastered}/{objs.length} mastered{started > 0 ? ` · ${started} in progress` : ""}
          </span>
        )}
        <span className="flex-1" />
        {/* One track per objective, filled to its mastery (BKT p_known). */}
        <span className="flex gap-1">
          {objs.map((o) => (
            <span key={o.id} title={`${o.text} — ${o.p_known == null ? "not assessed" : Math.round(o.p_known * 100) + "%"}`}
                  className="h-2 w-7 rounded-full bg-surface-sunken overflow-hidden" data-testid="mastery-track">
              <span className={`block h-full rounded-full ${(o.p_known || 0) >= 0.95 ? "bg-success" : "bg-brand"}`}
                    style={{ width: `${Math.round((o.p_known || 0) * 100)}%` }} />
            </span>
          ))}
        </span>
        {open ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
      </button>
      {onAskDoubt && (
        <button type="button" onClick={onAskDoubt} aria-label="Ask a doubt"
                title="Ask a doubt in a side chat — the lesson keeps its place"
                className="shrink-0 inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-0.5 text-xs text-fg-muted hover:text-fg hover:border-brand">
          <RoleEmblem role="interpres" size={13} /> Ask a doubt
        </button>
      )}
      </div>
      {open && objs.length > 0 && (
        <ul className="mt-2 space-y-1">
          {objs.map((o) => (
            <li key={o.id} className="flex items-center gap-2 text-sm">
              <span className={`text-2xs rounded-full px-2 py-0.5 tabular-nums ${masteryTone(o.p_known)}`}>
                {o.p_known == null ? "—" : `${Math.round(o.p_known * 100)}%`}
              </span>
              <span className="text-fg-soft">{o.text}</span>
            </li>
          ))}
        </ul>
      )}
      {suggestions?.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {suggestions.slice(0, 3).map((s, i) => (
            <button key={i} type="button" onClick={() => onSuggestion?.(s)}
                    className="text-xs rounded-full border border-border px-2.5 py-1 text-fg-muted hover:text-fg hover:border-brand">
              {s.text}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// Faber's change log for this chat: every file it wrote, a diff, and revert.
export function ChangesPanel({ sessionId, signal, lastCheck }) {
  const [changes, setChanges] = useState([]);
  const [open, setOpen] = useState(false);
  const [show, setShow] = useState(null);
  const load = () => sessionId && getSessionChanges(sessionId).then((r) => setChanges(r?.changes || []));
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [sessionId, signal]);
  if (!changes.length && !lastCheck) return null;
  const added = changes.reduce((n, c) => n + (c.added || 0), 0);
  const removed = changes.reduce((n, c) => n + (c.removed || 0), 0);
  async function revert(path) {
    await revertSessionChange(sessionId, path);
    load();
  }
  return (
    <div className="mb-2 rounded-xl border border-border bg-surface-raised/80" data-testid="changes-panel">
      <button type="button" onClick={() => setOpen((o) => !o)} className="w-full flex items-center gap-2 px-3 py-2 text-sm">
        <RoleEmblem role="faber" size={15} className="text-accent" />
        <span className="font-medium text-fg">Changes</span>
        <span className="text-xs text-fg-muted">{changes.length} file{changes.length === 1 ? "" : "s"}</span>
        {changes.length > 0 && (
          <span className="text-xs tabular-nums"><span className="text-success">+{added}</span> <span className="text-danger">−{removed}</span></span>
        )}
        {lastCheck && (
          <span className={`text-2xs rounded-full px-2 py-0.5 ${lastCheck.ok ? "bg-success/15 text-success" : "bg-danger/15 text-danger"}`}>
            checks {lastCheck.ok ? "passing" : "failing"}
          </span>
        )}
        <span className="flex-1" />
        {open ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
      </button>
      {open && (
        <ul className="border-t border-border max-h-80 overflow-y-auto">
          {changes.map((c) => (
            <li key={c.path} className="px-3 py-1.5 border-b border-border/60 last:border-0">
              <div className="flex items-center gap-2 text-sm">
                <button type="button" onClick={() => setShow(show === c.path ? null : c.path)}
                        className="font-mono text-xs text-fg hover:underline truncate text-left flex-1">
                  {c.created ? "＋ " : ""}{c.path}
                </button>
                <span className="text-xs tabular-nums"><span className="text-success">+{c.added}</span> <span className="text-danger">−{c.removed}</span></span>
                <button type="button" onClick={() => revert(c.path)} className="text-xs text-fg-muted hover:text-danger">Revert</button>
              </div>
              {show === c.path && (
                <pre className="mt-1.5 text-2xs leading-snug rounded-lg bg-surface-sunken p-2 overflow-x-auto">
                  {(c.diff || "").split("\n").map((ln, i) => (
                    <div key={i} className={ln.startsWith("+") && !ln.startsWith("+++") ? "text-success"
                      : ln.startsWith("-") && !ln.startsWith("---") ? "text-danger"
                      : ln.startsWith("@@") ? "text-accent" : ""}>{ln || " "}</div>
                  ))}
                </pre>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
