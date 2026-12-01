// Fontra Hive: a glyph as it was at one version of the font, drawn as Fontra
// draws it. One function, drawVersionGlyph(), for everything Hive draws from
// the past: the history panel's preview on the canvas (and the versions a
// change's detail or a comment shows there), and the two sides of a merge
// conflict (views/hive-views.js).
//
// Fontra draws a glyph at a position: the source shown, or between sources;
// each component is its base glyph instantiated at the parent's position
// completed by the component's own axes, then transformed, recursively. The
// interpolation is not rewritten here: Fontra's own classes do it, called on
// the data of the version.
//
// - On a page of Fontra (editor, font overview, font info) the classes are
//   taken from the page's FontController: a plug-in cannot import Fontra's
//   bundled modules, but FontController.makeVariableGlyphController() and
//   makeVariableGlyphFromSingleStaticGlyph() hand out VariableGlyphController
//   and VariableGlyph, and the fontAxesSourceSpace getter maps the version's
//   axes. The version is then a small object with the three things a
//   VariableGlyphController asks of its font: its axes (source space), its
//   sources, getGlyph(name) (the glyphs of the same version).
// - A page without Fontra's client (Hive's project list) asks the server,
//   which does the same with Fontra's Python classes (versionglyph.py,
//   route glyph-outline).
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.

export const MAX_COMPONENT_DEPTH = 8; // glyphs loaded below a glyph, levels

// ---------------------------------------------------------------------------
// Glyph JSON (the .fontra glyph file) → Path2D, in glyph coordinates.
//
// The file stores "unpacked" contours: points {x, y, type?, smooth?} where
// type is undefined (on-curve), "cubic" or "quad" (off-curve), and isClosed.

function midpoint(a, b) {
  return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
}

export function appendContour(path, contour) {
  let points = contour.points || [];
  if (!points.length) return;
  const isClosed = !!contour.isClosed;
  const firstOnCurve = points.findIndex((p) => !p.type);
  let start;
  if (firstOnCurve === -1) {
    // TrueType-style contour made of quadratic off-curves only.
    if (!isClosed || points.some((p) => p.type !== "quad")) return;
    start = midpoint(points[points.length - 1], points[0]);
  } else {
    if (isClosed) {
      points = [...points.slice(firstOnCurve), ...points.slice(0, firstOnCurve)];
    }
    start = points[0];
    points = points.slice(1);
  }
  path.moveTo(start.x, start.y);
  let offCurves = [];
  const segmentTo = (p) => {
    if (!offCurves.length) {
      path.lineTo(p.x, p.y);
    } else if (offCurves.length === 2 && offCurves.every((c) => c.type === "cubic")) {
      const [c1, c2] = offCurves;
      path.bezierCurveTo(c1.x, c1.y, c2.x, c2.y, p.x, p.y);
    } else if (offCurves.every((c) => c.type === "quad")) {
      for (let i = 0; i < offCurves.length; i++) {
        const c = offCurves[i];
        const end = i === offCurves.length - 1 ? p : midpoint(c, offCurves[i + 1]);
        path.quadraticCurveTo(c.x, c.y, end.x, end.y);
      }
    } else {
      // Unusual off-curve run (e.g. a single cubic control): approximate.
      for (const c of offCurves) path.lineTo(c.x, c.y);
      path.lineTo(p.x, p.y);
    }
    offCurves = [];
  };
  for (const p of points) {
    if (p.type) offCurves.push(p);
    else segmentTo(p);
  }
  if (isClosed) {
    segmentTo(start);
    path.closePath();
  } else if (offCurves.length) {
    segmentTo(offCurves.pop());
  }
}

// Which layer of a stored glyph to show for a wanted layer name: the same
// layer if the version has it, else the layer of its default source (empty
// location), else the first source's layer, else the first layer.
export function pickLayerName(glyphJSON, wantedLayerName) {
  const layers = glyphJSON.layers || {};
  if (wantedLayerName && layers[wantedLayerName]) return wantedLayerName;
  const sources = glyphJSON.sources || [];
  const isDefault = (s) => !s.location || Object.keys(s.location).length === 0;
  const source = sources.find((s) => isDefault(s) && layers[s.layerName])
    || sources.find((s) => layers[s.layerName]);
  if (source) return source.layerName;
  const names = Object.keys(layers);
  return names.length ? names[0] : null;
}

