// Fontra Hive editor plug-in: the "GlyphsApp" sidebar panel.
//
// What a font that comes from (or goes to) Glyphs keeps that Fontra's own
// panels do not show, and only that (D7 of the Glyphs export, G2):
//
//   - for the selected glyph: whether it is exported (public.skipExportGlyphs
//     in the font's customData: a font setting, D12), its color on all its
//     sources at once (Fontra's development statuses), its bracket glyphs
//     ("dollar [600]", with their range), and in a bracket glyph a banner
//     back to its parent with the range, changeable there (the rule in the
//     font's conditional substitutions: a font setting); a new bracket
//     (Add bracket layer: a glyph <name>.BRACKET.varAltNN made as the
//     import makes one, its rule) and a bracket deleted, each one change of
//     the font and one undo (G3);
//   - on the canvas of a parent, a notice when the position on the axes is
//     in the range of one of its brackets;
//   - with no glyph selected, the font: its instances, the custom
//     parameters Fontra has no field for, of the font or of a master (G3),
//     and the properties Fontra has no field for (G3) (the keys
//     com.fontrahive.glyphs.* of the import, fontra_hive.glyphssettings), the default master when it
//     is not the first of an exported file, and (D16) that the fonts of the
//     Download are built without the instances and parameters of Glyphs
//     when the version has no Glyphs source.
//
// Everything else (font info, axes, sources, statuses by source, the rules
// themselves) stays in Fontra's panels. The export to Glyphs
// (fontra_hive.glyphsexport) writes what this panel changes.
//
// Plain JavaScript, the editor's public objects only (see init.js).
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.

import { nameSidebarTab } from "./sidebar-titles.js";

export const SKIP_EXPORT = "public.skipExportGlyphs";
export const BRACKET = "com.fontrahive.bracket";
export const STATUS = "fontra.development.status";
export const STATUS_DEFINITIONS = "fontra.sourceStatusFieldDefinitions";
export const INSTANCES = "com.fontrahive.glyphs.instances";
export const CUSTOM_PARAMETERS = "com.fontrahive.glyphs.customParameters";
// The parameters the export makes itself (glyphssettings.FONT_MADE, MASTER_MADE).
export const MADE_BY_THE_EXPORT = ["glyphOrder", "Axis Mappings", "Variable Font Origin", "Axis Location"];
// A bracket glyph's name: its parent's, then .BRACKET.varAlt01, 02…
export const REPLACEMENT_NAME = /^(.+)\.BRACKET\.varAlt[0-9]{2,}$/s;
const EPSILON = 1e-6;

// Glyphs' twelve colors, by index (glyphsimport.GLYPHS_COLOR_NAMES, GLYPHS_COLORS).
export const GLYPHS_COLORS = [
  ["Red", [0.85, 0.26, 0.06, 1]],
  ["Orange", [0.99, 0.62, 0.11, 1]],
  ["Brown", [0.65, 0.48, 0.2, 1]],
  ["Yellow", [0.97, 1, 0, 1]],
  ["Light green", [0.67, 0.95, 0.38, 1]],
  ["Dark green", [0.04, 0.57, 0.04, 1]],
  ["Light blue", [0, 0.67, 0.91, 1]],
  ["Dark blue", [0.18, 0.16, 0.78, 1]],
  ["Purple", [0.5, 0.09, 0.79, 1]],
  ["Magenta", [0.98, 0.36, 0.67, 1]],
  ["Light gray", [0.75, 0.75, 0.75, 1]],
  ["Charcoal", [0.25, 0.25, 0.25, 1]],
];

// The words of a font setting kept to some people (hive-views.js,
// closedDomainBadge), and of a person who may not edit at all.
export const KEPT_SETTINGS = {
  label: "Font settings · ask a manager",
  title: "On this project, the font settings are kept to some people: you can look at them, not change them",
};
export const READ_ONLY = { label: "Read only", title: "You can look at this project, not change it" };

// --- numbers, axes, ranges -----------------------------------------------------

