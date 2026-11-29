import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("mermaid", () => ({ default: { initialize: () => {}, render: async () => ({ svg: '<svg width="100%" viewBox="0 0 320 180"><text>A</text></svg>' }) } }));

import { _clearDiagramCache, exportSvg, MermaidBlock, svgDataUrl, svgSize } from "../components/Visuals.jsx";

afterEach(() => { vi.restoreAllMocks(); _clearDiagramCache(); });

describe("diagram toolbar (2026-11-27)", () => {
  it("reads the real size from the viewBox", () => {
    expect(svgSize('<svg viewBox="0 0 320 180">')).toEqual({ w: 320, h: 180 });
    expect(svgSize("<svg>")).toEqual({ w: 800, h: 600 });
    expect(svgDataUrl("<svg/>")).toBe("data:image/svg+xml;charset=utf-8,%3Csvg%2F%3E");
  });

  it("copies the mermaid code and opens the zoom viewer", async () => {
    const writeText = vi.fn().mockResolvedValue();
    Object.assign(navigator, { clipboard: { writeText, write: vi.fn() } });
    const opened = vi.fn();
    window.addEventListener("namma-view-image", opened);
    render(<MermaidBlock code={"flowchart TD\n  A --> B"} />);
    await waitFor(() => screen.getByTestId("diagram"));
    fireEvent.click(screen.getByRole("button", { name: "Copy the diagram's code" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("```mermaid\nflowchart TD\n  A --> B\n```"));
    fireEvent.click(screen.getByRole("button", { name: "Open the diagram in the zoom viewer" }));
    fireEvent.click(screen.getByTestId("diagram"));
    expect(opened).toHaveBeenCalledTimes(2);
    expect(opened.mock.calls[0][0].detail.src.startsWith("data:image/svg+xml")).toBe(true);
    expect(screen.getByRole("button", { name: "Copy the diagram as an image" })).toBeTruthy();
    window.removeEventListener("namma-view-image", opened);
  });
});

describe("diagram export and cache", () => {
  it("serialises well-formed XML for the viewer and the PNG copy", () => {
    const fig = document.createElement("figure");
    fig.innerHTML = '<svg viewBox="0 0 10 10"><foreignObject><div>a<br>b</div></foreignObject></svg>';
    const out = exportSvg(fig, "fallback");
    expect(out).toContain('xmlns="http://www.w3.org/2000/svg"');
    expect(out).toMatch(/<br\s*\/>/);                          // closed: valid XML in an <img>
    expect(exportSvg(null, "fallback")).toBe("fallback");
  });

  it("shows a diagram at once when it was rendered before (no flicker on chat switch)", async () => {
    const code = "flowchart TB\n  A --> B";
    const first = render(<MermaidBlock code={code} />);
    await waitFor(() => screen.getByTestId("diagram"));
    first.unmount();
    render(<MermaidBlock code={code} />);
    expect(screen.getByTestId("diagram")).toBeTruthy();         // synchronously, no placeholder
  });
});
