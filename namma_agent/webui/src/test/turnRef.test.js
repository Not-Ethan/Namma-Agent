import { describe, expect, it } from "vitest";
import { finalizeOrphan, isStaleTurnEvent } from "../api.js";

// Owner bug 2026-11-28: stop a turn, edit the prompt, send — the stopped turn's
// late events must not reset the new turn (thinking steps, todos, sub-agents).
describe("turn_ref filtering", () => {
  const all = { s1: { turnRef: "tNEW", messages: [] } };

  it("drops turn events from a turn the chat moved past", () => {
    expect(isStaleTurnEvent({ type: "turn_result", session_id: "s1", turn_ref: "tOLD" }, all)).toBe(true);
    expect(isStaleTurnEvent({ type: "thinking", session_id: "s1", turn_ref: "tOLD" }, all)).toBe(true);
    expect(isStaleTurnEvent({ type: "prompt_saved", session_id: "s1", turn_ref: "tOLD" }, all)).toBe(true);
  });

  it("keeps the current turn's events, untagged events and session-level events", () => {
    expect(isStaleTurnEvent({ type: "turn_result", session_id: "s1", turn_ref: "tNEW" }, all)).toBe(false);
    expect(isStaleTurnEvent({ type: "turn_result", session_id: "s1" }, all)).toBe(false);
    expect(isStaleTurnEvent({ type: "subagent", session_id: "s1", turn_ref: "tOLD" }, all)).toBe(false);
    expect(isStaleTurnEvent({ type: "session_titled", session_id: "s1", turn_ref: "tOLD" }, all)).toBe(false);
    expect(isStaleTurnEvent({ type: "token", session_id: "other", turn_ref: "tOLD" }, all)).toBe(false);
  });
});

describe("finalizeOrphan (a prompt queued behind a running turn)", () => {
  it("fills the earlier turn's own bubble in place", () => {
    const cur = {
      orphans: { tA: "b1" },
      messages: [{ id: "u1", role: "user" }, { id: "b1", role: "assistant", content: "par" },
                 { id: "u2", role: "user" }],
    };
    const out = finalizeOrphan(cur, { turn_ref: "tA", content: "partial done", assistant_turn_id: 7 });
    expect(out.messages[1]).toMatchObject({ id: "b1", content: "partial done", dbId: 7 });
    expect(out.orphans).toEqual({});
  });

  it("inserts a reply that never streamed just before the newest prompt", () => {
    const cur = { orphans: {}, messages: [{ id: "u1", role: "user" }, { id: "u2", role: "user" }] };
    const out = finalizeOrphan(cur, { turn_ref: "tA", content: "Stopped.", assistant_turn_id: 9 });
    expect(out.messages.map((m) => m.role)).toEqual(["user", "assistant", "user"]);
  });

  it("leaves a bubble a rewind removed out", () => {
    const cur = { orphans: { tA: "gone" }, messages: [{ id: "u2", role: "user" }] };
    const out = finalizeOrphan(cur, { turn_ref: "tA", content: "x", assistant_turn_id: 3 });
    expect(out.messages).toBeUndefined();
  });
});