function num(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

// Glyphs writes numbers without a needless ".0".
export function formatNumber(value) {
  const n = num(value);
  if (n === null) return String(value);
  return String(Math.round(n * 1000) / 1000);
}

// Piecewise linear mapping of an axis ([[user, source], ...]).
export function interpolate(mapping, value, userToSource = true) {
  const points = (mapping || [])
    .map(([a, b]) => (userToSource ? [a, b] : [b, a]))
    .sort((p, q) => p[0] - q[0]);
  if (!points.length) return value;
  if (value <= points[0][0]) return points[0][1];
  for (let i = 0; i + 1 < points.length; i++) {
    const [x0, y0] = points[i];
    const [x1, y1] = points[i + 1];
    if (x0 <= value && value <= x1) return x1 === x0 ? y0 : y0 + ((y1 - y0) * (value - x0)) / (x1 - x0);
  }
  return points[points.length - 1][1];
}

// The continuous axes of the font in source (design) coordinates, as the
// rules and Glyphs use them: [{name, tag, min, default, max}].
export function designAxes(axes) {
  const mapped = (a, v) => (a.mapping?.length ? interpolate(a.mapping, v) : v);
  const found = (axes || [])
    .filter((a) => a && !Array.isArray(a.values))
    .map((a) => ({
      name: a.name,
      tag: a.tag,
      min: mapped(a, a.minValue),
      default: mapped(a, a.defaultValue),
      max: mapped(a, a.maxValue),
    }));
  // The default of every axis, the discrete ones too: what a location that
  // does not name an axis means (axisDefaults).
  found.defaults = Object.fromEntries((axes || []).filter(Boolean).map((a) => [a.name, mapped(a, a.defaultValue)]));
  return found;
}

// ``{name: value}``: the defaults of the axes designAxes gives.
export function axisDefaults(axes) {
  return axes?.defaults ?? Object.fromEntries((axes || []).map((a) => [a.name, a.default]));
}

// Glyphs' short name of an axis in a bracket layer's name ("[600‹wg]").
export function axisShortName(axis) {
  return { wght: "wg", wdth: "wd" }[axis.tag] || axis.tag || axis.name;
}

// The region of a rule's conditions: {axis: [min, max]} for the axes it
// narrows, open ends at the axis' extremes (glyphsexport._box).
export function ruleBox(conditions, axes) {
  const box = {};
  for (const c of conditions || []) {
    const axis = axes.find((a) => a.name === c.name);
    if (!axis) continue;
    const lo = c.minValue ?? axis.min;
    const hi = c.maxValue ?? axis.max;
    if (Math.abs(lo - axis.min) > EPSILON || Math.abs(hi - axis.max) > EPSILON) box[axis.name] = [lo, hi];
  }
  return box;
}

// The box of the import's record (Glyphs 3's axisRules, one per axis: of
// the axes ``names`` says, else of the font's, in order).
export function axisRulesBox(axisRules, axes, names = null) {
  if (!Array.isArray(axisRules)) return null;
  const named = Array.isArray(names) && names.every((n) => typeof n === "string") ? names : axes.map((a) => a.name);
  const conditions = [];
  axisRules.forEach((rule, i) => {
    if (rule && typeof rule === "object" && named[i] !== undefined) {
      conditions.push({ name: named[i], minValue: num(rule.min), maxValue: num(rule.max) });
    }
  });
  return ruleBox(conditions, axes);
}

// The range a bracket's info keeps (bracketsync.info_box): its axisRules,
// of the axes it names.
export function infoBox(info, axes) {
  return info && typeof info === "object" ? axisRulesBox(info.axisRules, axes, info.axes) : null;
}

// The info with the range ``box``, written for the font's axes, named
// (bracketsync.info_with_box): what the panel changes; the server moves
// the bracket's pair into the rule of that range.
export function infoWithBox(info, box, axes) {
  return { ...(info || {}), axisRules: axisRulesOf(box, axes), axes: axes.map((a) => a.name) };
}

// A bracket's label as Glyphs names its layers: "[600]" in a font of one
// axis with a lower bound only; else Glyphs 3's "[600‹wg]", "[wg‹300]",
// "[300‹wg‹600]", axes in the font's order, separated by ", ".
export function bracketLabel(box, axes) {
  const names = axes.filter((a) => box[a.name]).map((a) => a.name);
  if (!names.length) return "[]";
  if (axes.length === 1 && names.length === 1) {
    const axis = axes[0];
    const [lo, hi] = box[axis.name];
    if (Math.abs(hi - axis.max) <= EPSILON) return `[${formatNumber(lo)}]`;
  }
  const parts = names.map((name) => {
    const axis = axes.find((a) => a.name === name);
    const [lo, hi] = box[name];
    const short = axisShortName(axis);
    const hasLo = Math.abs(lo - axis.min) > EPSILON;
    const hasHi = Math.abs(hi - axis.max) > EPSILON;
    return (hasLo ? `${formatNumber(lo)}‹` : "") + short + (hasHi ? `‹${formatNumber(hi)}` : "");
  });
  return `[${parts.join(", ")}]`;
}

// The range in words: "Weight 600–900" (axes separated by "; ").
export function bracketRange(box, axes) {
  return axes
    .filter((a) => box[a.name])
    .map((a) => `${a.name} ${formatNumber(box[a.name][0])}–${formatNumber(box[a.name][1])}`)
    .join("; ");
}

export function insideBox(location, box, axes) {
  return Object.entries(box).every(([name, [lo, hi]]) => {
    const axis = axes.find((a) => a.name === name);
    const value = location?.[name] ?? axis?.default;
    return value !== undefined && value >= lo - EPSILON && value <= hi + EPSILON;
  });
}

// The canvas notice of a parent at a position in a bracket's range.
export function bracketNotice(parent, box, axes) {
  const label = `${parent} ${bracketLabel(box, axes)}`;
  const names = axes.filter((a) => box[a.name]);
  if (names.length === 1) {
    const axis = names[0];
    const [lo, hi] = box[axis.name];
    const hasLo = Math.abs(lo - axis.min) > EPSILON;
    const hasHi = Math.abs(hi - axis.max) > EPSILON;
    if (hasLo && !hasHi) return `Beyond ${formatNumber(lo)}, ${label} is used`;
    if (hasHi && !hasLo) return `Up to ${formatNumber(hi)}, ${label} is used`;
    return `From ${formatNumber(lo)} to ${formatNumber(hi)}, ${label} is used`;
  }
  return `Here, ${label} is used`;
}

// --- brackets ------------------------------------------------------------------

export function parentOf(name) {
  return REPLACEMENT_NAME.exec(name || "")?.[1] ?? null;
}

// The bracket glyphs of ``parent``: those the rules send it to, and those
// named after it without a rule (a glyph not exported has none), with
// ``box`` from the rule (null without one).
export function bracketsOf(parent, rules, glyphNames, axes) {
  const found = new Map();
  for (const rule of rules || []) {
    const replacement = rule?.substitutions?.[parent];
    if (!replacement || found.has(replacement)) continue;
    const box = rule.conditionSets?.length ? ruleBox(rule.conditionSets[0].conditions, axes) : null;
    found.set(replacement, { name: replacement, box });
  }
  for (const name of glyphNames || []) {
    if (parentOf(name) === parent && !found.has(name)) found.set(name, { name, box: null });
  }
  return [...found.values()].sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
}

// The pairs of ``parent`` in rules made by hand before every pair was a
// bracket (Jérémie's decision of 9 Dec 2026, point 4): a pair whose
// replacement is not one of its bracket glyphs. The server does not turn
// them into brackets of itself: the panel offers "Make it a bracket", and
// the export says they are not written into the .glyphs.
// [{index, name, target, box, openEnd}], in the order of the rules.
// ``openEnd``: the rule leaves an end of its range empty on an axis that has
// a mapping (``mapped``, names), which Fontra's editor reads wrong: it takes
// the axis' extreme in user coordinates for a design value, and the rule
// stops before the end of the axis (g3-corr2). The rules the server writes
// have both ends.
export function handPairsOf(parent, rules, axes, mapped = new Set()) {
  const found = [];
  (rules || []).forEach((rule, index) => {
    const target = rule?.substitutions?.[parent];
    if (typeof target !== "string" || !target || parentOf(target) === parent) return;
    const box = rule.conditionSets?.length === 1 ? ruleBox(rule.conditionSets[0].conditions, axes) : null;
    const openEnd = (rule.conditionSets || []).some((set) =>
      (set?.conditions || []).some((c) => mapped.has(c?.name) && (c.minValue == null || c.maxValue == null))
    );
    found.push({ index, name: rule.name || "", target, box, openEnd });
  });
  return found;
}

// glyphsimport.rule_name: "BRACKET.Weight_600_900".
export function ruleName(box) {
  return (
    "BRACKET." +
    Object.keys(box)
      .sort()
      .map((name) => `${name}_${formatNumber(box[name][0])}_${formatNumber(box[name][1])}`)
      .join(".")
  );
}

function sameBox(a, b) {
  const ka = Object.keys(a).sort();
  const kb = Object.keys(b).sort();
  return (
    ka.length === kb.length &&
    ka.every((k, i) => k === kb[i] && Math.abs(a[k][0] - b[k][0]) <= EPSILON && Math.abs(a[k][1] - b[k][1]) <= EPSILON)
  );
}

// The rules once ``parent`` → ``replacement`` is used in ``box``: the pair
// leaves the rule it was in (the rule goes when it has nothing left) and
// joins the rule of that box, or a new one at the end (as the import makes
// them, one per box). The other pairs of a shared rule keep their range.
export function rulesWithRange(rules, parent, replacement, box, axes) {
  const result = [];
  let target = null;
  for (const rule of rules || []) {
    const copy = JSON.parse(JSON.stringify(rule));
    if (copy.substitutions?.[parent] === replacement) delete copy.substitutions[parent];
    if (Object.keys(copy.substitutions || {}).length === 0 && rule.substitutions?.[parent] === replacement) continue;
    const ruleBoxNow = copy.conditionSets?.length === 1 ? ruleBox(copy.conditionSets[0].conditions, axes) : null;
    if (!target && ruleBoxNow && sameBox(ruleBoxNow, box) && !copy.substitutions[parent]) target = copy;
    result.push(copy);
  }
  if (target) {
    target.substitutions[parent] = replacement;
  } else {
    result.push({
      name: ruleName(box),
      conditionSets: [
        {
          conditions: axes
            .filter((a) => box[a.name])
            .map((a) => ({ name: a.name, minValue: box[a.name][0], maxValue: box[a.name][1] })),
        },
      ],
      substitutions: { [parent]: replacement },
    });
  }
  return result;
}

// --- making and deleting a bracket (G3) ------------------------------------------
//
// Hive makes what the import pass makes of a bracket layer of GlyphsApp
// (glyphsimport.apply): a glyph <parent>.BRACKET.varAltNN with one source
// per master (a copy of the parent's layer at that master, to be drawn:
// explicit, not in "implicit") and its BRACKET info, with its range. Its
// info has no "layers" (no layer of a .glyphs it came from): the export
// writes its sources as new bracket layers of the parent
// (glyphsexport.to_glyphs_glyph).
//
// The panel sends changes of glyphs only (audit G3-1, Jérémie's decision of
// 8 Dec 2026): the glyph made or deleted, its info changed. The server
// keeps the rules BRACKET.* of Font info in line (bracketsync.derive): the
// parent's pair in the rule of the bracket's range, none for a parent not
// exported (the bracket then joins the list of glyphs not exported, as the
// import does), the pair taken out with the glyph. So making, deleting and
// changing the range of a bracket are the designer's (``edit``), one undo
// on the parent, which never puts back a list of rules of another moment.

export const BRACKET_INFIX = ".BRACKET.";
// The Glyphs layer id a layer keeps (fontra-glyphs reads it, and writes it back).
export const GLYPHS_LAYER_ID = "com.glyphsapp.layer.layerId";
export const FEATURE_FOR_VARIATIONS = "Feature for Feature Variations";

// glyphsimport.replacement_name: 1 for varAlt01.
export function replacementName(parent, index) {
  return `${parent}${BRACKET_INFIX}varAlt${String(index).padStart(2, "0")}`;
}

// The first name free (varAlt01 when it is): the numbers the import gives
// the brackets of a glyph once exported and read back.
export function nextReplacementName(parent, glyphNames) {
  const names = new Set(glyphNames || []);
  for (let index = 1; ; index++) {
    const name = replacementName(parent, index);
    if (!names.has(name)) return name;
  }
}

// Glyphs 3's axisRules of a box: one entry per axis of the font, in order,
// with min and max where the box narrows it; the empty ones at the end left
// out (glyphsexport._axis_rules).
export function axisRulesOf(box, axes) {
  const rules = axes.map((axis) => {
    const rule = {};
    const range = box[axis.name];
    if (range) {
      if (Math.abs(range[0] - axis.min) > EPSILON) rule.min = range[0];
      if (Math.abs(range[1] - axis.max) > EPSILON) rule.max = range[1];
    }
    return rule;
  });
  while (rules.length && !Object.keys(rules[rules.length - 1]).length) rules.pop();
  return rules;
}

// Two ranges that share more than a border (an axis a box does not narrow
// is the whole axis): GlyphsApp's [wg‹600] and [600‹wg] do not overlap.
export function boxesOverlap(a, b, axes) {
  return axes.every((axis) => {
    const [alo, ahi] = a[axis.name] || [axis.min, axis.max];
    const [blo, bhi] = b[axis.name] || [axis.min, axis.max];
    return Math.min(ahi, bhi) - Math.max(alo, blo) > EPSILON;
  });
}

// The range typed in the panel, ``{axis: [min, max]}`` (null for an empty
// field: the axis' end): ``{box}``, or ``{problem}`` in words.
export function rangeFrom(values, axes) {
  const box = {};
  for (const axis of axes) {
    const [loGiven, hiGiven] = values[axis.name] || [null, null];
    const given = (v) => (v === null || v === undefined || String(v).trim() === "" ? null : num(v));
    const lo = given(loGiven) ?? axis.min;
    const hi = given(hiGiven) ?? axis.max;
    if (lo > hi || lo < axis.min - EPSILON || hi > axis.max + EPSILON) {
      return { problem: `${axis.name}: from ${formatNumber(axis.min)} to ${formatNumber(axis.max)}, the lower first.` };
    }
    if (Math.abs(hi - lo) <= EPSILON) {
      return { problem: `${axis.name}: the range is empty, from ${formatNumber(lo)} to ${formatNumber(hi)}.` };
    }
    if (Math.abs(lo - axis.min) > EPSILON || Math.abs(hi - axis.max) > EPSILON) box[axis.name] = [lo, hi];
  }
  if (!Object.keys(box).length) return { problem: "A bracket needs a range narrower than the whole axis." };
  return { box };
}

// Why ``box`` cannot be a range of a bracket of ``parent``: it overlaps one
// of the others (``[{name, box}]``, the bracket being changed left out).
export function rangeProblem(parent, box, others, axes) {
  for (const other of others || []) {
    if (other.box && boxesOverlap(box, other.box, axes)) {
      return `It overlaps ${parent} ${bracketLabel(other.box, axes)} (${bracketRange(other.box, axes) || other.name}).`;
    }
  }
  return null;
}

function isEmptyLocation(location) {
  return !location || Object.keys(location).length === 0;
}

// A location with every axis of the font: the default of each axis it does
// not name; an axis the font does not have places nothing.
function wholeLocation(location, defaults) {
  return Object.fromEntries(Object.entries(defaults || {}).map(([axis, value]) => [axis, location?.[axis] ?? value]));
}

// Where a glyph's source is on the font's axes, whole: its font source's
// location, its own over it, and the default of each axis neither names
// (Fontra writes a location without the axes at their default: {Weight: 850}
// is at the default width, not at any width; audit G3R5-2). Null when it is
// not a place of the font (as bracketsync.source_location).
function sourceLocation(glyph, source, fontSources, defaults) {
  const own = source.location || {};
  if ((glyph.axes || []).some((axis) => axis.name in own)) return null;
  const base = source.locationBase;
  if (base && !fontSources?.[base]) return null;
  return wholeLocation({ ...(base ? fontSources[base].location : {}), ...own }, defaults);
}

// The glyph's source at a master: the one based on that font source with no
// location of its own (as Fontra and the import make them), else the one
// placed there (a font born in Hive; lot g3-s5c; as bracketsync.master_source).
// ``fontSources``: the font's, by id; ``defaults``: axisDefaults.
export function masterSourceOf(glyph, sourceId, fontSources = null, defaults = null) {
  const sources = glyph?.sources || [];
  const based = sources.find((s) => s.locationBase === sourceId && isEmptyLocation(s.location));
  if (based) return based;
  if (!fontSources?.[sourceId] || !Object.keys(defaults || {}).length) return null;
  const where = Object.entries(wholeLocation(fontSources[sourceId].location, defaults));
  return (
    sources.find((s) => {
      const place = sourceLocation(glyph, s, fontSources, defaults);
      return place && where.every(([axis, value]) => Math.abs(place[axis] - value) <= EPSILON);
    }) || null
  );
}

// The bracket glyph, as plain data: ``{glyph}`` or ``{problem}``.
// ``fontSources``: the font's sources by id, in the font's order (the
// sparse ones are no masters); ``newId()``: a Glyphs layer id.
// ``filled``: ``{sourceId: {glyph, source}}``, what the bracket has at a master
// where the parent has no source (``filledLayersOf``, where
// ``bracketMastersOf`` wants it); elsewhere, no source: the export
// interpolates it for the file.
export function bracketGlyph(name, parent, parentGlyph, fontSources, box, axes, newId, filled = null) {
  const sources = [];
  const layers = {};
  for (const [sourceId, fontSource] of Object.entries(fontSources || {})) {
    if (fontSource?.isSparse) continue;
    let parentSource = masterSourceOf(parentGlyph, sourceId, fontSources, axisDefaults(axes));
    let parentLayer = parentSource ? parentGlyph.layers?.[parentSource.layerName] : null;
    if (!parentLayer && filled?.[sourceId]) {
      parentSource = filled[sourceId].source;
      parentLayer = { glyph: filled[sourceId].glyph };
    }
    if (!parentLayer) continue; // nothing to copy or to interpolate there
    const layerId = newId();
    const customData = {};
    // The parent's color, as the import gives a bracket layer without its own.
    if (parentSource.customData?.[STATUS] !== undefined) customData[STATUS] = parentSource.customData[STATUS];
    sources.push({ name: "", layerName: layerId, location: {}, locationBase: sourceId, inactive: false, customData });
    layers[layerId] = { glyph: parentLayer.glyph, customData: { [GLYPHS_LAYER_ID]: layerId } };
  }
  if (!sources.length) return { problem: `${parent} has no drawing (no source with a layer) to copy.` };
  return {
    glyph: {
      name,
      axes: parentGlyph.axes || [],
      sources,
      layers,
      customData: { [BRACKET]: infoWithBox({ parent, layers: [], implicit: [] }, box, axes) },
    },
  };
}

// What the components of a layer Hive interpolates keep of the glyph's base
// source, as bracketsync.filled_component_data (audit G3R5-4): the anchor
// each is attached to; its automatic alignment off (GlyphsApp would move it).
function keepComponentData(drawn, base) {
  (drawn.components || []).forEach((component, index) => {
    const anchor = base?.components?.[index]?.customData?.[COMPONENT_ANCHOR];
    component.customData = { ...(anchor !== undefined ? { [COMPONENT_ANCHOR]: anchor } : {}), [COMPONENT_ALIGNMENT]: -1 };
  });
}

// A drawing Hive interpolates, to whole units, as Fontra rounds a source it
// interpolates (addSourceFromInterpolation: the path's roundCoordinates, the
// components' origins), its anchors and advance too, as the server does
// (bracketsync._rounded_glyph; audit G3R5-5).
function roundDrawing(drawn) {
  const round = (object, keys) => {
    for (const key of keys) if (typeof object?.[key] === "number") object[key] = Math.round(object[key]);
  };
  if (drawn.path?.roundCoordinates) drawn.path = drawn.path.roundCoordinates();
  else if (drawn.path?.coordinates) drawn.path.coordinates = Array.from(drawn.path.coordinates, Math.round);
  for (const component of drawn.components || []) round(component.transformation, ["translateX", "translateY"]);
  for (const anchor of drawn.anchors || []) round(anchor, ["x", "y"]);
  round(drawn, ["xAdvance", "yAdvance", "verticalOrigin"]);
}

// The masters a bracket of the glyph has a source at, by id, as
// bracketsync.bracket_masters says (Jérémie's decision of 15 December 2026,
// G3R5-6, b): those where the glyph has one (the export interpolates the
// others for the file). All of them when the glyph has several sources, one
// of them between the masters, where a bracket cannot have one; the default
// one for the copy of an only source that is between the masters.
export function bracketMastersOf(glyph, fontSources, defaults) {
  const masters = Object.keys(fontSources || {}).filter((id) => !fontSources[id]?.isSparse);
  const have = masters.filter((id) => glyph?.layers?.[masterSourceOf(glyph, id, fontSources, defaults)?.layerName]);
  const drawing = (glyph?.sources || []).filter((s) => !s.inactive && glyph.layers?.[s.layerName]);
  const places = Object.fromEntries(masters.map((id) => [id, wholeLocation(fontSources[id].location, defaults)]));
  const same = (a, b) => Object.keys(b).every((axis) => Math.abs(a[axis] - b[axis]) <= EPSILON);
  if (drawing.length === 1 && !have.length) {
    return [masters.find((id) => same(places[id], wholeLocation({}, defaults))) ?? masters[0]].filter(Boolean);
  }
  if (drawing.length < 2) return have;
  const own = new Set((glyph.axes || []).map((axis) => axis.name));
  const between = drawing.some((source) => {
    const location = Object.fromEntries(Object.entries(source.location || {}).filter(([axis]) => !own.has(axis)));
    const place = sourceLocation({}, { locationBase: source.locationBase, location }, fontSources, defaults);
    return place && !masters.some((id) => same(place, places[id]));
  });
  return between ? masters : have;
}

// What the bracket has at those of its masters where the glyph has no source
// (bracketsync.filled_layers): ``{sourceId: {glyph, source}}``, the drawing
// Hive interpolates there (the glyph's own controller), else a copy of its
// source (its only one is always copied). Empty when it has no drawing at
// all. ``axes``: designAxes; without them, the controller's own (Fontra's, in
// design coordinates).
export async function filledLayersOf(controller, fontSources, axes = null) {
  const glyph = controller?.glyph;
  const defaults = axes
    ? axisDefaults(axes)
    : Object.fromEntries((controller?.fontAxesSourceSpace || []).map((a) => [a.name, a.defaultValue]));
  const drawnAt = (id) => {
    const source = masterSourceOf(glyph, id, fontSources, defaults);
    return source && glyph.layers?.[source.layerName] ? source : null;
  };
  const lacking = bracketMastersOf(glyph, fontSources, defaults).filter((id) => !drawnAt(id));
  if (!lacking.length) return {};
  // The default master's source, else the first master's it has, else its first.
  const masters = Object.keys(fontSources).filter((id) => !fontSources[id]?.isSparse);
  const atDefault = masters.find((id) =>
    Object.entries(wholeLocation(fontSources[id].location, defaults)).every(([axis, v]) => Math.abs(v - defaults[axis]) <= EPSILON)
  );
  const base =
    (atDefault && drawnAt(atDefault)) || masters.map(drawnAt).find(Boolean) || glyph.sources.find((s) => glyph.layers?.[s.layerName]);
  const only = glyph.sources.filter((s) => !s.inactive && glyph.layers?.[s.layerName]).length < 2;
  const filled = {};
  for (const id of lacking) {
    let drawn = null;
    try {
      const answer = only ? null : await controller.instantiate?.({ ...(fontSources[id]?.location || {}) });
      drawn = answer?.instance ? answer.instance.copy?.() ?? structuredClone(answer.instance) : null;
      if (drawn) {
        keepComponentData(drawn, glyph.layers[base.layerName].glyph);
        roundDrawing(drawn);
      }
    } catch (error) {
      drawn = null;
    }
    filled[id] = { glyph: drawn || glyph.layers[base.layerName].glyph, source: base };
  }
  return filled;
}

// The rules once the pair of ``parent`` → ``replacement`` is taken out (a
// rule left with no pair goes).
export function rulesWithout(rules, parent, replacement) {
  const result = [];
  for (const rule of rules || []) {
    if (rule?.substitutions?.[parent] !== replacement) {
      result.push(JSON.parse(JSON.stringify(rule)));
      continue;
    }
    const copy = JSON.parse(JSON.stringify(rule));
    delete copy.substitutions[parent];
    if (Object.keys(copy.substitutions).length) result.push(copy);
  }
  return result;
}

// The feature of the rules when a font has none yet: rvrn, or what the
// parameter Feature for Feature Variations says (glyphsimport.feature_tags).
export function bracketFeatureTags(parameters) {
  const found = (parameters || []).find((p) => p?.name === FEATURE_FOR_VARIATIONS && !p.disabled);
  const value = typeof found?.value === "string" ? found.value.trim() : "";
  return [value || "rvrn"];
}

// The change that makes the bracket, and the one that takes it back, as
// Fontra writes them: the glyph and its place in the glyph map, nothing
// else (the server places its pair in the rules). Other arguments are
// accepted and left alone (the rules are not the panel's to send).
export function bracketChanges({ name, glyph }) {
  return {
    change: { c: [{ p: ["glyphs"], f: "=", a: [name, glyph] }, { p: ["glyphMap"], f: "=", a: [name, []] }] },
    rollback: { c: [{ p: ["glyphs"], f: "d", a: [name] }, { p: ["glyphMap"], f: "d", a: [name] }] },
  };
}

// The same, the other way: the bracket ``name`` taken out (``glyph``, what
// it was, for the undo; the server takes its pair out of the rules, and an
// undo, the glyph back with its info, puts it back in the rule of its range).
export function unbracketChanges({ name, glyph }) {
  return {
    change: { c: [{ p: ["glyphs"], f: "d", a: [name] }, { p: ["glyphMap"], f: "d", a: [name] }] },
    rollback: { c: [{ p: ["glyphs"], f: "=", a: [name, glyph] }, { p: ["glyphMap"], f: "=", a: [name, []] }] },
  };
}

// Fontra's lock of a glyph (its "Lock" in the glyph's context menu).
// --- a glyph's properties of GlyphsApp (g3-s4, decision c) -------------------------
// In the glyph's customData, as the .glyphs writes them; a property taken
// off is null (the export takes it off the file); the import's key ({}
// without any property) says it knew the file's lock.
export const GLYPH_PROPERTIES = "com.fontrahive.glyphs.glyph";

// The project's option GlyphsApp-compatible (lot g3-s5, glyphscompat.py):
// kept in the font's custom data, changed in Project settings by the
// project's admins only. With it, a pair of a rule is a bracket (Add
// bracket layer, Delete, Make it a bracket); without it, a rule stays a
// rule, as before G3.
export const GLYPHSAPP_COMPATIBLE = "com.fontrahive.glyphsappCompatible";

// The option as the font keeps it, else as the server said it (null:
// unknown, the server still refuses what it must).
export function glyphsappCompatibleOf(customData, answer = null) {
  const kept = customData?.[GLYPHSAPP_COMPATIBLE];
  if (typeof kept === "boolean") return kept;
  return typeof answer === "boolean" ? answer : null;
}

// The read-only line at the head of the panel.
export function glyphsappCompatibleLine(on) {
  if (on === null) return "";
  return on
    ? "GlyphsApp-compatible: on. A pair of a rule is a bracket, as in GlyphsApp. Changed in Project settings, by the project's admins."
    : "GlyphsApp-compatible: off. Rules stay rules; brackets that came from a .glyphs keep their range. Changed in Project settings, by the project's admins.";
}

export const NOT_COMPATIBLE =
  "this project is not GlyphsApp-compatible: its rules stay rules. An admin of the project can turn GlyphsApp-compatible on in Project settings.";
export const GLYPH_PROPERTY_FIELDS = [
  { key: "category", label: "Category", kind: "text", suggestions: ["Letter", "Number", "Separator", "Punctuation", "Symbol", "Mark", "Other"] },
  { key: "subCategory", label: "Subcategory", kind: "text", suggestions: ["Uppercase", "Lowercase", "Smallcaps", "Ligature", "Nonspacing", "Spacing", "Decimal Digit", "Fraction", "Currency", "Math", "Space"] },
  { key: "script", label: "Script", kind: "text", suggestions: ["latin", "greek", "cyrillic", "arabic", "hebrew", "devanagari", "han", "hangul", "kana"] },
  { key: "production", label: "Production name", kind: "text" },
  { key: "case", label: "Case", kind: "choice", choices: [["", "—"], ["noCase", "No case"], ["upper", "Upper"], ["lower", "Lower"], ["smallCaps", "Small caps"], ["minor", "Minor"], ["other", "Other"]] },
  { key: "direction", label: "Direction", kind: "choice", choices: [["", "—"], ["LTR", "Left to right"], ["RTL", "Right to left"], ["BIDI", "Bidirectional"], ["VTR", "Vertical, to the right"], ["VTL", "Vertical, to the left"]] },
  { key: "note", label: "Note", kind: "long" },
  { key: "tags", label: "Tags", kind: "tags" },
];

// What a field shows of a property.
export function glyphPropertyText(properties, key) {
  const value = properties?.[key];
  if (value === undefined || value === null) return "";
  return Array.isArray(value) ? value.join(", ") : String(value);
}

// The properties with one of them set from what was typed: tags split at
// the commas; an empty field takes the property off (null). undefined:
// nothing to change.
export function glyphPropertiesWith(properties, key, text) {
  const next = { ...(properties || {}) };
  let value;
  if (key === "tags") {
    const tags = String(text ?? "").split(",").map((t) => t.trim()).filter(Boolean);
    // GlyphsApp keeps them sorted (the file format's tags).
    value = tags.length ? [...new Set(tags)].sort() : null;
  } else {
    const trimmed = key === "note" ? String(text ?? "") : String(text ?? "").trim();
    value = trimmed.trim() ? trimmed : null;
  }
  const now = properties?.[key] ?? null;
  if (JSON.stringify(now) === JSON.stringify(value)) return undefined;
  if (value === null && !(properties && key in properties)) return undefined;
  next[key] = value;
  return next;
}

// What GlyphsApp deduces of a glyph from its name and its Unicode (glyphsLib's
// glyphdata, the server's glyph-deduced route, glyphdeduced.py): shown in grey
// in the empty fields (lot g3-s5, point 4). The deduced value of a field.
export function deducedText(deduced, key) {
  const value = deduced?.[key];
  return typeof value === "string" ? value : "";
}

// The code points of a glyph as the route reads them ("0041,0061").
export function unicodesParameter(codePoints) {
  return (codePoints || [])
    .filter((c) => Number.isInteger(c) && c >= 0)
    .map((c) => c.toString(16).toUpperCase().padStart(4, "0"))
    .join(",");
}

// As glyphPropertiesWith, but a value typed into an empty field that is what
// GlyphsApp deduces writes nothing: nothing is written until another value
// is typed (lot g3-s5, point 4).
export function glyphPropertiesWithDeduced(properties, key, text, deduced) {
  const absent = !(properties && key in properties && properties[key] !== null);
  const typed = String(text ?? "").trim();
  if (absent && typed && typed === deducedText(deduced, key)) return undefined;
  return glyphPropertiesWith(properties, key, text);
}

// --- a component's alignment and attachment anchor (g3-s4, decision e) ------------
// fontra-glyphs' keys of a component's customData: -1 is GlyphsApp's
// automatic alignment turned off; 0 (or none) automatic; 1 forced.
export const COMPONENT_ALIGNMENT = "com.glyphsapp.component.alignment";
export const COMPONENT_ANCHOR = "com.glyphsapp.component.anchor";

export function isAutomaticallyAligned(customData) {
  return (customData?.[COMPONENT_ALIGNMENT] ?? 0) !== -1;
}

// The component's customData with its automatic alignment on or off;
// undefined: nothing to change. On is written 0, not left out: the export
// then knows Hive set it (it freezes a component without setting).
export function componentAlignmentWith(customData, automatic) {
  const now = customData?.[COMPONENT_ALIGNMENT];
  if (automatic ? now !== undefined && now !== -1 : now === -1) return undefined;
  return { ...(customData || {}), [COMPONENT_ALIGNMENT]: automatic ? 0 : -1 };
}

// The component's customData with its attachment anchor ("top_1"…); an
// empty field takes it off. undefined: nothing to change.
export function componentAnchorWith(customData, text) {
  const value = String(text ?? "").trim();
  const now = customData?.[COMPONENT_ANCHOR] ?? "";
  if (value === now) return undefined;
  const next = { ...(customData || {}) };
  if (value) next[COMPONENT_ANCHOR] = value;
  else delete next[COMPONENT_ANCHOR];
  return next;
}

// --- an anchor's orientation (g3-s4, decision f) ---------------------------------
// GlyphsApp's option: where the anchor stays when the width changes (from
// the left side, the middle, the right side). Only the .glyphs has it:
// Fontra draws the anchor where it is.
export const ANCHOR_ORIENTATION = "com.fontrahive.glyphs.orientation";
export const ORIENTATION_CHOICES = [["left", "Left"], ["center", "Center"], ["right", "Right"]];

export function orientationOf(anchor) {
  const value = anchor?.customData?.[ANCHOR_ORIENTATION];
  return value === "center" || value === "right" ? value : "left";
}

// The indices of the anchors selected ("anchor/2" in Fontra's selection).
export function selectedAnchorIndices(selection) {
  const out = [];
  for (const item of selection || []) {
    const match = /^anchor\/(\d+)$/.exec(String(item));
    if (match) out.push(Number(match[1]));
  }
  return out.sort((a, b) => a - b);
}

// The anchor's customData with its orientation; undefined: nothing to
// change. "left" is written as such, so that the export takes another one
// off the file (none: as the file has it).
export function anchorOrientationWith(customData, value) {
  if (!ORIENTATION_CHOICES.some(([v]) => v === value)) return undefined;
  if ((customData?.[ANCHOR_ORIENTATION] ?? "left") === value) return undefined;
  return { ...(customData || {}), [ANCHOR_ORIENTATION]: value };
}

export const LOCKED = "fontra.glyph.locked";
export function isLocked(glyph) {
  return !!glyph?.customData?.[LOCKED];
}

// A Glyphs layer id: an upper-case UUID, as GlyphsApp writes them.
export function newLayerId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID().toUpperCase();
  const hex = [...Array(32)].map(() => Math.floor(Math.random() * 16).toString(16)).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-4${hex.slice(13, 16)}-a${hex.slice(17, 20)}-${hex.slice(20)}`.toUpperCase();
}

// --- export, colors --------------------------------------------------------------

// The list once ``names`` are exported (``exported``) or not; the font's
// order kept, new names at the end.
export function skipListWith(list, names, exported) {
  const current = Array.isArray(list) ? [...list] : [];
  if (exported) return current.filter((n) => !names.includes(n));
  for (const name of names) if (!current.includes(name)) current.push(name);
  return current;
}

// The status all the sources of a glyph share: a value, undefined (none on
// any), or null (they differ).
export function commonStatus(sources) {
  const values = (sources || []).map((s) => s?.customData?.[STATUS]);
  if (!values.length) return undefined;
  return values.every((v) => v === values[0]) ? values[0] : null;
}

// glyphsimport.next_status_value: the place in the list, never a value taken.
export function nextStatusValue(definitions) {
  const taken = (definitions || []).map((d) => d?.value).filter((v) => Number.isInteger(v));
  return Math.max(definitions.length, ...taken.map((v) => v + 1));
}

function sameRGBA(a, b) {
  return a?.length === b?.length && a.every((x, i) => Math.abs(x - b[i]) <= 1 / 512);
}

// One of Glyphs' twelve colors as a status: the definition the font has for
// it, or a new one at the end (``added``).
export function definitionsWithGlyphsColor(definitions, index) {
  const [label, color] = GLYPHS_COLORS[index];
  const list = Array.isArray(definitions) ? definitions.map((d) => ({ ...d })) : [];
  const found = list.find((d) => sameRGBA(d.color, color));
  if (found) return { definitions: list, value: found.value, added: false };
  const value = nextStatusValue(list);
  list.push({ color: [...color], label, value });
  return { definitions: list, value, added: true };
}

// The statuses whose value is not their place in the list: Fontra's grid
// reads definitions[status], its sources panel the value; they then show
// different colors (a definition deleted in Font info).
export function misplacedStatuses(definitions) {
  return (definitions || []).filter((d, i) => d?.value !== i).map((d) => d?.label ?? String(d?.value));
}

export function cssColor(rgba) {
  const [r, g, b, a = 1] = rgba || [0, 0, 0, 0];
  return `rgba(${Math.round(r * 255)}, ${Math.round(g * 255)}, ${Math.round(b * 255)}, ${a})`;
}

// --- Glyphs' notation of a value (OpenStep property lists, as Glyphs writes them)

const BARE = /^[A-Za-z0-9._\/-]+$/;
const NUMBER = /^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/;

function quote(text) {
  return (
    '"' +
    text.replace(/[\\"\n\t]/g, (c) => ({ "\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t" })[c]) +
    '"'
  );
}

export function formatGlyphsValue(value) {
  if (value === true) return "1";
  if (value === false) return "0";
  if (typeof value === "number") return formatNumber(value);
  if (typeof value === "string") return BARE.test(value) && !NUMBER.test(value) ? value : quote(value);
  if (Array.isArray(value)) return `(${value.map(formatGlyphsValue).join(", ")})`;
  if (value && typeof value === "object") {
    return `{${Object.entries(value).map(([k, v]) => `${formatGlyphsValue(k)} = ${formatGlyphsValue(v)};`).join(" ")}}`;
  }
  return '""';
}

// The value of a text in Glyphs' notation; throws an Error saying where it
// cannot be read. A bare word that is a number is a number.
export function parseGlyphsValue(text) {
  let i = 0;
  const s = String(text ?? "");
  const fail = (what) => {
    throw new Error(`${what} at character ${i + 1}`);
  };
  const space = () => {
    while (i < s.length) {
      if (/\s/.test(s[i])) i++;
      else if (s.startsWith("//", i)) while (i < s.length && s[i] !== "\n") i++;
      else if (s.startsWith("/*", i)) {
        const end = s.indexOf("*/", i + 2);
        if (end === -1) fail("unclosed comment");
        i = end + 2;
      } else break;
    }
  };
  const value = () => {
    space();
    if (i >= s.length) fail("a value is missing");
    const c = s[i];
    if (c === "(") {
      i++;
      const items = [];
      space();
      if (s[i] === ")") {
        i++;
        return items;
      }
      for (;;) {
        items.push(value());
        space();
        if (s[i] === ",") {
          i++;
          space();
          if (s[i] === ")") {
            i++;
            return items;
          }
        } else if (s[i] === ")") {
          i++;
          return items;
        } else fail("“,” or “)” expected");
      }
    }
    if (c === "{") {
      i++;
      const dict = {};
      for (;;) {
        space();
        if (s[i] === "}") {
          i++;
          return dict;
        }
        const key = value();
        if (typeof key !== "string" && typeof key !== "number") fail("a key must be a word or a string");
        space();
        if (s[i] !== "=") fail("“=” expected");
        i++;
        dict[String(key)] = value();
        space();
        if (s[i] !== ";") fail("“;” expected");
        i++;
      }
    }
    if (c === '"') {
      i++;
      let out = "";
      while (i < s.length && s[i] !== '"') {
        if (s[i] === "\\") {
          const e = s[i + 1];
          if (e === "U" && /^[0-9a-fA-F]{4}$/.test(s.slice(i + 2, i + 6))) {
            out += String.fromCharCode(parseInt(s.slice(i + 2, i + 6), 16));
            i += 6;
            continue;
          }
          out += { n: "\n", t: "\t", r: "\r" }[e] ?? e;
          i += 2;
        } else out += s[i++];
      }
      if (i >= s.length) fail("unclosed string");
      i++;
      return out;
    }
    const start = i;
    while (i < s.length && /[A-Za-z0-9._\/+\-$:]/.test(s[i])) i++;
    if (i === start) fail(`unexpected “${c}”`);
    const word = s.slice(start, i);
    return NUMBER.test(word) ? Number(word) : word;
  };
  const result = value();
  space();
  if (i < s.length) fail("more text after the value");
  return result;
}

// --- instances ---------------------------------------------------------------------

// One instance per master, as the export makes them for a font that keeps
// none (glyphssettings.build_skeleton): name and position of each master.
export function instancesOfMasters(sources, axes) {
  const design = designAxes(axes);
  const atDiscreteDefaults = (s) =>
    (axes || []).every(
      (a) => !Array.isArray(a.values) || (s.location?.[a.name] ?? a.defaultValue) === a.defaultValue
    );
  // A source off a discrete axis' default is no master of the (first) file.
  return Object.values(sources || {})
    .filter((s) => s && !s.isSparse && atDiscreteDefaults(s))
    .map((s) => ({ name: s.name, axesValues: design.map((a) => s.location?.[a.name] ?? a.default) }));
}

// An instance changed by the panel: ``field`` set to ``value`` (null or ""
// removes it). A new position drops the interpolation Glyphs computed for
// the old one, unless it was set by hand.
export function instanceWith(instance, field, value) {
  const copy = JSON.parse(JSON.stringify(instance || {}));
  if (field === "exports") {
    if (value) delete copy.exports;
    else copy.exports = 0;
    return copy;
  }
  if (field === "isBold" || field === "isItalic") {
    if (value) copy[field] = 1;
    else delete copy[field];
    return copy;
  }
  if (value === null || value === "" || value === undefined) delete copy[field];
  else copy[field] = value;
  if (field === "axesValues" && !copy.manualInterpolation) delete copy.instanceInterpolations;
  return copy;
}

export function duplicateName(name, names) {
  let candidate = `${name} copy`;
  for (let n = 2; names.includes(candidate); n++) candidate = `${name} copy ${n}`;
  return candidate;
}

export function newInstanceName(names) {
  let candidate = "Instance";
  for (let n = 2; names.includes(candidate); n++) candidate = `Instance ${n}`;
  return candidate;
}

// The custom parameters once one changes; a name the export makes, or one
// already there, is refused (an Error says why).
export function parametersWith(parameters, index, entry) {
  const list = JSON.parse(JSON.stringify(Array.isArray(parameters) ? parameters : []));
  // Feature for Feature Variations kept from a .glyphs is Font info's Rule
  // processing: the panel neither takes it out nor changes it (G3R2-3: the
  // server, its warning and the export read the brackets' feature there).
  if (index >= 0 && list[index]?.name === FEATURE_FOR_VARIATIONS) {
    throw new Error(`${FEATURE_FOR_VARIATIONS} is Font info's Rule processing (Rules): it stays as the .glyphs has it`);
  }
  if (entry === null) {
    list.splice(index, 1);
    return list;
  }
  const name = String(entry.name || "").trim();
  if (!name) throw new Error("A parameter needs a name");
  if (MADE_BY_THE_EXPORT.includes(name)) throw new Error(`${name} is written by the export itself`);
  // The rules' feature has one place: Font info ▸ Rules ▸ Rule processing,
  // which the export writes as this parameter (audit G3-10).
  if (name === FEATURE_FOR_VARIATIONS) {
    throw new Error(`${name} is Font info's Rule processing (Rules): the export writes it from there`);
  }
  if (list.some((p, i) => i !== index && p.name === name)) throw new Error(`There is already a parameter ${name}`);
  const made = { name, value: entry.value };
  if (entry.disabled) made.disabled = 1;
  if (index === -1) list.push(made);
  else list[index] = made;
  return list;
}

