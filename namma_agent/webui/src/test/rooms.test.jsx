import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ChatSendContext, QuestionStateContext } from "../chatContexts.js";

vi.mock("../components/Markdown.jsx", () => ({
  default: ({ children }) => <div data-testid="md">{children}</div>,
}));
vi.mock("../components/Visuals.jsx", () => ({
  MermaidBlock: ({ code }) => <div data-testid="mermaid">{code}</div>,
}));

const { default: QuestionCard, answerSummary } = await import("../components/rooms/QuestionCard.jsx");
const { FlashcardsBlock } = await import("../components/rooms/StudyBlocks.jsx");
const { RouteBanner, LessonStrip } = await import("../components/rooms/RoomPanels.jsx");
const { default: Toolkit } = await import("../components/rooms/Toolkit.jsx");
const { default: Composer } = await import("../components/Composer.jsx");
const { parseAnswer } = await import("../components/Message.jsx");

function renderCard(q, { send = vi.fn(), state = { questions: {}, graded: {} } } = {}) {
  render(
    <ChatSendContext.Provider value={send}>
      <QuestionStateContext.Provider value={state}>
        <QuestionCard source={JSON.stringify(q)} />
      </QuestionStateContext.Provider>
    </ChatSendContext.Provider>,
  );
  return send;
}

describe("question cards (Phase 12)", () => {
  it("a choose-one card needs a pick and a confidence, then sends a graded-able answer", () => {
    const send = renderCard({ id: "qabc123", qtype: "single", prompt: "2+2?", options: ["3", "4"] });
    const submit = screen.getByRole("button", { name: "Submit answer" });
    expect(submit.disabled).toBe(true);
    fireEvent.click(screen.getAllByRole("radio")[1]);
    expect(submit.disabled).toBe(true);                     // confidence still missing
    fireEvent.click(screen.getByRole("radio", { name: "Certain" }));
    fireEvent.click(submit);
    expect(send).toHaveBeenCalledTimes(1);
    const [, json] = send.mock.calls[0][0].match(/^\[answer q=qabc123\] (.*)$/);
    expect(JSON.parse(json)).toMatchObject({ response: 1, confidence: "high" });
    expect(screen.getByText(/waiting for feedback/)).toBeTruthy();
  });

  it("choose-many, ordering and descriptive render real inputs", () => {
    renderCard({ id: "qm1", qtype: "multi", prompt: "Primes", options: ["2", "4", "5"] });
    expect(screen.getAllByRole("checkbox")).toHaveLength(3);
  });

  it("ordering moves items and a visual question shows its diagram", () => {
    const send = renderCard({ id: "qo1", qtype: "ordering", prompt: "Order", options: ["b", "a"],
                              visual: { mermaid: "graph TD; A-->B" } });
    expect(screen.getByTestId("mermaid").textContent).toContain("A-->B");
    fireEvent.click(screen.getAllByRole("button", { name: "Move down" })[0]);
    fireEvent.click(screen.getByRole("radio", { name: "Fairly sure" }));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    expect(JSON.parse(send.mock.calls[0][0].split("] ")[1]).response).toEqual([1, 0]);
  });

  it("a survey question (project clarification) needs no confidence", () => {
    const send = renderCard({ id: "qs1", qtype: "single", prompt: "Which DB?", options: ["Postgres", "SQLite"], survey: true });
    expect((screen.queryByText("How sure are you?"))).toBeNull();
    fireEvent.click(screen.getAllByRole("radio")[0]);
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    expect(send).toHaveBeenCalled();
  });

  it("restores answered + graded state from the chat", () => {
    renderCard({ id: "qg1", qtype: "single", prompt: "2+2?", options: ["3", "4"] }, {
      state: { questions: { qg1: { status: "answered", attempt: { response: 0, correct: false } } },
               graded: { qg1: { correct: false, expected: "4" } } },
    });
    expect((screen.queryByRole("button", { name: "Submit answer" }))).toBeNull();
    expect(screen.getByText("Not yet — see below")).toBeTruthy();
    expect(screen.getByText(/Expected:/).textContent).toContain("4");
  });

  it("summarises answers for display", () => {
    expect(answerSummary({ qtype: "ordering", options: ["a", "b"] }, [1, 0])).toBe("b → a");
    expect(parseAnswer('[answer q=qab12] {"response": 2, "confidence": "low"}')).toMatchObject({ text: "C", confidence: "low" });
  });
});

