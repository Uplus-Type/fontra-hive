"""Lot g3-s5, point 3, in a headless browser (skipped without Playwright or
Chromium): the read-only line at the head of the GlyphsApp panel (against
the fake editor of glyphsapp_bench.py), and the switch *GlyphsApp-compatible*
of Project settings (client/account/home.js, against a mocked server), for
the project's admins only, read and written by the server's route.

One Playwright per module, as the other browser tests of the repository
(test_glyphs_brackets_js.py, test_g3s5_p2_panel_js.py): the panel's page and
the browser of Project settings come from the same ``sync_playwright()``. A
second one, opened while the first still runs (the fixture
``browser_and_url`` of test_account_js.py next to the module's ``page``),
fails on its set-up: "Playwright Sync API inside the asyncio loop" (lot
g3-s5b)."""

from __future__ import annotations

import copy
import functools
import http.server
import os
import pathlib
import sys
import threading

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from glyphsapp_bench import DESIGNER, HIVETEST, MANAGER, browser_page, font_now, open_panel, settle  # noqa: E402
from test_account_js import CHROMIUM, CLIENT_DIR  # noqa: E402
from test_home_import_branch_js import settings  # noqa: E402
from test_home_js import open_home  # noqa: E402

KEY = "com.fontrahive.glyphsappCompatible"
GLYPH = "com.fontrahive.glyphs.glyph"


@pytest.fixture(scope="module")
def playwright():
    """The module's one Playwright."""
    with playwright_sync.sync_playwright() as p:
        yield p


@pytest.fixture(scope="module")
def page(playwright):
    browser, page = browser_page(playwright)
    yield page
    assert not page.errors, page.errors
    browser.close()


@pytest.fixture(scope="module")
def browser_and_url(playwright):
    """As test_account_js.browser_and_url (a browser, and the client's
    folder served), from the module's Playwright."""
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=os.fspath(CLIENT_DIR)
    )
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        options = {"executable_path": CHROMIUM} if os.path.exists(CHROMIUM) else {}
        try:
            browser = playwright.chromium.launch(**options)
        except Exception as error:
            pytest.skip(f"no Chromium for Playwright: {error}")
        yield browser, f"http://127.0.0.1:{server.server_address[1]}"
        browser.close()
    finally:
        server.shutdown()


PANEL = "hive-glyphsapp-panel"
REPLACEMENT = "dollar.BRACKET.varAlt01"


def font_with_option(on):
    font = copy.deepcopy(HIVETEST)
    if on is not None:
        font["customData"][KEY] = on
    return font


def counts(page, *selectors):
    return [page.locator(f"{PANEL} {s}").count() for s in selectors]


def test_the_line_at_the_head_of_the_panel(page):
    for on, words in ((True, "GlyphsApp-compatible: on"), (False, "GlyphsApp-compatible: off")):
        for selected in ("dollar", None):
            open_panel(page, font=font_with_option(on), capabilities=MANAGER, selected=selected)
            line = page.locator(f"{PANEL} .compatible-line").inner_text()
            assert line.startswith(words) and "Project settings, by the project's admins" in line
    # Unknown (an older server): no line.
    open_panel(page, font=font_with_option(None), capabilities=MANAGER, selected="dollar")
    assert counts(page, ".compatible-line") == [0]


# --- Project settings, in a browser ---------------------------------------------

HIVE = "/api/hive/projects/uplustype%2FMutator"


def settings_answers(role, on=False, mayChange=True):
    answers = settings(role=role)
    answers[f"GET {HIVE}/glyphsapp-compatible"] = [200, {"on": on, "branch": "main", "mayChange": mayChange}]
    answers[f"PUT {HIVE}/glyphsapp-compatible"] = [200, {"on": not on, "branch": "main", "mayChange": True, "changed": ["main", "draft"]}]
    return answers


def test_project_settings_has_the_switch_for_the_admins(browser_and_url):
    page = open_home(browser_and_url, "#project/uplustype/Mutator", settings_answers("admin"))
    page.wait_for_selector(".glyphsapp-compatible input[type=checkbox]")
    text = page.inner_text(".glyphsapp-compatible")
    assert "GlyphsApp-compatible" in text and "changes nothing in the font" in text
    # The look of the other panels (lot g3-s5c): the title, a short sentence,
    # the box and its label on one line at the left, On and Off on a line each.
    assert text.count("GlyphsApp-compatible") == 1  # the title only: the label is not repeated
    assert page.inner_text(".glyphsapp-compatible h3") == "GlyphsApp-compatible"
    assert "Follow GlyphsApp's model for conditional substitutions." in text
    label = page.locator(".glyphsapp-compatible .choices label")
    assert label.count() == 1 and label.inner_text().strip() == "On for this project"
    box, line = page.locator(".glyphsapp-compatible input[type=checkbox]").bounding_box(), label.bounding_box()
    assert box["x"] - line["x"] < 4  # at the left of its line, not centred
    assert page.locator(".glyphsapp-compatible input[type=checkbox]").evaluate(
        "e => e.parentElement === e.closest('label') && e.closest('label').getBoundingClientRect().height < 40"
    )  # box and label on one line
    on, off = page.locator(".glyphsapp-compatible .compatible-on"), page.locator(".glyphsapp-compatible .compatible-off")
    assert on.inner_text().startswith("On: ") and off.inner_text().startswith("Off: ")
    assert on.bounding_box()["y"] < off.bounding_box()["y"]  # two lines, not one block
    assert len(on.inner_text()) < 120 and len(off.inner_text()) < 130
    assert "Only the project's admins change it." in text
    assert not page.is_checked(".glyphsapp-compatible input[type=checkbox]")
    page.click(".glyphsapp-compatible input[type=checkbox]")
    page.wait_for_function("calls.some(c => c.method === 'PUT' && c.path.endsWith('/glyphsapp-compatible'))")
    put = page.evaluate("calls.find(c => c.method === 'PUT' && c.path.endsWith('/glyphsapp-compatible'))")
    assert put["body"] == {"on": True}
    page.wait_for_selector(".glyphsapp-compatible .ok:has-text('Saved')")
    assert page.is_checked(".glyphsapp-compatible input[type=checkbox]")
    assert not page.errors, page.errors


def test_project_settings_has_no_switch_for_the_others(browser_and_url):
    page = open_home(browser_and_url, "#project/uplustype/Mutator", settings_answers("manager", mayChange=False))
    page.wait_for_selector("text=Your role")
    page.wait_for_timeout(300)
    assert page.locator(".glyphsapp-compatible").count() == 0
    assert not page.evaluate("calls.some(c => c.method === 'PUT')")
