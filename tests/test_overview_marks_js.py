"""The marks of the font overview's grid (``client/views/overview-marks.js``,
D13 of the Glyphs export, G2 session 4): a glyph not exported greyed, a
small "[ ]" on a parent of brackets, "dollar [600]" at the start of a
bracket glyph's tooltip, the cells, their order and their names kept. In a
headless browser, on cells made like Fontra's (a shadow root rendered
again at each update), then on cells made otherwise: no mark at all. And
Fontra's bundle still has the cell the marks rest on (as
check_fontra_glyphs does for fontra-glyphs). Skipped without Playwright and
Chromium; the bundle's check without Fontra."""

import functools
import http.server
import os
import pathlib
import threading

import pytest

CLIENT = pathlib.Path(__file__).parent.parent / "src" / "fontra_hive" / "client"
CHROMIUM = "/opt/pw-browsers/chromium"
REPLACEMENT = "dollar.BRACKET.varAlt01"


def test_fontras_glyph_cell_is_what_the_marks_rest_on():
    fontra = pytest.importorskip("fontra")
    folder = pathlib.Path(fontra.__file__).parent / "client" / "js"
    # The cell in the web components, UnlitElement in the core.
    bundles = sorted(folder.glob("fontra-webcomponents.*.js")) + sorted(folder.glob("fontra-core.*.js"))
    if not bundles:
        pytest.skip("Fontra's client is not built")
    text = "\n".join(b.read_text("utf-8", errors="replace") for b in bundles)
    for needed in (
        'customElements.define("glyph-cell"',
        "glyph-cell-container",
        "glyph-cell-content",
        "glyph-name-label",
        "_additionalStyles",  # UnlitElement: appendStyle() kept at each render
    ):
        assert needed in text, f"Fontra's glyph cell changed: no {needed!r} (overview-marks.js)"


@pytest.fixture(scope="module")
def page():
    playwright_sync = pytest.importorskip("playwright.sync_api")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=os.fspath(CLIENT))
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with playwright_sync.sync_playwright() as p:
            options = {"executable_path": CHROMIUM} if os.path.exists(CHROMIUM) else {}
            try:
                browser = p.chromium.launch(**options)
            except Exception as error:
                pytest.skip(f"no Chromium for Playwright: {error}")
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(error))
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/plugin/plugin.json")
            yield page
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()


SETUP = """
async ({ fontras, names }) => {
  const module = await import("/views/overview-marks.js");
  window.M = module;
  document.body.replaceChildren();
  const tag = fontras ? "fake-cell" : "other-cell";
  if (!customElements.get("fake-cell")) {
    // Fontra's glyph cell, in short (fontra-webcomponents/src/glyph-cell.js).
    class Cell extends HTMLElement {
      constructor(name) {
        super();
        this.attachShadow({ mode: "open" });
        this.glyphName = name;
        this.title = `${name}\\nU+0000`;
        this._additionalStyles = [];
      }
      appendStyle(css) { this._additionalStyles.push(css); }
      requestUpdate() { this._render(); }
      connectedCallback() { this._render(); }
      body() {
        return `<div id="glyph-cell-content"><svg width="20" height="20"></svg>` +
               `<div class="glyph-name-label">${this.glyphName}</div><div class="glyph-status-color"></div></div>`;
      }
      _render() {
        this.shadowRoot.innerHTML = "";
        for (const css of this._additionalStyles) {
          const style = document.createElement("style");
          style.textContent = css;
          this.shadowRoot.append(style);
        }
        const container = document.createElement("div");
        container.id = "glyph-cell-container";
        container.innerHTML = this.body();
        this.shadowRoot.append(container);
      }
    }
    customElements.define("fake-cell", Cell);
    // The same, once Fontra would have changed it: no name label any more.
    customElements.define("other-cell", class extends Cell {
      body() { return `<div id="glyph-cell-content"><svg></svg><span class="name">${this.glyphName}</span></div>`; }
    });
  }
  const grid = document.createElement("div");
  document.body.append(grid);
  const Cell = customElements.get(tag);
  for (const name of names) grid.append(new Cell(name));
  const state = { listeners: [] };
  window.state = state;
  const font = {
    customData: { "public.skipExportGlyphs": ["H.draft"] },
    glyphMap: Object.fromEntries(names.map((n) => [n, []])),
    axes: { axes: [{ name: "Weight", tag: "wght", minValue: 300, defaultValue: 300, maxValue: 700,
                     mapping: [[300, 300], [400, 600], [700, 900]] }] },
    rules: [{ name: "BRACKET.Weight_600_900",
              conditionSets: [{ conditions: [{ name: "Weight", minValue: 600, maxValue: 900 }] }],
              substitutions: { dollar: "dollar.BRACKET.varAlt01" } }],
    getConditionalSubstitutions: async () => ({ rules: font.rules }),
    addChangeListener: (pattern, f) => state.listeners.push(f),
  };
  window.font = font;
  const controller = {
    fontController: font,
    glyphCellView: { iterGlyphCells: () => grid.querySelectorAll(tag), accordion: { shadowRoot: grid } },
  };
  window.marks = module.installOverviewMarks(controller);
  await new Promise((r) => setTimeout(r, 200));
}
"""

