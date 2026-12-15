"""Lot g3-corr9 (Jérémie's decision of 15 December 2026, § 12.6 point 3), in a
headless browser (skipped without Playwright or Chromium): the note under *Add
bracket layer* speaks of the glyph's masters, those the bracket is copied at
(G3R5-6, b), not of every master of the font."""

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import DESIGNER, HIVETEST, browser_page, open_panel  # noqa: E402

NOTE = (
    "A copy of each of the glyph's masters, to draw, used in this range (an empty field is the start "
    "or the end of the axis, shown in grey between brackets). As GlyphsApp's bracket layers."
)


def test_the_note_speaks_of_the_glyphs_masters():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        try:
            open_panel(page, font=copy.deepcopy(HIVETEST), capabilities=DESIGNER, selected="A")
            assert page.locator("hive-glyphsapp-panel .new-bracket .note").inner_text() == NOTE
            assert not page.errors, page.errors
        finally:
            browser.close()
