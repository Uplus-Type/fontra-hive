"""g3-s4, decision f: the section *Anchor orientation* of the GlyphsApp
panel, for the anchors selected in the layer edited (an anchor made in
Hive too), in a headless browser against the fake editor of
glyphsapp_bench.py: the pure functions; an orientation chosen, one change
of the glyph; greyed for an observer; refused for a locked glyph; no
section without an anchor selected. Skipped without Playwright or
Chromium."""

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import DESIGNER, HIVETEST, browser_page, font_now, open_panel, settle  # noqa: E402

PANEL = "hive-glyphsapp-panel"
ORIENTATION = "com.fontrahive.glyphs.orientation"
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


def font_with_anchors(locked=False):
    font = copy.deepcopy(HIVETEST)
    font["glyphs"]["A"]["layers"] = {
        "light": {"glyph": {"xAdvance": 600, "components": [], "anchors": [
            {"name": "top", "x": 300, "y": 700, "customData": {ORIENTATION: "center"}},
            {"name": "bottom", "x": 300, "y": 0},  # made in Hive: no customData yet
        ]}},
        "bold": {"glyph": {"xAdvance": 700, "components": [], "anchors": [{"name": "top", "x": 350, "y": 700, "customData": {}}]}},
    }
    if locked:
        font["glyphs"]["A"]["customData"][LOCKED] = True
    return font


def select_items(page, items):
    page.evaluate(
        "(items) => { window.editor.sceneController.sceneSettings.selection = new Set(items);"
        " window.state.keyListeners.forEach((f) => f()); }",
        items,
    )
    settle(page)


def test_the_pure_functions(page):
    assert js(page, "G.selectedAnchorIndices(new Set(['point/3', 'anchor/2', 'anchor/0', 'component/1']))") == [0, 2]
    assert js(page, "G.anchorOrientationWith(undefined, 'right')") == {ORIENTATION: "right"}
    assert js(page, f"G.anchorOrientationWith({{'{ORIENTATION}': 'right'}}, 'left')") == {ORIENTATION: "left"}
    assert js(page, "G.anchorOrientationWith({}, 'left')") is None
    assert js(page, "G.anchorOrientationWith({}, 'up')") is None
    assert js(page, f"G.orientationOf({{customData: {{'{ORIENTATION}': 'center'}}}})") == "center"
    assert js(page, "G.orientationOf({})") == "left"


def test_the_anchors_selected(page):
    open_panel(page, font=font_with_anchors(), capabilities=DESIGNER, selected="A", layer="light")
    assert page.locator(f"{PANEL} section.anchors").count() == 0
    select_items(page, ["anchor/0", "anchor/1", "point/0"])
    rows = page.locator(f"{PANEL} section.anchors .anchor-row")
    assert rows.count() == 2
    assert rows.nth(0).locator("select.anchor-orientation").input_value() == "center"
    assert rows.nth(1).locator("select.anchor-orientation").input_value() == "left"
    rows.nth(1).locator("select.anchor-orientation").select_option("right")
    settle(page)
    anchors = font_now(page)["glyphs"]["A"]["layers"]["light"]["glyph"]["anchors"]
    assert anchors[1]["customData"] == {ORIENTATION: "right"}
    assert font_now(page)["glyphs"]["A"]["layers"]["bold"]["glyph"]["anchors"][0]["customData"] == {}
    page.locator(f"{PANEL} section.anchors .anchor-row").nth(0).locator("select.anchor-orientation").select_option("left")
    settle(page)
    assert font_now(page)["glyphs"]["A"]["layers"]["light"]["glyph"]["anchors"][0]["customData"] == {ORIENTATION: "left"}
    assert [e["label"] for e in page.evaluate("() => window.state.glyphEdits")] == [
        "anchor orientation right",
        "anchor orientation left",
    ]


def test_greyed_and_locked(page):
    open_panel(page, font=font_with_anchors(), capabilities=["read", "comment"], selected="A", layer="light")
    select_items(page, ["anchor/0"])
    assert page.locator(f"{PANEL} select.anchor-orientation").is_disabled()
    open_panel(page, font=font_with_anchors(locked=True), capabilities=DESIGNER, selected="A", layer="light")
    select_items(page, ["anchor/0"])
    assert page.locator(f"{PANEL} select.anchor-orientation").is_disabled()
    page.evaluate("() => window.panel.setAnchorOrientation('A', 'light', 0, 'right')")
    settle(page)
    assert font_now(page)["glyphs"]["A"]["layers"]["light"]["glyph"]["anchors"][0]["customData"] == {ORIENTATION: "center"}
    assert page.evaluate("() => window.state.glyphEdits") == []
