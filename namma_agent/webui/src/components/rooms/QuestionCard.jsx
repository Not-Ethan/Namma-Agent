import { memo, useContext, useEffect, useRef, useState } from "react";
import { ChatSendContext, QuestionStateContext } from "../../chatContexts.js";
import { MermaidBlock } from "../Visuals.jsx";
import { viewImage } from "../ImageViewer.jsx";
import Markdown from "../Markdown.jsx";

// Phase 12: a real question in the chat, written by the room agent's
// ask_question tool as a ```question fence. Every type gets a proper input:
// choose one, choose many, true/false, number, fill in, put in order, short
// answer, explain in your words, write code. Any of them can carry a diagram or
// image (a visual question). The answer goes back as "[answer q=ID] {json}" —
// the learning behaviour tree grades objective types before the teacher model
// sees it, and the verdict comes back as a question_graded event.
const LABELS = {
  single: "Choose one", multi: "Choose all that apply", true_false: "True or false",
  numeric: "Number", fill_blank: "Fill in the blank", ordering: "Put in order",
  short: "Short answer", descriptive: "Explain in your words", code: "Write code",
};
const CONF = [["low", "Guessing"], ["medium", "Fairly sure"], ["high", "Certain"]];
const letter = (i) => String.fromCharCode(65 + i);

