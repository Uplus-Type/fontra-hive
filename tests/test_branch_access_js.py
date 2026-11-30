"""Who may write a branch, in the pages (R2d, session 1): the banner of a
branch the person may not write, the lock before a kept branch, "Who can
edit this branch…" in the pill's menu and on the home page, the project's
setting for its default branch, and the line of Share…. Skipped without
Playwright."""

import json

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

from test_home_js import open_home, project  # noqa: E402
from test_views_js import (  # noqa: E402,F401
    NOW,
    branch_data,
    browser_and_url,
    open_page,
)

PROTECTED = "main is protected on this project. Work on a branch."
ANAS = "This branch is Ana López's. Ask them to add you."
KEPT = [
    {"username": "ana", "name": "Ana López"},
    {"username": "fabio", "name": "Fabio Rossi"},
]


def kept_branches(current_can_edit=True, main_refusal=None, can_change=False):
    data = branch_data()
    main, bold, wide = data["branches"]["branches"]
    main.update(
        writers=None,
        canEdit=main_refusal is None,
        cannotEdit=main_refusal,
        canChangeWriters=False,
    )
    bold.update(
        writers=KEPT,
        canEdit=current_can_edit,
        cannotEdit=None if current_can_edit else ANAS,
        canChangeWriters=can_change,
        createdBy="ana",
        createdByName="Ana López",
    )
    wide.update(writers=None, canEdit=True, cannotEdit=None, canChangeWriters=False)
    return data


def designer_access():
    return {"access": {"role": "designer", "capabilities": ["read", "edit", "branch"]}}


# --- the banner ------------------------------------------------------------------------


def test_a_protected_main_says_so_with_new_branch(browser_and_url):
    page = open_page(
        browser_and_url,
        data={**kept_branches(main_refusal=PROTECTED), **designer_access()},
    )
    page.wait_for_selector(".hive-branch-banner")
    banner = page.query_selector(".hive-branch-banner")
    assert banner.query_selector(".message").text_content() == PROTECTED
    assert banner.query_selector(".hive-lock") is None  # main is not "kept"
    # New branch…: the dialog, starting from main.
    page.click(".hive-branch-banner .new-branch")
    page.wait_for_selector(".hive-dialog select")
    assert page.eval_on_selector(".hive-dialog select", "s => s.value") == "main"
    page.fill(".hive-dialog input", "fabio/try")
    # The page would go to the new branch: kept here, so that reading what
    # was sent does not race the navigation.
    page.evaluate("hive.gotoBranch = (branch) => (window.wentTo = branch)")
    page.click(".hive-dialog button.blue")
    page.wait_for_function("window.wentTo")
    post = page.evaluate(
        "calls.find(c => c.method === 'POST' && c.path.endsWith('/branches'))"
    )
    assert post["query"] == {"name": "fabio/try", "from": "main"}
    assert page.evaluate("window.wentTo") == "fabio/try"
    assert page.errors == []
    page.close()


def test_a_kept_branch_says_whose_it_is(browser_and_url):
    page = open_page(
        browser_and_url,
        project="Mutator@bold",
        data={**kept_branches(current_can_edit=False), **designer_access()},
    )
    page.wait_for_selector(".hive-branch-banner")
    assert page.inner_text(".hive-branch-banner .message") == ANAS
    assert page.query_selector(".hive-branch-banner .hive-lock") is not None
    page.click(".hive-branch-banner .new-branch")
    page.wait_for_selector(".hive-dialog select")
    assert page.eval_on_selector(".hive-dialog select", "s => s.value") == "bold"
    # Closed with its ×.
    page.keyboard.press("Escape")
    page.click(".hive-branch-banner .close")
    assert page.query_selector(".hive-branch-banner") is None
    assert page.errors == []
    page.close()


BRANCH_GETS = "calls.filter(c => c.method === 'GET' && c.path.endsWith('/branches')).length"
TAB_BACK = "document.dispatchEvent(new Event('visibilitychange'))"


