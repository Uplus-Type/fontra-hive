// Fontra Hive editor plug-in: comments on glyphs ("post-its").
//
// A comment is a numbered topic (#12) pinned to a point of one source of a
// glyph, with a thread of replies, open or resolved. They are kept by the
// Hive server in the project's git repository, outside the font's history
// (refs/hive/comments), and read and written through
// /api/hive/projects/<project>/comments.
//
// What this module adds to the editor, with its public objects only:
//   - a "Comment" edit tool: click in the glyph being edited to pin a new
//     comment there, on the source being edited;
//   - a visualization layer ("Hive: comments", in the View menu) that draws
//     a numbered pin at each comment of the glyphs on the canvas: solid on
//     the source it was written on, pale on the glyph's other sources;
//   - the post-it itself, an HTML card over the canvas that follows zoom and
//     scrolling: the thread, a reply box, Resolve / Reopen, edit and delete.
//     A click on a pin opens it, whatever the tool; dragging a pin moves it;
//   - a "Comments" sidebar panel: the selected glyph's topics (all the
//     project's when no glyph is selected); a click shows one on the canvas.
//
// A font topic (font info, naming, a decision…) is a topic without a glyph:
// same numbers, same thread, no pin and no sketch. Its card has no place on
// the canvas, so it stays docked at the top right, and "New topic" in the
// panel opens one. The project's comments page shows the same card, without
// an editor (mountTopics).
//
// In a message, "@ana" and "#16" stay plain text: they are read at display
// time (messageParts), so the JSON stays simple. Typing @ or # proposes the
// project's members and topics, and a topic shows the others that mention it.
//
// Who may do what is decided by the server; the "can" part of its answer
// only hides what would be refused.
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.

import { nameSidebarTab } from "./sidebar-titles.js";

const POLL_INTERVAL_MS = 3000;
const LAYER_ID = "hive.comments";
const TOGGLE_ACTION = "actions.hive.toggle-comments";

// The post-it's host, hidden: while Fontra's preview is on (its own rule,
// .cleanable-overlay.overlay-layer-hidden, repeated here for pages without
// editor.css) and while the comments layer is off.
function addDocumentStyle() {
  if (document.getElementById("hive-comments-document-style")) return;
  const style = document.createElement("style");
  style.id = "hive-comments-document-style";
  style.textContent =
    ".hive-comments-overlay.overlay-layer-hidden, .hive-comments-overlay.layer-off " +
    "{ display: none !important; }";
  document.head.append(style);
}

function readActionInfo(storage, key) {
  try {
    const value = JSON.parse(storage.getItem(key));
    return value && typeof value === "object" && !Array.isArray(value) ? value : null;
  } catch (error) {
    return null;
  }
}

// A shortcut as Fontra keeps it ({baseKey, commandKey, metaKey, ctrlKey,
// altKey, shiftKey}) against a key press: the key as Fontra names it (a
// letter or digit by its key, lower case; otherwise the code), outside a
// text field unless with ⌘ or Ctrl.
export function matchesShortCut(shortCut, event, mac = /Mac/.test(navigator.platform)) {
  if (!shortCut || typeof shortCut !== "object") return false;
  const keys = new Set([event.code]);
  if (event.key && [...event.key].length === 1) {
    keys.add(event.key === " " ? "Space" : event.key.toLowerCase());
  }
  if (/^Key[A-Z]$/.test(event.code)) keys.add(event.code.slice(3).toLowerCase());
  if (/^Digit[0-9]$/.test(event.code)) keys.add(event.code.slice(5));
  if (!keys.has(shortCut.baseKey)) return false;
  const want = {
    metaKey: !!shortCut.metaKey || (mac && !!shortCut.commandKey),
    ctrlKey: !!shortCut.ctrlKey || (!mac && !!shortCut.commandKey),
    altKey: !!shortCut.altKey,
    shiftKey: !!shortCut.shiftKey,
  };
  for (const modifier of Object.keys(want)) {
    if (!!event[modifier] !== want[modifier]) return false;
  }
  const active = document.activeElement;
  const typing =
    active?.isContentEditable ||
    ["INPUT", "TEXTAREA"].includes(active?.tagName) ||
    (active?.shadowRoot && ["INPUT", "TEXTAREA"].includes(active.shadowRoot.activeElement?.tagName));
  if (typing && !want.metaKey && !want.ctrlKey) return false;
  return true;
}
const TOOL_ID = "hive-comment-tool";
const PIN_RADIUS = 10; // screen pixels
const PIN_LIFT = 16; // the pin's circle sits this far above the point it marks
const DRAG_THRESHOLD = 3;
const PALE_ALPHA = 0.35;
const TOAST_MS = 3500;
const SKETCH_WIDTH = 2.5; // screen pixels
const SKETCH_ALPHA_PALE = 0.3; // sketches of closed post-its, on their own source
const SKETCH_MIN_STEP = 1.5; // screen pixels between two recorded points
const SKETCH_TOLERANCE = 0.75; // screen pixels: simplification of a stroke
const FONT_TOPIC_LABELS = ["font info", "naming", "production"]; // suggestions
const MAX_SUGGESTIONS = 8;
const TABS_MARGIN = 56; // screen pixels: Fontra's sidebar tabs are over the canvas
const MESSAGE_TOKENS =
  /(https?:\/\/[^\s<>"]+)|(?<![\p{L}\p{N}_@.])@([\p{L}\p{N}_][\p{L}\p{N}_.-]*)|(?<![\p{L}\p{N}_#&/])#([1-9]\d*)(?![\p{L}\p{N}_])/gu;
const SUGGESTION_TOKEN = /(?:^|[\s(])([@#])([\p{L}\p{N}_.-]*)$/u;

const COLORS = {
  light: { open: "#e9b02a", resolved: "#8a8a8a", text: "#1c1c1c", ring: "#1c1c1c", pen: "#e5484d" },
  dark: { open: "#e6be5a", resolved: "#9a9a9a", text: "#1c1c1c", ring: "#ffffff", pen: "#ff6b6b" },
};

const CARD_STYLES = `
  :host {
    --hive-accent: #e9b02a;
    --card-bg: #fffdf5;
    --card-fg: #1c1c1c;
    --card-muted: rgba(0, 0, 0, 0.55);
    --card-line: rgba(0, 0, 0, 0.12);
    --input-bg: #ffffff;
    position: absolute;
    inset: 0;
    pointer-events: none;
    overflow: hidden;
    z-index: 5;
    font-family: fontra-ui-regular, -apple-system, sans-serif;
    font-size: 13px;
  }
  @media (prefers-color-scheme: dark) {
    :host {
      --hive-accent: #e6be5a;
      --card-bg: #2b2a26;
      --card-fg: #eeeeee;
      --card-muted: rgba(255, 255, 255, 0.55);
      --card-line: rgba(255, 255, 255, 0.14);
      --input-bg: #1f1f1f;
    }
  }
  :host-context(.light-theme) {
    --hive-accent: #e9b02a;
    --card-bg: #fffdf5;
    --card-fg: #1c1c1c;
    --card-muted: rgba(0, 0, 0, 0.55);
    --card-line: rgba(0, 0, 0, 0.12);
    --input-bg: #ffffff;
  }
  :host-context(.dark-theme) {
    --hive-accent: #e6be5a;
    --card-bg: #2b2a26;
    --card-fg: #eeeeee;
    --card-muted: rgba(255, 255, 255, 0.55);
    --card-line: rgba(255, 255, 255, 0.14);
    --input-bg: #1f1f1f;
  }
  .card {
    position: absolute;
    width: 280px;
    max-height: 60vh;
    display: flex;
    flex-direction: column;
    pointer-events: auto;
    background: var(--card-bg);
    color: var(--card-fg);
    border-radius: 8px;
    border-top: 4px solid var(--hive-accent);
    box-shadow: 0 4px 18px rgba(0, 0, 0, 0.28);
  }
  .card.resolved {
    border-top-color: #8a8a8a;
  }
  .card.docked {
    /* Held by its edges, not by a computed position: it stays in view when
       the window changes size. --dock-* : where a page wants it. */
    top: var(--dock-top, 16px);
    bottom: var(--dock-bottom, auto);
    right: var(--dock-right, 56px); /* in the editor: clear of the sidebar tabs */
    width: 360px;
    max-width: calc(100% - 16px - var(--dock-right, 56px));
    max-height: calc(100% - 32px);
  }
  .card-header .where .svg-icon {
    width: 14px;
    height: 14px;
    margin-right: 3px;
  }
  .card-header {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 7px 8px 6px 10px;
    border-bottom: 1px solid var(--card-line);
  }
  .card-header .number {
    font-weight: bold;
  }
  .card-header .where {
    color: var(--card-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
    flex: 1;
  }
  .card-header .state {
    font-size: 11px;
    padding: 1px 6px;
    border-radius: 8px;
    background: var(--card-line);
  }
  button {
    font: inherit;
    color: inherit;
    cursor: pointer;
    border: 1px solid var(--card-line);
    background: transparent;
    border-radius: 5px;
    padding: 2px 8px;
  }
  button:hover {
    background: var(--card-line);
  }
  button.primary {
    background: #f3c744; /* a light honey: Hive's #e9b02a, brighter */
    border-color: #f3c744;
    color: #1c1c1c;
  }
  button.primary:hover:not(:disabled) {
    background: #f6d266;
    border-color: #f6d266;
  }
  button:disabled {
    opacity: 0.45;
    cursor: default;
  }
  button.icon {
    border: none;
    padding: 0 5px;
    font-size: 15px;
    line-height: 1;
  }
  .pen-row {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 12px;
  }
  .pen {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    font-size: 12px;
    padding: 1px 7px;
  }
  .pen.on {
    background: #e5484d;
    border-color: #e5484d;
    color: #fff;
  }
  .pen .svg-icon, .sketch-mark .svg-icon {
    width: 13px;
    height: 13px;
  }
  .sketch-mark {
    color: #e5484d;
    display: inline-flex;
  }
  .pen-count {
    color: var(--card-muted);
  }
  .edited {
    font-size: 11px;
  }
  .earlier {
    margin-top: 4px;
    padding: 4px 8px;
    border-left: 2px solid var(--card-line);
    color: var(--card-muted);
    font-size: 12px;
  }
  .earlier-version + .earlier-version {
    margin-top: 4px;
  }
  .earlier .text {
    text-decoration: line-through;
    text-decoration-color: rgba(128, 128, 128, 0.5);
  }
  .title-row {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 10px 2px;
    font-weight: bold;
    font-size: 14px;
  }
  .title-row.empty {
    font-weight: normal;
    font-size: 12px;
    padding-top: 4px;
  }
  .title-row .title {
    flex: 1;
    overflow-wrap: anywhere;
  }
  .title-row .hint {
    font-weight: normal;
    font-size: 11px;
    color: var(--card-muted);
  }
  .title-row input {
    flex: 1;
    min-width: 0;
    font: inherit;
    color: inherit;
    background: var(--input-bg);
    border: 1px solid var(--card-line);
    border-radius: 4px;
    padding: 2px 5px;
  }
  .title-row.new-title {
    padding-bottom: 0;
    font-weight: normal;
    font-size: 13px;
  }
  .title-row .svg-icon, .add-title .svg-icon {
    width: 13px;
    height: 13px;
  }
  .add-title {
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .organize, .version {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 5px 8px;
    padding: 5px 10px;
    border-bottom: 1px solid var(--card-line);
    font-size: 12px;
  }
  .version {
    border-bottom: none;
    padding-bottom: 0;
  }
  .version .link {
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .version .svg-icon {
    width: 13px;
    height: 13px;
  }
  .organize select, .organize input {
    font: inherit;
    color: inherit;
    background: var(--input-bg);
    border: 1px solid var(--card-line);
    border-radius: 4px;
    padding: 1px 4px;
  }
  .organize input {
    width: 7em;
  }
  .labels {
    display: contents;
  }
  .label-chip {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    padding: 0 7px;
    border-radius: 9px;
    background: rgba(233, 176, 42, 0.22);
    line-height: 18px;
  }
  .chip-remove {
    border: none;
    padding: 0 0 0 2px;
    background: none;
    line-height: 1;
  }
  .svg-icon {
    display: inline-flex;
    width: 16px;
    height: 16px;
    vertical-align: middle;
  }
  .svg-icon svg {
    width: 100%;
    height: 100%;
  }
  .link {
    border: none;
    padding: 0;
    color: var(--card-muted);
    font-size: 11px;
    background: none;
  }
  .link:hover {
    background: none;
    text-decoration: underline;
  }
  .messages {
    overflow-y: auto;
    padding: 4px 10px;
  }
  .message {
    padding: 6px 0;
  }
  .message + .message {
    border-top: 1px solid var(--card-line);
  }
  .message .meta {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-bottom: 2px;
  }
  .avatar {
    width: 18px;
    height: 18px;
    border-radius: 50%;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 10px;
    font-weight: bold;
    color: #fff;
    flex: none;
  }
  .message .who {
    font-weight: bold;
  }
  .message .when {
    color: var(--card-muted);
    font-size: 11px;
  }
  .message .actions {
    margin-left: auto;
    display: flex;
    gap: 8px;
  }
  .message .text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    line-height: 1.35;
  }
  .mention {
    padding: 0 2px;
    border-radius: 3px;
    background: rgba(233, 176, 42, 0.28);
  }
  .text a {
    color: inherit;
  }
  .issue-link {
    display: inline-block;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    vertical-align: bottom;
    padding: 0 6px;
    border: none;
    border-radius: 9px;
    background: rgba(233, 176, 42, 0.22);
  }
  .issue-link.resolved {
    background: var(--card-line);
    color: var(--card-muted);
  }
  .references {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px 6px;
    padding: 6px 10px;
    border-bottom: 1px solid var(--card-line);
    font-size: 12px;
  }
  .compose {
    position: relative;
  }
  .suggestions {
    position: absolute;
    left: 10px;
    right: 10px;
    bottom: calc(100% - 4px);
    z-index: 1;
    max-height: 220px;
    overflow-y: auto;
    padding: 3px;
    background: var(--card-bg);
    border: 1px solid var(--card-line);
    border-radius: 6px;
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.25);
  }
  .suggestions.below {
    bottom: auto;
    top: 70px;
  }
  .suggestion {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 3px 5px;
    border-radius: 4px;
    cursor: pointer;
    white-space: nowrap;
    overflow: hidden;
  }
  .suggestion.chosen {
    background: rgba(233, 176, 42, 0.25);
  }
  .suggestion .detail {
    color: var(--card-muted);
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .compose {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 8px 10px 10px;
    border-top: 1px solid var(--card-line);
  }
  .compose.first {
    border-top: none;
  }
  textarea {
    font: inherit;
    color: inherit;
    background: var(--input-bg);
    border: 1px solid var(--card-line);
    border-radius: 5px;
    padding: 5px 6px;
    resize: vertical;
    min-height: 2.6em;
    max-height: 12em;
  }
  textarea:focus {
    outline: 2px solid var(--hive-accent);
    outline-offset: -1px;
  }
  .compose .row {
    display: flex;
    gap: 6px;
    align-items: center;
  }
  .compose .row .hint {
    color: var(--card-muted);
    font-size: 11px;
    margin-right: auto;
  }
  .error {
    color: #d13a3a;
    font-size: 12px;
    padding: 0 10px 6px;
  }
  .toast {
    position: absolute;
    left: 50%;
    bottom: 24px;
    transform: translateX(-50%);
    max-width: 70%;
    padding: 8px 14px;
    border-radius: 8px;
    background: rgba(30, 30, 30, 0.9);
    color: #fff;
    pointer-events: none;
  }
  .toast.with-action {
    display: flex;
    align-items: center;
    gap: 10px;
    pointer-events: auto;
  }
  .toast-action {
    border: none;
    background: #f3c744;
    color: #1c1c1c;
    white-space: nowrap;
  }
  .toast-action:hover {
    background: #f6d266;
  }
`;

const PANEL_STYLES = `
  :host {
    --hive-accent: #e9b02a;
    display: block;
    height: 100%;
    font-family: fontra-ui-regular, sans-serif;
    color: var(--ui-element-foreground-color, inherit);
  }
  @media (prefers-color-scheme: dark) {
    :host { --hive-accent: #e6be5a; }
  }
  :host-context(.light-theme) { --hive-accent: #e9b02a; }
  :host-context(.dark-theme) { --hive-accent: #e6be5a; }
  .panel {
    display: flex;
    flex-direction: column;
    height: 100%;
    gap: 0.5em;
    padding: 0.8em 0.8em 0.6em;
    box-sizing: border-box;
  }
  .header {
    display: flex;
    align-items: baseline;
    gap: 0.5em;
  }
  .header .title {
    font-weight: bold;
  }
  .header .subtitle {
    opacity: 0.7;
    font-size: 0.9em;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
  }
  .header label {
    margin-left: auto;
    font-size: 0.85em;
    white-space: nowrap;
    opacity: 0.8;
  }
  .header .layer-toggle {
    align-self: center;
    display: inline-flex;
    padding: 0.1em;
    border: none;
    background: none;
    color: inherit;
    cursor: pointer;
    opacity: 0.8;
  }
  .header .layer-toggle.off {
    opacity: 0.45;
  }
  .header .layer-toggle .svg-icon,
  .header .layer-toggle svg {
    width: 1.15em;
    height: 1.15em;
    display: block;
  }
  .hint {
    font-size: 0.85em;
    opacity: 0.6;
  }
  .panel-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4em;
  }
  .panel-actions button, .panel-actions a {
    font: inherit;
    font-size: 0.9em;
    padding: 0.15em 0.6em;
    cursor: pointer;
    border: 1px solid rgba(128, 128, 128, 0.5);
    border-radius: 0.3em;
    background: transparent;
    color: inherit;
    text-decoration: none;
  }
  .panel-actions button:hover, .panel-actions a:hover {
    background: rgba(128, 128, 128, 0.18);
  }
  .panel-actions [hidden] {
    display: none;
  }
  .svg-icon {
    display: inline-flex;
    width: 1em;
    height: 1em;
    margin-right: 0.25em;
    vertical-align: -0.12em;
  }
  .svg-icon svg {
    width: 100%;
    height: 100%;
  }
  .list {
    flex: 1;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 0.35em;
  }
  .group-title {
    font-size: 0.8em;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    opacity: 0.55;
    margin-top: 0.5em;
  }
  .issue {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 0.1em 0.5em;
    padding: 0.4em 0.5em;
    border-radius: 0.4em;
    cursor: pointer;
    background: rgba(128, 128, 128, 0.08);
  }
  .issue:hover {
    background: rgba(128, 128, 128, 0.18);
  }
  .issue.current {
    outline: 1.5px solid var(--hive-accent);
  }
  .issue .mentioned {
    grid-column: 2;
    opacity: 0.85;
    font-weight: bold;
  }
  .issue .mentioned::first-letter {
    text-transform: uppercase;
  }
  .issue .badge {
    grid-row: span 2;
    align-self: start;
    min-width: 1.7em;
    height: 1.7em;
    border-radius: 0.85em;
    padding: 0 0.3em;
    box-sizing: border-box;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 0.8em;
    font-weight: bold;
    background: var(--hive-accent);
    color: #1c1c1c;
  }
  .issue.resolved .badge {
    background: #8a8a8a;
    color: #fff;
  }
  .issue .text {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  details summary {
    cursor: pointer;
  }
  details.topics[open] {
    display: flex;
    flex-direction: column;
    gap: 0.35em;
  }
  .deleted-issue {
    cursor: default;
    opacity: 0.8;
  }
  .deleted-issue .badge {
    background: #8a8a8a;
    color: #fff;
  }
  .restore-deleted {
    font: inherit;
    font-size: 0.95em;
    padding: 0 0.5em;
    cursor: pointer;
  }
  .issue .meta {
    font-size: 0.8em;
    opacity: 0.6;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
`;

// --- small helpers ------------------------------------------------------------

function el(tag, attrs = {}, children = []) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) element.addEventListener(key.slice(2), value);
    else if (key === "class") element.className = value;
    else if (key === "dataset") Object.assign(element.dataset, value);
    else if (key in element && typeof value !== "string") element[key] = value;
    else element.setAttribute(key, value === true ? "" : value);
  }
  for (const child of [children].flat()) {
    if (child === null || child === undefined || child === false) continue;
    element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return element;
}

// "project@branch", or "project" alone for the project's default branch
// (branch undefined: the server knows which one it is).
function parseProjectIdentifier(identifier) {
  const at = identifier.indexOf("@");
  return at === -1
    ? { name: identifier, branch: undefined }
    : { name: identifier.slice(0, at), branch: identifier.slice(at + 1) };
}

export function avatarColor(username) {
  let hash = 0;
  for (const c of username || "?") hash = (hash * 31 + c.codePointAt(0)) >>> 0;
  return `hsl(${hash % 360}, 45%, 45%)`;
}

function initials(person) {
  const name = (person?.name || person?.username || "?").trim();
  const parts = name.split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] || "?") + (parts.length > 1 ? parts.at(-1)[0] : "")).toUpperCase();
}

