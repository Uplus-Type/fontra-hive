"""A bench for the GlyphsApp panel (``client/plugin/glyphsapp.js``) in a
headless browser: a fake editor around a font given as JSON (what Fontra's
FontController would hold), a mocked ``fetch`` for ``access`` and
``glyphs-file``. The font's data changes in place as the panel edits it;
``window.state`` records the edits. Used by test_glyphs_panel_js.py and
test_glyphs_panel_export.py."""

import copy
import functools
import http.server
import os
import pathlib
import threading

import pytest

PLUGIN_DIR = pathlib.Path(__file__).parent.parent / "src" / "fontra_hive" / "client" / "plugin"
CHROMIUM = "/opt/pw-browsers/chromium"  # the cloud sandbox's build, if present

SKIP = "public.skipExportGlyphs"
BRACKET = "com.fontrahive.bracket"
STATUS = "fontra.development.status"
DEFINITIONS = "fontra.sourceStatusFieldDefinitions"
INSTANCES = "com.fontrahive.glyphs.instances"
PARAMETERS = "com.fontrahive.glyphs.customParameters"
REPLACEMENT = "dollar.BRACKET.varAlt01"


def glyph(name, statuses=(None, None), custom=None):
    sources = []
    for layer, status in zip(("light", "bold"), statuses):
        source = {"name": layer.title(), "layerName": layer, "locationBase": layer, "customData": {}}
        if status is not None:
            source["customData"][STATUS] = status
        sources.append(source)
    return {"name": name, "sources": sources, "layers": {}, "customData": custom or {}}


# HiveTest as the import makes it, in short: Weight 300–700 (design 300–900),
# Light and Bold, dollar's bracket from 600, H.draft not exported, n Purple.
HIVETEST = {
    "axes": [
        {"name": "Weight", "label": "Weight", "tag": "wght", "minValue": 300, "defaultValue": 300,
         "maxValue": 700, "mapping": [[300, 300], [400, 600], [700, 900]]},
    ],
    "sources": {
        "light": {"name": "Light", "location": {"Weight": 300}},
        "bold": {"name": "Bold", "location": {"Weight": 900}},
    },
    "customData": {
        SKIP: ["H.draft"],
        DEFINITIONS: [
            {"color": [0.67, 0.95, 0.38, 1], "label": "Light green", "value": 0},
            {"color": [0.5, 0.09, 0.79, 1], "label": "Purple", "value": 1},
            {"color": [1, 0.7843, 0, 1], "label": "255,200,0,255", "value": 2},
        ],
        INSTANCES: [
            {"axesValues": [300], "instanceInterpolations": {"L": 1}, "name": "Light", "weightClass": 300},
            {"axesValues": [600], "instanceInterpolations": {"L": 0.5, "B": 0.5}, "name": "Regular"},
            {"axesValues": [900], "instanceInterpolations": {"B": 1}, "isBold": 1, "name": "Bold", "weightClass": 700},
        ],
        PARAMETERS: [],
    },
    "rules": [
        {"name": "BRACKET.Weight_600_900",
         "conditionSets": [{"conditions": [{"name": "Weight", "minValue": 600, "maxValue": 900}]}],
         "substitutions": {"dollar": REPLACEMENT}},
    ],
    "glyphs": {
        "A": glyph("A"),
        "n": glyph("n", (1, 1)),
        "H": glyph("H", (0, 0)),
        "H.draft": glyph("H.draft"),
        "dollar": glyph("dollar"),
        REPLACEMENT: glyph(REPLACEMENT, custom={BRACKET: {"parent": "dollar", "axisRules": [{"min": 600}]}}),
    },
}

DESIGNER = ["read", "edit", "branch", "snapshot", "comment"]  # no font settings
MANAGER = DESIGNER + ["fontsettings", "kerning", "plugindata", "merge"]


def hivetest(**changes):
    data = copy.deepcopy(HIVETEST)
    data.update(changes)
    return data


