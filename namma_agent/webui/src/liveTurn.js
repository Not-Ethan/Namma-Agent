// Opening a chat whose turn is still running (owner report 2026-11-29): after a
// reload, or for a turn started on another device, the chat used to load as
// "idle" with no thinking, steps or plan until the reply finished. The server
// sends the in-flight turn as `live` (server/live_turns.py): its streamed text,
// its activity timeline in this UI's own shape (thinking, notes, tool steps,
// notices, plan), and pending approvals. This turns it back into the live
// state the event handlers then keep updating.
import { lastPrompt, promptKey } from "./promptGroups.js";

export function restoreLiveTurn(messages, live, newId) {
  if (!live || !live.running) return null;
  const streamId = newId();
  const restored = [...messages, { id: streamId, role: "assistant", content: live.text || "", at: Date.now() }];
  const timeline = [
    ...(live.steps || []),
    ...(live.approvals || []).map((a) => ({ kind: "approval", id: a.id, tool: a.tool, args: a.args })),
  ];
  return {
    messages: restored,
    streamId,
    timeline,
    status: "thinking",
    ...(live.turn_ref ? { turnRef: live.turn_ref } : {}),
    // The running prompt's plan docks above the composer again.
    todosFor: promptKey(lastPrompt(messages)),
  };
}
