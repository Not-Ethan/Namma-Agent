"use strict";
// The app's own boot pages (splash, connect, error, reconnect) live in app.asar.
// Release builds flip the grantFileProtocolExtraPrivileges fuse off, and with it
// file:// can no longer read inside app.asar: in 2.4.0/2.4.1 every one of these
// pages loaded blank (ERR_FILE_NOT_FOUND), so hosted mode could not be set up from
// the installed app. They are served through a private scheme instead, read with
// the main process's asar-aware fs. The fuse stays on.

const fs = require("fs");
const path = require("path");

const SCHEME = "namma-page";
const HOST = "app";
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
};

/** namma-page://app/<file>?<query> */
function pageUrl(file, query = "") {
  const q = String(query || "");
  return `${SCHEME}://${HOST}/${encodeURIComponent(file)}${q ? `?${q}` : ""}`;
}

const isPageUrl = (url) => typeof url === "string" && url.startsWith(`${SCHEME}://${HOST}/`);

/** The file a page URL names inside `dir`, or null: one plain file name with a known
 *  type, never a path (no slashes, no "..", no dotfiles). */
function resolvePage(dir, url) {
  let u;
  try { u = new URL(url); } catch { return null; }
  if (u.protocol !== `${SCHEME}:` || u.hostname !== HOST) return null;
  let name;
  try { name = decodeURIComponent(u.pathname.replace(/^\/+/, "")); } catch { return null; }
  if (!name || /[\\/]/.test(name) || name.startsWith(".")) return null;
  const type = TYPES[path.extname(name).toLowerCase()];
  return type ? { file: path.join(dir, name), type } : null;
}

/** Must run before app "ready". */
function registerPageScheme(protocol) {
  protocol.registerSchemesAsPrivileged([
    { scheme: SCHEME, privileges: { standard: true, secure: true, supportFetchAPI: false } },
  ]);
}

/** Serve `dir` (the pages folder) on the scheme, for the default session. */
function servePages(protocol, dir) {
  protocol.handle(SCHEME, async (req) => {
    const hit = resolvePage(dir, req.url);
    if (!hit) return new Response("not found", { status: 404 });
    try {
      const body = await fs.promises.readFile(hit.file);
      return new Response(body, { headers: { "content-type": hit.type } });
    } catch {
      return new Response("not found", { status: 404 });
    }
  });
}

module.exports = { SCHEME, pageUrl, isPageUrl, resolvePage, registerPageScheme, servePages };