def test_a_page_opened_read_only_says_when_it_may_write_again(browser_and_url):
    """R2d, correctifs 1: read-only is decided when the page opens. The page
    asks again when the tab comes back (and every minute); when the person
    may write again, the banner says so, with Reload, and nothing reloads
    by itself."""
    page = open_page(
        browser_and_url,
        data={**kept_branches(main_refusal=PROTECTED), **designer_access()},
    )
    page.wait_for_selector(".hive-branch-banner")
    page.evaluate("window.stayed = true")
    assert page.evaluate("hive.reopenWatch.every") == 60000
    # Still protected: asked, nothing changes.
    asked = page.evaluate(BRANCH_GETS)
    page.evaluate(TAB_BACK)
    page.wait_for_function(f"{BRANCH_GETS} === {asked + 1}")
    page.wait_for_timeout(100)
    assert page.inner_text(".hive-branch-banner .message") == PROTECTED
    # Back again at once: not asked twice within a few seconds.
    page.evaluate(TAB_BACK)
    page.wait_for_timeout(100)
    assert page.evaluate(BRANCH_GETS) == asked + 1
    # An admin opens main to all designers again.
    page.evaluate(
        """() => {
          const main = fake.branches.branches.find((b) => b.name === "main");
          Object.assign(main, { canEdit: true, cannotEdit: null });
          hive.reopenWatch.last = 0;
        }"""
    )
    page.evaluate(TAB_BACK)
    page.wait_for_selector(".hive-branch-banner.reopened")
    assert page.inner_text(".hive-branch-banner .message") == "You can edit main again."
    assert len(page.query_selector_all(".hive-branch-banner")) == 1
    assert page.evaluate("hive.reopenWatch") is None  # asked no more
    page.wait_for_timeout(300)
    assert page.evaluate("window.stayed") is True  # no reload by itself
    page.evaluate("hive.reloadPage = () => (window.reloaded = true)")
    page.click(".hive-branch-banner .reload")
    assert page.evaluate("window.reloaded") is True
    assert page.errors == []
    page.close()


def test_a_kept_branch_opened_to_the_person_says_so_too(browser_and_url):
    page = open_page(
        browser_and_url,
        project="Mutator@bold",
        data={**kept_branches(current_can_edit=False), **designer_access()},
    )
    page.wait_for_selector(".hive-branch-banner")
    # The banner closed with its ×: the news still comes.
    page.click(".hive-branch-banner .close")
    page.evaluate(
        """() => {
          const bold = fake.branches.branches.find((b) => b.name === "bold");
          Object.assign(bold, { canEdit: true, cannotEdit: null });
        }"""
    )
    page.evaluate("hive.reopenWatch.check()")
    page.wait_for_selector(".hive-branch-banner.reopened")
    assert page.inner_text(".hive-branch-banner .message") == "You can edit bold again."
    page.click(".hive-branch-banner .close")
    assert page.query_selector(".hive-branch-banner") is None
    assert page.errors == []
    page.close()


def test_no_watch_where_one_may_write(browser_and_url):
    page = open_page(browser_and_url, data={**kept_branches(), **designer_access()})
    page.wait_for_selector(".hive-branch span:nth-child(2)")
    page.wait_for_timeout(200)
    assert page.evaluate("hive.reopenWatch ?? null") is None
    page.close()


def test_no_banner_where_one_may_write_or_cannot_edit_anyway(browser_and_url):
    # May write: nothing to say.
    page = open_page(browser_and_url, data={**kept_branches(), **designer_access()})
    page.wait_for_selector(".hive-branch span:nth-child(2)")
    page.wait_for_timeout(200)
    assert page.query_selector(".hive-branch-banner") is None
    page.close()
    # An observer: "Read only" says it already.
    page = open_page(
        browser_and_url, role="observer", data=kept_branches(main_refusal=PROTECTED)
    )
    page.wait_for_selector(".hive-badge")
    page.wait_for_timeout(200)
    assert page.query_selector(".hive-branch-banner") is None
    page.close()