// --- properties (G3) ------------------------------------------------------------------
//
// The properties of the file Fontra has no field for, kept by the import in
// PROPERTIES of the font's customData (glyphssettings.read_glyphs): {key,
// value}, or {key, values: [{language, value}]} for a localized one. A
// property Font info has a field for is kept there only for its other
// languages: its main language is Font info's (glyphssettings.write_font_level).

export const PROPERTIES = "com.fontrahive.glyphs.properties";
// glyphssettings.LOCALIZED.
export const LOCALIZED_PROPERTIES = [
  "familyNames", "copyrights", "designers", "manufacturers", "licenses", "trademarks", "descriptions",
  "sampleTexts", "compatibleFullNames", "styleNames", "styleMapFamilyNames", "styleMapStyleNames",
  "preferredFamilyNames", "preferredSubfamilyNames", "variableStyleNames", "postscriptFullNames",
];
// glyphssettings.INFO_PROPERTIES: the property -> Font info's field.
export const INFO_PROPERTIES = {
  copyrights: "copyright", designers: "designer", designerURL: "designerURL", licenses: "licenseDescription",
  manufacturers: "manufacturer", manufacturerURL: "manufacturerURL", trademarks: "trademark", vendorID: "vendorID",
  licenseURL: "licenseInfoURL", descriptions: "description", sampleTexts: "sampleText",
};
// glyphssettings.MAIN_LANGUAGES.
const MAIN_LANGUAGES = ["dflt", "default", "ENG"];

// The language whose value Font info shows (glyphssettings.main_language).
export function mainLanguage(entry) {
  const languages = (entry?.values || []).map((v) => v?.language);
  return MAIN_LANGUAGES.find((l) => languages.includes(l)) || languages[0] || "dflt";
}

// The properties once ``key`` says ``value`` in ``language`` (a property
// that is not localized has no language). ``infoValue``: Font info's value
// of a property it has a field for (its main language, kept in the entry
// so that the export finds the main language). Throws, in words.
export function propertiesWith(list, key, language, value, infoValue) {
  const next = JSON.parse(JSON.stringify(Array.isArray(list) ? list : []));
  key = String(key || "").trim();
  if (!key) throw new Error("A property needs a key");
  if (typeof value !== "string" || !value.length) throw new Error("A property needs a value");
  const field = INFO_PROPERTIES[key];
  const index = next.findIndex((p) => p?.key === key);
  if (!LOCALIZED_PROPERTIES.includes(key)) {
    if (field) throw new Error(`${key} is Font info's ${field}`);
    if (index === -1) next.push({ key, value });
    else next[index] = { key, value };
    return next;
  }
  language = String(language || "").trim() || "dflt";
  const entry = index === -1 ? { key, values: [] } : next[index];
  if (!Array.isArray(entry.values)) entry.values = entry.value !== undefined ? [{ language: "dflt", value: entry.value }] : [];
  delete entry.value;
  if (field) {
    if (!entry.values.length) {
      if (typeof infoValue !== "string" || !infoValue) throw new Error(`Font info has no ${field} yet: write it there first`);
      entry.values.push({ language: "dflt", value: infoValue });
    }
    if (language === mainLanguage(entry)) throw new Error(`The ${language} value of ${key} is Font info's ${field}`);
  }
  const found = entry.values.find((v) => v?.language === language);
  if (found) found.value = value;
  else entry.values.push({ language, value });
  if (index === -1) next.push(entry);
  return next;
}

// The properties without ``key`` (``language`` null), or without its value
// in ``language`` (the entry goes with its last language, or with all but
// Font info's main one).
export function propertiesWithout(list, key, language = null) {
  const next = JSON.parse(JSON.stringify(Array.isArray(list) ? list : []));
  const index = next.findIndex((p) => p?.key === key);
  if (index === -1) return next;
  if (language === null) {
    next.splice(index, 1);
    return next;
  }
  const entry = next[index];
  const main = mainLanguage(entry);
  if (INFO_PROPERTIES[key] && language === main) return next; // Font info's
  entry.values = (entry.values || []).filter((v) => v?.language !== language);
  const left = entry.values.filter((v) => !(INFO_PROPERTIES[key] && v?.language === main));
  if (!left.length) next.splice(index, 1);
  return next;
}

// --- the metrics keys ----------------------------------------------------------------
//
// The keys the import keeps (=H, =H+10, =|n, =240, ==H…, glyphsimport.METRICS_KEYS):
// {left, right, width} in the customData of a glyph, and in that of one of
// its sources (the key of a layer: it goes first). The server alone says
// what a key means and what it gives (fontra_hive.metricskeys); this is
// what the panel needs to show it and to apply an answer.

export const METRICS_KEYS = "com.fontrahive.metricsKeys";
export const METRICS_SIDES = ["left", "right", "width"];
export const METRICS_LABELS = { left: "Left", right: "Right", width: "Width" };
// How many glyphs the server looks at in one request (metricskeys.MAX_ASKED).
export const METRICS_MAX_ASKED = 300;

