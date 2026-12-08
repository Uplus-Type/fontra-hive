"""What *Update metrics: the whole font…* says in the GlyphsApp panel stays
as an information line, with no Close button: the sentence of the preview
when nothing is out of sync (``Every glyph follows its metrics keys.``) and
the sentence of the update (the number of glyphs updated). The button
*Update metrics: the whole font…* is shown again under the line, and the
line goes at the next glyph or selection (G2, retouche before the release).
Headless browser, against the fake editor of glyphsapp_bench.py. Skipped
without Playwright or Chromium."""

import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import browser_page, open_panel, select, settle  # noqa: E402
from test_metrics_panel_js import LIGHT, answer, font  # noqa: E402

PANEL = "hive-glyphsapp-panel"
NOTHING = "Every glyph follows its metrics keys."


@pytest.fixture(scope="module")
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        assert not page.errors, page.errors
        browser.close()


def line_then_button(page, text):
    """The line says ``text``, no button closes it, the whole-font button is under it."""
    line = page.locator(f"{PANEL} .font-result")
    assert line.count() == 1
    assert line.inner_text().startswith(text)
    assert page.locator(f"{PANEL} button.font-cancel").count() == 0
    assert page.locator(f"{PANEL} button", has_text="Close").count() == 0
    assert page.locator(f"{PANEL} button.font-preview").count() == 1
    assert page.evaluate(
        """(panel) => {
          const root = document.querySelector(panel).shadowRoot;
          const line = root.querySelector(".font-result");
          const button = root.querySelector("button.font-preview");
          return !!(line.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING);
        }""",
        PANEL,
    )


def test_nothing_to_update_is_a_line_without_close(page):
    open_panel(page, font({"left": "=40"}), selected="H", metrics=answer([]))
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    line_then_button(page, NOTHING)


def test_the_number_updated_is_a_line_without_close(page):
    update = {"changed": True, "glyphs": 2, "head": "abc", "result": "2 glyphs updated."}
    open_panel(page, font({"left": "=40"}), selected="H", metrics=answer([LIGHT]), update=update)
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    page.locator(f"{PANEL} button.font-update").click()
    settle(page)
    line_then_button(page, "2 glyphs updated.")
    assert "Font history" in page.locator(f"{PANEL} .font-result").inner_text()


def test_the_line_goes_when_the_glyph_changes(page):
    open_panel(page, font({"left": "=40"}), selected="H", metrics=answer([]))
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    assert page.locator(f"{PANEL} .font-result").count() == 1
    select(page, "A")
    settle(page)
    assert page.locator(f"{PANEL} .font-result").count() == 0
    assert page.locator(f"{PANEL} button.font-preview").count() == 1


def test_the_line_is_the_same_in_the_font_view(page):
    open_panel(page, font({"left": "=40"}), metrics=answer([]))
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    line_then_button(page, NOTHING)


def test_something_to_update_keeps_its_preview_and_its_cancel(page):
    open_panel(page, font({"left": "=40"}), selected="H", metrics=answer([LIGHT]))
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    assert page.locator(f"{PANEL} button.font-update").count() == 1
    assert page.locator(f"{PANEL} .font-result").count() == 0
    page.locator(f"{PANEL} button.font-cancel").click()
    settle(page)
    assert page.locator(f"{PANEL} button.font-preview").count() == 1
