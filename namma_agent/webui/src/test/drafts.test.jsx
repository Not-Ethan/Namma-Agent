import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import Composer from "../components/Composer.jsx";
import { draftKeyFor, loadDraft, NEW_CHAT, pruneDrafts, saveDraft } from "../drafts.js";
import { isFresh } from "../components/Message.jsx";

afterEach(() => { localStorage.clear(); sessionStorage.clear(); });

describe("composer drafts (2026-11-27)", () => {
  it("keeps existing chats in localStorage and the new chat in sessionStorage", () => {
    expect(draftKeyFor(null)).toBe(NEW_CHAT);
    expect(draftKeyFor("ref12")).toBe(NEW_CHAT);
    expect(draftKeyFor("abc-123")).toBe("abc-123");
    saveDraft("abc-123", "half a thought");
    saveDraft(NEW_CHAT, "new chat idea");
    expect(localStorage.getItem("namma-draft:abc-123")).toBe("half a thought");
    expect(sessionStorage.getItem("namma-draft:new")).toBe("new chat idea");
    expect(localStorage.getItem("namma-draft:new")).toBeNull();   // gone once the app closes
    saveDraft("abc-123", "   ");
    expect(loadDraft("abc-123")).toBe("");
    saveDraft("gone", "x"); saveDraft("kept", "y");
    pruneDrafts(["kept"]);
    expect(loadDraft("gone")).toBe("");
    expect(loadDraft("kept")).toBe("y");
  });

  it("restores each chat's draft when you switch back", () => {
    const props = { onSend: () => {}, onStop: () => {}, busy: false, mode: "agent", setMode: () => {} };
    const { rerender } = render(<Composer {...props} draftKey="chat-a" />);
    const box = () => screen.getByRole("textbox");
    fireEvent.change(box(), { target: { value: "draft for A" } });
    rerender(<Composer {...props} draftKey="chat-b" />);
    expect(box().value).toBe("");
    fireEvent.change(box(), { target: { value: "draft for B" } });
    rerender(<Composer {...props} draftKey="chat-a" />);
    expect(box().value).toBe("draft for A");
    rerender(<Composer {...props} draftKey="chat-b" />);
    expect(box().value).toBe("draft for B");
  });
});

describe("no replayed animation on chat switch", () => {
  it("only a just-arrived message fades in", () => {
    const now = 1_000_000;
    expect(isFresh({ at: now - 500 }, now)).toBe(true);
    expect(isFresh({ at: now - 10_000 }, now)).toBe(false);
    expect(isFresh({ at: now - 500, dbId: 7 }, now)).toBe(false);   // loaded from history
  });
});

describe("sending clears the draft at once", () => {
  it("doesn't leave the sent text for the next new chat, even if the composer unmounts", () => {
    const sent = [];
    const props = { onSend: (t) => sent.push(t), onStop: () => {}, busy: false, mode: "agent", setMode: () => {} };
    const { unmount } = render(<Composer {...props} draftKey={NEW_CHAT} />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "hello there" } });
    expect(loadDraft(NEW_CHAT)).toBe("hello there");
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter" });
    unmount();                                    // the home composer goes away on send
    expect(sent).toEqual(["hello there"]);
    expect(loadDraft(NEW_CHAT)).toBe("");
  });
});