// The layer of a stored glyph that stands for a source shown in the editor:
// `key` is a layer name, or (a source without a layer of its own) a font
// source identifier, matched through the glyph sources' locationBase. Unlike
// pickLayerName() there is no fallback: null when the version lacks it.
export function matchLayerName(glyphJSON, key) {
  const layers = glyphJSON.layers || {};
  if (layers[key]) return key;
  const source = (glyphJSON.sources || []).find(
    (s) => (s.locationBase === key || s.layerName === key) && layers[s.layerName]
  );
  return source ? source.layerName : null;
}

// Names of the glyphs a glyph uses as components, in any layer.
export function componentNames(glyphJSON) {
  const names = new Set();
  for (const layer of Object.values(glyphJSON?.layers || {})) {
    for (const component of layer.glyph?.components || []) {
      names.add(component.name);
    }
  }
  return names;
}

// A glyph at a version and, recursively, the glyphs it uses as components
// (MAX_COMPONENT_DEPTH levels), into `glyphs`: name → glyph JSON, or null
// when the version does not have it. `fetchGlyph(name)` answers the JSON or
// null. Loaded once: drawing then needs no request.
export async function loadVersionGlyphs(glyphName, fetchGlyph, glyphs = new Map()) {
  if (!glyphs.has(glyphName)) glyphs.set(glyphName, await fetchGlyph(glyphName));
  let queue = [...componentNames(glyphs.get(glyphName))];
  for (let depth = 0; queue.length && depth < MAX_COMPONENT_DEPTH; depth++) {
    const batch = [...new Set(queue)].filter((name) => !glyphs.has(name));
    const loaded = await Promise.all(batch.map((name) => fetchGlyph(name)));
    queue = [];
    batch.forEach((name, i) => {
      glyphs.set(name, loaded[i]);
      if (loaded[i]) queue.push(...componentNames(loaded[i]));
    });
  }
  return glyphs;
}

// --- Fontra's classes --------------------------------------------------------------

// The FontController of the Fontra page we are on, if any.
export function pageFontController() {
  return (
    window.editorController?.fontController ||
    window.fontOverviewController?.fontController ||
    window.fontInfoController?.fontController ||
    null
  );
}

function getterOf(object, name) {
  for (let o = object; o; o = Object.getPrototypeOf(o)) {
    const descriptor = Object.getOwnPropertyDescriptor(o, name);
    if (descriptor?.get) return descriptor.get;
  }
  return null;
}

const CLASSES = new WeakMap();

// Fontra's VariableGlyph and VariableGlyphController, and its mapping of
// font axes to source space, from a FontController; null when they cannot
// be had (no Fontra on the page, or a Fontra whose API moved).
export function fontraClasses(fontController) {
  if (!fontController) return null;
  if (CLASSES.has(fontController)) return CLASSES.get(fontController);
  let classes = null;
  try {
    const sourceSpace = getterOf(fontController, "fontAxesSourceSpace");
    // Called on a bare object: only VariableGlyph.fromObject() runs.
    const sample = fontController.makeVariableGlyphFromSingleStaticGlyph.call(
      { sources: {} },
      ".hive",
      {}
    );
    const VariableGlyph = sample.constructor;
    const VariableGlyphController = fontController.makeVariableGlyphController.call(
      { getGlyph: () => null },
      sample
    ).constructor;
    if (typeof VariableGlyph.fromObject === "function" && sourceSpace) {
      classes = {
        VariableGlyph,
        VariableGlyphController,
        // The version's axes in source space, by Fontra's own getter.
        axesInSourceSpace: (axes) => sourceSpace.call({ fontAxes: axes }),
      };
    }
  } catch (error) {
    console.warn("Fontra Hive: Fontra's glyph classes are not available", error);
  }
  CLASSES.set(fontController, classes);
  return classes;
}

// --- drawing a version ---------------------------------------------------------------

