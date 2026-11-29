// When the full-screen provider wizard shows (owner report 2026-11-27).
//
// Only on a FIRST run: no model is configured at all. Once any model exists
// the app opens on the chat home, also right after an update, even if that
// model's key can't be read at the moment (that shows up where it matters: the
// turn's error and Settings → Model). Older servers don't send
// `show_provider_onboarding`, so fall back to "no model can be called and none
// is configured" when we can tell, else the old provider_ready check.
export function needsProviderWizard(o) {
  if (!o) return false;
  if (typeof o.show_provider_onboarding === "boolean") return o.show_provider_onboarding;
  if (typeof o.models_configured === "number") return o.provider_ready === false && o.models_configured === 0;
  return o.provider_ready === false;
}

// After an update the app opens on the chat home once (not a stale deep page).
// Returns true the first time a new version is seen; remembers it either way.
export function versionJustChanged(version, store = globalThis.localStorage) {
  if (!version || !store) return false;
  const KEY = "namma-last-version";
  let prev = "";
  try { prev = store.getItem(KEY) || ""; store.setItem(KEY, version); } catch { return false; }
  return Boolean(prev) && prev !== version;
}
