// What a selective merge takes, in the browser: the same resolution of a
// selection's rules as the server's (fontra_hive/mergeselect.py), on the
// catalog `merge-preview` sends. A test (tests/test_merge_select_js.py)
// checks that the two agree on the same data. Keep them in step: a change
// here is a change there.
//
// The Unicode blocks come from ./unicode-blocks.json, the server's table:
// loadUnicodeBlocks() fetches it once; resolve() takes it as an argument.
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.

export const SELECTION_VERSION = 1;
export const CATALOG_VERSION = 1;
export const MAX_LIST_BYTES = 1_000_000;
export const MAX_LIST_LINES = 100_000;
export const MAX_UNMATCHED_SAID = 50;
// The budget of a selection (with a merge's groups of conflicts), as the
// server's (check_size): beyond, SelectionTooLarge, before resolving.
export const MAX_ENTRIES = 100_000;
export const MAX_RANGES = 10_000;
export const MAX_GROUPS = 100;
// The rules of a selection, "include" and "exclude" together.
export const MAX_RULES = 20;
// A name pattern: one star, at the beginning or at the end.
export const MAX_PATTERN_LENGTH = 64;
// A source's or an author's name.
export const MAX_NAME_LENGTH = 256;
export const GLYPH_RULES = ["glyphSet", "unicode", "list", "pattern", "author", "period"];
export const UNIT_RULES = ["status", "source", "area", "everything"];
export const RULES = [...GLYPH_RULES, ...UNIT_RULES];
export const SELECTED_GLYPHS = "selectedGlyphs";
const OF_SELECTED_GLYPHS_AREAS = ["kerning", "glyphInfo"];

export class SelectionError extends Error {}
export class SelectionTooLarge extends SelectionError {}

let blocksPromise = null;

export function loadUnicodeBlocks() {
  if (!blocksPromise) {
    const url = new URL("./unicode-blocks.json", import.meta.url);
    blocksPromise = fetch(url).then((response) => response.json());
  }
  return blocksPromise;
}

// --- text: the same as the server's -------------------------------------------------

const SPACE = new Set([" ", "\t", "\r", " ", "　", "﻿"]);
const SEPARATORS = /[ \t 　,;]+/u;
const INLINE_COMMENT = /[ \t 　]#.*$/u;
const CODE_POINT = /^[Uu]\+([0-9A-Fa-f]{1,6})(?:\.\.[Uu]\+([0-9A-Fa-f]{1,6}))?$/;
const NUMBER = /^-?[0-9]+(\.[0-9]+)?$/;
const MAX_CODE_POINT = 0x10ffff;
// Fontra's glyph sets (fontra-core/src/parse-glyphset.js): a table's cells
// are separated by tabs, commas or semicolons; its code point column is hex,
// with or without "U+" or "0x".
const ROW = /[\t,;]/;
const HEX = /^0[xX]([0-9A-Fa-f]{1,6})$/;
const BARE_HEX = /^[0-9A-Fa-f]{4,6}$/;
// The code point Fontra reads in a name (glyph-data.js,
// getCodePointFromGlyphName), its glyph data aside.
const UNI_NAME = /^uni([0-9A-F]{4,5})$/;
const U_NAME = /^u([0-9A-F]{5,6})$/;
const ASCII = /^[\x00-\x7f]*$/;

function strip(text) {
  const chars = [...text];
  let start = 0;
  let end = chars.length;
  while (start < end && SPACE.has(chars[start])) start++;
  while (end > start && SPACE.has(chars[end - 1])) end--;
  return chars.slice(start, end).join("");
}

// Python's order: by code point (JavaScript's own sort is by UTF-16 unit).
export function compareNames(a, b) {
  const x = [...a];
  const y = [...b];
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    const d = x[i].codePointAt(0) - y[i].codePointAt(0);
    if (d) return d;
  }
  return x.length - y.length;
}

function sorted(names) {
  return [...names].sort(compareNames);
}

export function parseCodePoints(token) {
  const match = CODE_POINT.exec(token);
  if (!match) return null;
  const first = parseInt(match[1], 16);
  const last = match[2] ? parseInt(match[2], 16) : first;
  if (first > last || last > MAX_CODE_POINT) return null;
  return [first, last];
}

export function parseRanges(text) {
  const ranges = [];
  for (const token of strip(text || "").split(SEPARATORS)) {
    if (!token) continue;
    const found = parseCodePoints(token);
    if (!found) throw new SelectionError(`Not a code point or a range: ${token}`);
    ranges.push(found);
  }
  return ranges;
}

