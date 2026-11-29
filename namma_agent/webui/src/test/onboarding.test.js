import { describe, expect, it } from "vitest";
import { needsProviderWizard, versionJustChanged } from "../onboarding.js";

describe("provider wizard (owner report 2026-11-27)", () => {
  it("shows only when no model is configured", () => {
    expect(needsProviderWizard({ provider_ready: false, models_configured: 0, show_provider_onboarding: true })).toBe(true);
    // Models configured but the key can't be read right now (e.g. right after an update): chat home.
    expect(needsProviderWizard({ provider_ready: false, models_configured: 2, show_provider_onboarding: false })).toBe(false);
    expect(needsProviderWizard({ provider_ready: true, models_configured: 1, show_provider_onboarding: false })).toBe(false);
  });
  it("copes with older servers and no answer", () => {
    expect(needsProviderWizard(null)).toBe(false);
    expect(needsProviderWizard({ provider_ready: false, models_configured: 3 })).toBe(false);
    expect(needsProviderWizard({ provider_ready: false })).toBe(true);
  });
});

describe("version change detection", () => {
  const mem = () => { const m = {}; return { getItem: (k) => m[k] ?? null, setItem: (k, v) => { m[k] = v; } }; };
  it("fires once per new version, never on the first launch", () => {
    const s = mem();
    expect(versionJustChanged("2.3.2", s)).toBe(false);   // first launch: nothing to compare
    expect(versionJustChanged("2.3.2", s)).toBe(false);
    expect(versionJustChanged("2.4.0", s)).toBe(true);    // updated
    expect(versionJustChanged("2.4.0", s)).toBe(false);
    expect(versionJustChanged("", s)).toBe(false);
  });
});