// The keys of a customData: only the sides that have a text.
export function keysOf(customData) {
  const found = {};
  const keys = customData?.[METRICS_KEYS];
  if (!keys || typeof keys !== "object") return found;
  for (const side of METRICS_SIDES) {
    if (typeof keys[side] === "string" && keys[side].trim() !== "") found[side] = keys[side];
  }
  return found;
}

// The keys with one side changed (a text, or none to remove it); undefined
// when no key is left, so that the customData keeps nothing.
export function keysWith(keys, side, text) {
  const next = { ...keysOf({ [METRICS_KEYS]: keys }) };
  const value = (text ?? "").trim();
  if (value === "") delete next[side];
  else next[side] = value;
  return Object.keys(next).length ? next : undefined;
}

// Which key a side follows on a layer: that of the source, else that of the
// glyph. {text, from: "source" | "glyph"}, or null.
export function effectiveKey(glyphKeys, sourceKeys, side) {
  if (sourceKeys?.[side]) return { text: sourceKeys[side], from: "source" };
  if (glyphKeys?.[side]) return { text: glyphKeys[side], from: "glyph" };
  return null;
}

// What the answer of the server says of one glyph: its layers that do not
// follow their keys, [{layer, source, dx, xAdvance, sides: {side: {key, now, target}}}].
export function driftOf(answer, glyphName) {
  const found = (answer?.outOfSync || []).find((g) => g.glyph === glyphName);
  return found ? found.layers : [];
}

// The keys Hive cannot apply on a glyph, said once each: [{side, key, text}].
export function problemsOf(answer, glyphName) {
  const seen = new Set();
  const problems = [];
  for (const p of answer?.problems || []) {
    if (p.glyph !== glyphName) continue;
    const id = `${p.side}|${p.key}|${p.text}`;
    if (seen.has(id)) continue;
    seen.add(id);
    problems.push({ side: p.side, key: p.key, text: p.text });
  }
  return problems;
}

// The line the panel says for one of them. A glyph whose calculation
// stopped (audit G2-5) has no side: the server's sentence alone.
export function problemLine(problem) {
  const where = problem.side ? `${METRICS_LABELS[problem.side]} ${problem.key}: ` : "";
  return `${where}${problem.text}. It stays as it is.`;
}

// One side updated alone on one layer, as Glyphs' button does: the left
// side moves the drawing (and the width with it), the right side changes
// the width, the width is set. {dx, dAdvance} or {dx: 0, advance}.
// ``now``: what the layer has when the change is made (measuredOf), never
// what an answer said: a second click then changes nothing.
export function sideChange(side, now, target) {
  if (side === "left") return { dx: target - now, dAdvance: target - now };
  if (side === "right") return { dx: 0, dAdvance: target - now };
  return { dx: 0, advance: target };
}

// Move the drawing of a layer (its paths, the offsets of its components, its
// anchors) by dx, and give it its width. ``layer`` is a StaticGlyph.
export function moveLayer(layer, change) {
  const dx = change.dx || 0;
  if (dx) {
    const coordinates = layer.path?.coordinates;
    if (coordinates) {
      for (let i = 0; i < coordinates.length; i += 2) coordinates[i] += dx;
    }
    for (const component of layer.components || []) {
      component.transformation.translateX = (component.transformation.translateX || 0) + dx;
    }
    for (const anchor of layer.anchors || []) anchor.x += dx;
  }
  if (change.advance !== undefined) layer.xAdvance = change.advance;
  else if (change.dAdvance) layer.xAdvance = (layer.xAdvance || 0) + change.dAdvance;
}

// What a layer has now, measured as the server measures it
// (metricskeys.StoreProvider._draw): the true bounds of its outline, its
// components drawn in, its anchors left out. ``controller``: Fontra's
// StaticGlyphController of the layer. {left, right, width}; left and right
// null for a drawing without outline.
export function measuredOf(controller) {
  const width = num(controller?.xAdvance) ?? 0;
  const bounds = controller?.bounds;
  if (!bounds) return { left: null, right: null, width };
  return { left: bounds.xMin, right: width - bounds.xMax, width };
}

// The keys of a layer of the answer, applied to what the layer has now (and
// not to what the server measured, which may be an edit behind: hotfix
// g2-metrics): {dx, advance}, in Glyphs' order, as metricskeys.apply_targets.
// ``targets``: {side: target}.
export function changeFrom(measured, targets) {
  const { left, right, width } = measured;
  if (left === null || left === undefined) {
    return { dx: 0, advance: targets.width !== undefined ? targets.width : width };
  }
  const ink = width - left - right;
  let newLeft = left;
  let newWidth = width;
  if (targets.left !== undefined) {
    newWidth += targets.left - left;
    newLeft = targets.left;
  }
  if (targets.right !== undefined) newWidth = newLeft + ink + targets.right;
  if (targets.width !== undefined) newWidth = targets.width;
  return { dx: newLeft - left, advance: newWidth };
}

// What every key of a layer of the answer says: ``targets`` (the sides that
// follow their key too), else the sides it lists.
export function targetsOf(layer) {
  if (layer?.targets && typeof layer.targets === "object") return { ...layer.targets };
  const targets = {};
  for (const [side, entry] of Object.entries(layer?.sides || {})) {
    const target = entry?.target === null || entry?.target === undefined ? null : num(entry.target);
    if (target !== null) targets[side] = target;
  }
  return targets;
}

// Whether a change leaves a layer of that width as it is.
export function changesNothing(change, width) {
  const EPSILON = 1e-6;
  if (Math.abs(change.dx || 0) > EPSILON) return false;
  if (change.advance !== undefined) return Math.abs(change.advance - width) <= EPSILON;
  return Math.abs(change.dAdvance || 0) <= EPSILON;
}

// Apply changes [{layer, change}] to a glyph. Returns how many layers it changed.
export function applyChanges(glyph, changes) {
  let done = 0;
  for (const { layer: layerName, change } of changes) {
    const layer = glyph.layers?.[layerName]?.glyph;
    if (!layer) continue;
    moveLayer(layer, change);
    done++;
  }
  return done;
}

// The names of the glyphs of the text, once each, at most ``max``.
export function textGlyphNames(positionedLines, max = METRICS_MAX_ASKED) {
  const names = [];
  const seen = new Set();
  for (const line of positionedLines || []) {
    for (const glyph of line?.glyphs || []) {
      const name = glyph?.glyphName;
      if (!name || seen.has(name)) continue;
      seen.add(name);
      names.push(name);
      if (names.length >= max) return names;
    }
  }
  return names;
}

// "12 glyphs do not follow their metrics keys." (the preview of the whole font).
export function previewSentence(answer) {
  const n = answer?.outOfSyncCount ?? 0;
  if (!n) return "Every glyph follows its metrics keys.";
  return `${n} glyph${n === 1 ? " does" : "s do"} not follow ${n === 1 ? "its" : "their"} metrics keys.`;
}

// What a side says in the panel: "Left 100 · =H gives 70".
export function driftLine(side, entry) {
  return `${METRICS_LABELS[side]} ${formatNumber(entry.now)} · ${entry.key} gives ${formatNumber(entry.target)}`;
}

// --- what may be changed -------------------------------------------------------------

// null: may change the font settings; else the words of the refusal.
export function settingsRefusal(capabilities) {
  if (!capabilities || capabilities.includes("*")) return null;
  if (!capabilities.includes("edit")) return READ_ONLY;
  if (!capabilities.includes("fontsettings")) return KEPT_SETTINGS;
  return null;
}

export function glyphRefusal(capabilities) {
  if (!capabilities || capabilities.includes("*")) return null;
  return capabilities.includes("edit") ? null : READ_ONLY;
}

// The panel's lines about the exported files (glyphs-file route):
// D16, and the default master when it is not the first of a file. Too many
// combinations of the values of the discrete axes: the server's sentence,
// the same as the Download's (audit G2-1).
export function fileNotes(answer) {
  const notes = [];
  if (!answer) return notes;
  if (typeof answer.refused === "string" && answer.refused) notes.push(answer.refused);
  const listed = (answer.files || []).length;
  if (Number.isInteger(answer.filesCount) && answer.filesCount > listed) {
    // The answer is bounded (audit G2-V3): the first files only.
    notes.push(
      `The export writes ${answer.filesCount} .glyphs files; the first ${listed} are said here.`
    );
  }
  for (const file of answer.files || []) {
    if (file.default && file.masters?.length && file.masters[0] !== file.default) {
      notes.push(
        `Default master: ${file.default}. It is not the first master of ${file.file}; the file says it with Variable Font Origin.`
      );
    }
  }
  const kept = [];
  if (answer.instances) kept.push(`${answer.instances} instance${answer.instances === 1 ? "" : "s"}`);
  if (answer.customParameters) {
    kept.push(`${answer.customParameters} custom parameter${answer.customParameters === 1 ? "" : "s"}`);
  }
  if (!answer.template && kept.length) {
    notes.push(
      `This font has ${kept.join(" and ")} of Glyphs. They go into its .glyphs, not into the fonts of the Download (TTF, WOFF2), which are built from the font itself.`
    );
  }
  return notes;
}

// ---------------------------------------------------------------------------
// The panel

const NOTICE_LAYER_ID = "hive.glyphsapp.bracket-notice";

const STYLES = `
  :host {
    display: block;
    height: 100%;
    overflow: auto;
    font-size: 0.9em;
    --hive-glyphsapp-muted: rgba(128, 128, 128, 0.9);
  }
  .panel { padding: 0.8em 1em 1.2em; display: grid; gap: 0.7em; align-content: start; }
  .header { display: flex; align-items: center; gap: 0.45em; font-weight: bold; }
  .header img { width: 1.25em; height: 1.25em; }
  .header .subject { font-weight: normal; color: var(--hive-glyphsapp-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  section { display: grid; gap: 0.35em; }
  h4 { margin: 0.3em 0 0; font-size: 0.95em; }
  .row { display: flex; align-items: center; gap: 0.5em; flex-wrap: wrap; }
  .note { color: var(--hive-glyphsapp-muted); font-size: 0.92em; line-height: 1.35; }
  .badge { font-size: 0.85em; padding: 0.05em 0.45em; border-radius: 0.6em; background: rgba(128,128,128,0.18); }
  .swatch { width: 0.9em; height: 0.9em; border-radius: 0.2em; border: 1px solid rgba(128,128,128,0.5); display: inline-block; }
  .bracket { display: grid; text-align: left; background: none; border: 1px solid rgba(128,128,128,0.3);
             border-radius: 0.4em; padding: 0.3em 0.5em; cursor: pointer; color: inherit; font: inherit; }
  .bracket:hover { background: rgba(128,128,128,0.12); }
  .bracket .technical { font-size: 0.8em; color: var(--hive-glyphsapp-muted); }
  .bracket-row { display: grid; grid-template-columns: 1fr auto; gap: 0.4em; align-items: center; }
  .hand-rule-row { display: grid; grid-template-columns: 1fr auto; gap: 0.2em 0.4em; align-items: center; }
  .hand-rule-row .note { grid-column: 1; }
  .hand-rule-row .make-bracket { grid-row: 1 / span 2; grid-column: 2; }
  .new-bracket { display: grid; gap: 0.35em; border-top: 1px solid rgba(128,128,128,0.25); padding-top: 0.45em; }
  .banner { border-radius: 0.4em; padding: 0.5em 0.6em; background: rgba(0, 120, 200, 0.12); display: grid; gap: 0.4em; }
  .range { display: grid; grid-template-columns: auto 1fr 1fr; gap: 0.25em 0.4em; align-items: center; }
  input[type=number] { width: 5.5em; }
  input[type=text], textarea { width: 100%; box-sizing: border-box; font: inherit; }
  textarea { font-family: monospace; min-height: 2.2em; }
  .property .code { font-family: monospace; min-width: 3.5em; }
  .property .row input.value, .property .row input.new-value { flex: 1; }
  .instance, .parameter, .property { border: 1px solid rgba(128,128,128,0.3); border-radius: 0.4em; padding: 0.4em 0.5em; display: grid; gap: 0.3em; }
  .error { color: #d23; font-size: 0.9em; }
  .error:not(:empty) { margin: 0.3em 0; }
  .new-range input[type=number] { width: 7.5em; }
  .keys { display: grid; gap: 0.2em; }
  .keys .scope { font-size: 0.85em; color: var(--hive-glyphsapp-muted); }
  .fields { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.3em; }
  .fields .key { display: grid; gap: 0.1em; font-size: 0.85em; }
  /* A key's zero and O apart (=0 and =O): a slashed zero (hotfix g2-metrics). */
  .fields .key input {
    font-family: ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, "DejaVu Sans Mono", monospace;
    font-variant-numeric: slashed-zero;
    font-feature-settings: "zero" 1;
  }
  .drift { font-variant-numeric: slashed-zero; font-feature-settings: "zero" 1; }
  input.out-of-sync { border-color: #d23; color: #d23; }
  .drift { display: flex; align-items: center; justify-content: space-between; gap: 0.5em; color: #d23; font-size: 0.92em; }
  .note.preview-names { word-break: break-word; }
  .anchor-row .anchor-name { font-weight: bold; min-width: 4em; }
  .component-row { display: grid; gap: 0.2em; border: 1px solid rgba(128,128,128,0.3); border-radius: 0.4em; padding: 0.3em 0.5em; }
  .component-row .component-name { font-weight: bold; }
  .component-row input.component-anchor { flex: 1; }
  .glyph-fields { display: grid; grid-template-columns: 1fr 1fr; gap: 0.3em 0.5em; }
  .glyph-field { display: grid; gap: 0.1em; font-size: 0.85em; }
  .glyph-property::placeholder { color: var(--hive-glyphsapp-muted); }
  select.glyph-property.deduced, option.deduced { color: var(--hive-glyphsapp-muted); }
  .glyph-field:has(textarea), .glyph-field:has(.property-tags) { grid-column: 1 / span 2; }
  button[disabled], input[disabled], select[disabled], textarea[disabled] { opacity: 0.55; }
`;

function el(tag, attrs = {}, children = []) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) element.addEventListener(key.slice(2), value);
    else if (key === "class") element.className = value;
    else if (key in element && typeof value !== "string") element[key] = value;
    else element.setAttribute(key, value === true ? "" : value);
  }
  for (const child of [].concat(children)) {
    if (child === null || child === undefined || child === false) continue;
    element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return element;
}

export class HiveGlyphsAppPanel extends HTMLElement {
  identifier = "hive-glyphsapp";
  iconPath = "/hive/plugin/glyphsapp.svg";

  constructor(editor, { projectName = "", branch = "main" } = {}) {
    super();
    this.editor = editor;
    this.projectName = projectName;
    this.branch = branch;
    this.visible = false;
    this.capabilities = null; // unknown: allowed, the server still says no
    this.fileAnswer = null; // the glyphs-file route's answer
    this.rendering = Promise.resolve();
    this.renderQueued = false;
    this.problem = ""; // the last refusal, shown under the header
    this.metricsAnswer = null; // {glyph, answer}: what the server says of the selected glyph's keys
    this.metricsDelay = 600; // ms of quiet before the keys are looked at again
    this.metricsTimer = null;
    this.metricsPending = Promise.resolve();
    this.metricsResolve = null;
    this.metricsNote = ""; // what the last Update metrics did
    // One Update at a time (hotfix g2-metrics): its buttons are off from the
    // click until the keys have been looked at again after it.
    this.gesture = null; // the Update running, a promise
    this.metricsAsked = 0; // how many times the keys were asked
    this.metricsShown = 0; // the asking whose answer is shown
    this.metricsAwaited = 0; // an Update waits for this asking (0: none)
    this.fontUpdating = false; // the whole font's Update, sent
    this.fontResult = ""; // what the whole-font preview or update said: a line, no button
    this.preview = null; // the whole-font preview: {loading} | {answer}
    this.parameterScope = "font"; // the custom parameters shown: the font's, or a master's (its source id)
    this.compatibleAnswer = null; // GlyphsApp-compatible as the access route said it (lot g3-s5)
    this.deducedCache = new Map(); // "name|unicodes" -> what GlyphsApp deduces (null: being asked)

    const shadow = this.attachShadow({ mode: "open" });
    shadow.append(el("style", {}, [STYLES]));
    this.titleIcon = el("img", { alt: "", src: this.iconPath });
    this.subjectElement = el("span", { class: "subject" });
    this.problemElement = el("div", { class: "error", role: "status" });
    this.body = el("div", { class: "body" });
    this.panelElement = el("div", { class: "panel" }, [
      el("div", { class: "header" }, [this.titleIcon, el("span", {}, ["GlyphsApp"]), this.subjectElement]),
      this.problemElement,
      this.body,
    ]);
    shadow.append(this.panelElement);
    // The message of a gesture is shown right under the control that made it
    // (lot g3-s5c): the control last used is remembered, and looked for again
    // after each render. Without one, the message stays under the header.
    this.problemAnchor = null;
    this.problemFresh = false;
    for (const type of ["click", "change"]) {
      this.body.addEventListener(type, (event) => this.rememberAnchor(event), true);
    }

    const settings = editor.sceneController?.sceneSettingsController;
    settings?.addKeyListener(["selectedGlyphName"], () => {
      this.preview = null;
      this.metricsNote = "";
      this.fontResult = "";
      // The message of a gesture is the glyph's it was made on (Jérémie's
      // decision of 15 December 2026, G3R5-7): gone with it. An answer that
      // comes later finds no button of its own here: under the header.
      this.showProblem("");
      this.problemAnchor = null;
      this.scheduleRender();
      this.scheduleMetrics();
    });
    settings?.addKeyListener(["editLayerName"], () => this.scheduleRender());
    // The anchors selected (g3-s4, f): their orientation.
    settings?.addKeyListener(["selection"], () => this.scheduleRender());
    const font = editor.fontController;
    font?.addChangeListener?.({ customData: null, conditionalSubstitutions: null, glyphs: null, sources: null }, () => {
      this.scheduleRender();
      this.scheduleMetrics();
    });
    this.installNoticeLayer();
    this.loadCapabilities();
  }

