import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../components/Markdown.jsx", () => ({
  default: ({ children }) => <div data-testid="md">{children}</div>,
}));
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  openDoubtDesk: vi.fn(async () => ({ session_id: "d1", doubts: [] })),
}));

const { default: DoubtChat } = await import("../components/rooms/DoubtChat.jsx");
const { default: RightPane } = await import("../components/shell/RightPane.jsx");
const api = await import("../api.js");

// Phase 12: a side chat for doubts about the module, without disturbing the lesson.
describe("doubt desk", () => {
  it("opens the module's desk, loads it, and sends a doubt into ITS session", async () => {
    const hydrate = vi.fn();
    const sendIn = vi.fn(() => true);
    render(<DoubtChat topicId="t1" moduleId="m1" moduleTitle="Weights" sessionData={{}}
                      hydrateSession={hydrate} sendIn={sendIn} stopIn={() => {}} />);
    await waitFor(() => expect(hydrate).toHaveBeenCalledWith("d1"));
    expect(api.openDoubtDesk).toHaveBeenCalledWith("t1", "m1");
    fireEvent.change(screen.getByRole("textbox", { name: "Ask a doubt" }), { target: { value: "why multiply?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send doubt" }));
    expect(sendIn).toHaveBeenCalledWith("d1", "why multiply?");
  });

  it("shows the desk's own thread and a stop button while Interpres answers", async () => {
    const data = { d1: { status: "thinking", messages: [{ id: 1, role: "user", content: "why multiply?" }] } };
    render(<DoubtChat topicId="t1" moduleId="m1" sessionData={data} hydrateSession={() => {}}
                      sendIn={() => true} stopIn={() => {}} />);
    await waitFor(() => expect(screen.getByText("why multiply?")).toBeTruthy());
    expect(screen.getByText(/Interpres is thinking/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
  });

  it("appears as the Doubts tab in the side panel only for a module chat", async () => {
    const { unmount } = render(<RightPane messages={[]} />);
    expect(screen.queryByRole("tab", { name: /Doubts/ })).toBeNull();
    unmount();
    render(<RightPane messages={[]} focusTab={{ tab: "doubts", at: 1 }}
                      doubt={{ topicId: "t1", moduleId: "m1", sessionData: {}, hydrateSession: () => {},
                               sendIn: () => true, stopIn: () => {} }} />);
    expect(screen.getByRole("tab", { name: /Doubts/ }).getAttribute("aria-selected")).toBe("true");
    await waitFor(() => expect(screen.getByTestId("doubt-chat")).toBeTruthy());
  });
});
