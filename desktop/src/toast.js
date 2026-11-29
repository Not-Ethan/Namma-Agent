// Windows toast identity: which name and icon a notification shows.
//
// Windows names a toast after the Start-menu shortcut that carries the app's
// AppUserModelID (AUMID). Electron 45 also gives every app a toast-activator
// CLSID, which is RANDOM per run unless the app sets one, and makes sure some
// shortcut carries both the AUMID *and* that CLSID. When none does, it writes
// its own shortcut named after the executable: "Electron.lnk" for a development
// run. From then on Windows has two shortcuts for one AUMID and the toast
// header flips from "Namma Agent (Dev)" to "Electron" (seen on the second toast
// of a dev run, 2026-11-27).
//
// So each build gets a fixed AUMID + CLSID pair, and the shell writes them onto
// its own shortcut before the first toast. Electron then finds a matching
// shortcut and creates nothing. Any Electron-made shortcut that still claims
// our AUMID is removed (at start and after each toast) as a safety net.
"use strict";

const APP_ID = "com.namma.agent";

// Fixed GUIDs (generated once, 2026-11-27). Never change them: Windows keys the
// toast registration on them, and a new value would orphan the old shortcut.
const CLSID_RELEASE = "{8853246D-BC7C-4A4D-94ED-97CA093A34DD}";
const CLSID_DEV = "{79B1BC5B-886B-423D-A198-D3D99C128EB1}";

/** The toast identity for a packaged (release) or development run. */
function toastIdentity(packaged) {
  return packaged
    ? { aumid: APP_ID, clsid: CLSID_RELEASE, shortcut: "Namma Agent.lnk", displayName: "Namma Agent" }
    : { aumid: `${APP_ID}.dev`, clsid: CLSID_DEV, shortcut: "Namma Agent (Dev).lnk", displayName: "Namma Agent (Dev)" };
}

// Shortcut names Electron writes on its own (the exe's description, or its
// fallback when it can't read one). Removed only when they carry OUR AUMID.
const STRAY_SHORTCUTS = ["Electron.lnk", "ElectronApp.lnk"];

/** Old dev shortcut names to retire (renamed for the "(Dev)" label). */
const LEGACY_DEV_SHORTCUTS = ["Namma Agent (dev).lnk"];

module.exports = { APP_ID, CLSID_DEV, CLSID_RELEASE, LEGACY_DEV_SHORTCUTS, STRAY_SHORTCUTS, toastIdentity };
