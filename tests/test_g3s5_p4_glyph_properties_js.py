"""Lot g3-s5, point 4, in a headless browser against the fake editor of
glyphsapp_bench.py (skipped without Playwright or Chromium): the empty
properties of a glyph show in grey what GlyphsApp deduces (the server's
glyph-deduced route, mocked), and nothing is written until another value
is typed."""

from __future__ import annotations

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from glyphsapp_bench import DESIGNER, HIVETEST, MANAGER, browser_page, font_now, open_panel, settle  # noqa: E402

KEY = "com.fontrahive.glyphsappCompatible"
GLYPH = "com.fontrahive.glyphs.glyph"


@pytest.fixture(scope="module")
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        assert not page.errors, page.errors
        browser.close()


PANEL = "hive-glyphsapp-panel"
REPLACEMENT = "dollar.BRACKET.varAlt01"


def font_with_option(on):
    font = copy.deepcopy(HIVETEST)
    if on is not None:
        font["customData"][KEY] = on
    return font


def counts(page, *selectors):
    return [page.locator(f"{PANEL} {s}").count() for s in selectors]


DEDUCED = """() => {
  const before = window.fetch;
  window.state.deducedAsked = [];
  window.fetch = async (url, init) => {
    const where = new URL(url, location.href);
    if (where.pathname.endsWith("/glyph-deduced")) {
      window.state.deducedAsked.push(`${where.searchParams.get("name")}|${where.searchParams.get("unicodes")}`);
      const deduced = { category: "Letter", script: "latin", production: "H", case: "upper" };
      return new Response(JSON.stringify({ deduced }), { headers: { "Content-Type": "application/json" } });
    }
    return before(url, init);
  };
  window.panel.deducedCache.clear();
  window.panel.scheduleRender();
}"""


def test_the_empty_properties_show_what_glyphsapp_deduces(page):
    open_panel(page, capabilities=DESIGNER, selected="H")
    page.evaluate(DEDUCED)
    settle(page)
    settle(page)
    section = page.locator(f"{PANEL} section.glyph-properties")
    assert section.locator("input.property-category").get_attribute("placeholder") == "Letter"
    assert section.locator("input.property-category").input_value() == ""
    assert section.locator("input.property-script").get_attribute("placeholder") == "latin"
    assert section.locator("select.property-case option").first.inner_text() == "Upper"
    assert "deduced" in section.locator("select.property-case").get_attribute("class")
    assert section.locator("input.property-subCategory").get_attribute("placeholder") == ""
    assert "In grey" in section.locator(".note").first.inner_text()
    assert page.evaluate("() => window.state.deducedAsked")[0].startswith("H|")
    # The value GlyphsApp deduces, typed: nothing written.
    section.locator("input.property-category").fill("Letter")
    section.locator("input.property-category").dispatch_event("change")
    settle(page)
    assert page.evaluate("() => window.state.glyphEdits") == []
    # Another value: written.
    section = page.locator(f"{PANEL} section.glyph-properties")
    section.locator("input.property-category").fill("Symbol")
    section.locator("input.property-category").dispatch_event("change")
    settle(page)
    assert font_now(page)["glyphs"]["H"]["customData"][GLYPH] == {"category": "Symbol"}
