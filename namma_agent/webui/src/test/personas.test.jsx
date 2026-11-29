import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import PersonaPortrait, { portraitMasks } from "../components/PersonaPortrait.jsx";
import RunsPanel from "../components/RunsPanel.jsx";
import { PersonaExplainer } from "../components/settings/PersonaTab.jsx";

describe("persona portraits (2026-11-27)", () => {
  it("draws mask portraits on the logo's coin, bold lines when small", () => {
    expect(portraitMasks("/brand/personas/seneca.png", 28)).toEqual({
      ink: "/brand/personas/seneca-bold.png", fill: "/brand/personas/seneca-fill.png" });
    expect(portraitMasks("/brand/personas/seneca.png", 64).ink).toBe("/brand/personas/seneca.png");
    expect(portraitMasks("/brand/personas/caesar.svg", 28)).toBeNull();
    expect(portraitMasks("https://evil.example/x.png", 28)).toBeNull();
    const { container } = render(<PersonaPortrait persona={{ id: "seneca", portrait: "/brand/personas/seneca.png" }} size={64} />);
    const coin = container.querySelector('[data-portrait="mask"]');
    expect(coin.className).toContain("brand-medallion-solid");     // the same coin as the home logo
    expect(coin.querySelector(".persona-coin-ink").style.maskImage).toContain("/brand/personas/seneca.png");
  });
  it("uses the logo for the default persona and the svg coin as is", () => {
    const { container, rerender } = render(<PersonaPortrait persona={{ id: "core", name: "Aria" }} />);
    expect(container.querySelector('[data-portrait="logo"]')).not.toBeNull();
    rerender(<PersonaPortrait persona={{ id: "caesar", portrait: "/brand/personas/caesar.svg" }} />);
    expect(container.querySelector("img").getAttribute("src")).toBe("/brand/personas/caesar.svg");
    rerender(<PersonaPortrait persona={{ id: "mine", name: "Sage Mode" }} />);
    expect(container.textContent).toBe("SM");
  });
});

describe("persona explainer", () => {
  it("explains personas vs roles and points at the Runs tab, using the configured name", () => {
    render(<PersonaExplainer name="Aria" />);
    expect(screen.getByRole("heading", { name: "What is a persona?" })).toBeTruthy();
    const text = document.body.textContent;
    expect(text).toContain("It is still Aria");
    expect(text).toContain("Imperator");
    expect(text).toContain("Runs");
    expect(text).not.toContain("Namma Agent");
  });
});

describe("runs pane shows the persona and the full system prompt", () => {
  it("renders the portrait, the persona line and a folded system prompt", () => {
    const run = {
      id: "r1", kind: "subagent", name: "draft email", goal: "draft a persuasive email", status: "completed",
      depth: 1, steps: 1, summary: "Dear team…",
      meta: { prompt: "GOAL: draft a persuasive email", system_prompt: "You are a focused sub-agent…\n\nPERSONA: …Cicero, Orator",
              persona: { id: "cicero", name: "Cicero", title: "Orator", portrait: "/brand/personas/cicero.png" }, trail: [] },
    };
    render(<RunsPanel runs={[run]} docked={false} />);
    expect(document.querySelector('[data-run-persona="cicero"]')).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Show details for draft email/ }));
    expect(screen.getByText(/gave this sub-agent the persona/)).toBeTruthy();
    expect(screen.queryByTestId("run-system-prompt")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /System prompt/ }));
    expect(screen.getByTestId("run-system-prompt").textContent).toContain("PERSONA: …Cicero, Orator");
  });
});

describe("sub-agent result reads like a chat reply (2026-11-27)", () => {
  it("renders the report as markdown with a footer: copy, ttft, tokens, time, budget", async () => {
    const run = {
      id: "r9", kind: "subagent", name: "Qdrant research", goal: "research Qdrant", status: "completed", depth: 1, steps: 9,
      summary: "## Qdrant\n\n| Index | Notes |\n|---|---|\n| HNSW | filter-aware |",
      meta: { step_limit: 12, trail: [], stats: { tokens: 48200, cached: 12000, ttft: 2.4, seconds: 75, max_tokens: 60000 } },
    };
    render(<RunsPanel runs={[run]} docked={false} />);
    expect(screen.getByText(/48.2K tokens/)).toBeTruthy();                      // on the collapsed card
    fireEvent.click(screen.getByRole("button", { name: /Show details for Qdrant research/ }));
    const result = screen.getByTestId("run-result");
    await waitFor(() => expect(result.querySelector("h2")?.textContent).toBe("Qdrant"), { timeout: 5000 });
    expect(result.querySelector("table")).not.toBeNull();
    const footer = screen.getByTestId("run-footer").textContent;
    expect(footer).toContain("2.4s to first token");
    expect(footer).toContain("48.2K tokens (12.0K cached)");
    expect(footer).toContain("1m 15s");
    expect(footer).toContain("budget 60.0K tokens · 12 rounds");
    expect(screen.getByRole("button", { name: "Copy the sub-agent's report" })).toBeTruthy();
  });
});
