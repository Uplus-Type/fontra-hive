// What *Add bracket layer* makes: the panel's own functions (glyphsapp.js)
// with Fontra's own VariableGlyphController, in Node (tests/g3corr8_bench.py).
// argv: glyphsapp.js, the Fontra folder, a JSON file {axes, sources, glyphs, name, box}
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
globalThis.HTMLElement ??= class {};
globalThis.customElements ??= { get: () => null, define: () => {} };
const [, , panelPath, fontra, dataPath] = process.argv;
const core = (name) => import(pathToFileURL(`${fontra}/src-js/fontra-core/src/${name}`).href);
const { VariableGlyphController } = await core("glyph-controller.js");
const { VariableGlyph } = await core("var-glyph.js");
const { mapAxesFromUserSpaceToSourceSpace } = await core("var-model.js");
const G = await import(pathToFileURL(panelPath).href);
const data = JSON.parse(readFileSync(dataPath, "utf-8"));
const fc = {
  sources: data.sources,
  fontAxesSourceSpace: mapAxesFromUserSpaceToSourceSpace(data.axes),
  getGlyph: async (name) =>
    data.glyphs[name] ? new VariableGlyphController(VariableGlyph.fromObject(data.glyphs[name]), fc) : null,
};
const controller = await fc.getGlyph(data.name);
const axes = G.designAxes(data.axes);
const filled = await G.filledLayersOf(controller, fc.sources, axes);
let i = 0;
const name = `${data.name}.BRACKET.varAlt01`;
const made = G.bracketGlyph(name, data.name, controller.glyph, fc.sources, data.box, axes, () => `ID${i++}`, filled);
if (made.problem) throw new Error(made.problem);
console.log(JSON.stringify(VariableGlyph.fromObject(made.glyph)));
