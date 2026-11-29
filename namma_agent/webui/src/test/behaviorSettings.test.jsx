// Settings → Behavior: the sub-agent step limit sits beside the main tool step limit.
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { BehaviorTab } from "../components/settings/BehaviorTab.jsx";

function form(values = {}) {
  const setC = vi.fn();
  return { setC, form: { data: {}, cur: (k, d) => (k in values ? values[k] : d), setC, env: {}, setEnv: () => {}, commitEnv: () => {} } };
}

describe("Behavior settings", () => {
  it("edits delegation.max_steps, defaulting to 0 (= follow the tool step limit)", () => {
    const f = form();
    render(<BehaviorTab form={f.form} />);
    const input = screen.getByLabelText(/Sub-agent step limit/i);
    expect(input.value).toBe("0");
    fireEvent.change(input, { target: { value: "40" } });
    expect(f.setC).toHaveBeenCalledWith("delegation.max_steps", 40);
    fireEvent.change(input, { target: { value: "-3" } });
    expect(f.setC).toHaveBeenLastCalledWith("delegation.max_steps", 0);
  });

  it("shows the saved value", () => {
    render(<BehaviorTab form={form({ "delegation.max_steps": 12 }).form} />);
    expect(screen.getByLabelText(/Sub-agent step limit/i).value).toBe("12");
  });
});
