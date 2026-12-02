"""The profile's "Keyboard shortcuts" panel (client/account/home.js): the
three sets, the PATCH of /api/me, the set applied at once in this browser,
the full list of a set and "Reset this browser to this set". Against a
mocked hive-api; skipped without Playwright."""

import json
import pathlib

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

from test_account_js import browser_and_url  # noqa: E402,F401
from test_home_js import ME, open_home  # noqa: E402

SHORTCUTS = (
    pathlib.Path(__file__).parent.parent / "src" / "fontra_hive" / "client" / "shortcuts"
)


def files():
    """The sets' files, as the mocked fetch answers them."""
    return {
        f"GET /hive/shortcuts/{path.name}": [200, json.loads(path.read_text())]
        for path in SHORTCUTS.glob("*.json")
    }


def profile(browser_and_url, chosen="fontra", saved=None):  # noqa: F811
    me = {**ME, "emailPreferences": {"invitations": True, "news": True}, "shortcutSet": chosen}
    answers = {
        "GET /api/me": [200, {"user": me}],
        "GET /api/auth/sessions": [200, {"sessions": []}],
        "PATCH /api/me": [200, {"user": {**me, "shortcutSet": saved or chosen}}],
        **files(),
    }
    page = open_home(browser_and_url, "#profile", answers)
    page.wait_for_selector(".shortcuts-panel")
    return page


def test_the_panel_sits_between_the_name_and_the_emails(browser_and_url):  # noqa: F811
    page = profile(browser_and_url, "robofont")
    order = page.evaluate(
        """() => [...document.querySelectorAll('main .panel')].map(p =>
             p.classList.contains('shortcuts-panel') ? 'shortcuts'
             : p.classList.contains('emails-panel') ? 'emails'
             : p.querySelector('input[maxlength="100"]') ? 'name' : 'other')"""
    )
    assert order.index("name") + 1 == order.index("shortcuts") == order.index("emails") - 1
    labels = page.locator(".shortcuts-panel label.shortcut-set b").all_inner_texts()
    assert labels == ["Fontra (default)", "Glyphs", "RoboFont"]
    assert page.is_checked(".shortcuts-panel input[value=robofont]")
    text = page.locator(".shortcuts-panel").inner_text()
    assert "V, P, E, F, T, L, H for the tools; ⌘⇧O removes overlaps; Home and End change glyph" in text
    assert "Applies in every browser where you open Hive." in text
    assert page.errors == []
    page.close()


def test_saving_sends_the_set_and_applies_it_here(browser_and_url):  # noqa: F811
    page = profile(browser_and_url, "fontra", saved="glyphs")
    page.check(".shortcuts-panel input[value=glyphs]")
    page.click(".shortcuts-panel button[type=submit]")
    page.wait_for_function(
        "document.querySelector('.shortcuts-panel form .ok').textContent.startsWith('Saved.')"
    )
    sent = page.evaluate("calls.find(c => c.path === '/api/me' && c.method === 'PATCH')")
    assert sent["body"] == {"shortcutSet": "glyphs"}
    assert "Glyphs shortcuts are on in this browser" in page.inner_text(".shortcuts-panel form .ok")
    assert page.evaluate("localStorage.getItem('hive-shortcut-set')").startswith("glyphs@")
    pointer = json.loads(
        page.evaluate("localStorage.getItem('fontra-actions-actions.tools.pointer-tool')")
    )
    assert pointer == {"customShortCuts": [{"baseKey": "v"}]}
    assert page.errors == []
    page.evaluate("localStorage.clear()")
    page.close()


def test_the_full_list_of_a_set(browser_and_url):  # noqa: F811
    page = profile(browser_and_url)
    page.click(".shortcuts-panel details[data-set=glyphs] summary")
    page.wait_for_selector(".shortcuts-panel details[data-set=glyphs] table")
    rows = page.locator(".shortcuts-panel details[data-set=glyphs] table tr").all_inner_texts()
    assert len(rows) == 1 + 21
    union = next(r for r in rows if r.startswith("Remove overlaps"))
    assert "⌘⇧O" in union and "Glyphs: Remove Overlap (Cmd-Shift-O)" in union
    assert not any(r.startswith("Join Contours") for r in rows)  # Fontra's Cmd-J
    page.click(".shortcuts-panel details[data-set=robofont] summary")
    page.wait_for_selector(".shortcuts-panel details[data-set=robofont] table")
    rows = page.locator(".shortcuts-panel details[data-set=robofont] table tr").all_inner_texts()
    assert len(rows) == 1 + 5
    assert any("⌘(" in r and "⌘⇧9" in r for r in rows)
    join = next(r for r in rows if r.startswith("Join Contours"))
    assert "Fontra's shortcut is taken off" in join
    assert not any("⌘1" in r or "⌘2" in r for r in rows)  # tabs, in every browser
    assert page.errors == []
    page.close()


def test_reset_this_browser_asks_then_applies_again(browser_and_url):  # noqa: F811
    page = profile(browser_and_url, "glyphs")
    page.evaluate(
        """async () => {
          await import('/shortcuts/shortcut-sets.js');
          await HiveShortcutSets.sync('glyphs');
          localStorage.setItem('fontra-actions-action.undo',
            JSON.stringify({customShortCuts: [{baseKey: 'y'}]}));
        }"""
    )
    asked = []

    def dismiss(dialog):
        asked.append(dialog.message)
        dialog.dismiss()

    page.once("dialog", dismiss)
    page.click(".shortcuts-panel button[name=reset-shortcuts]")
    page.wait_for_timeout(200)
    assert "Use the Glyphs shortcuts again in this browser?" in asked[0]
    assert "will be lost" in asked[0]
    assert page.evaluate("localStorage.getItem('fontra-actions-action.undo')") is not None
    assert json.loads(page.evaluate("localStorage.getItem('fontra-actions-action.undo')")) == {
        "customShortCuts": [{"baseKey": "y"}]
    }

    page.once("dialog", lambda dialog: dialog.accept())
    page.click(".shortcuts-panel button[name=reset-shortcuts]")
    page.wait_for_function(
        "document.querySelector('.shortcuts-panel .reset-ok').textContent.includes('Glyphs shortcuts again')"
    )
    assert json.loads(page.evaluate("localStorage.getItem('fontra-actions-action.undo')")) == {
        "customShortCuts": None
    }
    assert page.errors == []
    page.evaluate("localStorage.clear()")
    page.close()
