// Per-prompt grouping (owner request 2026-11-27): a run's todos, sub-agents and
// files belong to the prompt that started them. The composer dock shows only
// the CURRENT prompt's; the side panel lists every prompt's, newest first, each
// under a header that jumps back to that prompt in the chat.
//
// Keys: a user message's saved turn id (`dbId`; live prompts learn it from the
// server's `prompt_saved` event), else its client id. Sub-agent runs carry
// `meta.prompt_turn_id` from the server.

export const promptKey = (m) => (m ? (m.dbId ?? m.id) : null);

export function lastPrompt(messages = []) {
  for (let i = messages.length - 1; i >= 0; i--) if (messages[i].role === "user") return messages[i];
  return null;
}

const runPrompt = (r) => r?.meta?.prompt_turn_id ?? null;

// The dock: only the current prompt's runs (older runs without a prompt tag
// show while they're still active, so nothing running is ever hidden).
export function currentPromptRuns(runs = [], messages = []) {
  const last = lastPrompt(messages);
  if (!last) return [];
  return runs.filter((r) => (runPrompt(r) != null
    ? last.dbId != null && String(runPrompt(r)) === String(last.dbId)
    : ["queued", "running"].includes(r.status)));
}

// The dock: the live plan only when it was written for the current prompt.
export function currentPromptTodos(todos = [], todosFor = null, messages = []) {
  const key = promptKey(lastPrompt(messages));
  return key != null && todosFor != null && String(todosFor) === String(key) ? todos : [];
}

function lastPlan(msgs) {
  let plan = null;
  for (const m of msgs) for (const s of m.steps || []) if (s.kind === "plan" && Array.isArray(s.plan)) plan = s.plan;
  return plan;
}

// The side panel: one group per prompt (newest first) with its runs, plan and
// files. `files` come from collectChatFiles (each knows its messageId).
export function promptGroups({ messages = [], runs = [], todos = [], todosFor = null, files = [] } = {}) {
  const groups = [];
  let cur = null;
  for (const m of messages) {
    if (m.role === "user") {
      cur = { key: promptKey(m), messageId: m.id, dbId: m.dbId ?? null,
              text: String(m.content || "").trim(), msgs: [m], runs: [], plan: null, files: [] };
      groups.push(cur);
    } else if (cur) {
      cur.msgs.push(m);
    }
  }
  const byDb = new Map(groups.filter((g) => g.dbId != null).map((g) => [String(g.dbId), g]));
  const orphans = [];
  for (const r of runs) {
    const g = runPrompt(r) != null ? byDb.get(String(runPrompt(r))) : null;
    if (g) g.runs.push(r);
    else orphans.push(r);
  }
  const fileOwner = new Map();
  for (const g of groups) for (const m of g.msgs) fileOwner.set(m.id, g);
  for (const f of files) fileOwner.get(f.messageId)?.files.push(f);
  for (const g of groups) {
    g.plan = (todosFor != null && String(todosFor) === String(g.key) && todos.length) ? todos : lastPlan(g.msgs);
    delete g.msgs;
  }
  const out = groups.reverse();
  if (orphans.length) {
    out.push({ key: "earlier", messageId: null, dbId: null, text: "Earlier runs", runs: orphans, plan: null, files: [] });
  }
  return out;
}

// Scroll the chat to a prompt and flash it.
export function jumpToMessage(messageId) {
  if (!messageId || typeof document === "undefined") return false;
  const el = document.getElementById(`msg-${messageId}`);
  if (!el) return false;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.add("msg-flash");
  setTimeout(() => el.classList.remove("msg-flash"), 1600);
  return true;
}