// The lines of a text as an editor counts them: a last line break does not
// open one more (hive-api counts a preset's file the same way).
export function countLines(text) {
  if (!text) return 0;
  return text.split("\n").length - (text.endsWith("\n") ? 1 : 0);
}

function listLimits(text) {
  if (typeof text !== "string") throw new SelectionError("A list is text.");
  if (new TextEncoder().encode(text).length > MAX_LIST_BYTES) {
    throw new SelectionError("A list is 1 MB at most.");
  }
  if (countLines(text) > MAX_LIST_LINES) {
    throw new SelectionError("A list is 100,000 lines at most.");
  }
}

export function listLines(text) {
  listLimits(text);
  const lines = text.split("\n");
  const entries = [];
  lines.forEach((raw, i) => {
    let line = strip(raw);
    if (!line || line.startsWith("#")) return;
    line = strip(line.replace(INLINE_COMMENT, ""));
    if (line) entries.push([i + 1, line]);
  });
  return entries;
}

function number(value) {
  if (typeof value === "number") return value;
  if (typeof value === "string" && NUMBER.test(value)) return Number(value);
  return null;
}

const keyOf = (unit) => JSON.stringify(unit);

// --- the catalog ------------------------------------------------------------------------

class Font {
  constructor(catalog) {
    if (!catalog || catalog.version !== CATALOG_VERSION) {
      throw new SelectionError("This preview is from another version of Hive: look again.");
    }
    this.glyphMap = catalog.glyphMap || {};
    this.glyphs = catalog.glyphs || {};
    this.units = (catalog.units || []).map((u) => [u.key, u]);
    this.groups = catalog.groups || {};
    this.fontSources = catalog.fontSources || {};
    this.featureGlyphs = catalog.featureGlyphs || [];
    this.names = sorted(new Set([...Object.keys(this.glyphMap), ...Object.keys(this.glyphs)]));
    this.byGlyph = new Map();
    for (const [key, record] of this.units) {
      if (record.glyph != null) {
        if (!this.byGlyph.has(record.glyph)) this.byGlyph.set(record.glyph, []);
        this.byGlyph.get(record.glyph).push(key);
      }
    }
    this._cmap = null;
    this._codes = null;
  }

  get cmap() {
    if (!this._cmap) {
      this._cmap = new Map();
      for (const name of sorted(Object.keys(this.glyphMap))) {
        for (const cp of this.glyphMap[name] || []) {
          if (!this._cmap.has(cp)) this._cmap.set(cp, name);
        }
      }
    }
    return this._cmap;
  }

  // The cmap's code points, sorted: a range is looked up in it.
  get codes() {
    if (!this._codes) this._codes = [...this.cmap.keys()].sort((a, b) => a - b);
    return this._codes;
  }

  // The glyphs of the code points from lo to hi, in code point order.
  inRange(lo, hi) {
    const codes = this.codes;
    const found = [];
    for (let i = lowerBound(codes, lo); i < codes.length && codes[i] <= hi; i++) {
      found.push(this.cmap.get(codes[i]));
    }
    return found;
  }

  hasRange(lo, hi) {
    const codes = this.codes;
    const i = lowerBound(codes, lo);
    return i < codes.length && codes[i] <= hi;
  }

  has(name) {
    return Object.prototype.hasOwnProperty.call(this.glyphMap, name);
  }

  isChanged(name) {
    return Object.prototype.hasOwnProperty.call(this.glyphs, name);
  }

  codePoints(name) {
    if (this.has(name)) return this.glyphMap[name] || [];
    return (this.glyphs[name] || {}).codePoints || [];
  }
}

// --- one rule ---------------------------------------------------------------------------

// The code point Fontra reads in a glyph name: uni4E00, u1F600.
export function nameCodePoint(name) {
  const match = UNI_NAME.exec(name) || U_NAME.exec(name);
  if (!match) return null;
  const cp = parseInt(match[1], 16);
  return cp <= MAX_CODE_POINT ? cp : null;
}

// U+4E00 or a range, 0x4E00, and with `bare` four to six hex digits (a code
// point column of Fontra's tables): [first, last]; null: not a code point.
function cellCodePoints(token, bare) {
  const found = parseCodePoints(token);
  if (found) return found;
  let match = HEX.exec(token);
  let value = match ? parseInt(match[1], 16) : null;
  if (!match && bare && BARE_HEX.test(token)) value = parseInt(token, 16);
  if (value === null || value > MAX_CODE_POINT) return null;
  return [value, value];
}

