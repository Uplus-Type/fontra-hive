"""The GlyphsApp panel and the rules made by hand before (g3-corr2, Jérémie's
decision of 9 December 2026, point 4): a pair of such a rule is not shown as
a bracket; its row says it is not written into the .glyphs and offers *Make
it a bracket*, which asks the server (``hiveMakeItABracket``: the same way
and the same guards as a pair written in Font info) and says its refusal.
The designer's (``edit``): greyed for an observer only.

In a headless browser, against the fake editor of glyphsapp_bench.py.
Skipped without Playwright or Chromium."""

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import DESIGNER, HIVETEST, browser_page, open_panel, settle  # noqa: E402

PANEL = "hive-glyphsapp-panel"


def with_hand_rule():
    font = copy.deepcopy(HIVETEST)
    font["glyphs"]["A.alt"] = dict(copy.deepcopy(font["glyphs"]["A"]), name="A.alt")
    font["rules"].append(
        {
            "name": "testrule",
            "conditionSets": [{"conditions": [{"name": "Weight", "minValue": 650, "maxValue": None}]}],
            "substitutions": {"A": "A.alt"},
        }
    )
    return font


@pytest.fixture
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        assert not page.errors, page.errors
        browser.close()


def test_a_pair_made_by_hand_is_offered_as_a_bracket(page):
    open_panel(page, font=with_hand_rule(), capabilities=DESIGNER, selected="A")
    row = page.locator(f"{PANEL} .hand-rule-row")
    assert row.count() == 1
    assert row.locator(".label").inner_text() == "A → A.alt · Weight 650–900"
    note = row.locator(".note").inner_text()
    assert "made by hand: not written into the .glyphs" in note
    # Weight has a mapping and the rule's upper end is empty (the defect of
    # g3-corr2): the row says what Fontra's editor does with it.
    assert "Fontra's editor reads its empty end wrong" in note
    assert page.locator(f"{PANEL} .bracket-row button.bracket[data-glyph='A.alt']").count() == 0
    button = row.locator("button.make-bracket")
    assert button.is_enabled()
    button.click()
    settle(page)
    assert page.evaluate("() => window.state.madeBrackets") == [[1, "A", "A.alt"]]
    assert page.locator(f"{PANEL} .error").inner_text() == ""


def test_make_it_a_bracket_says_the_servers_refusal(page):
    open_panel(page, font=with_hand_rule(), capabilities=DESIGNER, selected="A")
    page.evaluate(
        """() => { window.state.refuseMake = "ReadOnlyError('A.alt has no source at Bold, where A has one.')"; }"""
    )
    page.locator(f"{PANEL} .hand-rule-row button.make-bracket").click()
    settle(page)
    text = page.locator(f"{PANEL} .error").inner_text()
    assert text.startswith("Not made: ") and "A.alt has no source at Bold" in text, text


def test_make_it_a_bracket_is_greyed_for_an_observer(page):
    open_panel(page, font=with_hand_rule(), capabilities=["read", "comment"], selected="A")
    assert page.locator(f"{PANEL} .hand-rule-row button.make-bracket").is_disabled()


def test_make_it_a_bracket_is_never_a_click_with_no_effect(page):
    """Lot g3-s5c: the server's answer that it made nothing (``false``, what it
    gave when the bracket could not be made) is said, with nothing changed; a
    refusal is said too, and the gesture, when made, says nothing."""
    open_panel(page, font=with_hand_rule(), capabilities=DESIGNER, selected="A")
    page.evaluate("() => { window.state.makeAnswer = false; }")
    page.locator(f"{PANEL} .hand-rule-row button.make-bracket").click()
    settle(page)
    text = page.locator(f"{PANEL} .error").inner_text()
    assert text.startswith("Not made: ") and "nothing changed" in text, text
    assert page.evaluate("() => window.state.madeBrackets") == [[1, "A", "A.alt"]]
    # The gesture made: no sentence.
    page.evaluate("() => { window.state.makeAnswer = true; }")
    page.locator(f"{PANEL} .hand-rule-row button.make-bracket").click()
    settle(page)
    assert page.locator(f"{PANEL} .error").inner_text() == ""

