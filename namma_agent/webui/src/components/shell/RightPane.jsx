import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { IconArrowBackUp, IconFile, IconFileText, IconPaperclip, IconPhoto, IconPlayerPlay, IconWorld } from "@tabler/icons-react";
import RunsPanel from "../RunsPanel.jsx";
import TodoPanel from "../TodoPanel.jsx";
import FilePreview from "./FilePreview.jsx";
import DoubtChat from "../rooms/DoubtChat.jsx";
import { collectChatFiles } from "../../chatFiles.js";
import { isDesktop } from "../../desktop.js";
import { jumpToMessage, promptGroups } from "../../promptGroups.js";

// Phase 9 (Hermes layout): the right-hand working-context pane: the chat's
// sub-agent runs, its plans, the files it touched, and a preview of one of
// them. Panes keep their state while hidden. When open, the chat stops
// docking Runs/Plan above the composer.
//
// 2026-11-27 (owner request): everything is grouped by the prompt that
// produced it, newest first; each group's header jumps back to that prompt in
// the chat. The pane is resizable from its left edge (drag, or the arrow keys
// on the handle); the width is remembered.
export const RIGHT_PANE_TABS = [
  { id: "runs", label: "Runs" },
  { id: "plan", label: "Plan" },
  { id: "files", label: "Files" },
  { id: "preview", label: "Preview" },
];

const KIND_ICON = { image: IconPhoto, html: IconWorld, pdf: IconFileText, text: IconFileText, audio: IconPlayerPlay, video: IconPlayerPlay };

export const PANE_WIDTH_KEY = "namma-right-pane-width";
export const PANE_MIN = 280;
const PANE_DEFAULT = 340;
export const paneMax = () => Math.max(PANE_MIN, Math.min(900, Math.round((typeof window !== "undefined" ? window.innerWidth : 1280) * 0.7)));
export const clampWidth = (w) => Math.min(paneMax(), Math.max(PANE_MIN, Math.round(Number(w) || PANE_DEFAULT)));