export function relativeTime(iso, now = Date.now()) {
  const then = Date.parse(iso);
  if (!Number.isFinite(then)) return "";
  const seconds = Math.max(0, Math.round((now - then) / 1000));
  if (seconds < 45) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return `${days} d ago`;
  const date = new Date(then);
  const sameYear = date.getFullYear() === new Date(now).getFullYear();
  return date.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    ...(sameYear ? {} : { year: "numeric" }),
  });
}

function drawArguments(args) {
  // Fontra calls draw({context, positionedGlyph, parameters, model, controller})
  // since fontra/fontra#2785, and draw(context, positionedGlyph, parameters,
  // model, controller) before.
  if (args.length === 1 && args[0] && "context" in args[0]) return args[0];
  const [context, positionedGlyph, parameters, model, controller] = args;
  return { context, positionedGlyph, parameters, model, controller };
}

// Icons from Tabler Icons (outline, MIT; see TABLER-ICONS-LICENSE.txt), the
// icon set Fontra uses for its own panels: "trash", "link", "pencil", "eye",
// "typography".
const ICON_PATHS = {
  trash: [
    "M4 7l16 0",
    "M10 11l0 6",
    "M14 11l0 6",
    "M5 7l1 12a2 2 0 0 0 2 2h8a2 2 0 0 0 2 -2l1 -12",
    "M9 7v-3a1 1 0 0 1 1 -1h4a1 1 0 0 1 1 1v3",
  ],
  link: [
    "M9 15l6 -6",
    "M11 6l.463 -.536a5 5 0 0 1 7.071 7.072l-.534 .464",
    "M13 18l-.397 .534a5.068 5.068 0 0 1 -7.127 0a4.972 4.972 0 0 1 0 -7.071l.524 -.463",
  ],
  pencil: ["M4 20h4l10.5 -10.5a2.828 2.828 0 1 0 -4 -4l-10.5 10.5v4", "M13.5 6.5l4 4"],
  // Tabler's eye-off (MIT, see TABLER-ICONS-LICENSE.txt): not in Fontra's set.
  "eye-off": [
    "M10.585 10.587a2 2 0 0 0 2.829 2.828",
    "M16.681 16.673a8.717 8.717 0 0 1 -4.681 1.327c-3.6 0 -6.6 -2 -9 -6c1.272 -2.12 2.712 -3.678 4.32 -4.674m2.86 -1.146a9.055 9.055 0 0 1 1.82 -.18c3.6 0 6.6 2 9 6c-.666 1.11 -1.379 2.067 -2.138 2.87",
    "M3 3l18 18",
  ],
  eye: [
    "M10 12a2 2 0 1 0 4 0a2 2 0 0 0 -4 0",
    "M21 12c-2.4 4 -5.4 6 -9 6c-3.6 0 -6.6 -2 -9 -6c2.4 -4 5.4 -6 9 -6c3.6 0 6.6 2 9 6",
  ],
  typography: ["M4 20l3 0", "M14 20l7 0", "M6.9 15l6.9 0", "M10.2 6.3l5.8 13.7", "M5 20l6 -16l2 0l7 16"],
};

export function icon(name) {
  const span = document.createElement("span");
  span.className = `svg-icon icon-${name}`;
  span.innerHTML =
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" ' +
    'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
    'stroke-linejoin="round">' +
    ICON_PATHS[name].map((d) => `<path d="${d}" />`).join("") +
    "</svg>";
  return span;
}

// The project's comments page, on Hive's home page: only "owner/name"
// projects have one (there are no accounts behind the others).
export function commentsPageLink(projectName, origin = window.location.origin) {
  if (!projectName.includes("/")) return null;
  const path = projectName.split("/").map(encodeURIComponent).join("/");
  return new URL(`/#project/${path}/comments`, origin).toString();
}

// A topic about the font rather than a glyph.
export function isFontTopic(issue) {
  return issue?.glyph === null || issue?.glyph === undefined;
}

// The editor's address for a topic: the glyph alone on the canvas, being
// edited; the Hive page script keeps "hive-issue" for the plug-in, which then
// goes to the source and opens the post-it. (Fontra reads the other
// parameters itself, its older URL format: JSON values.)
// A font topic needs no editor: its address is the project's comments page.
// Without accounts there is no such page ("owner/name" projects only), and
// the editor opens it too: there, "hive-issue" opens the docked card.
export function issueLink(projectName, issue, origin = window.location.origin) {
  const font = isFontTopic(issue);
  const page = commentsPageLink(projectName, origin);
  if (font && page) return `${page}/${issue.number}`;
  const url = new URL("/editor.html", origin);
  url.searchParams.set("project", projectName);
  if (!font) {
    url.searchParams.set("text", JSON.stringify(`/${issue.glyph}`));
    url.searchParams.set(
      "selectedGlyph",
      JSON.stringify({ lineIndex: 0, glyphIndex: 0, isEditing: true })
    );
  }
  url.searchParams.set("hive-issue", String(issue.number));
  return url.toString();
}

// The tab a page outside the editor opens a project's glyphs in: one per
// project, reused at each click, so that the page stays open and no second
// editor (and connection) opens on the same font. Loading a link there goes
// to its glyph and topic like any other load (register.js, takePendingIssue).
export const EDITOR_TAB_PREFIX = "hive-editor-";
export const COMMENTS_TAB_PREFIX = "hive-comments-";
export function editorTabName(projectName) {
  return EDITOR_TAB_PREFIX + parseProjectIdentifier(projectName).name;
}

const PENDING_ISSUE_KEY = "hive.openIssue";

// The earlier texts of a message, newest first, from a topic's history
// (newest change first): each text it had before its current one, with the
// time it was replaced.
export function earlierVersions(history, id) {
  const texts = [];
  for (const change of history) {
    const message = change.issue?.messages?.find((m) => m.id === id);
    if (!message) continue;
    const last = texts.at(-1);
    if (!last || last.text !== message.text) {
      texts.push({ text: message.text, time: change.time });
    } else {
      last.time = change.time; // the oldest change that still had this text
    }
  }
  // texts[0] is the current text; each earlier one was replaced when the
  // next newer one appeared.
  return texts.slice(1).map((entry, i) => ({ text: entry.text, time: texts[i].time }));
}

// Ramer–Douglas–Peucker: the points of a freehand stroke that matter,
// within ``tolerance`` (same units as the points).
export function simplifyStroke(points, tolerance) {
  if (points.length <= 2) return points.slice();
  const keep = new Array(points.length).fill(false);
  keep[0] = keep[points.length - 1] = true;
  const stack = [[0, points.length - 1]];
  while (stack.length) {
    const [first, last] = stack.pop();
    const [ax, ay] = points[first];
    const [bx, by] = points[last];
    const dx = bx - ax;
    const dy = by - ay;
    const length = Math.hypot(dx, dy);
    let farthest = -1;
    let distance = tolerance;
    for (let i = first + 1; i < last; i++) {
      const [px, py] = points[i];
      const d = length
        ? Math.abs(dy * px - dx * py + bx * ay - by * ax) / length
        : Math.hypot(px - ax, py - ay);
      if (d > distance) {
        distance = d;
        farthest = i;
      }
    }
    if (farthest !== -1) {
      keep[farthest] = true;
      stack.push([first, farthest], [farthest, last]);
    }
  }
  return points.filter((_, i) => keep[i]);
}

// A topic's title: the one given, else its first message.
export function issueTitle(issue) {
  return issue.title || issue.messages?.[0]?.text || "";
}