def test_the_banner_helper(browser_and_url):
    page = open_page(browser_and_url)
    seen = page.evaluate("""() => {
          const m = window.hiveModule;
          const edit = { capabilities: ["read", "edit"] };
          const say = (branch, access = edit) => {
            const b = m.branchBanner(branch, access, () => {});
            return b ? b.querySelector(".message").textContent : null;
          };
          return [
            say({ canEdit: false, cannotEdit: "main is protected on this project. Work on a branch." }),
            say({ canEdit: true, cannotEdit: null }),
            say({ canEdit: false, cannotEdit: "x" }, { capabilities: ["read"] }),
            say({ canEdit: false, cannotEdit: "read-only server" }),
            say({ canEdit: false, cannotEdit: "designer cannot edit" }),
            say({ name: "main" }),  // an older server: no canEdit
          ];
        }""")
    assert seen == [PROTECTED, None, None, None, None, None]
    page.close()


# --- the pill's menu --------------------------------------------------------------------


def test_the_lock_and_who_can_edit_this_branch(browser_and_url):
    data = kept_branches(can_change=True)
    page = open_page(browser_and_url, project="Mutator@bold", data=data)
    page.evaluate("""() => {
          const original = window.fetch;
          window.fetch = async (url, options = {}) => {
            const parsed = new URL(url, location.href);
            if (parsed.pathname.endsWith("/branches/writers")) {
              const method = options.method || "GET";
              calls.push({ path: parsed.pathname, method, query: parsed.search,
                           body: options.body ? JSON.parse(options.body) : null });
              return new Response(JSON.stringify({
                branch: "bold", createdBy: "ana", createdByName: "Ana López", you: "ana",
                writers: [{ username: "ana", name: "Ana López" }, { username: "fabio", name: "Fabio Rossi" }],
                canEdit: true, cannotEdit: null, canChangeWriters: true,
                people: [
                  { username: "ana", name: "Ana López" },
                  { username: "fabio", name: "Fabio Rossi" },
                  { username: "leo", name: "Leo Martin" },
                ],
              }));
            }
            return original(url, options);
          };
        }""")
    page.click(".hive-branch")
    page.wait_for_selector(".branch-row")
    locks = page.eval_on_selector_all(
        ".branch-row:not(.archived)",
        "rows => rows.map(r => r.querySelector('.hive-lock')?.title || null)",
    )
    assert locks == [None, "Only Ana López, Fabio Rossi can edit this branch", None]
    page.click("text=Who can edit this branch…")
    page.wait_for_selector(".hive-dialog .writers-choice")
    assert page.inner_text(".hive-dialog h3") == "Who can edit “bold”?"
    labels = page.eval_on_selector_all(
        ".hive-dialog .writers-choice label", "ls => ls.map(l => l.textContent)"
    )
    assert labels == ["Everyone who can edit this project", "Only me and these people"]
    assert page.eval_on_selector(".hive-dialog input[value=listed]", "r => r.checked")
    ticks = page.eval_on_selector_all(
        ".hive-dialog .writers-people input",
        "cs => cs.map(c => [c.value, c.checked])",
    )
    assert ticks == [["fabio", True], ["leo", False]]  # the maker is not a choice
    page.click(".hive-dialog input[value=leo]")
    page.click(".hive-dialog input[value=fabio]")
    page.click(".hive-dialog button.blue")
    page.wait_for_function("calls.some(c => c.method === 'PUT')")
    put = page.evaluate("calls.find(c => c.method === 'PUT')")
    assert put["query"] == "?branch=bold"
    assert put["body"] == {"writers": ["leo"]}
    # Open again to everyone.
    page.click(".hive-branch")
    page.click("text=Who can edit this branch…")
    page.wait_for_selector(".hive-dialog .writers-choice")
    page.click(".hive-dialog input[value=all]")
    assert page.eval_on_selector(".hive-dialog .writers-people", "p => p.hidden")
    page.click(".hive-dialog button.blue")
    page.wait_for_function("calls.filter(c => c.method === 'PUT').length === 2")
    assert page.evaluate("calls.filter(c => c.method === 'PUT')[1].body") == {
        "writers": None
    }
    assert page.errors == []
    page.close()


