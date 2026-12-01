// "Only…" in the merge dialog (views/hive-views.js, openMergeDialog): take a
// part of a branch, at the scale of a CJK font (R2d, session 4).
//
// - a preset (GET merge-presets; its selection from merge-preview?preset=)
//   or rules, with exceptions, edited here; a sentence that says the
//   selection, the numbers of each area, with the domain of R2c in red when
//   it is closed to the person; Save as preset…;
// - a grid of the changed glyphs, grouped by Unicode block or glyph set, a
//   three-state box per group and per glyph; virtualized: only the cells in
//   view exist, drawn on demand (client/plugin/versionglyph.js), each version
//   loaded once per commit; a click shows the branch's version and the
//   target's side by side;
// - what travels with the selection (mergeselect.dependencies), what is
//   signalled, and what blocks (POST merge, dryRun), asked once the
//   selection is still;
// - the conflicts of the units chosen only: one side everywhere, by group,
//   or one by one;
// - the button, which says what it does, and why it cannot;
// - what is taken beyond the glyph, area by area, in words (the server's
//   fontdiff.py: its sentences, and its detail as Font history shows it,
//   plugin/fonthistory.js), then the glyphs; a block that takes nothing
//   folds into one line (R2d, the dialog's retouches).
//
// The selection is resolved in a worker (merge/mergeworker.js) with the
// server's rules (merge/mergeselect.js): the page never waits for it.
// Names of glyphs, presets, files and lists, and the fields and values of
// the font, are text written by people: always put in as text, never as
// HTML.
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.

import {
  MAX_PATTERN_LENGTH,
  MAX_RULES,
  compareNames,
  loadUnicodeBlocks,
  resolve,
} from "./mergeselect.js";
import { computeSelection, prepareCatalog } from "./mergeworker.js";
import { changeSection, detailStyles, summaryBlock } from "../plugin/fonthistory.js";

// The grid's cells (as Fontra's overview: a glyph over its name).
export const CELL_WIDTH = 74;
export const CELL_HEIGHT = 86;
export const HEADER_HEIGHT = 32;
const GAP = 4;
// Rows drawn beyond the visible ones, above and below.
const BUFFER_ROWS = 2;
// Thumbnails drawn at once (each may ask the server for a glyph).
const DRAWS_AT_ONCE = 6;
// The selection is still for this long: ask the server what the merge would do.
export const DRY_RUN_DELAY_MS = 700;
// Typing in a rule: resolve after this pause.
const TYPING_DELAY_MS = 150;
const CONFLICTS_PAGE = 20;
// A pasted list larger than this is saved in a preset as a file.
const LIST_AS_FILE_BYTES = 64 * 1024;

const RULE_TYPES = [
  ["glyphSet", "Glyph set"],
  ["unicode", "Unicode block or range"],
  ["list", "Pasted list"],
  ["pattern", "Name pattern"],
  ["status", "Source status"],
  ["source", "Source"],
  ["author", "Changed by"],
  ["period", "Changed between"],
  ["area", "Beyond the glyph"],
  ["everything", "Everything"],
];

export const AREA_LABELS = {
  glyphs: "Glyphs",
  kerning: "Kerning",
  fontInfo: "Font info",
  axesAndSources: "Axes and sources",
  features: "Features",
  statusDefinitions: "Development status",
  pluginData: "Plug-in data",
  glyphInfo: "Glyph info",
  other: "Other files",
};
const AREA_WORDS = {
  kerning: "kerning",
  fontInfo: "font info",
  axesAndSources: "axes and sources",
  features: "features",
  statusDefinitions: "development status",
  pluginData: "plug-in data",
  glyphInfo: "glyph info",
  other: "other files",
};
// Each area in its domain (fontdiff.AREAS, writedomains): what R2c guards.
export const AREA_DOMAINS = {
  glyphs: "edit",
  glyphInfo: "edit",
  other: "edit",
  kerning: "kerning",
  pluginData: "plugindata",
  fontInfo: "fontsettings",
  axesAndSources: "fontsettings",
  features: "fontsettings",
  statusDefinitions: "fontsettings",
};
const DOMAIN_LABELS = {
  edit: "Glyphs",
  fontsettings: "Font settings",
  kerning: "Kerning",
  plugindata: "Plug-in data",
};
// The areas beyond the glyph (mergeunits.unit_area), in the order of the
// dialog's block.
export const BEYOND_AREAS = [
  "fontInfo",
  "axesAndSources",
  "features",
  "statusDefinitions",
  "kerning",
  "pluginData",
  "glyphInfo",
  "other",
];
// The areas of fontdiff.py (its sentences and its detail) in each area of
// a merge: what Font info's panels and "Restore…" group the same way
// (fonthistory.RESTORE_PARTS), the font's own custom data with the font info.
export const FONTDIFF_AREAS = {
  fontInfo: ["fontInfo", "customData"],
  axesAndSources: ["axes", "mappings", "sources"],
  features: ["features", "conditionalSubstitutions"],
  statusDefinitions: ["statusDefinitions"],
  kerning: ["kerning"],
  pluginData: ["pluginData"],
  glyphInfo: ["glyphInfo"],
};
export function mergeAreaOf(fontdiffArea) {
  for (const [area, areas] of Object.entries(FONTDIFF_AREAS)) if (areas.includes(fontdiffArea)) return area;
  return null;
}
// Field names said in the sentence, before "and N more".
const FIELDS_IN_SENTENCE = 3;
// Fontra's development status, when the font has not defined its own.
const DEFAULT_STATUSES = [
  { value: 0, label: "In progress", color: [1, 0, 0, 1] },
  { value: 1, label: "Checking-1", color: [1, 0.5, 0, 1] },
  { value: 2, label: "Checking-2", color: [1, 1, 0, 1] },
  { value: 3, label: "Checking-3", color: [0, 0.5, 1, 1] },
  { value: 4, label: "Validated", color: [0, 1, 0.5, 1] },
];
const NO_CODE_POINT = "Without a code point";
const IN_NO_GLYPH_SET = "In no glyph set";

const number = (n) => Number(n || 0).toLocaleString("en-US");
const plural = (n, one, many = `${one}s`) => `${number(n)} ${n === 1 ? one : many}`;
const clone = (value) => JSON.parse(JSON.stringify(value));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// The heavy routes (merge-preview, merge, merge-presets, glyph-outline)
// share a person's two places in the server's history work (HistoryWork,
// PER_PERSON): beyond, 429 and Retry-After. Asked again, quietly.
const RETRIES = 40;

function wait(ms, signal) {
  return new Promise((resolveWait, rejectWait) => {
    const timer = setTimeout(resolveWait, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(timer);
      rejectWait(new DOMException("Aborted", "AbortError"));
    });
  });
}

export async function hiveFetch(url, options = {}) {
  for (let attempt = 0; ; attempt++) {
    const response = await fetch(url, { credentials: "same-origin", ...options });
    if (response.status !== 429 || attempt >= RETRIES) return response;
    const seconds = Math.min(5, Math.max(0.2, Number(response.headers.get("Retry-After")) || 1));
    await wait(seconds * 1000 * (0.75 + Math.random() / 2), options.signal);
  }
}