  setIcon(path) {
    this.iconPath = path;
    this.titleIcon.src = path;
  }

  get fontController() {
    return this.editor.fontController;
  }

  get selectedGlyphName() {
    return this.editor.sceneController?.sceneSettings?.selectedGlyphName || null;
  }

  apiURL(route) {
    const url = new URL(`/api/hive/projects/${encodeURIComponent(this.projectName)}/${route}`, window.location.origin);
    url.searchParams.set("branch", this.branch);
    return url;
  }

  async loadCapabilities() {
    try {
      const response = await fetch(this.apiURL("access"));
      if (!response.ok) return;
      const { capabilities, glyphsappCompatible } = await response.json();
      if (typeof glyphsappCompatible === "boolean") this.compatibleAnswer = glyphsappCompatible;
      if (Array.isArray(capabilities)) this.capabilities = capabilities;
      this.scheduleRender();
    } catch (error) {
      // unknown: the server still says no if it must
    }
  }

  async loadFile() {
    try {
      const response = await fetch(this.apiURL("glyphs-file"));
      this.fileAnswer = response.ok ? await response.json() : null;
    } catch (error) {
      this.fileAnswer = null;
    }
  }

  // --- sidebar protocol ----------------------------------------------------

  async toggle(on, focus) {
    this.visible = on;
    if (on) {
      this.fileLoaded = false;
      this.scheduleRender();
      this.scheduleMetrics();
    }
  }

  scheduleRender() {
    if (!this.visible || this.renderQueued) return;
    this.renderQueued = true;
    this.rendering = this.rendering.then(async () => {
      this.renderQueued = false;
      try {
        await this.render();
      } catch (error) {
        console.error("Fontra Hive: GlyphsApp panel", error);
      }
    });
  }

  // For tests and for whoever waits for the panel to show what is now.
  async settled() {
    while (this.gesture) await this.gesture;
    await this.metricsPending;
    let last;
    do {
      last = this.rendering;
      await last;
    } while (last !== this.rendering);
  }

  // --- what the font has -----------------------------------------------------

  axes() {
    return this.fontController?.axes?.axes || [];
  }

  async rules() {
    try {
      return (await this.fontController.getConditionalSubstitutions())?.rules || [];
    } catch (error) {
      return [];
    }
  }

  glyphNames() {
    return Object.keys(this.fontController?.glyphMap || {});
  }

  // GlyphsApp-compatible (lot g3-s5): true, false, or null (unknown: the
  // panel offers what it did, the server refuses what it must).
  compatible() {
    return glyphsappCompatibleOf(this.fontController?.customData, this.compatibleAnswer);
  }

  async glyph(name) {
    try {
      return (await this.fontController.getGlyph(name))?.glyph || null;
    } catch (error) {
      return null;
    }
  }

  // --- render ------------------------------------------------------------------

  async render() {
    const name = this.selectedGlyphName;
    const content = name ? await this.glyphView(name) : await this.fontView();
    this.subjectElement.textContent = name ? `· ${name}` : "· font";
    this.problemElement.textContent = this.problem;
    const line = glyphsappCompatibleLine(this.compatible());
    this.body.replaceChildren(line ? el("div", { class: "note compatible-line" }, [line]) : "", ...content);
    this.placeProblem();
  }

  refusalBadge(refusal) {
    return refusal ? el("span", { class: "badge", title: refusal.title }, [refusal.label]) : null;
  }

  async glyphView(name) {
    const axes = designAxes(this.axes());
    const glyph = await this.glyph(name);
    const rules = await this.rules();
    const customData = this.fontController.customData || {};
    const skip = customData[SKIP_EXPORT] || [];
    const parent = parentOf(name);
    const isReplacement = parent !== null && (glyph?.customData?.[BRACKET] || bracketsOf(parent, rules, [], axes).some((b) => b.name === name));
    const parts = [];

    // Export (a font setting, D12); a bracket glyph follows its parent.
    const settingsRefusal_ = settingsRefusal(this.capabilities);
    const exportBox = el("input", {
      type: "checkbox",
      class: "export",
      checked: !skip.includes(isReplacement ? parent : name),
      disabled: !!settingsRefusal_ || isReplacement,
      onchange: (event) => this.setExported(name, event.target.checked),
    });
    parts.push(
      el("section", {}, [
        el("label", { class: "row" }, [
          exportBox,
          "Export",
          isReplacement ? el("span", { class: "note" }, [`follows ${parent}`]) : null,
          this.refusalBadge(settingsRefusal_),
        ]),
      ])
    );

    // Color, on all the sources at once.
    if (glyph) parts.push(this.colorSection(name, glyph));

    // Metrics keys of the glyph and of its current source.
    if (glyph) parts.push(this.metricsSection(name, glyph));

    // The glyph's properties of GlyphsApp (g3-s4, c): the designer's (edit).
    if (glyph && !isReplacement) parts.push(this.glyphPropertiesSection(name, glyph));

    // The anchors selected in the layer edited (g3-s4, f).
    if (glyph) {
      const anchors = this.anchorsSection(name, glyph);
      if (anchors) parts.push(anchors);
    }

    // The components of the layer edited (g3-s4, e): a bracket glyph too
    // (a bracket made of a component of another glyph).
    if (glyph) {
      const components = this.componentsSection(name, glyph);
      if (components) parts.push(components);
    }

    // Brackets of a parent, and a new one (G3): the designer's (edit), in a
    // GlyphsApp-compatible project; without the option (lot g3-s5), the
    // brackets that came from a .glyphs, their range only (G2).
    const bracketRefusal = glyphRefusal(this.capabilities);
    const compatible = this.compatible() !== false;
    if (!isReplacement) {
      const mapped = new Set(this.axes().filter((a) => a?.mapping?.length).map((a) => a.name));
      const hand = handPairsOf(name, rules, axes, mapped);
      const handTargets = new Set(hand.map((h) => h.target));
      const brackets = (await this.bracketsWithBoxes(name, rules, axes)).filter((b) => !handTargets.has(b.name));
      const rows = [];
      for (const bracket of brackets) {
        const box = bracket.box;
        const label = box ? `${name} ${bracketLabel(box, axes)}` : bracket.name;
        const range = box ? bracketRange(box, axes) : "";
        rows.push(
          el("div", { class: "bracket-row" }, [
            el("button", { class: "bracket", "data-glyph": bracket.name, onclick: () => this.openGlyph(bracket.name) }, [
              el("span", { class: "label" }, [range ? `${label} · ${range}` : label]),
              el("span", { class: "technical" }, [bracket.name]),
            ]),
            compatible
              ? el(
                  "button",
                  {
                    class: "delete-bracket",
                    "data-glyph": bracket.name,
                    title: `Delete ${bracket.name}, its sources and its rule`,
                    disabled: !!bracketRefusal,
                    onclick: () => this.deleteBracket(name, bracket.name),
                  },
                  ["Delete"]
                )
              : null,
          ])
        );
      }
      for (const h of hand) {
        const range = h.box ? bracketRange(h.box, axes) : "";
        rows.push(
          el("div", { class: "hand-rule-row", "data-rule": String(h.index) }, [
            el("span", { class: "label" }, [`${name} → ${h.target}${range ? ` · ${range}` : ""}`]),
            el("span", { class: "note" }, [
              (compatible
                ? `Rule ${h.name ? `“${h.name}”` : "without name"}, made by hand: not written into the .glyphs.`
                : `Rule ${h.name ? `“${h.name}”` : "without name"}: not written into the .glyphs as bracket layers.`) +
                (h.openEnd ? " Fontra's editor reads its empty end wrong: there it stops before the end of the axis." : ""),
            ]),
            compatible
              ? el(
                  "button",
                  {
                    class: "make-bracket",
                    "data-glyph": h.target,
                    title: `Make ${name} → ${h.target} a bracket of ${name}: ${h.target} stays as it is, the bracket holds a component of it`,
                    disabled: !!bracketRefusal,
                    onclick: () => this.makeItABracket(h.index, name, h.target),
                  },
                  ["Make it a bracket"]
                )
              : null,
          ])
        );
      }
      const canHave = compatible && glyph && !name.includes(BRACKET_INFIX) && axes.length;
      if (rows.length || canHave) {
        parts.push(
          el("section", { class: "brackets" }, [
            el("h4", {}, ["Brackets"]),
            ...rows,
            canHave ? this.newBracketBlock(name, axes, bracketRefusal) : null,
          ])
        );
      }
    } else {
      parts.push(this.bracketBanner(name, parent, glyph, rules, axes, skip.includes(parent), compatible));
    }
    return parts;
  }

  // What GlyphsApp deduces of ``name`` (lot g3-s5, point 4): from the
  // cache, else asked of the server once (the panel is drawn again then).
  deducedOf(name) {
    const unicodes = unicodesParameter(this.fontController?.glyphMap?.[name]);
    const key = `${name}|${unicodes}`;
    if (this.deducedCache.has(key)) return this.deducedCache.get(key);
    if (this.deducedCache.size > 2000) this.deducedCache.clear();
    this.deducedCache.set(key, null);
    (async () => {
      let found = {};
      try {
        const url = this.apiURL("glyph-deduced");
        url.searchParams.set("name", name);
        url.searchParams.set("unicodes", unicodes);
        const response = await fetch(url);
        found = response.ok ? (await response.json()).deduced || {} : {};
      } catch (error) {
        found = {};
      }
      this.deducedCache.set(key, found);
      this.scheduleRender();
    })();
    return null;
  }

  glyphPropertiesSection(name, glyph) {
    const refusal = glyphRefusal(this.capabilities);
    const locked = isLocked(glyph);
    const properties = glyph.customData?.[GLYPH_PROPERTIES] || {};
    const off = !!refusal || locked;
    const deduced = this.deducedOf(name) || {};
    const fields = GLYPH_PROPERTY_FIELDS.map((field) => {
      const value = glyphPropertyText(properties, field.key);
      const grey = deducedText(deduced, field.key);
      const common = {
        class: `glyph-property property-${field.key}${!value && grey ? " deduced" : ""}`,
        "data-key": field.key,
        disabled: off,
        "aria-label": field.label,
        onchange: (event) => this.setGlyphProperty(name, field.key, event.target.value, deduced),
      };
      let input;
      if (field.kind === "choice") {
        const known = field.choices.some(([v]) => v === value);
        // The empty choice says, in grey, what GlyphsApp deduces.
        const greyLabel = grey ? field.choices.find(([v]) => v === grey)?.[1] || grey : "";
        input = el("select", common, [
          ...field.choices.map(([v, label]) =>
            el("option", { value: v, selected: v === value, ...(v === "" && greyLabel ? { class: "deduced" } : {}) }, [
              v === "" && greyLabel ? greyLabel : label,
            ])
          ),
          known ? null : el("option", { value, selected: true }, [value]),
        ]);
      } else if (field.kind === "long") {
        input = el("textarea", { ...common, spellcheck: "true" }, [value]);
        input.value = value;
      } else {
        const list = field.suggestions ? `hive-glyphs-${field.key}` : null;
        input = el("input", { ...common, type: "text", value, spellcheck: "false", placeholder: field.kind === "tags" ? "tag, tag" : grey, ...(list ? { list } : {}) });
      }
      const datalist = field.suggestions
        ? el("datalist", { id: `hive-glyphs-${field.key}` }, field.suggestions.map((v) => el("option", { value: v })))
        : null;
      return el("label", { class: "glyph-field" }, [el("span", {}, [field.label]), input, datalist]);
    });
    return el("section", { class: "glyph-properties" }, [
      el("h4", {}, ["Glyph properties"]),
      el("div", { class: "glyph-fields" }, fields),
      locked
        ? el("div", { class: "note locked" }, [`${name} is locked (Fontra's lock): written locked = 1 in the .glyphs. Unlock it to change its properties.`])
        : el("div", { class: "note" }, [
            "In grey: what GlyphsApp makes of the name and the Unicode. Nothing is written until you type another value.",
          ]),
      this.refusalBadge(refusal),
    ]);
  }

  // One property of the glyph: one change, one undo (edit).
  async setGlyphProperty(name, key, text, deduced = null) {
    const now = await this.glyph(name);
    if (isLocked(now)) return this.showProblem(`Not changed: ${name} is locked.`);
    const next = glyphPropertiesWithDeduced(now?.customData?.[GLYPH_PROPERTIES], key, text, deduced);
    if (next === undefined) return;
    await this.editGlyph(name, (glyph) => {
      glyph.customData ??= {};
      glyph.customData[GLYPH_PROPERTIES] = next;
      return `glyph ${key}`;
    });
    this.scheduleRender();
  }

  // The components of the layer edited: automatic alignment and anchor.
  componentsSection(name, glyph) {
    const layerName = this.editLayerName;
    const layer = layerName ? glyph.layers?.[layerName] : null;
    const components = layer?.glyph?.components || [];
    if (!components.length) return null;
    const refusal = glyphRefusal(this.capabilities);
    const off = !!refusal || isLocked(glyph);
    const rows = components.map((component, index) =>
      el("div", { class: "component-row", "data-index": String(index) }, [
        el("span", { class: "component-name" }, [component.name]),
        el("label", { class: "row" }, [
          el("input", {
            type: "checkbox",
            class: "component-alignment",
            checked: isAutomaticallyAligned(component.customData),
            disabled: off,
            onchange: (event) => this.setComponentAlignment(name, layerName, index, event.target.checked),
          }),
          "Automatic alignment",
          component.customData?.[COMPONENT_ALIGNMENT] === 1 ? el("span", { class: "note" }, ["forced"]) : null,
        ]),
        el("label", { class: "row" }, [
          "Anchor",
          el("input", {
            type: "text",
            class: "component-anchor",
            value: component.customData?.[COMPONENT_ANCHOR] ?? "",
            placeholder: "top_1",
            spellcheck: "false",
            disabled: off,
            "aria-label": `Anchor of ${component.name}`,
            onchange: (event) => this.setComponentAnchor(name, layerName, index, event.target.value),
          }),
        ]),
      ])
    );
    return el("section", { class: "components" }, [
      el("h4", {}, ["Components"]),
      ...rows,
      el("div", { class: "note" }, [
        `This layer (${this.sourceLabelOf(glyph, layerName)}) only. GlyphsApp's settings: Fontra places the components where they are.`,
      ]),
      isLocked(glyph) ? el("div", { class: "note locked" }, [`${name} is locked.`]) : null,
      this.refusalBadge(refusal),
    ]);
  }

  get selection() {
    return this.editor.sceneController?.sceneSettings?.selection || this.editor.sceneController?.selection || new Set();
  }

  // The orientation of each anchor selected in the layer edited.
  anchorsSection(name, glyph) {
    const layerName = this.editLayerName;
    const anchors = layerName ? glyph.layers?.[layerName]?.glyph?.anchors || [] : [];
    const indices = selectedAnchorIndices(this.selection).filter((i) => i < anchors.length);
    if (!indices.length) return null;
    const refusal = glyphRefusal(this.capabilities);
    const off = !!refusal || isLocked(glyph);
    const rows = indices.map((index) => {
      const anchor = anchors[index];
      return el("div", { class: "anchor-row row", "data-index": String(index) }, [
        el("span", { class: "anchor-name" }, [anchor.name || "(no name)"]),
        el(
          "select",
          {
            class: "anchor-orientation",
            disabled: off,
            "aria-label": `Orientation of ${anchor.name}`,
            onchange: (event) => this.setAnchorOrientation(name, layerName, index, event.target.value),
          },
          ORIENTATION_CHOICES.map(([value, label]) => el("option", { value, selected: value === orientationOf(anchor) }, [label]))
        ),
      ]);
    });
    return el("section", { class: "anchors" }, [
      el("h4", {}, ["Anchor orientation"]),
      ...rows,
      el("div", { class: "note" }, [
        `This layer (${this.sourceLabelOf(glyph, layerName)}) only. Written in the .glyphs: where GlyphsApp keeps the anchor when the width changes. Fontra draws it where it is.`,
      ]),
      isLocked(glyph) ? el("div", { class: "note locked" }, [`${name} is locked.`]) : null,
      this.refusalBadge(refusal),
    ]);
  }

  async setAnchorOrientation(name, layerName, index, value) {
    const now = await this.glyph(name);
    if (isLocked(now)) return this.showProblem(`Not changed: ${name} is locked.`);
    const anchor = now?.layers?.[layerName]?.glyph?.anchors?.[index];
    if (!anchor) return;
    const next = anchorOrientationWith(anchor.customData, value);
    if (next === undefined) return;
    await this.editGlyph(name, (glyph) => {
      const target = glyph.layers?.[layerName]?.glyph?.anchors?.[index];
      if (target) target.customData = next;
      return `anchor orientation ${value}`;
    });
    this.scheduleRender();
  }

  sourceLabelOf(glyph, layerName) {
    const source = (glyph.sources || []).find((s) => s.layerName === layerName);
    return source ? this.sourceLabel(source, layerName) : layerName;
  }

  async editComponent(name, layerName, index, make, label) {
    const now = await this.glyph(name);
    if (isLocked(now)) return this.showProblem(`Not changed: ${name} is locked.`);
    const component = now?.layers?.[layerName]?.glyph?.components?.[index];
    if (!component) return;
    const next = make(component.customData);
    if (next === undefined) return;
    await this.editGlyph(name, (glyph) => {
      const target = glyph.layers?.[layerName]?.glyph?.components?.[index];
      if (!target) return label;
      target.customData = next;
      return label;
    });
    this.scheduleRender();
  }