function quoted(names, max = 3) {
  const list = names.slice(0, max).map((n) => `“${n}”`).join(", ");
  return names.length > max ? `${list} and ${names.length - max} more` : list;
}

function sourceOfLayer(sources, layerName) {
  if (!layerName) return null;
  const base = layerName.split("^")[0];
  return (
    sources.find((s) => s.layerName === layerName) ||
    sources.find((s) => s.layerName === base) ||
    null
  );
}

// What could not be drawn as it was, in words (the panel's note).
function notesFor({ glyphName, wantedLayer, hasLayer, missing, notLoaded, errors, outside, simplification }) {
  const notes = [];
  if (wantedLayer && !hasLayer) notes.push(`this version has no layer “${wantedLayer}”`);
  if (missing.length) {
    notes.push(`this version has no glyph ${quoted(missing)}, used as a component`);
  }
  if (notLoaded.length) {
    notes.push(`components more than ${MAX_COMPONENT_DEPTH} levels deep are not drawn`);
  }
  if (errors.length) notes.push(`${glyphName} does not interpolate here: ${errors[0]}`);
  if (outside) notes.push("the position is outside this version's axes");
  if (simplification) notes.push(noteOfSentence(simplification));
  return notes;
}

// The server's sentence ("Simplified: components more than 8 levels deep are
// drawn as their boxes.") as a note ("simplified: components …").
function noteOfSentence(text) {
  const trimmed = String(text).trim().replace(/\.$/, "");
  return trimmed.charAt(0).toLowerCase() + trimmed.slice(1);
}

function pathOfContours(contours) {
  const path = new Path2D();
  for (const contour of contours) appendContour(path, contour);
  return path;
}

async function drawWithFontra(classes, fontController, options) {
  const { glyphName, glyphs, fontData, location, layerName } = options;
  const { VariableGlyph, VariableGlyphController, axesInSourceSpace } = classes;
  const missing = new Set();
  const notLoaded = new Set();
  const controllers = new Map();
  // What a VariableGlyphController asks of its font, for this version: the
  // version's axes and sources when known, else today's.
  const font = {
    fontAxesSourceSpace: fontData
      ? axesInSourceSpace(fontData.axes?.axes || [])
      : fontController.fontAxesSourceSpace,
    sources: fontData ? fontData.sources || {} : fontController.sources,
    getGlyph(name) {
      if (!controllers.has(name)) {
        const json = glyphs.get(name);
        let controller = null;
        if (json) {
          const glyph = VariableGlyph.fromObject({ sources: [], layers: {}, ...json, name });
          controller = new VariableGlyphController(glyph, font);
        } else if (name !== glyphName) {
          (json === null ? missing : notLoaded).add(name);
        }
        controllers.set(name, controller);
      }
      return Promise.resolve(controllers.get(name));
    },
  };
  const glyph = await font.getGlyph(glyphName);
  if (!glyph) return null;

  const hasLayer = !!(layerName && glyph.layers[layerName]);
  // No position given: the layer as it is, at its own source's position
  // (else the glyph's default position).
  let at = location;
  if (!at) {
    const source = hasLayer ? sourceOfLayer(glyph.sources, layerName) : null;
    at = source ? glyph.getSourceLocation(source) : {};
  }
  const errors = [];
  // Fontra before November 2026 takes the glyphs of the font as a third
  // argument; later ones ask their font (getGlyph above): given both ways.
  const getGlyph = (name) => font.getGlyph(name);
  let instance;
  try {
    instance = await glyph.instantiateController(at, hasLayer ? layerName : undefined, getGlyph);
  } catch (error) {
    // Fontra could not build the model of this version: its first source.
    errors.push(error.message || String(error));
    const source = glyph.sources.find((s) => !s.inactive && glyph.layers[s.layerName]);
    if (!source) return null;
    instance = await glyph.instantiateController(
      glyph.getSourceLocation(source),
      source.layerName,
      getGlyph
    );
  }
  for (const error of instance.errors || []) errors.push(error.message || String(error));
  const outside = glyph.combinedAxes.some((axis) => {
    const value = at[axis.name];
    return (
      value !== undefined && !axis.values &&
      (value < axis.minValue - 1e-9 || value > axis.maxValue + 1e-9)
    );
  });
  const flattened = instance.flattenedPath;
  const source = instance.sourceIndex !== undefined ? glyph.sources[instance.sourceIndex] : null;
  return {
    glyphName,
    path: instance.flattenedPath2d,
    contours: flattened.unpackedContours(),
    xAdvance: instance.xAdvance,
    layerName: instance.layerName ?? null,
    sourceName: instance.layerName && source ? glyph.getSourceName(source) ?? null : null,
    missing: [...missing].sort(),
    notes: notesFor({
      glyphName,
      wantedLayer: layerName,
      hasLayer,
      missing: [...missing].sort(),
      notLoaded: [...notLoaded],
      errors,
      outside,
    }),
    // Components below MAX_COMPONENT_DEPTH levels are left out: a drawing
    // simplified (the thumbnails mark it).
    simplified: notLoaded.size > 0,
    simplification: notLoaded.size
      ? `Simplified: components more than ${MAX_COMPONENT_DEPTH} levels deep are not drawn.`
      : null,
    by: "fontra",
  };
}

