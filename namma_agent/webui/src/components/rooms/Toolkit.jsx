import { useState } from "react";
import RoleEmblem from "../RoleEmblem.jsx";
import { IconChevronDown, IconChevronRight } from "@tabler/icons-react";

// The tool catalogue of a room's locked agents (from /api/rooms/catalog) — what
// each agent can do, which tools change things (they ask first), and the crew.
export default function Toolkit({ agents = [], crew = [], className = "" }) {
  const [open, setOpen] = useState(false);
  if (!agents.length) return null;
  const total = agents.reduce((n, a) => n + a.tools.filter((t) => t.available).length, 0);
  return (
    <div className={`rounded-xl border border-border ${className}`} data-testid="toolkit">
      <button type="button" onClick={() => setOpen((o) => !o)}
              className="w-full flex items-center gap-2 px-3 py-2 text-sm">
        <span className="font-medium text-fg">Toolkit</span>
        <span className="text-xs text-fg-subtle">{agents.map((a) => a.role).join(" · ")} · {total} tools</span>
        <span className="flex-1" />
        {open ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
      </button>
      {open && (
        <div className="border-t border-border p-3 space-y-4">
          {agents.map((a) => (
            <div key={a.id}>
              <div className="flex items-center gap-2 mb-1.5">
                <RoleEmblem role={a.emblem} size={16} className="text-accent" />
                <span className="font-medium text-sm">{a.role}</span>
                <span className="text-xs text-fg-subtle">{a.title} — {a.description}</span>
              </div>
              <ul className="grid sm:grid-cols-2 gap-x-4 gap-y-1">
                {a.tools.filter((t) => t.available).map((t) => (
                  <li key={t.name} className="text-xs leading-snug">
                    <code className="text-fg">{t.name}</code>
                    {t.destructive && <span className="ml-1 text-2xs text-warning" title="Asks before running">· asks first</span>}
                    {t.description && <span className="text-fg-subtle"> — {t.description}</span>}
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {crew.length > 0 && (
            <div>
              <div className="font-medium text-sm mb-1.5">Crew <span className="text-xs text-fg-subtle font-normal">— sub-agents Faber dispatches</span></div>
              <ul className="grid sm:grid-cols-2 gap-x-4 gap-y-1">
                {crew.map((c) => (
                  <li key={c.id} className="text-xs"><b className="text-fg">{c.name}</b> <span className="text-fg-subtle">({c.title}) — {c.tone}</span></li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
