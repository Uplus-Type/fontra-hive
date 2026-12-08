"""G3 session 2, audit G2-V3: the GlyphsApp panel says that the answer of
the glyphs-file route lists the first files only (``filesCount``).
Skipped without Playwright or Chromium."""

import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import browser_page  # noqa: E402


@pytest.fixture(scope="module")
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        page.evaluate("async () => { window.G = await import('./glyphsapp.js'); }")
        yield page
        assert not page.errors, page.errors
        browser.close()


def notes(page, answer):
    return page.evaluate("(answer) => window.G.fileNotes(answer)", answer)


def test_the_first_files_only_are_said(page):
    files = [{"file": f"F-{i}.glyphs", "masters": ["Light"], "default": "Light"} for i in range(3)]
    answer = {"template": False, "files": files, "filesCount": 64, "instances": None, "customParameters": 0}
    assert notes(page, answer) == ["The export writes 64 .glyphs files; the first 3 are said here."]
    del answer["filesCount"]
    assert notes(page, answer) == []