def test_no_who_can_edit_for_the_others_and_update_says_why(browser_and_url):
    page = open_page(
        browser_and_url,
        project="Mutator@bold",
        data=kept_branches(current_can_edit=False, can_change=False),
    )
    page.click(".hive-branch")
    page.wait_for_selector(".branch-row")
    text = page.inner_text(".hive-menu")
    assert "Who can edit this branch…" not in text
    update = page.query_selector("text=Update from main…")
    assert "disabled" in update.get_attribute("class")
    assert update.get_attribute("title") == ANAS
    page.close()


# --- Share… -------------------------------------------------------------------------------


def test_share_says_who_edits_main(browser_and_url):
    page = open_page(browser_and_url)
    page.evaluate("""() => {
          const original = window.fetch;
          window.fetch = async (url, options) => {
            const path = new URL(url, location.href).pathname;
            if (path.endsWith("/invitations")) {
              return new Response(JSON.stringify({ invitations: [] }));
            }
            if (path.endsWith("/writers")) {
              return new Response(JSON.stringify({
                domains: [
                  { id: "fontsettings", label: "Font settings", who: "all", people: [] },
                  { id: "kerning", label: "Kerning", who: "all", people: [] },
                  { id: "plugindata", label: "Plug-in data", who: "all", people: [] },
                ],
                defaultBranch: { id: "editdefault", label: "Editing main", branch: "main",
                                 who: "managers", people: [] },
                designers: [],
                canChange: false,
              }));
            }
            return original(url, options);
          };
        }""")
    page.evaluate("hiveModule.openShareDialog('uplustype/Mutator')")
    page.wait_for_selector(".hive-dialog .writers-line")
    assert page.inner_text(".hive-dialog .writers-line") == (
        "Editing main: managers and admins only. Beyond the glyph: Font settings: all"
        " designers · Kerning: all designers · Plug-in data: all designers."
        " See the project's settings"
    )
    page.close()


# --- the home page ------------------------------------------------------------------------

WRITERS = {
    "domains": [
        {"id": d, "label": label, "who": "all", "people": [], "you": True}
        for d, label in (
            ("fontsettings", "Font settings"),
            ("kerning", "Kerning"),
            ("plugindata", "Plug-in data"),
        )
    ],
    "defaultBranch": {
        "id": "editdefault",
        "label": "Editing main",
        "branch": "main",
        "who": "all",
        "people": [],
        "you": True,
    },
    "designers": [
        {"username": "ana", "name": "Ana López", "avatar": None},
        {"username": "fabio", "name": "Fabio Rossi", "avatar": None},
    ],
    "canChange": True,
}


def home_with_writers(browser_and_url, writers, role="admin", extra=None):
    saved = json.loads(json.dumps(writers))
    saved["defaultBranch"].update(who="listed", people=[writers["designers"][0]])
    return open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        {
            "GET /api/projects/uplustype/Mutator": [
                200,
                {"project": project("uplustype", "Mutator", role)},
            ],
            "GET /api/hive/projects/uplustype%2FMutator/repository": [
                200,
                {"exists": True},
            ],
            "GET /api/projects/uplustype/Mutator/writers": [200, writers],
            "PUT /api/projects/uplustype/Mutator/writers": [200, saved],
            **(extra or {}),
        },
    )


def test_who_can_edit_main_directly(browser_and_url):
    page = home_with_writers(browser_and_url, WRITERS)
    page.wait_for_selector(".default-branch fieldset")
    panel = page.query_selector(".default-branch")
    assert panel.query_selector("h3").text_content() == "Who can edit main directly"
    assert "merge into main" in panel.query_selector(".note").text_content()
    choices = page.eval_on_selector_all(
        ".default-branch .choices label", "ls => ls.map(l => l.textContent)"
    )
    assert choices == ["All designers", "Managers and admins only", "These people"]
    # It comes before the domains beyond the glyph, which keep their panel.
    titles = page.eval_on_selector_all(
        ".writers h3", "hs => hs.map(h => h.textContent)"
    )
    assert titles == [
        "Who can edit main directly",
        "Who can change what goes beyond the glyph",
    ]
    page.click(".default-branch input[value=listed]")
    page.click(".default-branch input[value=ana]")
    page.click(".default-branch button")
    page.wait_for_selector(".default-branch .ok:not(:empty)")
    put = page.evaluate("calls.filter(c => c.method === 'PUT').map(c => c.body)")
    assert put == [{"editdefault": {"who": "listed", "people": ["ana"]}}]
    ticked = page.eval_on_selector_all(
        ".default-branch input[type=checkbox]",
        "cs => cs.map(c => [c.value, c.checked])",
    )
    assert ticked == [["ana", True], ["fabio", False]]
    assert page.errors == []
    page.close()


