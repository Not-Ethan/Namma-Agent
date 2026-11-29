// The sidebar's chat list (owner report 2026-11-27: a new chat vanished from
// "Chats" while its first turn was running).
//
// A chat is listed the moment it starts, as "Untitled session" (`pending`). The
// server only lists chats with a saved message, and the first message is saved
// after the prompt is prepared (memory recall, the setup planner, MCP checks),
// which can take longer than the refresh that followed. Replacing the list with
// the server's then dropped the new chat until its reply finished.
//
// So a refresh MERGES: the server's rows win (real title, timestamps), and a
// pending row the server doesn't know yet stays at the top. A pending row that
// never got a saved message (the turn failed early) is dropped after a while.
export const PENDING_TTL_MS = 10 * 60 * 1000;

export function mergeSessions(server = [], local = [], now = Date.now()) {
  const known = new Set(server.map((s) => s.id));
  const pending = local.filter((s) => s.pending && !known.has(s.id)
    && now - Date.parse(s.created_at || 0) < PENDING_TTL_MS);
  return [...pending, ...server];
}

// Owner request 2026-11-28: project chats live only in their project's page,
// not in the sidebar's Recent list (filing a chat into a project moves it there).
export function sidebarSessions(sessions = []) {
  return sessions.filter((s) => !s.project_id);
}

// A chat starting a turn is listed in Recent right away (as "Untitled session")
// only when it is a plain chat. The server says each chat's kind; without it
// (an older server) only a chat THIS window started is listed early. A turn
// started on another device in a Learning-Room or project chat never lands in
// Recent (owner report 2026-11-29: phone learning chats showed up as normal chats).
export function listStartedChatNow({ mine, kind, projectId, context = {}, side = false }) {
  if (side || projectId || context.topic || context.room) return false;
  if (kind) return kind === "chat";
  return !!mine;
}
