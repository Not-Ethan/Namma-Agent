import { memo, useState } from "react";
import Markdown from "../Markdown.jsx";
import { Inline } from "./QuestionCard.jsx";

// Phase 12 study artifacts written by Magister: a flip-card deck (```flashcards)
// and a one-page cheat sheet (```cheatsheet). Both are also kept on the topic's
// study shelf (the Learning Room dashboard).

function parse(source) {
  try { return JSON.parse(source); } catch { return null; }
}

export const FlashcardsBlock = memo(function FlashcardsBlock({ source }) {
  const deck = parse(source);
  const [i, setI] = useState(0);
  const [flip, setFlip] = useState(false);
  const [known, setKnown] = useState({});
  if (!deck?.cards?.length) return <pre className="my-2 text-sm"><code>{source}</code></pre>;
  const card = deck.cards[i];
  const go = (d) => { setFlip(false); setI((x) => (x + d + deck.cards.length) % deck.cards.length); };
  const knownCount = Object.values(known).filter(Boolean).length;
  return (
    <div className="my-3 rounded-2xl border border-border bg-surface-raised p-4 not-prose" data-testid="flashcards">
      <div className="flex items-center justify-between mb-3">
        <span className="text-2xs uppercase tracking-wider text-accent font-medium">Flashcards · {deck.title}</span>
        <span className="text-xs text-fg-subtle tabular-nums">{i + 1} / {deck.cards.length} · {knownCount} known</span>
      </div>
      <button type="button" onClick={() => setFlip((f) => !f)} aria-label={flip ? "Show the front" : "Show the answer"}
              className={`w-full min-h-[120px] rounded-xl border px-5 py-6 text-center transition
                ${flip ? "border-brand bg-accent-wash" : "border-border bg-bg hover:border-brand/60"}`}>
        <div className="text-2xs uppercase tracking-wider text-fg-subtle mb-2">{flip ? "Answer" : "Prompt"}</div>
        <div className="text-base text-fg"><Inline text={flip ? card.back : card.front} /></div>
        {!flip && <div className="text-xs text-fg-subtle mt-3">Click to flip</div>}
      </button>
      <div className="mt-3 flex items-center justify-between gap-2">
        <button type="button" onClick={() => go(-1)} className="px-3 py-1.5 rounded-full border border-border text-sm">← Prev</button>
        <div className="flex gap-1.5">
          <button type="button" onClick={() => { setKnown((k) => ({ ...k, [i]: false })); go(1); }}
                  className="px-3 py-1.5 rounded-full border border-border text-sm">Again</button>
          <button type="button" onClick={() => { setKnown((k) => ({ ...k, [i]: true })); go(1); }}
                  className="px-3 py-1.5 rounded-full bg-brand text-white text-sm">Got it</button>
        </div>
        <button type="button" onClick={() => go(1)} className="px-3 py-1.5 rounded-full border border-border text-sm">Next →</button>
      </div>
    </div>
  );
}, (a, b) => a.source === b.source);

export const CheatsheetBlock = memo(function CheatsheetBlock({ source }) {
  const sheet = parse(source);
  if (!sheet?.markdown) return <pre className="my-2 text-sm"><code>{source}</code></pre>;
  function download() {
    const blob = new Blob([`# ${sheet.title}\n\n${sheet.markdown}\n`], { type: "text/markdown" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${(sheet.title || "cheat-sheet").replace(/[^\w-]+/g, "-")}.md`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  return (
    <div className="my-3 rounded-2xl border border-border bg-surface-raised p-4" data-testid="cheatsheet">
      <div className="flex items-center justify-between mb-2 not-prose">
        <span className="text-2xs uppercase tracking-wider text-accent font-medium">Cheat sheet · {sheet.title}</span>
        <button type="button" onClick={download} className="text-xs text-brand-deep hover:underline">Download .md</button>
      </div>
      <Markdown>{sheet.markdown}</Markdown>
    </div>
  );
}, (a, b) => a.source === b.source);
