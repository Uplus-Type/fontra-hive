"""g3-s4, decision c: the line *Glyph properties* of the GlyphsApp panel
(glyph selected), in a headless browser against the fake editor of
glyphsapp_bench.py: the pure functions; a property set, taken off, the
tags; one change of the glyph each (one undo, the right edit); greyed for
an observer; refused for a glyph locked in Fontra, which the line says.
Skipped without Playwright or Chromium."""

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import DESIGNER, HIVETEST, browser_page, font_now, open_panel, settle  # noqa: E402

PANEL = "hive-glyphsapp-panel"
GLYPH = "com.fontrahive.glyphs.glyph"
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


def font_with(**custom):
    font = copy.deepcopy(HIVETEST)
    for name, data in custom.items():
        font["glyphs"][name]["customData"].update(data)
    return font


def test_the_pure_functions(page):
    put = "G.glyphPropertiesWith(args[0], args[1], args[2])"
    assert js(page, put, None, "category", "Letter") == {"category": "Letter"}
    assert js(page, put, {"category": "Letter"}, "category", " Number ") == {"category": "Number"}
    # The same: nothing to change.
    assert js(page, put, {"category": "Letter"}, "category", "Letter") is None
    # Empty: taken off (null), so that the export takes it off the file.
    assert js(page, put, {"category": "Letter", "note": "x"}, "note", "") == {"category": "Letter", "note": None}
    # Nothing to take off.
    assert js(page, put, {}, "note", "  ") is None
    # The tags sorted, as GlyphsApp keeps them.
    assert js(page, put, None, "tags", " test, round ,test,") == {"tags": ["round", "test"]}
    assert js(page, "G.glyphPropertyText(args[0], 'tags')", {"tags": ["a", "b"]}) == "a, b"
    assert js(page, "G.GLYPH_PROPERTY_FIELDS.map((f) => f.key)") == [
        "category", "subCategory", "script", "production", "case", "direction", "note", "tags",
    ]


def test_a_property_set_and_taken_off(page):
    open_panel(page, font=font_with(H={GLYPH: {"category": "Letter", "note": "A note"}}), capabilities=DESIGNER, selected="H")
    section = page.locator(f"{PANEL} section.glyph-properties")
    assert section.locator("input.property-category").input_value() == "Letter"
    assert section.locator("textarea.property-note").input_value() == "A note"
    section.locator("input.property-production").fill("uni0048")
    section.locator("input.property-production").dispatch_event("change")
    settle(page)
    assert font_now(page)["glyphs"]["H"]["customData"][GLYPH] == {"category": "Letter", "note": "A note", "production": "uni0048"}
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": "H", "label": "glyph production"}]
    section = page.locator(f"{PANEL} section.glyph-properties")
    section.locator("textarea.property-note").fill("")
    section.locator("textarea.property-note").dispatch_event("change")
    settle(page)
    assert font_now(page)["glyphs"]["H"]["customData"][GLYPH]["note"] is None
    page.locator(f"{PANEL} section.glyph-properties select.property-case").select_option("upper")
    settle(page)
    page.locator(f"{PANEL} section.glyph-properties input.property-tags").fill("test, stem")
    page.locator(f"{PANEL} section.glyph-properties input.property-tags").dispatch_event("change")
    settle(page)
    data = font_now(page)["glyphs"]["H"]["customData"][GLYPH]
    assert data["case"] == "upper" and data["tags"] == ["stem", "test"]
    assert len(page.evaluate("() => window.state.glyphEdits")) == 4


def test_greyed_for_an_observer(page):
    open_panel(page, capabilities=["read", "comment"], selected="H")
    fields = page.locator(f"{PANEL} section.glyph-properties .glyph-property")
    assert fields.count() == 8
    for i in range(8):
        assert fields.nth(i).is_disabled()


def test_a_locked_glyph(page):
    open_panel(page, font=font_with(n={GLYPH: {}, LOCKED: True}), capabilities=DESIGNER, selected="n")
    section = page.locator(f"{PANEL} section.glyph-properties")
    assert section.locator("input.property-category").is_disabled()
    assert "locked = 1" in section.locator(".note.locked").inner_text()
    # Even asked directly: refused, nothing changed.
    page.evaluate("() => window.panel.setGlyphProperty('n', 'category', 'Letter')")
    settle(page)
    assert font_now(page)["glyphs"]["n"]["customData"][GLYPH] == {}
    assert "locked" in page.locator(f"{PANEL} .error").first.inner_text()


def test_not_on_a_bracket_glyph(page):
    open_panel(page, selected="dollar.BRACKET.varAlt01")
    assert page.locator(f"{PANEL} section.glyph-properties").count() == 0
