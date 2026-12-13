"""Lot g3-s5, point 2, in a headless browser against the fake editor of
glyphsapp_bench.py (skipped without Playwright or Chromium): without the
option GlyphsApp-compatible, the GlyphsApp panel offers neither *Add
bracket layer*, *Delete*, nor *Make it a bracket*, and the range of a
bracket imported is the rule's (a font setting), as in G2; with it, as in
G3; unknown (an older server), as before."""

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


def test_the_panel_without_the_option(page):
    open_panel(page, font=font_with_option(False), capabilities=MANAGER, selected="dollar")
    assert counts(page, "button.add-bracket", "button.delete-bracket", "button.make-bracket") == [0, 0, 0]
    assert page.locator(f"{PANEL} button.bracket").count() == 1  # dollar's bracket, imported
    # Even asked directly: refused, nothing made.
    page.evaluate("() => window.panel.addBracket('A', { Weight: ['500', ''] })")
    settle(page)
    assert "not GlyphsApp-compatible" in page.locator(f"{PANEL} .error").first.inner_text()
    assert not [n for n in font_now(page)["glyphs"] if n.startswith("A.BRACKET")]


def test_the_range_of_an_imported_bracket_is_the_rules_without_the_option(page):
    open_panel(page, font=font_with_option(False), capabilities=DESIGNER, selected=REPLACEMENT)
    assert counts(page, "button.delete-bracket") == [0]
    assert page.locator(f"{PANEL} button.apply-range").is_disabled()  # Font settings
    open_panel(page, font=font_with_option(False), capabilities=MANAGER, selected=REPLACEMENT)
    page.locator(f"{PANEL} .banner input[data-end='min']").first.fill("700")
    page.locator(f"{PANEL} button.apply-range").click()
    settle(page)
    rules = font_now(page)["rules"]
    found = [r for r in rules if REPLACEMENT in (r.get("substitutions") or {}).values()]
    assert found and found[0]["conditionSets"][0]["conditions"][0]["minValue"] == 700
    assert page.evaluate("() => window.state.glyphEdits") == []  # the rule, not the glyph


def test_the_panel_with_the_option(page):
    open_panel(page, font=font_with_option(True), capabilities=MANAGER, selected="dollar")
    assert counts(page, "button.add-bracket", "button.delete-bracket") == [1, 1]
    # Unknown (an older server): as before.
    open_panel(page, font=font_with_option(None), capabilities=MANAGER, selected="dollar")
    assert counts(page, "button.add-bracket") == [1]
