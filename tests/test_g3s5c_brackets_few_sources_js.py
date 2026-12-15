"""Lot g3-s5c, point 5, in a headless browser (skipped without Playwright or
Chromium): the panel's ``bracketGlyph`` (*Add bracket layer*) as the server's
``bracketsync.bracket_glyph``: a source placed at the position of a master is
the layer of that master, and the bracket has a source where the glyph has
one; where it must have more (a glyph with a source between the masters), it
takes the drawing given (the interpolated one, else a copy of its source)."""

import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import browser_page  # noqa: E402

AXES = [{"name": "Weight", "tag": "wght", "min": 300, "default": 300, "max": 900}]
MASTERS = {"light": {"name": "Light", "location": {"Weight": 300}}, "bold": {"name": "Bold", "location": {"Weight": 900}}}


def drawn(advance):
    return {"xAdvance": advance, "path": {"contours": [], "coordinates": [], "pointTypes": []}, "components": [], "anchors": [], "guidelines": []}


def glyph(placements, base=True):
    sources, layers = [], {}
    for sourceId, advance in placements.items():
        source = {"name": sourceId, "layerName": f"n-{sourceId}", "location": {}, "locationBase": None, "inactive": False, "customData": {}}
        if base:
            source["locationBase"] = sourceId
        else:
            source["location"] = dict(MASTERS[sourceId]["location"])
        sources.append(source)
        layers[source["layerName"]] = {"glyph": drawn(advance), "customData": {}}
    return {"name": "n", "axes": [], "sources": sources, "layers": layers, "customData": {}}


@pytest.fixture(scope="module")
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        page.evaluate("async () => { window.G = await import('./glyphsapp.js'); }")
        yield page
        assert not page.errors, page.errors
        browser.close()


MAKE = """([parent, filled]) => {
  let i = 0;
  return window.G.bracketGlyph("n.BRACKET.varAlt01", "n", parent, %s, {Weight: [600, 900]}, %s, () => "ID" + (i++), filled);
}""" % ({k: v for k, v in MASTERS.items()}, AXES)


def advances(made):
    return [made["glyph"]["layers"][s["layerName"]]["glyph"]["xAdvance"] for s in made["glyph"]["sources"]]


def test_a_source_placed_at_a_master_is_its_layer(page):
    born = glyph({"light": 500, "bold": 650}, base=False)
    assert page.evaluate("([g, s]) => window.G.masterSourceOf(g, 'bold', s, {Weight: 300})", [born, MASTERS])["layerName"] == "n-bold"
    made = page.evaluate(MAKE, [born, None])
    assert [s["locationBase"] for s in made["glyph"]["sources"]] == ["light", "bold"] and advances(made) == [500, 650]


def test_a_master_without_a_source_takes_what_is_given_for_it(page):
    one = glyph({"light": 500})
    # Without a fill (what was done before): one layer only.
    assert [s["locationBase"] for s in page.evaluate(MAKE, [one, None])["glyph"]["sources"]] == ["light"]
    filled = {"bold": {"glyph": drawn(777), "source": one["sources"][0]}}
    made = page.evaluate(MAKE, [one, filled])
    assert [s["locationBase"] for s in made["glyph"]["sources"]] == ["light", "bold"] and advances(made) == [500, 777]


FILLED = """async ([g, m, advance]) => {
  const axes = [{name: "Weight", default: 300}];
  const c = {glyph: g, ...(advance ? {instantiate: async () => ({instance: {xAdvance: advance}})} : {})};
  const f = await window.G.filledLayersOf(c, m, axes);
  return Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.glyph.xAdvance]));
}"""


def test_filled_layers_only_where_the_bracket_must_have_one(page):
    # One source: none more (G3R5-6, b), whatever interpolates.
    assert page.evaluate(FILLED, [glyph({"light": 500}), MASTERS, 612]) == {}
    # Several, one between the masters: the master it lacks, rounded.
    between = glyph({"light": 500})
    between["sources"].append({"name": "x", "layerName": "x", "location": {"Weight": 600}, "locationBase": None, "inactive": False, "customData": {}})
    between["layers"]["x"] = {"glyph": drawn(555), "customData": {}}
    assert page.evaluate(FILLED, [between, MASTERS, 612.5]) == {"bold": 613}
    assert page.evaluate(FILLED, [between, MASTERS, None]) == {"bold": 500}  # nothing interpolates: a copy
    # A glyph with no drawing: nothing to give.
    assert page.evaluate(FILLED, [{"sources": [], "layers": {}}, MASTERS, 612]) == {}
