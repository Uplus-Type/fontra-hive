// Fontra Hive in Fontra's own views (editor, font overview, font info,
// settings, and the project list), without changing Fontra.
//
// Hive serves Fontra's view pages with this module added at the end of
// <body> (see injectHiveScripts in projectmanager.py). It adds, in Fontra's
// top bar and in Fontra's style:
//
//   - the people currently on the same project (an avatar stack; a heartbeat
//     every few seconds tells the server where we are: view, branch, glyph);
//   - the signed-in user's chip, with a menu (name, role, My projects, Profile,
//     Sign out);
//   - a "Read only" badge when the role cannot edit (Fontra already shows its
//     lock icon, from isReadOnly());
//   - File › Share…: the project's members and their roles, editable by
//     managers and admins;
//   - the branch pill (⎇ main ▾): the project's branches, who is on which,
//     how each compares with the default branch; switch branch (the same
//     view on the other branch), make a new branch, delete one, bring back
//     a deleted one; merge a branch into the default one, or bring it up to
//     date from it (a dialog with the conflicts drawn side by side, as
//     Fontra draws them: plugin/versionglyph.js); keep a
//     branch to some people ("Who can edit this branch…", a lock before
//     its name);
//   - on a branch the person may not write (the default branch the project
//     keeps to some people, a branch kept by its maker), a banner says why,
//     with "New branch…"; when they may write it again, the banner says
//     "You can edit main again." with "Reload" (Fontra decides read-only
//     when the page opens);
//   - in Font info, a History section: the changes of the panel open, in
//     words, each with its detail (fonthistory.js) and "Restore this panel";
//   - the person's keyboard shortcut set (Fontra, Glyphs or RoboFont, a
//     setting of their account): applied in this browser when it changed
//     (../shortcuts/shortcut-sets.js), and named at the top of Fontra's
//     Shortcuts settings, with a link to the profile where it is chosen;
//   - an edit the server refuses (a domain the project keeps to some people)
//     is said in one sentence and the page goes back to the server's state
//     (installEditGuard); the project's glyph sets are greyed without
//     "plugindata";
//   - in the font overview, the marks of a font of Glyphs on the grid's
//     cells (overview-marks.js).
//
// It only uses what Fontra exposes publicly: the top bar element, the
// #fontra-project-name element Fontra adds to it, and the view controller
// on window (editorController, fontOverviewController, fontInfoController)
// for the File menu (makeFontraMenuBar asks it for getFileMenuItems()).
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.

import { NotificationBell, notificationText } from "./hive-notifications.js";

const HEARTBEAT_MS = 5000;
// hive-api's access cookie lasts 15 minutes: renew it well before.
const REFRESH_MS = 10 * 60 * 1000;
const WAIT_TIMEOUT_MS = 20000;
// A page read-only because of who may write its branch asks again whether
// it may write: when the tab comes back (not twice within REOPEN_GAP_MS),
// and every REOPEN_EVERY_MS while it is shown.
const REOPEN_EVERY_MS = 60 * 1000;
const REOPEN_GAP_MS = 5 * 1000;
const AMBER = "#c89222";
const AVATAR_COLORS = ["#5b7fbf", "#3f9a8a", "#b07cc6", "#c0694e", "#6d8f3a", "#8a6fd1", "#c89222"];

// --- helpers --------------------------------------------------------------------

export function initials(name) {
  const words = (name || "?").trim().split(/\s+/).filter(Boolean);
  const letters = words.length > 1 ? words[0][0] + words[words.length - 1][0] : (words[0] || "?").slice(0, 2);
  return letters.toUpperCase();
}

// The "Fontra Hive" section of the person's menu: the site's pages.
export const SITE_LINKS = [
  ["What's new", "/changelog"],
  ["Blog", "/blog"],
  ["Features", "/features"],
  ["Pricing", "/pricing"],
  ["Your fonts stay yours", "/charter"],
];

export function avatarColor(username) {
  let hash = 0;
  for (const ch of username || "") hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return AVATAR_COLORS[hash % AVATAR_COLORS.length];
}

export function describePresence(entry) {
  const where = entry.view === "editor" ? (entry.glyph ? `editing “${entry.glyph}”` : "in the editor")
    : entry.view === "fontoverview" ? "in the font overview"
    : entry.view === "fontinfo" ? "in font info"
    : "viewing";
  const branch = entry.branch && entry.branch !== "main" ? ` · ${entry.branch}` : "";
  return `${entry.name} · ${where}${branch}`;
}

// One entry per person (someone may have several tabs open): the most telling
// one, editing a glyph first.
export function mostSpecificPerPerson(entries, exceptUsername) {
  const rank = (e) => (e.view === "editor" ? (e.glyph ? 3 : 2) : e.view === "fontoverview" ? 1 : 0);
  const best = new Map();
  for (const entry of entries) {
    if (entry.username === exceptUsername) continue;
    const current = best.get(entry.username);
    if (!current || rank(entry) > rank(current)) best.set(entry.username, entry);
  }
  return [...best.values()];
}

// --- branches: pure helpers (exported for the tests) ---------------------------

// Import into a new branch: the fonts the server reads (a folder as a .zip).
export const IMPORT_ACCEPT = ".glyphs,.zip,.ttf,.otf,.woff,.woff2,.ttx,.designspace,.ufo";

// The help line for a project imported from Glyphs before Hive kept what
// Fontra's model leaves out of a .glyphs.
export const GLYPHS_CATCH_UP =
  "A project imported from Glyphs before Hive kept export flags, bracket layers, colors and metrics " +
  "keys: import its .glyphs here, merge Font settings only, then the glyphs you want back with their " +
  "colors, keys and brackets (and their .BRACKET. glyphs). A glyph redrawn in Hive since comes back " +
  "as the .glyphs has it: leave it out.";

// What an import into a new branch does, in the editor's dialog and in the
// project's settings (Import a font).
export function importIntoBranchNote(main) {
  return `The font becomes a new branch, started from ${main} as it is now: ${main} does not change. ` +
    "Then merge what you want of it: Font settings only, Kerning only, some glyphs.";
}

// Why a file cannot be sent as it was picked (null: it can).
export function importFileProblem(file) {
  const fileName = file?.name || "";
  if (/\.designspace$/i.test(fileName)) {
    return "A .designspace needs its UFOs: choose a .zip of the folder that holds the .designspace and its UFOs.";
  }
  const folder = fileName.match(/\.(ufo|fontra|glyphspackage)$/i);
  if (folder) return `A ${folder[0].toLowerCase()} is a folder: choose a .zip of it.`;
  return null;
}

const BRANCH_ICON =
  '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><g fill="none" ' +
  'stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="4.5" cy="3.5" r="1.7"/>' +
  '<circle cx="4.5" cy="12.5" r="1.7"/><circle cx="11.5" cy="5" r="1.7"/>' +
  '<path d="M4.5 5.2v5.6M11.5 6.7c0 2.8-2.4 3.4-5.6 4.4"/></g></svg>';

// Tabler's "lock" (MIT): before a branch kept to some people.
export const LOCK_ICON =
  '<svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true" fill="none" stroke="currentColor" ' +
  'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 13a2 2 0 0 1 2 -2h10a2 2 0 0 1 ' +
  '2 2v6a2 2 0 0 1 -2 2h-10a2 2 0 0 1 -2 -2v-6z"/><path d="M11 16a1 1 0 1 0 2 0a1 1 0 0 0 -2 0"/>' +
  '<path d="M8 11v-4a4 4 0 1 1 8 0v4"/></svg>';

// Who a branch is kept to, in words ("Ana López, Fabio Rossi"; null: open).
export function branchWritersText(branch) {
  if (!branch?.writers) return null;
  return branch.writers.map((w) => w.name || w.username).join(", ");
}

// The lock before a kept branch's name (null: an open branch).
export function branchLock(branch) {
  const who = branchWritersText(branch);
  if (!who) return null;
  const lock = document.createElement("span");
  lock.className = "hive-lock";
  lock.title = `Only ${who} can edit this branch`;
  lock.setAttribute("aria-label", lock.title);
  lock.innerHTML = LOCK_ICON;
  return lock;
}

