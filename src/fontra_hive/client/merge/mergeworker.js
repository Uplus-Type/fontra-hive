// The selective merge dialog's sums (views/hive-views.js, merge/mergedialog.js):
// a selection resolved on the catalog of merge-preview, what travels with it,
// its numbers, and the state of each changed glyph for the grid. With the
// same functions as the server (mergeselect.js); in a worker, so that a
// CJK font's catalog (63,000 glyphs) never holds the page; on the page
// itself when a worker cannot be made.
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.

import { counts, dependencies, loadUnicodeBlocks, resolve } from "./mergeselect.js";

const keyOf = (key) => JSON.stringify(key);

// What a catalog gives once: each changed glyph's units (its glyph and its
// sources), and the totals per area.
export function prepareCatalog(catalog) {
  const glyphUnits = new Map();
  const areaTotals = {};
  const conflicted = new Set();
  for (const unit of catalog.units || []) {
    if (unit.conflict) conflicted.add(keyOf(unit.key));
    areaTotals[unit.area] = (areaTotals[unit.area] || 0) + 1;
    const [kind, name] = unit.key;
    if (kind !== "glyph" && kind !== "source") continue;
    if (!glyphUnits.has(name)) glyphUnits.set(name, []);
    glyphUnits.get(name).push(keyOf(unit.key));
  }
  return { catalog, glyphUnits, areaTotals, conflicted };
}

// The selection's answer: units chosen, those added because they travel
// with them, what to signal, the numbers, each changed glyph's state (0:
// not taken, 1: some of its sources, 2: all of it), what matched nothing.
export function computeSelection(selection, prepared, blocks) {
  const started = performance.now();
  const { catalog, glyphUnits } = prepared;
  const chosen = resolve(selection, catalog, blocks);
  const needed = dependencies(chosen.units, catalog);
  const all = [...chosen.units, ...needed.added];
  const numbers = counts(all, catalog);
  const taken = new Set(all.map(keyOf));
  let conflicts = 0;
  for (const k of taken) if (prepared.conflicted.has(k)) conflicts++;
  const cells = {};
  for (const [name, keys] of glyphUnits) {
    let n = 0;
    for (const k of keys) if (taken.has(k)) n++;
    cells[name] = n === 0 ? 0 : n === keys.length ? 2 : 1;
  }
  return {
    units: chosen.units,
    added: needed.added,
    signalled: needed.signalled,
    counts: numbers,
    cells,
    unmatched: chosen.unmatched,
    selectedGlyphs: chosen.glyphs.length,
    conflicts,
    ms: performance.now() - started,
  };
}

// --- in a worker --------------------------------------------------------------

const inWorker =
  typeof WorkerGlobalScope !== "undefined" && typeof self !== "undefined" && self instanceof WorkerGlobalScope;

if (inWorker) {
  let prepared = null;
  let blocks = null;
  self.onmessage = async (event) => {
    const message = event.data || {};
    if (message.type === "catalog") {
      try {
        const catalog = typeof message.text === "string" ? JSON.parse(message.text).catalog : message.catalog;
        prepared = prepareCatalog(catalog);
        blocks = message.blocks || (await loadUnicodeBlocks());
        self.postMessage({ type: "ready" });
      } catch (error) {
        self.postMessage({ type: "ready", error: String(error?.message || error) });
      }
      return;
    }
    if (message.type === "resolve") {
      try {
        self.postMessage({ type: "resolved", id: message.id, ...computeSelection(message.selection, prepared, blocks) });
      } catch (error) {
        self.postMessage({ type: "resolved", id: message.id, error: String(error?.message || error) });
      }
    }
  };
}
