// Fontra Hive in Fontra's font overview: marks on the grid's cells for a
// font of Glyphs (D13 of the Glyphs export, G2), the cells of Fontra kept,
// in Fontra's order, with their names:
//
//   - a glyph not exported (public.skipExportGlyphs) is greyed;
//   - a glyph that has bracket glyphs carries a small "[ ]";
//   - a bracket glyph's tooltip starts with its label, "dollar [600]".
//
// The marks rest on what Fontra's glyph cell is (fontra-webcomponents'
// glyph-cell.js: a shadow root rendered again at each update, the styles
// added by appendStyle() kept; #glyph-cell-container, .glyph-name-label):
// a cell that is not that any more gets no mark, and none after it; the
// page stays as Fontra makes it (tests/test_overview_marks_js.py checks
// Fontra's bundle).
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.

import {
  SKIP_EXPORT,
  bracketLabel,
  designAxes,
  parentOf,
  ruleBox,
} from "../plugin/glyphsapp.js";

export const CELL_STYLE = `
  :host([data-hive-skipped]) #glyph-cell-content > svg,
  :host([data-hive-skipped]) .glyph-shape-placeholder { opacity: 0.28; }
  :host([data-hive-skipped]) .glyph-name-label { opacity: 0.5; }
  :host([data-hive-brackets]) #glyph-cell-container { position: relative; }
  :host([data-hive-brackets]) #glyph-cell-container::after {
    content: "[ ]";
    position: absolute;
    top: 0.15rem;
    right: 0.3rem;
    font-size: 0.7em;
    opacity: 0.65;
  }
`;

// What the cells say: {skipped: Set, parents: Set, labels: Map}.
export function marksOf(customData, rules, glyphNames, axes) {
  const design = designAxes(axes);
  const skipped = new Set(Array.isArray(customData?.[SKIP_EXPORT]) ? customData[SKIP_EXPORT] : []);
  const parents = new Set();
  const labels = new Map();
  for (const rule of rules || []) {
    const box = rule?.conditionSets?.length === 1 ? ruleBox(rule.conditionSets[0].conditions, design) : null;
    for (const [parent, replacement] of Object.entries(rule?.substitutions || {})) {
      if (parentOf(replacement) !== parent) continue; // a rule of the font, not a bracket
      parents.add(parent);
      if (!labels.has(replacement)) labels.set(replacement, box ? `${parent} ${bracketLabel(box, design)}` : `${parent} bracket`);
    }
  }
  // Brackets of a glyph not exported have no rule (as the import makes them).
  for (const name of glyphNames || []) {
    const parent = parentOf(name);
    if (parent !== null && !labels.has(name)) {
      parents.add(parent);
      labels.set(name, `${parent} bracket`);
    }
  }
  return { skipped, parents, labels };
}

// What the marks rest on, in a cell Fontra has rendered (null: not rendered
// yet, so not known).
export function cellIsFontras(cell) {
  if (
    typeof cell?.appendStyle !== "function" ||
    typeof cell.requestUpdate !== "function" ||
    typeof cell.glyphName !== "string" ||
    !cell.shadowRoot
  ) {
    return false;
  }
  if (!cell.shadowRoot.querySelector("#glyph-cell-container")) return null;
  return !!cell.shadowRoot.querySelector("#glyph-cell-content") && !!cell.shadowRoot.querySelector(".glyph-name-label");
}

export class OverviewMarks {
  constructor(controller) {
    this.controller = controller;
    this.marks = { skipped: new Set(), parents: new Set(), labels: new Map() };
    this.off = false; // a cell that is not Fontra's: no marks at all
    this.queued = false;
  }

  get fontController() {
    return this.controller.fontController;
  }

  cells() {
    const view = this.controller.glyphCellView;
    if (typeof view?.iterGlyphCells === "function") return [...view.iterGlyphCells()];
    return [];
  }

  async refresh() {
    const font = this.fontController;
    let rules = [];
    try {
      rules = (await font.getConditionalSubstitutions())?.rules || [];
    } catch (error) {
      rules = [];
    }
    this.marks = marksOf(font.customData, rules, Object.keys(font.glyphMap || {}), font.axes?.axes || []);
    this.schedule();
  }

  schedule() {
    if (this.queued || this.off) return;
    this.queued = true;
    setTimeout(() => {
      this.queued = false;
      this.decorate();
    }, 50);
  }

  decorate() {
    let pending = false;
    for (const cell of this.cells()) {
      if (this.off) return;
      if (!cell.__hiveMarked) {
        const fontras = cellIsFontras(cell);
        if (fontras === false) {
          this.off = true;
          console.warn("Fontra Hive: the overview's cells are not what the marks expect; no marks.");
          return;
        }
        if (fontras === null) {
          pending = true; // not rendered yet
          continue;
        }
        cell.__hiveMarked = true;
        cell.__hiveTitle = cell.title;
        cell.appendStyle(CELL_STYLE);
        cell.requestUpdate();
      }
      const name = cell.glyphName;
      cell.toggleAttribute("data-hive-skipped", this.marks.skipped.has(name));
      cell.toggleAttribute("data-hive-brackets", this.marks.parents.has(name));
      const label = this.marks.labels.get(name);
      const title = label ? `${label}\n${cell.__hiveTitle}` : cell.__hiveTitle;
      if (cell.title !== title) cell.title = title;
    }
    if (pending) this.schedule();
  }

  start() {
    const font = this.fontController;
    font?.addChangeListener?.({ customData: null, conditionalSubstitutions: null, glyphMap: null }, () => this.refresh());
    // Cells come in chunks as the grid scrolls, and anew when it is filtered.
    const view = this.controller.glyphCellView;
    const root = view?.accordion?.shadowRoot || view;
    if (root) new MutationObserver(() => this.schedule()).observe(root, { childList: true, subtree: true });
    this.refresh();
    return this;
  }
}

export function installOverviewMarks(controller) {
  return new OverviewMarks(controller).start();
}