describe("study artifacts", () => {
  it("flashcards flip and count what you know", () => {
    render(<FlashcardsBlock source={JSON.stringify({ title: "Loops", cards: [{ front: "for", back: "iterate" }, { front: "while", back: "until" }] })} />);
    expect(screen.getByText("for")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show the answer" }));
    expect(screen.getByText("iterate")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Got it" }));
    expect(screen.getByText(/1 known/)).toBeTruthy();
  });
});

describe("room furniture", () => {
  it("the routing banner points at the right room", () => {
    const go = vi.fn();
    render(<RouteBanner hint={{ target: "projects", label: "todo app" }} onGo={go} onDismiss={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Open Projects" }));
    expect(go).toHaveBeenCalled();
    expect(screen.getByText(/Faber can work in your code/)).toBeTruthy();
  });

  it("the lesson strip shows phase and mastery", () => {
    render(<LessonStrip lesson={{ phase: "check", objectives: [{ id: "o1", text: "loops", p_known: 0.97 }, { id: "o2", text: "range", p_known: 0.3 }] }} />);
    expect(screen.getByText("Checking")).toBeTruthy();
    expect(screen.getByText(/1\/2 mastered · 1 in progress/)).toBeTruthy();
    expect(screen.getAllByTestId("mastery-track")).toHaveLength(2);
  });

  it("the toolkit lists each agent's tools and the crew", () => {
    render(<Toolkit agents={[{ id: "faber", role: "Faber", emblem: "faber", title: "Build", description: "codes",
                               tools: [{ name: "code_edit", description: "edit", destructive: true, available: true }] }]}
                    crew={[{ id: "censor", name: "Censor", title: "Code reviewer", tone: "skeptical" }]} />);
    fireEvent.click(screen.getByRole("button", { name: /Toolkit/ }));
    expect(screen.getByText("code_edit")).toBeTruthy();
    expect(screen.getByText("· asks first")).toBeTruthy();
    expect(screen.getByText("Censor")).toBeTruthy();
  });

  it("a locked room replaces the mode list; projects get Build / Plan", () => {
    const { unmount } = render(<Composer onSend={() => {}} mode="agent" setMode={() => {}}
                                         room={{ id: "magister", role: "Magister", emblem: "magister", room: "learning", title: "Teacher" }} />);
    expect(screen.getByTestId("room-chip").textContent).toContain("Magister");
    unmount();
    const setPM = vi.fn();
    render(<Composer onSend={() => {}} mode="agent" setMode={() => {}} projectMode="build" setProjectMode={setPM}
                     room={{ id: "faber", role: "Faber", emblem: "faber", room: "projects", title: "Build" }} />);
    fireEvent.click(screen.getByRole("radio", { name: /Plan/ }));
    expect(setPM).toHaveBeenCalledWith("plan");
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Tab" });
    expect(setPM).toHaveBeenCalledWith("plan");
  });
});

describe("quick replies + sidebar (owner report 2026-11-28)", () => {
  it("reads replies from a fence, or the old I'm-ready invitation", async () => {
    const { extractReplies } = await import("../components/Message.jsx");
    expect(extractReplies("Hi\n```replies\n[\"I'm ready\", \"What will I learn?\"]\n```"))
      .toEqual(["I'm ready", "What will I learn?"]);
    expect(extractReplies("just say **“I'm ready”** (or ask me anything)")).toEqual(["I'm ready"]);
    expect(extractReplies("no buttons here")).toEqual([]);
  });

  it("shows the buttons under the latest reply and sends the pick", async () => {
    const { default: Message } = await import("../components/Message.jsx");
    const send = vi.fn();
    render(<ChatSendContext.Provider value={send}>
      <Message id="a1" role="assistant" isLastAssistant content={"Welcome\n```replies\n[\"I'm ready\"]\n```"} />
    </ChatSendContext.Provider>);
    fireEvent.click(screen.getByRole("button", { name: "I'm ready" }));
    expect(send).toHaveBeenCalledWith("I'm ready");
  });

  it("keeps project chats out of the sidebar list", async () => {
    const { sidebarSessions } = await import("../sessionList.js");
    expect(sidebarSessions([{ id: "a" }, { id: "b", project_id: "p1" }]).map((s) => s.id)).toEqual(["a"]);
  });
});