NAMES = ["A", "H", "H.draft", "dollar", REPLACEMENT]

READ = """
(tag) => [...document.querySelectorAll(tag)].map((cell) => {
  const svg = cell.shadowRoot.querySelector("svg");
  const container = cell.shadowRoot.querySelector("#glyph-cell-container");
  return {
    name: cell.glyphName,
    label: cell.shadowRoot.querySelector(".glyph-name-label")?.textContent ?? null,
    skipped: cell.hasAttribute("data-hive-skipped"),
    brackets: cell.hasAttribute("data-hive-brackets"),
    title: cell.title,
    opacity: getComputedStyle(svg).opacity,
    mark: getComputedStyle(container, "::after").content,
    styles: cell._additionalStyles.length,
  };
})
"""


def test_the_marks_on_fontras_cells(page):
    assert page.evaluate(
        "() => import('/views/overview-marks.js').then((M) => { const m = M.marksOf("
        "{'public.skipExportGlyphs': ['H.draft']},"
        "[{conditionSets: [{conditions: [{name: 'Weight', minValue: 600, maxValue: 900}]}],"
        "  substitutions: {dollar: 'dollar.BRACKET.varAlt01', a: 'b'}}],"
        "['dollar', 'dollar.BRACKET.varAlt01', 'cent.BRACKET.varAlt01'],"
        "[{name: 'Weight', tag: 'wght', minValue: 300, defaultValue: 300, maxValue: 900}]);"
        "return [[...m.skipped], [...m.parents], [...m.labels]]; })"
    ) == [
        ["H.draft"],
        ["dollar", "cent"],
        [[REPLACEMENT, "dollar [600]"], ["cent.BRACKET.varAlt01", "cent bracket"]],
    ]
    page.evaluate(SETUP, {"fontras": True, "names": NAMES})
    cells = {c["name"]: c for c in page.evaluate(READ, "fake-cell")}
    # Fontra's order and names, untouched.
    assert list(cells) == NAMES
    assert all(c["label"] == c["name"] for c in cells.values())
    assert cells["H.draft"]["skipped"] and float(cells["H.draft"]["opacity"]) < 0.5
    assert not cells["A"]["skipped"] and cells["A"]["opacity"] == "1"
    assert cells["dollar"]["brackets"] and cells["dollar"]["mark"] == '"[ ]"'
    assert cells["A"]["mark"] in ("none", "normal")
    assert cells[REPLACEMENT]["title"] == f"dollar [600]\n{REPLACEMENT}\nU+0000"
    assert cells["A"]["title"] == "A\nU+0000"
    # The marks follow the font: A not exported any more, the range changed.
    page.evaluate(
        """async () => {
          window.font.customData["public.skipExportGlyphs"].push("A");
          window.font.rules[0].conditionSets[0].conditions[0].minValue = 700;
          window.state.listeners.forEach((f) => f());
          await new Promise((r) => setTimeout(r, 200));
        }"""
    )
    cells = {c["name"]: c for c in page.evaluate(READ, "fake-cell")}
    assert cells["A"]["skipped"]
    assert cells[REPLACEMENT]["title"].startswith("dollar [700]\n")
    assert all(c["styles"] == 1 for c in cells.values())  # styled once


def test_cells_made_otherwise_get_no_mark(page):
    page.evaluate(SETUP, {"fontras": False, "names": NAMES})
    cells = page.evaluate(READ.replace('".glyph-name-label"', '".name"'), "other-cell")
    assert [c["name"] for c in cells] == NAMES
    assert not any(c["skipped"] or c["brackets"] or c["styles"] for c in cells)
    assert [c["title"] for c in cells] == [f"{n}\nU+0000" for n in NAMES]
    assert page.evaluate("() => window.marks.off") is True
