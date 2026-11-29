import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { currentPromptRuns, currentPromptTodos, jumpToMessage, lastPrompt, promptGroups } from "../promptGroups.js";
import RightPane, { PANE_MIN, PANE_WIDTH_KEY, clampWidth } from "../components/shell/RightPane.jsx";

// Two prompts: the first delegated two runs and made a plan and an image; the
// second (current) has its own run.
const messages = [
  { id: "u1", dbId: 11, role: "user", content: "First task: research" },
  { id: "a1", role: "assistant", content: "Done ![d](/api/media/diagram.png)",
    steps: [{ kind: "plan", plan: [{ text: "Search", status: "done" }, { text: "Write", status: "done" }] }] },
  { id: "u2", dbId: 12, role: "user", content: "Second task: setup GitHub" },
  { id: "a2", role: "assistant", content: "Working on it" },
];
const run = (id, prompt, status = "completed") => ({ id, name: id, goal: id, status, depth: 1, meta: { prompt_turn_id: prompt } });
const runs = [run("r1", 11), run("r2", 11), run("r3", 12, "running"), { id: "old", name: "old", goal: "old", status: "completed", depth: 1, meta: {} }];

afterEach(() => { localStorage.clear(); vi.restoreAllMocks(); });

describe("per-prompt grouping (owner request 2026-11-27)", () => {
  it("docks only the current prompt's runs and plan", () => {
    expect(lastPrompt(messages).id).toBe("u2");
    expect(currentPromptRuns(runs, messages).map((r) => r.id)).toEqual(["r3"]);
    const plan = [{ text: "x", status: "in_progress" }];
    expect(currentPromptTodos(plan, 12, messages)).toEqual(plan);
    expect(currentPromptTodos(plan, 11, messages)).toEqual([]);     // an older prompt's plan never docks
    expect(currentPromptTodos(plan, null, messages)).toEqual([]);   // a reloaded chat docks nothing
  });

  it("groups runs, plans and files per prompt, newest first", () => {
    const files = [{ key: "media:/api/media/diagram.png", name: "diagram.png", messageId: "a1" }];
    const groups = promptGroups({ messages, runs, todos: [{ text: "Add server", status: "in_progress" }], todosFor: 12, files });
    expect(groups.map((g) => g.key)).toEqual([12, 11, "earlier"]);
    expect(groups[0].runs.map((r) => r.id)).toEqual(["r3"]);
    expect(groups[0].plan[0].text).toBe("Add server");              // the live plan for the current prompt
    expect(groups[1].runs.map((r) => r.id)).toEqual(["r1", "r2"]);
    expect(groups[1].plan.map((t) => t.text)).toEqual(["Search", "Write"]);   // the persisted plan step
    expect(groups[1].files[0].name).toBe("diagram.png");
    expect(groups[2].runs.map((r) => r.id)).toEqual(["old"]);       // untagged runs from before
  });

  it("jumps to the prompt in the chat", () => {
    const el = document.createElement("div");
    el.id = "msg-u1";
    el.scrollIntoView = vi.fn();
    document.body.appendChild(el);
    expect(jumpToMessage("u1")).toBe(true);
    expect(el.scrollIntoView).toHaveBeenCalled();
    expect(el.classList.contains("msg-flash")).toBe(true);
    expect(jumpToMessage("missing")).toBe(false);
    el.remove();
  });
});

describe("side panel", () => {
  it("shows a header per prompt that jumps back to it", () => {
    const target = document.createElement("div");
    target.id = "msg-u1";
    target.scrollIntoView = vi.fn();
    document.body.appendChild(target);
    render(<RightPane runs={runs} messages={messages} todos={[]} />);
    const jumps = document.querySelectorAll("[data-prompt-jump]");
    expect([...jumps].map((b) => b.getAttribute("data-prompt-jump"))).toEqual(["u2", "u1"]);
    fireEvent.click(screen.getByRole("button", { name: /First task: research/ }));
    expect(target.scrollIntoView).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("tab", { name: /Plan/ }));
    expect(document.querySelectorAll("[data-prompt-group]")).toHaveLength(1);   // only the prompt with a plan
    target.remove();
  });

  it("resizes from its edge with the keyboard and remembers the width", () => {
    render(<RightPane runs={[]} messages={[]} />);
    const handle = screen.getByRole("separator", { name: "Resize the side panel" });
    const aside = screen.getByRole("complementary", { name: "Side panel" });
    const before = parseInt(aside.style.width, 10);
    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(parseInt(aside.style.width, 10)).toBe(before + 16);
    fireEvent.keyDown(handle, { key: "End" });
    expect(parseInt(aside.style.width, 10)).toBe(PANE_MIN);
    expect(localStorage.getItem(PANE_WIDTH_KEY)).toBe(String(PANE_MIN));
    expect(clampWidth(10)).toBe(PANE_MIN);
    expect(clampWidth(99999)).toBeLessThanOrEqual(900);
  });
});
