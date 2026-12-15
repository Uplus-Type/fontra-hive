"""Lot g3-corr8, G3R5-7, in a headless browser (skipped without Playwright or
Chromium), against the fake editor of glyphsapp_bench.py: the message of a
gesture is cleared when another glyph is selected (Jérémie's decision of
15 December 2026)."""

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import DESIGNER, HIVETEST, REPLACEMENT, browser_page, open_panel, select, settle  # noqa: E402
from test_g3corr2_panel_js import with_hand_rule  # noqa: E402

PANEL = "hive-glyphsapp-panel"


@pytest.fixture
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        assert not page.errors, page.errors
        browser.close()


def message(page):
    """``(text, under the header)`` of the one message element of the gestures."""
    found = page.locator(f"{PANEL} .error[role=status]").evaluate_all(
        "all => all.map(e => [e.textContent, e.parentElement.classList.contains('panel')])"
    )
    assert len(found) == 1, found
    return tuple(found[0])


@pytest.mark.parametrize("other", ["n", REPLACEMENT, None])
def test_the_message_goes_with_its_glyph(page, other):
    """To a glyph with the same button, to one without it, to no glyph; and
    it does not come back with its glyph."""
    open_panel(page, font=copy.deepcopy(HIVETEST), capabilities=DESIGNER, selected="A")
    page.locator(f"{PANEL} button.add-bracket").click()
    settle(page)
    assert message(page)[0].startswith("A bracket needs a range")
    select(page, other)
    assert message(page) == ("", True)
    select(page, "A")
    assert message(page) == ("", True)


def test_the_message_stays_while_its_glyph_is_shown(page):
    """The control: a render for another reason leaves it, under its button."""
    open_panel(page, font=copy.deepcopy(HIVETEST), capabilities=DESIGNER, selected="A")
    page.locator(f"{PANEL} button.add-bracket").click()
    settle(page)
    page.evaluate("() => { window.panel.scheduleRender(); }")
    settle(page)
    text, underTheHeader = message(page)
    assert text.startswith("A bracket needs a range") and not underTheHeader


def test_the_refusal_of_a_bracket_deleted_from_its_own_panel_is_said(page):
    """Delete this bracket shows the parent first: what the server answers then
    is of this gesture, and is shown."""
    open_panel(page, font=with_hand_rule(), capabilities=DESIGNER, selected=REPLACEMENT)
    page.evaluate("() => { window.state.refuse = 'A sentence of the server.'; }")
    page.get_by_role("button", name="Delete this bracket").click()
    settle(page)
    assert page.evaluate("() => window.state.opened") == ["dollar"]
    assert "A sentence of the server." in message(page)[0]


def test_an_answer_that_comes_after_is_not_under_the_button_of_the_other_glyph(page):
    open_panel(page, font=with_hand_rule(), capabilities=DESIGNER, selected="A")
    page.evaluate(
        """() => {
            window.editor.fontController.font.hiveMakeItABracket = () =>
              new Promise((_, refuse) => { window.refuseLater = () => refuse(new Error("A sentence of the server.")); });
        }"""
    )
    page.locator(f"{PANEL} .hand-rule-row button.make-bracket").click()
    page.evaluate(
        """async () => {
            window.editor.sceneController.sceneSettings.selectedGlyphName = "n";
            window.state.keyListeners.forEach((f) => f());
            await new Promise((r) => setTimeout(r, 50));
            window.refuseLater();
        }"""
    )
    settle(page)
    assert message(page) == ("Not made: A sentence of the server.", True)