// The same characters and rules as the server (gitstore.branch_name_error),
// for an answer while typing; the server has the last word.
export function branchNameProblem(name) {
  if (!name) return "Give the branch a name.";
  if (!/^[A-Za-z0-9._/-]{1,100}$/.test(name)) return "Use letters, digits, “.”, “_”, “-” and “/”.";
  const parts = name.split("/");
  if (parts.some((p) => !p || p.startsWith(".") || p.endsWith(".lock")) || name.includes("..") ||
      name.endsWith(".") || name.startsWith("-") || name === "HEAD") {
    return "Not a valid branch name.";
  }
  if (/^(snapshot|glyph-snapshot|archive)\//.test(name)) return `Branch names cannot start with ${parts[0]}/.`;
  return null;
}

// The URL of the same page on another branch of the project: only the
// "project" parameter changes (the editor keeps its glyph, text, location…).
export function branchURL(href, projectName, branch, defaultBranch) {
  const url = new URL(href);
  url.searchParams.set("project", branch === defaultBranch ? projectName : `${projectName}@${branch}`);
  return url.toString();
}

export function timeAgo(seconds, now = Date.now() / 1000) {
  const d = Math.max(0, now - seconds);
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.floor(d / 60)} min ago`;
  if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
  if (d < 2 * 86400) return "yesterday";
  if (d < 30 * 86400) return `${Math.floor(d / 86400)} days ago`;
  return new Date(seconds * 1000).toLocaleDateString();
}

// How a branch compares with the default one, in a few words.
export function compareWithDefault(branch, defaultBranch) {
  if (branch.isDefault) return "default branch";
  const { ahead, behind } = branch;
  // Merged in part (R2d): what it has left, in changes, not commits.
  if (branch.partlyMerged) {
    const behindText = behind ? ` · ${behind} behind ${defaultBranch}` : "";
    if (!branch.left) return `merged into ${defaultBranch}${behindText}`;
    return `partly merged · ${branch.left} change${branch.left === 1 ? "" : "s"} left${behindText}`;
  }
  if (!ahead && !behind) return `same as ${defaultBranch}`;
  if (!ahead) return `nothing new · ${behind} behind ${defaultBranch}`;
  return behind ? `${ahead} ahead · ${behind} behind ${defaultBranch}` : `${ahead} ahead of ${defaultBranch}`;
}

function el(tag, attrs = {}, children = []) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") element.className = value;
    else if (key === "style") element.style.cssText = value;
    else if (key.startsWith("on")) element.addEventListener(key.slice(2), value);
    else if (value !== undefined && value !== null && value !== false) element.setAttribute(key, value);
  }
  for (const child of [].concat(children)) {
    if (child !== null && child !== undefined && child !== false) element.append(child);
  }
  return element;
}

export function avatar(user, size = 26) {
  if (user.avatar) {
    return el("img", {
      class: "avatar",
      src: user.avatar,
      alt: "",
      title: user.name,
      style: `width:${size}px;height:${size}px;object-fit:cover`,
    });
  }
  return el(
    "span",
    {
      class: "avatar",
      title: user.name,
      style: `width:${size}px;height:${size}px;font-size:${Math.round(size * 0.42)}px;background:${avatarColor(user.username)}`,
    },
    [initials(user.name)]
  );
}

// For hive-api answers ({"detail": "…"} on errors, maybe no body on success).
async function fetchOk(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  if (!response.ok) {
    let detail = "";
    try {
      detail = (await response.json()).detail;
    } catch (error) {
      detail = response.statusText;
    }
    throw new Error(typeof detail === "string" && detail ? detail : `Error ${response.status}`);
  }
  return response;
}

// How often the Download panel asks the server what the build is doing.
const EXPORT_POLL_MS = 2000;
// A successful build says so this long; a failed one stays until it is closed.
const EXPORT_DONE_MS = 10000;

// A version 4 uuid, which the server takes as the name of this export.
function newRunId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function secondsText(seconds) {
  return seconds >= 10 ? `${Math.round(seconds)} s` : `${Number(seconds).toFixed(1)} s`;
}

// What the notice says while a font is built, from the server's progress.
export function exportProgressText(format, progress) {
  if (!progress || progress.state !== "running") return `Preparing ${format}…`;
  if (progress.engine === "glyphs") return "Writing the Glyphs file…";
  if (progress.engine === "fontmake" && progress.fallback) {
    return "fontc could not build this font, fontmake takes over (this takes longer)…";
  }
  if (progress.engine) return `Building with ${progress.engine}…`;
  return `Preparing ${format}…`;
}

// "ttf built by fontc in 42 s"; nothing when the server built no font. An
// export to Glyphs says what it did ("Glyphs: 3 glyphs written; 1
// decomposed: …").
export function exportDoneText(format, progress) {
  if (!progress || progress.stage !== "built" || !progress.engine) return "";
  if (progress.engine === "glyphs") return progress.summary || "Glyphs file written";
  const text = `${format} built by ${progress.engine} in ${secondsText(progress.seconds)}`;
  return progress.fallback ? `${text} (fontc could not build it)` : text;
}

// The engines that worked on a font, for the end of an error message.
export function exportEnginesText(progress) {
  if (!progress || !progress.engine || progress.engine === "glyphs") return "";
  return progress.fallback ? "(fontc, then fontmake)" : `(${progress.engine})`;
}

// Build a project's file on the server and hand it to the browser as a
// download. A notice says what the server is doing (which compiler works,
// and when fontmake takes over from fontc): it asks every two seconds under
// an identifier of its own. The notice of a failure stays until closed.
// ``snapshot``: a snapshot's name, downloaded as it was (instead of the
// latest version of the branch).
export async function exportDownload(project, format, { snapshot = null } = {}) {
  const run = newRunId();
  const which = snapshot
    ? `ref=${encodeURIComponent(`snapshot/${snapshot}`)}`
    : `branch=${encodeURIComponent(project.branch || "main")}`;
  const url =
    `/api/hive/projects/${encodeURIComponent(project.name)}/export` +
    `?format=${encodeURIComponent(format || "fontra")}&${which}` +
    `&run=${run}`;
  const progressURL = `/api/hive/recipe-runs/${run}/progress`;
  const message = el("span", { class: "message" }, [`Preparing ${format}…`]);
  const notice = el("div", { class: "hive-notice" }, [
    message,
    el("button", { class: "close", type: "button", title: "Close", "aria-label": "Close", onclick: () => notice.remove() }, ["×"]),
  ]);
  ensureStyle();
  document.body.append(notice);

  const askProgress = async () => {
    try {
      const response = await fetch(progressURL, { credentials: "same-origin" });
      return response.ok ? await response.json() : null;
    } catch (error) {
      return null; // the answer of the export itself is the one that counts
    }
  };
  const pollMs = window.__hiveExportPollMs || EXPORT_POLL_MS; // the tests hurry it
  let last = null;
  let polling = true;
  const poll = async () => {
    if (!polling) return;
    const progress = await askProgress();
    if (!polling) return;
    if (progress) {
      last = progress;
      message.textContent = exportProgressText(format, progress);
    }
    setTimeout(poll, pollMs);
  };
  setTimeout(poll, pollMs);
  try {
    const response = await fetch(url, { credentials: "same-origin" });
    polling = false;
    if (!response.ok) throw new Error((await response.text()) || `Error ${response.status}`);
    const disposition = response.headers.get("Content-Disposition") || "";
    const name = /filename="([^"]+)"/.exec(disposition)?.[1] || `font.${format}`;
    const blob = await response.blob();
    const link = el("a", { href: URL.createObjectURL(blob), download: name });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    const done = exportDoneText(format, (await askProgress()) || last);
    if (done) {
      message.textContent = done;
      setTimeout(() => notice.remove(), EXPORT_DONE_MS);
    } else {
      notice.remove();
    }
  } catch (error) {
    polling = false;
    const engines = exportEnginesText((await askProgress()) || last);
    message.textContent = `Export failed: ${error.message}${engines ? ` ${engines}` : ""}`;
    notice.classList.add("error");
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  if (!response.ok) {
    const error = new Error(`${response.status} ${(await response.text()) || response.statusText}`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

// hive-api: exchange the 30-day refresh cookie for a new 15-minute access
// cookie. 409: another tab just did it (its new cookies are already ours).
export async function refreshSession() {
  const response = await fetch("/api/auth/refresh", { method: "POST", credentials: "same-origin" });
  return response.ok || response.status === 409;
}

// "owner/name" -> "/api/projects/owner/name" (hive-api's project routes)
// A project's settings on Hive's home page ("owner/name": #project/owner/name).
export function projectSettingsURL(projectName) {
  return "/#project/" + projectName.split("/").map(encodeURIComponent).join("/");
}

export function hiveApiProjectPath(projectName) {
  return "/api/projects/" + projectName.split("/").map(encodeURIComponent).join("/");
}

function waitFor(test, timeout = WAIT_TIMEOUT_MS) {
  return new Promise((resolve) => {
    const started = Date.now();
    const tick = () => {
      const value = test();
      if (value) resolve(value);
      else if (Date.now() - started > timeout) resolve(null);
      else setTimeout(tick, 100);
    };
    tick();
  });
}

function currentView() {
  const name = location.pathname.split("/").pop().replace(/\.html$/, "");
  return name || "projects";
}

function currentProject() {
  const identifier = new URLSearchParams(location.search).get("project");
  if (!identifier) return null;
  const at = identifier.indexOf("@");
  return at === -1
    ? { identifier, name: identifier, branch: "main" }
    : { identifier, name: identifier.slice(0, at), branch: identifier.slice(at + 1) };
}

function viewController() {
  return window.editorController || window.fontOverviewController || window.fontInfoController || null;
}

// Keys typed in Hive's fields must not reach Fontra's shortcuts (window listener).
function ensureStyle() {
  if (!document.getElementById("hive-views-style")) {
    document.head.append(el("style", { id: "hive-views-style" }, [STYLE]));
  }
}

function isolateKeys(element) {
  for (const type of ["keydown", "keyup", "keypress"]) {
    element.addEventListener(type, (event) => event.stopPropagation());
  }
}

const STYLE = `
  .hive-right { display: flex; align-items: center; gap: 0.7em; margin-right: 0.6em; }
  .hive-right #fontra-project-name { margin-right: 0; }
  .hive-corner { position: fixed; top: 10px; right: 14px; z-index: 300;
                 display: flex; align-items: center; gap: 0.6em; font-family: fontra-ui-regular; }
  .avatar { display: inline-flex; align-items: center; justify-content: center; border-radius: 50%;
            color: white; font-family: fontra-ui-regular; font-weight: 700; flex: none;
            user-select: none; }
  .hive-stack { display: flex; cursor: default; }
  .hive-stack .avatar { margin-left: -5px; box-shadow: 0 0 0 2px var(--top-bar-background-color, #eee); }
  .hive-stack .avatar:first-child { margin-left: 0; }
  .hive-chip { cursor: pointer; border: none; padding: 0; background: none; display: flex; }
  .hive-chip .avatar { box-shadow: 0 0 0 2px transparent; }
  .hive-chip:hover .avatar, .hive-chip.open .avatar { box-shadow: 0 0 0 2px #46f; }
  .hive-tool-closed { opacity: 0.35; pointer-events: none; }
  .hive-dialog .writers-line { margin-top: 10px; }
  .hive-badge { position: absolute; left: 50%; transform: translateX(-50%); top: 7px;
                display: flex; align-items: center; gap: 0.35em; font-size: 0.85em; padding: 2px 10px;
                border-radius: 10px; background: rgba(200, 146, 34, 0.16); border: 1px solid rgba(200, 146, 34, 0.45);
                white-space: nowrap; font-family: fontra-ui-regular; }
  .hive-menu { position: fixed; z-index: 1000; min-width: 230px; padding: 5px 0; border-radius: 6px;
               background: var(--ui-element-background-color, white); color: var(--ui-element-foreground-color, black);
               box-shadow: 0 3px 16px #0004; font-family: fontra-ui-regular; font-size: 0.95em; }
  .hive-menu .who { padding: 7px 16px 5px; line-height: 1.25; }
  .hive-menu .who small, .hive-menu .note { display: block; opacity: 0.6; font-size: 0.88em; }
  .hive-menu .note { padding: 3px 16px; }
  .hive-menu a { display: block; padding: 4px 16px; color: inherit; text-decoration: none; cursor: pointer; }
  .hive-menu a:hover { background: #46f; color: white; }
  .hive-menu hr { border: none; border-top: 1px solid var(--horizontal-rule-color, #aaa8); margin: 5px 0; }
  .hive-menu .person { display: flex; align-items: center; gap: 8px; padding: 4px 16px; }
  .hive-backdrop { position: fixed; inset: 0; background: #8888; z-index: 1000; }
  .hive-dialog { position: fixed; left: 50%; top: 70px; transform: translateX(-50%); z-index: 1001;
                 width: min(560px, calc(100vw - 40px)); max-height: calc(100vh - 120px); overflow: auto;
                 background: var(--ui-element-background-color, white); color: var(--ui-element-foreground-color, black);
                 border-radius: 0.5em; box-shadow: 1px 3px 8px #0006; padding: 22px 26px;
                 font-family: fontra-ui-regular; box-sizing: border-box; }
  .hive-dialog h3 { margin: 0 0 12px; font-size: 1.25em; }
  .hive-member { display: flex; align-items: center; gap: 10px; padding: 7px 0; border-bottom: 1px solid #0000000d; }
  .hive-member .who { flex: 1; line-height: 1.2; min-width: 0; }
  .hive-member .who small { display: block; opacity: 0.6; font-size: 0.85em; overflow: hidden; text-overflow: ellipsis; }
  .hive-guest-badge { display: inline-block; margin-left: 6px; padding: 0 6px; border-radius: 8px; font-size: 0.75em; font-weight: normal; background: #3b82f622; vertical-align: 1px; }
  .hive-dialog .guest-line { margin: 4px 0 0; }
  .hive-dialog .guest-line[hidden] { display: none; }
  .hive-member .role { font-size: 0.92em; opacity: 0.8; }
  .hive-dialog select, .hive-dialog input { font: inherit; font-size: 0.95em; border: none; border-radius: 0.25em;
                 padding: 5px 8px; background: var(--text-input-background-color, #eee);
                 color: var(--text-input-foreground-color, black); }
  .hive-dialog .remove { border: none; background: none; font-size: 1.1em; opacity: 0.5; cursor: pointer; width: 22px; }
  .hive-dialog .remove:hover { opacity: 1; }
  .hive-dialog .add { display: flex; gap: 8px; margin: 14px 0 4px; }
  .hive-dialog .add select:first-child { flex: 1; }
  .hive-dialog button.pill { font: inherit; border: none; border-radius: 1.2em; padding: 5px 20px; cursor: pointer; }
  .hive-dialog button.blue { background: #46f; color: white; }
  .hive-dialog button.red { background: var(--fontra-red-color, #f11759); color: white; }
  .hive-dialog button:disabled { opacity: 0.4; cursor: default; }
  .hive-dialog .note { opacity: 0.6; font-size: 0.85em; margin: 10px 0 0; }
  .hive-dialog .error { color: var(--fontra-red-color, #d33); font-size: 0.9em; margin-top: 8px; }
  .hive-dialog .hive-member.pending .who { opacity: 0.7; }
  .hive-dialog .add input { flex: 1; min-width: 0; font: inherit; padding: 4px 6px; border-radius: 4px;
    border: 1px solid #8884; background: var(--text-input-background-color, #eee);
    color: var(--text-input-foreground-color, black); }
  .hive-dialog .done { color: #3f9a8a; font-size: 0.9em; margin-top: 8px; }
  .hive-dialog .footer { display: flex; justify-content: flex-end; margin-top: 16px; }
  .hive-notice { position: fixed; bottom: 1.5em; left: 50%; transform: translateX(-50%);
    background: #222; color: white; padding: 0.6em 1.1em; border-radius: 0.6em; z-index: 1000;
    font-family: fontra-ui-regular, sans-serif; box-shadow: 1px 2px 8px #0005; }
  .hive-notice.error { background: var(--fontra-red-color, #f11759); }
  .hive-notice .close { margin-left: 0.8em; padding: 0 0.2em; font: inherit; font-size: 1.2em; line-height: 1;
    background: none; border: none; color: inherit; opacity: 0.7; cursor: pointer; }
  .hive-notice .close:hover { opacity: 1; }
  .hive-branch { display: flex; align-items: center; gap: 0.3em; font: inherit; font-family: fontra-ui-regular;
                 font-size: 0.92em; cursor: pointer; border: 1px solid transparent; border-radius: 1em;
                 padding: 2px 9px 2px 7px; background: none; color: inherit; max-width: 16em; }
  .hive-branch span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hive-branch:hover, .hive-branch.open { border-color: #8886; }
  .hive-branch.off-default { background: rgba(200, 146, 34, 0.16); border-color: rgba(200, 146, 34, 0.45); }
  .hive-branch svg { flex: none; opacity: 0.75; }
  .hive-menu.branches { min-width: 300px; max-width: 420px; }
  .hive-menu .title { padding: 5px 16px 3px; font-weight: bold; }
  .hive-menu .branch-row { display: flex; align-items: center; gap: 8px; padding: 4px 8px 4px 12px; cursor: pointer; }
  .hive-menu .branch-row:hover { background: #46f; color: white; }
  .hive-menu .branch-row.current { cursor: default; }
  .hive-menu .branch-row.current:hover { background: none; color: inherit; }
  .hive-menu .branch-row .check { width: 1em; flex: none; text-align: center; }
  .hive-menu .branch-row .text { flex: 1; min-width: 0; line-height: 1.25; }
  .hive-menu .branch-row .text b, .hive-menu .branch-row .text small { display: block; overflow: hidden;
                 text-overflow: ellipsis; white-space: nowrap; }
  .hive-menu .branch-row .text small { opacity: 0.65; font-size: 0.85em; }
  .hive-menu .branch-row .faces { display: flex; }
  .hive-menu .branch-row .faces .avatar { margin-left: -4px; box-shadow: 0 0 0 1.5px var(--ui-element-background-color, white); }
  .hive-menu .branch-row .delete { border: none; background: none; color: inherit; opacity: 0.45; cursor: pointer;
                 font-size: 1.1em; width: 22px; padding: 0; }
  .hive-menu .branch-row .delete:hover { opacity: 1; }
  .hive-menu .branch-row .delete:disabled { opacity: 0.15; cursor: default; }
  .hive-menu a.disabled { opacity: 0.45; pointer-events: none; }
  .hive-menu .archived-list.hidden { display: none; }
  .hive-dialog.hive-merge { width: min(680px, calc(100vw - 40px)); }
  .hive-merge ul.merge-facts { padding-left: 1.2em; margin: 6px 0 10px; line-height: 1.45; }
  .hive-merge ul.merge-facts .quiet { opacity: 0.6; }
  .hive-merge h4 { margin: 14px 0 8px; font-size: 1em; }
  .hive-merge ul.merge-beyond { list-style: none; padding: 0; margin: 6px 0 10px; line-height: 1.45; }
  .hive-merge ul.merge-beyond li { display: flex; gap: 10px; justify-content: space-between; padding: 3px 0;
    border-bottom: 1px solid rgba(128, 128, 128, 0.18); }
  .hive-merge ul.merge-beyond .domain { flex: none; font-size: 0.85em; opacity: 0.6; }
  .hive-merge ul.merge-beyond li.closed .domain { opacity: 1; color: #c0392b; font-weight: 600; }
  .hive-merge p.note.cannot { color: #c0392b; opacity: 1; font-size: 0.95em; font-weight: 600; }
  .hive-merge p.note.brought-back { color: inherit; opacity: 1; font-size: 0.95em; font-weight: 600; }
  .hive-merge .merge-conflicts { display: flex; flex-direction: column; gap: 10px; }
  .hive-merge .merge-conflict { display: flex; align-items: center; gap: 12px; padding: 8px 0;
                 border-top: 1px solid #8883; }
  .hive-merge .merge-conflict .what { flex: 1; min-width: 0; }
  .hive-merge .merge-conflict .what small { display: block; opacity: 0.6; font-size: 0.85em; overflow-wrap: anywhere; }
  .hive-merge .sides { display: flex; gap: 8px; }
  .hive-merge .side { font: inherit; font-size: 0.85em; display: flex; flex-direction: column; align-items: center;
                 gap: 4px; padding: 6px; border: 2px solid #8884; border-radius: 8px; background: none;
                 color: inherit; cursor: pointer; min-width: 96px; }
  .hive-merge .side:hover { border-color: #46f8; }
  .hive-merge .side.chosen { border-color: #46f; background: #46f1; }
  .hive-merge canvas.thumb { width: 110px; height: 110px; display: block; }
  .hive-merge .merge-mode { display: flex; gap: 10px; margin: -2px 0 14px; }
  .hive-merge .merge-mode[hidden] { display: none; }
  .hive-dialog .merge-mode label.mode-choice { flex: 1; display: flex; flex-direction: row; align-items: flex-start; gap: 8px;
    margin: 0; padding: 8px 10px; border: 1px solid #8884; border-radius: 8px; cursor: pointer; font-size: 0.95em; }
  .hive-dialog .merge-mode label.mode-choice input { width: auto; display: inline-block; margin: 3px 0 0; flex: none; }
  .hive-merge .merge-mode label.mode-choice:has(input:checked) { border-color: #46f; background: #46f1; }
  .hive-merge .merge-mode small { display: block; opacity: 0.65; font-size: 0.85em; }
  .hive-merge [hidden] { display: none !important; }
  .hive-dialog.hive-merge.only { width: min(1060px, calc(100vw - 32px)); top: 24px; max-height: calc(100vh - 40px); }
  .merge-only .reading-line { display: flex; align-items: center; gap: 10px; }
  .merge-only .reading-line .elapsed { opacity: 0.55; font-size: 0.9em; }
  .merge-only .spinner { width: 14px; height: 14px; border-radius: 50%; border: 2px solid #46f4; border-top-color: #46f;
    animation: hive-spin 0.9s linear infinite; flex: none; }
  @keyframes hive-spin { to { transform: rotate(360deg); } }
  .merge-only .only-top { display: flex; align-items: center; gap: 12px; }
  .hive-dialog .merge-only label.inline { display: flex; flex-direction: row; align-items: center; gap: 8px; margin: 0; }
  .hive-dialog .merge-only label.inline select { width: auto; display: inline-block; margin: 0; max-width: 380px; }
  .merge-only .save-form .row { display: flex; gap: 8px; margin-top: 8px; }
  .merge-only .save-form .row input { flex: 1; }
  .merge-only .rules { margin: 10px 0 4px; display: flex; flex-direction: column; gap: 6px; }
  .merge-only .rule-part { display: flex; gap: 10px; align-items: flex-start; }
  .merge-only .part-label { width: 4.5em; flex: none; padding-top: 5px; font-weight: 600; font-size: 0.92em; }
  .merge-only .rule-part.exclude .part-label { opacity: 0.75; }
  .merge-only .rule-rows { flex: 1; display: flex; flex-direction: column; gap: 5px; align-items: flex-start; }
  .merge-only .rule { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .merge-only .rule small { opacity: 0.6; font-size: 0.85em; }
  .merge-only .rule small.problem { opacity: 1; color: #b3261e; }
  .merge-only .rule .rule-text { width: 16em; }
  .merge-only .rule .rule-date { width: 10em; }
  .merge-only .rule textarea.rule-list { width: 30em; max-width: 100%; font: inherit; font-size: 0.9em; border: none;
    border-radius: 0.25em; padding: 5px 8px; background: var(--text-input-background-color, #eee);
    color: var(--text-input-foreground-color, black); resize: vertical; }
  .merge-only .rule .rule-file { font-size: 0.92em; padding: 4px 0; }
  .merge-only button.add-rule { font: inherit; font-size: 0.85em; border: none; background: none; color: #46f;
    cursor: pointer; padding: 3px 0; }
  .merge-only .by-hand { margin: 2px 0 0 calc(4.5em + 10px); }
  .merge-only .by-hand:empty { display: none; }
  .merge-only .sentence { font-size: 1.08em; font-weight: 600; margin: 12px 0 6px; }
  .merge-only .sentence.problem { color: #b3261e; }
  .merge-only ul.categories { list-style: none; padding: 0; margin: 0 0 8px; display: flex; flex-wrap: wrap; gap: 6px; }
  .merge-only ul.categories li { display: flex; align-items: baseline; gap: 6px; padding: 3px 9px; border-radius: 1em;
    border: 1px solid #8884; font-size: 0.85em; opacity: 0.7; }
  .merge-only ul.categories li.taken { opacity: 1; border-color: #46f8; }
  .merge-only ul.categories .domain { font-size: 0.85em; opacity: 0.6; }
  .merge-only ul.categories li.closed { border-color: #c0392b; }
  .merge-only ul.categories li.closed .domain { color: #c0392b; opacity: 1; font-weight: 600; }
  .merge-only details.unmatched { font-size: 0.88em; margin: 2px 0; }
  .merge-only details.unmatched ul { max-height: 7em; overflow: auto; columns: 10em; margin: 4px 0; }
  /* Two blocks: beyond the glyph, then the glyphs; one that takes nothing
     folds into a line (R2d, the dialog's retouches). */
  .merge-only .block-title { display: flex; align-items: baseline; gap: 10px; margin: 12px 0 6px; font-size: 0.95em; }
  .merge-only .block-title small { font-weight: normal; opacity: 0.6; }
  .merge-only .block-fold { margin: 10px 0 4px; font-size: 0.92em; }
  .merge-only button.link { font: inherit; font-size: 0.92em; border: none; background: none; color: #46f;
    cursor: pointer; padding: 0; }
  .merge-only .block-title button.link { font-weight: normal; }
  .merge-only .beyond-rows { display: flex; flex-direction: column; gap: 4px; }
  .merge-only .area-row { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; padding: 5px 10px;
    border: 1px solid #8883; border-radius: 6px; }
  .merge-only .area-row.taken { border-color: #46f8; }
  .merge-only .area-row.part { border-color: #46f5; }
  .merge-only .area-row.unchanged { opacity: 0.5; }
  .hive-dialog .merge-only label.area-name { display: flex; flex-direction: row; align-items: baseline; gap: 7px; margin: 0;
    font-size: 0.95em; }
  .hive-dialog .merge-only label.area-name input { display: inline-block; width: auto; margin: 0; }
  .merge-only .area-row .area-count, .merge-only .area-row .no-change { font-size: 0.85em; opacity: 0.65; }
  .merge-only .rule small.no-change { font-style: normal; }
  .merge-only .area-row .domain { font-size: 0.8em; opacity: 0.6; }
  .merge-only .area-row.closed { border-color: #c0392b; }
  .merge-only .area-row.closed .domain { color: #c0392b; opacity: 1; font-weight: 600; }
  .merge-only .area-row .spacer { flex: 1; }
  .merge-only .area-row .font-summary { flex-basis: 100%; min-width: 0; padding: 0 0 0 1.6em; font-size: 0.88em;
    line-height: 1.4em; }
  .merge-only .area-row .font-summary-line { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .merge-only .area-row .font-summary-line::before { content: "›"; display: inline-block; width: 0.9em; opacity: 0.5; }
  .merge-only .area-row button.font-summary-more { border: none; padding: 0 0 0 0.9em; font: inherit; font-size: 0.95em;
    opacity: 0.65; background: none; color: inherit; cursor: pointer; }
  .merge-only .area-row .area-detail { flex-basis: 100%; max-height: 320px; overflow: auto; margin: 4px 0 2px;
    padding: 0 0 0 1.6em; font-size: 0.92em; }
  .merge-only .area-row .area-detail section:first-of-type { margin-top: 4px; }
  .merge-only .grid-bar { display: flex; align-items: center; gap: 14px; margin: 10px 0 6px; }
  .merge-only .grid-note { opacity: 0.6; font-size: 0.85em; }
  /* Its height as its content, 340 px at most (R2d, the dialog's retouches). */
  .merge-only .grid { display: block; position: relative; max-height: 340px; overflow-y: auto; border: 1px solid #8883;
    border-radius: 6px; outline: none; }
  .merge-only .grid-space { position: relative; }
  .merge-only .grid-row { position: absolute; left: 0; right: 0; box-sizing: border-box; padding: 0 4px; }
  .merge-only .group-header { height: 32px; display: flex; align-items: center; gap: 8px; font-size: 0.92em;
    background: var(--ui-element-background-color, white); border-bottom: 1px solid #8882; }
  .merge-only .group-header input { width: auto; margin: 0; }
  .merge-only .group-header .toggle { border: none; background: none; color: inherit; cursor: pointer; width: 18px; padding: 0; }
  .merge-only .group-header .group-name { font-weight: 600; }
  .merge-only .group-header .group-count { opacity: 0.6; font-size: 0.9em; }
  .merge-only .grid-row.cells { display: flex; gap: 4px; padding-top: 2px; }
  .merge-only .cell { position: relative; width: 74px; height: 86px; box-sizing: border-box; border-radius: 0.3rem;
    background: #ECECEC; color: #1A1A1A; display: flex; flex-direction: column; align-items: center; cursor: pointer; overflow: hidden;
    border: 2px solid transparent; }
  @media (prefers-color-scheme: dark) { .merge-only .cell { background: #585858; color: #F2F2F2; } }
  .merge-only .cell:hover { border-color: #46f6; }
  .merge-only .cell.open { border-color: #46f; }
  .merge-only .cell.taken { box-shadow: inset 0 0 0 2px #46f; }
  .merge-only .cell.part { box-shadow: inset 0 0 0 2px #46f8; }
  .merge-only .cell input.cell-box { position: absolute; top: 3px; left: 3px; width: auto; margin: 0; z-index: 1; }
  .merge-only .cell canvas.cell-thumb { width: 64px; height: 58px; margin-top: 6px; display: block; }
  .merge-only .cell .cell-name { font-size: 10px; max-width: 70px; overflow: hidden; text-overflow: ellipsis;
    white-space: nowrap; opacity: 0.75; }
  .merge-only .cell.created .cell-name::before { content: "+ "; }
  .merge-only .cell.deleted { opacity: 0.6; }
  .merge-only .compare { margin-top: 10px; padding: 10px 12px; border: 1px solid #46f6; border-radius: 8px; }
  .merge-only .compare-head { display: flex; align-items: baseline; gap: 10px; }
  .merge-only .compare-head small { opacity: 0.65; flex: 1; }
  .hive-dialog .merge-only label.inline.take { white-space: nowrap; font-size: 0.92em; }
  .hive-dialog .merge-only label.inline.take input { width: auto; }
  .merge-only .compare-sides { display: flex; gap: 16px; justify-content: center; margin: 8px 0; }
  .merge-only .compare-sides figure { margin: 0; text-align: center; }
  .merge-only .compare-sides figcaption { font-size: 0.88em; opacity: 0.75; margin-top: 4px; }
  .merge-only .compare-sides small.simplified-note { display: block; max-width: 230px; margin-top: 4px; font-size: 0.8em; opacity: 0.75; }
  .merge-only canvas.compare-thumb { width: 230px; height: 230px; display: block; border-radius: 6px; background: #8881; }
  .merge-only .compare-sources { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .merge-only .source-chip { font: inherit; font-size: 0.85em; display: flex; align-items: center; gap: 5px;
    border: 1px solid #8885; border-radius: 1em; padding: 2px 9px; background: none; color: inherit; cursor: pointer; }
  .merge-only .source-chip.chosen { border-color: #46f; background: #46f1; }
  .merge-only .source-chip small { opacity: 0.65; }
  .merge-only .source-chip .dot { width: 8px; height: 8px; border-radius: 50%; background: #8888; }
  .merge-only ul.deps-list { margin: 4px 0 8px; padding-left: 1.2em; line-height: 1.45; font-size: 0.95em; }
  .merge-only .dep-blocking { color: #b3261e; font-weight: 600; }
  .merge-only button.small { padding: 2px 12px; font-size: 0.88em; }
  .merge-only .everywhere-row { display: flex; gap: 8px; margin: 4px 0 8px; }
  /* The pills chosen: blue, white words. A conflict's side chosen keeps the
     dialog's own look (a blue border, a pale ground, the glyph in black). */
  .merge-only button.everywhere.chosen, .merge-only .side-pick.chosen { background: #46f; border-color: #46f; color: white; }
  .merge-only .conflict-groups { display: flex; flex-direction: column; gap: 4px; margin-bottom: 8px; }
  .merge-only .conflict-group { display: flex; align-items: center; gap: 8px; font-size: 0.92em; }
  .merge-only .conflict-group .what { flex: 1; }
  .merge-only .conflict-group .what small { margin-left: 8px; opacity: 0.6; }
  .merge-only .side-pick { font: inherit; font-size: 0.88em; border: 1px solid #8885; border-radius: 1em; padding: 1px 10px;
    background: none; color: inherit; cursor: pointer; }
  .merge-only p.why { text-align: right; margin-top: 6px; }
  .merge-only p.why.problem { color: #b3261e; opacity: 1; }
  .merge-only .problem { color: #b3261e; }
  .merge-only .left-line { font-weight: 600; }
  .hive-menu .branch-row.archived { cursor: default; }
  .hive-menu .branch-row.archived:hover { background: none; color: inherit; }
  .hive-menu .branch-row.archived b { font-weight: normal; }
  .hive-menu .branch-row .restore { font: inherit; font-size: 0.85em; border: 1px solid #8886; border-radius: 1em;
                 padding: 1px 9px; background: none; color: inherit; cursor: pointer; }
  .hive-menu .branch-row .restore:hover { background: #46f; border-color: #46f; color: white; }
  .hive-dialog label { display: block; margin: 10px 0 4px; font-size: 0.92em; }
  .hive-dialog label input, .hive-dialog label select { display: block; width: 100%; box-sizing: border-box; margin-top: 4px; }
  .hive-dialog .footer { gap: 8px; }
  .hive-dialog button.plain { background: #8882; color: inherit; }
  .hive-lock { display: inline-flex; vertical-align: -1px; margin-right: 4px; opacity: 0.75; }
  .hive-menu .branch-row .text b .hive-lock { margin-right: 3px; }
  .hive-branch-banner { position: fixed; top: 44px; left: 50%; transform: translateX(-50%); z-index: 250;
    display: flex; align-items: center; gap: 12px; padding: 6px 8px 6px 14px; border-radius: 0.6em;
    background: #fbf1dc; color: #3d2c06; border: 1px solid rgba(200, 146, 34, 0.55);
    box-shadow: 1px 2px 8px #0002; font-family: fontra-ui-regular, sans-serif; font-size: 0.92em;
    max-width: calc(100vw - 40px); }
  .hive-branch-banner button { font: inherit; border: none; border-radius: 1.2em; padding: 4px 14px;
    cursor: pointer; background: #46f; color: white; white-space: nowrap; }
  .hive-branch-banner .close { background: none; color: inherit; opacity: 0.6; padding: 0 6px; font-size: 1.15em; }
  .hive-branch-banner .close:hover { opacity: 1; }
  .hive-branch-banner.reopened { background: #e3f3e6; color: #123d1c; border-color: rgba(60, 150, 80, 0.55); }
  .hive-dialog .writers-choice label, .hive-dialog .writers-people label { display: flex; flex-direction: row;
    align-items: center; justify-content: flex-start; gap: 8px; margin: 6px 0; text-align: left; }
  .hive-dialog .writers-choice label input, .hive-dialog .writers-people label input { display: inline-block;
    width: auto; flex: none; margin: 0; padding: 0; }
  .hive-dialog .writers-people { margin: 6px 0 0 24px; max-height: 240px; overflow: auto; }
  .hive-dialog .writers-people small { opacity: 0.6; }
  .hive-dialog .writers-people[hidden] { display: none; }
`;

// A small dialog of ours (Fontra's dialogs are not reachable from here).
export function modalDialog(title) {
  ensureStyle();
  const backdrop = el("div", { class: "hive-backdrop", onclick: () => close() });
  const dialog = el("div", { class: "hive-dialog", role: "dialog" }, [el("h3", {}, [title])]);
  isolateKeys(dialog);
  const close = () => {
    backdrop.remove();
    dialog.remove();
    document.removeEventListener("keydown", onKey, true);
  };
  const onKey = (event) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      close();
    }
  };
  document.addEventListener("keydown", onKey, true);
  document.body.append(backdrop, dialog);
  return { dialog, close };
}

// Whether the requester may bring back a deleted branch (as the server
// decides: managers and admins, whoever deleted it, whoever made it).
// What deleting a branch keeps, in words (the branch menu and the project's
// page). A branch merged in part is always kept as an archive, even with
// nothing left: its commits, their authors and dates (audit R2D-3).
export function deleteBranchWords(branch, defaultBranch, whereRestored) {
  if (branch.partlyMerged) {
    const left = branch.left
      ? `${branch.left} change${branch.left === 1 ? "" : "s"} of it are not in ${defaultBranch}`
      : `Everything it changed was taken into ${defaultBranch}, in parts`;
    return `${left}. Its history is kept: the branch can be ${whereRestored}.`;
  }
  if (branch.ahead) {
    return `${branch.ahead} of its changes are not in ${defaultBranch}. They are kept: the branch can be ${whereRestored}.`;
  }
  return `Everything it contains is already in ${defaultBranch}.`;
}

export function mayRestore(archived, data) {
  return !!data.can.create &&
    (data.can.delete || archived.deletedByUsername === data.you || archived.createdBy === data.you);
}

// "Restore the branch…": under its name, or another one if it is taken.
// onRestored(branchName) once done. Shared by the pill and the home page.
export function openRestoreBranchDialog(projectName, archived, { defaultBranch = "main", onRestored } = {}) {
  const { dialog, close } = modalDialog(`Restore the branch “${archived.name}”?`);
  const name = el("input", { "aria-label": "Branch name", maxlength: "100", autocomplete: "off",
                             spellcheck: "false", value: archived.name });
  name.value = archived.name;
  const error = el("div", { class: "error" });
  const restore = el("button", { class: "pill blue" }, ["Restore"]);
  const submit = async () => {
    const problem = branchNameProblem(name.value.trim());
    if (problem) {
      error.textContent = problem;
      return;
    }
    restore.disabled = true;
    try {
      const query = new URLSearchParams({ tag: archived.tag, name: name.value.trim() });
      const restored = await api(
        `/api/hive/projects/${encodeURIComponent(projectName)}/branches/restore?${query}`,
        { method: "POST" }
      );
      close();
      onRestored?.(restored.branch.name);
    } catch (e) {
      error.textContent = e.message.replace(/^\d+ /, "");
      restore.disabled = false;
    }
  };
  name.addEventListener("keydown", (e) => e.key === "Enter" && submit());
  restore.addEventListener("click", submit);
  const notIn = archived.ahead
    ? `${archived.ahead} of its changes are not in ${defaultBranch}.`
    : `Everything it contains is in ${defaultBranch} already.`;
  dialog.append(
    el("p", { class: "note", style: "margin-top:0" }, [
      `Deleted ${timeAgo(archived.deleted)} by ${archived.deletedBy}. ${notIn} ` +
        "It comes back as it was when it was deleted.",
    ]),
    el("label", {}, ["Name", name]),
    error,
    el("div", { class: "footer" }, [el("button", { class: "pill plain", onclick: close }, ["Cancel"]), restore])
  );
  name.focus();
  return dialog;
}

// "Who can edit this branch…": everyone who can edit the project, or its
// maker and the people chosen. Its maker, managers and admins (the server
// decides). onSaved(answer) once saved. Shared by the pill and the home page.
export async function openBranchWritersDialog(projectName, branchName, { onSaved } = {}) {
  const path = `/api/hive/projects/${encodeURIComponent(projectName)}/branches/writers`;
  const query = new URLSearchParams({ branch: branchName });
  const { dialog, close } = modalDialog(`Who can edit “${branchName}”?`);
  const error = el("div", { class: "error" });
  let data;
  try {
    data = await api(`${path}?${query}`);
  } catch (e) {
    dialog.append(error, el("div", { class: "footer" }, [el("button", { class: "pill plain", onclick: close }, ["Close"])]));
    error.textContent = e.message.replace(/^\d+ /, "");
    return dialog;
  }
  const maker = data.createdBy;
  const makerName = data.createdByName || maker;
  const chosen = new Set((data.writers || []).map((w) => w.username).filter((u) => u !== maker));
  const kept = !!data.writers;
  const people = el("div", { class: "writers-people", hidden: !kept },
    data.people.filter((p) => p.username !== maker).length
      ? data.people.filter((p) => p.username !== maker).map((p) => el("label", {}, [
          el("input", {
            type: "checkbox",
            value: p.username,
            checked: chosen.has(p.username),
            disabled: !data.canChangeWriters,
            onchange: (event) => (event.target.checked ? chosen.add(p.username) : chosen.delete(p.username)),
          }),
          p.name,
          el("small", {}, [p.username]),
        ]))
      : [el("p", { class: "note" }, ["Nobody else on this project can edit yet."])]
  );
  let who = kept ? "listed" : "all";
  const radio = (value, label) => el("label", {}, [
    el("input", {
      type: "radio",
      name: "branch-writers",
      value,
      checked: who === value,
      disabled: !data.canChangeWriters,
      onchange: () => {
        who = value;
        people.hidden = value !== "listed";
      },
    }),
    label,
  ]);
  const onlyLabel = maker && maker === data.you ? "Only me and these people"
    : maker ? `Only ${makerName} and these people` : "Only these people";
  const save = el("button", { class: "pill blue", disabled: data.canChangeWriters ? null : "" }, ["Save"]);
  save.addEventListener("click", async () => {
    save.disabled = true;
    error.textContent = "";
    try {
      const answer = await api(`${path}?${query}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ writers: who === "listed" ? [...chosen].sort() : null }),
      });
      close();
      onSaved?.(answer);
    } catch (e) {
      error.textContent = e.message.replace(/^\d+ /, "");
      save.disabled = false;
    }
  });
  dialog.append(
    el("div", { class: "writers-choice" }, [
      radio("all", "Everyone who can edit this project"),
      radio("listed", onlyLabel),
    ]),
    people,
    el("p", { class: "note" }, [
      "Everyone on the project can still open and read it. Managers and admins can always edit it.",
      data.canChangeWriters ? "" : " Only whoever made the branch, managers and admins change this.",
    ]),
    error,
    el("div", { class: "footer" }, [el("button", { class: "pill plain", onclick: close }, ["Cancel"]), save])
  );
  return dialog;
}

// The banner of a branch the person may not write, though their role can
// edit: the server's sentence, and "New branch…" (null: nothing to say).
export function branchBanner(branch, access, onNewBranch) {
  if (!branch || branch.canEdit !== false || !branch.cannotEdit) return null;
  if (!access?.capabilities?.includes("edit")) return null; // "Read only" says it already
  if (/^read-only|cannot edit$|follows the remote/.test(branch.cannotEdit)) return null;
  const banner = el("div", { class: "hive-branch-banner", role: "status" }, [
    branch.writers ? branchLock(branch) : null,
    el("span", { class: "message" }, [branch.cannotEdit]),
    el("button", { class: "new-branch", onclick: () => onNewBranch() }, ["New branch…"]),
    el("button", { class: "close", title: "Close", "aria-label": "Close", onclick: () => banner.remove() }, ["×"]),
  ]);
  return banner;
}

// The banner of a page opened read-only whose branch the person may write
// again: Reload, never a reload by itself (an edit in progress in another
// view must not be lost).
export function reopenedBanner(branchName, onReload) {
  const banner = el("div", { class: "hive-branch-banner reopened", role: "status" }, [
    el("span", { class: "message" }, [`You can edit ${branchName} again.`]),
    el("button", { class: "reload", onclick: () => onReload() }, ["Reload"]),
    el("button", { class: "close", title: "Close", "aria-label": "Close", onclick: () => banner.remove() }, ["×"]),
  ]);
  return banner;
}

// --- merging -------------------------------------------------------------------------

// "A, B, C and 12 more"
export function listNames(names, max = 12) {
  if (names.length <= max) return names.join(", ");
  return `${names.slice(0, max).join(", ")} and ${names.length - max} more`;
}

// Which layer of a glyph a conflict is about: "layer X" -> X, "source Name"
// -> that source's layer; else the glyph's default layer.
export function conflictLayer(glyphJSON, parts, pickLayerName) {
  for (const part of parts || []) {
    if (part.startsWith("layer ") && glyphJSON?.layers?.[part.slice(6)]) return part.slice(6);
    if (part.startsWith("source ")) {
      const source = (glyphJSON?.sources || []).find((s) => s.name === part.slice(7));
      if (source && glyphJSON.layers?.[source.layerName]) return source.layerName;
    }
  }
  return glyphJSON ? pickLayerName(glyphJSON, null) : null;
}

const FILE_LABELS = {
  "font-data.json": "Font info (axes, sources, metrics…)",
  "glyph-info.csv": "Glyph names and code points",
  "kerning.csv": "Kerning",
  "features.txt": "OpenType features",
};

// The drawing of the glyphs at a commit (client/plugin/versionglyph.js):
// the same as the history panel's, with Fontra's classes on Fontra's pages,
// by the server elsewhere (the project list). One per dialog: `cache` keeps,
// per commit, the glyphs loaded and the font's axes.
function versionDrawer(projectName, cache) {
  const base = `/api/hive/projects/${encodeURIComponent(projectName)}`;
  let module = null;
  const json = async (route, params) => {
    try {
      return await api(`${base}/${route}?${new URLSearchParams(params)}`);
    } catch (error) {
      return null;
    }
  };
  return async (glyphName, ref, layerName) => {
    module = module || (await import(new URL("../plugin/versionglyph.js", import.meta.url)));
    let version = cache.get(ref);
    if (!version) {
      version = { glyphs: new Map(), fontData: null };
      const fontController = module.pageFontController();
      version.fontData = fontController ? json("font-axes", { ref }) : Promise.resolve(null);
      cache.set(ref, version);
    }
    await module.loadVersionGlyphs(glyphName, (name) => json("glyph", { glyph: name, ref }), version.glyphs);
    const glyph = version.glyphs.get(glyphName);
    const layer = glyph ? conflictLayer(glyph, null, module.pickLayerName) : null;
    return {
      glyph,
      module,
      draw: async (wantedLayer) =>
        glyph
          ? await module.drawVersionGlyph({
              glyphName,
              glyphs: version.glyphs,
              fontData: await version.fontData,
              layerName: wantedLayer || layer,
              fetchOutline: (params) => json("glyph-outline", { ...params, ref }),
            })
          : null,
    };
  };
}

// Draw a glyph as it was (versionDrawer's drawing) in a canvas, fitted: its
// outline's bounds and its advance width, with a baseline. What could not
// be drawn as it was is said in the canvas's title.
function drawOutline(canvas, result, emptyText) {
  const context = canvas.getContext("2d");
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 150;
  const height = canvas.clientHeight || 150;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  context.scale(ratio, ratio);
  const color = getComputedStyle(canvas).color || "black";
  canvas.hiveOutline = result; // for the tests
  canvas.classList?.remove("simplified");
  if (!result) {
    context.fillStyle = color;
    context.globalAlpha = 0.5;
    context.font = "13px fontra-ui-regular, sans-serif";
    context.textAlign = "center";
    context.fillText(emptyText, width / 2, height / 2);
    return;
  }
  canvas.title = result.notes.length ? `Drawn as it was, except: ${result.notes.join("; ")}.` : "";
  let { xMin, xMax, yMin, yMax } = outlineBoundsOf(result);
  yMin = Math.min(yMin, -200);
  yMax = Math.max(yMax, 800);
  const margin = 8;
  const scale = Math.min((width - 2 * margin) / (xMax - xMin || 1), (height - 2 * margin) / (yMax - yMin || 1));
  context.translate((width - (xMax - xMin) * scale) / 2 - xMin * scale, (height + (yMax - yMin) * scale) / 2 + yMin * scale);
  context.scale(scale, -scale);
  context.strokeStyle = color;
  context.globalAlpha = 0.25;
  context.lineWidth = 1 / scale;
  context.beginPath();
  context.moveTo(xMin, 0);
  context.lineTo(xMax, 0);
  context.stroke();
  context.globalAlpha = 1;
  context.fillStyle = color;
  context.fill(result.path);
  if (result.simplified) drawSimplifiedMark(context, canvas, width, color);
}

// A drawing simplified (versionglyph: components too deep drawn as their
// boxes, or left out beyond the budget): a small dashed square in the top
// right corner, the canvas's title saying why.
function drawSimplifiedMark(context, canvas, width, color) {
  const ratio = window.devicePixelRatio || 1;
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.strokeStyle = color;
  context.globalAlpha = 0.55;
  context.lineWidth = 1;
  context.setLineDash([2, 2]);
  context.strokeRect(width - 13.5, 4.5, 9, 9);
  context.setLineDash([]);
  context.globalAlpha = 1;
  canvas.classList.add("simplified");
}

function outlineBoundsOf(result) {
  let xMin = 0;
  let xMax = result.xAdvance || 500;
  let yMin = Infinity;
  let yMax = -Infinity;
  for (const contour of result.contours || []) {
    for (const point of contour.points || []) {
      xMin = Math.min(xMin, point.x);
      xMax = Math.max(xMax, point.x);
      yMin = Math.min(yMin, point.y);
      yMax = Math.max(yMax, point.y);
    }
  }
  if (yMin === Infinity) [yMin, yMax] = [0, 0];
  return { xMin, xMax, yMin, yMax };
}

// "Merge X into Y": what the merge brings, the conflicts with both versions
// drawn and a choice for each, then the merge. Shared by the pill (merge
// into the default branch, update a branch from it) and the home page.
// onDone(result) once merged; onMerged(result): an "Open <into>" button.
//
// At its top, R2d (session 4): Everything (this dialog, as it was) or
// Only… (merge/mergedialog.js: a part of the branch, chosen by a preset,
// rules or in a grid). `take`: Take from branch… (into one's own branch).
// `defaultBranch`: the project's (the words of the choices by side).
export function openMergeDialog(
  projectName,
  { from, into, onMerged, onDone, title, take = false, defaultBranch = "main", mode = "everything" } = {}
) {
  const { dialog, close: closeDialog } = modalDialog(title || `Merge “${from}” into “${into}”`);
  dialog.classList.add("hive-merge");
  const body = el("div", { class: "merge-everything" }, [el("p", { class: "note" }, ["Looking at the changes…"])]);
  const onlyBody = el("div", { class: "merge-only-body", hidden: "" });
  let only = null;
  const close = () => {
    only?.destroy();
    closeDialog();
  };
  // The choice: radio buttons, in the dialog's words.
  const radio = (value, label, hint) =>
    el("label", { class: "mode-choice" }, [
      el("input", { type: "radio", name: "hive-merge-mode", value, checked: value === mode ? "" : null }),
      el("span", {}, [el("b", {}, [label]), el("small", {}, [hint])]),
    ]);
  const modes = el("div", { class: "merge-mode", role: "radiogroup", "aria-label": "What to merge" }, [
    radio("everything", "Everything", `all that ${from} changed`),
    radio("only", "Only…", "a part: a preset, rules, or glyphs chosen in a grid"),
  ]);
  dialog.append(modes, body, onlyBody);
  const base = `/api/hive/projects/${encodeURIComponent(projectName)}`;
  const drawer = versionDrawer(projectName, new Map());
  let everythingLoaded = false;

  const setMode = async (value) => {
    for (const input of modes.querySelectorAll("input")) input.checked = input.value === value;
    dialog.classList.toggle("only", value === "only");
    body.hidden = value !== "everything";
    onlyBody.hidden = value !== "only";
    if (value === "everything" && !everythingLoaded) {
      everythingLoaded = true;
      load();
    }
    if (value === "only" && !only) {
      const [selective, versionGlyph] = await Promise.all([
        import(new URL("../merge/mergedialog.js", import.meta.url)),
        import(new URL("../plugin/versionglyph.js", import.meta.url)),
      ]);
      only = selective.mountOnly(onlyBody, {
        projectName,
        from,
        into,
        take,
        defaultBranch,
        base,
        api,
        el,
        drawOutline,
        conflictLayer,
        listNames,
        fileLabels: FILE_LABELS,
        versionGlyph,
        fontController: versionGlyph.pageFontController(),
        presetsPath: projectName.includes("/") ? `${hiveApiProjectPath(projectName)}/merge-presets` : null,
        onMerged,
        onDone,
        close,
        // Cancel while the changes are read: back to Everything.
        onCancel: () => {
          only?.destroy();
          only = null;
          onlyBody.replaceChildren();
          setMode("everything");
        },
      });
      dialog.hiveOnly = only;
    }
  };
  modes.addEventListener("change", (event) => setMode(event.target.value));

  const load = async () => {
    body.replaceChildren(el("p", { class: "note" }, ["Looking at the changes…"]));
    let preview;
    try {
      // Without the catalog of the units: Only… asks for it.
      preview = await api(`${base}/merge-preview?${new URLSearchParams({ from, into, units: "0" })}`);
    } catch (e) {
      body.replaceChildren(el("div", { class: "error" }, [e.message.replace(/^\d+ /, "")]));
      return;
    }
    if (preview.upToDate) modes.hidden = true;
    render(preview);
  };

  const render = (preview, errorText) => {
    const footer = el("div", { class: "footer" }, [el("button", { class: "pill plain", onclick: close }, ["Close"])]);
    if (preview.upToDate) {
      body.replaceChildren(el("p", {}, [`Nothing to merge: ${into} already has everything ${from} has.`]), footer);
      return;
    }
    const { changes } = preview;
    const lines = [];
    lines.push(el("p", { style: "margin-top:0" }, [
      `${preview.ahead} change${preview.ahead === 1 ? "" : "s"} on ${from}` +
        (preview.behind ? `; ${into} has ${preview.behind} of its own since they parted.` : "."),
    ]));
    const facts = el("ul", { class: "merge-facts" });
    if (changes.from.length) facts.append(el("li", {}, [`Glyphs changed on ${from}: `, el("b", {}, [listNames(changes.from)])]));
    // The changes beyond the glyph are listed below, with their domain: the
    // files they come from are not repeated here.
    const beyond = preview.beyondTheGlyph || [];
    const described = new Set(
      beyond.map((c) => (c.area === "features" ? "features.txt" : c.area === "kerning" ? "kerning.csv" : "font-data.json"))
    );
    const otherFiles = changes.files.filter((f) => !described.has(f));
    if (otherFiles.length) {
      facts.append(el("li", {}, [`Also: ${otherFiles.map((f) => FILE_LABELS[f] || f).join(", ")}`]));
    }
    if (preview.merged.length) {
      facts.append(el("li", {}, [
        "Changed on both, merged automatically (different sources): ",
        el("b", {}, [listNames(preview.merged.map((p) => FILE_LABELS[p] || p))]),
      ]));
    }
    if (changes.into.length) facts.append(el("li", { class: "quiet" }, [`Changed on ${into} only (kept): ${listNames(changes.into)}`]));
    lines.push(facts);
    if (beyond.length) {
      const closed = new Set(preview.closedDomains || []);
      lines.push(el("h4", {}, ["Beyond the glyph"]));
      lines.push(
        el(
          "ul",
          { class: "merge-beyond" },
          beyond.map((c) =>
            el("li", { class: closed.has(c.domain) ? "closed" : "", "data-domain": c.domain }, [
              el("span", {}, [c.summary]),
              el("span", { class: "domain" }, [c.domainLabel]),
            ])
          )
        )
      );
      // A state copied from an earlier main comes back with the merge.
      for (const back of preview.broughtBack || []) {
        lines.push(el("p", { class: "note brought-back", "data-domain": back.domain }, [back.text]));
      }
    }

    const resolutions = {};
    const merge = el("button", { class: "pill blue" }, ["Merge"]);
    const update = () => {
      merge.disabled = !preview.canMerge || preview.conflicts.some((c) => !resolutions[c.path]);
    };
    if (preview.conflicts.length) {
      lines.push(el("h4", {}, [
        `${preview.conflicts.length} conflict${preview.conflicts.length === 1 ? "" : "s"}: ` +
          "changed differently on both sides. Choose the version to keep.",
      ]));
      const list = el("div", { class: "merge-conflicts" });
      for (const conflict of preview.conflicts) {
        const choose = (side) => {
          resolutions[conflict.path] = side;
          for (const button of row.querySelectorAll(".side")) {
            button.classList.toggle("chosen", button.dataset.side === side);
          }
          update();
        };
        const side = (which, label, ref) => {
          const canvas = conflict.kind === "glyph" ? el("canvas", { class: "thumb" }) : null;
          const button = el("button", { class: "side", "data-side": which, onclick: () => choose(which) }, [
            canvas,
            el("span", {}, [label]),
          ]);
          if (canvas) {
            const glyphName = conflict.glyph;
            (async () => {
              const version = glyphName ? await drawer(glyphName, ref) : null;
              if (!version?.glyph) return drawOutline(canvas, null, "deleted");
              const layerName = conflictLayer(version.glyph, conflict.parts, version.module.pickLayerName);
              drawOutline(canvas, await version.draw(layerName), "no such layer");
            })().catch((error) => console.warn("Fontra Hive: a conflict could not be drawn", error));
          }
          return button;
        };
        const what = conflict.glyph ? `“${conflict.glyph}”` : FILE_LABELS[conflict.path] || conflict.path;
        const detail = conflict.deleted
          ? `deleted on ${conflict.deleted === "ours" ? into : from}, changed on the other`
          : conflict.parts.join(", ");
        const row = el("div", { class: "merge-conflict", "data-path": conflict.path }, [
          el("div", { class: "what" }, [el("b", {}, [what]), el("small", {}, [detail])]),
          el("div", { class: "sides" }, [
            side("ours", `Keep ${into}`, preview.intoHead),
            side("theirs", `Take ${from}`, preview.fromHead),
          ]),
        ]);
        list.append(row);
      }
      lines.push(list);
    }
    if (!preview.canMerge) {
      lines.push(
        el("p", { class: preview.closedDomains?.length ? "note cannot" : "note" }, [
          preview.cannotMerge || `Only managers and admins can merge into ${into}.`,
        ])
      );
    } else {
      lines.push(el("p", { class: "note" }, [
        `People working on ${into} see the changes arrive. Nothing is lost: ` +
          `${into}'s history keeps the version before the merge.`,
      ]));
    }
    const error = el("div", { class: "error" }, [errorText || ""]);
    merge.addEventListener("click", async () => {
      merge.disabled = true;
      merge.textContent = "Merging…";
      body.setAttribute("aria-busy", "true");
      error.textContent = "";
      try {
        const query = new URLSearchParams({ from, into, fromHead: preview.fromHead, intoHead: preview.intoHead });
        const done = await api(`${base}/merge?${query}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ resolutions }),
        });
        showDone(done);
      } catch (e) {
        error.textContent = /changed|meanwhile|conflicts/.test(e.message)
          ? "The branches changed meanwhile: look again before merging."
          : e.message.replace(/^\d+ /, "");
        footer.prepend(el("button", { class: "pill plain", onclick: load }, ["Look again"]));
        merge.textContent = "Merge";
        update();
      } finally {
        body.removeAttribute("aria-busy");
      }
    });
    update();
    footer.append(merge);
    body.replaceChildren(...lines, error, footer);
  };

  const showDone = (done) => {
    onDone?.(done);
    const n = done.glyphs.length;
    body.replaceChildren(
      el("p", { style: "margin-top:0" }, [
        done.fastForward
          ? `${into} is up to date with ${from}.`
          : `Merged: ${n} glyph${n === 1 ? "" : "s"} changed in ${into}.`,
      ]),
      el("div", { class: "footer" }, [
        el("button", { class: "pill plain", onclick: close }, ["Close"]),
        onMerged
          ? el("button", { class: "pill blue", onclick: () => { close(); onMerged(done); } }, [`Open ${into}`])
          : null,
      ])
    );
  };

  setMode(mode);
  return dialog;
}

// --- the Hive UI ------------------------------------------------------------------

export class HiveViews {
  constructor({ me, project, access, view, source = "dev" }) {
    this.me = me;
    // "hive-api", "dev" (hive-dev-users.json), or "try" (a font kept in the
    // browser, Try Fontra: one person, no accounts; only the branch pill)
    this.source = source;
    this.project = project;
    this.access = access;
    this.view = view;
    this.client = Math.random().toString(36).slice(2) + Date.now().toString(36);
    this.others = [];
    this.menu = null;
    this.menuOwner = null; // the element that opened this.menu
    this.branches = null; // what /branches answered
    this.showArchived = false; // the menu's "Deleted branches" unfolded
  }

  async mount() {
    ensureStyle();
    // Fontra adds #fontra-project-name to the top bar once the project is
    // open; wait for it so that ours sits next to it.
    const topBar = await waitFor(() => {
      const bar = document.querySelector(".top-bar-container");
      if (!bar) return null;
      if (this.project && !bar.querySelector("#fontra-project-name")) return null;
      return bar;
    }, this.view === "projects" ? 0 : WAIT_TIMEOUT_MS);

    this.stack = el("span", { class: "hive-stack" });
    this.chip = el("button", { class: "hive-chip", title: this.me.name, onclick: (e) => this.toggleUserMenu(e) }, [
      avatar(this.me, 26),
    ]);
    if (this.source === "hive-api") {
      this.bell = new NotificationBell({
        username: this.me.username,
        onClick: (event) => this.toggleNotifications(event),
      });
    }
    if (this.source === "try") {
      if (topBar && this.project) {
        const right = el("div", { class: "hive-right" });
        const projectName = topBar.querySelector("#fontra-project-name");
        topBar.append(right);
        if (projectName) right.append(projectName);
        right.append(this.makeBranchPill(projectName));
      }
      document.addEventListener("click", (event) => {
        if (this.menu && !this.menu.contains(event.target) && !this.menuOwner?.contains(event.target)) {
          this.closeMenu();
        }
      });
      return;
    }
    if (topBar) {
      const right = el("div", { class: "hive-right" });
      const projectName = topBar.querySelector("#fontra-project-name");
      topBar.append(right);
      right.append(this.stack);
      if (projectName) right.append(projectName); // moved next to ours
      if (this.project) right.append(this.makeBranchPill(projectName));
      if (this.bell) right.append(this.bell.element);
      right.append(this.chip);
      if (this.access && this.access.role && !this.access.capabilities.includes("edit")) {
        // The accounts service may say why (its own words, and where to act).
        const notice = this.access.notice;
        topBar.append(
          notice
            ? el("a", { class: "hive-badge", title: notice.text, href: notice.url || "#", target: "_blank" }, [
                "Read only · why?",
              ])
            : el("span", { class: "hive-badge", title: "Your role on this project cannot edit" }, [
                `Read only · ${this.access.role}`,
              ])
        );
      } else if (this.access?.role) {
        // Beyond the glyph: what this project keeps to some people.
        const compatible = this.access.glyphsappCompatible !== false;
        const closed = closedDomainBadge(this.view, this.access.capabilities, compatible);
        if (closed) topBar.append(el("span", { class: "hive-badge", title: closed.title }, [closed.label]));
        // The Rules are the designer's in a GlyphsApp-compatible project
        // only (lot g3-s5); otherwise Font info opens read-only (the server).
        if (this.view === "fontinfo" && compatible && !this.access.capabilities.includes("fontsettings")) mountBracketRulesOnly();
        if (this.view === "editor" && !this.access.capabilities.includes("kerning")) this.closeKerningTool();
        if (!this.access.capabilities.includes("plugindata")) closeProjectGlyphSets();
      }
    } else {
      document.body.append(
        el("div", { class: "hive-corner" }, [this.stack, this.bell?.element, this.chip])
      );
    }

    if (this.project) {
      this.installFileMenu();
      this.installExport();
      if (this.view === "fontoverview") this.installOverviewMarks();
      this.heartbeat();
      this.timer = setInterval(() => this.heartbeat(), HEARTBEAT_MS);
    }
    if (this.source === "hive-api") {
      this.keepSessionAlive();
      this.bell.start();
    }
    document.addEventListener("click", (event) => {
      if (this.menu && !this.menu.contains(event.target) && !this.menuOwner?.contains(event.target)) {
        this.closeMenu();
      }
    });
  }

  // The editor's kerning tool, for a designer to whom the project keeps the
  // kerning closed: greyed, and never selected (the server refuses the
  // edits anyway).
  async closeKerningTool() {
    const editor = await waitFor(() => window.editorController?.tools?.["kerning-tool"] && window.editorController);
    if (!editor) return;
    const select = editor.setSelectedTool.bind(editor);
    editor.setSelectedTool = (identifier, ...rest) =>
      identifier === "kerning-tool" ? undefined : select(identifier, ...rest);
    if (editor.selectedToolIdentifier === "kerning-tool") select("pointer-tool");
    for (const button of document.querySelectorAll('[data-tool="kerning-tool"]')) {
      button.classList.add("hive-tool-closed");
      button.title = KERNING_CLOSED;
      button.setAttribute("aria-disabled", "true");
    }
  }

  keepSessionAlive() {
    this.lastRefresh = Date.now();
    const renew = async () => {
      this.lastRefresh = Date.now();
      await refreshSession();
    };
    this.refreshTimer = setInterval(renew, REFRESH_MS);
    // Timers sleep with the laptop: renew on coming back if it is late.
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && Date.now() - this.lastRefresh > REFRESH_MS) renew();
    });
  }

  // --- presence --------------------------------------------------------------

  currentGlyph() {
    return window.editorController?.sceneSettings?.selectedGlyphName || null;
  }

  async heartbeat() {
    try {
      const data = await api(`/api/hive/projects/${encodeURIComponent(this.project.name)}/presence`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          client: this.client,
          view: this.view,
          branch: this.project.branch,
          glyph: this.currentGlyph(),
        }),
      });
      this.others = data.others || [];
      this.renderPresence();
    } catch (error) {
      // network hiccup: next heartbeat
    }
  }

  renderPresence() {
    // One avatar per person (several tabs of the same person count once).
    const people = new Map();
    for (const entry of this.others) {
      if (entry.username === this.me.username) continue;
      if (!people.has(entry.username)) people.set(entry.username, []);
      people.get(entry.username).push(entry);
    }
    this.stack.replaceChildren();
    for (const [username, entries] of people) {
      const face = avatar({ username, name: entries[0].name }, 24);
      face.title = entries.map(describePresence).join("\n");
      this.stack.append(face);
    }
    this.stack.title = people.size ? "Also on this project" : "";
  }

  // --- user menu -------------------------------------------------------------

  toggleUserMenu(event) {
    event.stopPropagation();
    if (this.menu) {
      const wasOurs = this.menuOwner === this.chip;
      this.closeMenu();
      if (wasOurs) return;
    }
    const rect = this.chip.getBoundingClientRect();
    const others = mostSpecificPerPerson(this.others, this.me.username);
    const role = this.access?.role;
    this.menu = el("div", { class: "hive-menu" }, [
      el("div", { class: "who" }, [
        el("b", {}, [
          this.me.name,
          planBadge(this.me),
        ]),
        el("small", {}, [[this.me.username, this.me.email, role].filter(Boolean).join(" · ")]),
      ]),
      others.length ? el("hr") : null,
      others.length ? el("div", { class: "note" }, ["Also here"]) : null,
      ...others.map((o) =>
        el("div", { class: "person" }, [avatar(o, 20), el("span", {}, [describePresence(o)])])
      ),
      el("hr"),
      el("a", { href: "/" }, ["My projects"]),
      ...this.profileLink(),
      this.me.billingUrl ? el("a", { href: this.me.billingUrl }, ["Plan and billing"]) : null,
      this.project ? el("a", { onclick: () => { this.closeMenu(); this.openShare(); } }, ["Share…"]) : null,
      this.mayOpenSettings() ? el("a", { href: projectSettingsURL(this.project.name) }, ["Project settings"]) : null,
      ...this.siteLinks(),
      el("hr"),
      el("a", { href: "/hive/logout" }, ["Sign out"]), // a page that signs out, then goes home
    ]);
    this.showMenu(this.chip, rect);
  }

  // The profile on Hive's home page (hive-api's accounts only): name, keyboard
  // shortcuts, emails, password. From an editor tab it opens in another tab:
  // the font stays where it is, and a shortcut set chosen there reaches the
  // editor at once (localStorage, shared by the two tabs).
  profileLink() {
    if (this.source !== "hive-api") return [];
    const target = this.project ? { target: "_blank", rel: "noopener" } : {};
    return [el("a", { href: "/#profile", ...target }, ["Profile"])];
  }

  // The site stays within reach once signed in (hive-api's pages, served by the
  // same deployment: no such pages on the development server or in Try Fontra).
  // In an editor tab they open in another tab: the font stays where it is.
  siteLinks() {
    if (this.source !== "hive-api") return [];
    const target = this.project ? { target: "_blank", rel: "noopener" } : {};
    return [
      el("hr"),
      el("div", { class: "note" }, ["Fontra Hive"]),
      ...SITE_LINKS.map(([label, href]) => el("a", { href, ...target }, [label])),
    ];
  }

  // The bell's menu: the latest ones, unread first.
  async toggleNotifications(event) {
    event.stopPropagation();
    if (this.menu) {
      const wasOurs = this.menuOwner === this.bell.element;
      this.closeMenu();
      if (wasOurs) return;
    }
    const rect = this.bell.element.getBoundingClientRect();
    const asked = (this.notificationsAsked = {});
    let list;
    try {
      list = await this.bell.list();
    } catch (error) {
      return;
    }
    this.bell.setCount(list.count);
    // Another click or menu while it answered: that one wins.
    if (this.menu || asked !== this.notificationsAsked) return;
    const item = (n) =>
      el(
        "a",
        {
          class: `notification${n.read ? "" : " unread"}`,
          onclick: () => {
            this.closeMenu();
            this.bell.open(n);
          },
        },
        [notificationText(n), el("small", {}, [timeAgo(Date.parse(n.created) / 1000)])]
      );
    const markAll = el(
      "a",
      {
        onclick: async () => {
          this.closeMenu();
          this.bell.closeBubble();
          await this.bell.markRead({ all: true });
        },
      },
      ["Mark all read"]
    );
    this.menu = el("div", { class: "hive-menu hive-notifications" }, [
      el("div", { class: "head" }, ["Notifications", list.count ? markAll : null]),
      ...(list.notifications.length
        ? list.notifications.map(item)
        : [el("div", { class: "note" }, ["Nothing yet."])]),
    ]);
    this.showMenu(this.bell.element, rect);
  }

  // The project's page on Hive's home page (hive-api only). Everyone has it
  // there, and sees what their role allows: one click from any view.
  mayOpenSettings() {
    return !!this.project && this.source === "hive-api";
  }

  showMenu(owner, rect) {
    this.menu.style.top = `${rect.bottom + 4}px`;
    this.menu.style.right = `${Math.max(8, window.innerWidth - rect.right)}px`;
    this.menuOwner = owner;
    owner.classList.add("open");
    document.body.append(this.menu);
  }

  closeMenu() {
    this.menu?.remove();
    this.menu = null;
    this.menuOwner?.classList.remove("open");
    this.menuOwner = null;
  }

  // --- branches ------------------------------------------------------------------

  branchesPath() {
    return `/api/hive/projects/${encodeURIComponent(this.project.name)}/branches`;
  }

  // ⎇ main ▾, next to the project name. Coloured off the default branch.
  makeBranchPill(projectNameElement) {
    this.branchPill = el("button", { class: "hive-branch", title: "Branches of this project" });
    this.branchLabel = el("span", {}, [this.project.branch]);
    const icon = el("span");
    icon.innerHTML = BRANCH_ICON;
    this.branchPill.append(icon.firstChild, this.branchLabel, el("small", {}, ["▾"]));
    this.branchPill.addEventListener("click", (event) => this.toggleBranchMenu(event));
    // Fontra's project name says "Name · branch" off the default branch: the
    // pill says it now.
    // Only its text: Fontra's lock (a read-only branch) stays before it.
    const suffix = ` · ${this.project.branch}`;
    if (projectNameElement?.textContent.endsWith(suffix)) {
      const text = [...projectNameElement.childNodes]
        .reverse()
        .find((n) => n.nodeType === Node.TEXT_NODE && n.textContent.endsWith(suffix));
      if (text) text.textContent = text.textContent.slice(0, -suffix.length);
      else projectNameElement.textContent = projectNameElement.textContent.slice(0, -suffix.length);
    }
    this.loadBranches();
    return this.branchPill;
  }

  async loadBranches() {
    try {
      this.branches = await api(this.branchesPath());
    } catch (error) {
      return null;
    }
    // A URL without "@branch" is on the default branch, whatever its name.
    if (!this.project.identifier.includes("@")) this.project.branch = this.branches.default;
    this.branchLabel.textContent = this.project.branch;
    this.branchPill.classList.toggle("off-default", this.project.branch !== this.branches.default);
    this.showBranchBanner();
    return this.branches;
  }

  // Once per page: the branch open is one the person may not write.
  showBranchBanner() {
    if (this.bannerShown || this.source === "try") return;
    const current = this.branches?.branches?.find((b) => b.name === this.project.branch);
    const banner = branchBanner(current, this.access, () => this.openNewBranch({ from: current.name }));
    if (!banner) return;
    this.bannerShown = true;
    this.banner = banner;
    document.body.append(banner);
    this.watchReopen(current.name);
  }

  // The page stays read-only until it is reloaded: Fontra decides when it
  // opens. Ask /branches again when the tab comes back and every minute
  // while it is shown; when the person may write again, say so, with Reload.
  // The other way needs nothing: the server refuses the next edit, and
  // installEditGuard undoes it and says why.
  watchReopen(branchName) {
    if (this.reopenWatch) return;
    const watch = { branch: branchName, every: REOPEN_EVERY_MS, last: 0, checks: 0 };
    const check = async () => {
      if (document.visibilityState === "hidden" || Date.now() - watch.last < REOPEN_GAP_MS) return;
      watch.last = Date.now();
      watch.checks++;
      let data;
      try {
        data = await api(this.branchesPath());
      } catch (error) {
        return; // offline, or the server restarting: next time
      }
      const branch = data?.branches?.find((b) => b.name === branchName);
      if (branch?.canEdit === true && this.reopenWatch === watch) {
        this.stopReopenWatch();
        this.branches = data;
        this.banner?.remove();
        this.banner = reopenedBanner(branchName, () => this.reloadPage());
        document.body.append(this.banner);
      }
    };
    watch.check = check;
    watch.onVisible = () => {
      if (document.visibilityState === "visible") check();
    };
    watch.timer = setInterval(check, watch.every);
    document.addEventListener("visibilitychange", watch.onVisible);
    this.reopenWatch = watch;
  }

  stopReopenWatch() {
    const watch = this.reopenWatch;
    if (!watch) return;
    clearInterval(watch.timer);
    document.removeEventListener("visibilitychange", watch.onVisible);
    this.reopenWatch = null;
  }

  reloadPage() {
    location.reload();
  }

  async gotoBranch(branch) {
    // In Try, the last edits may still be on their way to the browser's
    // storage: written now, so that leaving asks nothing.
    try {
      await window.hiveTry?.flush?.();
    } catch (error) {
      console.warn(error);
    }
    location.href = branchURL(location.href, this.project.name, branch, this.branches.default);
  }

  async toggleBranchMenu(event) {
    event.stopPropagation();
    if (this.menu) {
      const wasOurs = this.menuOwner === this.branchPill;
      this.closeMenu();
      if (wasOurs) return;
    }
    const rect = this.branchPill.getBoundingClientRect();
    const data = (await this.loadBranches()) || this.branches;
    this.closeMenu(); // another one may have opened meanwhile
    if (!data) return;
    const people = new Map(); // branch -> people on it (one avatar each)
    for (const entry of mostSpecificPerPerson(this.others, this.me.username)) {
      const branch = entry.branch || data.default;
      if (!people.has(branch)) people.set(branch, []);
      people.get(branch).push(entry);
    }
    const rows = data.branches.map((b) => {
      const current = b.name === this.project.branch;
      const mayDelete = !b.isDefault && (data.can.delete || (data.can.create && b.createdBy === data.you));
      const deleteButton = mayDelete
        ? el("button", {
            class: "delete",
            title: current ? "Switch to another branch to delete this one"
              : b.open ? "Someone has this branch open" : `Delete ${b.name}…`,
            disabled: current || b.open ? "" : null,
            onclick: (e) => {
              e.stopPropagation();
              this.closeMenu();
              this.openDeleteBranch(b);
            },
          }, ["×"])
        : el("span", { style: "width:22px" });
      const faces = el("span", { class: "faces" }, (people.get(b.name) || []).map((p) => {
        const face = avatar(p, 18);
        face.title = describePresence(p);
        return face;
      }));
      const who = b.author ? ` · ${b.author}` : "";
      return el("div", {
        class: `branch-row${current ? " current" : ""}`,
        "data-branch": b.name,
        title: b.message,
        onclick: current ? null : () => this.gotoBranch(b.name),
      }, [
        el("span", { class: "check" }, [current ? "✓" : ""]),
        el("span", { class: "text" }, [
          el("b", {}, [branchLock(b), b.name]),
          el("small", {}, [`${compareWithDefault(b, data.default)} · ${timeAgo(b.time)}${who}`]),
        ]),
        faces,
        deleteButton,
      ]);
    });
    const archived = data.archived || [];
    const archivedRows = archived.map((a) =>
      el("div", { class: "branch-row archived", "data-tag": a.tag, title: a.tag }, [
        el("span", { class: "check" }),
        el("span", { class: "text" }, [
          el("b", {}, [a.name]),
          el("small", {}, [
            `deleted ${timeAgo(a.deleted)} by ${a.deletedBy}` +
              (a.ahead ? ` · ${a.ahead} not in ${data.default}` : ""),
          ]),
        ]),
        mayRestore(a, data)
          ? el("button", {
              class: "restore",
              onclick: (e) => {
                e.stopPropagation();
                this.closeMenu();
                this.branchDialog = openRestoreBranchDialog(this.project.name, a, {
                  defaultBranch: data.default,
                  onRestored: (branch) => this.gotoBranch(branch),
                });
              },
            }, ["Restore"])
          : null,
      ])
    );
    const archivedBox = el("div", { class: `archived-list${this.showArchived ? "" : " hidden"}` }, archivedRows);
    const archivedToggle = archived.length
      ? el("a", {
          class: "archived-toggle",
          onclick: (e) => {
            e.stopPropagation();
            this.showArchived = !this.showArchived;
            archivedBox.classList.toggle("hidden", !this.showArchived);
            archivedToggle.firstChild.textContent = this.showArchived ? "▾ " : "▸ ";
          },
        }, [el("span", {}, [this.showArchived ? "▾ " : "▸ "]), `Deleted branches (${archived.length})`])
      : null;
    this.menu = el("div", { class: "hive-menu branches" }, [
      el("div", { class: "title" }, ["Branches"]),
      ...rows,
      archivedToggle ? el("hr") : null,
      archivedToggle,
      archivedToggle ? archivedBox : null,
      el("hr"),
      ...this.mergeMenuItems(data),
      el("a", {
        class: data.can.create ? "" : "disabled",
        title: data.can.create ? "" : "Your role cannot make branches",
        onclick: () => {
          this.closeMenu();
          this.openNewBranch();
        },
      }, ["New branch…"]),
      data.can.import
        ? el("a", {
            class: "import-branch",
            title: `A font as a new branch from ${data.default}: then merge what you want of it`,
            onclick: () => {
              this.closeMenu();
              this.openImportIntoBranch();
            },
          }, ["Import into a new branch…"])
        : null,
    ]);
    this.showMenu(this.branchPill, rect);
  }

  // Off the default branch: merge it into the default one (managers and
  // admins), bring it up to date with the default one (who can edit).
  mergeMenuItems(data) {
    const current = data.branches.find((b) => b.name === this.project.branch);
    if (!current || current.isDefault) return [];
    const into = data.default;
    const items = [
      el("a", {
        class: data.can.merge && current.ahead ? "" : "disabled",
        title: !data.can.merge ? `Only managers and admins merge into ${into}`
          : !current.ahead ? `Everything on ${current.name} is in ${into}` : "",
        onclick: () => {
          this.closeMenu();
          this.branchDialog = openMergeDialog(this.project.name, {
            from: current.name,
            into,
            defaultBranch: into,
            onMerged: () => this.gotoBranch(into),
            onDone: () => this.loadBranches(),
          });
        },
      }, [`Merge into ${into}…`]),
      el("a", {
        class: data.can.create && current.behind && current.canEdit !== false ? "" : "disabled",
        title: current.canEdit === false ? current.cannotEdit || "" : current.behind ? "" : `Nothing new on ${into}`,
        onclick: () => {
          this.closeMenu();
          this.branchDialog = openMergeDialog(this.project.name, {
            from: into,
            into: current.name,
            title: `Update “${current.name}” from “${into}”`,
          });
        },
      }, [`Update from ${into}…` + (current.behind ? ` (${current.behind} new)` : "")]),
      this.takeMenuItem(data, current),
      current.canChangeWriters
        ? el("a", {
            onclick: () => {
              this.closeMenu();
              openBranchWritersDialog(this.project.name, current.name, { onSaved: () => this.loadBranches() });
            },
          }, ["Who can edit this branch…"])
        : null,
      el("hr"),
    ];
    return items;
  }

  // Take from branch… (R2d): a part of another branch, into this one, by
  // the same dialog as a merge. Who can edit this branch (session 1's
  // sentence when it is not open to them).
  takeMenuItem(data, current) {
    const others = data.branches.filter((b) => b.name !== current.name);
    const open = data.can.create && current.canEdit !== false && others.length > 0;
    return el("a", {
      class: `take-from${open ? "" : " disabled"}`,
      title: current.canEdit === false
        ? current.cannotEdit || ""
        : !data.can.create ? "Your role cannot edit this branch"
        : !others.length ? "No other branch to take from" : "",
      onclick: () => {
        this.closeMenu();
        this.openTakeFromBranch(data, current);
      },
    }, ["Take from branch…"]);
  }

  openTakeFromBranch(data, current) {
    const { dialog, close } = this.dialog(`Take from a branch into “${current.name}”`);
    this.branchDialog = dialog;
    const others = data.branches.filter((b) => b.name !== current.name);
    const choice = el("select", { "aria-label": "Branch", class: "take-branch" }, others.map((b) =>
      el("option", { value: b.name }, [`${b.name} · ${compareWithDefault(b, data.default)}`])
    ));
    const next = el("button", { class: "pill blue" }, ["Look at its changes"]);
    next.addEventListener("click", () => {
      const from = choice.value;
      close();
      this.branchDialog = openMergeDialog(this.project.name, {
        from,
        into: current.name,
        take: true,
        mode: "only",
        defaultBranch: data.default,
        title: `Take from “${from}” into “${current.name}”`,
        onDone: () => this.loadBranches(),
      });
    });
    dialog.append(
      el("p", { class: "note", style: "margin-top:0" }, [
        `Glyphs, kerning or settings of another branch, into ${current.name}: all of it, or only a part. ` +
          "A commit with one parent: the other branch is not merged.",
      ]),
      el("label", {}, ["From", choice]),
      el("div", { class: "footer" }, [el("button", { class: "pill plain", onclick: close }, ["Cancel"]), next])
    );
    choice.focus();
  }

  dialog(title) {
    return modalDialog(title);
  }

  async openNewBranch({ from: start = null } = {}) {
    const data = this.branches;
    const { dialog, close } = this.dialog("New branch");
    this.branchDialog = dialog;
    const name = el("input", { "aria-label": "Branch name", placeholder: "e.g. bold-extension, ana/italic",
                               maxlength: "100", autocomplete: "off", spellcheck: "false" });
    const from = el("select", { "aria-label": "Start from" }, [
      el("option", { value: this.project.branch }, [`${this.project.branch}, as it is now`]),
      data && data.default !== this.project.branch
        ? el("option", { value: data.default }, [`${data.default}, as it is now`])
        : null,
    ]);
    if (start) from.value = start; // the banner's: from the branch open
    const error = el("div", { class: "error" });
    const create = el("button", { class: "pill blue", disabled: "" }, ["Create"]);
    const submit = async () => {
      const problem = branchNameProblem(name.value.trim());
      if (problem) {
        error.textContent = problem;
        return;
      }
      create.disabled = true;
      error.textContent = "";
      try {
        const query = new URLSearchParams({ name: name.value.trim(), from: from.value });
        const created = await api(`${this.branchesPath()}?${query}`, { method: "POST" });
        close();
        this.gotoBranch(created.branch.name);
      } catch (e) {
        error.textContent = e.message.replace(/^\d+ /, "");
        create.disabled = false;
      }
    };
    name.addEventListener("input", () => {
      const problem = name.value.trim() ? branchNameProblem(name.value.trim()) : null;
      error.textContent = problem || "";
      create.disabled = !name.value.trim() || !!problem;
    });
    name.addEventListener("keydown", (e) => e.key === "Enter" && submit());
    create.addEventListener("click", submit);
    dialog.append(
      el("p", { class: "note", style: "margin-top:0" }, [
        `A branch is a copy of the font to try things out without changing ${data?.default || "main"}. ` +
          "Its changes can be merged back later.",
      ]),
      el("label", {}, ["Name", name]),
      el("label", {}, ["Start from", from]),
      error,
      el("div", { class: "footer" }, [el("button", { class: "pill plain", onclick: close }, ["Cancel"]), create])
    );
    name.focus();
    // Snapshots of the current branch are good starting points too.
    try {
      const query = new URLSearchParams({ branch: this.project.branch });
      const { snapshots } = await api(
        `/api/hive/projects/${encodeURIComponent(this.project.name)}/snapshots?${query}`
      );
      for (const snapshot of snapshots || []) {
        from.append(el("option", { value: `snapshot/${snapshot.name}` }, [
          `Snapshot “${snapshot.title}” · ${timeAgo(snapshot.time)}`,
        ]));
      }
    } catch (e) {
      // no snapshots: the branches are enough
    }
  }

  // A font as a new branch started at the head of the default branch,
  // which does not change: most often the .glyphs back from production, of
  // which a merge then takes what one wants (Font settings only, Kerning
  // only, some glyphs). Admins (as for an import).
  openImportIntoBranch() {
    const main = this.branches?.default || "main";
    const project = encodeURIComponent(this.project.name);
    const { dialog, close } = this.dialog("Import into a new branch");
    this.branchDialog = dialog;
    const name = el("input", { "aria-label": "Branch name", placeholder: "e.g. production",
                               maxlength: "100", autocomplete: "off", spellcheck: "false" });
    const file = el("input", { type: "file", "aria-label": "Font", accept: IMPORT_ACCEPT });
    const error = el("div", { class: "error" });
    const status = el("div", { class: "note" });
    const go = el("button", { class: "pill blue", disabled: "" }, ["Import"]);
    const problem = () =>
      (name.value.trim() ? branchNameProblem(name.value.trim()) : null) || importFileProblem(file.files[0]);
    const update = () => {
      error.textContent = problem() || "";
      go.disabled = !name.value.trim() || !file.files[0] || !!problem();
    };
    name.addEventListener("input", update);
    file.addEventListener("change", update);
    go.addEventListener("click", async () => {
      if (problem()) return;
      go.disabled = true;
      error.textContent = "";
      status.textContent = `Importing ${file.files[0].name}…`;
      try {
        // Asked with the branch: the server says no before the file is sent
        // (a project that follows a Git repository, among others).
        const query = new URLSearchParams({ branch: name.value.trim() });
        const check = await fetch(`/api/hive/projects/${project}/import/check?${query}`, { credentials: "same-origin" });
        if (!check.ok && check.status !== 404) throw new Error(await check.text());
        const body = new FormData();
        body.append("file", file.files[0]);
        const imported = await api(`/api/hive/projects/${project}/import?${query}`, {
          method: "POST",
          body,
        });
        const warned = (Array.isArray(imported.warnings) ? imported.warnings : [])
          .filter((w) => typeof w === "string")
          .join(" ");
        if (warned) {
          // The branch is made; what was left out is said before it opens.
          status.textContent = `Imported into ${imported.branch.name}. ${warned}`;
          go.replaceWith(
            el("button", {
              class: "pill blue",
              onclick: () => {
                close();
                this.gotoBranch(imported.branch.name);
              },
            }, ["Open the branch"])
          );
          return;
        }
        close();
        this.gotoBranch(imported.branch.name);
      } catch (e) {
        status.textContent = "";
        error.textContent = e.message.replace(/^\d+ /, "");
        go.disabled = false;
      }
    });
    dialog.append(
      el("p", { class: "note", style: "margin-top:0" }, [importIntoBranchNote(main)]),
      el("p", { class: "note" }, [GLYPHS_CATCH_UP]),
      el("label", {}, ["Name", name]),
      el("label", {}, ["Font", file]),
      error,
      status,
      el("div", { class: "footer" }, [el("button", { class: "pill plain", onclick: close }, ["Cancel"]), go])
    );
    name.focus();
  }

  openDeleteBranch(branch) {
    const data = this.branches;
    const { dialog, close } = this.dialog(`Delete the branch “${branch.name}”?`);
    this.branchDialog = dialog;
    const error = el("div", { class: "error" });
    const remove = el("button", { class: "pill red" }, ["Delete"]);
    remove.addEventListener("click", async () => {
      remove.disabled = true;
      try {
        const query = new URLSearchParams({ branch: branch.name });
        await api(`${this.branchesPath()}?${query}`, { method: "DELETE" });
        close();
        await this.loadBranches();
      } catch (e) {
        error.textContent = e.message.replace(/^\d+ /, "");
        remove.disabled = false;
      }
    });
    dialog.append(
      el("p", {}, [deleteBranchWords(branch, data.default, "restored from “Deleted branches”, in this menu")]),
      error,
      el("div", { class: "footer" }, [el("button", { class: "pill plain", onclick: close }, ["Cancel"]), remove])
    );
  }

  // --- File › Share… ---------------------------------------------------------

  // The grid's marks for a font of Glyphs (overview-marks.js): loaded on
  // the font overview only.
  async installOverviewMarks() {
    const controller = await waitFor(
      () => window.fontOverviewController?.glyphCellView && window.fontOverviewController
    );
    if (!controller) return;
    try {
      const { installOverviewMarks } = await import("./overview-marks.js");
      installOverviewMarks(controller);
    } catch (error) {
      console.error("Fontra Hive: the overview's marks could not start", error);
    }
  }

  installFileMenu() {
    waitFor(viewController).then((controller) => {
      if (!controller || controller.getFileMenuItems) return;
      controller.getFileMenuItems = () => [
        { title: "Share…", callback: () => this.openShare() },
        { title: "-" },
        ...defaultFileMenuItems(controller),
      ];
    });
  }

  // --- File › Export as: a download ---------------------------------------------

  // Fontra's "Export as" asks the server to write a file (Fontra Pak opens a
  // save dialog); in a browser it must be a download. The formats come from
  // Hive's export manager; the choice becomes a GET of …/export.
  installExport() {
    waitFor(() => viewController()?.fontController).then((fontController) => {
      if (!fontController) return;
      fontController.exportAs = (options) => exportDownload(this.project, options?.format);
    });
  }

  async openShare() {
    if (this.source === "hive-api") return this.openShareHiveApi();
    const backdrop = el("div", { class: "hive-backdrop", onclick: () => close() });
    const dialog = el("div", { class: "hive-dialog", role: "dialog" });
    isolateKeys(dialog);
    const close = () => {
      backdrop.remove();
      dialog.remove();
      document.removeEventListener("keydown", onKey, true);
    };
    const onKey = (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        close();
      }
    };
    document.addEventListener("keydown", onKey, true);
    document.body.append(backdrop, dialog);
    this.shareDialog = dialog;
    const base = `/api/hive/projects/${encodeURIComponent(this.project.name)}/members`;
    const render = (data, error) => {
      dialog.replaceChildren(el("h3", {}, [`Share “${this.project.name}”`]));
      for (const m of data.members) {
        const isYou = m.username === data.you;
        const editable = data.canManage && m.via === "collaborator";
        const roleCell = editable
          ? el(
              "select",
              {
                "aria-label": `Role of ${m.name}`,
                onchange: (e) => save({ username: m.username, role: e.target.value }),
              },
              data.roles.map((r) => el("option", { value: r, selected: r === m.role ? "" : null }, [r]))
            )
          : el("span", { class: "role", title: m.via === "collaborator" ? "" : `Role from: ${m.via}` }, [
              m.via === "collaborator" ? m.role : `${m.role} · ${m.via}`,
            ]);
        dialog.append(
          el("div", { class: "hive-member", "data-username": m.username }, [
            avatar(m, 30),
            el("div", { class: "who" }, [
              `${m.name}${isYou ? " (you)" : ""}`,
              el("small", {}, [[m.username, m.email].filter(Boolean).join(" · ")]),
            ]),
            roleCell,
            editable
              ? el("button", {
                  class: "remove",
                  title: `Remove ${m.name}`,
                  onclick: () => save({ username: m.username, role: null }),
                }, ["×"])
              : el("span", { style: "width:22px" }),
          ])
        );
      }
      if (data.canManage) {
        const who = el("select", { "aria-label": "Person to add" }, [
          el("option", { value: "" }, [data.users.length ? "Add a person…" : "Everyone is already a member"]),
          ...data.users.map((u) => el("option", { value: u.username }, [`${u.name} (${u.username})`])),
        ]);
        const role = el("select", { "aria-label": "Role" }, data.roles.map((r) =>
          el("option", { value: r, selected: r === "designer" ? "" : null }, [r])));
        const add = el("button", { class: "pill blue", disabled: "" }, ["Add"]);
        who.addEventListener("change", () => (add.disabled = !who.value));
        add.addEventListener("click", () => save({ username: who.value, role: role.value }));
        dialog.append(el("div", { class: "add" }, [who, role, add]));
        dialog.append(el("p", { class: "note" }, [
          "Development server: people are added from hive-dev-users.json. Invitations by email come with hive-api.",
        ]));
      } else {
        dialog.append(el("p", { class: "note" }, ["Managers and admins can add people and change roles."]));
      }
      if (error) dialog.append(el("div", { class: "error" }, [error]));
      dialog.append(el("div", { class: "footer" }, [el("button", { class: "pill red", onclick: close }, ["Done"])]));
    };
    const save = async (change) => {
      try {
        render(await api(base, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(change),
        }));
      } catch (error) {
        render(await api(base), `Could not change the members (${error.message}).`);
      }
    };
    try {
      render(await api(base));
    } catch (error) {
      dialog.replaceChildren(el("h3", {}, ["Share"]), el("div", { class: "error" }, [error.message]));
    }
  }

  // Share… with hive-api (the dialog is shared with Hive's home page).
  openShareHiveApi() {
    this.shareDialog = openShareDialog(this.project.name, {
      free: !!this.me.freeProject && this.me.freeProject === this.project.name,
      billingUrl: this.me.billingUrl,
    });
  }
}

// The person's plan, as hive-api's /api/me says it: level "free", "solo" or
// "studio" once subscriptions are open; before, "guest" or "solo" (an older
// hive-api sends accountType only: "guest" or "full"). Free's alias in
// accountType is "guest" too, so level comes first. {text, title}, or null
// when there is nothing to say.
export function planLabel(me) {
  const level = me?.level ?? (me?.accountType === "guest" ? "guest" : null);
  if (level === "guest") return { level, text: "Guest", title: "Free guest account: look and comment" };
  if (me?.trial) return { level, text: `Trial · ${me.trial.daysLeft} days left`, title: "Your plan" };
  if (level === "free") {
    return {
      level,
      text: "Free",
      title: "Your plan: one project of your own, with one more designer, a reviewer and an observer",
    };
  }
  if (level === "studio") return { level, text: "Studio", title: "Your plan" };
  if (level === "solo") return { level, text: "Solo", title: "Your plan" };
  return null;
}

function planBadge(me) {
  const label = planLabel(me);
  return label
    ? el("span", { class: "hive-guest-badge", "data-level": label.level, title: label.title }, [label.text])
    : null;
}

// A member whose role above reviewer cannot be used there for now (hive-api's
// "guest" flag: before subscriptions open, a guest account; after, no plan of
// their own nor a seat there, or a Free project's designer place is taken).
export const LIMITED_LABEL = "reviewer at most";
export const LIMITED_TITLE = "For now, this person can look and comment here, not change the fonts";

// On a Free project, the places besides its owner: designer (designer,
// manager or admin), reviewer, observer, one each (hive-api's FREE_LIMITS).
const FREE_PLACES = ["designer", "reviewer", "observer"];
const freePlace = (role) => (role === "manager" || role === "admin" ? "designer" : role);

// The places of a Free project taken, as hive-api counts them: its
// collaborators other than the owner, and the pending invitations.
export function freePlacesTaken(projectName, data) {
  const owner = projectName.split("/")[0];
  const taken = new Set();
  for (const m of data.members || []) {
    if (m.collaboratorRole && m.username !== owner) taken.add(freePlace(m.collaboratorRole));
  }
  for (const inv of data.invitations || []) taken.add(freePlace(inv.role));
  return FREE_PLACES.filter((place) => taken.has(place));
}

// The one line under the invite field: what this person may do on this
// project. On their Free project, its limits (they hold for the Hive team's
// account too); elsewhere, who may be invited (data.inviteNew: the roles a
// new address may get; all of them for the team's account).
export function inviteLegend(projectName, data, { free = false } = {}) {
  const inviteNew = data.inviteNew || [];
  const team = inviteNew.length > 0 && inviteNew.length === (data.roles || []).length;
  if (free) {
    const taken = freePlacesTaken(projectName, data);
    const places =
      taken.length === FREE_PLACES.length
        ? "All three places are taken."
        : taken.length
        ? `Taken: ${taken.join(", ")}.`
        : "None is taken yet.";
    return (
      "Free includes one designer, one reviewer and one observer besides you, " +
      `pending invitations included. ${places} ` +
      (team ? "These limits hold for the Hive team's account too. " : "") +
      "Subscribe to Solo to add more."
    );
  }
  return (
    (inviteNew.length && !team
      ? "People who already have a Hive account, by username or by the address of their account; " +
        "anyone else by email, as reviewer or observer (they open a free account). "
      : team
      ? "Anyone, by username or email. "
      : "People who already have a Hive account, by username or by the address of their account. ") +
    "They receive an email with a link, valid 7 days, and join when they accept."
  );
}

// People and invitations of a hive-api project: who has which role (and
// from where), change roles up to one's own, invite by username or email,
// cancel invitations. Returns the dialog element (closed with Escape, the
// backdrop or Done; onClose is then called). ``free``: the project is the
// person's own Free project (its limits are said under the invite line).
// Beyond the glyph (hive-api's project settings, "Who can change what goes
// beyond the glyph"): the words of each choice.
export const WRITERS_WORDS = {
  all: "all designers",
  managers: "managers and admins only",
  listed: "these people",
};
export const KERNING_CLOSED = "Kerning · ask a manager: on this project, the kerning is kept to some people";
export const GLYPH_SETS_CLOSED =
  "Plug-in data · ask a manager: on this project, the project's glyph sets are kept to some people";

// The badge of a view whose domain the project keeps closed to this person
// (null: none). Font info is font settings, but for its Rules, which are
// drawing (audit G3-1; Jérémie's decision of 9 Dec 2026: every rule is the
// designer's, each pair a bracket; the Rule processing stays font settings)
// in a GlyphsApp-compatible project (`compatible`, lot g3-s5); without the
// option, Font info is all font settings, as before G3.
export function closedDomainBadge(view, capabilities, compatible = true) {
  if (!capabilities?.includes("edit")) return null; // "Read only" says it already
  if (view === "fontinfo" && !capabilities.includes("fontsettings") && !compatible) {
    return {
      label: "Font settings · ask a manager",
      title: "On this project, the font settings are kept to some people: you can look at them, not change them",
    };
  }
  if (view === "fontinfo" && !capabilities.includes("fontsettings")) {
    return {
      label: "Font settings · ask a manager",
      title:
        "On this project, the font settings are kept to some people: you can look at them, not change them. " +
        "Rules are yours: the rules, their ranges and their pairs (each pair is a bracket). " +
        "Their Rule processing stays Font settings. " +
        "A pair becomes its bracket as soon as it is saved: Undo then has nothing to take back; " +
        "take the pair out to delete its bracket.",
    };
  }
  return null;
}

// Fontra's Font info panel of the conditional substitutions ("Rules").
export const RULES_PANEL_ID = "conditional-substitutions-panel";

// Font info for a designer to whom the project keeps the font settings
// closed (audit G3-1; Jérémie's decisions of 8 and 9 Dec 2026): its Rules
// panel is writable, whole. Fontra has one read-only switch for the whole
// page (fontController.readOnly): here it is on for every panel but the
// Rules one. In the Rules panel, the Rule processing (featureTags) is
// refused by the server, which reads what a change writes, and so is a
// rule GlyphsApp cannot write as a bracket; the refusal is said and taken
// back (installEditGuard).
// Returns false when there is nothing to do or it is done already.
export function keepFontInfoToTheBracketRules(controller) {
  const fontController = controller?.fontController;
  const panels = controller?.multiPanelController;
  if (!fontController || !panels || fontController.__hiveBracketRulesOnly) return false;
  fontController.__hiveBracketRulesOnly = true;
  let base = fontController.readOnly;
  Object.defineProperty(fontController, "readOnly", {
    configurable: true,
    get: () => !!base || panels.selectedPanelIdentifier !== RULES_PANEL_ID,
    set: (value) => {
      base = value;
    },
  });
  // A panel drawn before this, writable: drawn again, read-only.
  for (const [id, panel] of Object.entries(panels.panels || {})) {
    if (id !== RULES_PANEL_ID && panel?.initialized) {
      try {
        panel.setupUI?.();
      } catch (error) {
        console.warn("Hive: a Font info panel could not be drawn again", error);
      }
    }
  }
  return true;
}

export async function mountBracketRulesOnly({ timeout = WAIT_TIMEOUT_MS } = {}) {
  const controller = await waitFor(() => window.fontInfoController?.multiPanelController && window.fontInfoController, timeout);
  return controller ? keepFontInfoToTheBracketRules(controller) : false;
}

// One line for the Share dialog: each domain and who can change it.
export function writersSummary(domains) {
  return domains
    .map((d) => {
      const who = d.who === "listed"
        ? `${d.people.length} ${d.people.length === 1 ? "person" : "people"}`
        : WRITERS_WORDS[d.who] || d.who;
      return `${d.label}: ${who}`;
    })
    .join(" · ");
}

export function openShareDialog(projectName, { onClose, free = false, billingUrl = null } = {}) {
  ensureStyle();
  const backdrop = el("div", { class: "hive-backdrop", onclick: () => close() });
  const dialog = el("div", { class: "hive-dialog", role: "dialog" });
  isolateKeys(dialog);
  const close = () => {
    onClose?.();
    backdrop.remove();
    dialog.remove();
    document.removeEventListener("keydown", onKey, true);
  };
  const onKey = (event) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      close();
    }
  };
  document.addEventListener("keydown", onKey, true);
  document.body.append(backdrop, dialog);
  const base = hiveApiProjectPath(projectName);
  const json = (method, body) => ({
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const load = async () => {
    const data = await api(`${base}/members`);
    data.invitations = data.canManage ? (await api(`${base}/invitations`)).invitations : [];
    try {
      data.writers = await api(`${base}/writers`);
    } catch (error) {
      data.writers = null; // an older hive-api, or a development server
    }
    return data;
  };
  const act = async (path, options, done) => {
    try {
      await fetchOk(path, options);
      render(await load(), null, done);
    } catch (error) {
      render(await load(), error.message);
    }
  };
  const render = (data, error, done) => {
    dialog.replaceChildren(el("h3", {}, [`Share “${projectName}”`]));
    for (const m of data.members) {
      const isYou = m.username === data.you;
      // A role that cannot be used above reviewer there only goes between
      // observer and reviewer.
      const choices = m.guest ? data.roles.filter((r) => r === "observer" || r === "reviewer") : data.roles;
      const editable = data.canManage && m.via === "collaborator" && choices.includes(m.role);
      const roleCell = editable
        ? el(
            "select",
            {
              "aria-label": `Role of ${m.name}`,
              onchange: (e) => act(`${base}/collaborators/${encodeURIComponent(m.username)}`, json("PUT", { role: e.target.value })),
            },
            choices.map((r) => el("option", { value: r, selected: r === m.role ? "" : null }, [r]))
          )
        : el("span", { class: "role", title: m.via === "collaborator" ? "" : `Role from: ${m.via}` }, [
            m.via === "collaborator" ? m.role : `${m.role} · ${m.via}`,
          ]);
      const canRemove = m.via === "collaborator" && (editable || isYou);
      dialog.append(
        el("div", { class: "hive-member", "data-username": m.username }, [
          avatar(m, 30),
          el("div", { class: "who" }, [
            `${m.name}${isYou ? " (you)" : ""}`,
            // Said for a role above reviewer only: for a reviewer or an
            // observer, the role menu alone keeps to those two.
            m.guest && !choices.includes(m.role)
              ? el("span", { class: "hive-guest-badge limited", title: LIMITED_TITLE }, [LIMITED_LABEL])
              : null,
            el("small", {}, [[m.username, m.email].filter(Boolean).join(" · ")]),
          ]),
          roleCell,
          canRemove
            ? el("button", {
                class: "remove",
                title: isYou ? "Leave this project" : `Remove ${m.name}`,
                onclick: () => act(`${base}/collaborators/${encodeURIComponent(m.username)}`, { method: "DELETE" }),
              }, ["×"])
            : el("span", { style: "width:22px" }),
        ])
      );
    }
    for (const inv of data.invitations) {
      const who = inv.invitee ? inv.invitee.name : inv.email;
      dialog.append(
        el("div", { class: "hive-member pending", "data-invitation": inv.id }, [
          avatar({ username: inv.invitee?.username || inv.email, name: who }, 30),
          el("div", { class: "who" }, [who, el("small", {}, [`invited · ${inv.role}`])]),
          el("span", { class: "role" }, ["pending"]),
          el("button", {
            class: "remove",
            title: `Cancel the invitation of ${who}`,
            onclick: () => act(`${base}/invitations/${inv.id}`, { method: "DELETE" }),
          }, ["×"]),
        ])
      );
    }
    if (data.canManage) {
      const who = el("input", { "aria-label": "Username or email", placeholder: "Username or email" });
      const role = el("select", { "aria-label": "Role" }, data.roles.map((r) =>
        el("option", { value: r, selected: r === "designer" ? "" : null }, [r])));
      const add = el("button", { class: "pill blue", disabled: "" }, ["Invite"]);
      // Admins may invite a new address as reviewer or observer: the person
      // opens a free account (data.inviteNew: the roles a new address may get).
      const inviteNew = data.inviteNew || [];
      const guestLine = el("p", { class: "note guest-line", hidden: "" });
      const updateGuestLine = () => {
        const email = who.value.includes("@");
        guestLine.hidden = !email || !inviteNew.length || inviteNew.length === data.roles.length;
        guestLine.textContent = inviteNew.includes(role.value)
          ? "If this address has no Hive account yet, this person will open a free account to join (reviewer or observer only)."
          : "A new address can only be invited as reviewer or observer: the person opens a free account to join.";
      };
      who.addEventListener("input", () => {
        add.disabled = !who.value.trim();
        updateGuestLine();
      });
      role.addEventListener("change", updateGuestLine);
      const invite = () => {
        const value = who.value.trim();
        if (!value) return;
        const body = value.includes("@") ? { email: value, role: role.value } : { username: value, role: role.value };
        act(`${base}/invitations`, json("POST", body), `Invitation sent to ${value}.`);
      };
      add.addEventListener("click", invite);
      who.addEventListener("keydown", (e) => e.key === "Enter" && invite());
      dialog.append(el("div", { class: "add" }, [who, role, add]), guestLine);
      const legend = inviteLegend(projectName, data, { free });
      dialog.append(el("p", { class: free ? "note invite-legend free-line" : "note invite-legend" }, [
        legend,
        free && billingUrl ? el("span", {}, [" ", el("a", { href: billingUrl, target: "_blank" }, ["Plan and billing"])]) : null,
      ]));
    } else {
      dialog.append(el("p", { class: "note" }, ["Managers and admins can invite people and change roles."]));
    }
    if (data.writers) {
      // Who edits the default branch directly (an older hive-api: not said).
      const main = data.writers.defaultBranch;
      dialog.append(el("p", { class: "note writers-line" }, [
        main ? `${writersSummary([main])}. ` : null,
        "Beyond the glyph: ",
        writersSummary(data.writers.domains),
        ". ",
        el("a", { href: projectSettingsURL(projectName), target: "_blank" }, [
          data.writers.canChange ? "Change in the project's settings" : "See the project's settings",
        ]),
      ]));
    }
    if (done) dialog.append(el("div", { class: "done" }, [done]));
    if (error) dialog.append(el("div", { class: "error" }, [error]));
    dialog.append(el("div", { class: "footer" }, [el("button", { class: "pill red", onclick: close }, ["Done"])]));
  };
  load().then(
    (data) => render(data),
    (error) => dialog.replaceChildren(el("h3", {}, ["Share"]), el("div", { class: "error" }, [error.message]))
  );
  return dialog;
}

// --- edits the server refuses ---------------------------------------------------------
//
// Fontra applies an edit on the page before the server answers, and does not
// handle the server's refusal yet (font-controller.js: "TODO handle error"
// after editFinal): the refused change stayed on screen until the page was
// reloaded. Hive's server refuses an edit with a ReadOnlyError whose message
// names the domain ("Kerning is kept to some people on this project. Ask a
// manager."); Fontra's remote call rejects with RemoteError("ReadOnlyError('…')").
//
// The net: editFinal returns the error instead of throwing it (what its
// callers expect: `const error = await editFinal(…)`, so they finish as
// Fontra wrote them), the page says the server's sentence, and the change is
// taken back with its own rollback, the way a collaborator's edit arrives
// (viewController.externalChange(rollbackChange): the panels, the canvas and
// the glyph sets follow). Without a rollback, or if that fails, the view
// reloads from the server (reloadData(null), Fontra's "reload everything").
// A refused editIncremental (a drag) is a rejection nobody awaits: said
// once; its editFinal, refused too, takes the whole gesture back (else the
// view reloads after a moment).

// The server's sentence in a refusal (null: not a refusal).
export function readOnlyReason(error) {
  const text = String(error?.message ?? error ?? "");
  const match = text.match(/ReadOnlyError\((['"])([\s\S]*)\1\)/);
  if (!match) return null;
  return match[2].replace(/\\(['"\\])/g, "$1");
}

// "Not saved: Kerning is kept to some people on this project. Ask a manager."
export function refusalText(reason) {
  if (/^read-only \(/.test(reason)) return "Not saved: your role cannot change this font.";
  return `Not saved: ${reason}`;
}

const REFUSAL_NOTICE_MS = 9000;

export function showRefusal(text) {
  ensureStyle();
  const existing = document.querySelector(".hive-notice.hive-refusal");
  if (existing?.dataset.text === text) {
    clearTimeout(existing.timer);
    existing.timer = setTimeout(() => existing.remove(), REFUSAL_NOTICE_MS);
    return existing;
  }
  existing?.remove();
  const notice = el("div", { class: "hive-notice error hive-refusal", role: "alert" }, [
    el("span", { class: "message" }, [text]),
    el("button", { class: "close", type: "button", title: "Close", "aria-label": "Close", onclick: () => notice.remove() }, ["×"]),
  ]);
  notice.dataset.text = text;
  notice.timer = setTimeout(() => notice.remove(), REFUSAL_NOTICE_MS);
  document.body.append(notice);
  return notice;
}

// Install the net on a view controller (editor, font overview, font info).
// Returns false when there is nothing to guard or it is already there.
// A rule processing other than the brackets' one, written into a font with
// brackets (g3-corr4, point 2): the server refuses it with a warning that
// begins "Rule processing to confirm [tags]: "; the page asks in a dialog
// of Hive's own (Fontra's Font info is not changed) and, confirmed, sends
// the same change again with the rule processing confirmed
// (hiveEditFinalConfirmed). null for any other refusal.
export const RULE_PROCESSING_CONFIRM = "Rule processing to confirm";

export function ruleProcessingQuestion(reason) {
  const match = String(reason ?? "").match(/^Rule processing to confirm \[([^\]]*)\]: ([\s\S]*)$/);
  if (!match) return null;
  const words = match[1].trim();
  return { tags: words === "none" || !words ? [] : words.split(/\s+/), text: match[2] };
}

// The dialog: the warning, "Change it" or "Keep it". Resolves true when
// the person confirms; Escape, the backdrop and "Keep it" resolve false.
export function askRuleProcessing(text) {
  ensureStyle();
  return new Promise((resolve) => {
    const backdrop = el("div", { class: "hive-backdrop", onclick: () => close(false) });
    const dialog = el("div", { class: "hive-dialog hive-rule-processing", role: "alertdialog" });
    isolateKeys(dialog);
    const onKey = (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        close(false);
      }
    };
    const close = (answer) => {
      backdrop.remove();
      dialog.remove();
      document.removeEventListener("keydown", onKey, true);
      resolve(answer);
    };
    const keep = el("button", { class: "pill plain keep", onclick: () => close(false) }, ["Keep it"]);
    dialog.append(
      el("h3", {}, ["Change the Rule processing?"]),
      el("p", { class: "question" }, [text]),
      el("div", { class: "footer" }, [keep, el("button", { class: "pill red change", onclick: () => close(true) }, ["Change it"])])
    );
    document.addEventListener("keydown", onKey, true);
    document.body.append(backdrop, dialog);
    keep.focus?.();
  });
}

export function installEditGuard(controller, { say = showRefusal, incrementalGraceMs = 2000, ask = askRuleProcessing } = {}) {
  const fontController = controller?.fontController;
  if (!fontController?.editFinal || fontController.__hiveEditGuard) return false;
  fontController.__hiveEditGuard = true;
  let reloadTimer = null;
  const reload = async () => {
    try {
      if (controller.reloadData) await controller.reloadData(null);
      else await fontController.reloadEverything?.();
    } catch (error) {
      console.error("Hive: could not reload after a refused edit", error);
    }
  };
  const takeBack = async (rollbackChange) => {
    clearTimeout(reloadTimer);
    reloadTimer = null;
    // After the caller has finished with the edit it thinks was made.
    await new Promise((resolve) => setTimeout(resolve, 0));
    if (rollbackChange && controller.externalChange) {
      try {
        await controller.externalChange(rollbackChange, false);
        return;
      } catch (error) {
        console.error("Hive: could not take a refused edit back", error);
      }
    }
    await reload();
  };
  const editFinal = fontController.editFinal.bind(fontController);
  // The warning confirmed: the same change, with the rule processing the
  // person confirmed; the page keeps it as it made it. Refused again (the
  // font changed meanwhile): said and taken back, as any refusal.
  const confirmed = async (question, finalChange, rollbackChange, rest) => {
    try {
      const result = await fontController.font.hiveEditFinalConfirmed(
        finalChange,
        rollbackChange,
        rest[0],
        rest[1] ?? false,
        question.tags
      );
      fontController.notifyChangeListeners?.(finalChange, false);
      return result;
    } catch (error) {
      const reason = readOnlyReason(error);
      say(refusalText(reason ?? String(error?.message ?? error)));
      takeBack(rollbackChange);
      return error;
    }
  };
  fontController.editFinal = async (finalChange, rollbackChange, ...rest) => {
    try {
      return await editFinal(finalChange, rollbackChange, ...rest);
    } catch (error) {
      const reason = readOnlyReason(error);
      if (reason === null) throw error;
      const question = ruleProcessingQuestion(reason);
      if (question) {
        if (await ask(question.text)) return await confirmed(question, finalChange, rollbackChange, rest);
        takeBack(rollbackChange); // kept as it was
        return error;
      }
      say(refusalText(reason));
      takeBack(rollbackChange); // once the caller is done
      return error;
    }
  };
  window.addEventListener("unhandledrejection", (event) => {
    const reason = readOnlyReason(event.reason);
    if (reason === null) return;
    event.preventDefault();
    say(refusalText(reason));
    if (!reloadTimer) reloadTimer = setTimeout(() => ((reloadTimer = null), reload()), incrementalGraceMs);
  });
  return true;
}

// The project's glyph sets (Fontra's font overview and the editor's glyph
// search) are plug-in data: for a designer to whom the project keeps them
// closed, their "+" and pencil buttons are greyed and say why. "My glyph
// sets" stays open (it lives in the browser); its "Copy to project glyph
// sets" is refused by the server, and the net above says so.
export async function closeProjectGlyphSets({ timeout = WAIT_TIMEOUT_MS } = {}) {
  const css = `
    #project-glyph-sets .ui-accordion-item-header icon-button,
    #project-glyph-sets .glyphset-button-group icon-button:not(.glyphset-error-button) {
      opacity: 0.35; cursor: not-allowed;
    }`;
  const closeIn = (accordion) => {
    if (!accordion?.shadowRoot || accordion.__hiveGlyphSetsClosed) return;
    accordion.__hiveGlyphSetsClosed = true;
    accordion.shadowRoot.append(el("style", {}, [css]));
    const item = (accordion.items || []).find((i) => i.id === "project-glyph-sets");
    if (item?.auxiliaryHeaderElement) item.auxiliaryHeaderElement.title = GLYPH_SETS_CLOSED;
    accordion.shadowRoot.addEventListener(
      "click",
      (event) => {
        const button = event.composedPath().find((n) => n.tagName === "ICON-BUTTON");
        if (!button || button.classList.contains("glyphset-error-button")) return;
        if (!event.composedPath().some((n) => n.id === "project-glyph-sets")) return;
        event.stopPropagation();
        event.preventDefault();
        showRefusal(GLYPH_SETS_CLOSED.replace(" · ask a manager:", ":") + ". Ask a manager.");
      },
      true
    );
  };
  const find = () => {
    const found = [];
    const overview = document.getElementById("panel-navigation-accordion");
    if (overview) found.push(overview);
    const search = window.editorController?.getSidebarPanel?.("glyph-search");
    const inSearch = search?.shadowRoot?.querySelector("#panel-glyph-search-accordion");
    if (inSearch) found.push(inSearch);
    return found.length ? found : null;
  };
  const accordions = await waitFor(find, timeout);
  for (const accordion of accordions || []) closeIn(accordion);
  return (accordions || []).length;
}

// --- Font info: History ------------------------------------------------------------------

// What the History section says when a panel has no change yet.
export const PANEL_WORDS = {
  "font-info-panel": "the font info",
  "axes-panel": "the axes",
  "sources-panel": "the sources",
  "opentype-feature-code-panel": "the features",
  "conditional-substitutions-panel": "the conditional substitutions",
  "cross-axis-mapping-panel": "the cross-axis mapping",
  "development-status-definitions-panel": "the development status definitions",
};

const HISTORY_POLL_MS = 3000;
const HISTORY_LIMIT = 30;

const HISTORY_STYLE = `
  :host { display: block; width: 17em; margin-top: 1.4em; font-family: fontra-ui-regular, sans-serif;
          color: var(--ui-element-foreground-color, inherit); }
  h3 { font-size: 1.15em; margin: 0 0 0.2em; }
  .scope { font-size: 0.85em; opacity: 0.6; margin-bottom: 0.6em; }
  .list { display: flex; flex-direction: column; gap: 3px; max-height: calc(100vh - 22em); overflow: auto; }
  .change { padding: 0.35em 0.5em 0.15em; border-radius: 0.35em; cursor: pointer;
            background: var(--text-input-background-color, rgba(128,128,128,0.1)); font-size: 0.9em; }
  .change:hover { background: var(--text-input-background-color-hover, rgba(128,128,128,0.2)); }
  .line { display: flex; gap: 0.4em; align-items: baseline; white-space: nowrap; }
  .who { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  .when { flex: none; opacity: 0.6; font-size: 0.92em; font-variant-numeric: tabular-nums; }
  .empty, .error { font-size: 0.88em; opacity: 0.65; }
  .error { color: var(--fontra-red-color, #d33); opacity: 1; }
  /* A narrow column: the sentences wrap. */
  .font-summary { white-space: normal; }
  .font-summary { padding-left: 0; }
  .font-summary-line { overflow: visible; margin-top: 0.15em; }
  .font-summary-line::before { content: none; }
  button.font-summary-more { padding-left: 0; }
`;

function shortDate(unixSeconds) {
  const date = new Date(unixSeconds * 1000);
  const now = new Date();
  if (date.toDateString() === now.toDateString()) {
    return date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: date.getFullYear() === now.getFullYear() ? undefined : "numeric" });
}

// The History section, under the panel list of Font info. Shows the
// changes of the open panel (the log route's "area"), newest first, for
// whoever may read the project (Font info read-only included).
export class FontInfoHistory {
  constructor(project, history, { pollMs = HISTORY_POLL_MS } = {}) {
    this.project = project;
    this.history = history; // the fonthistory.js module
    this.pollMs = pollMs;
    this.head = null;
    this.panelId = null;
    this.open = new Set(); // changes whose sentences are all shown
    this.host = el("div", { class: "hive-fontinfo-history" });
    const shadow = this.host.attachShadow({ mode: "open" });
    // Ours after the shared ones: the sentences wrap in this narrow column.
    shadow.append(el("style", {}, [history.SUMMARY_STYLES + HISTORY_STYLE]));
    this.scope = el("div", { class: "scope" });
    this.list = el("div", { class: "list" });
    shadow.append(el("h3", {}, ["History"]), this.scope, this.list);
    this.commits = [];
    // What the person may restore (/access); null: unknown or no accounts,
    // the server decides.
    this.capabilities = null;
  }

  async loadCapabilities() {
    try {
      const response = await fetch(this.url("access"), { credentials: "same-origin" });
      if (!response.ok) return;
      const { capabilities } = await response.json();
      if (Array.isArray(capabilities) && !capabilities.includes("*")) this.capabilities = capabilities;
    } catch (error) {
      // unknown: the server still says no if it must
    }
  }

  url(route, params = {}) {
    const url = new URL(`/api/hive/projects/${encodeURIComponent(this.project.name)}/${route}`, location.origin);
    url.searchParams.set("branch", this.project.branch);
    for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);
    return url;
  }

  areas() {
    return this.history.PANEL_AREAS[this.panelId] || null;
  }

  async show(panelId) {
    this.panelId = panelId;
    const areas = this.areas();
    this.host.hidden = !areas;
    if (!areas) return;
    this.scope.textContent = `Changes to ${PANEL_WORDS[panelId] || "this panel"}`;
    await this.load();
  }

  async load() {
    const areas = this.areas();
    if (!areas) return;
    const panelId = this.panelId;
    try {
      const response = await fetch(this.url("log", { area: areas.join(","), limit: HISTORY_LIMIT }), {
        credentials: "same-origin",
      });
      if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
      const data = await response.json();
      if (panelId !== this.panelId) return; // another panel meanwhile
      this.head = data.head;
      const snapshots = new Set((data.snapshots || []).map((s) => s.sha));
      this.commits = data.commits.filter((c) => !snapshots.has(c.sha));
      this.render();
    } catch (error) {
      this.list.replaceChildren(el("div", { class: "error" }, [`Could not load the history (${error.message}).`]));
    }
  }

  render() {
    const areas = this.areas();
    const rows = [];
    for (const commit of this.commits) {
      const lines = this.history.summaryLines(commit, areas);
      if (!lines.length) continue;
      const row = el(
        "div",
        {
          class: "change",
          title: `${commit.author} — ${new Date(commit.time * 1000).toLocaleString()}\n${lines.join("\n")}\n\nClick to see what it changed`,
          onclick: (event) => {
            if (!event.target.closest("button")) this.openDetail(commit);
          },
        },
        [
          el("div", { class: "line" }, [
            el("span", { class: "who" }, [commit.author || "?"]),
            el("span", { class: "when" }, [shortDate(commit.time)]),
          ]),
        ]
      );
      row.dataset.sha = commit.sha;
      row.append(
        this.history.summaryBlock(lines, {
          isOpen: this.open.has(commit.sha),
          onToggle: (isOpen) => {
            if (isOpen) this.open.add(commit.sha);
            else this.open.delete(commit.sha);
            this.render();
          },
        })
      );
      rows.push(row);
    }
    this.list.replaceChildren(
      ...(rows.length ? rows : [el("div", { class: "empty" }, [`No change to ${PANEL_WORDS[this.panelId] || "this panel"} yet.`])])
    );
  }

  openDetail(commit) {
    return this.history.openFontDiff({
      projectName: this.project.name,
      branch: this.project.branch,
      title: (commit.message || "").split("\n")[0],
      who: `${commit.author || "?"} · ${new Date(commit.time * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}`,
      modes: [{ label: "This change", to: commit.sha }],
      areas: this.areas(),
      // "Restore this panel": the panel's part as it was after this change.
      restore:
        commit.sha === this.head
          ? null
          : {
              ref: commit.sha,
              label: "this version",
              capabilities: this.capabilities,
              panelPart: this.history.PANEL_PARTS?.[this.panelId] || null,
              onRestored: () => this.load(),
            },
      onGlyph: (name) => {
        const url = new URL("/editor.html", location.origin);
        url.searchParams.set("project", this.project.identifier);
        url.searchParams.set("text", `/${name}`);
        window.open(url.toString(), "_blank");
      },
    });
  }

  async poll() {
    try {
      const response = await fetch(this.url("head"), { credentials: "same-origin" });
      if (!response.ok) return;
      const { head } = await response.json();
      if (head !== this.head) await this.load();
    } catch (error) {
      // next time
    }
  }

  start() {
    this.timer = setInterval(() => document.visibilityState === "visible" && this.poll(), this.pollMs);
  }
}

// Mount the History section in Font info (any project of this server; not
// a font kept in the browser by Try Fontra).
export async function mountFontInfoHistory(project = currentProject(), { timeout = WAIT_TIMEOUT_MS } = {}) {
  if (!project || /^(local|demo):/.test(project.name)) return null;
  const controller = await waitFor(() => window.fontInfoController?.multiPanelController && window.fontInfoController, timeout);
  const container = document.querySelector("#multi-panel-header-container");
  if (!controller || !container) return null;
  let history;
  try {
    history = await import(new URL("../plugin/fonthistory.js", import.meta.url).href);
  } catch (error) {
    return null;
  }
  const panels = controller.multiPanelController;
  const section = new FontInfoHistory(project, history);
  // Fontra's panel list fills the column's height: History goes under it.
  ensureStyle();
  document.head.append(
    el("style", {}, [
      "#multi-panel-header-container { display: flex; flex-direction: column; overflow: auto; }" +
        " #multi-panel-header-container > ui-accordion { flex: none; height: auto; }",
    ])
  );
  container.append(section.host);
  await section.loadCapabilities();
  // Fontra's panel list calls selectPanel(): follow it.
  const selectPanel = panels.selectPanel.bind(panels);
  panels.selectPanel = (...args) => {
    const result = selectPanel(...args);
    if (panels.selectedPanelIdentifier !== section.panelId) section.show(panels.selectedPanelIdentifier);
    return result;
  };
  await section.show(panels.selectedPanelIdentifier);
  section.start();
  window.hiveFontInfoHistory = section;
  return section;
}

// The net, on any view with a font (whether or not the server has accounts).
export async function guardEdits({ timeout = WAIT_TIMEOUT_MS } = {}) {
  const controller = await waitFor(() => (viewController()?.fontController?.editFinal ? viewController() : null), timeout);
  return controller ? installEditGuard(controller) : false;
}

// The File menu Fontra shows when a view has no getFileMenuItems (copied from
// fontra-menus.js, which a page script cannot import): "Export as" when the
// project manager offers formats, else disabled New / Open.
export function defaultFileMenuItems(controller) {
  const formats = controller.fontController?.backendInfo?.projectManagerFeatures?.["export-as"] || [];
  if (formats.length) {
    return [
      {
        title: "Export as",
        getItems: () => formats.map((format) => ({ actionIdentifier: `action.export-as.${format}` })),
      },
    ];
  }
  return [
    { title: "New", enabled: () => false, callback: () => {} },
    { title: "Open", enabled: () => false, callback: () => {} },
  ];
}

// --- keyboard shortcut sets ------------------------------------------------------

// The sets one may choose in the profile (hive-api: shortcutSet in /api/me).
export const SHORTCUT_SET_NAMES = { fontra: "Fontra (default)", glyphs: "Glyphs", robofont: "RoboFont" };
const SHORTCUT_SETS_SCRIPT = "../shortcuts/shortcut-sets.js"; // next to this module

async function shortcutSets() {
  if (!window.HiveShortcutSets) await import(SHORTCUT_SETS_SCRIPT); // a classic script: sets the global
  return window.HiveShortcutSets;
}

// The account's set, in this browser: nothing when it is the one applied
// here already (the person's own changes in Fontra's settings stay); else
// written to localStorage and announced to the page, which reads the keys
// again (shortcut-sets.js). Never throws: the shortcuts are not worth a
// broken page.
export async function applyShortcutSet(set) {
  if (!(set in SHORTCUT_SET_NAMES)) return null;
  try {
    return await (await shortcutSets()).sync(set);
  } catch (error) {
    console.warn("Hive: the shortcut set could not be applied", error);
    return null;
  }
}

// At the top of Fontra's Shortcuts settings (#shortcuts-panel, which Fontra
// fills again when it shows it): the set chosen, and where to change it.
export function shortcutSetLine(set) {
  return el("div", { class: "hive-shortcut-set-line", style: "display:flex;gap:0.4em;align-items:baseline;flex-wrap:wrap" }, [
    el("span", {}, ["Shortcut set: "]),
    el("b", {}, [SHORTCUT_SET_NAMES[set] || SHORTCUT_SET_NAMES.fontra]),
    el("span", { style: "opacity:0.7" }, ["·"]),
    el("a", { href: "/#profile", target: "_blank", rel: "noopener" }, ["change it in your Hive profile"]),
  ]);
}

export async function mountShortcutSetLine(set, { timeout = WAIT_TIMEOUT_MS } = {}) {
  const panel = await waitFor(() => document.getElementById("shortcuts-panel"), timeout);
  if (!panel) return null;
  const place = () => {
    if (panel.querySelector(".hive-shortcut-set-line") || !panel.firstChild) return;
    panel.prepend(shortcutSetLine(set));
  };
  place();
  new MutationObserver(place).observe(panel, { childList: true });
  return panel;
}

// Try Fontra, a font kept in the browser (try-banner.js starts it): the
// branch pill only, served by Hive's routes in the browser.
export async function startTry() {
  const project = currentProject();
  if (!project) return null;
  const me = { username: "you", name: "You" };
  const hive = new HiveViews({ me, project, access: null, view: currentView(), source: "try" });
  await hive.mount();
  window.hiveViews = hive;
  return hive;
}

export async function start() {
  let me;
  try {
    me = await api("/api/hive/me");
  } catch (error) {
    // hive-api: the 15-minute cookie may have lapsed (a sleeping laptop).
    if (error.status !== 401 || !(await refreshSession())) return null;
    try {
      me = await api("/api/hive/me");
    } catch (error2) {
      return null;
    }
  }
  if (!me.accounts || !me.user) return null; // no accounts: nothing to show
  if (me.source === "hive-api") {
    try {
      const full = (await api("/api/me")).user; // email and photo, from hive-api
      Object.assign(me.user, {
        name: full.name,
        email: full.email,
        avatar: full.avatar,
        accountType: full.accountType, // deprecated: "guest" for guest and free
        level: full.level, // "free", "solo" or "studio"; before opening, "guest" or "solo"
        trial: full.trial, // {endsAt, daysLeft} during the free period
        billingUrl: full.billingUrl, // the plan page, when there is one
        freeProject: full.freeProject, // Free: the project kept editable ("owner/name")
        shortcutSet: full.shortcutSet, // "fontra", "glyphs" or "robofont"
      });
      // Keyboard shortcuts: the account's set, if this browser has another.
      applyShortcutSet(full.shortcutSet);
      if (currentView() === "applicationsettings") mountShortcutSetLine(full.shortcutSet);
    } catch (error) {
      // keep what the token says
    }
  }
  const project = currentProject();
  let access = null;
  if (project) {
    try {
      // The branch's option GlyphsApp-compatible comes with it (lot g3-s5).
      const branch = project.identifier.includes("@") ? `?branch=${encodeURIComponent(project.branch)}` : "";
      access = await api(`/api/hive/projects/${encodeURIComponent(project.name)}/access${branch}`);
    } catch (error) {
      access = null;
    }
  }
  const hive = new HiveViews({ me: me.user, project, access, view: currentView(), source: me.source });
  await hive.mount();
  window.hiveViews = hive;
  return hive;
}

// --- a page loaded during a deployment (audit G3-9) ------------------------------
//
// The editor imports the Hive plug-in (init.js) and its modules at the
// address of one version: a page loaded while the server changed version
// asks for a module that is no longer there (404), and Fontra catches the
// failure (initPlugins: "Module didn't load" in the console) and opens the
// editor without Hive's history, comments and GlyphsApp panel. init.js
// marks the page (window.hivePluginLoaded); this page script, loaded apart,
// waits for the editor, then for the mark, and says to reload.
export const RELOAD_TEXT = "Hive was updated: reload the page";
const PLUGIN_GRACE_MS = 8000;

export function showReload(text = RELOAD_TEXT) {
  ensureStyle();
  if (document.querySelector(".hive-notice.hive-reload")) return null;
  const notice = el("div", { class: "hive-notice error hive-reload", role: "alert" }, [
    el("span", { class: "message" }, [text]),
    el("button", { class: "reload", type: "button", onclick: () => location.reload() }, ["Reload"]),
  ]);
  document.body.append(notice);
  return notice;
}

export async function watchPluginLoaded({ timeout = WAIT_TIMEOUT_MS, graceMs = PLUGIN_GRACE_MS } = {}) {
  const editor = await waitFor(() => window.editorController, timeout);
  if (!editor) return null;
  const loaded = await waitFor(() => window.hivePluginLoaded, graceMs);
  if (loaded) return false;
  showReload();
  return true;
}

if (!window.__hiveViewsNoAutoStart) {
  start();
  if (currentProject()) {
    guardEdits();
    if (currentView() === "fontinfo") mountFontInfoHistory();
    if (currentView() === "editor" && !/^(local|demo):/.test(currentProject().name)) watchPluginLoaded();
  }
}