async function getJSON(url, options = {}) {
  const response = await hiveFetch(url, options);
  if (!response.ok) {
    const error = new Error(`${response.status} ${(await response.text()) || response.statusText}`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

export function emptySelection() {
  return { version: 1, include: [], exclude: [], add: [], remove: [] };
}

// "a, b and c"
function andList(words) {
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

// The Unicode block of a code point (the table of unicode-blocks.json).
export function blockOf(cp, blocks) {
  let lo = 0;
  let hi = blocks.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const [first, last, name] = blocks[mid];
    if (cp < first) hi = mid - 1;
    else if (cp > last) lo = mid + 1;
    else return name;
  }
  return null;
}

// The changed glyphs of a catalog (those with a glyph or source unit), in
// groups: by Unicode block (in the order of the blocks) or by glyph set
// (in the order of the sets; a glyph in the first that has it).
export function groupGlyphs(catalog, by, { blocks = [], glyphSets = [] } = {}) {
  const changed = new Set();
  for (const unit of catalog.units || []) {
    if (unit.key[0] === "glyph" || unit.key[0] === "source") changed.add(unit.key[1]);
  }
  const names = [...changed].sort(compareNames);
  const groups = new Map();
  const put = (key, rule, name, order) => {
    if (!groups.has(key)) groups.set(key, { key, rule, names: [], order });
    groups.get(key).names.push(name);
  };
  if (by === "glyphSet") {
    const sets = glyphSets.map((s) => [s, new Set(s.glyphs)]);
    for (const name of names) {
      const found = sets.findIndex(([, members]) => members.has(name));
      if (found === -1) put(IN_NO_GLYPH_SET, null, name, Infinity);
      else {
        const set = sets[found][0];
        put(set.name, { type: "glyphSet", name: set.name, glyphs: set.glyphs }, name, found);
      }
    }
  } else {
    const order = new Map(blocks.map((b, i) => [b[2], i]));
    for (const name of names) {
      const glyph = (catalog.glyphs || {})[name] || {};
      const cps = glyph.codePoints?.length ? glyph.codePoints : (catalog.glyphMap || {})[name] || [];
      const block = cps.length ? blockOf(cps[0], blocks) : null;
      if (block) put(block, { type: "unicode", block }, name, order.get(block));
      else put(NO_CODE_POINT, null, name, Infinity);
    }
  }
  return [...groups.values()].sort((a, b) => a.order - b.order || a.key.localeCompare(b.key));
}

// The rows of the grid: a header per group, then its glyphs in rows of
// `columns`; each with its top and height (pixels).
export function layoutRows(groups, columns, closed = new Set()) {
  const rows = [];
  let top = 0;
  for (const group of groups) {
    rows.push({ type: "header", group, top, height: HEADER_HEIGHT });
    top += HEADER_HEIGHT;
    if (closed.has(group.key)) continue;
    for (let i = 0; i < group.names.length; i += columns) {
      rows.push({ type: "cells", group, names: group.names.slice(i, i + columns), top, height: CELL_HEIGHT + GAP });
      top += CELL_HEIGHT + GAP;
    }
  }
  return { rows, height: top };
}

// The rows that meet [top, bottom].
export function visibleRows(rows, top, bottom) {
  let lo = 0;
  let hi = rows.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (rows[mid].top + rows[mid].height <= top) lo = mid + 1;
    else hi = mid;
  }
  const found = [];
  for (let i = lo; i < rows.length && rows[i].top < bottom; i++) found.push(i);
  return found;
}

// The selection in words, for the sentence at the head: all that will be
// taken, glyphs and areas, then what is not. "Takes 312 of 1,480 changed
// glyphs · kerning of these glyphs · no font info"; "Takes font info
// (family name, version) · no glyphs · no kerning". ``fields``: area ->
// the names of the fields the branch changed (font-diff), said in brackets.
// Nothing taken: what the branch changed.
export function selectionSentence(selection, result, areaTotals, { fields = {}, from = "the branch" } = {}) {
  const taken = [];
  const left = [];
  const counts = result.counts;
  const areas = counts.areas || {};
  const rules = selection.include || [];
  const of = (area) => rules.some((r) => r.type === "area" && r.area === area && r.of === "selectedGlyphs");
  const whole = (area) => rules.some((r) => (r.type === "area" && r.area === area && !r.of) || r.type === "everything");
  if (counts.glyphs) taken.push(`${number(counts.glyphs)} of ${plural(counts.changedGlyphs, "changed glyph")}`);
  else if (counts.changedGlyphs) left.push("no glyphs");
  for (const key of BEYOND_AREAS) {
    const total = areaTotals[key] || 0;
    if (!total) continue;
    const words = AREA_WORDS[key];
    const n = areas[key] || 0;
    if (key === "glyphInfo") {
      // The glyph info chosen by a rule (what travels with new glyphs is
      // said under "What goes with it").
      if (n && of(key)) taken.push("glyph info of these glyphs");
      else if (n && whole(key)) taken.push("all the glyph info");
      continue;
    }
    if (key === "other") {
      if (n) taken.push(plural(n, "other file"));
      continue;
    }
    if (!n) {
      left.push(`no ${words}`);
      continue;
    }
    if (of(key)) {
      taken.push(`${words} of these glyphs`);
      continue;
    }
    if (n < total && !whole(key)) {
      taken.push(`${words}: ${number(n)} of ${number(total)} changes`);
      continue;
    }
    const names = [...new Set(fields[key] || [])];
    if (key === "kerning" || key === "pluginData" || !names.length) {
      taken.push(key === "kerning" || key === "pluginData" ? `all the ${words}` : words);
      continue;
    }
    const more = names.length - FIELDS_IN_SENTENCE;
    const shown = names.slice(0, FIELDS_IN_SENTENCE);
    taken.push(`${words} (${shown.join(", ")}${more > 0 ? ` and ${more} more` : ""})`);
  }
  if (!taken.length) {
    const changed = [];
    if (counts.changedGlyphs) changed.push(plural(counts.changedGlyphs, "glyph"));
    for (const key of BEYOND_AREAS) {
      if (key === "glyphInfo" || !areaTotals[key]) continue;
      changed.push(key === "other" ? plural(areaTotals[key], "other file") : AREA_WORDS[key]);
    }
    return changed.length ? `Nothing taken yet: ${from} changed ${andList(changed)}` : "Nothing taken yet";
  }
  return [`Takes ${taken[0]}`, ...taken.slice(1), ...left].join(" · ");
}

// Why there is nothing to take, for the button: nothing chosen, or the
// areas asked that the branch did not change, or rules that match nothing.
export function nothingToTake(selection, areaTotals, from) {
  const include = selection.include || [];
  if (!include.length && !(selection.add || []).length) {
    return "Nothing chosen: a preset, a rule, or glyphs in the grid.";
  }
  const unchanged = (r) => r.type === "area" && !areaTotals[r.area];
  if (include.length && include.every(unchanged) && !(selection.add || []).length) {
    const words = [...new Set(include.map((r) => AREA_WORDS[r.area] || (r.area === "glyphs" ? "glyphs" : String(r.area))))];
    return `${from} changed ${andList(words.map((w) => `no ${w}`))}: nothing to take.`;
  }
  return `Nothing on ${from} matches what is chosen: nothing to take.`;
}

// A selection with an area taken whole (`on`) or left out: the box of an
// area beyond the glyph. Taken: its exceptions go, a rule takes it whole
// (unless "Everything" does). Left out: its rules go, and an exception
// when "Everything" would still take it.
export function toggleArea(selection, area, on) {
  const next = clone(selection);
  const isArea = (r) => r.type === "area" && r.area === area;
  const everything = (r) => r.type === "everything";
  if (on) {
    next.exclude = next.exclude.filter((r) => !isArea(r));
    next.include = next.include.filter((r) => !(isArea(r) && r.of));
    if (!next.include.some((r) => isArea(r) || everything(r))) next.include.push({ type: "area", area });
  } else {
    next.include = next.include.filter((r) => !isArea(r));
    if (next.include.some(everything) && !next.exclude.some(isArea)) next.exclude.push({ type: "area", area });
  }
  return next;
}

// What the button says: "Merge 312 glyphs and kerning into main".
export function mergeLabel(result, { from, into, take = false }) {
  const counts = result.counts;
  const beyond = Object.keys(counts.areas || {})
    .filter((area) => area !== "glyphs" && area !== "glyphInfo" && counts.areas[area])
    .map((area) => AREA_WORDS[area] || area);
  const what = [];
  if (counts.glyphs) what.push(plural(counts.glyphs, "glyph"));
  what.push(...beyond);
  if (!what.length && counts.areas?.glyphInfo) what.push("glyph info");
  return take ? `Take ${andList(what)} from ${from}` : `Merge ${andList(what)} into ${into}`;
}

// The rule a group stands for, and whether two rules are the same.
const sameRule = (a, b) =>
  a && b && a.type === b.type && (a.type === "unicode" ? a.block === b.block : a.name === b.name);

// A selection with a group taken whole (`on`) or left out, by rules when the
// group has one, else by hand: the box of a group in the grid.
export function toggleGroup(selection, group, on, isTaken) {
  const next = clone(selection);
  const names = new Set(group.names);
  next.add = next.add.filter((n) => typeof n !== "string" || !names.has(n));
  next.remove = next.remove.filter((n) => typeof n !== "string" || !names.has(n));
  if (!group.rule) {
    if (on) next.add.push(...group.names);
    else next.remove.push(...group.names);
    return next;
  }
  if (on) {
    next.exclude = next.exclude.filter((r) => !sameRule(r, group.rule));
    if (!next.include.some((r) => sameRule(r, group.rule))) next.include.push(clone(group.rule));
  } else {
    next.include = next.include.filter((r) => !sameRule(r, group.rule));
    if (group.names.some((n) => isTaken(n)) && !next.exclude.some((r) => sameRule(r, group.rule))) {
      next.exclude.push(clone(group.rule));
    }
  }
  return next;
}

// A glyph taken whole (`on`) or left out, by hand: the box of a cell.
export function toggleGlyph(selection, name, on) {
  const next = clone(selection);
  next.add = next.add.filter((n) => n !== name);
  next.remove = next.remove.filter((n) => n !== name);
  (on ? next.add : next.remove).push(name);
  return next;
}

// A rule of a selection in a few words (for the inapplicable and the
// unmatched notes).
function ruleName(rule) {
  const label = (RULE_TYPES.find(([type]) => type === rule.type) || [rule.type, rule.type])[1];
  if (rule.type === "glyphSet") return `the glyph set ${rule.name}`;
  if (rule.type === "unicode") return rule.block || rule.ranges || label;
  if (rule.type === "list") return rule.file?.name ? `the list ${rule.file.name}` : "the pasted list";
  if (rule.type === "pattern") {
    const pattern = typeof rule.pattern === "string" ? rule.pattern : "";
    return pattern.endsWith("*") ? `the names beginning with ${pattern.slice(0, -1)}` : `the names ending with ${pattern.slice(1)}`;
  }
  return label.toLowerCase();
}

// The address a glyph set is read from, as Fontra reads it
// (fontra-core/src/parse-glyphset.js, redirectGlyphSetURL): a GitHub page
// through jsDelivr, a Google sheet or doc by its export. Only http(s) and
// data: addresses; null for anything else (a relative address, javascript:…).
export function glyphSetURL(url) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch (error) {
    return null;
  }
  if (!["https:", "http:", "data:"].includes(parsed.protocol)) return null;
  const items = parsed.pathname.split("/");
  if (parsed.hostname === "github.com" && items[3] === "blob") {
    return `https://cdn.jsdelivr.net/gh/${items[1]}/${items[2]}@${items[4]}/${items.slice(5).join("/")}`;
  }
  for (const [kind, format] of [["spreadsheets", "csv"], ["document", "txt"]]) {
    if (parsed.hostname === "docs.google.com" && items[1] === kind && items.at(-1) === "edit") {
      items.pop();
      items.push("export");
      parsed.pathname = items.join("/");
      parsed.searchParams.set("format", format);
      return parsed.href;
    }
  }
  return parsed.href;
}

// The options of a glyph set's entry (fontra.projectGlyphSets), for the
// list rule that reads it (mergeselect.js, readGlyphSet).
export function glyphSetOptions(info) {
  const options = {};
  for (const key of ["dataFormat", "commentChars", "hasHeader", "glyphNameColumn", "codePointColumn", "codePointIsDecimal"]) {
    if (info[key] !== undefined && info[key] !== null) options[key] = info[key];
  }
  return options;
}

function base64OfText(text) {
  const bytes = new TextEncoder().encode(text);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

// A selection as a preset keeps it: glyph sets by their name (an
// organization's preset serves everywhere), lists as text, no preset.
export function presetSelection(selection) {
  const rules = (part) =>
    (selection[part] || []).map((rule) => {
      if (rule.type === "glyphSet") return { type: "glyphSet", name: rule.name };
      if (rule.type === "list") return { type: "list", text: rule.text || "" };
      return clone(rule);
    });
  return { version: 1, include: rules("include"), exclude: rules("exclude"), add: clone(selection.add), remove: clone(selection.remove) };
}

// --- the dialog's part ---------------------------------------------------------------

// Mounted in `container` once Only… is chosen. ctx: { projectName, from,
// into, defaultBranch, take, base, api, el, drawOutline, conflictLayer,
// listNames, fileLabels, versionGlyph (the module), fontController,
// presetsPath (hive-api's, or null), onMerged, onDone, close }.
export function mountOnly(container, ctx) {
  const { el, from, into, base } = ctx;
  const glyphCount = ctx.fontController ? Object.keys(ctx.fontController.glyphMap || {}).length : 0;
  const state = {
    preview: null,
    prepared: null,
    blocks: [],
    selection: emptySelection(),
    preset: null, // {id, version, name, scope, snapshot}
    glyphSets: new Map(), // name -> glyph names read
    glyphSetInfos: new Map(), // name -> {url, options…}, from the server
    glyphSetProblems: new Map(),
    groupBy: "block",
    closedGroups: new Set(),
    result: null,
    resolutions: {},
    resolveAll: null,
    groupSides: new Map(), // group key -> "ours" | "theirs"
    dry: null,
    conflicts: new Map(), // path -> conflict, from the server's answers
    dryPending: false,
    dryError: null,
    stale: null, // a 409: look again
    compare: null, // {name, layer}
    conflictsShown: CONFLICTS_PAGE,
    presets: null,
    // What the branch changed beyond the glyph, field by field (font-diff
    // from where the two branches last met to the branch): {data} | {error}.
    fontDiff: null,
    openDetails: new Set(), // areas whose detail is open
    openSummaries: new Set(), // areas whose sentences are all shown
    // A block folded or shown by the person (null: as what is taken says).
    beyondShown: null,
    glyphsShown: null,
    destroyed: false,
    timings: [],
  };
  const versionCache = new Map(); // commit -> {glyphs, fontData}
  const drawnCache = new Map(); // commit \0 glyph \0 layer -> result
  let worker = null;
  let requestId = 0;
  let pendingResolve = null;
  let dryTimer = null;
  let dryId = 0;
  let abort = null;

  container.replaceChildren();
  container.classList.add("merge-only");
  // The detail's look, as in Font history (fonthistory.detailStyles).
  if (typeof document !== "undefined" && !document.getElementById("hive-merge-detail-style")) {
    const style = document.createElement("style");
    style.id = "hive-merge-detail-style";
    style.textContent = detailStyles(".merge-only .area-detail");
    document.head.append(style);
  }

  // --- reading the catalog ---------------------------------------------------------------

  const loading = el("div", { class: "only-loading" });
  container.append(loading);

  async function load() {
    abort?.abort();
    abort = new AbortController();
    const started = Date.now();
    const sentence = el("p", { class: "reading" }, [
      glyphCount ? `Reading ${number(glyphCount)} glyphs…` : `Reading the glyphs of ${from}…`,
    ]);
    const elapsed = el("span", { class: "elapsed" }, [""]);
    const ticker = setInterval(() => {
      elapsed.textContent = `${Math.round((Date.now() - started) / 1000)} s`;
    }, 1000);
    loading.replaceChildren(
      el("div", { class: "reading-line" }, [el("span", { class: "spinner", "aria-hidden": "true" }), sentence, elapsed]),
      el("p", { class: "note" }, [
        "The first look at a large font can take a while: the dialog stays open, and the next look is quicker.",
      ]),
      el("div", { class: "footer" }, [
        el("button", { class: "pill plain cancel-reading", onclick: () => cancel() }, ["Cancel"]),
      ])
    );
    loading.hidden = false;
    main.hidden = true;
    try {
      const query = new URLSearchParams({ from, into });
      const response = await hiveFetch(`${base}/merge-preview?${query}`, { signal: abort.signal });
      if (!response.ok) throw new Error((await response.text()) || `Error ${response.status}`);
      const text = await response.text();
      const preview = JSON.parse(text);
      state.timings.push({ what: "preview", ms: Date.now() - started });
      clearInterval(ticker);
      await ready(preview, text);
    } catch (error) {
      clearInterval(ticker);
      if (error.name === "AbortError") return;
      loading.replaceChildren(
        el("div", { class: "error" }, [error.message]),
        el("div", { class: "footer" }, [el("button", { class: "pill plain", onclick: () => load() }, ["Try again"])])
      );
    }
  }

  function cancel() {
    abort?.abort();
    ctx.onCancel?.();
  }

  async function ready(preview, text) {
    state.preview = preview;
    state.stale = null;
    if (preview.upToDate || !preview.catalog) {
      loading.replaceChildren(el("p", {}, [`Nothing to merge: ${into} already has everything ${from} has.`]));
      return;
    }
    state.blocks = await loadUnicodeBlocks();
    state.prepared = prepareCatalog(preview.catalog);
    await startWorker(text);
    loading.hidden = true;
    main.hidden = false;
    buildGroups();
    renderRules();
    recompute();
    loadFontDiff();
  }

  // The detail of what the branch changed beyond the glyph (the route of
  // Font history), once per look.
  async function loadFontDiff() {
    const preview = state.preview;
    const beyond = (preview.beyondTheGlyph || []).filter((c) => mergeAreaOf(c.area));
    state.fontDiff = null;
    if (!beyond.length) return;
    if (!preview.base) {
      state.fontDiff = { error: `${from} and ${into} have no version in common.` };
      return;
    }
    state.fontDiff = { loading: true };
    try {
      const query = new URLSearchParams({ branch: from, from: preview.base, to: preview.fromHead });
      const data = await getJSON(`${base}/font-diff?${query}`, { signal: abort?.signal });
      if (state.destroyed || state.preview !== preview) return;
      state.fontDiff = { data };
    } catch (error) {
      if (error.name === "AbortError" || state.destroyed || state.preview !== preview) return;
      state.fontDiff = { error: error.message.replace(/^\d+ /, "") };
    }
    renderWords();
  }

  // The changes of the detail in an area of the merge.
  function detailChanges(area) {
    return (state.fontDiff?.data?.changes || []).filter((c) => mergeAreaOf(c.area) === area);
  }

  function changedFields() {
    const fields = {};
    for (const change of state.fontDiff?.data?.changes || []) {
      const area = mergeAreaOf(change.area);
      if (!area) continue;
      (fields[area] ||= []).push(...(change.fields || []).map((f) => String(f.label)));
    }
    return fields;
  }

  // The worker, given the catalog once; on the page when none can be made.
  async function startWorker(text) {
    worker?.terminate();
    worker = null;
    try {
      worker = new Worker(new URL("./mergeworker.js", import.meta.url), { type: "module" });
      await new Promise((resolveReady, rejectReady) => {
        const timer = setTimeout(() => rejectReady(new Error("no worker")), 10000);
        worker.onmessage = (event) => {
          if (event.data?.type !== "ready") return;
          clearTimeout(timer);
          event.data.error ? rejectReady(new Error(event.data.error)) : resolveReady();
        };
        worker.onerror = () => {
          clearTimeout(timer);
          rejectReady(new Error("no worker"));
        };
        worker.postMessage({ type: "catalog", text, blocks: state.blocks });
      });
      worker.onmessage = (event) => onResolved(event.data);
    } catch (error) {
      worker?.terminate();
      worker = null;
    }
  }

  // --- resolving ------------------------------------------------------------------

  // The selection sent to the resolution: the rules ready (a glyph set
  // whose glyphs are not read yet waits).
  function workingSelection() {
    const ready = (rule) => rule.type !== "glyphSet" || Array.isArray(rule.glyphs);
    const s = state.selection;
    return { ...s, include: s.include.filter(ready), exclude: s.exclude.filter(ready) };
  }

  function recompute() {
    if (!state.prepared) return;
    const id = ++requestId;
    const selection = workingSelection();
    const asked = performance.now();
    pendingResolve = { id, asked };
    if (worker) {
      worker.postMessage({ type: "resolve", id, selection });
    } else {
      // No worker: on the page, after this frame.
      setTimeout(() => {
        let answer;
        try {
          answer = computeSelection(selection, state.prepared, state.blocks);
        } catch (error) {
          answer = { error: error.message };
        }
        onResolved({ type: "resolved", id, ...answer });
      }, 0);
    }
  }

  function onResolved(answer) {
    if (state.destroyed || answer?.type !== "resolved" || answer.id !== requestId) return;
    const took = performance.now() - (pendingResolve?.asked || performance.now());
    if (answer.error) {
      sentenceLine.textContent = answer.error;
      sentenceLine.classList.add("problem");
      return;
    }
    sentenceLine.classList.remove("problem");
    state.result = answer;
    renderResult();
    // For the measure: how long from a change to the sentence and the grid.
    requestAnimationFrame(() => {
      state.timings.push({ what: "rules", ms: performance.now() - (pendingResolve?.asked || 0), resolveMs: answer.ms, took });
      container.dataset.resolved = String(answer.id);
    });
    scheduleDryRun();
  }

  function changed({ keepDry = false } = {}) {
    if (state.preset) {
      const custom = !same(presetSnapshot(), state.preset.snapshot);
      state.preset.changed = custom;
      renderPresetMenu();
    }
    if (!keepDry) {
      state.dry = null;
      state.conflicts.clear();
    }
    recompute();
  }

  function presetSnapshot() {
    return JSON.stringify(state.selection);
  }

  // --- the parts of the page --------------------------------------------------------

  const main = el("div", { class: "only-main", hidden: true });
  container.append(main);

  const presetSelect = el("select", { class: "preset-menu", "aria-label": "Preset" });
  const presetNote = el("p", { class: "note preset-note" });
  const saveButton = el("button", { class: "pill plain save-preset" }, ["Save as preset…"]);
  const saveForm = el("div", { class: "save-form", hidden: true });
  const rulesBox = el("div", { class: "rules" });
  const byHandLine = el("p", { class: "note by-hand" });
  const sentenceLine = el("p", { class: "sentence", "aria-live": "polite" });
  const categories = el("ul", { class: "categories" });
  const unmatchedBox = el("div", { class: "unmatched-box" });
  const groupBySelect = el("select", { class: "group-by", "aria-label": "Group by" }, [
    el("option", { value: "block" }, ["Unicode block"]),
    el("option", { value: "glyphSet" }, ["Glyph set"]),
  ]);
  const gridNote = el("span", { class: "grid-note" });
  const beyondBox = el("div", { class: "beyond" });
  const glyphsHead = el("div", { class: "glyphs-head" });
  const gridBar = el("div", { class: "grid-bar" }, [el("label", { class: "inline" }, ["Group by", groupBySelect]), gridNote]);
  const grid = el("div", { class: "grid", tabindex: "0" });
  const gridSpace = el("div", { class: "grid-space" });
  grid.append(gridSpace);
  const compareBox = el("div", { class: "compare", hidden: true });
  const depsBox = el("div", { class: "deps" });
  const conflictsBox = el("div", { class: "conflicts" });
  const errorLine = el("div", { class: "error merge-error" });
  const whyLine = el("p", { class: "note why" });
  const mergeButton = el("button", { class: "pill blue merge-selected", disabled: "" }, ["Merge"]);
  const footer = el("div", { class: "footer" }, [
    el("button", { class: "pill plain", onclick: () => ctx.close() }, ["Close"]),
    mergeButton,
  ]);

  main.append(
    el("div", { class: "only-top" }, [
      el("label", { class: "inline" }, ["Preset", presetSelect]),
      saveButton,
    ]),
    saveForm,
    presetNote,
    rulesBox,
    byHandLine,
    sentenceLine,
    categories,
    unmatchedBox,
    beyondBox,
    el("div", { class: "glyphs-block" }, [glyphsHead, gridBar, grid]),
    compareBox,
    depsBox,
    conflictsBox,
    errorLine,
    footer,
    whyLine
  );

  // --- presets ---------------------------------------------------------------------

  async function loadPresets() {
    try {
      const answer = await getJSON(`${base}/merge-presets`);
      state.presets = answer.presets || [];
      state.projectGlyphSetNames = answer.glyphSets || [];
      // Their addresses and options, for a page without the font (the
      // project's page): read here as Fontra reads them.
      for (const info of answer.glyphSetInfos || []) {
        if (info && typeof info.name === "string" && !state.glyphSetInfos.has(info.name)) {
          state.glyphSetInfos.set(info.name, info);
        }
      }
    } catch (error) {
      state.presets = [];
      state.presetsProblem = error.message.replace(/^\d+ /, "");
    }
    renderPresetMenu();
  }

  function renderPresetMenu() {
    const presets = state.presets || [];
    const chosen = state.preset?.id || "";
    const groups = [
      ["hive", "Hive"],
      ["project", "This project"],
      ["organization", ["Organization", presets.find((p) => p.scope === "organization")?.owner].filter(Boolean).join(" · ")],
    ];
    const options = [el("option", { value: "" }, [state.preset ? "No preset" : "No preset: rules below"])];
    for (const [scope, label] of groups) {
      const mine = presets.filter((p) => p.scope === scope);
      if (!mine.length) continue;
      options.push(
        el(
          "optgroup",
          { label },
          mine.map((p) => {
            const left = (p.inapplicable || []).length;
            let text = p.name;
            if (p.id === chosen && state.preset?.changed) text += " · changed";
            if (left) text += ` · ${left === 1 ? "a rule" : `${left} rules`} left out here`;
            return el("option", { value: p.id }, [text]);
          })
        )
      );
    }
    presetSelect.replaceChildren(...options);
    presetSelect.value = chosen;
    presetSelect.disabled = !presets.length;
  }

  presetSelect.addEventListener("change", () => choosePreset(presetSelect.value));

  async function choosePreset(id) {
    errorLine.textContent = "";
    if (!id) {
      state.preset = null;
      presetNote.textContent = "";
      renderPresetMenu();
      return;
    }
    presetNote.textContent = "Reading the preset…";
    const started = performance.now();
    try {
      const query = new URLSearchParams({ from, into, units: "0", preset: id });
      const answer = await getJSON(`${base}/merge-preview?${query}`);
      const preset = answer.preset;
      // The target's word on the glyph sets to read (address and options).
      for (const [name, info] of Object.entries(preset.glyphSets || {})) {
        if (info && typeof info === "object") state.glyphSetInfos.set(name, { ...info, name });
      }
      // The server's selection, ready (lists with their text, a status by
      // its value), less the glyph sets the browser reads: put back at their
      // place, from the preset as listed, with the glyphs read here.
      const prepared = clone(preset.selection);
      const listed = (state.presets || []).find((p) => p.id === id)?.selection || {};
      const toRead = new Set(preset.glyphSetsToRead || []);
      const left = new Set((preset.inapplicable || []).map((item) => `${item.part}:${item.index}`));
      const notes = [];
      const selection = { ...prepared, add: prepared.add || [], remove: prepared.remove || [] };
      for (const part of ["include", "exclude"]) {
        const ready = [...(prepared[part] || [])];
        const rules = [];
        for (const [index, rule] of (listed[part] || []).entries()) {
          if (left.has(`${part}:${index}`)) continue;
          if (rule?.type === "glyphSet" && !Array.isArray(rule.glyphs) && toRead.has(rule.name)) {
            const glyphs = await readGlyphSet(rule.name);
            if (glyphs) rules.push({ type: "glyphSet", name: rule.name, glyphs });
            else notes.push(state.glyphSetProblems.get(rule.name) || `The glyph set ${rule.name} could not be read here: it is left out.`);
            continue;
          }
          if (ready.length) rules.push(ready.shift());
        }
        rules.push(...ready);
        selection[part] = rules;
      }
      for (const item of preset.inapplicable || []) {
        notes.unshift(`Left out here: ${item.reason}`);
      }
      state.selection = selection;
      state.preset = {
        id: preset.id,
        version: preset.version,
        name: preset.name,
        scope: preset.scope,
        // Rules dropped here (a glyph set not read): the selection is sent.
        snapshot: notes.some((n) => !n.startsWith("Left out here")) ? null : presetSnapshot(),
      };
      state.preset.changed = state.preset.snapshot === null;
      state.beyondShown = state.glyphsShown = null;
      presetNote.textContent = notes.join(" ");
      state.timings.push({ what: "preset", ms: performance.now() - started });
      renderPresetMenu();
      renderRules();
      changed();
    } catch (error) {
      presetNote.textContent = error.message.replace(/^\d+ /, "");
    }
  }

  // --- glyph sets: read in the browser, as Fontra reads them --------------------------

  // The open font's glyph sets (the editor), else what the server read in
  // the target's font (the project's page: merge-presets, the preview).
  function glyphSetInfos() {
    const list = ctx.fontController?.customData?.["fontra.projectGlyphSets"];
    const infos = Array.isArray(list) ? list.filter((info) => info && typeof info.name === "string") : [];
    const names = new Set(infos.map((info) => info.name));
    for (const [name, info] of state.glyphSetInfos) if (!names.has(name)) infos.push(info);
    return infos;
  }

  async function readGlyphSet(name) {
    if (state.glyphSets.has(name)) return state.glyphSets.get(name);
    const info = glyphSetInfos().find((i) => i.name === name);
    if (!info?.url) {
      state.glyphSetProblems.set(name, `This project has no glyph set called ${name}: it is left out.`);
      return null;
    }
    try {
      const url = glyphSetURL(info.url);
      if (!url) throw new Error("its address is not one a page may read");
      // Read by this page, never by the server, without the page's cookies.
      const response = await fetch(url, { credentials: "omit" });
      if (!response.ok) throw new Error(`Error ${response.status}`);
      const text = await response.text();
      // Read as Fontra reads it, with its options (mergeselect.js), on the
      // branch's glyphs.
      const rule = { type: "list", text, options: glyphSetOptions(info) };
      const glyphs = resolve({ include: [rule] }, state.preview.catalog, state.blocks).glyphs;
      state.glyphSets.set(name, glyphs);
      return glyphs;
    } catch (error) {
      state.glyphSets.delete(name);
      state.glyphSetProblems.set(name, `The glyph set ${name} could not be read (${error.message}): it is left out.`);
      return null;
    }
  }

  // --- the rules ----------------------------------------------------------------------

  function statusDefinitions() {
    const defined = ctx.fontController?.customData?.["fontra.sourceStatusFieldDefinitions"];
    return Array.isArray(defined) && defined.length ? defined : DEFAULT_STATUSES;
  }

  function defaultRule(type) {
    const catalog = state.preview.catalog;
    switch (type) {
      case "glyphSet": {
        const name = glyphSetInfos()[0]?.name || state.projectGlyphSetNames?.[0] || "";
        return { type, name };
      }
      case "unicode": {
        // The block with the most changed glyphs.
        const first = groupGlyphs(catalog, "block", { blocks: state.blocks })
          .filter((g) => g.rule)
          .sort((a, b) => b.names.length - a.names.length)[0];
        return first ? { type, block: first.rule.block } : { type, ranges: "" };
      }
      case "list":
        return { type, text: "" };
      case "pattern":
        return { type, pattern: "*" };
      case "status":
        return { type, status: Number(statusDefinitions().at(-1).value) };
      case "source":
        return { type, source: sourceNames()[0] || "" };
      case "author":
        return { type, author: authors()[0] || "" };
      case "period":
        return { type, since: null, until: null };
      case "area": {
        const area = Object.keys(state.prepared.areaTotals).find((a) => a !== "glyphs") || "kerning";
        return area === "kerning" ? { type, area, of: "selectedGlyphs" } : { type, area };
      }
      default:
        return { type: "everything" };
    }
  }

  // The font's sources, by name (a source rule takes one).
  function sourceNames() {
    return [...new Set(Object.values(state.preview.catalog.fontSources || {}).map((s) => s.name).filter(Boolean))];
  }

  function authors() {
    const found = new Set();
    for (const glyph of Object.values(state.preview.catalog.glyphs || {})) {
      for (const author of glyph.authors || []) found.add(author);
    }
    return [...found].sort((a, b) => a.localeCompare(b));
  }

  function renderRules() {
    // At most MAX_RULES rules, "Take" and "Except" together: a list or a
    // glyph set holds many names in one rule.
    const full = state.selection.include.length + state.selection.exclude.length >= MAX_RULES;
    const part = (name, label, addLabel) => {
      const rules = state.selection[name];
      const rows = rules.map((rule, index) => ruleRow(name, rule, index));
      const add = el("button", { class: "add-rule", "data-part": name, onclick: () => addRule(name) }, [addLabel]);
      if (full) {
        add.disabled = true;
        add.title = `${MAX_RULES} rules at most: a list or a glyph set holds many names in one rule.`;
      }
      return el("div", { class: `rule-part ${name}` }, [
        el("span", { class: "part-label" }, [label]),
        el("div", { class: "rule-rows" }, [...rows, add]),
      ]);
    };
    rulesBox.replaceChildren(part("include", "Take", "+ Add a rule"), part("exclude", "Except", "+ Except…"));
    renderByHand();
  }

  function addRule(part) {
    if (state.selection.include.length + state.selection.exclude.length >= MAX_RULES) return;
    state.selection[part].push(defaultRule(part === "include" && !state.selection.include.length ? "unicode" : "pattern"));
    renderRules();
    afterRuleChange(state.selection[part].at(-1));
  }

  async function afterRuleChange(rule) {
    if (rule?.type === "glyphSet" && rule.name && !Array.isArray(rule.glyphs)) {
      const glyphs = await readGlyphSet(rule.name);
      if (glyphs) rule.glyphs = glyphs;
      renderRules();
    }
    changed();
  }

  function ruleRow(part, rule, index) {
    const replace = (next) => {
      state.selection[part][index] = next;
      renderRules();
      afterRuleChange(next);
    };
    let typingTimer = null;
    const typed = (apply) => () => {
      apply();
      clearTimeout(typingTimer);
      typingTimer = setTimeout(() => changed(), TYPING_DELAY_MS);
    };
    const typeSelect = el(
      "select",
      { class: "rule-type", "aria-label": "Rule" },
      RULE_TYPES.map(([value, label]) => el("option", { value, selected: value === rule.type }, [label]))
    );
    typeSelect.addEventListener("change", () => replace(defaultRule(typeSelect.value)));
    const params = [];
    switch (rule.type) {
      case "glyphSet": {
        const names = [...new Set([...glyphSetInfos().map((i) => i.name), ...(state.projectGlyphSetNames || []), rule.name].filter(Boolean))];
        const select = el("select", { class: "rule-value", "aria-label": "Glyph set" },
          names.map((n) => el("option", { value: n, selected: n === rule.name }, [n])));
        select.addEventListener("change", () => replace({ type: "glyphSet", name: select.value }));
        params.push(select);
        if (!names.length) params.push(el("small", {}, ["This project has no glyph set."]));
        else if (!Array.isArray(rule.glyphs)) {
          params.push(el("small", { class: "problem" }, [state.glyphSetProblems.get(rule.name) || "Reading…"]));
        } else params.push(el("small", {}, [plural(rule.glyphs.length, "glyph")]));
        break;
      }
      case "unicode": {
        const groups = groupGlyphs(state.preview.catalog, "block", { blocks: state.blocks }).filter((g) => g.rule);
        const select = el("select", { class: "rule-value", "aria-label": "Unicode block" }, [
          ...groups.map((g) => el("option", { value: g.key, selected: rule.block === g.key }, [`${g.key} (${number(g.names.length)} changed)`])),
          el("option", { value: "", selected: !rule.block }, ["A range…"]),
        ]);
        if (rule.block && !groups.some((g) => g.key === rule.block)) {
          select.prepend(el("option", { value: rule.block, selected: true }, [`${rule.block} (none changed)`]));
        }
        select.addEventListener("change", () =>
          replace(select.value ? { type: "unicode", block: select.value } : { type: "unicode", ranges: "" })
        );
        params.push(select);
        if (!rule.block) {
          const input = el("input", { class: "rule-text", value: rule.ranges || "", placeholder: "U+4E00..U+62FF", spellcheck: "false" });
          input.addEventListener("input", typed(() => (rule.ranges = input.value)));
          params.push(input);
        }
        break;
      }
      case "list": {
        if (rule.file) {
          params.push(el("span", { class: "rule-file" }, [`${rule.file.name || "A list"} (from the preset)`]));
        } else {
          const area = el("textarea", {
            class: "rule-list",
            rows: "3",
            placeholder: "One entry per line: a glyph name, U+4E00, U+4E00..U+62FF, or characters (永東國)",
            spellcheck: "false",
          });
          area.value = rule.text || "";
          area.addEventListener("input", typed(() => (rule.text = area.value)));
          params.push(area);
        }
        break;
      }
      case "pattern": {
        // A beginning or an end: one star, put by the dialog.
        const pattern = typeof rule.pattern === "string" ? rule.pattern : "*";
        const ends = pattern.startsWith("*") && !pattern.endsWith("*");
        const text = ends ? pattern.slice(1) : pattern.replace(/\*$/, "");
        const how = el("select", { class: "rule-value", "aria-label": "Name pattern" }, [
          el("option", { value: "starts", selected: !ends }, ["starts with"]),
          el("option", { value: "ends", selected: ends }, ["ends with"]),
        ]);
        const input = el("input", {
          class: "rule-text",
          value: text,
          placeholder: ends ? ".vert" : "uni4E",
          maxlength: String(MAX_PATTERN_LENGTH - 1),
          spellcheck: "false",
          "aria-label": ends ? "End of the name" : "Beginning of the name",
        });
        const write = () => {
          // The star is the dialog's: one typed is dropped.
          if (input.value.includes("*")) input.value = input.value.replaceAll("*", "");
          const typedText = input.value.trim();
          rule.pattern = how.value === "ends" ? `*${typedText}` : `${typedText}*`;
        };
        how.addEventListener("change", () => {
          write();
          input.placeholder = how.value === "ends" ? ".vert" : "uni4E";
          changed();
        });
        input.addEventListener("input", typed(write));
        params.push(how, input);
        break;
      }
      case "status": {
        const select = el("select", { class: "rule-value", "aria-label": "Status" },
          statusDefinitions().map((d) =>
            el("option", { value: String(d.value), selected: Number(rule.status) === Number(d.value) }, [String(d.label)])
          ));
        select.addEventListener("change", () => replace({ type: "status", status: Number(select.value) }));
        params.push(select, el("small", {}, ["only the sources with this status"]));
        break;
      }
      case "source": {
        const names = sourceNames();
        const select = el("select", { class: "rule-value", "aria-label": "Source" },
          names.map((n) => el("option", { value: n, selected: rule.source === n }, [n])));
        select.addEventListener("change", () => replace({ type: "source", source: select.value }));
        params.push(select);
        if (!names.length) params.push(el("small", {}, ["This font has no source."]));
        break;
      }
      case "author": {
        const all = authors();
        const select = el("select", { class: "rule-value", "aria-label": "Author" },
          all.map((a) => el("option", { value: a, selected: rule.author === a }, [a])));
        select.addEventListener("change", () => replace({ type: "author", author: select.value }));
        params.push(select);
        break;
      }
      case "period": {
        const day = (seconds) => (seconds == null ? "" : new Date(seconds * 1000).toISOString().slice(0, 10));
        const read = (text, end) => {
          const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text.trim());
          if (!match) return null;
          const time = Date.UTC(+match[1], +match[2] - 1, +match[3]) / 1000;
          return end ? time + 86399 : time;
        };
        const since = el("input", { class: "rule-date", value: day(rule.since), placeholder: "since 2026-11-20", "aria-label": "Since" });
        const until = el("input", { class: "rule-date", value: day(rule.until), placeholder: "until (optional)", "aria-label": "Until" });
        since.addEventListener("input", typed(() => (rule.since = read(since.value, false))));
        until.addEventListener("input", typed(() => (rule.until = read(until.value, true))));
        params.push(since, until);
        break;
      }
      case "area": {
        const options = [];
        for (const area of Object.keys(AREA_WORDS)) {
          if (!state.prepared.areaTotals[area] && rule.area !== area) continue;
          options.push([area, "", AREA_LABELS[area]]);
          if (area === "kerning" || area === "glyphInfo") {
            options.push([area, "selectedGlyphs", `${AREA_LABELS[area]} of the chosen glyphs`]);
          }
        }
        const value = `${rule.area}:${rule.of || ""}`;
        const select = el("select", { class: "rule-value", "aria-label": "Area" },
          options.map(([area, of, label]) => el("option", { value: `${area}:${of}`, selected: `${area}:${of}` === value }, [label])));
        select.addEventListener("change", () => {
          const [area, of] = select.value.split(":");
          replace(of ? { type: "area", area, of } : { type: "area", area });
        });
        params.push(select);
        if (!state.prepared.areaTotals[rule.area]) params.push(el("small", { class: "no-change" }, [`no change on ${from}`]));
        break;
      }
      default:
        params.push(el("small", {}, ["everything the branch changed"]));
    }
    const remove = el("button", { class: "remove", title: "Remove this rule", "aria-label": "Remove this rule" }, ["×"]);
    remove.addEventListener("click", () => {
      state.selection[part].splice(index, 1);
      renderRules();
      changed();
    });
    return el("div", { class: "rule", "data-type": rule.type }, [typeSelect, ...params, remove]);
  }

  function renderByHand() {
    const s = state.selection;
    const added = s.add.length;
    const removed = s.remove.length;
    if (!added && !removed) {
      byHandLine.replaceChildren();
      return;
    }
    const words = [];
    if (added) words.push(`${plural(added, "glyph")} added`);
    if (removed) words.push(`${plural(removed, "glyph")} left out`);
    byHandLine.replaceChildren(
      `By hand: ${words.join(", ")}. `,
      el("a", {
        class: "clear-by-hand",
        href: "#",
        onclick: (event) => {
          event.preventDefault();
          state.selection.add = [];
          state.selection.remove = [];
          renderByHand();
          changed();
        },
      }, ["Clear"])
    );
  }

  // --- the sentence, the numbers, what matched nothing ---------------------------------

  function renderResult() {
    const result = state.result;
    if (!result) return;
    renderWords();
    const closed = new Set(state.preview.closedDomains || []);
    const items = [];
    for (const [area, total] of Object.entries(state.prepared.areaTotals)) {
      const taken = result.counts.areas?.[area] || 0;
      const domain = AREA_DOMAINS[area] || "edit";
      const isClosed = closed.has(domain);
      const shown = area === "glyphs" ? `${number(result.counts.glyphs)} of ${number(result.counts.changedGlyphs)}` : `${number(taken)} of ${number(total)}`;
      items.push(
        el("li", { class: `${taken ? "taken" : ""}${closed.has(domain) ? " closed" : ""}`, "data-area": area }, [
          el("b", {}, [AREA_LABELS[area] || area]),
          el("span", { class: "count" }, [shown]),
          el("span", { class: "domain", title: isClosed ? "Closed to you on this project: leave it out to merge the rest" : "" }, [DOMAIN_LABELS[domain]]),
        ])
      );
    }
    categories.replaceChildren(...items);
    const unmatched = result.unmatched || [];
    unmatchedBox.replaceChildren(
      ...unmatched.map((u) => {
        const rule = state.selection[u.part]?.[u.index];
        const what = rule ? ruleName(rule) : "a rule";
        return el("details", { class: "unmatched" }, [
          el("summary", {}, [`${u.part === "exclude" ? "Except · " : ""}${what}: ${plural(u.count, "entry", "entries")} matched no glyph`]),
          el("ul", {}, (u.entries || []).map((entry) => el("li", {}, [entry]))),
        ]);
      })
    );
    renderByHand();
    renderGlyphsBlock();
    refreshGrid();
    renderDeps();
    renderConflicts();
    updateButton();
    if (state.compare) renderCompareBoxes();
  }

  // The sentence and the block beyond the glyph (again once the detail is
  // read: the fields said in brackets).
  function renderWords() {
    const result = state.result;
    if (!result) return;
    sentenceLine.textContent = selectionSentence(state.selection, result, state.prepared.areaTotals, {
      fields: changedFields(),
      from,
    });
    renderBeyond();
  }

  const selectionIsEmpty = () =>
    !state.selection.include.length && !state.selection.add.length;

  // A block's head when it takes nothing: one line, and Show.
  function foldLine(text, onShow) {
    return el("p", { class: "block-fold" }, [
      `${text} · `,
      el("button", { class: "link show-block", onclick: onShow }, ["Show"]),
    ]);
  }

  // --- beyond the glyph: an area per row ---------------------------------------------

  function renderBeyond() {
    const result = state.result;
    const totals = state.prepared.areaTotals;
    const areas = result.counts.areas || {};
    const changedAreas = BEYOND_AREAS.filter((a) => totals[a]);
    const asked = [...new Set(state.selection.include
      .filter((r) => r.type === "area" && r.area !== "glyphs" && !totals[r.area] && AREA_WORDS[r.area])
      .map((r) => r.area))];
    if (!changedAreas.length) {
      beyondBox.replaceChildren(
        ...(asked.length
          ? [el("h4", { class: "block-title" }, ["Beyond the glyph"]),
             el("p", { class: "note nothing-beyond" }, [`${from} changed nothing beyond the glyph`])]
          : [])
      );
      beyondBox.hidden = !asked.length;
      return;
    }
    beyondBox.hidden = false;
    // Taken by a choice (the glyph info that goes with new glyphs does not
    // count: it is said under "What goes with it").
    const rules = state.selection.include;
    const chosenBeyond = changedAreas.some((a) =>
      a === "glyphInfo" ? areas[a] && rules.some((r) => r.type === "area" && r.area === a) : areas[a]
    );
    const open = state.beyondShown ?? (chosenBeyond || asked.length > 0 || selectionIsEmpty());
    if (!open) {
      const labels = changedAreas.map((a) => AREA_LABELS[a]);
      beyondBox.replaceChildren(
        foldLine(`Beyond the glyph: ${labels.join(", ")} changed, none taken`, () => {
          state.beyondShown = true;
          renderBeyond();
        })
      );
      return;
    }
    const head = el("h4", { class: "block-title" }, ["Beyond the glyph"]);
    if (!chosenBeyond && !selectionIsEmpty()) {
      head.append(el("button", { class: "link hide-block", onclick: () => {
        state.beyondShown = false;
        renderBeyond();
      } }, ["Hide"]));
    }
    const closed = new Set(state.preview.closedDomains || []);
    const rows = [
      ...changedAreas.map((area) => areaRow(area, totals[area], areas[area] || 0, closed)),
      ...asked.map((area) => el("div", { class: "area-row unchanged", "data-area": area }, [
        el("label", { class: "area-name" }, [el("input", { type: "checkbox", class: "area-box", disabled: "" }), el("b", {}, [AREA_LABELS[area]])]),
        el("span", { class: "no-change" }, [`no change on ${from}`]),
      ])),
    ];
    beyondBox.replaceChildren(head, el("div", { class: "beyond-rows" }, rows));
  }

  function areaRow(area, total, taken, closed) {
    const domain = AREA_DOMAINS[area] || "edit";
    const isClosed = closed.has(domain);
    const s = taken === 0 ? 0 : taken >= total ? 2 : 1;
    const box = el("input", { type: "checkbox", class: "area-box", "aria-label": `Take ${AREA_LABELS[area]}` });
    setBox(box, s);
    box.addEventListener("click", (event) => {
      event.preventDefault();
      const next = toggleArea(state.selection, area, s !== 2);
      if (next.include.length + next.exclude.length > MAX_RULES) {
        box.title = `${MAX_RULES} rules at most: remove a rule first.`;
        return;
      }
      state.selection = next;
      renderRules();
      changed();
    });
    const lines = (state.preview.beyondTheGlyph || [])
      .filter((c) => mergeAreaOf(c.area) === area)
      .map((c) => String(c.summary));
    const parts = [
      el("label", { class: "area-name" }, [box, el("b", {}, [AREA_LABELS[area] || area])]),
    ];
    if (s === 1) parts.push(el("span", { class: "area-count" }, [`${number(taken)} of ${number(total)} changes taken`]));
    parts.push(el("span", {
      class: "domain",
      title: isClosed ? "Closed to you on this project: leave it out to merge the rest" : "",
    }, [DOMAIN_LABELS[domain]]));
    const hasDetail = area !== "other" && (state.fontDiff?.loading || state.fontDiff?.error || detailChanges(area).length);
    const detailOpen = state.openDetails.has(area);
    if (hasDetail) {
      parts.push(el("span", { class: "spacer" }));
      parts.push(el("button", {
        class: "link area-detail-toggle",
        title: detailOpen ? "Hide the detail" : "Before and after, field by field",
        onclick: () => {
          if (state.openDetails.has(area)) state.openDetails.delete(area);
          else state.openDetails.add(area);
          renderBeyond();
        },
      }, [detailOpen ? "▾ Detail" : "▸ Detail"]));
    }
    const summary = summaryBlock(lines, {
      isOpen: state.openSummaries.has(area),
      onToggle: (isOpen) => {
        if (isOpen) state.openSummaries.add(area);
        else state.openSummaries.delete(area);
        renderBeyond();
      },
    });
    if (summary) parts.push(summary);
    if (hasDetail && detailOpen) parts.push(areaDetail(area));
    return el("div", {
      class: `area-row${s === 2 ? " taken" : s === 1 ? " part" : ""}${isClosed ? " closed" : ""}`,
      "data-area": area,
    }, parts);
  }

  // Before and after, field by field, as Font history shows it.
  function areaDetail(area) {
    const detail = el("div", { class: "area-detail" });
    if (state.fontDiff?.loading) {
      detail.append(el("div", { class: "note" }, ["Loading…"]));
    } else if (state.fontDiff?.error) {
      detail.append(el("div", { class: "note error" }, [`Could not load the detail (${state.fontDiff.error}).`]));
    } else {
      detail.append(el("div", { class: "note" }, [`From where ${from} and ${into} last met to ${from} now.`]));
      for (const change of detailChanges(area)) detail.append(changeSection(change));
    }
    return detail;
  }

  // --- the glyphs: the grid, its height as its content, folded when it
  // takes nothing ------------------------------------------------------------------

  function renderGlyphsBlock() {
    const counts = state.result.counts;
    const changedGlyphs = counts.changedGlyphs || 0;
    if (!changedGlyphs) {
      glyphsHead.replaceChildren(el("p", { class: "block-fold" }, [`No glyph changed on ${from}.`]));
      gridBar.hidden = grid.hidden = true;
      return;
    }
    const open = state.glyphsShown ?? (counts.glyphs > 0 || selectionIsEmpty());
    if (!open) {
      glyphsHead.replaceChildren(
        foldLine(`${plural(changedGlyphs, "changed glyph")}, none taken`, () => {
          state.glyphsShown = true;
          renderGlyphsBlock();
        })
      );
      gridBar.hidden = grid.hidden = true;
      return;
    }
    const head = el("h4", { class: "block-title" }, [
      "Glyphs",
      el("small", {}, [`${number(counts.glyphs)} of ${plural(changedGlyphs, "changed glyph")} taken`]),
    ]);
    if (!counts.glyphs && !selectionIsEmpty()) {
      head.append(el("button", { class: "link hide-block", onclick: () => {
        state.glyphsShown = false;
        renderGlyphsBlock();
      } }, ["Hide"]));
    }
    glyphsHead.replaceChildren(head);
    const wasHidden = grid.hidden;
    gridBar.hidden = grid.hidden = false;
    if (wasHidden) relayout();
  }

  // --- the grid -------------------------------------------------------------------

  let groups = [];
  let layout = { rows: [], height: 0 };
  let columns = 1;
  const rowElements = new Map(); // row index -> element

  function buildGroups() {
    const sets = [];
    if (state.groupBy === "glyphSet") {
      for (const info of glyphSetInfos()) {
        const glyphs = state.glyphSets.get(info.name);
        if (glyphs) sets.push({ name: info.name, glyphs });
      }
    }
    groups = groupGlyphs(state.preview.catalog, state.groupBy, { blocks: state.blocks, glyphSets: sets });
    const total = groups.reduce((n, g) => n + g.names.length, 0);
    gridNote.textContent = `${plural(total, "changed glyph")} · click one to compare it with ${into}`;
    relayout();
  }

  groupBySelect.addEventListener("change", async () => {
    state.groupBy = groupBySelect.value;
    state.groupSides.clear();
    if (state.groupBy === "glyphSet") {
      const infos = glyphSetInfos();
      if (!infos.length) {
        gridNote.textContent = ctx.fontController
          ? "This project has no glyph set: grouped by Unicode block."
          : `Glyph sets are read in the editor: open ${from} in Fontra to group by them.`;
        state.groupBy = groupBySelect.value = "block";
        return;
      }
      gridNote.textContent = "Reading the glyph sets…";
      for (const info of infos) await readGlyphSet(info.name);
    }
    buildGroups();
  });

  function measureColumns() {
    const width = grid.clientWidth || 800;
    return Math.max(1, Math.floor((width - 8) / (CELL_WIDTH + GAP)));
  }

  function relayout() {
    columns = measureColumns();
    layout = layoutRows(groups, columns, state.closedGroups);
    gridSpace.style.height = `${layout.height}px`;
    for (const element of rowElements.values()) element.remove();
    rowElements.clear();
    renderVisible();
  }

  let scrollFrame = null;
  grid.addEventListener("scroll", () => {
    if (scrollFrame) return;
    scrollFrame = requestAnimationFrame(() => {
      scrollFrame = null;
      renderVisible();
    });
  });
  const resizeObserver = typeof ResizeObserver !== "undefined"
    ? new ResizeObserver(() => {
        if (measureColumns() !== columns) relayout();
        else renderVisible();
      })
    : null;
  resizeObserver?.observe(grid);

  function renderVisible() {
    const height = grid.clientHeight || 340;
    const top = Math.max(0, grid.scrollTop - BUFFER_ROWS * CELL_HEIGHT);
    const bottom = grid.scrollTop + height + BUFFER_ROWS * CELL_HEIGHT;
    const wanted = new Set(visibleRows(layout.rows, top, bottom));
    for (const [index, element] of rowElements) {
      if (!wanted.has(index)) {
        for (const canvas of element.querySelectorAll("canvas")) cancelDraw(canvas);
        element.remove();
        rowElements.delete(index);
      }
    }
    for (const index of wanted) {
      if (rowElements.has(index)) continue;
      const element = rowElement(layout.rows[index]);
      element.style.top = `${layout.rows[index].top}px`;
      rowElements.set(index, element);
      gridSpace.append(element);
    }
  }

  function cellState(name) {
    return state.result?.cells?.[name] || 0;
  }

  function groupState(group) {
    let full = 0;
    let some = 0;
    for (const name of group.names) {
      const s = cellState(name);
      if (s === 2) full++;
      else if (s === 1) some++;
    }
    return { full, some, state: full === group.names.length ? 2 : full || some ? 1 : 0 };
  }

  function setBox(box, s) {
    box.checked = s === 2;
    box.indeterminate = s === 1;
    box.setAttribute("aria-checked", s === 2 ? "true" : s === 1 ? "mixed" : "false");
  }

  function rowElement(row) {
    if (row.type === "header") {
      const group = row.group;
      const box = el("input", { type: "checkbox", class: "group-box", "aria-label": `Take ${group.key}` });
      const counts = el("span", { class: "group-count" });
      const open = !state.closedGroups.has(group.key);
      const element = el("div", { class: "grid-row group-header", "data-group": group.key }, [
        el("button", {
          class: "toggle",
          title: open ? "Fold" : "Unfold",
          onclick: () => {
            if (state.closedGroups.has(group.key)) state.closedGroups.delete(group.key);
            else state.closedGroups.add(group.key);
            relayout();
          },
        }, [open ? "▾" : "▸"]),
        box,
        el("span", { class: "group-name" }, [group.key]),
        counts,
      ]);
      const update = () => {
        const g = groupState(group);
        setBox(box, g.state);
        counts.textContent = `${number(g.full)} of ${number(group.names.length)} taken` + (g.some ? ` · ${number(g.some)} in part` : "");
      };
      element.hiveUpdate = update;
      update();
      box.addEventListener("click", (event) => {
        event.preventDefault();
        const on = groupState(group).state !== 2;
        state.selection = toggleGroup(state.selection, group, on, (n) => cellState(n) > 0);
        renderRules();
        changed();
      });
      return element;
    }
    const element = el("div", { class: "grid-row cells" });
    for (const name of row.names) element.append(cellElement(name));
    element.hiveUpdate = () => {
      for (const cell of element.children) cell.hiveUpdate();
    };
    return element;
  }

  function cellElement(name) {
    const glyph = state.preview.catalog.glyphs?.[name] || {};
    const box = el("input", { type: "checkbox", class: "cell-box", "aria-label": `Take ${name}` });
    const canvas = el("canvas", { class: "cell-thumb" });
    const cell = el("div", {
      class: `cell${glyph.change === "created" ? " created" : glyph.change === "deleted" ? " deleted" : ""}`,
      "data-glyph": name,
      title: name,
    }, [box, canvas, el("span", { class: "cell-name" }, [name])]);
    cell.hiveUpdate = () => {
      const s = cellState(name);
      setBox(box, s);
      cell.classList.toggle("taken", s === 2);
      cell.classList.toggle("part", s === 1);
      cell.classList.toggle("open", state.compare?.name === name);
    };
    cell.hiveUpdate();
    box.addEventListener("click", (event) => {
      event.stopPropagation();
      event.preventDefault();
      state.selection = toggleGlyph(state.selection, name, cellState(name) !== 2);
      renderByHand();
      changed();
    });
    cell.addEventListener("click", () => openCompare(name));
    queueDraw(canvas, name, glyph.change === "deleted" ? state.preview.intoHead : state.preview.fromHead, null, glyph.change === "deleted" ? "deleted" : "");
    return cell;
  }

  function refreshGrid() {
    for (const element of rowElements.values()) element.hiveUpdate?.();
  }

  // --- drawing the versions (versionglyph.js), queued, kept --------------------------

  const drawQueue = [];
  let drawing = 0;

  // `first`: drawn before the grid's cells (side by side, the conflicts).
  function queueDraw(canvas, glyphName, commit, layerName, emptyText = "", first = false) {
    const job = { canvas, glyphName, commit, layerName, emptyText };
    canvas.hiveJob = job;
    const key = `${commit}\u0000${glyphName}\u0000${layerName || ""}`;
    if (drawnCache.has(key)) {
      requestAnimationFrame(() => drawnInto(canvas, drawnCache.get(key), emptyText || "not drawn"));
      return;
    }
    if (first) drawQueue.unshift(job);
    else drawQueue.push(job);
    pumpDraws();
  }

  // A drawing in its canvas; side by side, a drawing simplified by the
  // server's budget (versionglyph: too deep, a box) says so under it, in
  // words (in the grid, the thumbnail's mark and title say it).
  function drawnInto(canvas, result, emptyText) {
    ctx.drawOutline(canvas, result, emptyText);
    const figure = canvas.closest?.("figure");
    if (!figure) return;
    figure.querySelector("small.simplified-note")?.remove();
    if (result?.simplified) {
      const text = result.simplification || "Simplified: some components are not drawn.";
      figure.append(el("small", { class: "simplified-note" }, [text]));
    }
  }

  function cancelDraw(canvas) {
    const job = canvas.hiveJob;
    if (!job) return;
    job.cancelled = true;
    const index = drawQueue.indexOf(job);
    if (index !== -1) drawQueue.splice(index, 1);
  }

  // Fontra's page draws itself (a glyph's file per request); elsewhere the
  // server draws (glyph-outline, in the history work): one at a time.
  const drawsAtOnce = ctx.fontController ? DRAWS_AT_ONCE : 1;

  function pumpDraws() {
    while (drawing < drawsAtOnce && drawQueue.length) {
      const job = drawQueue.shift();
      if (job.cancelled) continue;
      drawing++;
      drawVersion(job.glyphName, job.commit, job.layerName)
        .then((result) => {
          if (!job.cancelled) drawnInto(job.canvas, result, job.emptyText || "not on this side");
        })
        .catch((error) => console.warn("Fontra Hive: a glyph could not be drawn", error))
        .finally(() => {
          drawing--;
          pumpDraws();
        });
    }
  }

  // A glyph at a commit: its version and its components loaded once per
  // commit, the font's axes asked once per commit, the drawing kept per
  // (commit, glyph, layer).
  async function drawVersion(glyphName, commit, layerName) {
    const key = `${commit}\u0000${glyphName}\u0000${layerName || ""}`;
    if (drawnCache.has(key)) return drawnCache.get(key);
    const module = ctx.versionGlyph;
    const json = async (route, params) => {
      try {
        return await getJSON(`${base}/${route}?${new URLSearchParams(params)}`);
      } catch (error) {
        return null;
      }
    };
    let version = versionCache.get(commit);
    if (!version) {
      version = { glyphs: new Map(), loading: new Map(), fontData: null };
      version.fontData = ctx.fontController ? json("font-axes", { ref: commit }) : Promise.resolve(null);
      versionCache.set(commit, version);
    }
    // One request per glyph and commit, even when two cells ask at once.
    const fetchGlyph = (name) => {
      if (!version.loading.has(name)) version.loading.set(name, json("glyph", { glyph: name, ref: commit }));
      return version.loading.get(name);
    };
    await module.loadVersionGlyphs(glyphName, fetchGlyph, version.glyphs);
    const glyph = version.glyphs.get(glyphName);
    let result = null;
    if (glyph) {
      const layer = layerName && glyph.layers?.[layerName] ? layerName : module.pickLayerName(glyph, null);
      result = await module.drawVersionGlyph({
        glyphName,
        glyphs: version.glyphs,
        fontData: await version.fontData,
        layerName: layer,
        fontController: ctx.fontController,
        fetchOutline: (params) => json("glyph-outline", { ...params, ref: commit }),
      });
    }
    drawnCache.set(key, result);
    return result;
  }

  // --- side by side ---------------------------------------------------------------

  function openCompare(name, layer = null) {
    state.compare = { name, layer };
    compareBox.hidden = false;
    renderCompareBoxes();
    refreshGrid();
    compareBox.scrollIntoView?.({ block: "nearest" });
  }

  function renderCompareBoxes() {
    const { name, layer } = state.compare;
    const glyph = state.preview.catalog.glyphs?.[name] || {};
    const changedSources = (state.preview.catalog.units || [])
      .filter((u) => u.key[0] === "source" && u.key[1] === name)
      .map((u) => u.key[2]);
    const statuses = statusDefinitions();
    const statusLabel = (value) => {
      const found = statuses.find((d) => Number(d.value) === Number(value));
      return found ? String(found.label) : value == null ? "no status" : `status ${value}`;
    };
    const sourceChips = changedSources.map((layerName) => {
      const source = glyph.sources?.[layerName] || {};
      const def = statuses.find((d) => Number(d.value) === Number(source.status));
      const dot = el("span", { class: "dot" });
      if (def?.color) dot.style.background = `rgba(${def.color.slice(0, 3).map((c) => Math.round(c * 255)).join(",")},${def.color[3] ?? 1})`;
      return el("button", {
        class: `source-chip${layer === layerName ? " chosen" : ""}`,
        "data-layer": layerName,
        onclick: () => openCompare(name, layerName),
      }, [dot, el("span", {}, [sourceName(source, layerName)]), el("small", {}, [statusLabel(source.status)])]);
    });
    const sideCanvas = (commit, emptyText) => {
      const canvas = el("canvas", { class: "compare-thumb" });
      queueDraw(canvas, name, commit, layer, emptyText, true);
      return canvas;
    };
    const cps = (glyph.codePoints || []).map((cp) => `U+${cp.toString(16).toUpperCase().padStart(4, "0")}`);
    const changeWords = { created: `new on ${from}`, deleted: `deleted on ${from}`, changed: `changed on ${from}` };
    const s = cellState(name);
    const box = el("input", { type: "checkbox", class: "compare-box" });
    setBox(box, s);
    box.addEventListener("click", (event) => {
      event.preventDefault();
      state.selection = toggleGlyph(state.selection, name, cellState(name) !== 2);
      changed();
    });
    compareBox.replaceChildren(
      el("div", { class: "compare-head" }, [
        el("b", {}, [name]),
        el("small", {}, [[cps.join(" "), changeWords[glyph.change] || "", glyph.renamed ? `renamed from ${glyph.renamed}` : "",
          (glyph.authors || []).length ? `by ${glyph.authors.join(", ")}` : ""].filter(Boolean).join(" · ")]),
        el("label", { class: "inline take" }, [box, "Take it"]),
        el("button", { class: "remove close-compare", title: "Close", onclick: () => {
          state.compare = null;
          compareBox.hidden = true;
          refreshGrid();
        } }, ["×"]),
      ]),
      el("div", { class: "compare-sides" }, [
        el("figure", { class: "side-from" }, [sideCanvas(state.preview.fromHead, `not on ${from}`), el("figcaption", {}, [from])]),
        el("figure", { class: "side-into" }, [sideCanvas(state.preview.intoHead, `not on ${into}`), el("figcaption", {}, [into])]),
      ]),
      el("div", { class: "compare-sources" }, sourceChips.length
        ? [el("small", {}, ["Sources changed:"]), ...sourceChips]
        : [el("small", {}, ["No source changed: the glyph's other data did."])])
    );
  }

  // --- what travels with the selection ----------------------------------------------

  function addedWords(added) {
    const catalog = state.preview.catalog;
    const byKind = new Map();
    for (const key of added) {
      const glyph = key[1];
      const info = catalog.glyphs?.[glyph] || {};
      let words;
      if (key[0] === "info") words = "their rows of glyph info";
      else if (key[0] === "file") words = "the background images they use";
      else if (info.change === "created") words = "the whole of the glyphs new on the branch";
      else if (info.change === "deleted") words = "the whole of the glyphs deleted on the branch";
      else words = "the other half of renamed glyphs";
      if (!byKind.has(words)) byKind.set(words, new Set());
      if (glyph && key[0] !== "file") byKind.get(words).add(glyph);
    }
    return [...byKind].map(([words, names]) => (names.size ? `${words} (${ctx.listNames([...names].sort(compareNames), 6)})` : words));
  }

  function renderDeps() {
    const result = state.result;
    const items = [];
    if (result.added.length) {
      items.push(el("li", { class: "dep-added" }, [
        `Taken along, so that the font holds together: ${addedWords(result.added).join("; ")}.`,
      ]));
    }
    const signalled = result.signalled;
    if (signalled.components.glyphs.length) {
      const n = signalled.components.glyphs.length;
      const button = el("button", { class: "pill plain small add-components" }, ["Add them?"]);
      button.addEventListener("click", () => {
        const add = new Set(state.selection.add);
        for (const name of signalled.components.components) add.add(name);
        state.selection.remove = state.selection.remove.filter((r) => !signalled.components.components.includes(r));
        state.selection.add = [...add];
        changed();
      });
      items.push(el("li", { class: "dep-components" }, [
        `${plural(n, "selected glyph uses", "selected glyphs use")} components changed on this branch that you didn't select: `,
        el("b", {}, [ctx.listNames(signalled.components.components, 8)]),
        ". ",
        button,
      ]));
    }
    if (signalled.usedOnTarget.length) {
      const top = signalled.usedOnTarget.slice(0, 3).map((u) => `${u.glyph} is used by ${plural(u.count, "glyph")} on ${into}`);
      const more = signalled.usedOnTarget.length - 3;
      items.push(el("li", { class: "dep-used" }, [
        `${top.join("; ")}${more > 0 ? `; and ${plural(more, "other component")}` : ""}. Their look changes there too.`,
      ]));
    }
    if (signalled.features.length) {
      items.push(el("li", { class: "dep-features" }, [
        `The features name glyphs ${into} will not have: ${ctx.listNames(signalled.features, 8)}.`,
      ]));
    }
    if (state.dry?.blocking) {
      items.push(el("li", { class: "dep-blocking" }, [state.dry.blocking]));
    }
    const status = state.dryPending
      ? el("p", { class: "note checking" }, ["Checking what the merge would do…"])
      : state.dryError
        ? el("p", { class: "note problem" }, [state.dryError])
        : null;
    depsBox.replaceChildren(
      ...(items.length ? [el("h4", {}, ["What goes with it"]), el("ul", { class: "deps-list" }, items)] : []),
      ...(status ? [status] : [])
    );
  }

  // --- the server's word: dryRun, once the selection is still ------------------------

  function mergeBody() {
    const body = {
      resolutions: state.resolutions,
    };
    if (state.resolveAll) body.resolveAll = state.resolveAll;
    const groupsChosen = [];
    for (const [key, side] of state.groupSides) {
      const group = conflictGroups().find((g) => g.key === key);
      if (group?.rule) groupsChosen.push({ rule: group.rule, side });
    }
    if (groupsChosen.length) body.resolveGroups = groupsChosen;
    if (state.preset) {
      body.preset = { id: state.preset.id, version: state.preset.version };
      const sets = {};
      for (const part of ["include", "exclude"]) {
        for (const rule of state.selection[part]) {
          if (rule.type === "glyphSet" && Array.isArray(rule.glyphs)) sets[rule.name] = rule.glyphs;
        }
      }
      body.glyphSets = sets;
      if (state.preset.changed) body.selection = workingSelection();
    } else {
      body.selection = workingSelection();
    }
    return body;
  }

  function scheduleDryRun() {
    clearTimeout(dryTimer);
    if (!state.result || !(state.result.units.length + state.result.added.length)) {
      state.dry = null;
      state.dryPending = false;
      renderDeps();
      renderConflicts();
      updateButton();
      return;
    }
    state.dryPending = true;
    updateButton();
    dryTimer = setTimeout(dryRun, ctx.dryRunDelay ?? DRY_RUN_DELAY_MS);
  }

  async function dryRun() {
    const id = ++dryId;
    const preview = state.preview;
    state.dryPending = true;
    state.dryError = null;
    renderDeps();
    try {
      const query = new URLSearchParams({ from, into, fromHead: preview.fromHead, intoHead: preview.intoHead });
      const answer = await postMerge(query, { ...mergeBody(), dryRun: true });
      if (id !== dryId || state.destroyed) return;
      state.dry = answer;
      // Those still open and those the choices settle: all of them shown.
      for (const conflict of [...(answer.conflicts || []), ...(answer.resolved || [])]) {
        const { side, ...rest } = conflict;
        state.conflicts.set(conflict.path, rest);
      }
    } catch (error) {
      if (id !== dryId || state.destroyed) return;
      state.dry = null;
      handleRefusal(error, true);
    } finally {
      if (id === dryId) {
        state.dryPending = false;
        renderDeps();
        renderConflicts();
        updateButton();
      }
    }
  }

  async function postMerge(query, body) {
    const response = await hiveFetch(`${base}/merge?${query}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const text = await response.text();
    if (!response.ok) {
      const error = new Error(text || `Error ${response.status}`);
      error.status = response.status;
      try {
        error.json = JSON.parse(text);
      } catch (e) {
        // plain text
      }
      throw error;
    }
    return JSON.parse(text);
  }

  // A refusal said in words; a 409 that asks for a new look gives the button
  // that does it.
  function handleRefusal(error, quiet) {
    const text = error.message || "";
    if (error.status === 409 && error.json?.blocking) {
      state.dry = { ...(state.dry || {}), blocking: error.json.blocking };
      return;
    }
    if (error.status === 409 && error.json?.conflicts) {
      for (const conflict of error.json.conflicts) state.conflicts.set(conflict.path, conflict);
      return;
    }
    if (error.status === 409 && /look again|changed meanwhile|changed since/i.test(text)) {
      state.stale = /preset/i.test(text) ? text : "The branches changed since this look: look again before merging.";
      renderStale();
      return;
    }
    const words = text.replace(/^\d+ /, "");
    if (quiet) state.dryError = words;
    else errorLine.textContent = words;
  }

  function renderStale() {
    errorLine.replaceChildren(
      el("span", {}, [state.stale]),
      " ",
      el("button", { class: "pill plain small look-again", onclick: () => lookAgain() }, ["Look again"])
    );
    updateButton();
  }

  // A new look (the preview, the preset at its new version), the
  // selection kept.
  async function lookAgain() {
    errorLine.textContent = "";
    state.stale = null;
    state.dry = null;
    const kept = state.selection;
    const preset = state.preset;
    await load();
    if (preset) {
      await choosePreset(preset.id);
      if (preset.changed) {
        state.selection = kept;
        state.preset.changed = true;
        state.preset.snapshot = null;
        renderRules();
        changed();
      }
    } else {
      state.selection = kept;
      renderRules();
      changed();
    }
  }

  // --- the conflicts of the units chosen ---------------------------------------------

  // Groups of the conflicts: those of the grid's groups that have some.
  function conflictGroups() {
    const conflicts = allConflicts();
    const names = new Set(conflicts.map((c) => c.glyph).filter(Boolean));
    return groups
      .map((g) => ({ ...g, conflicted: g.names.filter((n) => names.has(n)) }))
      .filter((g) => g.conflicted.length);
  }

  function sideOf(conflict) {
    if (state.resolutions[conflict.path]) return state.resolutions[conflict.path];
    if (conflict.glyph) {
      for (const group of groups) {
        if (state.groupSides.has(group.key) && group.rule && group.names.includes(conflict.glyph)) {
          return state.groupSides.get(group.key);
        }
      }
    }
    return state.resolveAll;
  }

  function allConflicts() {
    return [...state.conflicts.values()];
  }

  function unresolved() {
    return allConflicts().filter((c) => !sideOf(c));
  }

  function sideLabels() {
    if (into === ctx.defaultBranch && !ctx.take) {
      const target = into.charAt(0).toUpperCase() + into.slice(1);
      return { theirs: "Branch everywhere", ours: `${target} everywhere` };
    }
    return { theirs: `${from} everywhere`, ours: `${into} everywhere` };
  }

  function resolutionChanged() {
    renderConflicts();
    updateButton();
    // The server's word on what is chosen now (blocking, title).
    state.dry = { ...state.dry, blocking: null };
    scheduleDryRunKeepConflicts();
  }

  function scheduleDryRunKeepConflicts() {
    clearTimeout(dryTimer);
    state.dryPending = true;
    updateButton();
    dryTimer = setTimeout(dryRun, ctx.dryRunDelay ?? DRY_RUN_DELAY_MS);
  }

  function renderConflicts() {
    const conflicts = allConflicts();
    const local = state.result?.conflicts || 0;
    if (!conflicts.length) {
      conflictsBox.replaceChildren(
        ...(local && state.dryPending
          ? [el("p", { class: "note" }, [`The branch has ${plural(local, "conflict")} with ${into}: checking those of your choice…`])]
          : [])
      );
      return;
    }
    const labels = sideLabels();
    const everywhere = (side) =>
      el("button", {
        class: `pill plain small everywhere${state.resolveAll === side ? " chosen" : ""}`,
        "data-side": side,
        onclick: () => {
          state.resolveAll = state.resolveAll === side ? null : side;
          resolutionChanged();
        },
      }, [labels[side]]);
    const left = unresolved().length;
    const head = el("h4", {}, [
      `${plural(conflicts.length, "conflict")} among the changes you chose: changed differently on both sides.` +
        (left ? ` ${number(left)} still to choose.` : " All chosen."),
    ]);
    const groupRows = conflictGroups()
      .filter((g) => g.rule)
      .map((g) => {
        const current = state.groupSides.get(g.key);
        const pick = (side, label) =>
          el("button", {
            class: `side-pick${current === side ? " chosen" : ""}`,
            "data-side": side,
            onclick: () => {
              if (state.groupSides.get(g.key) === side) state.groupSides.delete(g.key);
              else state.groupSides.set(g.key, side);
              resolutionChanged();
            },
          }, [label]);
        return el("div", { class: "conflict-group", "data-group": g.key }, [
          el("span", { class: "what" }, [g.key, el("small", {}, [plural(g.conflicted.length, "conflict")])]),
          pick("theirs", `Take ${from}`),
          pick("ours", `Keep ${into}`),
        ]);
      });
    const rows = conflicts.slice(0, state.conflictsShown).map((c) => conflictRow(c));
    const more = conflicts.length - state.conflictsShown;
    conflictsBox.replaceChildren(
      head,
      el("div", { class: "everywhere-row" }, [everywhere("theirs"), everywhere("ours")]),
      ...(groupRows.length ? [el("div", { class: "conflict-groups" }, [el("small", {}, ["By group:"]), ...groupRows])] : []),
      el("div", { class: "merge-conflicts" }, rows),
      more > 0
        ? el("button", {
            class: "pill plain small more-conflicts",
            onclick: () => {
              state.conflictsShown += CONFLICTS_PAGE;
              renderConflicts();
            },
          }, [`Show ${Math.min(more, CONFLICTS_PAGE)} more (${number(more)} left)`])
        : null
    );
  }

  function conflictRow(conflict) {
    const side = sideOf(conflict);
    const choose = (which) => {
      if (state.resolutions[conflict.path] === which) delete state.resolutions[conflict.path];
      else state.resolutions[conflict.path] = which;
      resolutionChanged();
    };
    const button = (which, label, commit) => {
      const canvas = conflict.kind === "glyph" && conflict.glyph ? el("canvas", { class: "thumb" }) : null;
      if (canvas) queueDraw(canvas, conflict.glyph, commit, layerOfConflict(conflict), "deleted", true);
      return el("button", {
        class: `side${side === which ? " chosen" : ""}`,
        "data-side": which,
        onclick: () => choose(which),
      }, [canvas, el("span", {}, [label])]);
    };
    const what = conflict.glyph ? `“${conflict.glyph}”` : ctx.fileLabels[conflict.path] || conflict.path;
    const detail = conflict.deleted
      ? `deleted on ${conflict.deleted === "ours" ? into : from}, changed on the other`
      : (conflict.parts || []).map((part) => partWords(conflict.glyph, part)).join(", ");
    return el("div", { class: "merge-conflict", "data-path": conflict.path }, [
      el("div", { class: "what" }, [el("b", {}, [what]), el("small", {}, [detail])]),
      el("div", { class: "sides" }, [
        button("ours", `Keep ${into}`, state.preview.intoHead),
        button("theirs", `Take ${from}`, state.preview.fromHead),
      ]),
    ]);
  }

  // A glyph source by its name, else by its font source's (a glyph source
  // can be unnamed: "::fontra000" is only its layer).
  function sourceName(source, layerName) {
    const fontSources = state.preview.catalog.fontSources || {};
    return source?.name || fontSources[source?.locationBase]?.name || layerName;
  }

  // "layer ::fontra000" (the server's words) said by the source's name.
  function partWords(glyphName, part) {
    if (!part.startsWith("layer ")) return part;
    const layerName = part.slice(6);
    const source = state.preview.catalog.glyphs?.[glyphName]?.sources?.[layerName];
    return source ? `source ${sourceName(source, layerName)}` : part;
  }

  function layerOfConflict(conflict) {
    for (const part of conflict.parts || []) {
      if (part.startsWith("layer ")) return part.slice(6);
      if (part.startsWith("source ")) {
        const glyph = state.preview.catalog.glyphs?.[conflict.glyph] || {};
        for (const [layerName, source] of Object.entries(glyph.sources || {})) {
          if (source.name === part.slice(7)) return layerName;
        }
      }
    }
    return null;
  }

  // --- the button -----------------------------------------------------------------

  function updateButton() {
    const result = state.result;
    let why = "";
    const units = result ? result.units.length + result.added.length : 0;
    // A domain closed to the person stops the whole merge, not a part that
    // leaves it alone: then the server's dry run says (403 otherwise).
    const closedOnly = (state.preview?.closedDomains || []).length > 0;
    if (!state.preview?.canMerge && !closedOnly) why = state.preview?.cannotMerge || `You cannot merge into ${into}.`;
    else if (!result || !units) {
      why = result
        ? nothingToTake(state.selection, state.prepared.areaTotals, from)
        : "Nothing chosen: a preset, a rule, or glyphs in the grid.";
    }
    else if (state.stale) why = state.stale;
    else if (state.dryPending) why = "Checking what the merge would do…";
    else if (state.dryError) why = state.dryError;
    else if (unresolved().length) why = `Choose a side for ${plural(unresolved().length, "conflict")} first.`;
    else if (state.dry?.blocking) why = state.dry.blocking;
    else if (state.dry?.closedDomains?.length) why = state.dry.cannotMerge || "A part of this is closed to you.";
    else if (!state.dry) why = "Checking what the merge would do…";
    mergeButton.textContent = result && units ? mergeLabel(result, { from, into, take: ctx.take }) : ctx.take ? "Take" : "Merge";
    mergeButton.disabled = !!why;
    whyLine.textContent = why;
    // Nothing chosen, nothing to take: said, not a problem.
    whyLine.classList.toggle("problem", !!why && !/^Checking|^Nothing chosen|nothing to take\.$/.test(why));
    container.dataset.ready = why ? "" : "yes";
  }

  mergeButton.addEventListener("click", async () => {
    mergeButton.disabled = true;
    const label = mergeButton.textContent;
    mergeButton.textContent = ctx.take ? "Taking…" : "Merging…";
    errorLine.textContent = "";
    const started = performance.now();
    try {
      const preview = state.preview;
      const query = new URLSearchParams({ from, into, fromHead: preview.fromHead, intoHead: preview.intoHead });
      const done = await postMerge(query, mergeBody());
      state.timings.push({ what: "merge", ms: performance.now() - started });
      showDone(done);
    } catch (error) {
      mergeButton.textContent = label;
      handleRefusal(error, false);
      if (error.status === 409 && (error.json?.blocking || error.json?.conflicts)) {
        renderDeps();
        renderConflicts();
      }
      updateButton();
    }
  });

  function showDone(done) {
    ctx.onDone?.(done);
    const n = (done.glyphs || []).length;
    const left = done.left ?? 0;
    const branchState = left > 0
      ? `${from}: partly merged · ${plural(left, "change")} left`
      : `${from}: everything it changed is now in ${into}`;
    worker?.terminate();
    worker = null;
    main.replaceChildren(
      el("p", { class: "done-line", style: "margin-top:0" }, [
        `${ctx.take ? "Taken" : "Merged"}: ${plural(n, "glyph")} changed in ${into}${done.title ? `, as “${done.title}”` : ""}.`,
      ]),
      el("p", { class: "left-line" }, [branchState]),
      el("div", { class: "footer" }, [
        el("button", { class: "pill plain", onclick: () => ctx.close() }, ["Close"]),
        ctx.onMerged
          ? el("button", { class: "pill blue open-target", onclick: () => { ctx.close(); ctx.onMerged(done); } }, [`Open ${into}`])
          : null,
      ])
    );
  }

  // --- Save as preset… --------------------------------------------------------------

  saveButton.addEventListener("click", () => {
    saveForm.hidden = !saveForm.hidden;
    if (!saveForm.hidden) renderSaveForm();
  });

  async function renderSaveForm() {
    saveForm.replaceChildren(el("p", { class: "note" }, ["…"]));
    let places = [];
    if (ctx.presetsPath) {
      try {
        const data = await getJSON(ctx.presetsPath);
        if (data.canChange) places.push({ value: "project", label: "This project", path: ctx.presetsPath });
        const org = data.organization;
        if (org?.canChange && org.login) {
          places.push({ value: "organization", label: org.name || org.login, path: `/api/orgs/${encodeURIComponent(org.login)}/merge-presets` });
        }
      } catch (error) {
        places = [];
      }
    }
    if (!places.length) {
      saveForm.replaceChildren(el("p", { class: "note" }, [
        ctx.presetsPath
          ? "Only the project's managers and admins, and the organization's owners, keep presets."
          : "Presets are kept with the accounts, which this server does not have.",
      ]));
      return;
    }
    const name = el("input", { class: "preset-name", maxlength: "100", placeholder: "e.g. Glyphs for round 2", "aria-label": "Name" });
    const where = el("select", { class: "preset-where", "aria-label": "Kept in" }, places.map((p) => el("option", { value: p.value }, [p.label])));
    const said = el("p", { class: "note save-said" });
    const save = el("button", { class: "pill blue small" }, ["Save"]);
    save.addEventListener("click", async () => {
      const title = name.value.trim();
      if (!title) {
        said.textContent = "A name first.";
        return;
      }
      save.disabled = true;
      said.textContent = "Saving…";
      try {
        const place = places.find((p) => p.value === where.value);
        await savePreset(place.path, title);
        said.textContent = `Saved as “${title}” in ${place.label.toLowerCase() === "this project" ? "this project" : place.label}.`;
        await loadPresets();
      } catch (error) {
        said.textContent = error.message;
      } finally {
        save.disabled = false;
      }
    });
    isolate(name);
    saveForm.replaceChildren(el("div", { class: "row" }, [name, where, save]), said);
    name.focus();
  }

  function isolate(element) {
    for (const type of ["keydown", "keyup", "keypress"]) element.addEventListener(type, (e) => e.stopPropagation());
  }

  async function hiveApi(path, body, method = "POST") {
    const response = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) {
      let detail = "";
      try {
        detail = (await response.json()).detail;
      } catch (error) {
        detail = response.statusText;
      }
      throw new Error(typeof detail === "string" && detail ? detail : `Error ${response.status}`);
    }
    return response.status === 204 ? null : response.json();
  }

  // The selection as a preset; a long list goes as a file (hive-api keeps
  // each version of it): the preset made with the first, the others added,
  // then the selection naming them.
  async function savePreset(path, title) {
    const selection = presetSelection(state.selection);
    const large = [];
    for (const part of ["include", "exclude"]) {
      selection[part].forEach((rule, index) => {
        if (rule.type === "list" && new TextEncoder().encode(rule.text).length > LIST_AS_FILE_BYTES) {
          large.push({ part, index, text: rule.text });
        }
      });
    }
    if (!large.length) {
      await hiveApi(path, { name: title, selection });
      return;
    }
    const fileName = (i) => `${title.replace(/[^\p{L}\p{N} ._-]+/gu, "").trim() || "list"}${i ? ` ${i + 1}` : ""}.txt`;
    const { preset } = await hiveApi(path, { name: title, file: { name: fileName(0), content: base64OfText(large[0].text) } });
    const presetPath = `${path}/${encodeURIComponent(preset.id)}`;
    const ids = [preset.files[0].id];
    for (let i = 1; i < large.length; i++) {
      const answer = await hiveApi(`${presetPath}/files`, { name: fileName(i), content: base64OfText(large[i].text) });
      ids.push(answer.file);
    }
    large.forEach((item, i) => {
      selection[item.part][item.index] = { type: "list", file: ids[i] };
    });
    await hiveApi(presetPath, { selection }, "PATCH");
  }

  // --- start ------------------------------------------------------------------------

  const started = (async () => {
    loadPresets();
    await load();
    renderRules();
  })();

  return {
    element: container,
    state,
    started,
    // For the tests and the measure.
    get timings() {
      return state.timings;
    },
    setSelection(selection) {
      state.selection = selection;
      state.beyondShown = state.glyphsShown = null;
      renderRules();
      changed();
    },
    choosePreset,
    lookAgain,
    destroy() {
      state.destroyed = true;
      abort?.abort();
      worker?.terminate();
      resizeObserver?.disconnect();
      clearTimeout(dryTimer);
    },
  };
}