function mapped(cps, font) {
  const found = [];
  for (const cp of cps) {
    if (font.cmap.has(cp)) found.push(font.cmap.get(cp));
  }
  return found;
}

// The first index of a sorted array whose value is >= value (bisect_left).
function lowerBound(sortedValues, value) {
  let lo = 0;
  let hi = sortedValues.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (sortedValues[mid] < value) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

// The first index whose value is > value (bisect_right).
function upperBound(sortedValues, value) {
  let lo = 0;
  let hi = sortedValues.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (sortedValues[mid] <= value) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

// Ranges of code points, sorted and merged where they overlap or touch.
function merged(spans) {
  const result = [];
  const sortedSpans = [...spans].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  for (const [lo, hi] of sortedSpans) {
    const last = result[result.length - 1];
    if (last && lo <= last[1] + 1) last[1] = Math.max(last[1], hi);
    else result.push([lo, hi]);
  }
  return result;
}

// A glyph name of the font; else the code point Fontra reads in a name
// (nothing more, even if no glyph has it); else characters, each giving its
// glyph by the cmap: a line of one word, one character, or a word that is
// not ASCII (a glyph name is).
function word(token, font, alone) {
  if (font.has(token)) return [token];
  const cp = nameCodePoint(token);
  if (cp !== null) return mapped([cp], font);
  const chars = [...token];
  if (alone || chars.length === 1 || !ASCII.test(token)) {
    return mapped(chars.map((ch) => ch.codePointAt(0)), font);
  }
  return [];
}

// One entry of a list, as readLine says, its glyphs given as names, or as
// ranges of code points (spans) whose glyphs are named once all the list's
// ranges are merged (the server's _entries).
function entriesOf(line, font) {
  if (font.has(line)) return [[line, [line], []]];
  const tokens = line.split(SEPARATORS).filter((t) => t);
  if (tokens.length === 1) {
    const cps = cellCodePoints(tokens[0], true);
    if (cps) return [[line, [], [cps]]];
    return [[line, word(tokens[0], font, true), []]];
  }
  if (ROW.test(line) || tokens.some((t) => cellCodePoints(t, false) !== null)) {
    const cells = tokens.map((t) => [t, font.has(t) ? null : cellCodePoints(t, true)]);
    const spans = cells.filter(([, cps]) => cps).map(([, cps]) => cps);
    if (spans.some(([lo, hi]) => font.hasRange(lo, hi))) return [[line, [], spans]];
    const found = cells.filter(([, cps]) => !cps).flatMap(([t]) => word(t, font, false));
    return [[line, found, []]];
  }
  return tokens.map((t) => [t, word(t, font, false), []]);
}

// One entry of a list: [[what is said when it matches nothing, its glyphs]].
// The same as the server's read_line (mergeselect.py), which says how.
export function readLine(line, font) {
  return entriesOf(line, font).map(([entry, names, spans]) => [
    entry,
    [...names, ...spans.flatMap(([lo, hi]) => font.inRange(lo, hi))],
  ]);
}

// --- a glyph set of Fontra, with its options (glyph_set_options, read_glyph_set) ---

export const GLYPH_SET_FORMATS = ["glyph-names", "tsv/csv"];
const JS_SPACES = /\s+/;
const LINE_BREAK = /\r?\n/;

// parseInt for a string or a number (a number: truncated); null for NaN.
function jsParseInt(value, radix) {
  if (typeof value === "number") return Number.isFinite(value) ? Math.trunc(value) + 0 : null;
  if (typeof value !== "string") return null;
  const number = parseInt(value, radix);
  return Number.isNaN(number) ? null : number + 0;
}

function column(value) {
  return typeof value === "number" || typeof value === "string" ? jsParseInt(value) : null;
}

export function glyphSetOptions(rule) {
  const options = rule.options;
  if (options === undefined || options === null) return null;
  if (typeof options !== "object" || Array.isArray(options)) {
    throw new SelectionError("A glyph set's options are an object.");
  }
  const dataFormat = options.dataFormat || "glyph-names";
  if (!GLYPH_SET_FORMATS.includes(dataFormat)) throw new SelectionError("Unknown glyph set format.");
  return {
    dataFormat,
    commentChars: typeof options.commentChars === "string" ? options.commentChars : "",
    hasHeader: options.hasHeader === true,
    glyphNameColumn: options.glyphNameColumn ?? null,
    codePointColumn: options.codePointColumn ?? null,
    codePointIsDecimal: options.codePointIsDecimal === true,
  };
}

function stripComments(line, chars) {
  for (const ch of chars) {
    const index = line.indexOf(ch);
    if (index >= 0) line = line.slice(0, index);
  }
  return line;
}

function rowSeparator(lines) {
  let tabs = 0;
  let commas = 0;
  let semicolons = 0;
  for (const line of lines.slice(0, 200)) {
    for (const ch of line) {
      if (ch === "\t") tabs++;
      else if (ch === ",") commas++;
      else if (ch === ";") semicolons++;
    }
  }
  if (tabs > commas && tabs > semicolons) return "\t";
  return commas > semicolons ? "," : ";";
}

function cellOf(row, index) {
  return index !== null && index >= 0 && index < row.length ? row[index] : "";
}

function hexCodePoint(cell) {
  if (cell.startsWith("U+") || cell.startsWith("0x")) cell = cell.slice(2);
  return jsParseInt(cell, 16);
}

// A glyph set as Fontra reads it (fontra-core/src/parse-glyphset.js), with
// its options: [[what is said when it matches nothing, glyph name, code
// point or null]]. A header is not an entry. The same as read_glyph_set.
export function readGlyphSet(text, options) {
  listLimits(text);
  if (text.startsWith("\ufeff")) text = text.slice(1);
  const lines = text.split(LINE_BREAK);
  const comments = options.commentChars;
  const entries = [];
  if (options.dataFormat === "glyph-names") {
    for (let line of lines) {
      line = stripComments(line, comments).trim();
      if (!line) continue;
      for (const name of line.split(JS_SPACES)) if (name) entries.push([name, name, null]);
    }
    return entries;
  }
  const separator = rowSeparator(lines);
  let nameColumn = column(options.glyphNameColumn);
  let codePointColumn = column(options.codePointColumn);
  let header = null;
  if (!options.hasHeader && nameColumn === null && codePointColumn === null) {
    throw new SelectionError(
      "Without a header, a glyph set's name and code point columns are numbers, from 0."
    );
  }
  for (let line of lines) {
    line = stripComments(line, comments);
    const row = line.split(separator).map((cell) => cell.trim());
    if (header === null && options.hasHeader) {
      header = row;
      for (const key of ["glyphNameColumn", "codePointColumn"]) {
        const wanted = options[key];
        if (typeof wanted !== "string" || !wanted) continue;
        if ((key === "glyphNameColumn" ? nameColumn : codePointColumn) !== null) continue;
        const index = header.indexOf(wanted);
        if (index < 0) throw new SelectionError(`The glyph set's header has no column ${wanted}.`);
        if (key === "glyphNameColumn") nameColumn = index;
        else codePointColumn = index;
      }
      continue;
    }
    const name = cellOf(row, nameColumn);
    const cell = cellOf(row, codePointColumn);
    let codePoint = null;
    if (cell) codePoint = options.codePointIsDecimal ? jsParseInt(cell) : hexCodePoint(cell);
    if (!name && !codePoint) continue;
    entries.push([line.trim(), name, codePoint || null]);
  }
  return entries;
}

// The font's glyph for an entry of a glyph set, as Fontra's overview finds
// it (glyph_set_glyph): by its code point, else by its name.
export function glyphSetGlyph(name, codePoint, font) {
  if (!codePoint && name) codePoint = nameCodePoint(name);
  if (codePoint) return font.cmap.get(codePoint) ?? null;
  return font.has(name) ? name : null;
}

function matchList(rule, font) {
  const names = new Set();
  const unmatched = [];
  let count = 0;
  const options = glyphSetOptions(rule);
  if (options !== null) {
    for (const [entry, name, codePoint] of readGlyphSet(rule.text ?? "", options)) {
      const found = glyphSetGlyph(name, codePoint, font);
      if (found !== null) {
        names.add(found);
      } else {
        count++;
        if (unmatched.length < MAX_UNMATCHED_SAID) unmatched.push(entry);
      }
    }
    return [names, { count, entries: unmatched }];
  }
  const spans = [];
  for (const [, line] of listLines(rule.text ?? "")) {
    for (const [entry, found, ranges] of entriesOf(line, font)) {
      if (found.length) {
        found.forEach((n) => names.add(n));
      } else if (ranges.length && ranges.some(([lo, hi]) => font.hasRange(lo, hi))) {
        spans.push(...ranges);
      } else {
        count++;
        if (unmatched.length < MAX_UNMATCHED_SAID) unmatched.push(entry);
      }
    }
  }
  // The ranges merged first: each code point of the font looked at once.
  for (const [lo, hi] of merged(spans)) {
    for (const n of font.inRange(lo, hi)) names.add(n);
  }
  return [names, { count, entries: unmatched }];
}

function glyphRule(rule, font, blocks) {
  const kind = rule.type;
  if (kind === "glyphSet") {
    const listed = rule.glyphs;
    if (!Array.isArray(listed) || !listed.every((n) => typeof n === "string")) {
      throw new SelectionError("A glyph set comes with its glyph names.");
    }
    const names = new Set(listed.filter((n) => font.has(n) || font.isChanged(n)));
    const missing = listed.filter((n) => !names.has(n));
    return [names, { count: missing.length, entries: missing.slice(0, MAX_UNMATCHED_SAID) }];
  }
  if (kind === "unicode") {
    let ranges;
    if (rule.block != null) {
      ranges = (blocks || []).filter((b) => b[2] === rule.block).map((b) => [b[0], b[1]]);
      if (!ranges.length) throw new SelectionError(`No Unicode block called ${rule.block}.`);
    } else {
      ranges = parseRanges(rule.ranges || "");
    }
    // Merged and sorted: each code point of each glyph found by bisection.
    const spans = merged(ranges);
    const starts = spans.map(([lo]) => lo);
    const inside = (cp) => {
      const i = upperBound(starts, cp) - 1;
      return i >= 0 && cp <= spans[i][1];
    };
    const names = new Set(font.names.filter((name) => font.codePoints(name).some(inside)));
    return [names, null];
  }
  if (kind === "list") return matchList(rule, font);
  if (kind === "pattern") {
    const pattern = rule.pattern;
    if (pattern.endsWith("*")) {
      const prefix = pattern.slice(0, -1);
      return [new Set(font.names.filter((n) => n.startsWith(prefix))), null];
    }
    const suffix = pattern.slice(1);
    return [new Set(font.names.filter((n) => n.endsWith(suffix))), null];
  }
  if (kind === "author") {
    const wanted = rule.author.toLowerCase();
    const names = new Set();
    for (const [name, glyph] of Object.entries(font.glyphs)) {
      if ((glyph.authors || []).some((a) => typeof a === "string" && a.toLowerCase() === wanted)) {
        names.add(name);
      }
    }
    return [names, null];
  }
  if (kind === "period") {
    const since = number(rule.since);
    const until = number(rule.until);
    const names = new Set();
    for (const [name, glyph] of Object.entries(font.glyphs)) {
      const time = glyph.time;
      if (time == null) continue;
      if (since != null && time < since) continue;
      if (until != null && time > until) continue;
      names.add(name);
    }
    return [names, null];
  }
  throw new SelectionError(`No rule called ${JSON.stringify(kind)}.`);
}

function sourceMatches(rule, glyph, key, font) {
  const source = (glyph.sources || {})[key] || {};
  if (rule.type === "status") {
    const status = number(source.status);
    return status != null && status === rule.status;
  }
  const base = source.locationBase;
  const fontSource = base ? font.fontSources[base] || {} : {};
  return [source.name, base, fontSource.name].some((n) => typeof n === "string" && n === rule.source);
}

function unitRule(rule, key, record, font) {
  const kind = rule.type;
  if (kind === "everything") return true;
  if (kind === "area") return record.area === rule.area;
  if (kind === "status" || kind === "source") {
    if (key[0] !== "source") return false;
    return sourceMatches(rule, font.glyphs[key[1]] || {}, key[2], font);
  }
  return false;
}

// A side of a pair: a group is "@name" (Fontra's notation), anything else a
// glyph, even a name that is also a group's.
function sideIn(font, kernType, side, name, glyphs) {
  const groups = (font.groups[kernType] || {})[side] || {};
  if (name.startsWith("@") && Object.prototype.hasOwnProperty.call(groups, name.slice(1))) {
    const group = groups[name.slice(1)];
    return group.length > 0 && group.every((m) => glyphs.has(m));
  }
  return glyphs.has(name);
}

function ofSelected(rule, key, record, font, glyphs) {
  const area = rule.area;
  if (record.area !== area) return false;
  if (area === "glyphInfo") return key[0] === "info" && glyphs.has(key[1]);
  if (key[0] === "pair") {
    return sideIn(font, key[1], "1", key[2], glyphs) && sideIn(font, key[1], "2", key[3], glyphs);
  }
  if (key[0] === "group") {
    const members = ((font.groups[key[1]] || {})[key[2]] || {})[key[3]] || [];
    return members.length > 0 && members.every((m) => glyphs.has(m));
  }
  return false;
}

export const PATTERN_FORM =
  "A name pattern is a beginning or an end, with one star: uni4E* or *.vert" +
  ` (${MAX_PATTERN_LENGTH} characters at most).`;
export const STATUS_FORM = "A status rule takes one status of the font.";
export const SOURCE_FORM = "A source rule takes one source of the font.";
export const AUTHOR_FORM = "An author rule takes one person who changed the branch.";
const FORMS = { pattern: PATTERN_FORM, status: STATUS_FORM, source: SOURCE_FORM, author: AUTHOR_FORM };

// Characters as Python counts them (code points, not UTF-16 units).
const length = (text) => [...text].length;

// What is wrong with the form of one rule, in a sentence (null: a rule Hive
// reads). The same as the server's rule_problem. A pattern, a status, a
// source, an author take one value, in one form: nothing else is read.
export function ruleProblem(rule) {
  if (!rule || typeof rule !== "object" || Array.isArray(rule) || !RULES.includes(rule.type)) {
    return `No rule called ${JSON.stringify(rule?.type ?? rule)}.`;
  }
  const kind = rule.type;
  if (kind === "area" && rule.of != null && rule.of !== SELECTED_GLYPHS) {
    return "An area is taken whole, or for the selected glyphs.";
  }
  if (rule.of === SELECTED_GLYPHS && !OF_SELECTED_GLYPHS_AREAS.includes(rule.area)) {
    return "Only the kerning and the glyph info go with the selected glyphs.";
  }
  if (!Object.prototype.hasOwnProperty.call(FORMS, kind)) return null;
  // One key beside the type, named as the rule: {type: "status", status: 4}.
  const keys = Object.keys(rule);
  if (keys.length !== 2 || !keys.includes(kind)) return FORMS[kind];
  const value = rule[kind];
  let ok;
  if (kind === "pattern") {
    ok =
      typeof value === "string" &&
      length(value) >= 2 &&
      length(value) <= MAX_PATTERN_LENGTH &&
      value.split("*").length === 2 &&
      (value.startsWith("*") || value.endsWith("*"));
  } else if (kind === "status") {
    ok = typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 1000;
  } else {
    ok = typeof value === "string" && length(value) > 0 && length(value) <= MAX_NAME_LENGTH;
  }
  return ok ? null : FORMS[kind];
}

// SelectionTooLarge beyond MAX_RULES rules.
function checkRules(selection) {
  if (!selection || typeof selection !== "object") return;
  let n = 0;
  for (const part of ["include", "exclude"]) {
    if (Array.isArray(selection[part])) n += selection[part].length;
  }
  if (n > MAX_RULES) {
    throw new SelectionTooLarge(
      `This selection has too many rules: ${big(n)} (${MAX_RULES} at most).` +
        " Use a list or a glyph set for many names."
    );
  }
}

function check(selection) {
  if (!selection || typeof selection !== "object" || Array.isArray(selection)) {
    throw new SelectionError("A selection is an object.");
  }
  if ((selection.version ?? SELECTION_VERSION) !== SELECTION_VERSION) {
    throw new SelectionError("This selection is from another version of Hive.");
  }
  for (const part of ["include", "exclude", "add", "remove"]) {
    if (!Array.isArray(selection[part] ?? [])) throw new SelectionError(`${part}: a list.`);
  }
  checkRules(selection);
  for (const part of ["include", "exclude"]) {
    for (const rule of selection[part] ?? []) {
      const problem = ruleProblem(rule);
      if (problem) throw new SelectionError(problem);
    }
  }
  return selection;
}

// [entries, ranges] of one rule, read without the font.
function ruleSize(rule) {
  if (!rule || typeof rule !== "object") return [0, 0];
  const kind = rule.type;
  if (kind === "list") {
    const text = rule.text;
    if (typeof text !== "string") return [0, 0]; // resolve() says why
    if (glyphSetOptions(rule) !== null) {
      listLimits(text);
      return [countLines(text), 0];
    }
    let entries = 0;
    let ranges = 0;
    for (const [, line] of listLines(text)) {
      for (const token of line.split(SEPARATORS)) {
        if (!token) continue;
        entries++;
        if (token.includes("..")) ranges++;
      }
    }
    return [entries, ranges];
  }
  if (kind === "unicode") {
    if (rule.block != null) return [1, 1];
    const text = rule.ranges;
    const n = typeof text === "string" ? strip(text).split(SEPARATORS).filter((t) => t).length : 0;
    return [n, n];
  }
  if (kind === "glyphSet") return [Array.isArray(rule.glyphs) ? rule.glyphs.length : 0, 0];
  return [1, 0];
}

const big = (n) => n.toLocaleString("en-US");

// SelectionTooLarge when a selection (with `groups`, the rules of a merge's
// resolveGroups) is beyond the budget, counted on the text alone. The same
// as the server's check_size, and the same sentences.
export function checkSize(selection, groups = []) {
  checkRules(selection);
  const rules = [];
  let byHand = 0;
  if (selection && typeof selection === "object") {
    for (const part of ["include", "exclude"]) {
      if (Array.isArray(selection[part])) rules.push(...selection[part]);
    }
    for (const part of ["add", "remove"]) {
      if (Array.isArray(selection[part])) byHand += selection[part].length;
    }
  }
  if (groups.length > MAX_GROUPS) {
    throw new SelectionTooLarge(
      `This selection is too large: ${big(groups.length)} groups of conflicts` +
        ` (${big(MAX_GROUPS)} at most). Choose a side for fewer groups, or everywhere.`
    );
  }
  rules.push(...groups);
  let entries = byHand;
  let ranges = 0;
  for (const rule of rules) {
    const [e, r] = ruleSize(rule);
    entries += e;
    ranges += r;
  }
  if (ranges > MAX_RANGES) {
    throw new SelectionTooLarge(
      `This selection is too large: ${big(ranges)} ranges of code points` +
        ` (${big(MAX_RANGES)} at most). Use a Unicode block, or fewer and wider ranges.`
    );
  }
  if (entries > MAX_ENTRIES) {
    throw new SelectionTooLarge(
      `This selection is too large: ${big(entries)} entries` +
        ` (${big(MAX_ENTRIES)} at most). Split it, or use a Unicode block or a glyph set.`
    );
  }
}

function byHandOf(entries) {
  const names = new Set();
  const units = new Set();
  for (const entry of entries) {
    if (typeof entry === "string") names.add(entry);
    else if (Array.isArray(entry)) units.add(keyOf(entry));
    else throw new SelectionError("By hand: glyph names or units.");
  }
  return [names, units];
}

// --- the selection ----------------------------------------------------------------------

export function resolve(selection, catalog, blocks) {
  selection = check(selection);
  checkSize(selection);
  const font = new Font(catalog);
  const unmatched = [];

  function sides(part) {
    const glyphNames = new Set();
    const unitRules = [];
    const ofSel = [];
    (selection[part] ?? []).forEach((rule, index) => {
      if (GLYPH_RULES.includes(rule.type)) {
        const [names, missing] = glyphRule(rule, font, blocks);
        names.forEach((n) => glyphNames.add(n));
        if (missing && missing.count) unmatched.push({ ...missing, part, index });
      } else if (rule.of === SELECTED_GLYPHS) {
        ofSel.push(rule);
      } else {
        unitRules.push(rule);
      }
    });
    return [glyphNames, unitRules, ofSel];
  }

  const [incGlyphs, incRules, incOf] = sides("include");
  const [excGlyphs, excRules, excOf] = sides("exclude");
  const [addGlyphs, addUnits] = byHandOf(selection.add ?? []);
  const [removeGlyphs, removeUnits] = byHandOf(selection.remove ?? []);

  const inGlyphs = (set, key, record) =>
    record.glyph != null && set.has(record.glyph) && key[0] !== "info";
  const byHand = (key, record, names, units) =>
    units.has(keyOf(key)) || inGlyphs(names, key, record);
  const chosen = (inc, exc, key, record) => {
    if (byHand(key, record, removeGlyphs, removeUnits)) return false;
    return (inc && !exc) || byHand(key, record, addGlyphs, addUnits);
  };

  const passes = font.units.map(([key, record]) => [
    key,
    record,
    inGlyphs(incGlyphs, key, record) || incRules.some((r) => unitRule(r, key, record, font)),
    inGlyphs(excGlyphs, key, record) || excRules.some((r) => unitRule(r, key, record, font)),
  ]);
  const glyphs = new Set();
  for (const n of incGlyphs) if (!excGlyphs.has(n)) glyphs.add(n);
  for (const n of addGlyphs) glyphs.add(n);
  for (const n of removeGlyphs) glyphs.delete(n);
  for (const [key, record, inc, exc] of passes) {
    if ((key[0] === "glyph" || key[0] === "source") && chosen(inc, exc, key, record)) {
      glyphs.add(key[1]);
    }
  }

  const taken = [];
  for (let [key, record, inc, exc] of passes) {
    if (incOf.length && !inc) inc = incOf.some((r) => ofSelected(r, key, record, font, glyphs));
    if (excOf.length && !exc) exc = excOf.some((r) => ofSelected(r, key, record, font, glyphs));
    if (chosen(inc, exc, key, record)) taken.push(key);
  }
  return { units: taken, glyphs: sorted(glyphs), unmatched };
}

// --- what travels together ---------------------------------------------------------------

export function dependencies(units, catalog) {
  const font = new Font(catalog);
  const chosen = new Set(units.map(keyOf));
  const known = new Set(font.units.map(([key]) => keyOf(key)));
  const added = [];
  const add = (key) => {
    const k = keyOf(key);
    if (known.has(k) && !chosen.has(k)) {
      chosen.add(k);
      added.push(key);
    }
  };
  const glyphUnits = (name) => font.byGlyph.get(name) || [];

  let changed = true;
  while (changed) {
    changed = false;
    for (const [name, glyph] of Object.entries(font.glyphs)) {
      const whole = glyph.change === "created" || glyph.change === "deleted";
      const mine = glyphUnits(name);
      if (!mine.some((k) => chosen.has(keyOf(k)))) continue;
      const before = chosen.size;
      if (whole) mine.forEach(add);
      if (glyph.renamed) glyphUnits(glyph.renamed).forEach(add);
      for (const path of glyph.images || []) add(["file", path]);
      changed = changed || chosen.size !== before;
    }
  }

  const chosenKeys = [...chosen].map((k) => JSON.parse(k));
  const selectedGlyphs = new Set(
    chosenKeys.filter((k) => k[0] === "glyph" || k[0] === "source").map((k) => k[1])
  );
  const changedGlyphs = new Set(
    Object.keys(font.glyphs).filter((name) =>
      glyphUnits(name).some((k) => k[0] === "glyph" || k[0] === "source")
    )
  );
  const usingComponents = [];
  const components = new Set();
  for (const name of sorted(selectedGlyphs)) {
    const left = ((font.glyphs[name] || {}).components || []).filter(
      (c) => changedGlyphs.has(c) && !selectedGlyphs.has(c)
    );
    if (left.length) {
      usingComponents.push(name);
      left.forEach((c) => components.add(c));
    }
  }
  const usedOnTarget = [...selectedGlyphs]
    .filter((name) => (font.glyphs[name] || {}).usedBy)
    .map((name) => ({ glyph: name, count: font.glyphs[name].usedBy }))
    .sort((a, b) => b.count - a.count || compareNames(a.glyph, b.glyph));
  let features = [];
  if (chosen.has(keyOf(["file", "features.txt"]))) {
    const created = new Set(
      chosenKeys
        .filter((k) => k[0] === "glyph" && (font.glyphs[k[1]] || {}).change === "created")
        .map((k) => k[1])
    );
    features = sorted(font.featureGlyphs.filter((n) => !created.has(n)));
  }
  return {
    added,
    signalled: {
      components: { glyphs: usingComponents, components: sorted(components) },
      usedOnTarget,
      features,
    },
  };
}

export function counts(units, catalog) {
  const font = new Font(catalog);
  const chosen = new Set(units.map(keyOf));
  const areas = {};
  const glyphs = new Set();
  const changedGlyphs = new Set();
  for (const [key, record] of font.units) {
    if (key[0] === "glyph" || key[0] === "source") changedGlyphs.add(key[1]);
    if (chosen.has(keyOf(key))) {
      areas[record.area] = (areas[record.area] || 0) + 1;
      if (key[0] === "glyph" || key[0] === "source") glyphs.add(key[1]);
    }
  }
  return { glyphs: glyphs.size, changedGlyphs: changedGlyphs.size, areas };
}