async function drawWithServer(fetchOutline, options) {
  const { glyphName, glyphs, location, layerName } = options;
  const params = { glyph: glyphName };
  if (layerName) params.layer = layerName;
  if (location) params.location = JSON.stringify(location);
  const data = await fetchOutline(params);
  if (!data) return null;
  const json = glyphs?.get(glyphName);
  const hasLayer = !!(layerName && (json ? json.layers?.[layerName] : data.layerName === layerName));
  return {
    glyphName,
    path: pathOfContours(data.contours || []),
    contours: data.contours || [],
    xAdvance: data.xAdvance,
    layerName: data.layerName ?? null,
    sourceName: data.sourceName ?? null,
    missing: data.missing || [],
    notes: notesFor({
      glyphName,
      wantedLayer: layerName,
      hasLayer,
      missing: data.missing || [],
      notLoaded: [],
      errors: data.errors || [],
      outside: false,
      simplification: data.simplified ? data.simplification : null,
    }),
    // The server's budget (versionglyph.py): too deep, a box; too many
    // contours, the rest left out. Said in the notes, marked on thumbnails.
    simplified: !!data.simplified,
    simplification: data.simplified ? data.simplification || null : null,
    by: "server",
  };
}

// A glyph as it was at a version, drawn as Fontra draws it.
//
//   glyphName    the glyph;
//   glyphs       Map name → glyph JSON (null: not in that version), from
//                loadVersionGlyphs();
//   fontData     {axes, sources} of font-data.json at that version (route
//                font-axes), or null: today's are used;
//   location     the position, in source coordinates (font axes and the
//                glyph's own axes), as Fontra's scene gives it; null: the
//                position of `layerName`'s source;
//   layerName    a layer to draw as it is, when the version has it (Fontra
//                draws the layer being edited, or a background layer);
//   fontController  the page's (pageFontController() by default);
//   fetchOutline(params)  on a page without Fontra: the server's drawing
//                (route glyph-outline with these params added), or null.
//
// Answers null when the version does not have the glyph, else
// {path (Path2D), contours (Fontra's unpacked contours, components
// included), xAdvance, layerName (the layer drawn as it is, null when
// interpolated), sourceName, missing, notes (what could not be drawn as it
// was, in words), simplified (a drawing beyond the budget of components:
// some left out, or drawn as their boxes) and simplification (that, in a
// sentence), by ("fontra" or "server")}.
export async function drawVersionGlyph({
  glyphName,
  glyphs,
  fontData = null,
  location = null,
  layerName = null,
  fontController = pageFontController(),
  fetchOutline = null,
}) {
  const options = { glyphName, glyphs, fontData, location, layerName };
  const classes = fontraClasses(fontController);
  if (classes) return await drawWithFontra(classes, fontController, options);
  if (fetchOutline) return await drawWithServer(fetchOutline, options);
  throw new Error("Fontra is not loaded on this page");
}
