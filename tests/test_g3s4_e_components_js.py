"""g3-s4, decision e: the section *Components* of the GlyphsApp panel, for
the layer edited (a bracket glyph too), in a headless browser against the
fake editor of glyphsapp_bench.py: the pure functions; automatic alignment
off and on, the attachment anchor set and taken off, one change of the
glyph each; greyed for an observer; refused for a locked glyph. Skipped
without Playwright or Chromium."""

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import DESIGNER, HIVETEST, REPLACEMENT, browser_page, font_now, open_panel, settle  # noqa: E402

PANEL = "hive-glyphsapp-panel"
ALIGNMENT = "com.glyphsapp.component.alignment"
ANCHOR = "com.glyphsapp.component.anchor"
LOCKED = "fontra.glyph.locked"


@pytest.fixture(scope="module")
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        page.evaluate("async () => { window.G = await import('./glyphsapp.js'); }")
        yield page
        assert not page.errors, page.errors
        browser.close()


def js(page, expression, *args):
    return page.evaluate(f"(args) => {{ const G = window.G; return ({expression}); }}", list(args))


def component(name, customData=None):
    return {"name": name, "transformation": {}, "location": {}, "customData": customData or {}}


def font_with_components(locked=False):
    font = copy.deepcopy(HIVETEST)
    font["glyphs"]["A"]["layers"] = {
        "light": {"glyph": {"xAdvance": 600, "components": [component("H"), component("acute", {ALIGNMENT: -1})], "anchors": []}},
        "bold": {"glyph": {"xAdvance": 700, "components": [component("H")], "anchors": []}},
    }
    if locked:
        font["glyphs"]["A"]["customData"][LOCKED] = True
    font["glyphs"][REPLACEMENT]["sources"] = [{"name": "", "layerName": "b1", "locationBase": "light", "customData": {}}]
    font["glyphs"][REPLACEMENT]["layers"] = {"b1": {"glyph": {"xAdvance": 500, "components": [component("A")], "anchors": []}}}
    return font


def test_the_pure_functions(page):
    assert js(page, "G.componentAlignmentWith({}, false)") == {ALIGNMENT: -1}
    assert js(page, f"G.componentAlignmentWith({{'{ALIGNMENT}': -1}}, true)") == {ALIGNMENT: 0}
    assert js(page, f"G.componentAlignmentWith({{'{ALIGNMENT}': 1}}, true)") is None
    assert js(page, f"G.componentAlignmentWith({{'{ALIGNMENT}': -1}}, false)") is None
    assert js(page, "G.componentAnchorWith({}, ' top_1 ')") == {ANCHOR: "top_1"}
    assert js(page, f"G.componentAnchorWith({{'{ANCHOR}': 'top_1'}}, '')") == {}
    assert js(page, f"G.componentAnchorWith({{'{ANCHOR}': 'top_1'}}, 'top_1')") is None
    assert js(page, "G.isAutomaticallyAligned(undefined)") is True
    assert js(page, f"G.isAutomaticallyAligned({{'{ALIGNMENT}': -1}})") is False


def test_the_components_of_the_layer_edited(page):
    open_panel(page, font=font_with_components(), capabilities=DESIGNER, selected="A", layer="light")
    rows = page.locator(f"{PANEL} section.components .component-row")
    assert rows.count() == 2
    assert rows.nth(0).locator("input.component-alignment").is_checked()
    assert not rows.nth(1).locator("input.component-alignment").is_checked()
    rows.nth(0).locator("input.component-alignment").uncheck()
    settle(page)
    light = font_now(page)["glyphs"]["A"]["layers"]["light"]["glyph"]
    assert light["components"][0]["customData"] == {ALIGNMENT: -1}
    # The other layer is not touched.
    assert font_now(page)["glyphs"]["A"]["layers"]["bold"]["glyph"]["components"][0]["customData"] == {}
    rows = page.locator(f"{PANEL} section.components .component-row")
    rows.nth(1).locator("input.component-alignment").check()
    settle(page)
    rows = page.locator(f"{PANEL} section.components .component-row")
    rows.nth(1).locator("input.component-anchor").fill("top")
    rows.nth(1).locator("input.component-anchor").dispatch_event("change")
    settle(page)
    light = font_now(page)["glyphs"]["A"]["layers"]["light"]["glyph"]
    assert light["components"][1]["customData"] == {ALIGNMENT: 0, ANCHOR: "top"}
    labels = [e["label"] for e in page.evaluate("() => window.state.glyphEdits")]
    assert labels == ["no automatic alignment", "automatic alignment", "component anchor"]


def test_a_bracket_glyph_of_components(page):
    open_panel(page, font=font_with_components(), capabilities=DESIGNER, selected=REPLACEMENT, layer="b1")
    rows = page.locator(f"{PANEL} section.components .component-row")
    assert rows.count() == 1 and rows.nth(0).locator(".component-name").inner_text() == "A"
    rows.nth(0).locator("input.component-alignment").uncheck()
    settle(page)
    assert font_now(page)["glyphs"][REPLACEMENT]["layers"]["b1"]["glyph"]["components"][0]["customData"] == {ALIGNMENT: -1}


def test_greyed_and_locked(page):
    open_panel(page, font=font_with_components(), capabilities=["read", "comment"], selected="A", layer="light")
    assert page.locator(f"{PANEL} section.components input.component-alignment").first.is_disabled()
    open_panel(page, font=font_with_components(locked=True), capabilities=DESIGNER, selected="A", layer="light")
    assert page.locator(f"{PANEL} section.components input.component-anchor").first.is_disabled()
    page.evaluate("() => window.panel.setComponentAnchor('A', 'light', 0, 'top')")
    settle(page)
    assert font_now(page)["glyphs"]["A"]["layers"]["light"]["glyph"]["components"][0]["customData"] == {}
    assert page.evaluate("() => window.state.glyphEdits") == []


def test_no_section_without_components(page):
    open_panel(page, capabilities=DESIGNER, selected="H", layer="light")
    assert page.locator(f"{PANEL} section.components").count() == 0