// Option text: plain words with `code` spans (a full markdown block would put a
// <div> inside the option label).
export function Inline({ text }) {
  const parts = String(text ?? "").split(/(`[^`]+`)/g);
  return <>{parts.map((p, i) => (p.startsWith("`") && p.endsWith("`") && p.length > 2
    ? <code key={i} className="px-1 rounded bg-surface-sunken text-sm">{p.slice(1, -1)}</code>
    : <span key={i}>{p}</span>))}</>;
}

export function answerSummary(q, response) {
  const opts = q?.options || [];
  if (Array.isArray(response)) {
    return response.map((i) => (typeof i === "number" && opts[i] != null ? opts[i] : String(i)))
      .join(q?.qtype === "ordering" ? " → " : ", ");
  }
  if (typeof response === "number" && ["single", "true_false"].includes(q?.qtype) && opts[response] != null) {
    return opts[response];
  }
  return String(response ?? "");
}

function QuestionCard({ source }) {
  let q = null;
  try { q = JSON.parse(source); } catch { q = null; }
  const send = useContext(ChatSendContext);
  const { questions = {}, graded = {} } = useContext(QuestionStateContext) || {};
  const stored = q ? questions[q.id] : null;
  const verdict = q ? (graded[q.id] || (stored?.attempt?.correct != null ? stored.attempt : null)) : null;
  const [sent, setSent] = useState(null);
  const answered = sent || (stored?.status === "answered" ? stored.attempt?.response ?? true : null);
  const started = useRef(Date.now());
  const [single, setSingle] = useState(null);
  const [multi, setMulti] = useState([]);
  const [order, setOrder] = useState(() => (q?.options || []).map((_, i) => i));
  const [text, setText] = useState("");
  const [conf, setConf] = useState("");
  const [hintOpen, setHintOpen] = useState(false);
  useEffect(() => { started.current = Date.now(); }, [q?.id]);

  if (!q || !q.qtype) {
    return <pre className="my-2 text-sm"><code>{source}</code></pre>;
  }
  const survey = !!q.survey;
  const locked = answered != null || !send;
  const opts = q.options || [];

  function value() {
    switch (q.qtype) {
      case "single": case "true_false": return single;
      case "multi": return multi.length ? multi : null;
      case "ordering": return order;
      default: return text.trim() ? text.trim() : null;
    }
  }
  const ready = value() != null && (survey || conf);

  function submit(e) {
    e?.preventDefault();
    const v = value();
    if (v == null || !send || locked) return;
    const payload = { response: q.qtype === "numeric" ? v.replace(",", ".") : v,
                      elapsed_ms: Date.now() - started.current };
    if (conf) payload.confidence = conf;
    if (hintOpen) payload.hinted = true;
    setSent(v);
    send(`[answer q=${q.id}] ${JSON.stringify(payload)}`);
  }

  function move(i, dir) {
    setOrder((o) => {
      const j = i + dir;
      if (j < 0 || j >= o.length) return o;
      const n = [...o]; [n[i], n[j]] = [n[j], n[i]]; return n;
    });
  }

  const tone = verdict?.correct === true ? "border-success/50"
    : verdict?.correct === false ? "border-warning/50" : "border-border";
  const shown = answered != null && answered !== true ? answered : null;

  return (
    <form onSubmit={submit} data-testid="question-card"
          className={`my-3 rounded-2xl border ${tone} bg-surface-raised p-4 not-prose`}>
      <div className="flex items-center justify-between gap-2 mb-2">
        <span className="text-2xs uppercase tracking-wider text-accent font-medium">
          {survey ? "Question for you" : "Check"} · {LABELS[q.qtype] || q.qtype}
        </span>
        {verdict?.correct != null && (
          <span className={`text-xs font-medium ${verdict.correct ? "text-success" : "text-warning"}`}>
            {verdict.correct ? "✓ Correct" : "Not yet — see below"}
          </span>
        )}
      </div>
      <div className="text-prose"><Markdown>{q.prompt}</Markdown></div>
      {q.visual?.url && (
        <button type="button" onClick={() => viewImage?.(q.visual.url, q.visual.caption || "Question figure")}
                className="mt-3 block rounded-xl overflow-hidden border border-border bg-bg">
          <img src={q.visual.url} alt={q.visual.alt || q.visual.caption || "Question figure"} className="max-h-72 w-auto mx-auto" />
        </button>
      )}
      {q.visual?.mermaid && <div className="mt-3"><MermaidBlock code={q.visual.mermaid} /></div>}
      {q.visual?.caption && <div className="text-xs text-fg-subtle mt-1">{q.visual.caption}</div>}
      {q.code && <pre className="mt-3 text-sm rounded-lg bg-surface-sunken p-3 overflow-x-auto"><code>{q.code}</code></pre>}

      <div className="mt-3 space-y-2">
        {(q.qtype === "single" || q.qtype === "true_false") && opts.map((o, i) => (
          <label key={i} className={`flex items-start gap-2.5 rounded-xl border px-3 py-2 cursor-pointer transition
                ${single === i || (shown === i) ? "border-brand bg-accent-wash" : "border-border hover:border-brand/60"}
                ${locked ? "cursor-default opacity-90" : ""}`}>
            <input type="radio" name={q.id} className="mt-1 accent-current" disabled={locked}
                   checked={single === i || shown === i} onChange={() => setSingle(i)} />
            <span className="text-sm"><b className="mr-1.5 text-fg-subtle">{letter(i)}</b><Inline text={o} /></span>
          </label>
        ))}
        {q.qtype === "multi" && opts.map((o, i) => {
          const on = multi.includes(i) || (Array.isArray(shown) && shown.includes(i));
          return (
            <label key={i} className={`flex items-start gap-2.5 rounded-xl border px-3 py-2 cursor-pointer transition
                  ${on ? "border-brand bg-accent-wash" : "border-border hover:border-brand/60"}`}>
              <input type="checkbox" className="mt-1" disabled={locked} checked={on}
                     onChange={() => setMulti((m) => (m.includes(i) ? m.filter((x) => x !== i) : [...m, i]))} />
              <span className="text-sm"><b className="mr-1.5 text-fg-subtle">{letter(i)}</b><Inline text={o} /></span>
            </label>
          );
        })}
        {q.qtype === "ordering" && (Array.isArray(shown) ? shown : order).map((idx, pos, arr) => (
          <div key={idx} className="flex items-center gap-2 rounded-xl border border-border px-3 py-2">
            <span className="text-xs text-fg-subtle w-5 tabular-nums">{pos + 1}.</span>
            <span className="flex-1 text-sm"><Inline text={opts[idx]} /></span>
            {!locked && (
              <span className="flex gap-1">
                <button type="button" aria-label="Move up" disabled={pos === 0} onClick={() => move(pos, -1)}
                        className="h-7 w-7 rounded-md border border-border disabled:opacity-30">↑</button>
                <button type="button" aria-label="Move down" disabled={pos === arr.length - 1} onClick={() => move(pos, 1)}
                        className="h-7 w-7 rounded-md border border-border disabled:opacity-30">↓</button>
              </span>
            )}
          </div>
        ))}
        {(q.qtype === "numeric" || q.qtype === "fill_blank" || q.qtype === "short") && (
          <input value={shown != null ? String(shown) : text} onChange={(e) => setText(e.target.value)}
                 disabled={locked} inputMode={q.qtype === "numeric" ? "decimal" : "text"}
                 placeholder={q.qtype === "numeric" ? "Your number" : "Your answer"} aria-label="Your answer"
                 className="w-full rounded-xl border border-border bg-bg px-3 py-2 text-sm outline-none focus:border-brand" />
        )}
        {(q.qtype === "descriptive" || q.qtype === "code") && (
          <textarea value={shown != null ? String(shown) : text} onChange={(e) => setText(e.target.value)}
                    disabled={locked} rows={q.qtype === "code" ? 7 : 4} aria-label="Your answer"
                    placeholder={q.qtype === "code" ? "Write your code here" : "Explain it in your own words"}
                    className={`w-full rounded-xl border border-border bg-bg px-3 py-2 text-sm outline-none focus:border-brand ${q.qtype === "code" ? "font-mono" : ""}`} />
        )}
      </div>

      {!locked && !survey && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5" role="radiogroup" aria-label="How sure are you?">
          <span className="text-xs text-fg-muted mr-1">How sure are you?</span>
          {CONF.map(([id, label]) => (
            <button key={id} type="button" role="radio" aria-checked={conf === id} onClick={() => setConf(id)}
                    className={`text-xs rounded-full border px-2.5 py-1 transition ${conf === id ? "border-brand bg-accent-wash text-brand-deep" : "border-border text-fg-muted hover:text-fg"}`}>
              {label}
            </button>
          ))}
        </div>
      )}
      {q.hint && !locked && (
        hintOpen
          ? <div className="mt-2 text-sm text-fg-muted">💡 <Inline text={q.hint} /></div>
          : <button type="button" onClick={() => setHintOpen(true)} className="mt-2 text-xs text-brand-deep hover:underline">Show a hint</button>
      )}
      {verdict?.correct === false && verdict.expected != null && (
        <div className="mt-3 text-sm text-fg-muted">Expected: <b className="text-fg">{answerSummary(q, verdict.expected)}</b></div>
      )}
      {verdict?.explanation && <div className="mt-1 text-sm text-fg-muted"><Inline text={verdict.explanation} /></div>}
      {verdict?.feedback && <div className="mt-1 text-sm text-fg-muted">{verdict.feedback}</div>}

      <div className="mt-3 flex items-center justify-end gap-2">
        {answered != null ? (
          <span className="text-xs text-fg-subtle">{verdict ? "Answered" : "Answer sent — waiting for feedback"}</span>
        ) : (
          <>
            {!survey && !conf && value() != null && <span className="text-xs text-fg-subtle">Pick how sure you are</span>}
            <button type="submit" disabled={!ready || !send}
                    className="px-3.5 py-1.5 rounded-full bg-brand text-white text-sm font-medium disabled:opacity-40 hover:bg-brand-deep">
              Submit answer
            </button>
          </>
        )}
      </div>
    </form>
  );
}

export default memo(QuestionCard, (a, b) => a.source === b.source);
