// Phase 8: Settings → Devices — pair a phone with a code + QR, revoke a device.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  fetchDevices: vi.fn(async () => ({
    devices: [{ id: "d1", name: "Pixel 9", platform: "android", last_seen: Date.now() / 1000, last_ip: "10.0.0.5" }],
    me: "", urls: { bound: "0.0.0.0:8000", reachable: true, lan: ["http://10.0.0.2:8000"], public: "" },
  })),
  fetchGatewaySettings: vi.fn(async () => ({ urls: { public: "", best: "http://10.0.0.2:8765", bound: "127.0.0.1:8000", reachable: true },
                                             lan: { enabled: true, port: 8765, urls: ["http://10.0.0.2:8765"], discovery: true, tunnel: { url: "", available: [] } },
                                             master_token: false, devices: 1 })),
  setLanAccess: vi.fn(async () => ({ enabled: false })),
  setTunnel: vi.fn(async () => ({ tunnel: { url: "https://x.trycloudflare.com" } })),
  createPairing: vi.fn(async () => ({ ok: true, code: "ABCD2345", display: "ABCD-2345", ttl: 600,
                                      url: "http://10.0.0.2:8000", link: "namma://pair?x", qr: "data:image/svg+xml;base64,AA" })),
  revokeDevice: vi.fn(async () => ({ ok: true })),
  saveGatewaySettings: vi.fn(async () => ({ ok: true })),
  renameDevice: vi.fn(async () => ({ ok: true })),
}));

const { DevicesTab } = await import("../components/settings/DevicesTab.jsx");
const api = await import("../api.js");

describe("Devices settings", () => {
  it("lists linked devices and shows a pairing code with its QR", async () => {
    render(<DevicesTab />);
    expect(await screen.findByText("Pixel 9")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Pair a phone or computer" }));
    expect(await screen.findByText("ABCD-2345")).toBeTruthy();
    expect(screen.getByAltText("Pairing QR code")).toBeTruthy();
    expect(screen.getByText(/Expires in 10:00/)).toBeTruthy();
  });

  it("revokes only after a confirm click and saves the public URL", async () => {
    render(<DevicesTab />);
    await screen.findByText("Pixel 9");
    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    expect(api.revokeDevice).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Confirm revoke" }));
    await waitFor(() => expect(api.revokeDevice).toHaveBeenCalledWith("d1"));
    fireEvent.change(screen.getByRole("textbox", { name: "Public URL" }), { target: { value: "https://agent.example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.saveGatewaySettings).toHaveBeenCalledWith("https://agent.example.com"));
  });

  it("won't show an address-less QR and offers the Wi-Fi switch instead", async () => {
    api.createPairing.mockClear();
    api.fetchGatewaySettings.mockResolvedValueOnce({ urls: { public: "", best: "", bound: "127.0.0.1:8000", reachable: false },
                                                     lan: { enabled: false, port: 8765, urls: [], tunnel: { url: "", available: [] } } });
    render(<DevicesTab />);
    await screen.findByText("Pixel 9");
    fireEvent.click(await screen.findByRole("button", { name: "Pair a phone or computer" }));
    expect(await screen.findByText(/Phones can't reach this computer yet/)).toBeTruthy();
    expect(api.createPairing).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Allow phones on this Wi-Fi" }));
    await waitFor(() => expect(api.setLanAccess).toHaveBeenCalledWith(true, 8765));
  });

  it("draws the QR itself when the agent has no QR library", async () => {
    api.createPairing.mockResolvedValueOnce({ ok: true, code: "ABCD2345", display: "ABCD-2345", ttl: 600,
                                              url: "http://10.0.0.2:8765", link: "namma://pair?x", qr_link: "http://10.0.0.2:8765/pair#code=ABCD2345", qr: "" });
    render(<DevicesTab />);
    await screen.findByText("Pixel 9");
    fireEvent.click(screen.getByRole("button", { name: "Pair a phone or computer" }));
    const img = await screen.findByAltText("Pairing QR code");
    expect(img.getAttribute("src")).toMatch(/^data:image\/svg\+xml/);
    expect(screen.queryByText(/segno/)).toBeNull();
  });

  it("in hosted mode, phones pair through the desktop relay", async () => {
    const phones = { set: vi.fn(async () => ({ enabled: true, port: 8765, urls: ["http://10.0.0.2:8765"] })),
                     pairing: vi.fn(async () => ({ ok: true, code: "WXYZ2345", display: "WXYZ-2345", ttl: 600, url: "http://10.0.0.2:8765",
                                                   qr_link: "http://10.0.0.2:8765/pair#code=WXYZ2345" })) };
    window.nammaDesktop = {
      host: { info: vi.fn(async () => ({ mode: "hosted", via: "ssh", target: "ubuntu@203.0.113.7",
                                         relay: { enabled: true, port: 8765, urls: ["http://10.0.0.2:8765"] } })), change: vi.fn() },
      phones,
    };
    try {
      render(<DevicesTab />);
      expect(await screen.findByText("Hosted agent")).toBeTruthy();
      expect(screen.getByText("ubuntu@203.0.113.7")).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: "Pair a phone or computer" }));
      expect(await screen.findByText("WXYZ-2345")).toBeTruthy();
      expect(phones.pairing).toHaveBeenCalled();
      fireEvent.click(screen.getByRole("button", { name: "Use this computer" }));
      expect(window.nammaDesktop.host.change).toHaveBeenCalledWith("local");
    } finally {
      delete window.nammaDesktop;
    }
  });
});
