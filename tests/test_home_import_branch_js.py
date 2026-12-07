"""Import a font, in the project's settings (client/account/home.js): replace
the project's font, or import it into a new branch, as the editor's
Branches › Import into a new branch… does (same checks, same words, same
route). The page in a headless browser against a mocked hive-api; the
upload of tests/data/glyphs/HiveTest.glyphs (its branch and file name as
the page sends them, its bytes read from the disk) goes to Hive's import
into a new branch (DevHiveProjectManager.importIntoNewBranch) on a real
repository. Skipped without Playwright, and the real import without
Fontra and fontra-glyphs."""

import concurrent.futures
import json
import pathlib
import sys
import tempfile
import re
from urllib.parse import parse_qs, urlparse

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_account_js import browser_and_url  # noqa: E402,F401
from test_glyphs_export import HIVETEST, imported, needs_glyphs  # noqa: E402
from test_home_js import BRANCHES, open_home, project  # noqa: E402

HIVE = "/api/hive/projects/uplustype%2FMutator"
CATCH_UP = "Import its .glyphs here into a new branch"
BRANCH_NOTE = (
    "The font becomes a new branch, started from main as it is now: main does not change. "
    "Then merge what you want of it: Font settings only, Kerning only, some glyphs."
)
USERS = {
    "users": {"jeremie": {"name": "Jérémie"}},
    "organizations": {
        "org": {"name": "Org", "members": {"jeremie": "owner"}, "base_role": "designer"}
    },
    "projects": {"Mutator": {"owner": "org", "collaborators": {}}},
}


def settings(role="admin", can_import=True, remote=None, font=True, capabilities=None):
    """The answers of the project's settings page for uplustype/Mutator."""
    mutator = project("uplustype", "Mutator", role)
    if capabilities is not None:
        mutator["capabilities"] = capabilities
    answers = {
        "GET /api/projects/uplustype/Mutator": [200, {"project": mutator}],
        f"GET {HIVE}/repository": [200, {"exists": font}],
        f"GET {HIVE}/branches": [
            200,
            {**BRANCHES, "can": {**BRANCHES["can"], "import": can_import}},
        ],
        f"GET {HIVE}/import/check": [200, {"ok": True}],
    }
    if remote is not None:
        answers["GET /api/projects/uplustype/Mutator/remote"] = [200, {"remote": remote}]
    return answers


def in_thread(function, *args, **kwargs):
    """``function`` run in a thread of its own: Playwright's sync API keeps an
    event loop running in this one, and Fontra's conversion starts its own."""
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(function, *args, **kwargs).result()


def the_upload(route):
    """The branch and the file name of an upload the page sends (Chromium
    does not give an intercepted request the bytes of a file it sends)."""
    request = route.request
    branch = parse_qs(urlparse(request.url).query).get("branch", [None])[0]
    boundary = re.search(r"boundary=\"?([^\";]+)", request.headers["content-type"]).group(1)
    for part in request.post_data_buffer.split(b"--" + boundary.encode()):
        head = part.partition(b"\r\n\r\n")[0]
        if b'name="file"' in head:
            return branch, re.search(rb'filename="([^"]*)"', head).group(1).decode()
    raise AssertionError("no file in the upload")


def import_panel(page):
    page.wait_for_selector(".import-font form")
    return page.inner_text(".import-font")


