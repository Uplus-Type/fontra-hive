"""After *Update metrics: the whole font* the panel keeps what the server
said (``Every glyph follows its metrics keys.``, or the number of glyphs
updated) with a *Close* button, as the preview of the whole font has one;
the button *Update metrics: the whole font…* comes back with Close, or
when the glyph or the selection changes (G2, retouche before the release).
Headless browser, against the fake editor of glyphsapp_bench.py. Skipped
without Playwright or Chromium."""

import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import browser_page, open_panel, select, settle  # noqa: E402
from test_metrics_panel_js import BOLD, LIGHT, answer, font  # noqa: E402

PANEL = "hive-glyphsapp-panel"
NOTHING = "Every glyph follows its metrics keys."


@pytest.fixture(scope="module")
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        assert not page.errors, page.errors
        browser.close()


def update_the_whole_font(page, preview, update):
    open_panel(page, font({"left": "=40"}), selected="H", metrics=preview, update=update)
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    page.locator(f"{PANEL} button.font-update").click()
    settle(page)


def test_the_result_has_a_close_and_the_button_is_not_shown_under_it(page):
    update = {"changed": True, "glyphs": 2, "head": "abc", "result": "2 glyphs updated."}
    update_the_whole_font(page, answer([LIGHT, BOLD], count=2), update)
    result = page.locator(f"{PANEL} .metrics-result")
    assert result.count() == 1
    assert result.inner_text().startswith("2 glyphs updated.")
    close = page.locator(f"{PANEL} button.font-result-close")
    assert close.count() == 1 and close.inner_text() == "Close"
    assert page.locator(f"{PANEL} button.font-preview").count() == 0
    close.click()
    settle(page)
    assert page.locator(f"{PANEL} .metrics-result").count() == 0
    assert page.locator(f"{PANEL} button.font-preview").count() == 1


def test_nothing_to_update_says_so_with_a_close(page):
    # The font moved on between the preview and the click: the server finds nothing.
    update = {"changed": False, "glyphs": 0, "head": None, "result": NOTHING}
    update_the_whole_font(page, answer([LIGHT]), update)
    assert page.locator(f"{PANEL} .metrics-result").inner_text() == NOTHING
    assert page.locator(f"{PANEL} button.font-result-close").count() == 1
    assert page.locator(f"{PANEL} button.font-preview").count() == 0


def test_the_result_goes_when_the_glyph_changes(page):
    update = {"changed": True, "glyphs": 1, "head": "abc", "result": "1 glyph updated."}
    update_the_whole_font(page, answer([LIGHT]), update)
    assert page.locator(f"{PANEL} .metrics-result").count() == 1
    select(page, "A")
    settle(page)
    assert page.locator(f"{PANEL} .metrics-result").count() == 0
    assert page.locator(f"{PANEL} button.font-result-close").count() == 0
    assert page.locator(f"{PANEL} button.font-preview").count() == 1


def test_a_refused_update_leaves_no_result(page):
    update = {"status": 403, "text": "Not yours to change."}
    update_the_whole_font(page, answer([LIGHT]), update)
    assert page.locator(f"{PANEL} .metrics-result").count() == 0
    assert "Not changed: Not yours to change." in page.locator(f"{PANEL} .error").first.inner_text()
