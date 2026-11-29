// The right-click menu for the app window (owner request 2026-11-27).
//
// Electron shows no context menu by default, so a misspelled word got its red
// underline with no way to fix it. This builds the menu a browser would show:
// spelling suggestions, "Add to dictionary", Undo/Redo/Cut/Copy/Paste/Select
// all (each enabled only when it applies), and Open/Copy link on links.
// `buildContextMenuTemplate` is pure (no Electron), so it is unit-tested.
"use strict";

const MAX_SUGGESTIONS = 5;

/**
 * @param {object} params   Electron's context-menu params
 * @param {object} actions  { replaceMisspelling(word), addToDictionary(word), openExternal(url), copyText(text) }
 * @returns {Array} a Menu.buildFromTemplate template (roles for the edit items)
 */
function buildContextMenuTemplate(params = {}, actions = {}) {
  const items = [];
  const flags = params.editFlags || {};
  const sep = () => { if (items.length && items[items.length - 1].type !== "separator") items.push({ type: "separator" }); };

  if (params.misspelledWord) {
    const words = (params.dictionarySuggestions || []).slice(0, MAX_SUGGESTIONS);
    for (const w of words) items.push({ label: w, click: () => actions.replaceMisspelling && actions.replaceMisspelling(w) });
    if (!words.length) items.push({ label: "No suggestions", enabled: false });
    sep();
    items.push({ label: "Add to dictionary", click: () => actions.addToDictionary && actions.addToDictionary(params.misspelledWord) });
    sep();
  }

  if (params.linkURL && /^https?:\/\//i.test(params.linkURL)) {
    items.push({ label: "Open link in browser", click: () => actions.openExternal && actions.openExternal(params.linkURL) });
    items.push({ label: "Copy link address", click: () => actions.copyText && actions.copyText(params.linkURL) });
    sep();
  }

  if (params.isEditable) {
    items.push({ role: "undo", label: "Undo", enabled: !!flags.canUndo });
    items.push({ role: "redo", label: "Redo", enabled: !!flags.canRedo });
    sep();
    items.push({ role: "cut", label: "Cut", enabled: !!flags.canCut });
    items.push({ role: "copy", label: "Copy", enabled: !!flags.canCopy });
    items.push({ role: "paste", label: "Paste", enabled: !!flags.canPaste });
    sep();
    items.push({ role: "selectAll", label: "Select all", enabled: flags.canSelectAll !== false });
  } else if (params.selectionText && params.selectionText.trim()) {
    items.push({ role: "copy", label: "Copy", enabled: true });
    items.push({ role: "selectAll", label: "Select all" });
  }

  while (items.length && items[items.length - 1].type === "separator") items.pop();
  return items;
}

/** Attach the menu to a BrowserWindow's webContents. */
function attachContextMenu(win, { Menu, shell, clipboard }) {
  const wc = win.webContents;
  wc.on("context-menu", (_e, params) => {
    const template = buildContextMenuTemplate(params, {
      replaceMisspelling: (w) => wc.replaceMisspelling(w),
      addToDictionary: (w) => wc.session.addWordToSpellCheckerDictionary(w),
      openExternal: (u) => shell.openExternal(u),
      copyText: (t) => clipboard.writeText(t),
    });
    if (template.length) Menu.buildFromTemplate(template).popup({ window: win });
  });
}

module.exports = { MAX_SUGGESTIONS, attachContextMenu, buildContextMenuTemplate };