def test_main_setting_read_only_for_the_others_and_absent_with_an_older_hive_api(
    browser_and_url,
):
    page = home_with_writers(
        browser_and_url, {**WRITERS, "canChange": False}, role="designer"
    )
    page.wait_for_selector(".default-branch fieldset")
    assert page.query_selector(".default-branch button") is None
    assert all(
        page.eval_on_selector_all(
            ".default-branch input", "is => is.map(i => i.disabled)"
        )
    )
    assert "Only the project's admins" in page.inner_text(".default-branch .note")
    page.close()
    older = {k: v for k, v in WRITERS.items() if k != "defaultBranch"}
    page = open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        {
            "GET /api/projects/uplustype/Mutator": [
                200,
                {"project": project("uplustype", "Mutator", "admin")},
            ],
            "GET /api/hive/projects/uplustype%2FMutator/repository": [
                200,
                {"exists": True},
            ],
            "GET /api/projects/uplustype/Mutator/writers": [200, older],
        },
    )
    page.wait_for_selector(".writers fieldset")
    assert page.query_selector(".default-branch") is None
    page.close()


def test_the_branches_panel_has_the_lock_and_who_can_edit(browser_and_url):
    hive = "/api/hive/projects/uplustype%2FMutator"
    data = kept_branches(can_change=True)["branches"]
    page = home_with_writers(
        browser_and_url,
        WRITERS,
        extra={
            f"GET {hive}/branches": [200, data],
            f"GET {hive}/branches/writers": [
                200,
                {
                    "branch": "bold",
                    "createdBy": "ana",
                    "createdByName": "Ana López",
                    "you": "jeremie",
                    "writers": KEPT,
                    "canEdit": True,
                    "cannotEdit": None,
                    "canChangeWriters": True,
                    "people": KEPT + [{"username": "leo", "name": "Leo Martin"}],
                },
            ],
        },
    )
    page.wait_for_selector("table.branches tr")
    rows = page.eval_on_selector_all(
        "table.branches tr",
        """rows => rows.map(r => [r.dataset.branch, !!r.querySelector('.hive-lock'),
                 [...r.querySelectorAll('button')].some(b => b.textContent === 'Who can edit…')])""",
    )
    assert rows == [
        ["main", False, False],
        ["bold", True, True],
        ["zoe/wide", False, False],
    ]
    page.click("tr[data-branch='bold'] >> text=Who can edit…")
    page.wait_for_selector(".hive-dialog .writers-choice")
    # A manager who did not make it: the maker's name.
    labels = page.eval_on_selector_all(
        ".hive-dialog .writers-choice label", "ls => ls.map(l => l.textContent)"
    )
    assert labels[1] == "Only Ana López and these people"
    assert page.errors == []
    page.close()


def test_fontras_lock_stays_before_the_name_off_the_default_branch(browser_and_url):
    from test_views_js import start_hive

    page = open_page(browser_and_url, project="Mutator@bold", data=kept_branches())
    # What Fontra writes for a read-only branch: its lock, then "Name · branch".
    page.evaluate("""document.getElementById('fontra-project-name').innerHTML =
             '<svg class="fontra-lock"></svg>Mutator · bold'""")
    start_hive(page)
    page.wait_for_function(
        "[...document.querySelectorAll('#fontra-project-name')].pop().textContent === 'Mutator'"
    )
    assert page.evaluate(
        "!![...document.querySelectorAll('#fontra-project-name')].pop().querySelector('svg.fontra-lock')"
    )
    page.close()
