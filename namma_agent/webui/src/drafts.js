// Composer drafts (owner request 2026-11-27): what you've typed but not sent
// stays with its chat when you switch away and come back.
//  - An existing chat's draft lives in localStorage: it survives closing the app.
//  - A new chat's draft lives in sessionStorage: it survives switching chats and
//    reloads, but is gone once the app (or browser tab) is closed completely.
export const NEW_CHAT = "new";
const PREFIX = "namma-draft:";

export const draftKeyFor = (sessionId) => (sessionId && !String(sessionId).startsWith("ref") ? String(sessionId) : NEW_CHAT);

const storeFor = (key) => {
  try { return key === NEW_CHAT ? window.sessionStorage : window.localStorage; } catch { return null; }
};

export function loadDraft(key) {
  try { return storeFor(key)?.getItem(PREFIX + key) || ""; } catch { return ""; }
}

export function saveDraft(key, text) {
  const store = storeFor(key);
  if (!store) return;
  try {
    if (text && text.trim()) store.setItem(PREFIX + key, text);
    else store.removeItem(PREFIX + key);
  } catch { /* storage full or blocked: the draft just isn't kept */ }
}

/** Drop drafts for chats that no longer exist (call with the live session ids). */
export function pruneDrafts(liveIds) {
  try {
    const keep = new Set((liveIds || []).map(String));
    for (let i = window.localStorage.length - 1; i >= 0; i--) {
      const k = window.localStorage.key(i);
      if (k && k.startsWith(PREFIX) && !keep.has(k.slice(PREFIX.length))) window.localStorage.removeItem(k);
    }
  } catch { /* ignore */ }
}
