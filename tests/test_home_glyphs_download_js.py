"""The Download panel's Glyphs (.glyphs) button (client/account/home.js):
shown for every version once the server can write Glyphs files, a project
born in Hive included (its versions have no template); hidden when it
cannot. The page in a headless browser against a mocked hive-api, the
answer of export-formats as the server gives it
(DevHiveProjectManager._glyphsVersions). Skipped without Playwright."""

import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_account_js import browser_and_url  # noqa: E402,F401
from test_home_js import BRANCHES, open_home, project  # noqa: E402

HIVE = "/api/hive/projects/uplustype%2FMutator"


def page_with(browser_and_url, glyphs):  # noqa: F811
    return open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        {
            "GET /api/projects/uplustype/Mutator": [
                200, {"project": project("uplustype", "Mutator", "admin")}],
            f"GET {HIVE}/repository": [200, {"exists": True}],
            f"GET {HIVE}/branches": [200, BRANCHES],
            f"GET {HIVE}/snapshots": [
                200, {"branch": "main", "head": "6" * 40, "snapshots": [], "pending": 0,
                      "pendingAuthors": []}],
            "GET /api/hive/export-formats": [
                200,
                {"formats": [{"format": "fontra", "label": "Fontra package"}], "glyphs": glyphs},
            ],
            f"GET {HIVE}/export": [200, {"zip": 1}],
        },
    )


BORN_IN_HIVE = {
    "format": "glyphs",
    "label": "Glyphs (.glyphs)",
    "available": True,
    "branches": [{"name": "main", "template": False}, {"name": "bold", "template": False}],
    "snapshots": [],
}


def test_a_project_born_in_hive_has_the_glyphs_button(browser_and_url):  # noqa: F811
    page = page_with(browser_and_url, BORN_IN_HIVE)
    page.wait_for_selector(".downloads button")
    button = page.query_selector('button[data-format="glyphs"]')
    assert button is not None and button.is_visible()
    assert button.inner_text() == "Glyphs (.glyphs)"
    # Another branch: still there.
    page.select_option("select[aria-label='Branch to download']", "bold")
    assert button.is_visible()
    button.click()
    page.wait_for_function("calls.some(c => c.path.endsWith('/export'))")
    export = page.evaluate("calls.find(c => c.path.endsWith('/export'))")
    assert "format=glyphs" in export["query"] and "branch=bold" in export["query"]
    assert page.errors == []
    page.close()


def test_no_glyphs_button_when_the_server_cannot_write_glyphs(browser_and_url):  # noqa: F811
    page = page_with(
        browser_and_url, dict(BORN_IN_HIVE, available=False, branches=[], snapshots=[])
    )
    page.wait_for_selector(".downloads button")
    assert page.query_selector('button[data-format="glyphs"]') is None
    assert page.errors == []
    page.close()


def test_the_button_follows_the_versions_listed():  # pure, in node
    """glyphsDownloadShown reads {name, template} and plain names alike."""
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    home = pathlib.Path(__file__).parents[1] / "src" / "fontra_hive" / "client" / "account" / "home.js"
    source = home.read_text("utf-8")
    start = source.index("export function glyphsDownloadShown")
    end = source.index("\n}\n", start) + 2
    script = source[start:end].replace("export function", "function") + """
const v = %s;
console.log(JSON.stringify([
  glyphsDownloadShown(v, "main", null),
  glyphsDownloadShown(v, "other", null),
  glyphsDownloadShown({...v, available: false}, "main", null),
  glyphsDownloadShown({branches: ["main"], snapshots: ["s"]}, null, "s"),
  glyphsDownloadShown(null, "main", null),
]));
""" % json.dumps(BORN_IN_HIVE)
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [True, False, False, True, False]