  setComponentAlignment(name, layerName, index, automatic) {
    return this.editComponent(name, layerName, index, (data) => componentAlignmentWith(data, automatic), automatic ? "automatic alignment" : "no automatic alignment");
  }

  setComponentAnchor(name, layerName, index, text) {
    return this.editComponent(name, layerName, index, (data) => componentAnchorWith(data, text), "component anchor");
  }

  colorSection(name, glyph) {
    const definitions = this.fontController.customData?.[STATUS_DEFINITIONS] || [];
    const common = commonStatus(glyph.sources);
    const refusal = glyphRefusal(this.capabilities);
    const settingsRefused = settingsRefusal(this.capabilities);
    const current = definitions.find((d) => d.value === common);
    const select = el(
      "select",
      { class: "color", "aria-label": "Color of all the sources", disabled: !!refusal, onchange: (event) => this.pickColor(name, event.target.value) },
      [
        el("option", { value: "", selected: true, disabled: true }, [
          common === null ? "Several colors" : current ? current.label : "No color",
        ]),
        ...definitions.map((d) => el("option", { value: `status:${d.value}` }, [d.label ?? String(d.value)])),
        el("option", { value: "none" }, ["No color"]),
        el(
          "optgroup",
          { label: "Other Glyphs color…" },
          GLYPHS_COLORS.map(([label, color], index) =>
            definitions.some((d) => sameRGBA(d.color, color))
              ? null
              : el("option", { value: `glyphs:${index}`, disabled: !!settingsRefused, title: settingsRefused?.title }, [label])
          ).filter(Boolean)
        ),
      ]
    );
    const misplaced = misplacedStatuses(definitions);
    return el("section", {}, [
      el("div", { class: "row" }, [
        el("span", { class: "swatch", style: `background: ${current ? cssColor(current.color) : "transparent"}` }),
        "Color",
        select,
        this.refusalBadge(refusal),
      ]),
      el("div", { class: "note" }, ["On all the sources of the glyph. One source at a time: Fontra's Sources panel."]),
      misplaced.length
        ? el("div", { class: "note misplaced" }, [
            `The overview's grid shows other colors than this panel for ${misplaced.join(", ")}: these statuses are not at their place in Font info's list.`,
          ])
        : null,
    ]);
  }

  bracketBanner(name, parent, glyph, rules, axes, parentSkipped, compatible = true) {
    const ruled = bracketsOf(parent, rules, [], axes).find((b) => b.name === name);
    const box = ruled?.box || infoBox(glyph?.customData?.[BRACKET], axes) || {};
    const narrowed = axes.filter((a) => box[a.name]);
    const used =
      narrowed.length === 1
        ? `used from ${formatNumber(box[narrowed[0].name][0])} to ${formatNumber(box[narrowed[0].name][1])}`
        : narrowed.length
        ? `used where ${bracketRange(box, axes)}`
        : "used everywhere";
    // Without the option (lot g3-s5), the range is the rule's, a font
    // setting, as in G2; with it, the bracket's info (edit).
    const refusal = compatible ? glyphRefusal(this.capabilities) : settingsRefusal(this.capabilities);
    const banner = el("section", { class: "banner" }, [
      el("div", {}, [`Bracket of ${parent}, ${used}`]),
      el("div", { class: "row" }, [
        el("button", { class: "back", onclick: () => this.openGlyph(parent) }, [`← ${parent}`]),
        el("span", { class: "note" }, [`${parent} ${bracketLabel(box, axes)}`]),
        compatible
          ? el(
              "button",
              {
                class: "delete-bracket",
                "data-glyph": name,
                title: `Delete ${name}, its sources and its rule`,
                disabled: !!refusal,
                onclick: () => this.deleteBracket(parent, name),
              },
              ["Delete this bracket"]
            )
          : null,
      ]),
    ]);
    if (parentSkipped) {
      banner.append(el("div", { class: "note" }, [`${parent} is not exported: its bracket has no rule (its range is kept for the export).`]));
    }
    const inputs = {};
    const grid = el("div", { class: "range" });
    for (const axis of axes) {
      const [lo, hi] = box[axis.name] || [axis.min, axis.max];
      inputs[axis.name] = [
        el("input", { type: "number", "data-axis": axis.name, "data-end": "min", value: formatNumber(lo), min: axis.min, max: axis.max, disabled: !!refusal }),
        el("input", { type: "number", "data-axis": axis.name, "data-end": "max", value: formatNumber(hi), min: axis.min, max: axis.max, disabled: !!refusal }),
      ];
      grid.append(el("span", {}, [axis.name]), ...inputs[axis.name]);
    }
    banner.append(
      grid,
      el("div", { class: "row" }, [
        el(
          "button",
          {
            class: "apply-range",
            disabled: !!refusal,
            onclick: async () => {
              const values = Object.fromEntries(axes.map((a) => [a.name, inputs[a.name].map((input) => input.value)]));
              const { box: newBox, problem } = rangeFrom(values, axes);
              if (problem) {
                this.showProblem(problem);
                return;
              }
              const others = (await this.bracketsWithBoxes(parent, await this.rules(), axes)).filter((b) => b.name !== name);
              const overlap = rangeProblem(parent, newBox, others, axes);
              if (overlap) {
                this.showProblem(overlap);
                return;
              }
              this.setRange(parent, name, newBox, axes, compatible);
            },
          },
          ["Change the range"]
        ),
        this.refusalBadge(refusal),
      ])
    );
    return banner;
  }

  async fontView() {
    if (!this.fileLoaded) {
      await this.loadFile();
      this.fileLoaded = true;
    }
    const customData = this.fontController.customData || {};
    const refusal = settingsRefusal(this.capabilities);
    const parts = fileNotes(this.fileAnswer).map((text) => el("div", { class: "note file-note" }, [text]));
    const fromTemplate = this.fileAnswer?.template === true;

    // Instances.
    const kept = customData[INSTANCES];
    const instances = Array.isArray(kept) ? kept : null;
    const section = el("section", { class: "instances" }, [el("h4", {}, ["Instances"]), this.refusalBadge(refusal)]);
    if (instances === null && fromTemplate) {
      section.append(
        el("div", { class: "note" }, [
          "As in the Glyphs file this font was imported from (before Hive kept its instances). Import that file again into a new branch to change them here.",
        ])
      );
    } else {
      const shown = instances ?? instancesOfMasters(this.fontController.sources, this.axes());
      if (instances === null) {
        section.append(el("div", { class: "note" }, ["One instance per master. A change keeps them all."]));
      }
      shown.forEach((instance, index) => section.append(this.instanceBlock(shown, instance, index, refusal)));
      section.append(
        el(
          "button",
          {
            class: "add-instance",
            disabled: !!refusal,
            onclick: () => {
              const axes = designAxes(this.axes());
              this.setInstances([...shown, { name: newInstanceName(shown.map((i) => i.name)), axesValues: axes.map((a) => a.default) }]);
            },
          },
          ["Add an instance"]
        )
      );
    }
    parts.push(section);

    // Custom parameters without a field in Fontra: the font's, or a
    // master's (in the customData of its source, G3).
    const keysKept = Array.isArray(customData[CUSTOM_PARAMETERS]) || Array.isArray(customData[INSTANCES]) || Array.isArray(customData[PROPERTIES]);
    const masters = Object.entries(this.fontController.sources || {}).filter(([, source]) => !source?.isSparse);
    if (this.parameterScope !== "font" && !masters.some(([id]) => id === this.parameterScope)) this.parameterScope = "font";
    const scope = this.parameterScope;
    const parameters = scope === "font" ? customData[CUSTOM_PARAMETERS] : this.fontController.sources[scope]?.customData?.[CUSTOM_PARAMETERS];
    const paramSection = el("section", { class: "parameters" }, [
      el("div", { class: "row" }, [
        el("h4", {}, ["Custom parameters"]),
        el(
          "select",
          { class: "parameter-scope", "aria-label": "Of the font or of a master", onchange: (e) => { this.parameterScope = e.target.value; this.scheduleRender(); } },
          [
            el("option", { value: "font", selected: scope === "font" }, ["Font"]),
            ...masters.map(([id, source]) => el("option", { value: id, selected: scope === id }, [`Master ${source?.name ?? id}`])),
          ]
        ),
      ]),
    ]);
    if (!keysKept && fromTemplate) {
      paramSection.append(
        el("div", { class: "note" }, ["As in the Glyphs file this font was imported from. Import that file again into a new branch to change them here."])
      );
    } else {
      const list = Array.isArray(parameters) ? parameters : [];
      paramSection.append(
        el("div", { class: "note" }, [
          scope === "font"
            ? "Those Fontra has no field for; the others are in Font info. Values as Glyphs writes them."
            : "This master's, those Fontra has no field for; the others are in Font info's Sources. Values as Glyphs writes them.",
        ])
      );
      const save = scope === "font" ? (next) => this.setParameters(next) : (next) => this.setMasterParameters(scope, next);
      list.forEach((parameter, index) => paramSection.append(this.parameterBlock(list, parameter, index, refusal, save)));
      paramSection.append(this.parameterBlock(list, null, -1, refusal, save));
    }
    parts.push(paramSection);

    // Properties without a field in Fontra (G3).
    const properties = customData[PROPERTIES];
    const propSection = el("section", { class: "properties" }, [el("h4", {}, ["Properties"])]);
    if (!keysKept && fromTemplate) {
      propSection.append(
        el("div", { class: "note" }, ["As in the Glyphs file this font was imported from. Import that file again into a new branch to change them here."])
      );
    } else {
      const list = Array.isArray(properties) ? properties : [];
      propSection.append(
        el("div", { class: "note" }, [
          "Those Fontra has no field for, and the other languages of Font info's. As GlyphsApp writes them.",
        ])
      );
      const info = (await this.fontInfo()) || {};
      list.forEach((entry, index) => propSection.append(this.propertyBlock(list, entry, index, refusal, info)));
      propSection.append(this.newPropertyBlock(list, refusal, info));
    }
    parts.push(propSection);
    parts.push(this.fontMetricsSection());
    return parts;
  }

  instanceBlock(list, instance, index, refusal) {
    const axes = designAxes(this.axes());
    const change = (field, value) => {
      const next = list.map((i) => JSON.parse(JSON.stringify(i)));
      next[index] = instanceWith(instance, field, value);
      this.setInstances(next);
    };
    const disabled = !!refusal;
    const values = Array.isArray(instance.axesValues) ? instance.axesValues : [];
    return el("div", { class: "instance", "data-index": String(index) }, [
      el("input", { type: "text", class: "name", "aria-label": "Name", value: instance.name ?? "", disabled, onchange: (e) => change("name", e.target.value.trim() || instance.name) }),
      el(
        "div",
        { class: "range" },
        axes.flatMap((axis, i) => [
          el("span", {}, [axis.name]),
          el("input", {
            type: "number", class: "axis", "data-axis": axis.name, value: formatNumber(values[i] ?? axis.default), disabled,
            onchange: (e) => {
              const v = num(e.target.value);
              if (v === null) return;
              const next = axes.map((a, j) => (j === i ? v : num(values[j]) ?? a.default));
              change("axesValues", next);
            },
          }),
          el("span", {}),
        ])
      ),
      el("div", { class: "row" }, [
        "Weight class",
        el("input", { type: "number", class: "weightClass", value: instance.weightClass ?? "", disabled, onchange: (e) => change("weightClass", num(e.target.value)) }),
        "Width class",
        el("input", { type: "number", class: "widthClass", value: instance.widthClass ?? "", disabled, onchange: (e) => change("widthClass", num(e.target.value)) }),
      ]),
      el("div", { class: "row" }, [
        "Style linking",
        el("input", { type: "text", class: "linkStyle", value: instance.linkStyle ?? "", placeholder: "e.g. Regular", disabled, style: "width: 8em", onchange: (e) => change("linkStyle", e.target.value.trim()) }),
        el("label", {}, [el("input", { type: "checkbox", class: "isBold", checked: !!num(instance.isBold), disabled, onchange: (e) => change("isBold", e.target.checked) }), "Bold"]),
        el("label", {}, [el("input", { type: "checkbox", class: "isItalic", checked: !!num(instance.isItalic), disabled, onchange: (e) => change("isItalic", e.target.checked) }), "Italic"]),
      ]),
      el("div", { class: "row" }, [
        el("label", {}, [el("input", { type: "checkbox", class: "exports", checked: num(instance.exports) !== 0, disabled, onchange: (e) => change("exports", e.target.checked) }), "Export"]),
        el("button", {
          class: "duplicate", disabled,
          onclick: () => {
            const copy = JSON.parse(JSON.stringify(instance));
            copy.name = duplicateName(instance.name ?? "Instance", list.map((i) => i.name));
            const next = [...list.map((i) => JSON.parse(JSON.stringify(i)))];
            next.splice(index + 1, 0, copy);
            this.setInstances(next);
          },
        }, ["Duplicate"]),
        el("button", {
          class: "delete", disabled,
          onclick: () => this.setInstances(list.filter((_, j) => j !== index).map((i) => JSON.parse(JSON.stringify(i)))),
        }, ["Delete"]),
      ]),
    ]);
  }

  async fontInfo() {
    try {
      return await this.fontController.getFontInfo?.();
    } catch (error) {
      return null;
    }
  }

  // A property: its value, or its value in each language.
  propertyBlock(list, entry, index, refusal, info) {
    const disabled = !!refusal;
    const key = entry?.key ?? "";
    const field = INFO_PROPERTIES[key];
    const error = el("div", { class: "error" });
    const write = (make) => {
      try {
        this.setProperties(make());
        error.textContent = "";
      } catch (e) {
        error.textContent = `Not written: ${e.message}.`;
      }
    };
    const block = el("div", { class: "property", "data-key": key, "data-index": String(index) }, [
      el("div", { class: "row" }, [
        el("strong", {}, [key]),
        el("button", { class: "delete", disabled, onclick: () => write(() => propertiesWithout(list, key)) }, ["Delete"]),
      ]),
    ]);
    if (!LOCALIZED_PROPERTIES.includes(key)) {
      block.append(
        el("input", {
          type: "text", class: "value", "aria-label": "Value", value: entry?.value ?? "", disabled,
          onchange: (e) => write(() => propertiesWith(list, key, null, e.target.value, null)),
        })
      );
    } else {
      const main = mainLanguage(entry);
      const values = Array.isArray(entry?.values) ? entry.values : entry?.value !== undefined ? [{ language: "dflt", value: entry.value }] : [];
      for (const item of values) {
        const fontInfos = field && item?.language === main;
        block.append(
          el("div", { class: "row language", "data-language": item?.language ?? "" }, [
            el("span", { class: "code" }, [item?.language ?? ""]),
            el("input", {
              type: "text", class: "value", "aria-label": `Value in ${item?.language}`, value: item?.value ?? "",
              disabled: disabled || fontInfos, title: fontInfos ? `Font info's ${field}` : undefined,
              onchange: (e) => write(() => propertiesWith(list, key, item.language, e.target.value, info[field])),
            }),
            fontInfos
              ? el("span", { class: "note" }, ["Font info"])
              : el("button", { class: "delete-language", disabled, onclick: () => write(() => propertiesWithout(list, key, item.language)) }, ["×"]),
          ])
        );
      }
      const language = el("input", { type: "text", class: "new-language", "aria-label": "Language", placeholder: "Language (e.g. FRA)", disabled, style: "width: 8em" });
      const value = el("input", { type: "text", class: "new-value", "aria-label": "Value", placeholder: "Value", disabled });
      block.append(
        el("div", { class: "row" }, [
          language,
          value,
          el("button", { class: "add-language", disabled, onclick: () => write(() => propertiesWith(list, key, language.value, value.value, info[field])) }, ["Add"]),
        ])
      );
    }
    block.append(error);
    return block;
  }

  newPropertyBlock(list, refusal, info) {
    const disabled = !!refusal;
    const key = el("input", { type: "text", class: "key", "aria-label": "Key", placeholder: "New property (e.g. familyNames)", disabled });
    const language = el("input", { type: "text", class: "language", "aria-label": "Language", placeholder: "dflt", disabled, style: "width: 5em" });
    const value = el("input", { type: "text", class: "value", "aria-label": "Value", placeholder: "Value", disabled });
    const error = el("div", { class: "error" });
    const add = () => {
      try {
        const k = key.value.trim();
        this.setProperties(propertiesWith(list, k, language.value, value.value, info[INFO_PROPERTIES[k]]));
        error.textContent = "";
      } catch (e) {
        error.textContent = `Not written: ${e.message}.`;
      }
    };
    return el("div", { class: "property", "data-index": "-1" }, [
      key,
      el("div", { class: "row" }, [language, value, el("button", { class: "add-property", disabled, onclick: add }, ["Add"])]),
      el("div", { class: "note" }, ["A localized property (familyNames, designers…) is written in its language."]),
      error,
    ]);
  }