function stopKeys(element) {
  // Keys typed in the card must not reach the editor's shortcuts.
  for (const type of ["keydown", "keyup", "keypress"]) {
    element.addEventListener(type, (event) => event.stopPropagation());
  }
}

// The topic a link of this project points to (what "Copy link" gives), or
// null: such a link reads as the topic's number.
export function issueNumberInLink(href, projectName, origin = window.location.origin) {
  let url;
  try {
    url = new URL(href);
  } catch (error) {
    return null;
  }
  if (url.origin !== origin) return null;
  const inEditor = url.searchParams.get("hive-issue");
  if (inEditor) {
    const project = parseProjectIdentifier(url.searchParams.get("project") || "").name;
    return project === projectName && /^[1-9]\d*$/.test(inEditor) ? Number(inEditor) : null;
  }
  const onPage = url.hash.match(/^#project\/(.+)\/comments\/([1-9]\d*)$/);
  if (!onPage) return null;
  try {
    return decodeURI(onPage[1]) === projectName ? Number(onPage[2]) : null;
  } catch (error) {
    return null; // anyone may write anything in a message
  }
}

// An address in a sentence: without the punctuation around it, but keeping
// the ")" of ".../Garamond_(typeface)".
function trimAddress(url) {
  for (;;) {
    const trimmed = url.replace(/[.,;:!?]+$/, "");
    const unbalanced = trimmed.split(")").length > trimmed.split("(").length;
    url = trimmed.endsWith(")") && unbalanced ? trimmed.slice(0, -1) : trimmed;
    if (url === trimmed) return url;
  }
}

// A message as text and things to show differently: strings, and
// {kind: "mention", text, member}, {kind: "issue", text, issue} and
// {kind: "url", text}. What names nobody and no topic stays text, as written.
export function messageParts(text, { member, issue, projectName, origin }) {
  const parts = [];
  let last = 0;
  const push = (end, part) => {
    if (end > last) parts.push(text.slice(last, end));
    parts.push(part);
  };
  for (const match of (text || "").matchAll(MESSAGE_TOKENS)) {
    const [token, url, name, number] = match;
    if (url) {
      const clean = trimAddress(url);
      const linked = issue(issueNumberInLink(clean, projectName, origin));
      push(match.index, linked ? { kind: "issue", text: clean, issue: linked } : { kind: "url", text: clean });
      last = match.index + clean.length;
    } else if (name) {
      const clean = name.replace(/[.-]+$/, "");
      const person = member(clean);
      if (!person) continue;
      push(match.index, { kind: "mention", text: `@${clean}`, member: person });
      last = match.index + 1 + clean.length;
    } else {
      const found = issue(Number(number));
      if (!found) continue;
      push(match.index, { kind: "issue", text: token, issue: found });
      last = match.index + token.length;
    }
  }
  if (last < (text || "").length) parts.push(text.slice(last));
  return parts;
}

// What typing @ or # just before the caret asks for: {sign, query, start},
// or null.
export function suggestionAt(value, caret) {
  const match = value.slice(0, caret).match(SUGGESTION_TOKEN);
  if (!match) return null;
  return { sign: match[1], query: match[2], start: caret - match[2].length - 1 };
}

// Where the pin of a comment is drawn (screen), for a point in glyph units.
export function pinCenter(tip) {
  return { x: tip.x, y: tip.y - PIN_LIFT };
}

export function hitsPin(screenTip, screenPoint) {
  const center = pinCenter(screenTip);
  return Math.hypot(center.x - screenPoint.x, center.y - screenPoint.y) <= PIN_RADIUS + 2;
}

// Which of a glyph's sources a positioned glyph shows: {layer, name,
// location}, or null at an interpolated position (not on a source).
export function sourceOf(glyphController) {
  const layerName = glyphController?.layerName;
  if (!layerName) return null;
  const varGlyph = glyphController.varGlyph;
  const source = varGlyph?.sources?.[glyphController.sourceIndex];
  let name = layerName;
  let location = {};
  if (source) {
    name = varGlyph.getSourceName?.(source) || source.name || layerName;
    location = varGlyph.getSourceLocation?.(source) || source.location || {};
  }
  return { layer: layerName, name, location };
}

// --- the controller -----------------------------------------------------------

export class HiveComments {
  constructor(editor, pluginPath = "/hive/plugin") {
    this.editor = editor;
    this.pluginPath = pluginPath;
    const { name, branch } = parseProjectIdentifier(editor.projectIdentifier || "");
    this.projectName = name;
    this.branch = branch;
    this.issues = [];
    this.head = undefined;
    this.you = null;
    this.can = { comment: false, resolveAny: false, organize: false, moderate: false, administer: false };
    this.loaded = false;
    this.showResolved = false;
    this.openNumber = null; // the topic whose post-it is open
    this.draft = null; // {glyph, source, point, text} while a new comment is written
    this.editing = null; // {number, id} while a message is edited
    this.renaming = null; // the topic whose title is being edited
    // The strokes being drawn for a message not sent yet: {role, glyph,
    // strokes: [[[x, y], …], …], active (the pen is on), touched}.
    this.sketch = null;
    this.stroke = null; // the stroke under the pointer: {points, positioned}
    this.drag = null; // {number, point} while a pin is dragged
    this.busy = false;
    this.error = null;
    this.timer = null;
    this.listeners = new Set();
    this.overlayFrame = null;
    this.generation = 0; // bumped by each refresh and each change we send
    this.sentRoles = new Set();
    this.members = []; // the project's people, for assigning
    this.dataVersion = 0; // bumped whenever the topics change
    this.history = null; // the history panel, to show a commented version
    this.pendingIssue = this.takePendingIssue(); // compose boxes whose text was sent: cleared at the next rebuild
  }

  install() {
    this.installLayer();
    this.installOverlay();
    this.installTool();
    this.installCanvasListeners();
    this.installToggleAction();
    const settings = this.editor.sceneController?.sceneSettingsController;
    settings?.addKeyListener?.(["viewBox", "positionedLines"], () => this.scheduleOverlay());
    settings?.addKeyListener?.(["selectedGlyphName"], () => {
      if (this.draft?.glyph && this.draft.glyph !== this.selectedGlyphName) this.cancelDraft();
      this.changed();
    });
    this.refresh();
    this.startPolling();
  }

  // --- data -------------------------------------------------------------------

  apiURL(route = "") {
    return new URL(
      `/api/hive/projects/${encodeURIComponent(this.projectName)}/comments${route}`,
      window.location.origin
    );
  }

  startPolling() {
    this.stopPolling();
    this.timer = setInterval(() => this.checkHead(), POLL_INTERVAL_MS);
  }

  stopPolling() {
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
  }

  async checkHead() {
    if (document.visibilityState === "hidden") return;
    try {
      const response = await fetch(this.apiURL("/head"));
      if (!response.ok) return;
      const { head } = await response.json();
      if (head !== this.head) await this.refresh();
    } catch (error) {
      // a network hiccup: next tick
    }
  }

  async refresh() {
    // An answer that started before one of our own changes is stale.
    const generation = ++this.generation;
    try {
      const response = await fetch(this.apiURL());
      if (generation !== this.generation) return;
      if (!response.ok) {
        this.loaded = true;
        this.changed();
        return;
      }
      const data = await response.json();
      if (generation !== this.generation) return;
      this.take(data);
    } catch (error) {
      // keep what we have
    }
  }

  // An answer of GET …/comments.
  take(data) {
    this.head = data.head;
    this.issues = data.issues || [];
    this.you = data.you || null;
    this.can = { ...this.can, ...(data.can || {}) };
    this.members = data.members || this.members;
    this.dataVersion++;
    this.loaded = true;
    if (this.openNumber !== null && !this.issue(this.openNumber)) this.openNumber = null;
    this.changed();
    this.openPendingIssue();
  }

  issue(number) {
    return this.issues.find((issue) => issue.number === number) || null;
  }

  memberNamed(name) {
    const wanted = name.toLowerCase();
    return this.members.find((m) => m.username.toLowerCase() === wanted) || null;
  }

  partsOf(text) {
    return messageParts(text, {
      member: (name) => this.memberNamed(name),
      issue: (number) => this.issue(number),
      projectName: this.projectName,
    });
  }

  // ``text`` with the links to this project's topics as "#16".
  shortenLinks(text) {
    return text.replace(/https?:\/\/[^\s<>"]+/g, (url) => {
      const clean = trimAddress(url);
      const issue = this.issue(issueNumberInLink(clean, this.projectName));
      return issue ? `#${issue.number}${url.slice(clean.length)}` : url;
    });
  }

  // Who points to whom, read from the messages when they change: both ways,
  // by number.
  links() {
    if (this.linksVersion !== this.dataVersion) {
      const to = new Map();
      const from = new Map();
      for (const issue of this.issues) {
        const numbers = new Set();
        for (const message of issue.messages || []) {
          for (const part of this.partsOf(message.text)) {
            if (part.kind === "issue") numbers.add(part.issue.number);
          }
        }
        numbers.delete(issue.number);
        to.set(issue.number, numbers);
        for (const target of numbers) {
          if (!from.has(target)) from.set(target, []);
          from.get(target).push(issue.number);
        }
      }
      this.linksCache = { to, from };
      this.linksVersion = this.dataVersion;
    }
    return this.linksCache;
  }

  // The topics a topic's messages point to, itself aside.
  referencesOf(issue) {
    return this.links().to.get(issue.number) || new Set();
  }

  // The topics that mention one, by number.
  mentionedIn(number) {
    return this.links().from.get(number) || [];
  }

  // Go to a topic from another one. Without an editor, a glyph's topic opens
  // in the project's editor tab.
  goToIssue(issue) {
    if (this.withoutEditor && !isFontTopic(issue)) {
      window.open(issueLink(this.projectName, issue), editorTabName(this.projectName));
    } else {
      this.show(issue);
    }
  }

  issuesOf(glyphName) {
    return this.issues.filter((issue) => issue.glyph === glyphName);
  }

  fontIssues() {
    return this.issues.filter(isFontTopic);
  }

  isShown(issue) {
    return issue.state === "open" || this.showResolved || issue.number === this.openNumber;
  }

  // After any change: redraw the canvas, the post-it and the panel.
  changed() {
    this.editor.canvasController?.requestUpdate?.();
    this.scheduleOverlay();
    for (const listener of this.listeners) listener();
  }

  async send(method, route, body) {
    this.busy = true;
    this.error = null;
    this.renderOverlay();
    try {
      const response = await fetch(this.apiURL(route), {
        method,
        headers: { "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      if (!response.ok) {
        const text = (await response.text()) || response.statusText;
        throw new Error(text);
      }
      const data = await response.json();
      this.generation++;
      this.dataVersion++;
      if (data.issue) {
        const index = this.issues.findIndex((i) => i.number === data.issue.number);
        if (index === -1) this.issues.push(data.issue);
        else this.issues[index] = data.issue;
        this.issues.sort((a, b) => a.number - b.number);
      }
      // The head moved by our own change: take it, without refetching.
      this.head = data.head;
      return data;
    } catch (error) {
      this.error = error.message || String(error);
      return null;
    } finally {
      this.busy = false;
      this.changed();
    }
  }

  // --- actions ------------------------------------------------------------------

  async submitDraft(text) {
    const draft = this.draft;
    const sketch = this.sketchFor("draft");
    if (!draft || (!text.trim() && !sketch)) return false;
    draft.text = text;
    const where =
      draft.glyph === null
        ? { title: draft.title?.trim() || null }
        : { glyph: draft.glyph, source: draft.source, point: draft.point };
    const data = await this.send("POST", "", {
      ...where,
      text,
      branch: this.branch,
      ...(sketch ? { sketch } : {}),
    });
    if (!data?.issue) return false;
    this.draft = null;
    this.openNumber = data.issue.number;
    this.changed();
    this.focusCompose();
    return true;
  }

  async reply(number, text) {
    const sketch = this.sketchFor("reply");
    if (!text.trim() && !sketch) return false;
    return !!(await this.send("POST", `/${number}/messages`, { text, ...(sketch ? { sketch } : {}) }));
  }

  async setState(number, state) {
    await this.send("PATCH", `/${number}`, { state, branch: this.branch });
  }

  async move(number, point) {
    const data = await this.send("PATCH", `/${number}`, { point });
    if (!data) {
      // Refused: put the pin back where the server has it, and say why.
      const why = this.error;
      await this.refresh();
      this.toast(`#${number} could not be moved: ${why}`);
    }
  }

  async editMessage(number, id, text) {
    const role = `edit-${id}`;
    const body = { text };
    // The strokes are sent only if the pen was used: else they are kept.
    if (this.sketch?.role === role && this.sketch.touched) body.sketch = this.sketchFor(role);
    const data = await this.send("PATCH", `/${number}/messages/${id}`, body);
    if (data) this.editing = null;
    this.changed();
    return !!data;
  }

  async deleteMessage(number, id) {
    await this.send("DELETE", `/${number}/messages/${id}`);
  }

  async deleteIssue(number) {
    const data = await this.send("DELETE", `/${number}`);
    if (data) {
      this.issues = this.issues.filter((issue) => issue.number !== number);
      this.dataVersion++;
      if (this.openNumber === number) this.openNumber = null;
      this.changed();
    }
  }

  // --- a topic asked for by the page's address (a link to a comment) --------------

  // register.js moves "hive-issue" out of the address before Fontra rewrites
  // it; the parameter itself is read too, for pages without that script.
  takePendingIssue() {
    let number = null;
    try {
      const stored = JSON.parse(sessionStorage.getItem(PENDING_ISSUE_KEY) || "null");
      const project = parseProjectIdentifier(stored?.project || "").name;
      if (stored && project === this.projectName) number = stored.number;
      sessionStorage.removeItem(PENDING_ISSUE_KEY);
    } catch (error) {
      // no storage
    }
    const param = new URL(window.location.href).searchParams.get("hive-issue");
    if (number === null && param) number = param;
    number = parseInt(number, 10);
    return Number.isInteger(number) && number > 0 ? number : null;
  }

  // Once the topics are loaded and the glyph is on the canvas.
  openPendingIssue(attempt = 0) {
    const number = this.pendingIssue;
    if (number === null) return;
    const issue = this.issue(number);
    if (!issue) {
      this.pendingIssue = null;
      this.toast(`Comment #${number} does not exist any more.`);
      return;
    }
    if (isFontTopic(issue)) {
      this.pendingIssue = null;
      this.show(issue);
      return;
    }
    if (this.withoutEditor) {
      this.pendingIssue = null; // a glyph's topic opens in the editor
      return;
    }
    if (!this.positionedGlyphFor(issue.glyph)) {
      if (attempt < 40) setTimeout(() => this.openPendingIssue(attempt + 1), 250);
      else this.pendingIssue = null;
      return;
    }
    this.pendingIssue = null;
    this.show(issue);
  }

  linkFor(issue) {
    return issueLink(this.projectName, issue);
  }

  async copyLink(issue) {
    const link = this.linkFor(issue);
    try {
      await navigator.clipboard.writeText(link);
      this.toast(`Link to #${issue.number} copied`);
    } catch (error) {
      window.prompt("Link to this comment:", link);
    }
  }

  // Deleted topics (managers and up), loaded when the panel shows them.
  async loadDeleted() {
    if (!this.can.moderate) {
      this.deletedTopics = [];
      return;
    }
    const version = this.dataVersion;
    try {
      const response = await fetch(this.apiURL("/deleted"));
      if (!response.ok) return;
      this.deletedTopics = (await response.json()).deleted || [];
      this.deletedVersion = version;
      for (const listener of this.listeners) listener();
    } catch (error) {
      // try again at the next change
    }
  }

  async restoreDeleted(number) {
    const data = await this.send("POST", `/${number}/restore`);
    if (data) this.loadDeleted();
  }

  async rename(number, title) {
    const data = await this.send("PATCH", `/${number}`, { title });
    if (data) this.renaming = null;
    this.changed();
    return !!data;
  }

  async organize(number, changes) {
    await this.send("PATCH", `/${number}`, changes);
  }

  // The version of the glyph the topic was written on, drawn by the history
  // panel's preview (amber), to compare with the current one.
  // On the topic's own source: the canvas goes there first (the pin then
  // is solid), and the preview draws that source's layer of the old version.
  async showCommentedVersion(issue) {
    if (!issue.commit || !this.history?.showExternalVersion) return;
    const selected = this.sceneModel?.getSelectedPositionedGlyph?.();
    if (selected?.glyphName === issue.glyph && selected.glyph?.layerName !== issue.source?.layer) {
      await this.goToSourceOf(issue);
    }
    this.history.showExternalVersion(
      issue.commit,
      issue.glyph,
      `the version commented in #${issue.number} (${issue.source?.name || issue.source?.layer})`,
      issue.source?.layer
    );
  }

  // --- the red pen ----------------------------------------------------------------

  sketchFor(role) {
    const strokes = this.sketch?.role === role ? this.sketch.strokes : [];
    return strokes.length ? { strokes } : null;
  }

  // The pen of a compose box: on/off. ``initial``: strokes of a message
  // being edited.
  toggleSketch(role, glyph, initial = []) {
    if (this.sketch?.role === role) {
      this.sketch.active = !this.sketch.active;
    } else {
      this.sketch = {
        role,
        glyph,
        strokes: initial.map((stroke) => stroke.map((p) => [...p])),
        active: true,
        touched: false,
      };
    }
    this.changed();
  }

  undoStroke() {
    if (!this.sketch?.strokes.length) return;
    this.sketch.strokes.pop();
    this.sketch.touched = true;
    this.changed();
  }

  clearSketch() {
    if (!this.sketch) return;
    this.sketch.strokes = [];
    this.sketch.touched = true;
    this.changed();
  }

  dropSketch() {
    this.sketch = null;
    this.stroke = null;
  }

  // Screen point (relative to the canvas) -> glyph units of a positioned glyph.
  glyphPoint(positionedGlyph, screen) {
    const canvas = this.editor.canvasController;
    const magnification = canvas?.magnification || 1;
    return [
      (screen.x - canvas.origin.x) / magnification - positionedGlyph.x,
      -(screen.y - canvas.origin.y) / magnification - positionedGlyph.y,
    ];
  }

  startStroke(screen) {
    const positioned = this.positionedGlyphFor(this.sketch.glyph);
    if (!positioned) return false;
    this.stroke = { positioned, points: [this.glyphPoint(positioned, screen)], last: screen };
    return true;
  }

  continueStroke(screen) {
    const stroke = this.stroke;
    if (!stroke) return;
    if (Math.hypot(screen.x - stroke.last.x, screen.y - stroke.last.y) < SKETCH_MIN_STEP) return;
    stroke.last = screen;
    stroke.points.push(this.glyphPoint(stroke.positioned, screen));
    this.editor.canvasController?.requestUpdate?.();
  }

  endStroke() {
    const stroke = this.stroke;
    this.stroke = null;
    if (!stroke || !this.sketch) return;
    const magnification = this.editor.canvasController?.magnification || 1;
    const points = simplifyStroke(stroke.points, SKETCH_TOLERANCE / magnification).map(([x, y]) => [
      Math.round(x * 10) / 10,
      Math.round(y * 10) / 10,
    ]);
    if (points.length >= 2) {
      this.sketch.strokes.push(points);
      this.sketch.touched = true;
    }
    this.changed();
  }

  // --- permissions (the server has the last word) ---------------------------------

  isMine(item) {
    const author = item?.author;
    if (!this.you || !author) return false;
    if (this.you.uid && author.uid) return author.uid === this.you.uid;
    return author.username === this.you.username;
  }

  mayChangeState(issue) {
    return this.can.comment && (this.can.resolveAny || this.isMine(issue));
  }

  // A topic's title: its author, or the project's admins.
  mayRename(issue) {
    return this.can.comment && (this.can.administer || this.isMine(issue));
  }

  mayMove(issue) {
    return this.mayChangeState(issue);
  }

  mayDeleteIssue(issue) {
    return (
      this.can.comment &&
      (this.can.moderate || issue.messages.every((message) => this.isMine(message)))
    );
  }

  mayDeleteMessage(issue, message) {
    return (
      this.can.comment &&
      message !== issue.messages[0] &&
      (this.can.moderate || this.isMine(message))
    );
  }

  // --- opening, the draft ---------------------------------------------------------

  // Whether leaving the draft would lose something typed; asks if so.
  mayDropDraft() {
    const typed = this.draft?.text?.trim() || this.draft?.title?.trim();
    return !typed || window.confirm("Discard the comment you are writing?");
  }

  open(number) {
    if (!this.mayDropDraft()) return;
    this.draft = null;
    this.editing = null;
    this.renaming = null;
    this.error = null;
    if (this.openNumber !== number) this.dropSketch();
    this.openNumber = number;
    this.changed();
    this.focusCompose();
  }

  close() {
    this.openNumber = null;
    this.editing = null;
    this.dropSketch();
    this.error = null;
    this.changed();
  }

  startDraft(glyph, source, point) {
    const text = this.draft?.text || "";
    this.openNumber = null;
    this.editing = null;
    this.error = null;
    this.draft = { glyph, source, point, text };
    this.changed();
    this.focusCompose();
  }

  // A new topic about the font, written in the docked card.
  startFontTopic() {
    if (!this.can.comment) return;
    if (this.draft?.glyph === null) {
      this.focusCompose();
      return;
    }
    if (!this.mayDropDraft()) return;
    this.openNumber = null;
    this.editing = null;
    this.renaming = null;
    this.error = null;
    this.dropSketch();
    this.draft = { glyph: null, title: "", text: "" };
    this.changed();
    this.focusCompose();
  }

  cancelDraft() {
    this.draft = null;
    this.dropSketch();
    this.error = null;
    this.changed();
  }

  focusCompose() {
    requestAnimationFrame(() => this.overlayRoot?.querySelector("textarea")?.focus());
  }

  // --- the editor's scene --------------------------------------------------------

  get selectedGlyphName() {
    return this.editor.sceneController?.sceneSettings?.selectedGlyphName || null;
  }

  get sceneModel() {
    return this.editor.sceneController?.sceneModel;
  }

  positionedGlyphs() {
    const lines = this.sceneModel?.positionedLines || [];
    return lines.flatMap((line) => line.glyphs || []);
  }

  // The positioned glyph a topic is drawn on: the selected one if it is that
  // glyph, else the first occurrence on the canvas.
  positionedGlyphFor(glyphName) {
    const selected = this.sceneModel?.getSelectedPositionedGlyph?.();
    if (selected?.glyphName === glyphName) return selected;
    return this.positionedGlyphs().find((g) => g.glyphName === glyphName) || null;
  }

  pointOf(issue) {
    return this.drag?.number === issue.number ? this.drag.point : issue.point;
  }

  screenPoint(positionedGlyph, point) {
    const canvas = this.editor.canvasController;
    if (!canvas?.canvasPoint) return null;
    return canvas.canvasPoint({ x: positionedGlyph.x + point.x, y: positionedGlyph.y + point.y });
  }

  // The topic whose pin is under a screen point (relative to the canvas), if any.
  pinAt(screen) {
    const candidates = [];
    for (const positionedGlyph of this.positionedGlyphs()) {
      for (const issue of this.issuesOf(positionedGlyph.glyphName)) {
        if (!this.isShown(issue)) continue;
        const tip = this.screenPoint(positionedGlyph, this.pointOf(issue));
        if (tip && hitsPin(tip, screen)) candidates.push({ issue, positionedGlyph });
      }
    }
    // The topmost is drawn last: the highest number.
    return candidates.at(-1) || null;
  }

  // --- the canvas layer ------------------------------------------------------------

  installLayer() {
    const layers = this.editor.visualizationLayers;
    if (!layers?.definitions || layers.definitions.some((d) => d.identifier === LAYER_ID)) {
      return;
    }
    const definition = {
      identifier: LAYER_ID,
      name: "Hive: comments",
      userSwitchable: true,
      defaultOn: true,
      zIndex: 600, // above the editing nodes (500)
      selectionFunc: (visContext) => {
        const glyphs = visContext.glyphsBySelectionMode?.all || [];
        return glyphs.filter(
          (g) =>
            this.issuesOf(g.glyphName).some((issue) => this.isShown(issue)) ||
            this.draft?.glyph === g.glyphName ||
            this.sketch?.glyph === g.glyphName
        );
      },
      draw: (...args) => this.drawPins(drawArguments(args)),
    };
    let index = layers.definitions.findIndex((d) => definition.zIndex < d.zIndex);
    if (index === -1) index = layers.definitions.length;
    layers.definitions.splice(index, 0, definition);
    // Switched on or off (the View menu, the panel's button, the "Toggle
    // comments" action all end in Fontra's layers.toggle): the post-it
    // follows.
    if (typeof layers.toggle === "function" && !layers.hiveCommentsToggle) {
      const toggle = layers.toggle.bind(layers);
      layers.toggle = (id, on) => {
        const result = toggle(id, on);
        if (id === LAYER_ID) this.layerSwitched();
        return result;
      };
      layers.hiveCommentsToggle = true;
    }
    // On unless switched off in the View menu before (Fontra keeps that
    // choice in localStorage; this adds our layer to what it keeps).
    const settings = this.editor.visualizationLayersSettings;
    let on = true;
    try {
      settings?.synchronizeItemWithLocalStorage?.(LAYER_ID, true);
      if (settings?.model && typeof settings.model[LAYER_ID] === "boolean") {
        on = settings.model[LAYER_ID];
      }
    } catch (error) {
      // an older Fontra: always on at start
    }
    layers.toggle(LAYER_ID, on);
    this.addToAppearanceMenu(definition.name);
  }

  // Show or hide the comments on the canvas, as the View menu does (through
  // Fontra's setting, kept in localStorage, when there is one).
  setLayerShown(on) {
    const model = this.editor.visualizationLayersSettings?.model;
    if (model && typeof model === "object") model[LAYER_ID] = !!on;
    else this.editor.visualizationLayers?.toggle?.(LAYER_ID, !!on);
    this.editor.canvasController?.requestUpdate?.();
  }

  toggleLayer() {
    this.setLayerShown(!this.layerVisible());
  }

  // The layer was switched: off, the post-it goes away (a draft with text
  // stays, hidden, and comes back with the layer, as a click elsewhere
  // keeps it); on, it comes back.
  layerSwitched() {
    const on = this.layerVisible();
    if (!on) {
      if (this.openNumber !== null) this.close();
      if (this.draft && !this.draft.text?.trim() && !this.draft.title?.trim()) {
        this.cancelDraft();
      }
    }
    this.overlayHost?.classList.toggle("layer-off", !on);
    this.changed();
  }

  // "Toggle comments" in Fontra's shortcuts (Application settings ›
  // Shortcuts, with the View menu's actions; no key unless one is given
  // there). A plug-in cannot register an action in Fontra's own list: Fontra
  // reads every "fontra-actions-*" key of localStorage at the start of a
  // page, so the action is written there (the key it is given, kept), and
  // the key is matched here.
  installToggleAction() {
    const storage = (() => {
      try {
        return window.localStorage;
      } catch (error) {
        return null;
      }
    })();
    if (!storage || this.toggleActionInstalled) return;
    this.toggleActionInstalled = true;
    const key = `fontra-actions-${TOGGLE_ACTION}`;
    let info = readActionInfo(storage, key);
    const wanted = {
      ...info,
      topic: "0060-action-topics.glyph-editor-appearance",
      titleKey: "Toggle comments",
      customShortCuts: info?.customShortCuts ?? null,
    };
    if (JSON.stringify(wanted) !== JSON.stringify(info)) {
      try {
        storage.setItem(key, JSON.stringify(wanted));
        // A page already running reads the key again (as another tab's change).
        window.dispatchEvent(
          new StorageEvent("storage", { key, newValue: storage.getItem(key), storageArea: storage })
        );
      } catch (error) {
        // a full or refused localStorage: no shortcut, the button stays
      }
    }
    window.addEventListener("keydown", (event) => {
      const shortCuts = readActionInfo(storage, key)?.customShortCuts;
      if (!Array.isArray(shortCuts) || !shortCuts.length || event.repeat) return;
      if (!shortCuts.some((shortCut) => matchesShortCut(shortCut, event))) return;
      event.preventDefault();
      this.toggleLayer();
    });
  }

  // Fontra makes an action for each switchable layer when the editor starts,
  // before this layer exists: View › Glyph editor appearance would show the
  // missing action's identifier, greyed. Its item is given a title and its own
  // switch instead, each time the menu opens.
  addToAppearanceMenu(title) {
    const editor = this.editor;
    if (typeof editor.getViewMenuItems !== "function" || editor.hiveCommentsMenu) {
      return;
    }
    editor.hiveCommentsMenu = true;
    const actionIdentifier = `actions.glyph-editor-appearance.${LAYER_ID}`;
    const getViewMenuItems = editor.getViewMenuItems.bind(editor);
    const ourItem = (item) =>
      item?.actionIdentifier === actionIdentifier
        ? {
            title,
            checked: item.checked,
            enabled: () => true,
            callback: () => {
              const model = editor.visualizationLayersSettings?.model;
              if (model) model[LAYER_ID] = !model[LAYER_ID];
            },
          }
        : item;
    editor.getViewMenuItems = () =>
      getViewMenuItems().map((item) => {
        if (typeof item?.getItems !== "function") return item;
        const getItems = item.getItems;
        return { ...item, getItems: () => getItems().map(ourItem) };
      });
  }

  drawPins({ context, positionedGlyph, controller }) {
    if (!context || !positionedGlyph) return;
    const magnification =
      controller?.magnification || this.editor.canvasController?.magnification || 1;
    const dark = !!this.editor.visualizationLayers?.darkTheme;
    const colors = dark ? COLORS.dark : COLORS.light;
    const currentLayer = positionedGlyph.glyph?.layerName;
    const pins = this.issuesOf(positionedGlyph.glyphName)
      .filter((issue) => this.isShown(issue))
      .map((issue) => ({
        label: String(issue.number),
        point: this.pointOf(issue),
        color: issue.state === "open" ? colors.open : colors.resolved,
        pale: issue.source?.layer !== currentLayer,
        current: issue.number === this.openNumber,
      }));
    if (this.draft?.glyph === positionedGlyph.glyphName) {
      pins.push({
        label: "+",
        point: this.draft.point,
        color: colors.open,
        pale: this.draft.source?.layer !== currentLayer,
        current: true,
      });
    }
    this.drawSketches(context, positionedGlyph, magnification, colors.pen, currentLayer);
    for (const pin of pins) {
      drawPin(context, pin, magnification, colors);
    }
    this.scheduleOverlay();
  }

  // The strokes of the open topic (full), of the other topics shown on this
  // glyph's source (pale), and the ones being drawn.
  drawSketches(context, positionedGlyph, magnification, color, currentLayer) {
    const glyphName = positionedGlyph.glyphName;
    const sets = [];
    for (const issue of this.issuesOf(glyphName)) {
      const isOpen = issue.number === this.openNumber;
      if (!isOpen && (!this.isShown(issue) || issue.source?.layer !== currentLayer)) continue;
      for (const message of issue.messages || []) {
        // A message being edited with the pen shows its new strokes instead.
        if (this.sketch?.role === `edit-${message.id}` && isOpen) continue;
        if (message.sketch?.strokes?.length) {
          sets.push({ strokes: message.sketch.strokes, alpha: isOpen ? 1 : SKETCH_ALPHA_PALE });
        }
      }
    }
    if (this.sketch?.glyph === glyphName) {
      sets.push({ strokes: this.sketch.strokes, alpha: 1 });
      if (this.stroke && this.stroke.positioned.glyphName === glyphName) {
        sets.push({ strokes: [this.stroke.points], alpha: 1 });
      }
    }
    if (!sets.length) return;
    context.save();
    context.strokeStyle = color;
    context.lineWidth = SKETCH_WIDTH / magnification;
    context.lineCap = "round";
    context.lineJoin = "round";
    for (const { strokes, alpha } of sets) {
      context.globalAlpha = alpha;
      for (const stroke of strokes) {
        if (stroke.length < 2) continue;
        context.beginPath();
        context.moveTo(stroke[0][0], stroke[0][1]);
        for (const [x, y] of stroke.slice(1)) context.lineTo(x, y);
        context.stroke();
      }
    }
    context.restore();
  }

  // --- the post-it (HTML over the canvas) ------------------------------------------------

  installOverlay(container = this.editor.canvasController?.canvas?.parentElement) {
    if (!container) return;
    // "cleanable-overlay": Fontra hides it while the space bar is held (its
    // preview, editor.js enterCleanViewAndHandTool), as its sidebars; the
    // post-it and a draft come back as they were, text typed included.
    this.overlayHost = el("div", { class: "hive-comments-overlay cleanable-overlay" });
    addDocumentStyle();
    this.overlayRoot = this.overlayHost.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = CARD_STYLES;
    this.overlayRoot.append(style);
    this.cardElement = null;
    container.append(this.overlayHost);
  }

  scheduleOverlay() {
    if (this.overlayFrame !== null || !this.overlayRoot) return;
    this.overlayFrame = requestAnimationFrame(() => {
      this.overlayFrame = null;
      this.renderOverlay();
    });
  }

  // The card's content is rebuilt only when what it shows changed (typing in
  // it must survive a redraw of the canvas); its position follows every frame.
  renderOverlay() {
    if (!this.overlayRoot) return;
    const target = this.cardTarget();
    if (!target) {
      this.cardElement?.remove();
      this.cardElement = null;
      this.cardKey = null;
      return;
    }
    const key = JSON.stringify([
      target.kind,
      target.issue ?? null,
      this.draft?.glyph,
      target.issue ? this.mentionedIn(target.issue.number) : null,
      // What its links show of the topics they point to.
      target.issue
        ? [...this.referencesOf(target.issue)].map((n) => [n, this.issue(n)?.state, issueTitle(this.issue(n))])
        : null,
      this.members,
      this.editing,
      this.renaming,
      this.earlierShown,
      this.earlier?.versions?.length ?? null,
      this.sketch ? [this.sketch.role, this.sketch.active, this.sketch.strokes.length] : null,
      this.busy,
      this.error,
      this.can,
      this.you?.username,
    ]);
    if (key !== this.cardKey || !this.cardElement) {
      const previous = this.cardElement;
      // What was typed survives the rebuild (same card), unless it was sent.
      const fontDraft = target.kind === "draft" && this.draft.glyph === null;
      const identity = `${target.kind}:${target.issue?.number ?? ""}:${fontDraft}`;
      const typed = new Map();
      if (previous && identity === this.cardIdentity) {
        for (const textarea of previous.querySelectorAll("textarea[data-role]")) {
          typed.set(textarea.dataset.role, textarea.value);
        }
      }
      const focused = this.overlayRoot.activeElement;
      const focusedRole = focused?.dataset?.role;
      const caret = focusedRole ? [focused.selectionStart, focused.selectionEnd] : null;
      const scrollTop =
        identity === this.cardIdentity ? previous?.querySelector(".messages")?.scrollTop : 0;
      for (const role of this.sentRoles) typed.delete(role);
      this.sentRoles.clear();
      this.cardElement =
        target.kind === "draft" ? this.draftCard() : this.issueCard(target.issue);
      if (previous) previous.replaceWith(this.cardElement);
      else this.overlayRoot.append(this.cardElement);
      for (const textarea of this.cardElement.querySelectorAll("textarea[data-role]")) {
        const role = textarea.dataset.role;
        if (typed.has(role)) textarea.value = typed.get(role);
        if (role === focusedRole) {
          textarea.focus();
          if (caret) textarea.setSelectionRange(caret[0], caret[1]);
        }
        textarea.dispatchEvent(new Event("input")); // after the focus: it may reopen a list
      }
      const messages = this.cardElement.querySelector(".messages");
      if (messages && scrollTop) messages.scrollTop = scrollTop;
      this.cardKey = key;
      this.cardIdentity = identity;
    }
    this.placeCard(target.screen);
    this.watchView();
  }

  // While a post-it is open, follow the view even when nothing redraws the
  // pins (the layer switched off, a pan with the Hand tool).
  watchView() {
    if (this.viewWatch) return;
    const canvas = this.editor.canvasController;
    const viewKey = () =>
      canvas ? `${canvas.origin?.x},${canvas.origin?.y},${canvas.magnification}` : "";
    let last = viewKey();
    const tick = () => {
      if (!this.cardElement) {
        this.viewWatch = null;
        return;
      }
      const key = viewKey();
      if (key !== last) {
        last = key;
        this.scheduleOverlay();
      }
      this.viewWatch = requestAnimationFrame(tick);
    };
    this.viewWatch = requestAnimationFrame(tick);
  }

  cardTarget() {
    let glyphName, point, kind, issue;
    if (this.draft) {
      kind = "draft";
      glyphName = this.draft.glyph;
      point = this.draft.point;
    } else if (this.openNumber !== null) {
      issue = this.issue(this.openNumber);
      if (!issue) return null;
      kind = "issue";
      glyphName = issue.glyph;
      point = this.pointOf(issue);
    } else {
      return null;
    }
    if (glyphName === null || glyphName === undefined) return { kind, issue, screen: null };
    const positionedGlyph = this.positionedGlyphFor(glyphName);
    if (!positionedGlyph) return null;
    const screen = this.screenPoint(positionedGlyph, point);
    if (!screen) return null;
    return { kind, issue, screen };
  }

  // ``tip``: the point the card speaks about; none for a font topic: docked,
  // which its style does.
  placeCard(tip) {
    if (!tip) return;
    const card = this.cardElement;
    const host = this.overlayHost;
    const width = host.clientWidth || 800;
    const height = host.clientHeight || 600;
    const cardWidth = card.offsetWidth || 280;
    const cardHeight = card.offsetHeight || 160;
    if (this.sketch?.active) {
      // Drawing: the post-it steps aside, to the top right of the canvas,
      // so the glyph around the pin is free for the pen.
      card.style.left = `${Math.round(Math.max(8, width - cardWidth - TABS_MARGIN))}px`;
      card.style.top = "16px";
      return;
    }
    let left = tip.x + PIN_RADIUS + 8;
    if (left + cardWidth > width - TABS_MARGIN) left = tip.x - PIN_RADIUS - 8 - cardWidth;
    let top = tip.y - PIN_LIFT - PIN_RADIUS;
    top = Math.min(top, height - cardHeight - 8);
    left = Math.max(8, left);
    top = Math.max(8, top);
    card.style.left = `${Math.round(left)}px`;
    card.style.top = `${Math.round(top)}px`;
  }

  composeBox({
    role,
    placeholder,
    submitLabel,
    onSubmit,
    onCancel,
    first = false,
    initial = "",
    glyph = null,
    strokes = [],
  }) {
    const textarea = el("textarea", {
      class: "compose-text",
      placeholder,
      rows: 2,
      dataset: { role },
    });
    textarea.value = initial;
    stopKeys(textarea);
    const submit = el("button", { class: "primary", disabled: true }, [submitLabel]);
    const hasStrokes = () => this.sketch?.role === role && this.sketch.strokes.length > 0;
    const editingStrokes = () => role.startsWith("edit-") && strokes.length && this.sketch?.role !== role;
    const update = () =>
      (submit.disabled =
        this.busy || !(textarea.value.trim() || hasStrokes() || editingStrokes()));
    const go = async () => {
      if (submit.disabled) return;
      if (await onSubmit(textarea.value)) {
        this.sentRoles.add(role);
        if (this.sketch?.role === role) this.dropSketch();
        this.changed();
      }
    };
    const suggestions = this.suggestionsFor(textarea);
    textarea.addEventListener("input", () => {
      if (this.draft && role === "draft") this.draft.text = textarea.value;
      update();
      suggestions.refresh();
    });
    // A link to a topic of this project is its number from the start.
    textarea.addEventListener("paste", (event) => {
      const pasted = event.clipboardData?.getData("text") || "";
      const shorter = this.shortenLinks(pasted);
      if (shorter === pasted) return;
      event.preventDefault();
      textarea.setRangeText(shorter, textarea.selectionStart, textarea.selectionEnd, "end");
      textarea.dispatchEvent(new Event("input"));
    });
    textarea.addEventListener("keydown", (event) => {
      if (suggestions.handleKey(event)) return;
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        go();
      } else if (event.key === "Escape") {
        event.preventDefault();
        onCancel?.();
      }
    });
    submit.addEventListener("click", go);
    update();
    const mine = this.sketch?.role === role ? this.sketch : null;
    const pen = glyph
      ? el("div", { class: `pen-row${mine?.active ? " active" : ""}` }, [
          el(
            "button",
            {
              class: `pen${mine?.active ? " on" : ""}`,
              title: mine?.active
                ? "Stop drawing (the strokes stay with this message)"
                : "Draw on the glyph with a red pen",
              onclick: () => this.toggleSketch(role, glyph, strokes),
            },
            [icon("pencil"), mine?.active ? " Drawing…" : " Draw"]
          ),
          mine
            ? el(
                "span",
                { class: "pen-count" },
                [`${mine.strokes.length} stroke${mine.strokes.length === 1 ? "" : "s"}`]
              )
            : null,
          mine
            ? el(
                "button",
                {
                  class: "link",
                  disabled: !mine.strokes.length,
                  title: "Remove the last stroke",
                  onclick: () => this.undoStroke(),
                },
                ["Undo"]
              )
            : null,
          mine
            ? el(
                "button",
                { class: "link", disabled: !mine.strokes.length, onclick: () => this.clearSketch() },
                ["Clear"]
              )
            : null,
        ])
      : null;
    return el("div", { class: `compose${first ? " first" : ""}` }, [
      suggestions.element,
      textarea,
      pen,
      el("div", { class: "row" }, [
        el("span", { class: "hint" }, ["⏎ send · ⇧⏎ new line"]),
        onCancel && first ? el("button", { onclick: () => onCancel() }, ["Cancel"]) : null,
        submit,
      ]),
    ]);
  }

  // What typing @ or # proposes: the list above a compose box, its keys.
  suggestionsFor(textarea) {
    const element = el("div", { class: "suggestions", hidden: true });
    let items = [];
    let chosen = 0;
    let token = null;
    let asked = null; // what the list answers, to start again at its top
    const close = () => {
      items = [];
      token = null;
      asked = null;
      chosen = 0;
      element.hidden = true;
    };
    const take = (item) => {
      const caret = textarea.selectionStart;
      const inserted = `${token.sign}${item.value} `;
      textarea.setRangeText(inserted, token.start, caret, "end");
      close();
      textarea.dispatchEvent(new Event("input"));
      textarea.focus();
    };
    const show = () => {
      element.replaceChildren(
        ...items.map((item, i) =>
          el(
            "div",
            {
              class: `suggestion${i === chosen ? " chosen" : ""}`,
              // Before the text box loses the focus.
              onmousedown: (event) => {
                event.preventDefault();
                take(item);
              },
            },
            [item.lead, el("span", { class: "detail" }, [item.detail])]
          )
        )
      );
      element.children[chosen]?.scrollIntoView?.({ block: "nearest" });
    };
    const refresh = () => {
      token = textarea.matches(":focus")
        ? suggestionAt(textarea.value, textarea.selectionStart)
        : null;
      items = token ? this.suggestions(token.sign, token.query) : [];
      if (!items.length) {
        close();
        return;
      }
      const asking = token.sign + token.query;
      chosen = asking === asked ? Math.min(chosen, items.length - 1) : 0;
      asked = asking;
      element.hidden = false;
      const top = element.parentElement?.getBoundingClientRect().top ?? Infinity;
      const hostTop = this.overlayHost?.getBoundingClientRect().top ?? 0;
      element.classList.toggle("below", top - hostTop < 230);
      show();
    };
    textarea.addEventListener("blur", close);
    textarea.addEventListener("click", refresh);
    textarea.addEventListener("keyup", (event) => {
      if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) refresh();
    });
    return {
      element,
      refresh,
      // True if the key was for the list.
      handleKey(event) {
        if (element.hidden || event.isComposing) return false;
        refresh(); // the caret may have left what the list answers
        if (element.hidden) return false;
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          const step = event.key === "ArrowDown" ? 1 : -1;
          chosen = (chosen + step + items.length) % items.length;
          show();
        } else if ((event.key === "Enter" && !event.shiftKey) || event.key === "Tab") {
          take(items[chosen]);
        } else if (event.key === "Escape") {
          close();
        } else {
          return false;
        }
        event.preventDefault();
        return true;
      },
    };
  }

  // Members for @, topics for # (newest first), filtered by what was typed.
  suggestions(sign, query) {
    const wanted = query.toLowerCase();
    const has = (...values) => values.some((v) => v?.toLowerCase().includes(wanted));
    if (sign === "@") {
      return this.members
        .filter((m) => m.username !== this.you?.username && has(m.username, m.name))
        .slice(0, MAX_SUGGESTIONS)
        .map((m) => ({
          value: m.username,
          lead: el("b", {}, [m.username]),
          detail: m.name && m.name !== m.username ? m.name : "",
        }));
    }
    return [...this.issues]
      .filter((i) => i.number !== this.openNumber)
      .filter((i) => String(i.number).startsWith(query) || has(i.glyph, issueTitle(i)))
      // What is typed exactly comes first: "#1" is #1, not #12.
      .sort((a, b) => (String(b.number) === query) - (String(a.number) === query) || b.number - a.number)
      .slice(0, MAX_SUGGESTIONS)
      .map((i) => ({
        value: String(i.number),
        lead: el("b", {}, [`#${i.number}`]),
        detail: [isFontTopic(i) ? "Font" : i.glyph, issueTitle(i)].join(" · "),
      }));
  }

  // A message's text, with its mentions, links to topics and addresses.
  textElement(text) {
    return el(
      "div",
      { class: "text" },
      this.partsOf(text).map((part) => {
        if (typeof part === "string") return part;
        if (part.kind === "mention") {
          return el("span", { class: "mention", title: part.member.name || part.member.username }, [part.text]);
        }
        if (part.kind === "url") {
          return el("a", { href: part.text, target: "_blank", rel: "noopener noreferrer" }, [part.text]);
        }
        return this.issueLinkElement(part.issue);
      })
    );
  }

  // "#16 · p · The title": a click goes to that topic.
  issueLinkElement(issue, extraClass = "") {
    const what = [`#${issue.number}`, isFontTopic(issue) ? "Font" : issue.glyph, issueTitle(issue)];
    const label = what.join(" · ");
    return el(
      "button",
      {
        class: `issue-link${issue.state === "resolved" ? " resolved" : ""} ${extraClass}`.trim(),
        title: `${label}${issue.state === "resolved" ? " (resolved)" : ""}`,
        onclick: () => this.goToIssue(issue),
      },
      [label]
    );
  }

  // "Mentioned in #15, #18": the way back.
  referencesRow(issue) {
    const numbers = this.mentionedIn(issue.number);
    if (!numbers.length) return null;
    return el("div", { class: "references" }, [
      "Mentioned in",
      ...numbers.map((number) => this.issueLinkElement(this.issue(number), "mentioned-in")),
    ]);
  }

  draftCard() {
    const draft = this.draft;
    if (draft.glyph === null) return this.fontDraftCard();
    return el("div", { class: "card draft" }, [
      el("div", { class: "card-header" }, [
        el("span", { class: "number" }, ["New comment"]),
        el("span", { class: "where", title: `${draft.glyph} · ${draft.source.name}` }, [
          `${draft.glyph} · ${draft.source.name}`,
        ]),
        el("button", { class: "icon", title: "Cancel", onclick: () => this.cancelDraft() }, ["×"]),
      ]),
      this.error ? el("div", { class: "error" }, [this.error]) : null,
      this.composeBox({
        role: "draft",
        glyph: draft.glyph,
        placeholder: `Comment on ${draft.glyph}…`,
        submitLabel: this.busy ? "Sending…" : "Comment",
        onSubmit: (text) => this.submitDraft(text),
        onCancel: () => this.cancelDraft(),
        first: true,
        initial: draft.text || "",
      }),
    ]);
  }

  // A new font topic: an optional title, then the first message.
  fontDraftCard() {
    const draft = this.draft;
    const title = el("input", {
      class: "title-input",
      placeholder: "Title (optional)",
      "aria-label": "Title",
      maxlength: 200,
    });
    title.value = draft.title || "";
    stopKeys(title);
    title.addEventListener("input", () => (draft.title = title.value));
    title.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this.focusCompose();
      } else if (event.key === "Escape") {
        event.preventDefault();
        this.cancelDraft();
      }
    });
    return el("div", { class: "card draft docked" }, [
      el("div", { class: "card-header" }, [
        el("span", { class: "number" }, ["New topic"]),
        el("span", { class: "where" }, [icon("typography"), "Font"]),
        el("button", { class: "icon", title: "Cancel", onclick: () => this.cancelDraft() }, ["×"]),
      ]),
      el("div", { class: "title-row new-title" }, [title]),
      this.error ? el("div", { class: "error" }, [this.error]) : null,
      this.composeBox({
        role: "draft",
        placeholder: "About the font: font info, naming, a decision…",
        submitLabel: this.busy ? "Sending…" : "Open topic",
        onSubmit: (text) => this.submitDraft(text),
        onCancel: () => this.cancelDraft(),
        first: true,
        initial: draft.text || "",
      }),
    ]);
  }

  issueCard(issue) {
    const resolved = issue.state === "resolved";
    const font = isFontTopic(issue);
    const header = el("div", { class: "card-header" }, [
      el("span", { class: "number" }, [`#${issue.number}`]),
      el(
        "span",
        {
          class: "where",
          title: font
            ? `About the font · on ${issue.branch}`
            : `${issue.glyph} · ${issue.source?.name || ""} · on ${issue.branch}`,
        },
        font ? [icon("typography"), "Font"] : [`${issue.glyph} · ${issue.source?.name || ""}`]
      ),
      resolved ? el("span", { class: "state" }, ["Resolved"]) : null,
      this.mayChangeState(issue)
        ? el(
            "button",
            {
              disabled: this.busy,
              title: resolved ? "Open this topic again" : "Mark this topic as resolved",
              onclick: () => this.setState(issue.number, resolved ? "open" : "resolved"),
            },
            [resolved ? "Reopen" : "Resolve"]
          )
        : null,
      el(
        "button",
        { class: "icon", title: "Copy a link to this comment", onclick: () => this.copyLink(issue) },
        [icon("link")]
      ),
      this.mayDeleteIssue(issue)
        ? el(
            "button",
            {
              class: "icon",
              title: "Delete this topic",
              disabled: this.busy,
              onclick: () => this.confirmDelete(issue),
            },
            [icon("trash")]
          )
        : null,
      el("button", { class: "icon", title: "Close", onclick: () => this.close() }, ["×"]),
    ]);
    const messages = el(
      "div",
      { class: "messages" },
      issue.messages.map((message) => this.messageElement(issue, message))
    );
    const note = issue.resolved
      ? el("div", { class: "message resolved-note" }, [
          el("span", { class: "when" }, [
            `Resolved by ${issue.resolved.by?.name || issue.resolved.by?.username || "?"} ${relativeTime(issue.resolved.at)}` +
              (issue.resolved.commit ? `, in version ${issue.resolved.commit.slice(0, 7)}` : ""),
          ]),
        ])
      : null;
    if (note) messages.append(note);
    const classes = `card${resolved ? " resolved" : ""}${font ? " docked" : ""}`;
    return el("div", { class: classes, dataset: { number: issue.number } }, [
      header,
      this.titleRow(issue),
      this.organizeRow(issue),
      this.versionRow(issue),
      this.referencesRow(issue),
      messages,
      this.error ? el("div", { class: "error" }, [this.error]) : null,
      this.can.comment
        ? this.composeBox({
            role: "reply",
            glyph: issue.glyph,
            placeholder: "Reply…",
            submitLabel: "Reply",
            onSubmit: (text) => this.reply(issue.number, text),
            onCancel: () => this.close(),
          })
        : null,
    ]);
  }

  // The title, when the topic has one (else its first message stands for
  // it); its author and the project's admins may give or change it.
  titleRow(issue) {
    const editable = this.mayRename(issue);
    if (this.renaming === issue.number && editable) {
      const input = el("input", {
        class: "title-input",
        placeholder: issue.messages?.[0]?.text?.slice(0, 80) || "Title",
        maxlength: 200,
      });
      input.value = issue.title || "";
      stopKeys(input);
      const save = () => this.rename(issue.number, input.value.trim() || null);
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          save();
        } else if (event.key === "Escape") {
          event.preventDefault();
          this.renaming = null;
          this.changed();
        }
      });
      requestAnimationFrame(() => input.focus());
      return el("div", { class: "title-row editing" }, [
        input,
        el("button", { class: "primary", disabled: this.busy, onclick: save }, ["Save"]),
        el("span", { class: "hint" }, ["empty: the first message"]),
      ]);
    }
    const startRenaming = () => {
      this.renaming = issue.number;
      this.changed();
    };
    if (!issue.title) {
      return editable
        ? el("div", { class: "title-row empty" }, [
            el("button", { class: "link add-title", onclick: startRenaming }, [
              icon("pencil"),
              " Add a title",
            ]),
          ])
        : null;
    }
    return el("div", { class: "title-row" }, [
      el("span", { class: "title" }, [issue.title]),
      editable
        ? el(
            "button",
            { class: "icon rename", title: "Change the title", onclick: startRenaming },
            [icon("pencil")]
          )
        : null,
    ]);
  }

  // Assigned to, labels: a line under the header. Editable by designers and
  // up; for the others, shown when set.
  organizeRow(issue) {
    const editable = this.can.organize && !this.busy;
    const labels = issue.labels || [];
    if (!editable && !issue.assignee && !labels.length) return null;
    const parts = [];
    if (editable) {
      const known = new Set(this.members.map((m) => m.username));
      const options = [
        el("option", { value: "" }, ["Nobody"]),
        ...this.members.map((m) =>
          el("option", { value: m.username, selected: issue.assignee?.username === m.username }, [
            m.name || m.username,
          ])
        ),
      ];
      if (issue.assignee && !known.has(issue.assignee.username)) {
        options.push(
          el("option", { value: issue.assignee.username, selected: true }, [
            issue.assignee.name || issue.assignee.username,
          ])
        );
      }
      parts.push(
        el("label", { class: "assignee" }, [
          "Assigned to ",
          el(
            "select",
            {
              class: "assignee-select",
              onchange: (event) =>
                this.organize(issue.number, { assignee: event.target.value || null }),
            },
            options
          ),
        ])
      );
    } else if (issue.assignee) {
      parts.push(
        el("span", { class: "assignee" }, [
          `Assigned to ${issue.assignee.name || issue.assignee.username}`,
        ])
      );
    }
    const chips = labels.map((label) =>
      el("span", { class: "label-chip" }, [
        label,
        editable
          ? el(
              "button",
              {
                class: "chip-remove",
                title: `Remove “${label}”`,
                onclick: () =>
                  this.organize(issue.number, { labels: labels.filter((l) => l !== label) }),
              },
              ["×"]
            )
          : null,
      ])
    );
    parts.push(el("span", { class: "labels" }, chips));
    if (editable) {
      const listId = `hive-labels-${issue.number}`;
      const input = el("input", {
        class: "label-input",
        placeholder: "+ label",
        list: listId,
        maxlength: 40,
      });
      stopKeys(input);
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && input.value.trim()) {
          event.preventDefault();
          this.organize(issue.number, { labels: [...labels, input.value.trim()] });
        }
      });
      input.addEventListener("change", () => {
        // A suggestion picked with the mouse.
        if (input.value.trim() && this.suggestedLabels(issue).includes(input.value.trim())) {
          this.organize(issue.number, { labels: [...labels, input.value.trim()] });
        }
      });
      parts.push(
        input,
        el(
          "datalist",
          { id: listId },
          this.suggestedLabels(issue)
            .filter((l) => !labels.some((mine) => mine.toLowerCase() === l.toLowerCase()))
            .map((l) => el("option", { value: l }))
        )
      );
    }
    return el("div", { class: "organize" }, parts);
  }

  // The project's labels, most used first (suggestions).
  allLabels() {
    const counts = new Map();
    for (const issue of this.issues) {
      for (const label of issue.labels || []) {
        counts.set(label, (counts.get(label) || 0) + 1);
      }
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([l]) => l);
  }

  // What the "+ label" field proposes for a topic: font topics also get the
  // labels that sort them, until the project has its own.
  suggestedLabels(issue) {
    const labels = this.allLabels();
    if (!isFontTopic(issue)) return labels;
    const known = new Set(labels.map((label) => label.toLowerCase()));
    return [...labels, ...FONT_TOPIC_LABELS.filter((label) => !known.has(label))];
  }

  versionRow(issue) {
    if (!issue.commit || isFontTopic(issue)) return null;
    const canShow = !!this.history?.showExternalVersion;
    return el("div", { class: "version" }, [
      el("span", { class: "when" }, [
        `Written on version ${issue.commit.slice(0, 7)}` +
          (issue.branch ? ` of ${issue.branch}` : ""),
      ]),
      canShow
        ? el(
            "button",
            {
              class: "link show-version",
              title: "Draw that version of the glyph on the canvas, to compare",
              onclick: () => this.showCommentedVersion(issue),
            },
            [icon("eye"), " Show"]
          )
        : null,
    ]);
  }

  confirmDelete(issue) {
    const others = issue.messages.length - 1;
    const text =
      `Delete #${issue.number}` + (others ? ` and its ${others} repl${others > 1 ? "ies" : "y"}?` : "?");
    if (window.confirm(text)) this.deleteIssue(issue.number);
  }

  messageElement(issue, message) {
    const author = message.author || {};
    const isEditing = this.editing?.number === issue.number && this.editing?.id === message.id;
    const actions = [];
    if (this.can.comment && this.isMine(message) && !isEditing) {
      actions.push(
        el("button", {
          class: "link",
          onclick: () => {
            this.editing = { number: issue.number, id: message.id };
            this.changed();
            this.focusCompose();
          },
        }, ["Edit"])
      );
    }
    if (this.mayDeleteMessage(issue, message)) {
      actions.push(
        el("button", {
          class: "link",
          onclick: () => this.deleteMessage(issue.number, message.id),
        }, ["Delete"])
      );
    }
    const body = isEditing
      ? this.composeBox({
          role: `edit-${message.id}`,
          glyph: issue.glyph,
          strokes: message.sketch?.strokes || [],
          placeholder: "Edit your message…",
          submitLabel: "Save",
          onSubmit: (text) => this.editMessage(issue.number, message.id, text),
          onCancel: () => {
            this.editing = null;
            if (this.sketch?.role === `edit-${message.id}`) this.dropSketch();
            this.changed();
          },
          first: true,
          initial: message.text,
        })
      : message.text
        ? this.textElement(message.text)
        : null;
    return el("div", { class: "message", dataset: { id: message.id } }, [
      el("div", { class: "meta" }, [
        el("span", {
          class: "avatar",
          style: `background:${avatarColor(author.username)}`,
          title: author.username || "",
        }, [initials(author)]),
        el("span", { class: "who" }, [author.name || author.username || "?"]),
        message.sketch
          ? el("span", { class: "sketch-mark", title: "With a sketch on the glyph" }, [icon("pencil")])
          : null,
        el("span", { class: "when", title: message.created || "" }, [
          relativeTime(message.created),
          message.edited
            ? el(
                "button",
                {
                  class: "link edited",
                  title: "See what it said before",
                  onclick: () => this.toggleEarlierVersions(issue.number, message.id),
                },
                [" · edited"]
              )
            : null,
        ]),
        actions.length ? el("span", { class: "actions" }, actions) : null,
      ]),
      body,
      this.earlierVersionsElement(issue.number, message),
    ]);
  }

  // --- what an edited message said before (from the topic's history) --------

  async toggleEarlierVersions(number, id) {
    const key = `${number}:${id}`;
    if (this.earlierShown === key) {
      this.earlierShown = null;
      this.changed();
      return;
    }
    this.earlierShown = key;
    this.earlier = { key, versions: null };
    this.changed();
    try {
      const response = await fetch(this.apiURL(`/${number}/history`));
      if (!response.ok) throw new Error(await response.text());
      const { history } = await response.json();
      if (this.earlier?.key === key) {
        this.earlier = { key, versions: earlierVersions(history, id) };
      }
    } catch (error) {
      if (this.earlier?.key === key) this.earlier = { key, versions: [], error: error.message };
    }
    this.changed();
  }

  earlierVersionsElement(number, message) {
    const key = `${number}:${message.id}`;
    if (this.earlierShown !== key) return null;
    const versions = this.earlier?.key === key ? this.earlier.versions : null;
    return el(
      "div",
      { class: "earlier" },
      versions === null
        ? ["Loading…"]
        : versions.length
          ? versions.map((v) =>
              el("div", { class: "earlier-version" }, [
                el("span", { class: "when" }, [
                  `until ${relativeTime(new Date(v.time * 1000).toISOString())}`,
                ]),
                el("div", { class: "text" }, [v.text]),
              ])
            )
          : [this.earlier?.error || "No earlier version found."]
    );
  }

  // A message at the bottom of the canvas; with an action, a button that
  // does it (and the message stays a little longer).
  toast(text, { label, action } = {}) {
    if (!this.overlayRoot) return;
    this.overlayRoot.querySelector(".toast")?.remove();
    const toast = el("div", { class: `toast${action ? " with-action" : ""}` }, [
      text,
      action
        ? el(
            "button",
            {
              class: "toast-action",
              onclick: () => {
                toast.remove();
                action();
              },
            },
            [label]
          )
        : null,
    ]);
    this.overlayRoot.append(toast);
    setTimeout(() => toast.remove(), action ? TOAST_MS * 3 : TOAST_MS);
  }

  // --- canvas events: pins answer the click whatever the tool -------------------------

  installCanvasListeners() {
    const canvas = this.editor.canvasController?.canvas;
    const container = canvas?.parentElement;
    if (!container) return;
    const local = (event) => {
      const rect = canvas.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    };
    // The red pen: pointer events (mouse, stylus, finger). preventDefault on
    // pointerdown also cancels the mouse events Fontra listens to.
    container.addEventListener(
      "pointerdown",
      (event) => {
        if (!this.sketch?.active || event.target !== canvas || event.button !== 0) return;
        event.preventDefault();
        event.stopPropagation();
        if (!this.startStroke(local(event))) return;
        const pointerId = event.pointerId;
        try {
          canvas.setPointerCapture?.(pointerId);
        } catch (error) {
          // synthetic events have no active pointer
        }
        const onMove = (e) => {
          if (e.pointerId === pointerId) this.continueStroke(local(e));
        };
        const onUp = (e) => {
          if (e.pointerId !== pointerId) return;
          window.removeEventListener("pointermove", onMove, true);
          window.removeEventListener("pointerup", onUp, true);
          window.removeEventListener("pointercancel", onUp, true);
          this.continueStroke(local(e));
          this.endStroke();
        };
        window.addEventListener("pointermove", onMove, true);
        window.addEventListener("pointerup", onUp, true);
        window.addEventListener("pointercancel", onUp, true);
      },
      true
    );
    // Capture: runs before Fontra's own listener on the canvas.
    container.addEventListener(
      "mousedown",
      (event) => {
        if (event.target !== canvas || event.button !== 0) return;
        if (this.sketch?.active) {
          // The pen is on: the canvas is for drawing, not for Fontra's tools.
          event.preventDefault();
          event.stopPropagation();
          return;
        }
        if (!this.layerVisible()) return;
        const hit = this.pinAt(local(event));
        if (!hit) return;
        event.preventDefault();
        event.stopPropagation();
        this.pressPin(hit, event, local);
      },
      true
    );
    // A click anywhere outside the post-it closes it (a draft with text
    // stays: nothing typed is lost). Clicks on the pins, and on the canvas
    // with the Comment tool, are handled above and by the tool.
    document.addEventListener(
      "mousedown",
      (event) => {
        if (this.openNumber === null && !this.draft) return;
        if (this.overlayHost && event.composedPath().includes(this.overlayHost)) return;
        if (event.target === canvas) {
          if (this.sketch?.active) return;
          if (this.editor.sceneController?.selectedTool === this.tool) return;
          if (this.layerVisible() && this.pinAt(local(event))) return;
        }
        if (this.draft) {
          if (!this.draft.text?.trim() && !this.draft.title?.trim()) this.cancelDraft();
          return;
        }
        this.close();
      },
      true
    );
    container.addEventListener("mousemove", (event) => {
      if (event.target === canvas && this.sketch?.active) {
        canvas.style.cursor = "crosshair";
        return;
      }
      if (event.target !== canvas || this.drag || !this.layerVisible()) return;
      if (this.pinAt(local(event))) canvas.style.cursor = "pointer";
    });
  }

  layerVisible() {
    const visible = this.editor.visualizationLayers?.visibleLayerIds;
    return !visible || visible.has(LAYER_ID);
  }

  // A press on a pin: a click opens (or closes) its post-it, a drag moves it.
  pressPin({ issue, positionedGlyph }, downEvent, local) {
    const start = local(downEvent);
    const canMove = this.mayMove(issue);
    const origin = { ...issue.point };
    const magnification = this.editor.canvasController?.magnification || 1;
    let dragging = false;
    const onMove = (event) => {
      const now = local(event);
      if (!dragging && Math.hypot(now.x - start.x, now.y - start.y) < DRAG_THRESHOLD) return;
      if (!canMove) return;
      dragging = true;
      this.drag = {
        number: issue.number,
        point: {
          x: Math.round(origin.x + (now.x - start.x) / magnification),
          y: Math.round(origin.y - (now.y - start.y) / magnification),
        },
      };
      this.editor.canvasController?.canvas && (this.editor.canvasController.canvas.style.cursor = "grabbing");
      this.changed();
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove, true);
      window.removeEventListener("mouseup", onUp, true);
      if (dragging && this.drag) {
        const point = this.drag.point;
        issue.point = point; // shown where it was dropped while the server answers
        this.drag = null;
        this.move(issue.number, point);
      } else if (this.openNumber === issue.number) {
        this.close();
      } else {
        this.open(issue.number);
      }
    };
    window.addEventListener("mousemove", onMove, true);
    window.addEventListener("mouseup", onUp, true);
  }

  // --- the tool --------------------------------------------------------------------

  installTool() {
    if (typeof this.editor.addEditTool !== "function" || this.editor.tools?.[TOOL_ID]) return;
    this.tool = new HiveCommentTool(this);
    this.editor.addEditTool(this.tool);
    const button = document.querySelector(`[data-tool="${TOOL_ID}"]`);
    if (button) {
      button.title = "Comment (Fontra Hive): click in the glyph to pin a comment";
      // Fontra creates tool buttons "selected" and relies on the
      // setSelectedTool() that follows its own initTools(); a tool added
      // later must clear it, or it looks selected next to the real one.
      button.classList.toggle("selected", this.editor.selectedToolIdentifier === TOOL_ID);
    }
  }

  // A click with the Comment tool, in canvas coordinates (glyph space of the scene).
  clickWithTool(scenePoint) {
    const model = this.sceneModel;
    const positionedGlyph = model?.getSelectedPositionedGlyph?.();
    const editing = model?.selectedGlyph?.isEditing ?? this.editor.sceneSettings?.selectedGlyph?.isEditing;
    if (!positionedGlyph || !editing) return false; // let Fontra select a glyph
    const advance = positionedGlyph.glyph?.xAdvance ?? Infinity;
    const x = scenePoint.x - positionedGlyph.x;
    const y = scenePoint.y - positionedGlyph.y;
    const margin = Math.max(50, advance * 0.15);
    if (x < -margin || x > advance + margin) {
      // Over another glyph of the line: let Fontra select it first.
      if (this.positionedGlyphs().some((g) => g !== positionedGlyph &&
          scenePoint.x >= g.x && scenePoint.x <= g.x + (g.glyph?.xAdvance ?? 0))) {
        return false;
      }
    }
    if (this.draft?.glyph === null) return true; // a font topic is being written
    if (this.openNumber !== null) {
      this.close();
      return true;
    }
    if (!this.can.comment) {
      this.toast(this.loaded ? "Your role on this project cannot comment." : "Loading comments…");
      return true;
    }
    const point = { x: Math.round(x), y: Math.round(y) };
    const source = sourceOf(positionedGlyph.glyph);
    if (!source) {
      // Like Fontra when one tries to edit there: offer the nearest source,
      // then start the comment at the same point.
      const glyphName = positionedGlyph.glyphName;
      this.toast("Comments are pinned to a source, and this is not one.", {
        label: "Go to the nearest source",
        action: async () => {
          const onSource = await this.goToNearestSource(glyphName);
          if (onSource) this.startDraft(glyphName, onSource, point);
        },
      });
      return true;
    }
    this.startDraft(positionedGlyph.glyphName, source, point);
    return true;
  }

  // Fontra's own "Go to nearest source", then wait until the glyph shown is
  // that source's. Its source ({layer, name, location}), or null.
  async goToNearestSource(glyphName) {
    try {
      await this.editor.goToNearestSource?.();
    } catch (error) {
      return null;
    }
    for (let i = 0; i < 30; i++) {
      const positioned = this.sceneModel?.getSelectedPositionedGlyph?.();
      const source = positioned?.glyphName === glyphName ? sourceOf(positioned.glyph) : null;
      if (source) return source;
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    return null;
  }

  // --- going to a topic from the list ---------------------------------------------------

  async show(issue) {
    if (isFontTopic(issue)) {
      this.open(issue.number); // no place to go to
      return;
    }
    const sceneSettings = this.editor.sceneController?.sceneSettings;
    const model = this.sceneModel;
    if (!sceneSettings || !model) {
      this.open(issue.number);
      return;
    }
    // Select the glyph if it is on the canvas; else offer to add it at the
    // end of the text (nothing typed there is replaced).
    const selected = model.getSelectedPositionedGlyph?.();
    if (selected?.glyphName !== issue.glyph) {
      const found = this.findOnCanvas(issue.glyph);
      if (found) {
        sceneSettings.selectedGlyph = { ...found, isEditing: true };
      } else {
        const glyphMap = this.editor.fontController?.glyphMap;
        if (glyphMap && !(issue.glyph in glyphMap)) {
          this.toast(`${issue.glyph} is not in the font any more.`);
          return;
        }
        this.toast(`${issue.glyph} is not on the canvas.`, {
          label: `Add ${issue.glyph} and show #${issue.number}`,
          action: async () => {
            if (await this.appendToText(issue.glyph)) this.show(issue);
          },
        });
        return;
      }
    }
    await this.goToSourceOf(issue);
    this.open(issue.number);
    requestAnimationFrame(() => this.centerOn(issue));
  }

  // Go to the source a topic was written on (its glyph being the selected one).
  async goToSourceOf(issue) {
    try {
      const varGlyph = await this.sceneModel?.getSelectedVariableGlyphController?.();
      const index = varGlyph?.sources?.findIndex((s) => s.layerName === issue.source?.layer);
      if (index !== undefined && index >= 0) {
        await this.editor.sceneController.setLocationFromSourceIndex?.(index);
      }
    } catch (error) {
      // the glyph may be gone: show the comment anyway
    }
  }

  // Where a glyph is on the canvas: {lineIndex, glyphIndex}, the last
  // occurrence (a glyph just added is at the end), or null.
  findOnCanvas(glyphName) {
    let found = null;
    (this.sceneModel?.positionedLines || []).forEach((line, lineIndex) =>
      (line.glyphs || []).forEach((g, glyphIndex) => {
        if (g.glyphName === glyphName) found = { lineIndex, glyphIndex };
      })
    );
    return found;
  }

  // Add a glyph at the end of the text shown on the canvas, and wait for it
  // to be laid out.
  async appendToText(glyphName) {
    const controller = this.editor.sceneController;
    const sceneSettings = controller?.sceneSettings;
    if (!sceneSettings) return false;
    const info = controller.glyphInfoFromGlyphName?.(glyphName) || { glyphName };
    const lines = (sceneSettings.characterLines || []).map((line) => [...line]);
    if (!lines.length) lines.push([]);
    lines[lines.length - 1].push(info);
    const laidOut = controller.sceneSettingsController?.waitForKeyChange?.(
      "positionedLines",
      false,
      2000
    );
    sceneSettings.characterLines = lines;
    await laidOut;
    for (let i = 0; i < 20 && !this.findOnCanvas(glyphName); i++) {
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    return !!this.findOnCanvas(glyphName);
  }

  // Off a page without an editor.
  dispose() {
    this.stopPolling();
    this.listeners.clear();
    this.overlayHost?.remove();
    this.overlayRoot = null;
    this.cardElement = null;
  }

  centerOn(issue) {
    const canvas = this.editor.canvasController;
    const positionedGlyph = this.positionedGlyphFor(issue.glyph);
    if (!canvas?.canvasPoint || !positionedGlyph) return;
    const screen = this.screenPoint(positionedGlyph, issue.point);
    const width = canvas.canvasWidth ?? canvas.canvas?.clientWidth;
    const height = canvas.canvasHeight ?? canvas.canvas?.clientHeight;
    if (!screen || !width || !height) return;
    const margin = 60;
    if (screen.x > margin && screen.x < width - 340 && screen.y > margin && screen.y < height - margin) {
      return; // already well in view
    }
    canvas.origin.x += width / 2 - 150 - screen.x;
    canvas.origin.y += height / 2 - screen.y;
    canvas.requestUpdate();
  }
}

function drawPin(context, pin, magnification, colors) {
  const r = PIN_RADIUS / magnification;
  const lift = PIN_LIFT / magnification;
  const { x, y } = pin.point;
  context.save();
  if (pin.pale) context.globalAlpha = PALE_ALPHA;
  // Tail from the circle to the point it marks.
  context.beginPath();
  context.moveTo(x, y);
  context.lineTo(x - r * 0.55, y + lift - r * 0.6);
  context.lineTo(x + r * 0.55, y + lift - r * 0.6);
  context.closePath();
  context.fillStyle = pin.color;
  context.fill();
  context.beginPath();
  context.arc(x, y + lift, r, 0, 2 * Math.PI);
  context.fill();
  if (pin.current) {
    context.lineWidth = 2 / magnification;
    context.strokeStyle = colors.ring;
    context.stroke();
  }
  // The number, upright in screen pixels (the canvas is y-up in glyph units).
  context.translate(x, y + lift);
  context.scale(1 / magnification, -1 / magnification);
  context.fillStyle = colors.text;
  const label = pin.label.length > 3 ? "…" : pin.label;
  context.font = `bold ${label.length > 2 ? 9 : 11}px fontra-ui-regular, sans-serif`;
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.fillText(label, 0, 0.5);
  context.restore();
}

// --- the Comment edit tool ------------------------------------------------------------

class HiveCommentTool {
  identifier = TOOL_ID;

  constructor(comments) {
    this.comments = comments;
    this.editor = comments.editor;
    this.iconPath = `${comments.pluginPath}/comment-tool.svg`;
    this.isActive = false;
  }

  get canvasController() {
    return this.editor.canvasController;
  }

  setCursor() {
    if (this.canvasController?.canvas) this.canvasController.canvas.style.cursor = "crosshair";
  }

  activate() {
    this.isActive = true;
    this.setCursor();
  }

  deactivate() {
    this.isActive = false;
  }

  handleHover(event) {
    this.setCursor();
  }

  handleKeyDown(event) {
    if (event.key === "Escape") {
      if (this.comments.draft) this.comments.cancelDraft();
      else if (this.comments.openNumber !== null) this.comments.close();
    }
  }

  getContextMenuItems() {
    return [];
  }

  async handleDrag(eventStream, initialEvent) {
    const scenePoint = this.canvasController.localPoint(initialEvent);
    if (this.comments.clickWithTool(scenePoint)) {
      // Swallow the rest of this press.
      for await (const event of eventStream) {
        // nothing
      }
      return;
    }
    // Not for a comment: select glyphs like the pointer tool does.
    await this.editor.tools?.["pointer-tool"]?.handleDrag(eventStream, initialEvent);
  }
}

// --- the Comments sidebar panel --------------------------------------------------------------

export function mentionedInText(numbers) {
  return numbers.length ? `mentioned in ${numbers.map((n) => `#${n}`).join(", ")}` : null;
}

export class HiveCommentsPanel extends HTMLElement {
  identifier = "hive-comments";
  iconPath = "/hive/plugin/comments.svg";

  constructor(comments) {
    super();
    this.comments = comments;
    this.visible = false;
    this.folded = new Set(); // the sections of the list folded by hand
    const shadow = this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = PANEL_STYLES;
    this.titleElement = el("span", { class: "title" }, ["Comments"]);
    this.subtitleElement = el("span", { class: "subtitle" });
    this.resolvedToggle = el("input", {
      type: "checkbox",
      onchange: () => {
        comments.showResolved = this.resolvedToggle.checked;
        comments.changed();
      },
    });
    this.newTopicButton = el(
      "button",
      {
        class: "new-topic",
        title: "Open a topic about the font: font info, naming, a decision…",
        hidden: true,
        onclick: () => comments.startFontTopic(),
      },
      ["New topic"]
    );
    const page = commentsPageLink(comments.projectName);
    this.seeAllLink = page
      ? el(
          "a",
          {
            class: "see-all",
            href: page,
            target: COMMENTS_TAB_PREFIX + comments.projectName, // one tab, reused
            title: "All the comments of this project, on its page",
          },
          ["See all comments"]
        )
      : null;
    this.layerButton = el(
      "button",
      {
        class: "layer-toggle",
        title: "Show comments on the canvas",
        "aria-label": "Show comments on the canvas",
        onclick: () => comments.toggleLayer(),
      },
      [icon("eye")]
    );
    this.hintElement = el("div", { class: "hint" });
    this.listElement = el("div", { class: "list" });
    shadow.append(
      style,
      el("div", { class: "panel" }, [
        el("div", { class: "header" }, [
          this.titleElement,
          this.subtitleElement,
          el("label", { title: "Show resolved comments on the canvas too" }, [
            this.resolvedToggle,
            " Resolved",
          ]),
          this.layerButton,
        ]),
        el("div", { class: "panel-actions" }, [this.newTopicButton, this.seeAllLink]),
        this.hintElement,
        this.listElement,
      ])
    );
    comments.listeners.add(() => {
      if (this.visible) this.render();
    });
  }

  async toggle(on) {
    this.visible = on;
    if (on) {
      this.render();
      this.comments.refresh();
    }
  }

  renderLayerButton() {
    const shown = this.comments.layerVisible();
    const name = shown ? "eye" : "eye-off";
    if (this.layerButton.dataset.icon !== name) {
      this.layerButton.replaceChildren(icon(name));
      this.layerButton.dataset.icon = name;
    }
    this.layerButton.setAttribute("aria-pressed", String(shown));
    this.layerButton.classList.toggle("off", !shown);
  }

  render() {
    const comments = this.comments;
    const glyphName = comments.selectedGlyphName;
    this.renderLayerButton();
    this.resolvedToggle.checked = comments.showResolved;
    this.newTopicButton.hidden = !comments.can.comment;
    const issues = glyphName ? comments.issuesOf(glyphName) : comments.issues;
    this.subtitleElement.textContent = glyphName ? glyphName : "whole project";
    this.hintElement.textContent = !comments.loaded
      ? "Loading…"
      : !comments.can.comment
        ? issues.length
          ? ""
          : glyphName
            ? "No comments on this glyph."
            : "No comments yet."
        : issues.length
          ? ""
          : glyphName
            ? "No comments on this glyph. With the Comment tool, click in the glyph to add one."
            : "No comments yet. Select a glyph and use the Comment tool to add one.";
    const isOpen = (issue) => issue.state === "open";
    const fontTopics = comments.fontIssues();
    const onGlyphs = issues.filter((issue) => !isFontTopic(issue));
    const rows = [
      // The font's topics concern everyone: first, whatever the glyph.
      this.section("font-topics", "Font", [
        ...fontTopics.filter(isOpen),
        ...fontTopics.filter((issue) => !isOpen(issue)),
      ]),
      this.section("glyph-topics", "Glyph", onGlyphs.filter(isOpen), !glyphName),
      this.section("resolved-topics", "Resolved", onGlyphs.filter((i) => !isOpen(i)), !glyphName),
    ].filter(Boolean);
    if (comments.can.moderate && comments.deletedVersion !== comments.dataVersion) {
      comments.deletedVersion = comments.dataVersion; // one request per change
      comments.loadDeleted();
    }
    const deleted = (comments.deletedTopics || []).filter(
      (d) => !glyphName || d.issue?.glyph === glyphName
    );
    if (comments.can.moderate && deleted.length) {
      rows.push(
        el("details", { class: "deleted" }, [
          el("summary", { class: "group-title" }, [`Deleted (${deleted.length})`]),
          ...deleted.map((d) =>
            el("div", { class: "issue deleted-issue", dataset: { number: d.number } }, [
              el("span", { class: "badge" }, [String(d.number)]),
              el("span", { class: "text" }, [issueTitle(d.issue || {})]),
              el("span", { class: "meta" }, [
                [
                  glyphName ? null : (d.issue?.glyph ?? "Font"),
                  `deleted by ${d.deletedBy} ${relativeTime(new Date(d.deletedAt * 1000).toISOString())}`,
                ]
                  .filter(Boolean)
                  .join(" · "),
                " ",
                el(
                  "button",
                  {
                    class: "restore-deleted",
                    onclick: (event) => {
                      event.stopPropagation();
                      comments.restoreDeleted(d.number);
                    },
                  },
                  ["Restore"]
                ),
              ]),
            ])
          ),
        ])
      );
    }
    const deletedOpen = this.listElement.querySelector("details.deleted")?.open;
    this.listElement.replaceChildren(...rows);
    if (deletedOpen) {
      const details = this.listElement.querySelector("details.deleted");
      if (details) details.open = true;
    }
    // The topic being read stays in view.
    const current = this.listElement.querySelector("details.topics .issue.current");
    if (current) current.closest("details").open = true;
  }

  // A part of the list: unfolded, until folded by hand. Nothing without topics.
  section(name, title, issues, withGlyph = false) {
    if (!issues.length) return null;
    const details = el(
      "details",
      { class: `topics ${name}`, open: !this.folded.has(name) },
      [
        el("summary", { class: "group-title" }, [`${title} (${issues.length})`]),
        ...issues.map((issue) => this.row(issue, withGlyph)),
      ]
    );
    details.addEventListener("toggle", () => {
      if (details.open) this.folded.delete(name);
      else this.folded.add(name);
    });
    return details;
  }

  row(issue, withGlyph) {
    const first = issue.messages[0] || {};
    const replies = issue.messages.length - 1;
    const font = isFontTopic(issue);
    const mentioned = mentionedInText(this.comments.mentionedIn(issue.number));
    const meta = [
      withGlyph ? (font ? "Font" : issue.glyph) : null,
      issue.source?.name,
      first.author?.name || first.author?.username,
      relativeTime(issue.created),
      replies ? `${replies} repl${replies > 1 ? "ies" : "y"}` : null,
      issue.assignee ? `→ ${issue.assignee.name || issue.assignee.username}` : null,
      ...(issue.labels || []),
    ]
      .filter(Boolean)
      .join(" · ");
    return el(
      "div",
      {
        class: `issue ${issue.state}${issue.number === this.comments.openNumber ? " current" : ""}`,
        dataset: { number: issue.number },
        title: issue.title ? `${issue.title}\n\n${first.text || ""}` : first.text || "",
        onclick: () => this.comments.show(issue),
      },
      [
        el("span", { class: "badge" }, [String(issue.number)]),
        el("span", { class: "text" }, [font ? icon("typography") : null, issueTitle(issue)]),
        el("span", { class: "meta" }, [meta]),
        mentioned ? el("span", { class: "meta mentioned" }, [mentioned]) : null,
      ]
    );
  }
}

if (!customElements.get("hive-comments-panel")) {
  customElements.define("hive-comments-panel", HiveCommentsPanel);
}

// The card of the font topics on a page without an editor (the project's
// comments page): it stays docked at the top right of the window. ``take()``
// gives it what GET …/comments answered; it then keeps up by itself.
export function mountTopics(projectName, { issue = null } = {}) {
  const comments = new HiveComments({ projectIdentifier: projectName });
  comments.withoutEditor = true;
  comments.pendingIssue = issue;
  comments.installOverlay(document.body);
  // Below the page's header, at the bottom right, away from the page's own
  // buttons; ":host" still lets clicks through around the card.
  comments.overlayHost.style.cssText =
    "position:fixed;inset:60px 0 0 0;z-index:20;--dock-top:auto;--dock-bottom:16px;--dock-right:16px";
  comments.startPolling();
  return comments;
}

export function initComments(editor, pluginPath) {
  const comments = new HiveComments(editor, pluginPath);
  comments.install();
  window.hiveComments = comments; // a notification goes to its topic from here
  const panel = new HiveCommentsPanel(comments);
  panel.iconPath = `${pluginPath}/comments.svg`;
  editor.addSidebarPanel?.(panel, "right");
  nameSidebarTab(panel.identifier);
  return { comments, panel };
}
