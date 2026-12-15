"""Lot g3-s5c, point 4, in a headless browser (skipped without Playwright or
Chromium), against the fake editor of glyphsapp_bench.py: the message of a
gesture (a refusal, a result) is shown right under the control that made it,
not at the head of the panel where it was out of sight once the panel was
scrolled to the brackets; and the empty fields of a new bracket's range do
not show the ends of the axis as if they were typed values."""

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import DESIGNER, HIVETEST, browser_page, open_panel, settle  # noqa: E402
from test_g3corr2_panel_js import with_hand_rule  # noqa: E402

PANEL = "hive-glyphsapp-panel"


@pytest.fixture
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        assert not page.errors, page.errors
        browser.close()


def under(page, button):
    """What the message sits after, and whether it is still under the header."""
    return page.locator(f"{PANEL} .error").evaluate(
        """(error, selector) => {
            const before = error.previousElementSibling;
            const button = error.getRootNode().querySelector(selector);
            return {
                afterTheRowOfTheButton: !!before && !!button && before.contains(button),
                directlyUnderThePanel: error.parentElement.classList.contains("panel"),
            };
        }""",
        button,
    )


def test_the_refusal_of_add_bracket_layer_is_under_its_button(page):
    open_panel(page, font=copy.deepcopy(HIVETEST), capabilities=DESIGNER, selected="A")
    page.locator(f"{PANEL} button.add-bracket").click()  # empty fields: the whole axis
    settle(page)
    text = page.locator(f"{PANEL} .error").inner_text()
    assert text.startswith("A bracket needs a range narrower than the whole axis"), text
    found = under(page, "button.add-bracket")
    assert found["afterTheRowOfTheButton"] and not found["directlyUnderThePanel"], found


def test_the_refusal_of_make_it_a_bracket_is_under_its_row(page):
    open_panel(page, font=with_hand_rule(), capabilities=DESIGNER, selected="A")
    page.evaluate(
        """() => { window.state.refuseMake = "ReadOnlyError('A.alt has no source at Bold, where A has one.')"; }"""
    )
    page.locator(f"{PANEL} .hand-rule-row button.make-bracket").click()
    settle(page)
    text = page.locator(f"{PANEL} .error").inner_text()
    assert text.startswith("Not made: ") and "A.alt has no source at Bold" in text, text
    found = page.locator(f"{PANEL} .error").evaluate(
        "e => ({ afterTheRule: e.previousElementSibling.classList.contains('hand-rule-row'), underThePanel: e.parentElement.classList.contains('panel') })"
    )
    assert found == {"afterTheRule": True, "underThePanel": False}, found
    # The message goes with the render that follows, and is cleared by the next gesture.
    page.evaluate("() => { window.state.refuseMake = null; }")
    page.locator(f"{PANEL} .hand-rule-row button.make-bracket").click()
    settle(page)
    assert page.locator(f"{PANEL} .error").inner_text() == ""


def test_an_empty_range_field_says_it_is_the_end_of_the_axis(page):
    open_panel(page, font=copy.deepcopy(HIVETEST), capabilities=DESIGNER, selected="A")
    low = page.locator(f"{PANEL} .new-range input[data-end='min']").first
    high = page.locator(f"{PANEL} .new-range input[data-end='max']").first
    start, end = low.get_attribute("placeholder"), high.get_attribute("placeholder")
    assert start.startswith("start (") and end.startswith("end ("), (start, end)  # not a bare number
    assert "empty is the start of the axis" in low.get_attribute("title")
    assert low.input_value() == "" and high.input_value() == ""