  parameterBlock(list, parameter, index, refusal, store = null) {
    const setParameters = store || ((next) => this.setParameters(next));
    const isNew = parameter === null;
    // Font info's Rule processing, kept as the .glyphs has it (G3R2-3).
    const fixed = !isNew && parameter?.name === FEATURE_FOR_VARIATIONS;
    const disabled = !!refusal || fixed;
    const name = el("input", { type: "text", class: "name", "aria-label": "Parameter", placeholder: isNew ? "New parameter" : "", value: parameter?.name ?? "", disabled });
    const value = el("textarea", { class: "value", "aria-label": "Value", rows: 1, disabled }, [isNew ? "" : formatGlyphsValue(parameter.value)]);
    const off = el("input", { type: "checkbox", class: "disabled-parameter", checked: !!num(parameter?.disabled), disabled });
    const error = el("div", { class: "error" });
    const save = () => {
      if (isNew && !name.value.trim()) return;
      let parsed;
      try {
        parsed = parseGlyphsValue(value.value);
      } catch (e) {
        error.textContent = `Not written: ${e.message}.`;
        return;
      }
      try {
        setParameters(parametersWith(list, index, { name: name.value, value: parsed, disabled: off.checked }));
        error.textContent = "";
      } catch (e) {
        error.textContent = `Not written: ${e.message}.`;
      }
    };
    const block = el("div", { class: "parameter", "data-index": String(index) }, [
      name,
      value,
      el("div", { class: "row" }, [
        el("label", {}, [off, "Off"]),
        isNew
          ? el("button", { class: "add-parameter", disabled, onclick: save }, ["Add"])
          : el("button", { class: "delete", disabled, onclick: () => setParameters(parametersWith(list, index, null)) }, ["Delete"]),
      ]),
      fixed
        ? el("div", { class: "note" }, ["Font info's Rule processing (Rules): kept as the .glyphs has it, for the brackets."])
        : null,
      error,
    ].filter(Boolean));
    if (!isNew) {
      name.addEventListener("change", save);
      value.addEventListener("change", save);
      off.addEventListener("change", save);
    }
    return block;
  }

  // --- metrics keys -------------------------------------------------------------

  metricsURL(glyphs) {
    const url = this.apiURL("metrics");
    if (glyphs) url.searchParams.set("glyphs", JSON.stringify(glyphs));
    return url;
  }

  // What the server says of these glyphs (all the keyed ones without a list).
  async fetchMetrics(glyphs) {
    const response = await fetch(this.metricsURL(glyphs));
    if (!response.ok) throw new Error((await response.text()) || response.statusText);
    return await response.json();
  }

  // The selected glyph's keys, looked at again once the edits have stopped
  // (the server reads the font as committed, and commits nothing for it:
  // audit G2-4; an edit shows once the backend has committed it).
  scheduleMetrics() {
    if (!this.visible || !this.selectedGlyphName) {
      this.metricsAwaited = 0; // no glyph, no Update buttons
      return;
    }
    clearTimeout(this.metricsTimer);
    if (!this.metricsResolve) this.metricsPending = new Promise((resolve) => (this.metricsResolve = resolve));
    this.metricsTimer = setTimeout(async () => {
      const resolve = this.metricsResolve;
      this.metricsResolve = null;
      const name = this.selectedGlyphName;
      const asked = ++this.metricsAsked;
      let answer = null;
      try {
        if (name) answer = await this.fetchMetrics([name]);
      } catch (error) {
        answer = null; // the panel shows the keys, not whether they follow
      }
      // An answer asked before the one shown comes too late: not shown.
      if (asked >= this.metricsShown) {
        this.metricsShown = asked;
        this.metricsAnswer = { glyph: name, answer };
      }
      if (this.metricsAwaited && asked >= this.metricsAwaited) this.metricsAwaited = 0;
      this.scheduleRender();
      resolve();
    }, this.metricsDelay);
  }

  get editLayerName() {
    return this.editor.sceneController?.sceneSettings?.editLayerName ?? null;
  }

  metricsSection(name, glyph) {
    const refusal = glyphRefusal(this.capabilities);
    const layerName = this.editLayerName;
    const source = layerName ? (glyph.sources || []).find((s) => s.layerName === layerName) : null;
    const glyphKeys = keysOf(glyph.customData);
    const sourceKeys = source ? keysOf(source.customData) : {};
    const answer = this.metricsAnswer?.glyph === name ? this.metricsAnswer.answer : null;
    const layers = driftOf(answer, name);
    const here = layers.find((l) => l.layer === layerName);

    const fields = (scope, keys) =>
      el(
        "div",
        { class: "fields" },
        METRICS_SIDES.map((side) => {
          const effective = effectiveKey(glyphKeys, sourceKeys, side);
          const out = !!here?.sides?.[side] && effective?.from === scope;
          return el("label", { class: "key" }, [
            METRICS_LABELS[side],
            el("input", {
              type: "text",
              class: `key-${scope}-${side}${out ? " out-of-sync" : ""}`,
              value: keys[side] ?? "",
              placeholder: "=H",
              disabled: !!refusal,
              spellcheck: "false",
              "aria-label": `${METRICS_LABELS[side]} key of the ${scope}`,
              onchange: (event) => this.setKey(name, scope, side, event.target.value, layerName),
            }),
          ]);
        })
      );

    const parts = [
      el("h4", {}, ["Metrics keys"]),
      el("div", { class: "keys glyph-keys" }, [el("span", { class: "scope" }, ["Glyph"]), fields("glyph", glyphKeys)]),
      source
        ? el("div", { class: "keys source-keys" }, [
            el("span", { class: "scope" }, [`Source ${this.sourceLabel(source, layerName)}`]),
            fields("source", sourceKeys),
          ])
        : el("div", { class: "note" }, ["Between sources: choose a source to give it a key of its own (it goes before the glyph's)."]),
      this.refusalBadge(refusal),
    ];

    for (const layer of layers) {
      for (const [side, entry] of Object.entries(layer.sides || {})) {
        parts.push(
          el("div", { class: `drift drift-${side}`, "data-layer": layer.layer }, [
            el("span", {}, [`${layer.source || layer.layer}: ${driftLine(side, entry)}`]),
            el(
              "button",
              { class: "update-side", disabled: !!refusal || this.metricsWaiting, onclick: () => this.updateSide(name, layer.layer, side, entry) },
              ["Update"]
            ),
          ])
        );
      }
    }
    for (const problem of problemsOf(answer, name)) {
      parts.push(
        el("div", { class: "error key-problem" }, [problemLine(problem)])
      );
    }
    if (answer && !layers.length && !problemsOf(answer, name).length && answer.checked) {
      parts.push(el("div", { class: "note in-sync" }, ["Follows its keys."]));
    }
    parts.push(
      el("div", { class: "row" }, [
        el(
          "button",
          { class: "update-glyph", disabled: !!refusal || !layers.length || this.metricsWaiting, onclick: () => this.updateGlyph(name, layers) },
          ["Update metrics: this glyph"]
        ),
        el("button", { class: "update-text", disabled: !!refusal || this.metricsWaiting, onclick: () => this.updateText() }, ["The glyphs of the text"]),
      ]),
      ...this.fontMetricsBlock(refusal)
    );
    if (this.metricsNote) parts.push(el("div", { class: "note metrics-note" }, [this.metricsNote]));
    return el("section", { class: "metrics" }, parts);
  }

  // The whole font: a preview first, then one commit.
  // The name of a source in clear: the font source's, not the identifier
  // that a glyph source may carry as its own name.
  sourceLabel(source, layerName) {
    const fontSource = source.locationBase ? this.fontController.sources?.[source.locationBase] : null;
    return fontSource?.name || source.name || layerName;
  }

  fontMetricsBlock(refusal) {
    const nodes = [];
    if (!this.preview) {
      // What the whole font just said stays as an information line, with
      // the button shown again under it; the next glyph or selection clears it.
      if (this.fontResult) nodes.push(el("div", { class: "note metrics-note font-result" }, [this.fontResult]));
      nodes.push(
        el("div", { class: "row" }, [
          el("button", { class: "font-preview", disabled: !!refusal, onclick: () => this.previewFont() }, ["Update metrics: the whole font…"]),
        ])
      );
    } else if (this.preview.loading) {
      nodes.push(el("div", { class: "note" }, ["Looking at the keys of the whole font…"]));
    } else {
      const answer = this.preview.answer;
      const count = answer.outOfSyncCount || 0;
      const names = (answer.outOfSync || []).slice(0, 30).map((g) => g.glyph);
      nodes.push(el("div", { class: "note preview" }, [previewSentence(answer)]));
      if (names.length) {
        const more = count > names.length ? `, and ${count - names.length} more` : "";
        nodes.push(el("div", { class: "note preview-names" }, [names.join(", ") + more]));
      }
      if (answer.problemsCount) {
        nodes.push(
          el("div", { class: "note" }, [
            `${answer.problemsCount} key${answer.problemsCount === 1 ? "" : "s"} Hive cannot apply stay as they are.`,
          ])
        );
      }
      nodes.push(
        el("div", { class: "row" }, [
          count
            ? el(
                "button",
                { class: "font-update", disabled: !!refusal || this.fontUpdating, onclick: () => this.updateFont() },
                [`Update ${count} glyph${count === 1 ? "" : "s"} as a batch`]
              )
            : null,
          el("button", { class: "font-cancel", onclick: () => this.cancelPreview() }, ["Cancel"]),
        ])
      );
    }
    return nodes;
  }

  fontMetricsSection() {
    const refusal = glyphRefusal(this.capabilities);
    return el("section", { class: "metrics font-metrics" }, [
      el("h4", {}, ["Metrics keys"]),
      el("div", { class: "note" }, [
        "A side bearing or a width that follows another glyph (=H, =|n, =240…) is set again from its key. All at once, in your name; Font history can restore it.",
      ]),
      ...this.fontMetricsBlock(refusal),
      this.metricsNote ? el("div", { class: "note metrics-note" }, [this.metricsNote]) : null,
    ]);
  }

  async editGlyph(name, func) {
    this.showProblem("");
    try {
      await this.editor.sceneController.editNamedGlyphAndRecordChanges(name, func, this);
      return true;
    } catch (error) {
      this.showProblem(`Not changed: ${error.message || error}`);
      return false;
    }
  }

  // A key of the glyph, or of the source of this layer.
  async setKey(name, scope, side, text, layerName) {
    // The same text again (a field that loses focus as the panel is drawn
    // anew fires change twice): no second change, no second undo.
    const now = await this.glyph(name);
    const holder = scope === "source" ? (now?.sources || []).find((s) => s.layerName === layerName) : now;
    if ((keysOf(holder?.customData)[side] ?? "") === (text ?? "").trim()) return;
    await this.editGlyph(name, (glyph) => {
      const target = scope === "source" ? (glyph.sources || []).find((s) => s.layerName === layerName) : glyph;
      if (!target) return "metrics key";
      target.customData ??= {};
      const next = keysWith(target.customData?.[METRICS_KEYS], side, text);
      if (next === undefined) delete target.customData[METRICS_KEYS];
      else target.customData[METRICS_KEYS] = next;
      return `metrics key ${side}`;
    });
    this.metricsNote = "";
    this.scheduleMetrics();
    this.scheduleRender();
  }

  // An Update is running, or waits for the keys to be looked at again.
  get metricsWaiting() {
    return !!this.gesture || !!this.metricsAwaited;
  }

  // One Update at a time: a click while one runs, or before the keys have
  // been looked at again after it, does nothing. The buttons are turned off
  // at once, before the panel is drawn anew.
  runGesture(work) {
    if (this.metricsWaiting) return this.gesture || Promise.resolve();
    for (const button of this.body.querySelectorAll("button.update-side, button.update-glyph, button.update-text")) {
      button.disabled = true;
    }
    const running = (async () => {
      try {
        await work();
      } catch (error) {
        this.showProblem(`Not changed: ${error.message || error}`);
      } finally {
        this.gesture = null;
        this.metricsAwaited = this.metricsAsked + 1;
        this.scheduleMetrics();
        this.scheduleRender();
      }
    })();
    this.gesture = running;
    return running;
  }

  // What a layer of a glyph has now (measuredOf); null: not measured.
  async measureLayer(name, layerName) {
    const glyph = await this.glyph(name);
    const sourceIndex = (glyph?.sources || []).findIndex((s) => s.layerName === layerName);
    if (sourceIndex < 0 || !this.fontController.getLayerGlyphController) return null;
    const controller = await this.fontController.getLayerGlyphController(name, layerName, sourceIndex);
    return controller ? measuredOf(controller) : null;
  }

  // The layers of the answer, their keys applied to what they have now:
  // {changes: [{layer, change}], unmeasured: [layer names]}. A layer that
  // already follows its keys is not changed.
  async liveChanges(name, layers) {
    const changes = [];
    const unmeasured = [];
    for (const layer of layers) {
      const measured = await this.measureLayer(name, layer.layer);
      if (!measured) {
        unmeasured.push(layer.source || layer.layer);
        continue;
      }
      const change = changeFrom(measured, targetsOf(layer));
      if (!changesNothing(change, measured.width)) changes.push({ layer: layer.layer, change });
    }
    return { changes, unmeasured };
  }

  sayUnmeasured(name, unmeasured) {
    if (unmeasured.length) this.showProblem(`Not changed: ${name} (${unmeasured.join(", ")}) could not be measured.`);
  }

  // One side of one layer, as Glyphs' button next to it does: from what the
  // layer has now, so that a second click changes nothing.
  updateSide(name, layerName, side, entry) {
    return this.runGesture(async () => {
      this.showProblem("");
      this.metricsNote = "";
      const measured = await this.measureLayer(name, layerName);
      if (!measured || (side !== "width" && measured.left === null)) {
        this.sayUnmeasured(name, [layerName]);
        return;
      }
      const change = sideChange(side, measured[side], num(entry.target));
      if (changesNothing(change, measured.width)) {
        this.metricsNote = "It already follows its keys: nothing changed.";
        return;
      }
      await this.editGlyph(name, (glyph) => {
        const layer = glyph.layers?.[layerName]?.glyph;
        if (layer) moveLayer(layer, change);
        return `update ${side}`;
      });
    });
  }

  // Every layer of the glyph that does not follow: one change, one undo.
  updateGlyph(name, layers) {
    return this.runGesture(async () => {
      this.showProblem("");
      this.metricsNote = "";
      const { changes, unmeasured } = await this.liveChanges(name, layers);
      this.sayUnmeasured(name, unmeasured);
      if (!changes.length) {
        if (!unmeasured.length) this.metricsNote = "It already follows its keys: nothing changed.";
        return;
      }
      await this.editGlyph(name, (glyph) => {
        applyChanges(glyph, changes);
        return "update metrics";
      });
    });
  }

  // The glyphs of the text line: one change, one undo, for each.
  updateText() {
    return this.runGesture(async () => {
      this.showProblem("");
      this.metricsNote = "";
      const names = textGlyphNames(this.editor.sceneController?.sceneSettings?.positionedLines);
      if (!names.length) {
        this.metricsNote = "There is no glyph in the text.";
        return;
      }
      const answer = await this.fetchMetrics(names);
      let done = 0;
      const unmeasured = [];
      for (const found of answer.outOfSync || []) {
        const live = await this.liveChanges(found.glyph, found.layers || []);
        if (live.unmeasured.length) unmeasured.push(found.glyph);
        if (!live.changes.length) continue;
        if (await this.editGlyph(found.glyph, (glyph) => (applyChanges(glyph, live.changes), "update metrics"))) done++;
      }
      if (unmeasured.length) this.showProblem(`Not changed: ${unmeasured.join(", ")} could not be measured.`);
      this.metricsNote = done
        ? `${done} glyph${done === 1 ? "" : "s"} of the text updated. ⌘Z undoes one glyph at a time.`
        : "Every glyph of the text follows its metrics keys.";
    });
  }

  async previewFont() {
    this.showProblem("");
    this.metricsNote = "";
    this.fontResult = "";
    this.preview = { loading: true };
    this.scheduleRender();
    try {
      const answer = await this.fetchMetrics(null);
      if (answer.outOfSyncCount) {
        this.preview = { answer };
      } else {
        // Nothing to update: say so as a line, no button to close.
        this.preview = null;
        this.fontResult = answer.problemsCount
          ? `${previewSentence(answer)} ${answer.problemsCount} key${answer.problemsCount === 1 ? "" : "s"} Hive cannot apply stay as they are.`
          : previewSentence(answer);
      }
    } catch (error) {
      this.preview = null;
      this.showProblem(`Not looked at: ${error.message || error}`);
    }
    this.scheduleRender();
  }

  cancelPreview() {
    this.preview = null;
    this.scheduleRender();
  }

  // The whole font, by the server: one commit, in the name of the person.
  async updateFont() {
    // One request, however many clicks (hotfix g2-metrics): the button is
    // off from the first one.
    if (this.fontUpdating) return;
    this.fontUpdating = true;
    for (const button of this.body.querySelectorAll("button.font-update")) button.disabled = true;
    this.showProblem("");
    try {
      const response = await fetch(this.apiURL("metrics/update"), { method: "POST" });
      if (!response.ok) throw new Error((await response.text()) || response.statusText);
      const answer = await response.json();
      this.metricsNote = "";
      this.fontResult = answer.changed
        ? `${answer.result} It is the last line of Font history, where Restore brings it back.`
        : answer.result;
    } catch (error) {
      this.showProblem(`Not changed: ${error.message || error}`);
    }
    this.fontUpdating = false;
    this.preview = null;
    this.scheduleMetrics();
    this.scheduleRender();
  }

  showProblem(text) {
    this.problem = text;
    this.problemElement.textContent = text;
    this.problemFresh = !!text;
    this.placeProblem();
  }

  // What identifies a control after the panel is drawn again: its tag, what
  // it says and where it is, and its rank among those that look the same.
  controlSignature(control) {
    const get = (name) => control.getAttribute(name) ?? "";
    return [control.tagName, get("class"), get("data-glyph"), get("data-axis"), get("data-end"), get("data-rule"), (control.textContent || "").trim()].join("|");
  }

