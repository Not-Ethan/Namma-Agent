import { useEffect, useState } from "react";
import { getLearningStudio, getRoomsCatalog, resolveMisconception } from "../../api.js";
import { CheatsheetBlock, FlashcardsBlock } from "./StudyBlocks.jsx";
import Toolkit from "./Toolkit.jsx";

// Phase 12: what Magister has observed about the learner, from the learner
// model (attempts, BKT mastery, Leitner reviews, misconceptions), plus the
// study shelf (flashcard decks + cheat sheets) and the room's toolkit.
const TYPE_LABEL = {
  single: "Choose one", multi: "Choose many", true_false: "True / false", numeric: "Number",
  fill_blank: "Fill in", ordering: "Ordering", short: "Short answer", descriptive: "Explain", code: "Code",
};
const pct = (x) => (x == null ? "—" : `${Math.round(x * 100)}%`);

function Bar({ value }) {
  return (
    <span className="inline-block h-1.5 w-20 rounded-full bg-surface-sunken overflow-hidden align-middle">
      <span className="block h-full bg-brand rounded-full" style={{ width: `${Math.round((value || 0) * 100)}%` }} />
    </span>
  );
}

export default function LearningStudio({ topicId, signal }) {
  const [data, setData] = useState(null);
  const [catalog, setCatalog] = useState(null);
  const [openItem, setOpenItem] = useState(null);
  const load = () => getLearningStudio(topicId).then((r) => r && !r.detail && setData(r));
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [topicId, signal]);
  useEffect(() => { getRoomsCatalog().then(setCatalog); }, []);
  if (!data) return null;
  const s = data.stats || {};
  const agents = (catalog?.agents || []).filter((a) => a.room === "learning");
  const openMis = (data.misconceptions || []).filter((m) => !m.resolved);
  const shelf = (data.shelf || []).filter((a) => a.data && (a.kind === "flashcards" || a.kind === "cheatsheet"));

  return (
    <section className="rounded-2xl border border-border bg-surface-raised p-5 space-y-5" data-testid="learning-studio">
      <div className="flex items-center justify-between">
        <h2 className="font-medium">Learner insights</h2>
        <span className="text-xs text-fg-subtle">observed by Magister</span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {[["Answered", s.answered ?? 0], ["Accuracy", pct(s.accuracy)],
          ["Median time", s.median_seconds != null ? `${s.median_seconds}s` : "—"],
          ["Hints used", s.hints_used ?? 0]].map(([k, v]) => (
          <div key={k} className="rounded-xl bg-surface-sunken px-3 py-2.5">
            <div className="text-2xs uppercase tracking-wider text-fg-subtle">{k}</div>
            <div className="text-lg font-medium tabular-nums">{v}</div>
          </div>
        ))}
      </div>

      {data.suggestions?.length > 0 && (
        <div>
          <div className="text-sm font-medium mb-1.5">Suggested next</div>
          <ul className="space-y-1">
            {data.suggestions.map((x, i) => (
              <li key={i} className="text-sm text-fg-soft flex gap-2"><span className="text-accent">→</span>{x.text}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="grid md:grid-cols-2 gap-5">
        <div>
          <div className="text-sm font-medium mb-1.5">Mastery by module</div>
          <ul className="space-y-2">
            {(data.modules || []).map((m) => (
              <li key={m.id}>
                <div className="flex items-center gap-2 text-sm">
                  <span className="flex-1 truncate">{m.title}</span>
                  <Bar value={m.mastery} /><span className="text-xs tabular-nums w-9 text-right">{pct(m.mastery)}</span>
                </div>
                {m.objectives?.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {m.objectives.map((o, i) => (
                      <span key={i} title={o.mastery}
                            className={`text-2xs rounded-full px-2 py-0.5 ${o.mastery === "mastered" ? "bg-success/15 text-success"
                              : o.mastery === "needs work" ? "bg-danger/15 text-danger"
                              : "bg-surface-sunken text-fg-muted"}`}>{o.text}</span>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
        <div className="space-y-4">
          {Object.keys(s.by_type || {}).length > 0 && (
            <div>
              <div className="text-sm font-medium mb-1.5">By question type</div>
              <ul className="space-y-1">
                {Object.entries(s.by_type).map(([k, v]) => (
                  <li key={k} className="flex items-center gap-2 text-sm">
                    <span className="flex-1">{TYPE_LABEL[k] || k}</span>
                    <Bar value={v.accuracy} /><span className="text-xs tabular-nums w-16 text-right">{pct(v.accuracy)} · {v.n}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {Object.keys(s.calibration || {}).length > 0 && (
            <div>
              <div className="text-sm font-medium mb-1.5">Confidence vs. accuracy</div>
              <ul className="space-y-1">
                {["low", "medium", "high"].filter((k) => s.calibration[k]).map((k) => (
                  <li key={k} className="flex items-center gap-2 text-sm">
                    <span className="flex-1 capitalize">{k === "low" ? "Guessing" : k === "medium" ? "Fairly sure" : "Certain"}</span>
                    <Bar value={s.calibration[k].accuracy} />
                    <span className="text-xs tabular-nums w-16 text-right">{pct(s.calibration[k].accuracy)} · {s.calibration[k].n}</span>
                  </li>
                ))}
              </ul>
              {s.overconfident > 0 && (
                <div className="text-xs text-fg-muted mt-1">{s.overconfident} confident answer{s.overconfident === 1 ? " was" : "s were"} wrong — a sign of misconceptions.</div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="grid md:grid-cols-2 gap-5">
        <div>
          <div className="text-sm font-medium mb-1.5">Reviews due <span className="text-xs text-fg-subtle font-normal">(spaced repetition)</span></div>
          {(data.reviews_due || []).length === 0
            ? <div className="text-sm text-fg-subtle">Nothing due — {(data.reviews || []).length} concept{(data.reviews || []).length === 1 ? "" : "s"} scheduled.</div>
            : <ul className="space-y-1">{data.reviews_due.map((r) => (
                <li key={r.concept} className="text-sm flex gap-2"><span className="text-2xs rounded bg-surface-sunken px-1.5 py-0.5">box {r.box}</span>{r.concept}</li>
              ))}</ul>}
        </div>
        <div>
          <div className="text-sm font-medium mb-1.5">Misconceptions</div>
          {openMis.length === 0
            ? <div className="text-sm text-fg-subtle">None open.</div>
            : <ul className="space-y-1">{openMis.map((m) => (
                <li key={m.id} className="text-sm flex items-start gap-2">
                  <span className="flex-1">{m.text}</span>
                  <button type="button" onClick={() => resolveMisconception(topicId, m.id).then(load)}
                          className="text-xs text-fg-muted hover:text-fg shrink-0">Resolved</button>
                </li>
              ))}</ul>}
        </div>
      </div>

      {shelf.length > 0 && (
        <div>
          <div className="text-sm font-medium mb-1.5">Study shelf</div>
          <div className="flex flex-wrap gap-2">
            {shelf.map((a, i) => (
              <button key={i} type="button" onClick={() => setOpenItem(openItem === i ? null : i)}
                      className={`text-sm rounded-full border px-3 py-1.5 ${openItem === i ? "border-brand bg-accent-wash" : "border-border hover:border-brand"}`}>
                {a.kind === "flashcards" ? "🃏" : "📄"} {a.title}
              </button>
            ))}
          </div>
          {openItem != null && shelf[openItem] && (
            shelf[openItem].kind === "flashcards"
              ? <FlashcardsBlock source={JSON.stringify({ title: shelf[openItem].title, ...shelf[openItem].data })} />
              : <CheatsheetBlock source={JSON.stringify({ title: shelf[openItem].title, ...shelf[openItem].data })} />
          )}
        </div>
      )}

      <Toolkit agents={agents} />
    </section>
  );
}