def test_a_glyphs_file_imported_into_a_new_branch_from_the_settings(
    browser_and_url, tmp_path  # noqa: F811
):
    needs_glyphs()
    from aiohttp import web

    from fontra_hive import importer
    from fontra_hive.gitstore import GitRepoStore
    from r2c_bench import make_manager

    manager = make_manager(tmp_path, in_thread(imported, tmp_path / "main"), users=USERS)
    repo = manager.rootPath / "Mutator.git"
    store = GitRepoStore.open(repo)
    try:
        mainHead = store.head("main")
    finally:
        store.close()

    sent = []

    def upload(route):
        # Hive's route: the font converted, then into a new branch (the
        # refusals with the server's own status and words). The file is the
        # one given to the page, read from the disk.
        branch, filename = the_upload(route)
        sent.append((branch, filename))
        with tempfile.TemporaryDirectory(dir=tmp_path) as work:
            work = pathlib.Path(work)
            (work / "upload").write_bytes(HIVETEST.read_bytes())
            warnings = []
            # In a thread, as the server does.
            font = in_thread(importer.convertToFontra, work / "upload", filename, work, warnings)
            try:
                done = in_thread(
                    manager.importIntoNewBranch, repo, None, "main", branch, font, filename=filename
                )
            except web.HTTPException as error:
                route.fulfill(status=error.status, content_type="text/plain", body=error.text)
                return
        told = {"warnings": warnings} if warnings else {}
        route.fulfill(status=200, content_type="application/json", body=json.dumps({**done, **told}))

    page = open_home(browser_and_url, "#project/uplustype/Mutator", settings())
    page.route(lambda url: "/import?" in url, upload)
    text = import_panel(page)
    # Replace, as before, is what is chosen first.
    assert "Replace the project's font" in text and "Import into a new branch" in text
    assert page.is_checked(".import-font input[value=replace]")
    assert page.is_hidden(".import-font input[name=branch]")
    assert CATCH_UP in text and "In the editor" not in text

    page.check(".import-font input[value=branch]")
    assert page.is_visible(".import-font input[name=branch]")
    assert BRANCH_NOTE in page.inner_text(".import-font")
    assert not page.is_visible("text=Replaces the project's font")

    # The editor's checks and words, as one types; nothing sent.
    page.fill(".import-font input[name=branch]", "bad..name")
    assert page.inner_text(".import-font .font-problem") == "Not a valid branch name."
    page.click(".import-font button[type=submit]")
    page.wait_for_selector(".import-font form .error:has-text('Not a valid branch name.')")
    assert sent == []

    page.fill(".import-font input[name=branch]", "production")
    page.set_input_files(".import-font input[type=file]", str(HIVETEST))
    assert page.inner_text(".import-font .font-problem") == ""
    page.click(".import-font button[type=submit]")
    page.wait_for_selector(".import-outcome a")
    assert sent == [("production", "HiveTest.glyphs")]
    outcome = page.inner_text(".import-outcome")
    assert outcome.startswith("Imported into production.")
    assert outcome.endswith("Open the branch")
    assert page.get_attribute(".import-outcome a", "href") == (
        "/fontoverview.html?project=uplustype%2FMutator%40production"
    )
    # The list of branches is asked again.
    assert page.evaluate(
        f"calls.filter(c => c.path === '{HIVE}/branches').length"
    ) == 2

    store = GitRepoStore.open(repo)
    try:
        assert store.head("main") == mainHead  # main does not change
        head = store.head("production")
        assert store.commit_info(head).parents == (mainHead,)
        assert store.commit_info(head).message.startswith("Import HiveTest.glyphs")
        assert store.read_file(head, "hive/glyphs/HiveTest.glyphs") == HIVETEST.read_bytes()
    finally:
        store.close()

    # A name that exists: 409, the server's words.
    page.fill(".import-font input[name=branch]", "production")
    page.click(".import-font button[type=submit]")
    page.wait_for_selector(".import-font form .error:has-text('There is already a branch')")
    assert page.inner_text(".import-font form .error") == "There is already a branch 'production'."
    assert page.inner_text(".import-outcome") == ""
    # A name the page lets through and git refuses: 400, the server's words.
    page.fill(".import-font input[name=branch]", "main/x")
    page.click(".import-font button[type=submit]")
    page.wait_for_selector(".import-font form .error:has-text('clashes')")
    assert page.inner_text(".import-font form .error") == "'main/x' clashes with the branch 'main'."
    assert [s[0] for s in sent] == ["production", "production", "main/x"]

    store = GitRepoStore.open(repo)
    try:
        assert store.head("main") == mainHead
        assert sorted(store.branches()) == ["main", "production"]
    finally:
        store.close()
    assert page.errors == []
    page.close()


def test_the_warnings_of_an_import_into_a_branch(browser_and_url):  # noqa: F811
    warning = (
        "Hive could not keep what Fontra leaves out of this Glyphs file (export "
        "flags, bracket layers, colors, metrics keys): the font was imported without it."
    )
    page = open_home(browser_and_url, "#project/uplustype/Mutator", settings())
    page.route(
        lambda url: "/import?" in url,
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"head": "a" * 40, "created": False,
                             "branch": {"name": "proof"}, "warnings": [warning]}),
        ),
    )
    import_panel(page)
    page.check(".import-font input[value=branch]")
    page.fill(".import-font input[name=branch]", "proof")
    page.set_input_files(
        ".import-font input[type=file]",
        files=[{"name": "Proof.glyphs", "mimeType": "text/plain", "buffer": b"{}"}],
    )
    page.click(".import-font button[type=submit]")
    page.wait_for_selector(".import-outcome a")
    assert page.inner_text(".import-outcome") == f"Imported into proof. {warning} Open the branch"
    assert page.errors == []
    page.close()


@pytest.mark.parametrize(
    "case",
    ["not an admin", "server says no", "follows a repository", "no font yet"],
)
def test_no_choice_where_an_import_into_a_branch_cannot_be(browser_and_url, case):  # noqa: F811
    if case == "not an admin":
        answers = settings(role="manager", can_import=False,
                           capabilities=["read", "edit", "export", "invite"])
    elif case == "server says no":
        answers = settings(can_import=False)
    elif case == "follows a repository":
        answers = settings(remote={
            "provider": "github", "repository": "example/Mutator", "branch": "main",
            "path": "", "format": "fontra", "status": "ok",
        })
        answers[f"GET {HIVE}/remote"] = [200, {}]
    else:
        answers = settings(font=False)
    page = open_home(browser_and_url, "#project/uplustype/Mutator", answers)
    if case == "not an admin":
        page.wait_for_selector("table.branches tr")
        assert page.query_selector(".import-font") is None
        assert page.query_selector("input[name=import-into]") is None
    else:
        text = import_panel(page)
        assert page.query_selector("input[name=import-into]") is None
        assert "Import into a new branch" not in text and CATCH_UP not in text
        assert "Replaces the project's font" in text
    assert page.errors == []
    page.close()
