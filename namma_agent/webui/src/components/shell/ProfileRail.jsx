import { useEffect, useState } from "react";
import { IconPlus } from "@tabler/icons-react";
import { fetchPersonas, setPersona } from "../../api.js";
import PersonaPortrait from "../PersonaPortrait.jsx";

// Phase 9 W1: the sidebar's profile rail (Hermes layout). One round avatar per
// persona; the active one is ringed. Click to switch who answers; "+" opens
// Settings → Persona. Collapsed sidebars show just the active avatar.
// Portraits (2026-11-27): PersonaPortrait draws each persona like the home
// logo, a solid coin with a theme-tinted engraving; the default persona is the
// logo itself.
export { monogram, personaTone } from "../PersonaPortrait.jsx";

export function Avatar({ persona, size = 28, active = false }) {
  return <PersonaPortrait persona={persona} size={size} active={active} />;
}

export default function ProfileRail({ expanded = true, onManage }) {
  const [list, setList] = useState([]);
  const [active, setActive] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => {
    const load = () => fetchPersonas().then((r) => { if (r) { setList(r.personas || []); setActive(r.active || ""); } });
    load();
    window.addEventListener("namma-personas-changed", load);
    return () => window.removeEventListener("namma-personas-changed", load);
  }, []);

  async function pick(id) {
    if (id === active || busy) return;
    const prev = active;
    setActive(id); setBusy(id);
    try {
      const r = await setPersona(id);
      if (r && r.ok === false) setActive(prev);
      else {
        const p = list.find((x) => x.id === id);
        window.dispatchEvent(new CustomEvent("namma-personas-changed",
          { detail: { switched: id, name: p ? `${p.name}${p.title ? `, ${p.title}` : ""}` : id } }));
      }
    } catch { setActive(prev); }
    setBusy("");
  }

  if (!list.length) return null;
  const shown = expanded ? list : list.filter((p) => p.id === active).slice(0, 1);
  return (
    <div role="radiogroup" aria-label="Persona" data-testid="profile-rail"
         className={`flex items-center gap-2 ${expanded ? "px-1 flex-wrap" : "flex-col"}`}>
      {shown.map((p) => (
        <button key={p.id} type="button" role="radio" aria-checked={p.id === active}
                aria-label={`Persona: ${p.name}${p.title ? `, ${p.title}` : ""}`}
                title={`${p.name}${p.title ? `, ${p.title}` : ""}${p.tone ? ` — ${p.tone}` : ""}`}
                onClick={() => pick(p.id)} disabled={!!busy}
                className="rounded-full transition-transform duration-fast hover:scale-105 disabled:opacity-60">
          <Avatar persona={p} active={p.id === active} />
        </button>
      ))}
      {expanded && (
        <button type="button" onClick={onManage} aria-label="Manage personas" title="Manage personas"
                className="grid place-items-center h-7 w-7 rounded-full border border-dashed border-border text-fg-muted hover:text-fg hover:border-accent">
          <IconPlus size={14} stroke={1.8} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