function usePaneWidth() {
  const [width, setWidth] = useState(() => {
    try { return clampWidth(localStorage.getItem(PANE_WIDTH_KEY) || PANE_DEFAULT); } catch { return PANE_DEFAULT; }
  });
  useEffect(() => { try { localStorage.setItem(PANE_WIDTH_KEY, String(width)); } catch { /* private mode */ } }, [width]);
  useEffect(() => {
    const onResize = () => setWidth((w) => clampWidth(w));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return [width, setWidth];
}

function ResizeHandle({ width, setWidth }) {
  const drag = useRef(null);
  const onPointerDown = (e) => {
    e.preventDefault();
    drag.current = { x: e.clientX, w: width };
    e.currentTarget.setPointerCapture?.(e.pointerId);
    document.body.classList.add("select-none");
  };
  const onPointerMove = (e) => {
    if (!drag.current) return;
    setWidth(clampWidth(drag.current.w + (drag.current.x - e.clientX)));   // dragging left widens
  };
  const end = (e) => {
    if (!drag.current) return;
    drag.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    document.body.classList.remove("select-none");
  };
  const onKeyDown = (e) => {
    const step = e.shiftKey ? 64 : 16;
    if (e.key === "ArrowLeft") { e.preventDefault(); setWidth((w) => clampWidth(w + step)); }
    if (e.key === "ArrowRight") { e.preventDefault(); setWidth((w) => clampWidth(w - step)); }
    if (e.key === "Home") { e.preventDefault(); setWidth(paneMax()); }
    if (e.key === "End") { e.preventDefault(); setWidth(PANE_MIN); }
  };
  return (
    <div role="separator" aria-orientation="vertical" aria-label="Resize the side panel" tabIndex={0}
         aria-valuemin={PANE_MIN} aria-valuemax={paneMax()} aria-valuenow={width}
         onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={end} onPointerCancel={end}
         onKeyDown={onKeyDown} onDoubleClick={() => setWidth(PANE_DEFAULT)}
         data-testid="pane-resize"
         className="app-no-drag absolute left-0 top-0 bottom-0 -translate-x-1/2 w-2 z-10 cursor-col-resize group focus:outline-none">
      <span className="absolute left-1/2 top-0 bottom-0 w-px -translate-x-1/2 bg-transparent group-hover:bg-accent/60 group-focus-visible:bg-accent group-active:bg-accent transition-colors" />
    </div>
  );
}

function PromptHeader({ group }) {
  if (!group.messageId) {
    return <div className="text-2xs font-semibold uppercase tracking-wider text-fg-subtle mb-1.5">{group.text}</div>;
  }
  return (
    <button type="button" onClick={() => jumpToMessage(group.messageId)} title={`Go to this prompt in the chat:\n${group.text}`}
            data-prompt-jump={group.messageId}
            className="w-full mb-1.5 flex items-start gap-1.5 rounded-md px-1.5 py-1 text-left text-xs text-fg-soft hover:bg-surface-hover hover:text-fg">
      <IconArrowBackUp size={14} stroke={1.8} className="mt-px shrink-0 text-accent" aria-hidden="true" />
      <span className="line-clamp-2 break-words">{group.text || "(attachment)"}</span>
    </button>
  );
}

const Group = ({ group, children }) => (
  <section className="pb-3 mb-3 border-b border-border last:border-b-0 last:mb-0" data-prompt-group={group.key}>
    <PromptHeader group={group} />
    {children}
  </section>
);

export default function RightPane({ runs = [], todos = [], todosFor = null, messages = [], working = false, onClose,
                                    doubt = null, focusTab = null }) {
  const files = useMemo(() => collectChatFiles(messages), [messages]);
  const groups = useMemo(() => promptGroups({ messages, runs, todos, todosFor, files }),
                         [messages, runs, todos, todosFor, files]);
  const planGroups = groups.filter((g) => g.plan && g.plan.length);
  const [tab, setTab] = useState(focusTab?.tab || (runs.length || !planGroups.length ? "runs" : "plan"));
  // "Ask a doubt" (Phase 12) opens the panel straight on the Doubts tab.
  useEffect(() => { if (focusTab?.tab) setTab(focusTab.tab); }, [focusTab]);
  // Leaving a module chat: the Doubts tab goes away, so fall back to Runs.
  useEffect(() => { if (!doubt && tab === "doubts") setTab("runs"); }, [doubt, tab]);
  const tabs = doubt ? [{ id: "doubts", label: "Doubts" }, ...RIGHT_PANE_TABS] : RIGHT_PANE_TABS;
  const [selected, setSelected] = useState(null);
  const [width, setWidth] = usePaneWidth();
  // Keep the preview on the same file while the list refreshes; drop it when
  // the chat changes and the file is gone.
  const current = selected && files.find((f) => f.key === selected);
  const counts = { runs: runs.length, plan: planGroups.length, files: files.length };
  const open = useCallback((f) => { setSelected(f.key); setTab("preview"); }, []);
  const newestKey = groups[0]?.key;

  return (
    // Wide windows: a column beside the chat. Below 1024px it floats over the
    // chat as a drawer instead, so it never squeezes the conversation.
    <aside aria-label="Side panel" style={{ width }}
           className="relative max-w-[85vw] shrink-0 flex flex-col border-l border-border bg-surface max-lg:fixed max-lg:top-0 max-lg:bottom-7 max-lg:right-0 max-lg:z-30 max-lg:shadow-overlay">
      <ResizeHandle width={width} setWidth={setWidth} />
      {/* The band row sits under the fixed tools (Settings, panel toggle) and,
          on desktop, the window controls: together they take most of a narrow
          panel, so the tabs get their own row below it and never clip. */}
      <div data-chrome className={`h-[var(--titlebar-height)] shrink-0 ${isDesktop() ? "app-drag" : ""}`} />
      <div role="tablist" aria-label="Side panel"
           className="flex items-center gap-0.5 px-2 h-9 shrink-0 border-b border-border overflow-x-auto">
        {tabs.map((t) => (
          <button key={t.id} role="tab" type="button" aria-selected={tab === t.id} onClick={() => setTab(t.id)}
                  className={`h-7 px-2.5 rounded-md text-sm shrink-0 ${tab === t.id ? "bg-accent-wash text-fg font-medium" : "text-fg-muted hover:text-fg hover:bg-surface-hover"}`}>
            {t.label}
            {counts[t.id] > 0 && <span className="ml-1 text-xs text-fg-subtle">{counts[t.id]}</span>}
          </button>
        ))}
      </div>
      <div role="tabpanel" className={`flex-1 min-h-0 p-3 ${tab === "doubts" ? "flex flex-col" : "overflow-y-auto"}`}>
        {tab === "doubts" && doubt && <DoubtChat {...doubt} />}
        {tab === "runs" && (runs.length
          ? groups.filter((g) => g.runs.length).map((g) => (
              <Group key={g.key} group={g}><RunsPanel runs={g.runs} docked={false} showHeader={false} /></Group>))
          : <p className="text-sm text-fg-muted">No sub-agents in this chat yet. When the agent delegates work, each Legatus shows up here under the prompt that started it.</p>)}
        {tab === "plan" && (planGroups.length
          ? planGroups.map((g) => (
              <Group key={g.key} group={g}><TodoPanel todos={g.plan} working={working && g.key === newestKey} /></Group>))
          : <p className="text-sm text-fg-muted">No plan yet. Multi-step tasks show their checklist here, under the prompt they belong to.</p>)}
        {tab === "files" && (files.length ? groups.filter((g) => g.files.length).map((g) => (
          <Group key={g.key} group={g}>
            <ul className="space-y-0.5" aria-label="Files for this prompt">
              {g.files.map((f) => {
                const Icon = f.source === "attachment" ? IconPaperclip : (KIND_ICON[f.kind] || IconFile);
                return (
                  <li key={f.key}>
                    <button type="button" onClick={() => open(f)} aria-current={current?.key === f.key ? "true" : undefined}
                            className={`w-full flex items-center gap-2 px-2 py-1.5 rounded-md text-left text-sm hover:bg-surface-sunken ${current?.key === f.key ? "bg-accent-wash" : ""}`}>
                      <Icon size={15} stroke={1.7} className="shrink-0 text-fg-muted" aria-hidden="true" />
                      <span className="truncate flex-1 text-fg" title={f.name}>{f.name}</span>
                      <span className="shrink-0 text-2xs text-fg-subtle">{f.source === "attachment" ? "attached" : f.kind}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </Group>
        )) : <p className="text-sm text-fg-muted">No files yet. What you attach and what the agent makes (diagrams, images, pages, documents) gather here, under their prompt.</p>)}
        {tab === "preview" && (
          <>
            {current && (() => {
              const g = groups.find((x) => x.files.some((f) => f.key === current.key));
              return g ? <PromptHeader group={g} /> : null;
            })()}
            <FilePreview file={current || null} />
          </>
        )}
      </div>
    </aside>
  );
}