  controlsLike(signature, tag) {
    return [...this.body.querySelectorAll(tag.toLowerCase())].filter((c) => this.controlSignature(c) === signature);
  }

  rememberAnchor(event) {
    const control = event.target?.closest?.("button, input, select, textarea");
    if (!control) return;
    const signature = this.controlSignature(control);
    this.problemAnchor = { signature, tag: control.tagName, rank: this.controlsLike(signature, control.tagName).indexOf(control) };
  }

  // The message under the control that made the gesture (after its row, or
  // after the control when it stands in the body itself); else, under the
  // header. And brought into view: the panel is long, and it may be scrolled.
  placeProblem() {
    const anchor = this.problem ? this.problemAnchor : null;
    const control = anchor ? this.controlsLike(anchor.signature, anchor.tag)[anchor.rank] : null;
    if (control) {
      const holder = control.closest(".row, .bracket-row, .hand-rule-row, .instance, .parameter, .property, .keys, .banner");
      (holder && holder !== this.body && this.body.contains(holder) ? holder : control).after(this.problemElement);
    } else if (this.problemElement.parentElement !== this.panelElement) {
      this.panelElement.insertBefore(this.problemElement, this.body);
    }
    if (this.problemFresh && this.problem) {
      this.problemFresh = false;
      this.problemElement.scrollIntoView?.({ block: "nearest" });
    }
  }

  // --- edits --------------------------------------------------------------------

  // A font setting: the server refuses it to whoever may not change them,
  // whatever this panel shows.
  async editFont(label, rootKey, func) {
    this.showProblem("");
    try {
      await this.fontController.performEdit(label, rootKey, func, this);
    } catch (error) {
      this.showProblem(`Not changed: ${error.message || error}`);
    }
    this.scheduleRender();
  }

  async setExported(name, exported) {
    const rules = await this.rules();
    const axes = designAxes(this.axes());
    // A bracket glyph follows its parent (as the import makes it).
    const names = [name, ...bracketsOf(name, rules, this.glyphNames(), axes).map((b) => b.name)];
    const now = this.fontController.customData?.[SKIP_EXPORT];
    const next = skipListWith(now, names, exported);
    await this.editFont(exported ? `export ${name}` : `do not export ${name}`, "customData", (root) => {
      if (next.length || now !== undefined) root.customData[SKIP_EXPORT] = next;
    });
  }

  async pickColor(name, choice) {
    let value;
    if (choice === "none") value = undefined;
    else if (choice.startsWith("status:")) value = Number(choice.slice(7));
    else if (choice.startsWith("glyphs:")) {
      const found = definitionsWithGlyphsColor(this.fontController.customData?.[STATUS_DEFINITIONS], Number(choice.slice(7)));
      if (found.added) {
        await this.editFont("add a status", "customData", (root) => {
          root.customData[STATUS_DEFINITIONS] = found.definitions;
        });
      }
      value = found.value;
    } else return;
    await this.setStatus(name, value);
  }

  // One change of the glyph, so one undo: the status of every source.
  async setStatus(name, value) {
    this.showProblem("");
    try {
      await this.editor.sceneController.editNamedGlyphAndRecordChanges(name, (glyph) => {
        for (const source of glyph.sources) {
          if (value === undefined) delete source.customData[STATUS];
          else source.customData[STATUS] = value;
        }
        return "color of all sources";
      }, this);
    } catch (error) {
      this.showProblem(`Not changed: ${error.message || error}`);
    }
    this.scheduleRender();
  }

  // The range of a bracket: a change of its glyph (its info), one undo on
  // the bracket; the server moves its pair into the rule of that range.
  // Without the option GlyphsApp-compatible (lot g3-s5), as in G2: the
  // pair moves in the rules (a font setting); the server derives nothing.
  async setRange(parent, replacement, box, axes, compatible = true) {
    if (!compatible) {
      const next = rulesWithRange(await this.rules(), parent, replacement, box, axes);
      try {
        await this.editFont(`range of ${replacement}`, "conditionalSubstitutions", (root) => {
          root.conditionalSubstitutions.rules = next;
        });
      } catch (error) {
        this.showProblem(`Not changed: ${error.message || error}`);
      }
      this.scheduleRender();
      this.editor.canvasController?.requestUpdate();
      return;
    }
    const now = await this.glyph(replacement);
    if (isLocked(now)) return this.showProblem(`Not changed: ${replacement} is locked.`);
    await this.editGlyph(replacement, (glyph) => {
      glyph.customData ??= {};
      glyph.customData[BRACKET] = infoWithBox(glyph.customData[BRACKET] || { parent, layers: [], implicit: [] }, box, axes);
      return `range of ${replacement}`;
    });
    this.scheduleRender();
    this.editor.canvasController?.requestUpdate();
  }

  // "Make it a bracket" for a pair of a rule made by hand (point 4): the
  // server makes the bracket the way a pair written in Font info is made,
  // with the same guards, in one change it sends to every page.
  async makeItABracket(index, parent, target) {
    this.showProblem("");
    if (this.compatible() === false) return this.showProblem(`Not made: ${NOT_COMPATIBLE}`);
    try {
      const made = await this.fontController.font.hiveMakeItABracket(index, parent, target);
      // Never a click with no effect (lot g3-s5c): an answer that made nothing is said.
      if (made === false || made === null) {
        this.showProblem(`Not made: the server made no bracket of ${parent} from ${parent} → ${target}; nothing changed.`);
      }
    } catch (error) {
      const text = String(error?.message ?? error ?? "");
      const match = text.match(/ReadOnlyError\((['"])([\s\S]*)\1\)/);
      this.showProblem(`Not made: ${match ? match[2].replace(/\\(['"\\])/g, "$1") : text}`);
    }
    this.scheduleRender();
    this.editor.canvasController?.requestUpdate();
  }

  // The brackets of ``parent`` with their range: the rule's, else the one
  // their info keeps (a parent not exported has no rule; a bracket just
  // made has none until the server's answer).
  async bracketsWithBoxes(parent, rules, axes) {
    const brackets = bracketsOf(parent, rules, this.glyphNames(), axes);
    for (const bracket of brackets) {
      if (!bracket.box) bracket.box = infoBox((await this.glyph(bracket.name))?.customData?.[BRACKET], axes);
    }
    return brackets;
  }

  // The range of a new bracket, and its button.
  newBracketBlock(parent, axes, refusal) {
    const inputs = {};
    const grid = el("div", { class: "range new-range" });
    for (const axis of axes) {
      inputs[axis.name] = [
        el("input", { type: "number", "data-axis": axis.name, "data-end": "min", placeholder: `start (${formatNumber(axis.min)})`, title: `${axis.name}: empty is the start of the axis (${formatNumber(axis.min)})`, min: axis.min, max: axis.max, disabled: !!refusal }),
        el("input", { type: "number", "data-axis": axis.name, "data-end": "max", placeholder: `end (${formatNumber(axis.max)})`, title: `${axis.name}: empty is the end of the axis (${formatNumber(axis.max)})`, min: axis.min, max: axis.max, disabled: !!refusal }),
      ];
      grid.append(el("span", {}, [axis.name]), ...inputs[axis.name]);
    }
    return el("div", { class: "new-bracket" }, [
      grid,
      el("div", { class: "row" }, [
        el(
          "button",
          {
            class: "add-bracket",
            disabled: !!refusal,
            onclick: () => {
              const values = Object.fromEntries(axes.map((a) => [a.name, inputs[a.name].map((input) => input.value)]));
              this.addBracket(parent, values);
            },
          },
          ["Add bracket layer"]
        ),
        this.refusalBadge(refusal),
      ]),
      el("div", { class: "note" }, [
        "A copy of each of the glyph's masters, to draw, used in this range (an empty field is the start or the end of the axis, shown in grey between brackets). As GlyphsApp's bracket layers.",
      ]),
    ]);
  }

  // One change of glyphs, one undo (on the parent): the bracket glyph and its
  // place in the glyph map. The server puts its pair in the rule of its range
  // (or the bracket in the list of glyphs not exported).
  async addBracket(parent, values) {
    this.showProblem("");
    if (this.compatible() === false) return this.showProblem(`Not made: ${NOT_COMPATIBLE}`);
    const fc = this.fontController;
    const axes = designAxes(this.axes());
    const { box, problem } = rangeFrom(values, axes);
    if (problem) return this.showProblem(problem);
    const rulesNow = JSON.parse(JSON.stringify(await this.rules()));
    const overlap = rangeProblem(parent, box, await this.bracketsWithBoxes(parent, rulesNow, axes), axes);
    if (overlap) return this.showProblem(overlap);
    if (!this.canChangeGlyphs(fc)) {
      return this.showProblem("Not made: this version of Fontra cannot make a glyph from this panel.");
    }
    const controller = await fc.getGlyph(parent);
    const parentGlyph = controller?.glyph;
    if (!parentGlyph) return this.showProblem(`Not made: ${parent} is not loaded.`);
    if (isLocked(parentGlyph)) return this.showProblem(`Not made: ${parent} is locked.`);
    const name = nextReplacementName(parent, this.glyphNames());
    const filled = await filledLayersOf(controller, fc.sources, axes);
    const made = bracketGlyph(name, parent, parentGlyph, fc.sources, box, axes, newLayerId, filled);
    if (made.problem) return this.showProblem(`Not made: ${made.problem}`);
    // A Fontra glyph (its class copies the layers), or plain data.
    const Glyph = parentGlyph.constructor;
    const glyph = typeof Glyph?.fromObject === "function" ? Glyph.fromObject(made.glyph) : structuredClone(made.glyph);

    const { change, rollback } = bracketChanges({
      name,
      glyph: typeof glyph.copy === "function" ? glyph.copy() : structuredClone(glyph),
    });
    const label = `add ${name}`;
    // The new glyph into the editor's cache, as FontController.newGlyph does;
    // the rest by applyChange (a glyph it has not loaded it would leave out).
    fc._glyphsPromiseCache.put(name, Promise.resolve(fc.makeVariableGlyphController(glyph)));
    fc._glyphsPromiseCacheChanged.model.counter++;
    fc.glyphMap[name] = [];
    await fc.glyphChanged(name, { senderID: this });
    if (!(await this.postGlyphsChange(change, rollback, label, parent))) return;
    this.metricsNote = "";
    this.scheduleRender();
    this.editor.canvasController?.requestUpdate();
  }

  // The bracket ``name`` of ``parent`` taken out: the glyph and its sources,
  // one change, one undo on the parent, which is shown (the server takes its
  // pair out of the rules, and it out of the list of glyphs not exported).
  async deleteBracket(parent, name) {
    this.showProblem("");
    if (this.compatible() === false) return this.showProblem(`Not deleted: ${NOT_COMPATIBLE}`);
    const fc = this.fontController;
    if (!this.canChangeGlyphs(fc)) {
      return this.showProblem("Not deleted: this version of Fontra cannot delete a glyph from this panel.");
    }
    const controller = await fc.getGlyph(name);
    const glyph = controller?.glyph;
    if (!glyph) return this.showProblem(`Not deleted: ${name} is not loaded.`);
    if (isLocked(glyph)) return this.showProblem(`Not deleted: ${name} is locked.`);
    const users = (await fc.findGlyphsThatUseGlyph?.(name)) || [];
    if (users.length) {
      return this.showProblem(`Not deleted: ${users.join(", ")} use${users.length === 1 ? "s" : ""} ${name} as a component.`);
    }
    const { change, rollback } = unbracketChanges({ name, glyph: glyph.copy ? glyph.copy() : structuredClone(glyph) });
    if (this.selectedGlyphName === name) this.openGlyph(parent);
    await fc.applyChange(change);
    if (!(await this.postGlyphsChange(change, rollback, `delete ${name}`, parent))) return;
    this.scheduleRender();
    this.editor.canvasController?.requestUpdate();
  }

  // What adding and deleting use of the FontController beyond its public
  // edits (as its newGlyph and deleteGlyph do).
  canChangeGlyphs(fc) {
    return (
      typeof fc?.applyChange === "function" &&
      typeof fc.editFinal === "function" &&
      typeof fc.pushUndoRecordForGlyph === "function" &&
      typeof fc.makeVariableGlyphController === "function" &&
      typeof fc.glyphChanged === "function" &&
      typeof fc._glyphsPromiseCache?.put === "function" &&
      !!fc._glyphsPromiseCacheChanged?.model
    );
  }

  // Send a change made here; its undo goes on ``undoGlyph``'s stack (Fontra's
  // undo is by glyph). Refused by the server: taken back here too.
  async postGlyphsChange(change, rollback, label, undoGlyph) {
    const fc = this.fontController;
    try {
      const error = await fc.editFinal(change, rollback, label, true);
      if (error) throw new Error(typeof error === "string" ? error : error.message || String(error));
    } catch (failure) {
      try {
        await fc.applyChange(rollback);
      } catch (ignored) {
        // what the editor holds is reloaded by the next change from the server
      }
      this.showProblem(`Not changed: ${failure.message || failure}`);
      this.scheduleRender();
      return false;
    }
    fc.notifyEditListeners?.("editFinal", this);
    const selection = this.editor.sceneController?.selection;
    fc.pushUndoRecordForGlyph(undoGlyph, change, rollback, { label, undoSelection: selection, redoSelection: selection });
    return true;
  }

  async setInstances(instances) {
    await this.editFont("instances", "customData", (root) => {
      root.customData[INSTANCES] = instances;
    });
  }

  async setParameters(parameters) {
    await this.editFont("custom parameters", "customData", (root) => {
      root.customData[CUSTOM_PARAMETERS] = parameters;
    });
  }

  // A master's own parameters: in the customData of its source (a font setting).
  async setMasterParameters(sourceId, parameters) {
    await this.editFont("custom parameters of a master", "sources", (root) => {
      const source = root.sources[sourceId];
      if (!source) return;
      if (!source.customData) source.customData = {};
      if (parameters.length) source.customData[CUSTOM_PARAMETERS] = parameters;
      else delete source.customData[CUSTOM_PARAMETERS];
    });
  }

  async setProperties(properties) {
    await this.editFont("properties", "customData", (root) => {
      root.customData[PROPERTIES] = properties;
    });
  }

  // Show another glyph in the place of the selected one, as the glyph
  // search does.
  openGlyph(name) {
    const editor = this.editor;
    const info = editor.sceneController?.glyphInfoFromGlyphName?.(name) ?? { glyphName: name, character: undefined };
    if (typeof editor.insertGlyphInfos === "function") editor.insertGlyphInfos([info], 0, true);
    else if (editor.sceneController?.sceneSettings) editor.sceneController.sceneSettings.selectedGlyphName = name;
  }

  // --- the canvas notice --------------------------------------------------------

  // The notice of the glyph at this place of the canvas, if a bracket of
  // it is used there (rules read once per change of the font).
  noticeFor(glyphName, location) {
    const rules = this.cachedRules || [];
    const axes = designAxes(this.axes());
    for (const bracket of bracketsOf(glyphName, rules, [], axes)) {
      if (bracket.box && Object.keys(bracket.box).length && insideBox(location, bracket.box, axes)) {
        return bracketNotice(glyphName, bracket.box, axes);
      }
    }
    return null;
  }

  async refreshRules() {
    this.cachedRules = await this.rules();
    this.editor.canvasController?.requestUpdate();
  }

  installNoticeLayer() {
    const layers = this.editor.visualizationLayers;
    if (!layers?.definitions || layers.definitions.some((d) => d.identifier === NOTICE_LAYER_ID)) return;
    this.refreshRules();
    this.fontController?.addChangeListener?.({ conditionalSubstitutions: null }, () => this.refreshRules());
    const definition = {
      identifier: NOTICE_LAYER_ID,
      name: "Hive: bracket in use",
      userSwitchable: false,
      zIndex: 600,
      colors: { textColor: "rgba(0, 110, 190, 0.95)" },
      colorsDarkMode: { textColor: "rgba(110, 190, 255, 0.95)" },
      selectionFunc: (visContext) => visContext.glyphsBySelectionMode?.editing || [],
      draw: (...args) => {
        const first = args[0];
        const { context, positionedGlyph, parameters } =
          first && typeof first === "object" && "context" in first ? first : { context: args[0], positionedGlyph: args[1], parameters: args[2] };
        if (!context || !positionedGlyph) return;
        const model = this.editor.sceneModel || this.editor.sceneController?.sceneModel;
        let location = null;
        try {
          location = model?.getLocationForGlyph?.(positionedGlyph.glyphName) ?? null;
        } catch (error) {
          location = null;
        }
        const text = this.noticeFor(positionedGlyph.glyphName, location);
        if (!text) return;
        const upm = this.fontController?.unitsPerEm || 1000;
        context.save();
        context.scale(1, -1);
        context.fillStyle = parameters?.textColor || "rgba(0, 110, 190, 0.95)";
        context.font = `${Math.round(upm * 0.045)}px sans-serif`;
        context.fillText(text, 0, upm * 0.36);
        context.restore();
      },
    };
    let index = layers.definitions.findIndex((d) => definition.zIndex < d.zIndex);
    if (index === -1) index = layers.definitions.length;
    layers.definitions.splice(index, 0, definition);
    layers.toggle?.(NOTICE_LAYER_ID, true);
  }
}

if (!customElements.get("hive-glyphsapp-panel")) {
  customElements.define("hive-glyphsapp-panel", HiveGlyphsAppPanel);
}

export function initGlyphsApp(editor, pluginPath, { projectName, branch }) {
  const panel = new HiveGlyphsAppPanel(editor, { projectName, branch });
  panel.setIcon(`${pluginPath}/glyphsapp.svg`);
  editor.addSidebarPanel(panel, "right");
  nameSidebarTab(panel.identifier);
  return panel;
}
