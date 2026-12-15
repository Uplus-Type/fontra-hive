"""Lot g3-s5c, point 5, in a headless browser (skipped without Playwright or
Chromium): the panel's ``bracketGlyph`` (*Add bracket layer*) as the server's
``bracketsync.bracket_glyph``: a source placed at the position of a master is
the layer of that master, and a master the glyph has no source at takes the
drawing given for it (the interpolated one, else a copy of its source)."""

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


def test_filled_layers_copy_the_only_source_when_nothing_interpolates(page):
    one = glyph({"light": 500})
    filled = page.evaluate(
        """async ([g, m]) => { const f = await window.G.filledLayersOf({glyph: g}, m); return Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.glyph.xAdvance])); }""",
        [one, MASTERS],
    )
    assert filled == {"bold": 500}
    interpolated = page.evaluate(
        """async ([g, m]) => { const c = {glyph: g, instantiate: async () => ({instance: {xAdvance: 612}})};
             const f = await window.G.filledLayersOf(c, m); return Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.glyph.xAdvance])); }""",
        [one, MASTERS],
    )
    assert interpolated == {"bold": 612}
    # A glyph with no drawing: nothing to give.
    assert page.evaluate("async ([m]) => await window.G.filledLayersOf({glyph: {sources: [], layers: {}}}, m)", [MASTERS]) == {}
