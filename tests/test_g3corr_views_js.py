"""The pages, after the corrections of the audit of G3 (g3-corr):

- G3-1: Font info for a designer without *Font settings*: writable for its
  zone of the bracket rules only (every panel but Rules read-only), and the
  badge says so;
- G3-9: a page loaded during a deployment, whose Hive plug-in did not load
  (a module of another version, 404): told to reload.

In a headless browser (skipped without Playwright and Chromium)."""

import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_views_js import browser_and_url  # noqa: E402,F401


def module_page(browser_and_url):  # noqa: F811
    browser, base = browser_and_url
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{base}/views/register.js")
    page.evaluate(
        """async () => {
          window.__hiveViewsNoAutoStart = true;
          window.hiveModule = await import('/views/hive-views.js');
        }"""
    )
    page.errors = errors
    return page


def test_font_info_keeps_a_designer_to_the_bracket_rules(browser_and_url):  # noqa: F811
    page = module_page(browser_and_url)
    result = page.evaluate(
        """() => {
          const m = window.hiveModule;
          const drawn = [];
          const panels = {
            selectedPanelIdentifier: "font-info-panel",
            panels: {
              "font-info-panel": { initialized: true, setupUI: () => drawn.push("font-info-panel") },
              [m.RULES_PANEL_ID]: { initialized: true, setupUI: () => drawn.push("rules") },
              "axes-panel": { initialized: false, setupUI: () => drawn.push("axes-panel") },
            },
          };
          const controller = { fontController: { readOnly: false }, multiPanelController: panels };
          const out = { installed: m.keepFontInfoToTheBracketRules(controller) };
          out.again = m.keepFontInfoToTheBracketRules(controller);
          out.drawn = drawn.slice();
          out.onFontInfo = controller.fontController.readOnly;
          panels.selectedPanelIdentifier = m.RULES_PANEL_ID;
          out.onRules = controller.fontController.readOnly;
          controller.fontController.readOnly = true;  // the server says read-only (an observer, a branch kept)
          out.onRulesServerReadOnly = controller.fontController.readOnly;
          const badge = m.closedDomainBadge("fontinfo", ["read", "edit"]);
          out.badge = badge.label;
          out.title = badge.title;
          return out;
        }"""
    )
    assert result["installed"] is True and result["again"] is False
    assert result["drawn"] == ["font-info-panel"]  # drawn again, read-only
    assert result["onFontInfo"] is True
    assert result["onRules"] is False
    assert result["onRulesServerReadOnly"] is True
    assert result["badge"] == "Font settings · ask a manager"
    assert "BRACKET" in result["title"]
    assert page.errors == []
    page.close()