SETUP = """
async ({ font: given, capabilities, file, selected, metrics, update, layer, lines }) => {
  const module = await import("./glyphsapp.js");
  window.G = module;
  document.querySelectorAll("hive-glyphsapp-panel").forEach((p) => p.remove());
  const font = JSON.parse(JSON.stringify(given));
  const state = { edits: [], glyphEdits: [], opened: [], listeners: [], keyListeners: [], location: {}, font, fetches: [],
                  finals: [], undo: [] };
  window.state = state;
  const json = (data) => new Response(JSON.stringify(data), { headers: { "Content-Type": "application/json" } });
  window.fetch = async (url, init) => {
    const where = new URL(url, location.href);
    const route = where.pathname.split("/").pop();
    if (route === "metrics" || route === "update") {
      state.fetches.push({ route, method: init?.method || "GET", glyphs: where.searchParams.get("glyphs") });
      const wanted = route === "update" ? update : metrics;
      if (!wanted) return new Response("", { status: 404 });
      if (wanted.status) return new Response(wanted.text || "", { status: wanted.status });
      // A test may hold the answers of the metrics route (state.hold, a promise).
      if (route === "metrics" && state.hold) await state.hold;
      const answer = typeof wanted === "function" ? wanted(where.searchParams.get("glyphs")) : wanted;
      return json(answer);
    }
    if (route === "access") return json({ role: "x", capabilities });
    if (route === "glyphs-file" && file) return json(file);
    return new Response("", { status: 404 });
  };
  const notify = () => state.listeners.forEach((f) => f());
  // Fontra's change functions "=" and "d" on the font's data (the glyph map
  // follows the glyphs).
  const applyTo = (change) => {
    const path = change.p || [];
    if (change.f) {
      const subs = { featureTags: font.featureTags || ["rvrn"], rules: font.rules };
      const roots = { glyphs: font.glyphs, customData: font.customData, conditionalSubstitutions: subs, glyphMap: {} };
      let subject = roots[path[0]];
      for (const key of path.slice(1)) subject = subject[key];
      const [key, value] = change.a;
      if (change.f === "=") subject[key] = JSON.parse(JSON.stringify(value));
      else if (change.f === "d") delete subject[key];
      if (path[0] === "conditionalSubstitutions") {
        font.rules = subs.rules;
        font.featureTags = subs.featureTags;
      }
    }
    for (const child of change.c || []) applyTo({ ...child, p: [...path, ...(child.p || [])] });
  };
  // Fontra's undo of a glyph: the last record of its stack, taken back.
  window.undo = async (glyphName) => {
    const index = state.undo.map((r) => r.glyphName).lastIndexOf(glyphName);
    if (index < 0) return null;
    const [record] = state.undo.splice(index, 1);
    applyTo(record.rollback);
    notify();
    await window.settle();
    return record.label;
  };
  const sceneSettings = { selectedGlyphName: selected ?? null, editLayerName: layer ?? null, positionedLines: lines ?? [] };
  const fontController = {
    get customData() { return font.customData; },
    get axes() { return { axes: font.axes }; },
    get sources() { return font.sources; },
    get glyphMap() { return Object.fromEntries(Object.keys(font.glyphs).map((n) => [n, []])); },
    unitsPerEm: 1000,
    getConditionalSubstitutions: async () => ({ featureTags: font.featureTags || ["rvrn"], rules: font.rules }),
    getGlyph: async (n) => (font.glyphs[n] ? { glyph: font.glyphs[n] } : null),
    // Fontra's StaticGlyphController of a layer, as the panel measures it:
    // here the bounds of the points of its path alone (the boxes of the
    // tests), read when asked, so always what the layer has now.
    getLayerGlyphController: async (n, layerName) => {
      const layer = font.glyphs[n]?.layers?.[layerName]?.glyph;
      if (!layer) return null;
      const xs = (layer.path?.coordinates || []).filter((v, i) => i % 2 === 0);
      return {
        xAdvance: layer.xAdvance,
        bounds: xs.length ? { xMin: Math.min(...xs), xMax: Math.max(...xs) } : undefined,
      };
    },
    addChangeListener: (pattern, f) => state.listeners.push(f),
    // What the panel uses to make and delete a bracket glyph (G3), as
    // Fontra's FontController has them: the edits of state.font, the
    // changes sent (state.finals) and the undo records (state.undo).
    makeVariableGlyphController: (g) => {
      state.made = g;
      return { glyph: g };
    },
    _glyphsPromiseCache: { put: (n) => { font.glyphs[n] = state.made; } },
    _glyphsPromiseCacheChanged: { model: { counter: 0 } },
    glyphChanged: async () => {},
    applyChange: async (change) => {
      applyTo(change);
      notify();
    },
    editFinal: async (change, rollback, label) => {
      if (state.refuse) throw new Error(state.refuse);
      state.finals.push({ change: JSON.parse(JSON.stringify(change)), rollback: JSON.parse(JSON.stringify(rollback)), label });
    },
    notifyEditListeners: () => {},
    // The server's remote methods (Fontra's proxy): Make it a bracket
    // (g3-corr2) recorded in state.madeBrackets, refused with state.refuseMake.
    font: {
      hiveMakeItABracket: async (...args) => {
        if (state.refuseMake) throw new Error(state.refuseMake);
        (state.madeBrackets ??= []).push(args);
        return state.makeAnswer === undefined ? true : state.makeAnswer;  // g3-s5c: false = the server made nothing
      },
    },
    pushUndoRecordForGlyph: (glyphName, change, rollback, info) => state.undo.push({ glyphName, change, rollback, label: info.label }),
    getFontInfo: async () => font.fontInfo || {},
    performEdit: async (label, rootKey, func) => {
      const root = rootKey === "customData"
        ? { customData: font.customData }
        : rootKey === "sources"
        ? { sources: font.sources }
        : { conditionalSubstitutions: { featureTags: ["rvrn"], rules: font.rules } };
      func(root);
      if (rootKey === "conditionalSubstitutions") font.rules = root.conditionalSubstitutions.rules;
      state.edits.push({ label, rootKey });
      notify();
    },
  };
  const keyChanged = () => state.keyListeners.forEach((f) => f());
  const editor = {
    fontController,
    sceneController: {
      sceneSettings,
      sceneSettingsController: { addKeyListener: (keys, f) => state.keyListeners.push(f) },
      editNamedGlyphAndRecordChanges: async (name, f) => {
        const label = f(font.glyphs[name]);
        state.glyphEdits.push({ name, label });
        notify();
      },
      glyphInfoFromGlyphName: (n) => ({ glyphName: n }),
    },
    insertGlyphInfos: (infos) => {
      sceneSettings.selectedGlyphName = infos[0].glyphName;
      state.opened.push(infos[0].glyphName);
      keyChanged();
    },
    visualizationLayers: { definitions: [], toggle: () => {} },
    canvasController: { requestUpdate: () => {} },
    sceneModel: { getLocationForGlyph: () => state.location },
    addSidebarPanel: (panel) => document.body.append(panel),
  };
  window.editor = editor;
  window.settle = async () => {
    for (let i = 0; i < 3; i++) {
      await new Promise((r) => setTimeout(r, 20));
      await window.panel.settled();
    }
  };
  window.select = async (name) => {
    sceneSettings.selectedGlyphName = name;
    keyChanged();
    await window.settle();
  };
  window.panel = module.initGlyphsApp(editor, ".", { projectName: "uplustype/HiveTest", branch: "main" });
  await window.panel.toggle(true);
  await window.settle();
}
"""


@functools.lru_cache(maxsize=None)
def _server():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=os.fspath(PLUGIN_DIR))
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def browser_page(playwright):
    """A page at the plug-in's folder (the module imports from there)."""
    options = {"executable_path": CHROMIUM} if os.path.exists(CHROMIUM) else {}
    try:
        browser = playwright.chromium.launch(**options)
    except Exception as error:  # no browser installed
        pytest.skip(f"no Chromium for Playwright: {error}")
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    page.goto(f"http://127.0.0.1:{_server().server_address[1]}/plugin.json")
    page.errors = errors
    return browser, page


def open_panel(page, font=None, capabilities=MANAGER, file=None, selected=None, metrics=None, update=None, layer=None, lines=None):
    page.evaluate(
        SETUP,
        {
            "font": font or HIVETEST,
            "capabilities": capabilities,
            "file": file,
            "selected": selected,
            "metrics": metrics,
            "update": update,
            "layer": layer,
            "lines": lines,
        },
    )


def settle(page):
    page.evaluate("() => window.settle()")


def select(page, name):
    page.evaluate("(name) => window.select(name)", name)


def font_now(page) -> dict:
    return page.evaluate("() => JSON.parse(JSON.stringify(window.state.font))")
