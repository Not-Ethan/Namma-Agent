import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import TodoPanel from "../components/TodoPanel.jsx";

const plan = [{ text: "Check", status: "done" }, { text: "Verify", status: "in_progress" }];

describe("todo panel (owner report 2026-11-27)", () => {
  it("spins only while a turn is running", () => {
    const { container, rerender } = render(<TodoPanel todos={plan} working />);
    expect(container.querySelector(".animate-spin")).not.toBeNull();
    rerender(<TodoPanel todos={plan} working={false} />);
    expect(container.querySelector(".animate-spin")).toBeNull();
    expect(screen.getByTestId("todo-paused")).toBeTruthy();
  });
});
