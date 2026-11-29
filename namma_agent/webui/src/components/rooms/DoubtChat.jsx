import { useEffect, useRef, useState } from "react";
import { openDoubtDesk } from "../../api.js";
import { ChatSendContext, QuestionStateContext } from "../../chatContexts.js";
import Message from "../Message.jsx";
import RoleEmblem from "../RoleEmblem.jsx";
import { IconPlayerStopFilled, IconSend } from "@tabler/icons-react";

// Phase 12: the side doubt desk. A module's own little chat, answered by
// Interpres, which reads the lesson Magister is giving in the main chat (its
// explanations, diagrams, the open question, the learner's answers) — so the
// learner can ask "wait, why…?" without interrupting the lesson. Each doubt is
// shared back with Magister so the lesson can address a gap it reveals.
const STARTERS = ["Explain that last part more simply", "Give me another example", "Why does this matter?"];
const EMPTY_SLICE = { messages: [], status: "idle", timeline: [] };
const NO_QUESTIONS = { questions: {}, graded: {} };

export default function DoubtChat({ topicId, moduleId, moduleTitle, sessionData = {}, hydrateSession, sendIn, stopIn }) {
  const [sid, setSid] = useState(null);
  const [text, setText] = useState("");
  const [err, setErr] = useState("");
  const scrollRef = useRef(null);

  useEffect(() => {
    let alive = true;
    setSid(null); setErr("");
    if (!topicId || !moduleId) return undefined;
    openDoubtDesk(topicId, moduleId).then((r) => {
      if (!alive) return;
      if (!r?.session_id) { setErr("Couldn't open the doubt desk."); return; }
      setSid(r.session_id);
      hydrateSession?.(r.session_id);
    });
    return () => { alive = false; };
  }, [topicId, moduleId, hydrateSession]);

  const slice = (sid && sessionData[sid]) || EMPTY_SLICE;
  const messages = slice.messages || [];
  const busy = ["thinking", "queued", "stopping"].includes(slice.status);
  const last = messages[messages.length - 1];
  const waiting = busy && (!last || last.role !== "assistant" || !last.content);
  const lastAssistantId = [...messages].reverse().find((m) => m.role === "assistant")?.id;

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, slice.status]);

  function ask(t) {
    const q = (t ?? text).trim();
    if (!q || !sid || busy) return;
    if (sendIn?.(sid, q)) setText("");
  }

  return (
    <div className="flex flex-col h-full min-h-0 -m-3" data-testid="doubt-chat">
      <div className="px-3 py-2.5 border-b border-border flex items-start gap-2">
        <span className="grid place-items-center h-7 w-7 rounded-md bg-accent-wash text-accent shrink-0">
          <RoleEmblem role="interpres" size={16} />
        </span>
        <div className="min-w-0">
          <div className="text-sm font-medium text-fg">Interpres · Doubt desk</div>
          <div className="text-xs text-fg-muted">
            Ask anything about {moduleTitle ? `“${moduleTitle}”` : "this module"} — the lesson keeps its place.
          </div>
        </div>
      </div>

      <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto px-3 py-3 space-y-4">
        {err && <div className="text-sm text-danger">{err}</div>}
        {!err && messages.length === 0 && (
          <div className="space-y-2">
            <p className="text-sm text-fg-muted">
              Stuck on something Magister said? Ask here. I can see the lesson, so you can say
              “that diagram” or “the second step”.
            </p>
            <div className="flex flex-wrap gap-1.5">
              {STARTERS.map((s) => (
                <button key={s} type="button" disabled={!sid} onClick={() => ask(s)}
                        className="text-xs rounded-full border border-border px-2.5 py-1 text-fg-muted hover:text-fg hover:border-brand disabled:opacity-50">
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        <ChatSendContext.Provider value={(t) => ask(t)}>
          <QuestionStateContext.Provider value={NO_QUESTIONS}>
            {messages.filter((m) => m.role === "user" || m.role === "assistant" || m.role === "error").map((m) => (
              <Message key={m.id} {...m} isLastAssistant={m.id === lastAssistantId} />
            ))}
          </QuestionStateContext.Provider>
        </ChatSendContext.Provider>
        {waiting && (
          <div className="flex items-center gap-2 text-sm text-fg-subtle" role="status" aria-live="polite">
            <RoleEmblem role="interpres" size={14} className="text-accent" />
            Interpres is thinking
            <span className="thinking-dot" /><span className="thinking-dot" style={{ animationDelay: "160ms" }} />
            <span className="thinking-dot" style={{ animationDelay: "320ms" }} />
          </div>
        )}
      </div>

      <form onSubmit={(e) => { e.preventDefault(); ask(); }} className="p-2 border-t border-border flex items-end gap-1.5">
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} aria-label="Ask a doubt"
                  placeholder="Ask a doubt about this module…" disabled={!sid}
                  onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }}
                  className="flex-1 resize-none rounded-lg border border-border bg-bg px-2.5 py-2 text-sm outline-none focus:border-brand" />
        {busy ? (
          <button type="button" aria-label="Stop" onClick={() => stopIn?.(sid)}
                  className="h-9 w-9 grid place-items-center rounded-lg bg-fg text-bg shrink-0">
            <IconPlayerStopFilled size={14} aria-hidden="true" />
          </button>
        ) : (
          <button type="submit" aria-label="Send doubt" disabled={!text.trim() || !sid}
                  className="h-9 w-9 grid place-items-center rounded-lg bg-brand text-white disabled:opacity-30 hover:bg-brand-deep shrink-0">
            <IconSend size={16} aria-hidden="true" />
          </button>
        )}
      </form>
    </div>
  );
}
