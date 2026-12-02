"""Hive's home page (client/account/home.js) in a headless browser, against a
mocked hive-api. Skipped without Playwright."""

import json
import re

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

from test_account_js import CLIENT_DIR, MOCK, browser_and_url  # noqa: E402,F401

ME = {
    "username": "jeremie",
    "name": "Jérémie Hornus",
    "email": "jeremie@example.com",
    "avatar": None,
    "emailVerified": True,
    "staff": True,
}


def project(owner, name, role, description=""):
    return {
        "id": f"{owner}/{name}",
        "owner": owner,
        "name": name,
        "description": description,
        "role": role,
        "trashed": False,
        "capabilities": (
            ["read", "edit", "export", "invite", "administer"]
            if role == "admin"
            else ["read"]
        ),
    }


def answers():
    return {
        "GET /api/me": [200, {"user": ME}],
        "GET /api/hive/me": [
            200,
            {
                "user": {"username": "jeremie", "name": "Jérémie Hornus"},
                "accounts": True,
                "source": "hive-api",
            },
        ],
        "GET /api/invitations/mine": [
            200,
            {
                "invitations": [
                    {
                        "id": 3,
                        "project": "ana/Sketches",
                        "organization": None,
                        "role": "reviewer",
                        "invitedBy": {"username": "ana", "name": "Ana López"},
                    }
                ]
            },
        ],
        "POST /api/invitations/3/accept": [200, {"invitation": {}}],
        "GET /api/me/projects": [
            200,
            {
                "projects": [
                    project("jeremie", "Sketches", "admin", "Ideas"),
                    project("uplustype", "Mutator", "admin"),
                    project("uplustype", "Proofs", "observer"),
                ]
            },
        ],
        "GET /api/me/projects?trashed=true": [
            200,
            {"projects": [project("uplustype", "Old", "admin")]},
        ],
        "GET /api/me/organizations": [
            200,
            {
                "organizations": [
                    {"login": "uplustype", "name": "U+Type", "role": "owner"}
                ]
            },
        ],
        "POST /api/projects": [
            201,
            {"project": project("uplustype", "New-One", "admin")},
        ],
        "GET /api/orgs/uplustype": [
            200,
            {
                "organization": {
                    "login": "uplustype",
                    "name": "U+Type",
                    "baseRole": "designer",
                }
            },
        ],
        "GET /api/orgs/uplustype/members": [
            200,
            {
                "members": [
                    {
                        "username": "jeremie",
                        "name": "Jérémie Hornus",
                        "email": "j@x",
                        "role": "owner",
                    },
                    {
                        "username": "fabio",
                        "name": "Fabio Rossi",
                        "email": "f@x",
                        "role": "member",
                    },
                ],
                "canManage": True,
            },
        ],
        "GET /api/orgs/uplustype/invitations": [200, {"invitations": []}],
        "POST /api/orgs/uplustype/invitations": [201, {"invitation": {}}],
        "PATCH /api/orgs/uplustype/members/fabio": [200, {}],
        "PATCH /api/orgs/uplustype": [200, {"organization": {}}],
    }


def open_home(browser_and_url, hash="", extra=None, init=None):  # noqa: F811
    browser, base = browser_and_url
    page = browser.new_page()
    if init:
        page.add_init_script(init)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    data = answers()
    data.update(extra or {})
    html = (CLIENT_DIR / "account" / "home.html").read_text()
    html = html.replace("/hive/account/", "/account/").replace(
        "/hive/views/", "/views/"
    )
    html = html.replace(
        "<head>",
        "<head><script>" + MOCK + f"window.answers = {json.dumps(data)};"
        # The trash list: same path with ?trashed=true, answered by the mock's path only.
        + "</script>",
    )
    page.route(
        lambda url: "/home.html" in url,
        lambda route: route.fulfill(content_type="text/html", body=html),
    )
    page.route(
        lambda url: "/fontoverview.html" in url,
        lambda route: route.fulfill(
            content_type="text/html", body="<p>font overview</p>"
        ),
    )
    page.goto(f"{base}/home.html{hash}")
    page.errors = errors
    return page


def test_projects_and_invitations(browser_and_url):  # noqa: F811
    page = open_home(browser_and_url)
    page.wait_for_selector(".project-card")
    groups = page.evaluate(
        "[...document.querySelectorAll('main h3')].map(h => h.textContent)"
    )
    assert groups[:2] == ["Yours", "uplustype"]
    assert page.inner_text("details summary") == "Trash (1)"
    cards = page.evaluate(
        "[...document.querySelectorAll('.project-card')]"
        ".map(c => [c.dataset.project, c.getAttribute('href')])"
    )
    assert cards[0] == [
        "jeremie/Sketches",
        "/fontoverview.html?project=jeremie%2FSketches",
    ]
    assert page.inner_text("#invitations").startswith(
        "Ana López invited you to ana/Sketches as reviewer."
    )
    page.click("#invitations button")
    page.wait_for_function("calls.some(c => c.path === '/api/invitations/3/accept')")
    # The chip of hive-views sits in the bar.
    page.wait_for_selector(".home-bar .hive-chip")
    assert page.errors == []
    page.close()


SITE_LINKS = [
    ["What's new", "/changelog"],
    ["Blog", "/blog"],
    ["Features", "/features"],
    ["Pricing", "/pricing"],
    ["Your fonts stay yours", "/charter"],
]


def test_the_site_stays_within_reach(browser_and_url):  # noqa: F811
    """Once signed in: the site's whole footer on the sections of the home page,
    and a "Fontra Hive" section in the avatar's menu (same tab, not an editor)."""
    page = open_home(browser_and_url)
    page.wait_for_selector(".project-card")
    page.wait_for_selector(".home-bar .hive-chip")
    for hash in ("", "#orgs", "#profile"):
        page.evaluate(f"location.hash = '{hash}'")
        page.wait_for_selector(".site-foot .foot-grid")
        columns = page.evaluate(
            "[...document.querySelectorAll('.site-foot nav')].map(n => n.getAttribute('aria-label'))"
        )
        assert columns == ["Product", "Legal", "Open source"], hash
        product = page.evaluate(
            "[...document.querySelectorAll('.site-foot nav[aria-label=Product] a')].map(a => a.getAttribute('href'))"
        )
        assert "/blog" in product and "/changelog" in product, hash
        assert page.query_selector("footer.site-footer") is None
    page.click(".home-bar .hive-chip")
    page.wait_for_selector(".hive-menu .who")
    assert page.inner_text(".hive-menu .note") == "Fontra Hive"
    links = page.evaluate(
        "[...document.querySelectorAll('.hive-menu a')]"
        ".map(a => [a.textContent, a.getAttribute('href'), a.target])"
    )
    assert links == (
        [["My projects", "/", ""], ["Profile", "/#profile", ""]]
        + [[label, href, ""] for label, href in SITE_LINKS]
        + [["Sign out", "/hive/logout", ""]]
    )
    assert page.errors == []
    page.close()


def test_the_footer_on_a_phone_and_in_the_dark(browser_and_url):  # noqa: F811
    page = open_home(browser_and_url)
    page.set_viewport_size({"width": 390, "height": 800})
    page.wait_for_selector(".site-foot .foot-grid")
    result = page.evaluate("""() => {
      const grid = getComputedStyle(document.querySelector('.foot-grid'));
      const foot = getComputedStyle(document.querySelector('.site-foot'));
      return {
        columns: grid.gridTemplateColumns.split(' ').length,
        background: foot.backgroundColor,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      };
    }""")
    assert result["columns"] == 1  # under 420 px: one column
    assert result["background"] == "rgb(27, 27, 27)"  # the site's dark footer
    assert result["overflow"] <= 0  # no sideways scroll
    page.close()


def test_parse_hash(browser_and_url):  # noqa: F811
    page = open_home(browser_and_url)
    page.wait_for_selector(".project-card")
    result = page.evaluate("""async () => {
          const m = await import('/account/home.js');
          return ['', '#new', '#project/uplustype/Mutator%20Sans', '#orgs', '#org/uplustype',
                  '#profile', '#nonsense', '#project/uplustype/Mutator/comments',
                  '#project/uplustype/Mutator/comments/12',
                  '#project/uplustype/Mutator/comments/x'].map(m.parseHash);
        }""")
    assert result == [
        {"section": "projects"},
        {"section": "projects", "view": "new"},
        {"section": "projects", "view": "project", "project": "uplustype/Mutator Sans"},
        {"section": "orgs"},
        {"section": "orgs", "view": "org", "login": "uplustype"},
        {"section": "profile"},
        {"section": "projects"},
        {"section": "projects", "view": "comments", "project": "uplustype/Mutator"},
        {
            "section": "projects",
            "view": "comments",
            "project": "uplustype/Mutator",
            "issue": 12,
        },
        {"section": "projects"},
    ]
    page.close()


def test_new_project_then_open_it(browser_and_url):  # noqa: F811
    page = open_home(browser_and_url, "#new")
    page.wait_for_selector("form select[name=owner]")
    owners = page.evaluate(
        "[...document.querySelectorAll('select[name=owner] option')].map(o => o.value)"
    )
    assert owners == ["jeremie", "uplustype"]
    page.select_option("select[name=owner]", "uplustype")
    page.fill("input[name=name]", "New-One")
    page.fill("input[name=description]", "A test")
    # Importing without a file is refused before anything is created.
    page.check("input[value=font]")
    page.click("form button[type=submit]")
    page.wait_for_function(
        "document.querySelector('form .error').textContent.length > 0"
    )
    assert not page.evaluate("calls.some(c => c.path === '/api/projects')")
    page.check("input[value=empty]")
    page.click("form button[type=submit]")
    page.wait_for_url("**/fontoverview.html?project=uplustype%2FNew-One")
    page.close()


def test_organization_page(browser_and_url):  # noqa: F811
    page = open_home(browser_and_url, "#org/uplustype")
    page.wait_for_selector("table.people tr[data-username=fabio]")
    page.select_option("select[aria-label='Role of Fabio Rossi']", "owner")
    page.wait_for_function("calls.some(c => c.method === 'PATCH')")
    patch = page.evaluate("calls.find(c => c.method === 'PATCH')")
    assert patch["path"] == "/api/orgs/uplustype/members/fabio" and patch["body"] == {
        "role": "owner"
    }
    page.wait_for_selector("input[type=email]")
    page.fill("input[type=email]", "zoe@example.com")
    page.click("text=Send the invitation")
    page.wait_for_function(
        "calls.some(c => c.path === '/api/orgs/uplustype/invitations' && c.method === 'POST')"
    )
    # Settings: projects shared with members only.
    page.check("input[name=membersOnly]")
    page.click("text=Save")
    page.wait_for_function(
        "calls.some(c => c.path === '/api/orgs/uplustype' && c.method === 'PATCH')"
    )
    settings = page.evaluate(
        "calls.find(c => c.path === '/api/orgs/uplustype' && c.method === 'PATCH')"
    )
    assert settings["body"]["membersOnly"] is True
    invite = page.evaluate(
        "calls.find(c => c.path === '/api/orgs/uplustype/invitations' && c.method === 'POST')"
    )
    assert invite["body"] == {"email": "zoe@example.com", "role": "member"}
    assert page.errors == []
    page.close()


def test_a_designspace_alone_is_explained_before_anything_is_sent(browser_and_url):  # noqa: F811
    """The import says how to send a designspace (a .zip of the folder with
    its UFOs); a .designspace or a .ufo picked alone gets that answer at
    once — no project made, nothing uploaded."""
    page = open_home(browser_and_url, "#new")
    page.wait_for_selector("form select[name=owner]")
    hint = page.inner_text("label:has(input[type=file]) small")
    assert hint.startswith("Designspace: upload a .zip of the folder with its UFOs.")
    accept = page.get_attribute("input[type=file]", "accept")
    assert ".designspace" in accept and ".ufo" in accept
    page.select_option("select[name=owner]", "uplustype")
    page.fill("input[name=name]", "New-One")
    page.check("input[value=font]")
    for name, says in [
        ("MyFamily.designspace", "A .designspace needs its UFOs: upload a .zip of the folder that holds"),
        ("MyFamily-Bold.ufo", "A .ufo is a folder: upload a .zip of it."),
    ]:
        page.set_input_files(
            "input[type=file]",
            files=[{"name": name, "mimeType": "application/octet-stream", "buffer": b"<designspace/>"}],
        )
        # Said in red as soon as the file is chosen.
        assert says in page.inner_text(".font-problem")
        assert page.evaluate("getComputedStyle(document.querySelector('.font-problem')).color") == "rgb(241, 23, 89)"
        page.click("form button[type=submit]")
        page.wait_for_function(
            "(says) => document.querySelector('form .error').textContent.includes(says)", arg=says
        )
    assert not page.evaluate("calls.some(c => c.path === '/api/projects' || c.path.endsWith('/import'))")
    # A font that can be sent: the warning goes.
    page.set_input_files(
        "input[type=file]", files=[{"name": "MyFamily.zip", "mimeType": "application/zip", "buffer": b"PK"}]
    )
    assert page.inner_text(".font-problem") == "" and page.locator(".font-problem").is_hidden()
    assert page.errors == []
    page.close()


def test_a_failed_import_leaves_a_project_without_a_font(browser_and_url):  # noqa: F811
    """New project from a font, the import fails: the project page says so,
    offers to import again or start empty, and has no "Open" (which would
    make an empty font without saying anything)."""
    new_one = project("uplustype", "New-One", "admin")
    page = open_home(
        browser_and_url,
        "#new",
        {
            "GET /api/projects/uplustype/New-One": [200, {"project": new_one}],
            "GET /api/hive/projects/uplustype%2FNew-One/repository": [
                200,
                {"exists": False},
            ],
            "GET /api/hive/projects/uplustype%2FNew-One/head": [
                200,
                {"branch": "main", "head": "a" * 40},
            ],
        },
    )
    page.route(
        lambda url: url.endswith("/import"),
        lambda route: route.fulfill(status=500, body="PermissionError(13)"),
    )
    page.wait_for_selector("form select[name=owner]")
    page.select_option("select[name=owner]", "uplustype")
    page.fill("input[name=name]", "New-One")
    page.check("input[value=font]")
    page.set_input_files(
        "input[type=file]",
        files=[{"name": "font.zip", "mimeType": "application/zip", "buffer": b"PK"}],
    )
    page.click("form button[type=submit]")
    page.wait_for_selector(".no-font")
    assert "could not be imported: PermissionError(13)" in page.inner_text(".notice")
    assert "No font yet" in page.inner_text(".no-font")
    assert page.evaluate("[...document.querySelectorAll('h2 button')].length") == 0
    # Start with an empty font instead: the server makes it, then the editor opens.
    page.click(".no-font button")
    page.wait_for_url("**/fontoverview.html?project=uplustype%2FNew-One")
    assert page.errors == []
    page.close()


def test_a_project_with_its_font_can_be_opened(browser_and_url):  # noqa: F811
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
            "GET /api/hive/export-formats": [
                200,
                {
                    "formats": [
                        {"format": "fontra", "label": "Fontra package"},
                        {"format": "otf", "label": "OpenType (.otf)"},
                    ]
                },
            ],
            "GET /api/hive/projects/uplustype%2FMutator/export": [200, {"zip": 1}],
        },
    )
    page.wait_for_selector("h2 button")
    assert page.query_selector(".no-font") is None
    assert page.query_selector(".notice") is None
    # Download: one button per format the server offers.
    page.wait_for_selector(".downloads button")
    assert page.eval_on_selector_all(
        ".downloads button", "bs => bs.map(b => b.textContent)"
    ) == [
        "Fontra package",
        "OpenType (.otf)",
    ]
    page.click("text=OpenType (.otf)")
    page.wait_for_function("calls.some(c => c.path.endsWith('/export'))")
    assert page.errors == []
    page.close()


def test_empty_the_trash(browser_and_url):  # noqa: F811
    page = open_home(
        browser_and_url,
        extra={
            "DELETE /api/projects/uplustype/Old/permanently": [
                200,
                {"deleted": "uplustype/Old"},
            ],
            "POST /api/hive/sweep-deleted": [200, {"removed": []}],
        },
    )
    page.wait_for_selector(".project-card")
    page.click("details summary")
    page.on("dialog", lambda dialog: dialog.accept())
    page.click("text=Empty the trash")
    page.wait_for_function("calls.some(c => c.path === '/api/hive/sweep-deleted')")
    methods = page.evaluate(
        "calls.filter(c => c.path.includes('permanently') || c.path.includes('sweep'))"
        ".map(c => [c.method, c.path])"
    )
    assert methods == [
        ["DELETE", "/api/projects/uplustype/Old/permanently"],
        ["POST", "/api/hive/sweep-deleted"],
    ]
    assert page.errors == []
    page.close()


BRANCHES = {
    "default": "main",
    "you": "jeremie",
    "can": {"create": True, "delete": True, "merge": True},
    "branches": [
        {
            "name": "main",
            "isDefault": True,
            "ahead": 0,
            "behind": 0,
            "time": 1,
            "author": "Fabio Rossi",
            "createdBy": None,
            "open": False,
        },
        {
            "name": "bold",
            "isDefault": False,
            "ahead": 2,
            "behind": 0,
            "time": 1,
            "author": "Ana López",
            "createdBy": "ana",
            "createdByName": "Ana López",
            "open": False,
        },
        {
            "name": "wide",
            "isDefault": False,
            "ahead": 0,
            "behind": 1,
            "time": 1,
            "author": "Zoé",
            "createdBy": "zoe",
            "open": True,
        },
    ],
    "archived": [
        {
            "tag": "archive/light",
            "name": "light",
            "head": "a" * 40,
            "deleted": 1,
            "deletedBy": "Mona",
            "deletedByUsername": "mona",
            "createdBy": "ana",
            "ahead": 4,
        },
    ],
}


def test_project_branches(browser_and_url):  # noqa: F811
    hive = "/api/hive/projects/uplustype%2FMutator"
    page = open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        {
            "GET /api/projects/uplustype/Mutator": [
                200,
                {"project": project("uplustype", "Mutator", "admin")},
            ],
            f"GET {hive}/repository": [200, {"exists": True}],
            f"GET {hive}/branches": [200, BRANCHES],
            f"POST {hive}/branches": [200, {"branch": {"name": "x"}}],
            f"DELETE {hive}/branches": [200, {"deleted": "bold"}],
            f"POST {hive}/branches/restore": [200, {"branch": {"name": "light"}}],
            f"GET {hive}/merge-preview": [
                200,
                {
                    "from": "bold",
                    "into": "main",
                    "fromHead": "f",
                    "intoHead": "e",
                    "ahead": 2,
                    "behind": 0,
                    "upToDate": False,
                    "fastForward": True,
                    "changes": {"from": ["A"], "into": [], "files": []},
                    "merged": [],
                    "conflicts": [],
                    "canMerge": True,
                },
            ],
            f"POST {hive}/merge": [
                200,
                {
                    "from": "bold",
                    "into": "main",
                    "head": "1",
                    "fastForward": False,
                    "glyphs": ["A"],
                    "resolved": [],
                },
            ],
            "GET /api/hive/export-formats": [
                200,
                {"formats": [{"format": "fontra", "label": "Fontra package"}]},
            ],
            f"GET {hive}/export": [200, {"zip": 1}],
        },
    )
    page.on("dialog", lambda dialog: dialog.accept())
    page.wait_for_selector("table.branches tr")
    rows = page.eval_on_selector_all(
        "table.branches tr",
        """rows => rows.map(r => [r.dataset.branch, r.querySelector('small').textContent,
                 r.querySelector('a').getAttribute('href'),
                 r.querySelector('.danger') ? !r.querySelector('.danger').disabled : null])""",
    )
    assert [r[0] for r in rows] == ["main", "bold", "wide"]
    assert rows[1][1].startswith("2 ahead of main · changed ")
    assert rows[1][1].endswith("by Ana López · made by Ana López")
    assert [r[2] for r in rows] == [
        "/fontoverview.html?project=uplustype%2FMutator",
        "/fontoverview.html?project=uplustype%2FMutator%40bold",
        "/fontoverview.html?project=uplustype%2FMutator%40wide",
    ]
    # Not the default branch, not one someone has open.
    assert [r[3] for r in rows] == [None, True, False]

    # The page is drawn again after the deletion: wait for the new table, not
    # the old one (filling the old form raced with it, 21 Oct. 2026).
    page.evaluate("document.querySelector('table.branches').dataset.old = '1'")
    page.click("tr[data-branch='bold'] .danger")
    page.wait_for_function("calls.some(c => c.method === 'DELETE')")
    deleted = page.evaluate("calls.find(c => c.method === 'DELETE')")
    assert deleted["query"] == "?branch=bold"

    # A new branch, from the branch chosen.
    page.wait_for_selector("table.branches:not([data-old]) tr")
    page.fill("input[placeholder='e.g. bold-extension']", "ana/italic")
    page.select_option("select:not([aria-label])", "bold")
    page.click("text=Create")
    page.wait_for_function(
        "calls.some(c => c.method === 'POST' && c.path.endsWith('/branches'))"
    )
    post = page.evaluate(
        "calls.find(c => c.method === 'POST' && c.path.endsWith('/branches'))"
    )
    assert post["query"] == "?name=ana%2Fitalic&from=bold"

    # Merge a branch (managers): only those with something to merge.
    merges = page.eval_on_selector_all(
        "table.branches tr",
        "rows => rows.map(r => !![...r.querySelectorAll('button')]"
        ".find(b => b.textContent === 'Merge…'))",
    )
    assert merges == [False, True, False]
    page.click("tr[data-branch='bold'] >> text=Merge…")
    page.wait_for_selector(".hive-merge button.blue")
    page.click(".hive-merge button.blue")
    page.wait_for_selector("text=Merged: 1 glyph changed in main.")
    page.click(".hive-merge >> text=Close")

    # Deleted branches, folded; restored under their name.
    page.wait_for_selector("details.archived")
    assert not page.is_visible("tr[data-tag='archive/light']")
    page.click("details.archived summary")
    assert "4 changes not in main" in page.inner_text("tr[data-tag='archive/light']")
    # (Restoring reloads the section: mark what is there to wait for the new one.)
    download = "select[aria-label='Branch to download']"
    page.wait_for_selector(download)
    page.eval_on_selector(download, "select => (select.dataset.before = '1')")
    page.click("tr[data-tag='archive/light'] button")
    page.wait_for_selector(".hive-dialog input")
    page.click(".hive-dialog button.blue")
    page.wait_for_function("calls.some(c => c.path.endsWith('/restore'))")
    restore = page.evaluate("calls.find(c => c.path.endsWith('/restore'))")
    assert restore["query"] == "?tag=archive%2Flight&name=light"

    # Download: from the branch chosen.
    page.wait_for_selector(download + ":not([data-before])")
    page.select_option(download, "wide")
    page.click("text=Fontra package")
    page.wait_for_function("calls.some(c => c.path.endsWith('/export'))")
    export = page.evaluate("calls.find(c => c.path.endsWith('/export'))")
    # (Since 5601e12 the export carries a run id, so the Download panel can
    # follow the compiler's progress.)
    assert export["query"].startswith("?format=fontra&branch=wide&run=")
    assert re.fullmatch(r"[0-9a-f-]{36}", export["query"].rsplit("run=", 1)[1])
    assert page.errors == []
    page.close()


def comment(
    number, glyph, state="open", labels=(), assignee=None, text="Hm", branch="main"
):
    ana = {"username": "ana", "name": "Ana López"}
    return {
        "number": number,
        "glyph": glyph,
        "branch": branch,
        "state": state,
        "source": {"layer": "Bold", "name": "Bold", "location": {}},
        "point": {"x": 1, "y": 2},
        "commit": "c" * 40,
        "author": ana,
        "created": "2026-09-30T10:00:00Z",
        "resolved": (
            {"by": ana, "at": "2026-09-30T11:00:00Z"} if state == "resolved" else None
        ),
        "assignee": assignee,
        "labels": list(labels),
        "messages": [
            {
                "id": 1,
                "author": ana,
                "created": "2026-09-30T10:00:00Z",
                "edited": None,
                "text": text,
            }
        ],
    }


def test_project_comments(browser_and_url):  # noqa: F811
    hive = "/api/hive/projects/uplustype%2FMutator"
    jeremie = {"username": "jeremie", "name": "Jérémie Hornus"}
    comments = {
        "head": "h",
        "you": jeremie,
        "can": {
            "comment": True,
            "resolveAny": True,
            "organize": True,
            "moderate": True,
        },
        "members": [jeremie, {"username": "ana", "name": "Ana López"}],
        "issues": [
            comment(1, "A", labels=["curve"], assignee=jeremie, text="Stem too thin"),
            comment(2, "B", state="resolved"),
            comment(3, "A", labels=["spacing"], text="Too tight"),
        ],
    }
    extra = {
        "GET /api/projects/uplustype/Mutator": [
            200,
            {"project": project("uplustype", "Mutator", "admin")},
        ],
        f"GET {hive}/repository": [200, {"exists": True}],
        f"GET {hive}/branches": [200, BRANCHES],
        f"GET {hive}/comments": [200, comments],
        "GET /api/hive/export-formats": [200, {"formats": []}],
    }
    page = open_home(browser_and_url, "#project/uplustype/Mutator", extra)
    page.wait_for_selector(".comments-summary")
    assert page.text_content(".comments-summary .note") == (
        "2 open · 1 resolved · 1 assigned to you"
    )
    page.click(".comments-summary button")
    page.wait_for_selector("table.comments tr")
    numbers = lambda: page.eval_on_selector_all(  # noqa: E731
        "table.comments tr", "rows => rows.map(r => r.dataset.number)"
    )
    assert numbers() == ["3", "1"]  # open ones, newest first
    assert page.text_content("tr[data-number='1'] a button") == "Open glyph"
    href = page.get_attribute("tr[data-number='1'] a", "href")
    assert "editor.html?project=uplustype%2FMutator" in href and "hive-issue=1" in href
    page.select_option("[data-filter=label]", "curve")
    assert numbers() == ["1"]
    page.select_option("[data-filter=label]", "")
    page.select_option("[data-filter=person]", "me")
    page.select_option("[data-filter=role]", "assignee")
    assert numbers() == ["1"]
    page.select_option("[data-filter=person]", "")
    page.select_option("[data-filter=state]", "all")
    assert numbers() == ["3", "2", "1"]
    page.fill("[data-filter=q]", "tight")
    assert numbers() == ["3"]
    assert "1 of 3 comments" in page.text_content("main")
    page.close()


# A stand-in for Fontra's editor: Hive's first script (register.js) keeps the
# topic asked for in the tab's session storage and takes it out of the address.
EDITOR = """<!doctype html><html><head><script src="/views/register.js"></script>
<script>window.loadedAt = Date.now();</script></head><body>editor</body></html>"""


def comments_page(browser_and_url, init=None):  # noqa: F811
    hive = "/api/hive/projects/uplustype%2FMutator"
    comments = {
        "head": "h",
        "you": {"username": "jeremie", "name": "Jérémie Hornus"},
        "can": {"comment": True},
        "members": [],
        "issues": [comment(1, "A", text="Stem too thin"), comment(3, "B", text="Too tight")],
    }
    extra = {f"GET {hive}/comments": [200, comments]}
    page = open_home(browser_and_url, "#project/uplustype/Mutator/comments", extra, init)
    page.context.route(
        lambda url: "/editor.html" in url,
        lambda route: route.fulfill(content_type="text/html", body=EDITOR),
    )
    page.wait_for_selector("table.comments tr[data-number='1']")
    return page


def test_open_glyph_in_one_editor_tab_per_project(browser_and_url):  # noqa: F811
    page = comments_page(browser_and_url)
    link = "tr[data-number='1'] a"
    assert page.get_attribute(link, "target") == "hive-editor-uplustype/Mutator"
    with page.expect_popup() as popup:
        page.click(link)
    editor = popup.value
    editor.wait_for_load_state()
    pending = "JSON.parse(sessionStorage.getItem('hive.openIssue'))"
    assert editor.evaluate("window.name") == "hive-editor-uplustype/Mutator"
    assert editor.evaluate(pending) == {"project": "uplustype/Mutator", "number": "1"}
    assert "text=%22%2FA%22" in editor.url and "hive-issue" not in editor.url
    # The comments page stays; the next topic goes to the same editor tab,
    # which loads it like the first: its glyph, and the topic for the plug-in.
    first = editor.evaluate("window.loadedAt")
    page.click("tr[data-number='3'] a")
    editor.wait_for_function(f"window.loadedAt !== {first}")
    assert editor.evaluate(pending) == {"project": "uplustype/Mutator", "number": "3"}
    assert "text=%22%2FB%22" in editor.url
    assert len(page.context.pages) == 2
    assert page.url.endswith("#project/uplustype/Mutator/comments")
    assert page.errors == []
    page.close()


def test_a_long_comment_wraps_and_open_glyph_stays_in_the_frame(browser_and_url):  # noqa: F811
    """A long comment, and one long word: the text wraps in the room left;
    "Open glyph" keeps its width, on one line, inside the list's frame — at
    1280 px and on a phone; nothing makes the page scroll sideways (R-10)."""
    hive = "/api/hive/projects/uplustype%2FMutator"
    long = "The bowl is much too heavy next to the stems of the neighbouring letters. " * 4
    comments = {
        "head": "h",
        "you": {"username": "jeremie", "name": "Jérémie Hornus"},
        "can": {"comment": True},
        "members": [],
        "issues": [
            comment(1, "A", text="Stem too thin"),
            comment(2, "B", text=long, labels=["spacing"]),
            comment(3, "uni0041.ss01.a_very_long_glyph_name", text="x" * 160),
        ],
    }
    extra = {f"GET {hive}/comments": [200, comments]}
    page = open_home(browser_and_url, "#project/uplustype/Mutator/comments", extra)
    page.wait_for_selector("table.comments tr[data-number='3']")
    measure = """() => {
      const frame = document.querySelector('main .panel').getBoundingClientRect();
      const rows = [...document.querySelectorAll('table.comments tr')].map((tr) => {
        const button = tr.querySelector('td.open button');
        const range = document.createRange();
        range.selectNodeContents(button);
        const text = tr.querySelector('td.text span').getBoundingClientRect();
        return { n: tr.dataset.number, right: button.getBoundingClientRect().right,
                 lines: new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size,
                 width: button.getBoundingClientRect().width, textRight: text.right, textHeight: text.height };
      });
      return { frame: frame.right, page: document.documentElement.scrollWidth, view: innerWidth, rows };
    }"""
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 900})
        m = page.evaluate(measure)
        assert m["page"] <= m["view"], (width, m)
        widths = {round(r["width"]) for r in m["rows"]}
        assert len(widths) == 1, (width, m)  # every button as wide as the short comment's
        for row in m["rows"]:
            assert row["right"] <= m["frame"], (width, row)
            assert row["lines"] == 1, (width, row)  # "Open glyph", not "Open / glyph"
            assert row["textRight"] <= m["frame"], (width, row)
        tall = {r["n"]: r["textHeight"] for r in m["rows"]}
        assert tall["2"] > 2 * tall["1"] and tall["3"] > 2 * tall["1"], (width, tall)  # wrapped
    # A glyph's name cut short is in full in the cell's title.
    title = page.get_attribute("tr[data-number='3'] td.glyph", "title")
    assert title == "uni0041.ss01.a_very_long_glyph_name · Bold"
    assert page.errors == []
    page.close()


def font_comment(number, text="Is the name final?", title=None, state="open"):
    return {
        **comment(number, None, text=text, state=state),
        "source": None,
        "point": None,
        "title": title,
    }


def font_topics_page(browser_and_url, hash="", can=None, issues=None):  # noqa: F811
    hive = "/api/hive/projects/uplustype%2FMutator"
    issues = (
        issues
        if issues is not None
        else [
            comment(1, "A", text="Stem too thin"),
            font_comment(2, title="Family name"),
        ]
    )
    created = font_comment(3, text="New one", title="Fresh")
    data = {
        "head": "h",
        "you": {"username": "ana", "name": "Ana López"},
        "can": can if can is not None else {"comment": True, "resolveAny": True},
        "members": [],
        "issues": issues,
    }
    replied = {**issues[-1]} if issues else {}
    if issues:
        replied["messages"] = [
            *replied["messages"],
            {**replied["messages"][0], "id": 2, "text": "Yes, final"},
        ]
    extra = {
        f"GET {hive}/comments": [200, data],
        f"POST {hive}/comments": [200, {"head": "h2", "issue": created}],
        f"POST {hive}/comments/2/messages": [200, {"head": "h3", "issue": replied}],
    }
    page = open_home(
        browser_and_url, "#project/uplustype/Mutator/comments" + hash, extra
    )
    page.wait_for_selector("main h2")
    return page


CARD = (
    "document.querySelector('.hive-comments-overlay')"
    "?.shadowRoot.querySelector('.card')"
)


def test_a_font_topic_is_opened_from_the_comments_page(browser_and_url):  # noqa: F811
    page = font_topics_page(browser_and_url)
    page.click("button.new-topic")
    page.wait_for_function(f"{CARD}?.classList.contains('docked')")
    page.evaluate(
        f"""
        const card = {CARD};
        const title = card.querySelector('.title-input');
        title.value = 'Fresh';
        title.dispatchEvent(new Event('input'));
        const text = card.querySelector('textarea');
        text.value = 'New one';
        text.dispatchEvent(new Event('input'));
        card.querySelector('button.primary').click();
        """
    )
    page.wait_for_selector("tr[data-number='3'].font-topic")
    sent = page.evaluate("window.calls.filter(c => c.method === 'POST').at(-1)")
    assert sent["body"] == {"title": "Fresh", "text": "New one"}
    assert sent["path"].endswith("/comments")
    # It is then open, ready for a reply.
    page.wait_for_function(f"{CARD}?.dataset.number === '3'")
    assert page.errors == []
    page.close()


def test_a_font_topic_on_the_comments_page(browser_and_url):  # noqa: F811
    page = font_topics_page(browser_and_url)
    page.wait_for_selector("tr[data-number='2']")
    cell = page.text_content("tr[data-number='2'] td.glyph").strip()
    assert cell == "Font"
    assert page.query_selector("tr[data-number='2'] td.glyph .icon-typography")
    assert "Family name" in page.text_content("tr[data-number='2'] td.text")
    # No glyph to open: the thread opens here, and takes a reply.
    assert page.query_selector("tr[data-number='2'] a") is None
    page.click("tr[data-number='2'] button.open-topic")
    page.wait_for_function(f"{CARD}?.dataset.number === '2'")
    page.evaluate(
        f"""
        const card = {CARD};
        const text = card.querySelector('textarea');
        text.value = 'Yes, final';
        text.dispatchEvent(new Event('input'));
        card.querySelector('.compose button.primary').click();
        """
    )
    page.wait_for_function(f"{CARD}?.textContent.includes('Yes, final')")
    assert "1 reply" in page.text_content("tr[data-number='2'] td.text")
    # The page around the card still answers clicks: nothing covers its
    # buttons, and the card stays whole when the window narrows.
    page.click("tr[data-number='1'] td.text")
    page.click("button.new-topic")
    page.wait_for_function(f"{CARD}?.classList.contains('draft')")
    for width in (1000, 390):
        page.set_viewport_size({"width": width, "height": 700})
        box = page.evaluate(
            f"(() => {{ const b = {CARD}.getBoundingClientRect();"
            " return [b.left, b.right]; })()"
        )
        assert box[0] >= 0 and box[1] <= width
    assert page.errors == []
    page.close()


def test_the_font_icon_keeps_its_size_on_a_phone(browser_and_url):  # noqa: F811
    page = font_topics_page(browser_and_url)
    page.set_viewport_size({"width": 390, "height": 760})
    page.wait_for_selector("tr[data-number='2'] .icon-typography")
    size = page.evaluate(
        "document.querySelector('tr[data-number=\"2\"] .icon-typography')"
        ".getBoundingClientRect().width"
    )
    assert size < 30
    page.close()


def test_the_comments_page_filters_glyphs_and_font(browser_and_url):  # noqa: F811
    page = font_topics_page(browser_and_url)
    page.wait_for_selector("tr[data-number='2']")
    rows = (
        "[...document.querySelectorAll('table.comments tr')]"
        ".map(r => +r.dataset.number)"
    )
    assert page.evaluate(rows) == [2, 1]
    page.select_option("select[data-filter='scope']", "font")
    assert page.evaluate(rows) == [2]
    page.select_option("select[data-filter='scope']", "glyphs")
    assert page.evaluate(rows) == [1]
    page.select_option("select[data-filter='scope']", "")
    # The glyph filter has no empty entry for font topics, and picks glyphs.
    options = page.evaluate(
        "[...document.querySelector('select[data-filter=glyph]').options]"
        ".map(o => o.value)"
    )
    assert options == ["", "A"]
    assert page.errors == []
    page.close()


def test_a_link_opens_a_font_topic_on_the_comments_page(browser_and_url):  # noqa: F811
    page = font_topics_page(browser_and_url, "/2")
    page.wait_for_function(f"{CARD}?.dataset.number === '2'")
    assert "Family name" in page.evaluate(f"{CARD}.textContent")
    page.close()
    # A topic that is gone says so; a glyph's topic opens nothing here.
    page = font_topics_page(browser_and_url, "/9")
    page.wait_for_function(
        "document.querySelector('.hive-comments-overlay').shadowRoot"
        ".querySelector('.toast')?.textContent.includes('#9')"
    )
    page.close()
    page = font_topics_page(browser_and_url, "/1")
    page.wait_for_selector("tr[data-number='1']")
    assert page.evaluate(f"!{CARD}")
    assert page.errors == []
    page.close()


def test_links_between_topics_on_the_comments_page(browser_and_url):  # noqa: F811
    page = font_topics_page(
        browser_and_url,
        "/2",
        issues=[comment(1, "A", text="See #2"), font_comment(2, title="Family name")],
    )
    page.wait_for_function(f"{CARD}?.dataset.number === '2'")
    assert "mentioned in #2" not in page.text_content("tr[data-number='1'] td.text")
    assert "mentioned in #1" in page.text_content("tr[data-number='2'] td.text")
    # A glyph's topic is in the editor: its tab for the project.
    page.evaluate(
        f"""
        window.open = (url, name) => (window.opened = [url, name]);
        {CARD}.querySelector('.mentioned-in').click();
        """
    )
    opened = page.evaluate("window.opened")
    assert "hive-issue=1" in opened[0]
    assert opened[1] == "hive-editor-uplustype/Mutator"
    assert page.errors == []
    page.close()


def test_leaving_the_comments_page_while_it_loads(browser_and_url):  # noqa: F811
    """The answer arrives on another page: it must not put back a page whose
    card is gone, with buttons that do nothing."""
    page = open_home(browser_and_url, "#orgs")
    page.wait_for_selector("main h2")
    page.evaluate(
        """
        const original = window.fetch;
        window.fetch = async (url, options) => {
          if (String(url).endsWith('%2FMutator/comments')) {
            await new Promise((resolve) => (window.letItAnswer = resolve));
            return new Response(JSON.stringify({ issues: [], can: { comment: true } }));
          }
          return original(url, options);
        };
        location.hash = '#project/uplustype/Mutator/comments';
        """
    )
    page.wait_for_function("typeof window.letItAnswer === 'function'")
    page.evaluate("location.hash = '#profile'")
    page.wait_for_function("!document.querySelector('.hive-comments-overlay')")
    page.wait_for_selector("nav a.current[data-section='profile']")
    page.evaluate("window.letItAnswer()")
    page.wait_for_timeout(100)
    assert "— comments" not in page.text_content("main")
    assert page.errors == []
    page.close()


def test_leaving_the_comments_page_takes_the_card_away(browser_and_url):  # noqa: F811
    page = font_topics_page(browser_and_url, "/2")
    page.wait_for_function(f"{CARD}?.dataset.number === '2'")
    page.evaluate("location.hash = '#profile'")
    page.wait_for_function("!document.querySelector('.hive-comments-overlay')")
    assert page.errors == []
    page.close()


def test_who_sees_new_topic_on_the_comments_page(browser_and_url):  # noqa: F811
    page = font_topics_page(browser_and_url, can={"comment": False})
    page.wait_for_selector("tr[data-number='2']")
    assert page.query_selector("button.new-topic") is None
    page.close()


def test_a_project_without_comments_leads_to_font_topics(browser_and_url):  # noqa: F811
    page = font_topics_page(browser_and_url, issues=[])
    assert page.query_selector("button.new-topic")
    assert page.text_content("main p.note") == "0 of 0 comments"
    page.close()


def test_a_former_editor_tab_is_not_reused_for_the_editor(browser_and_url):  # noqa: F811
    """An editor tab that went to the home page (My projects) keeps its name
    across the visit: the page drops it, so that Open glyph opens a tab."""
    page = comments_page(
        browser_and_url, init="window.name = 'hive-editor-uplustype/Mutator';"
    )
    assert page.evaluate("window.name") == ""
    page.close()


def test_project_cards_count_open_comments(browser_and_url):  # noqa: F811
    summary = "GET /api/hive/projects/jeremie%2FSketches/comments/summary"
    page = open_home(browser_and_url, "", {summary: [200, {"open": 3, "resolved": 1}]})
    page.wait_for_selector("[data-comments='jeremie/Sketches']:not(:empty)")
    assert page.text_content("[data-comments='jeremie/Sketches']") == "3 open comments"
    page.click("[data-comments='jeremie/Sketches']")
    page.wait_for_function("location.hash === '#project/jeremie/Sketches/comments'")
    page.close()


@pytest.mark.parametrize(
    "counts, shown",
    [
        (
            {"open": 3, "resolved": 1, "font": {"open": 1, "resolved": 0}},
            "2 open comments · 1 font topic",
        ),
        (
            {"open": 2, "resolved": 0, "font": {"open": 2, "resolved": 0}},
            "2 font topics",
        ),
        (
            {"open": 1, "resolved": 0, "font": {"open": 0, "resolved": 0}},
            "1 open comment",
        ),
    ],
)
def test_project_cards_count_font_topics_apart(
    browser_and_url, counts, shown  # noqa: F811
):
    summary = "GET /api/hive/projects/jeremie%2FSketches/comments/summary"
    page = open_home(browser_and_url, "", {summary: [200, counts]})
    page.wait_for_selector("[data-comments='jeremie/Sketches']:not(:empty)")
    assert page.text_content("[data-comments='jeremie/Sketches']") == shown
    page.close()


def remote_project(role="admin"):
    p = project("uplustype", "Mutator", role)
    p["capabilities"] = {
        "admin": ["read", "edit", "branch", "merge", "export", "invite", "administer"],
        "designer": ["read", "edit", "branch"],
    }[role]
    return p


# As hive-api orders them: .fontra, designspaces, then UFOs.
GALIEN_FONTS = [
    "",
    "Sources/Galien.fontra",
    "Sources/Galien.designspace",
    "Sources/Extra/Galien-Display.ufo",
]


def remote_answers(role="admin", remote=None, github=None, status=None):
    hive = "/api/hive/projects/uplustype%2FMutator"
    answers = {
        "GET /api/projects/uplustype/Mutator": [200, {"project": remote_project(role)}],
        f"GET {hive}/repository": [200, {"exists": True}],
        f"GET {hive}/branches": [200, BRANCHES],
        "GET /api/projects/uplustype/Mutator/remote": [200, {"remote": remote}],
        "GET /api/github/status": [
            200,
            github
            or {
                "configured": True,
                "connected": False,
                "login": None,
                "installUrl": "https://github.com/apps/fontra-hive",
            },
        ],
        "GET /api/github/repositories": [
            200,
            {
                "login": "jhornus",
                "repositories": [
                    {
                        "fullName": "Uplus-Type/Galien",
                        "private": True,
                        "defaultBranch": "main",
                    },
                    {
                        "fullName": "Uplus-Type/Tosh",
                        "private": False,
                        "defaultBranch": "main",
                    },
                ],
            },
        ],
        "GET /api/github/repositories/Uplus-Type/Galien/fonts?branch=main": [
            200,
            {"branch": "main", "fonts": GALIEN_FONTS, "found": True},
        ],
        "GET /api/github/repositories/Uplus-Type/Tosh/fonts?branch=main": [
            200,
            {"branch": "main", "fonts": ["Sources/Tosh.designspace"], "found": True},
        ],
        "PUT /api/projects/uplustype/Mutator/remote": [200, {"remote": remote}],
        "DELETE /api/projects/uplustype/Mutator/remote": [200, {"remote": None}],
        f"GET {hive}/remote": [200, status or {}],
        f"POST {hive}/remote/pull": [
            200,
            {
                "branch": "upstream/main",
                "remoteHead": "a" * 40,
                "commit": "b" * 40,
                "glyphs": ["A"],
            },
        ],
        f"POST {hive}/remote/push": [
            200,
            {
                "pushed": True,
                "remoteHead": "c" * 40,
                "previous": "a" * 40,
                "files": ["src/A.ufo/glyphs/A_.glif"],
                "glyphs": ["A"],
                "skipped": ["font-data.json"],
            },
        ],
    }
    return answers


GALIEN = {
    "provider": "github",
    "url": "https://github.com/Uplus-Type/Galien.git",
    "repository": "Uplus-Type/Galien",
    "branch": "main",
    "path": "Sources/Galien.designspace",
    "format": "ufo",
    "status": "ok",
    "statusReason": None,
}


def test_remote_connect_github(browser_and_url):  # noqa: F811
    """GitHub opens in a tab of its own; this page updates when that tab says
    it is done, or when one comes back to it."""
    page = open_home(browser_and_url, "#project/uplustype/Mutator", remote_answers())
    page.wait_for_selector("text=Connect GitHub")
    page.evaluate(
        "() => { window.opened = [];"
        " window.open = (url) => { window.opened.push(String(url)); return {}; }; }"
    )
    page.click(".panel.remote button:text('Connect GitHub')")
    opened = page.evaluate("() => window.opened")
    assert len(opened) == 1
    assert opened[0].startswith("/api/github/connect?project=uplustype%2FMutator&next=")
    assert "%23project%2Fuplustype%2FMutator" in opened[0] and "tab=1" in opened[0]
    assert page.get_attribute(".panel.remote a", "href") == "/git"  # How it works
    link = page.get_attribute(".panel.remote a[href^='/api/github']", "href")
    assert "mode=authorize" in link  # "Already installed the app? Sign in to GitHub"
    # Back to this tab: it asks again.
    before = page.evaluate("calls.filter(c => c.path === '/api/github/status').length")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function(
        f"calls.filter(c => c.path === '/api/github/status').length > {before}"
    )
    # The GitHub tab says it is done.
    page.evaluate(
        "window.postMessage({hive: 'github', result: 'connected'}, location.origin)"
    )
    page.wait_for_selector("text=GitHub is connected")
    assert page.errors == []
    page.close()


def test_remote_choose_a_repository(browser_and_url):  # noqa: F811
    github = {
        "configured": True,
        "connected": True,
        "login": "jhornus",
        "installUrl": "https://github.com/apps/fontra-hive",
    }
    page = open_home(
        browser_and_url, "#project/uplustype/Mutator", remote_answers(github=github)
    )
    page.wait_for_selector("select[aria-label='Repository']")
    assert "Signed in to GitHub as jhornus" in page.inner_text(".panel.remote")
    menu = "select[aria-label='Font in the repository']"
    # The first repository's fonts, in hive-api's order, the first chosen.
    page.wait_for_selector(f"{menu}:not([disabled])")
    assert page.input_value("form input[placeholder^='the repository']") == "main"
    labels = page.eval_on_selector_all(
        f"{menu} option", "os => os.map(o => o.textContent)"
    )
    assert labels == [
        ".fontra package at the root (recommended)",
        "Sources/Galien.fontra (recommended)",
        "Sources/Galien.designspace (beta)",
        "Sources/Extra/Galien-Display.ufo (beta)",
        "Other path…",
    ]
    assert page.input_value(menu) == ""
    assert page.is_hidden("input[aria-label='Path of the font in the repository']")
    # Another repository: its default branch, its fonts.
    page.select_option("select[aria-label='Repository']", "Uplus-Type/Tosh")
    page.wait_for_function(
        "document.querySelector(\"select[aria-label='Font in the repository']\")"
        ".value === 'Sources/Tosh.designspace'"
    )
    page.click(".panel.remote form >> text=Connect this repository")
    page.wait_for_function("calls.some(c => c.method === 'PUT')")
    put = page.evaluate("calls.find(c => c.method === 'PUT')")
    assert put["body"] == {
        "repository": "Uplus-Type/Tosh",
        "branch": "main",
        "path": "Sources/Tosh.designspace",
    }
    assert page.errors == []
    page.close()


def test_remote_font_menu_choices(browser_and_url):  # noqa: F811
    """ "Other path…", a branch that does not exist, one without fonts, and
    GitHub to connect again."""
    github = {
        "configured": True,
        "connected": True,
        "login": "jhornus",
        "installUrl": "https://github.com/apps/fontra-hive",
    }
    answers = remote_answers(github=github)
    fonts = "GET /api/github/repositories/Uplus-Type/Galien/fonts"
    answers[f"{fonts}?branch=drafts"] = [
        200,
        {"branch": "drafts", "fonts": [], "found": False},
    ]
    answers[f"{fonts}?branch=empty"] = [
        200,
        {"branch": "empty", "fonts": [], "found": True},
    ]
    answers[f"{fonts}?branch=gone"] = [
        409,
        {"detail": "The GitHub connection expired: connect GitHub again."},
    ]
    page = open_home(browser_and_url, "#project/uplustype/Mutator", answers)
    menu = "select[aria-label='Font in the repository']"
    typed = "input[aria-label='Path of the font in the repository']"
    branch = "form input[placeholder^='the repository']"
    connect = ".panel.remote form button[type=submit]"
    page.wait_for_selector(f"{menu}:not([disabled])")
    # "Other path…" shows the text field, which is what is sent.
    page.select_option(menu, "*other*")
    assert page.is_visible(typed)
    page.fill(typed, "fonts/Galien-Italic.ufo")
    # A branch that does not exist: said in the menu, nothing to connect.
    page.fill(branch, "drafts")
    page.dispatch_event(branch, "change")
    page.wait_for_function(
        "document.querySelector(\"select[aria-label='Font in the repository']\")"
        ".textContent === 'No branch “drafts” in this repository'"
    )
    assert page.is_disabled(menu) and page.is_disabled(connect)
    assert page.is_hidden(typed)
    # A branch without fonts: the path is typed.
    page.fill(branch, "empty")
    page.dispatch_event(branch, "change")
    page.wait_for_selector("text=No font found in this branch")
    assert page.is_hidden(menu) and page.is_visible(typed)
    assert page.is_enabled(connect)
    # The font pushed meanwhile: "Look again", or back to this tab.
    answers_now = f"{fonts}?branch=empty"
    page.evaluate(
        "(key) => { window.answers[key] = [200, {branch: 'empty',"
        " fonts: ['Sources/HexaSerif.fontra'], found: true}]; }",
        answers_now,
    )
    page.click(".panel.remote a.look-again")
    page.wait_for_selector(f"{menu}:not([disabled])")
    assert page.input_value(menu) == "Sources/HexaSerif.fontra"
    page.evaluate(
        "(key) => { window.answers[key] = [200, {branch: 'empty',"
        " fonts: [], found: true}]; }",
        answers_now,
    )
    page.fill(branch, "main")
    page.dispatch_event(branch, "change")
    page.wait_for_selector(f"{menu}:not([disabled])")
    page.fill(branch, "empty")
    page.dispatch_event(branch, "change")
    page.wait_for_selector("text=No font found in this branch")
    page.evaluate(
        "(key) => { window.answers[key] = [200, {branch: 'empty',"
        " fonts: ['Sources/HexaSerif.fontra'], found: true}]; }",
        answers_now,
    )
    page.fill(typed, "")  # a path typed meanwhile is kept, not looked over
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_selector(f"{menu}:not([disabled])")
    # GitHub must be connected again: said, nothing to connect.
    page.fill(branch, "gone")
    page.dispatch_event(branch, "change")
    page.wait_for_selector("text=The GitHub connection expired")
    assert page.is_disabled(connect) and page.is_hidden(typed)
    # Back to main, then a typed path.
    page.fill(branch, "main")
    page.dispatch_event(branch, "change")
    page.wait_for_selector(f"{menu}:not([disabled])")
    page.select_option(menu, "*other*")
    page.fill(typed, "fonts/Galien-Italic.ufo")
    page.click(connect)
    page.wait_for_function("calls.some(c => c.method === 'PUT')")
    put = page.evaluate("calls.find(c => c.method === 'PUT')")
    assert put["body"] == {
        "repository": "Uplus-Type/Galien",
        "branch": "main",
        "path": "fonts/Galien-Italic.ufo",
    }
    assert page.errors == []
    page.close()


# Holds the answers to the paths given until window.release() (a slow server).
HOLD = """(paths) => {
  const fetchNow = window.fetch;
  const held = [];
  window.release = () => held.splice(0).forEach((go) => go());
  window.fetch = (url, options) => {
    const path = new URL(url, location.href).pathname;
    if (!paths.some((p) => path.endsWith(p))) return fetchNow(url, options);
    return new Promise((go) => held.push(go)).then(() => fetchNow(url, options));
  };
}"""


def test_remote_busy_while_connecting(browser_and_url):  # noqa: F811
    github = {
        "configured": True,
        "connected": True,
        "login": "jhornus",
        "installUrl": "https://github.com/apps/fontra-hive",
    }
    answers = remote_answers(github=github)
    answers["PUT /api/projects/uplustype/Mutator/remote"] = [
        400,
        {"detail": "No such branch."},
    ]
    page = open_home(browser_and_url, "#project/uplustype/Mutator", answers)
    page.wait_for_selector(
        "select[aria-label='Font in the repository']:not([disabled])"
    )
    page.evaluate(HOLD, ["/remote"])
    connect = ".panel.remote form button[type=submit]"
    page.click(connect)
    page.wait_for_selector(f"{connect}.busy >> text=Saving the connection…")
    assert page.is_disabled(connect)
    assert page.get_attribute(".panel.remote", "aria-busy") == "true"
    assert page.query_selector(f"{connect} .spinner") is not None
    page.evaluate("window.release()")
    # An error: the button as it was.
    page.wait_for_selector(".panel.remote form .error >> text=No such branch.")
    assert page.inner_text(connect) == "Connect this repository"
    assert page.is_enabled(connect)
    assert page.get_attribute(".panel.remote", "aria-busy") is None
    assert page.errors == []
    page.close()


def test_remote_busy_pull_and_push(browser_and_url):  # noqa: F811
    status = {
        "upstreamBranch": "upstream/main",
        "remoteMoved": False,
        "unmerged": False,
        "pending": ["glyphs/A^1.json"],
        "pendingCount": 1,
        "canPush": True,
    }
    answers = remote_answers(remote=GALIEN, status=status)
    hive = "/api/hive/projects/uplustype%2FMutator"
    answers[f"POST {hive}/remote/push"] = [
        409,
        {"error": "remote-moved", "message": "The repository moved: pull first."},
    ]
    page = open_home(browser_and_url, "#project/uplustype/Mutator", answers)
    page.wait_for_selector("text=1 file changed in Hive since the last sync.")
    page.evaluate(HOLD, ["/remote/push", "/remote/pull"])
    push = ".panel.remote button:has-text('Push to GitHub')"
    page.click(push)
    page.wait_for_selector("button.busy >> text=Pushing to GitHub…")
    assert page.is_disabled("button.busy")
    page.evaluate("window.release()")
    page.wait_for_selector("text=The repository moved: pull first.")
    assert page.is_enabled(push) and page.query_selector("button.busy") is None
    page.click(".panel.remote button:text('Pull')")
    page.wait_for_selector("button.busy >> text=Pulling…")
    page.evaluate("window.release()")
    page.wait_for_selector("text=Pulled into upstream/main (1 glyphs changed).")
    assert page.errors == []
    page.close()


def test_remote_status_merge_pull_push(browser_and_url):  # noqa: F811
    status = {
        "upstreamBranch": "upstream/main",
        "remoteMoved": False,
        "unmerged": False,
        "pending": ["font-data.json", "glyphs/A^1.json"],
        "pendingCount": 2,
        "canPush": True,
    }
    page = open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        remote_answers(remote=GALIEN, status=status),
    )
    page.on("dialog", lambda dialog: dialog.accept())
    page.wait_for_selector("text=2 files changed in Hive since the last sync.")
    text = page.inner_text(".panel.remote")
    assert "Uplus-Type/Galien" in text and "Sources/Galien.designspace" in text
    assert "Not sent to the repository: font-data.json." in text
    page.fill("input[aria-label='Commit message']", "Proofs")
    page.click("text=Push to GitHub")
    page.wait_for_function("calls.some(c => c.path.endsWith('/remote/push'))")
    push = page.evaluate("calls.find(c => c.path.endsWith('/remote/push'))")
    assert push["body"] == {"message": "Proofs"}
    page.wait_for_selector(
        "text=Pushed 1 file to Uplus-Type/Galien. Not sent: font-data.json."
    )
    page.click(".panel.remote >> text=Pull")
    page.wait_for_selector("text=Pulled into upstream/main (1 glyphs changed).")
    page.click(".panel.remote >> text=Disconnect")
    page.wait_for_function("calls.some(c => c.method === 'DELETE')")
    assert page.errors == []
    page.close()


def test_remote_unmerged_and_designer(browser_and_url):  # noqa: F811
    status = {
        "upstreamBranch": "upstream/main",
        "remoteMoved": False,
        "unmerged": True,
        "pending": [],
        "pendingCount": 0,
        "canPush": False,
    }
    page = open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        remote_answers(role="designer", remote=GALIEN, status=status),
    )
    page.wait_for_selector("text=not merged into main yet")
    text = page.inner_text(".panel.remote")
    assert "Merge upstream/main" not in text  # designers do not merge
    assert "Pull" in text and "Push" not in text and "Disconnect" not in text
    assert page.errors == []
    page.close()


def test_github_notice_after_the_trip(browser_and_url):  # noqa: F811
    page = open_home(
        browser_and_url,
        "?project=uplustype%2FMutator&github=requested#project/uplustype/Mutator",
        remote_answers(),
    )
    page.wait_for_selector("text=sent to an owner of the GitHub organization")
    assert "github=" not in page.url
    assert page.errors == []
    page.close()


def test_new_project_from_a_git_repository(browser_and_url):  # noqa: F811
    """New project "from a Git repository": its page, without a font, shows
    the Git repository panel first; connecting pulls the font at once."""
    new_one = project("uplustype", "New-One", "admin")
    new_one["capabilities"] = [
        "read",
        "edit",
        "branch",
        "merge",
        "export",
        "invite",
        "administer",
    ]
    hive = "/api/hive/projects/uplustype%2FNew-One"
    github = {
        "configured": True,
        "connected": True,
        "login": "jhornus",
        "installUrl": "https://github.com/apps/fontra-hive",
    }
    extra = remote_answers(github=github)
    extra.update(
        {
            "GET /api/projects/uplustype/New-One": [200, {"project": new_one}],
            f"GET {hive}/repository": [200, {"exists": False}],
            "GET /api/projects/uplustype/New-One/remote": [200, {"remote": None}],
            "PUT /api/projects/uplustype/New-One/remote": [200, {"remote": GALIEN}],
            f"POST {hive}/remote/pull": [
                200,
                {
                    "branch": "upstream/main",
                    "remoteHead": "a" * 40,
                    "commit": "b" * 40,
                    "glyphs": ["A", "B"],
                    "merged": "main",
                },
            ],
        }
    )
    page = open_home(browser_and_url, "#new", extra)
    page.wait_for_selector("form select[name=owner]")
    page.fill("input[name=name]", "New-One")
    page.check("input[value=git]")
    page.click("form button[type=submit]")
    page.wait_for_selector(".panel.remote select[aria-label='Repository']")
    assert "Connect the repository below" in page.inner_text(".notice")
    # Right under "No font yet", before People.
    titles = page.eval_on_selector_all(".panel h3", "hs => hs.map(h => h.textContent)")
    assert titles[:3] == ["No font yet", "Git repository", "People"]
    links = page.eval_on_selector_all(
        ".panel.remote a:not([href='/git'])",
        "as => as.map(a => a.getAttribute('href'))",
    )
    assert all(
        link.startswith("/api/github/connect?") for link in links
    )  # same tab, back here
    page.select_option(
        ".panel.remote select[aria-label='Font in the repository']",
        "Sources/Galien.designspace",
    )
    page.click(".panel.remote form >> text=Connect this repository")
    page.wait_for_function("calls.some(c => c.path.endsWith('/remote/pull'))")
    page.wait_for_selector("text=is now the project's (2 glyphs changed)")
    assert page.errors == []
    page.close()


def test_remote_fontra_repository_has_no_beta_note(browser_and_url):  # noqa: F811
    """A .fontra repository: no beta note, and nothing in its place."""
    hexa = dict(
        GALIEN,
        url="https://github.com/Uplus-Type/HexaSerif.git",
        repository="Uplus-Type/HexaSerif",
        path="Sources/HexaSerif.fontra",
        format="fontra",
    )
    status = {
        "upstreamBranch": "upstream/main",
        "remoteMoved": False,
        "unmerged": False,
        "pending": [],
        "pendingCount": 0,
        "canPush": True,
    }
    page = open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        remote_answers(remote=hexa, status=status),
    )
    page.wait_for_selector("text=Up to date.")
    text = page.inner_text(".panel.remote")
    assert "null" not in text and "beta" not in text
    assert page.errors == []
    page.close()


def guest_answers():
    return {
        "GET /api/me": [200, {"user": {**ME, "staff": False, "accountType": "guest"}}],
        "GET /api/me/projects?trashed=true": [200, {"projects": []}],
    }


def test_a_guest_sees_no_create_buttons(browser_and_url):  # noqa: F811
    page = open_home(browser_and_url, extra=guest_answers())
    page.wait_for_selector(".project-card")
    assert page.query_selector("a[href='#new']") is None
    assert "free guest account" in page.inner_text(".guest-note")
    page.evaluate("location.hash = '#new'")
    page.wait_for_selector("main .guest-note")
    assert page.query_selector("form select[name=owner]") is None
    page.evaluate("location.hash = '#orgs'")
    page.wait_for_function(
        "document.querySelector('main h2').textContent === 'Organizations'"
    )
    assert "New organization" not in page.inner_text("main")
    assert page.errors == []
    page.close()


def test_organization_page_new_addresses_as_guests(browser_and_url):  # noqa: F811
    members = answers()["GET /api/orgs/uplustype/members"]
    members[1]["inviteNew"] = ["member"]
    members[1]["members"][1]["guest"] = True
    page = open_home(
        browser_and_url, "#org/uplustype", {"GET /api/orgs/uplustype/members": members}
    )
    page.wait_for_selector("table.people tr[data-username=fabio]")
    assert "reviewer at most" in page.inner_text("tr[data-username=fabio]")
    # Someone limited there cannot be made owner: no role menu for them.
    assert page.query_selector("select[aria-label='Role of Fabio Rossi']") is None
    assert "opens a free account" in page.inner_text("main")
    assert page.errors == []
    page.close()


def test_plan_level_notices_and_billing_link(browser_and_url):  # noqa: F811
    me = {
        **ME,
        "staff": False,
        "level": "solo",
        "accountType": "full",
        "trial": {"endsAt": "2027-02-09T00:00:00+00:00", "daysLeft": 4},
        "notices": [
            {
                "code": "trial",
                "text": "Your free trial ends in 4 days.",
                "url": "/billing",
            }
        ],
        "billingUrl": "/billing",
    }
    page = open_home(browser_and_url, extra={"GET /api/me": [200, {"user": me}]})
    page.wait_for_selector(".project-card")
    assert page.inner_text("h2 .badge.level") == "Trial · 4 days left"
    assert "ends in 4 days" in page.inner_text(".plan-notice")
    assert page.get_attribute(".home-bar nav a[href='/billing']", "href") == "/billing"
    assert page.errors == []
    page.close()


def test_no_billing_link_while_there_is_none(browser_and_url):  # noqa: F811
    page = open_home(browser_and_url)
    page.wait_for_selector(".project-card")
    assert page.query_selector(".home-bar nav a[href='/billing']") is None
    assert page.query_selector(".badge.level") is None
    page.close()


def test_a_guest_owner_keeps_download_and_trash(browser_and_url):  # noqa: F811
    me = {
        **ME,
        "staff": False,
        "level": "guest",
        "accountType": "guest",
        "billingUrl": "/billing",
    }
    own = {
        **project("jeremie", "MySans", "admin"),
        "capabilities": ["administer", "comment", "export", "read"],
        "notice": {
            "code": "guest",
            "text": "You have a free guest account.",
            "url": "/billing",
        },
    }
    page = open_home(
        browser_and_url,
        "#project/jeremie/MySans",
        {
            "GET /api/me": [200, {"user": me}],
            "GET /api/projects/jeremie/MySans": [200, {"project": own}],
            "GET /api/hive/projects/jeremie%2FMySans/repository": [
                200,
                {"exists": True},
            ],
            "GET /api/hive/export-formats": [
                200,
                {"formats": [{"format": "fontra", "label": "Fontra package"}]},
            ],
        },
    )
    page.wait_for_selector(".downloads button")
    text = page.inner_text("main")
    assert "free guest account" in page.inner_text(".plan-notice")
    assert "Trash" in text  # the project's own trash panel
    assert "Import a font" not in text  # replacing the font is changing it
    assert page.errors == []
    page.close()


# --- the plan Free (hive-api from the opening of subscriptions) ----------------------

FREE_LIMIT_PROJECT = (
    "Free includes one project. Delete it for good, move it to an organization, "
    "or subscribe to Solo."
)


def free_me(**changes):
    me = {
        **ME,
        "staff": False,
        "level": "free",
        "accountType": "guest",  # the deprecated alias
        "ownPlan": False,
        "seatIn": [],
        "freeProject": None,
        "freeProjectToChoose": False,
        "trial": None,
        "billingUrl": "/billing",
        "notices": [
            {
                "code": "free",
                "text": "Your account is Free: create your project.",
                "url": "/billing",
            }
        ],
    }
    me.update(changes)
    return {"GET /api/me": [200, {"user": me}]}


def owner_choices(page):
    page.wait_for_selector("form select[name=owner]")
    return page.evaluate(
        "[...document.querySelectorAll('select[name=owner] option')].map(o => o.value)"
    )


def test_a_free_account_creates_its_one_project(browser_and_url):  # noqa: F811
    extra = free_me()
    extra["GET /api/auth/sessions"] = [200, {"sessions": []}]
    page = open_home(browser_and_url, extra=extra)
    page.wait_for_selector(".project-card")
    assert page.inner_text("h2 .badge.level") == "Free"
    assert page.query_selector(".guest-note") is None
    assert "create your project" in page.inner_text(".plan-notice")
    page.click("a[href='#new'] button")
    assert owner_choices(page) == ["jeremie", "uplustype"]
    assert "becomes your Free project" in page.inner_text("form")
    assert page.query_selector("form .free-note") is None
    # Free can create an organization (inert until someone takes Studio).
    page.evaluate("location.hash = '#orgs'")
    page.wait_for_function(
        "document.querySelector('main').innerText.includes('New organization')"
    )
    page.evaluate("location.hash = '#profile'")
    page.wait_for_function(
        "document.querySelector('main h2')?.textContent.startsWith('Profile')"
    )
    page.wait_for_selector("main h2 .badge.level")
    assert page.inner_text("main h2 .badge.level") == "Free"
    assert page.errors == []
    page.close()


def test_a_free_account_with_its_project(browser_and_url):  # noqa: F811
    extra = free_me(freeProject="jeremie/Sketches")
    page = open_home(browser_and_url, extra=extra)
    page.wait_for_selector(".project-card")
    assert page.query_selector("a[href='#new']") is None
    card = page.query_selector(".project-card[data-project='jeremie/Sketches']")
    assert card.query_selector(".badge.free-project").inner_text() == "Free project"
    other = page.query_selector(".project-card[data-project='uplustype/Mutator']")
    assert other.query_selector(".badge.free-project") is None
    # By the address: the organizations it owns only, and why.
    page.evaluate("location.hash = '#new'")
    assert owner_choices(page) == ["uplustype"]
    assert FREE_LIMIT_PROJECT in page.inner_text("form .free-note")
    assert page.get_attribute("form .free-note a", "href") == "/billing"
    page.close()
    # Without an organization: the note alone.
    extra["GET /api/me/organizations"] = [200, {"organizations": []}]
    page = open_home(browser_and_url, "#new", extra)
    page.wait_for_selector("main .free-note")
    assert page.query_selector("form select[name=owner]") is None
    assert FREE_LIMIT_PROJECT in page.inner_text("main .free-note")
    assert page.errors == []
    page.close()


def choose_answers():
    extra = free_me(
        freeProjectToChoose=True,
        notices=[
            {
                "code": "free",
                "text": "Your account is now Free: choose the project you keep editing.",
                "url": "/billing",
            }
        ],
    )
    extra["GET /api/me/projects"] = [
        200,
        {
            "projects": [
                project("jeremie", "Sketches", "admin", "Ideas"),
                project("jeremie", "Drafts", "admin"),
                project("uplustype", "Mutator", "admin"),
            ]
        },
    ]
    chosen = {
        **extra["GET /api/me"][1]["user"],
        "freeProject": "jeremie/Drafts",
        "freeProjectToChoose": False,
        "notices": [
            {
                "code": "free",
                "text": "Your account is Free: Drafts is the project you keep editing.",
                "url": "/billing",
            }
        ],
    }
    extra["POST /api/me/free-project"] = [200, {"user": chosen}]
    return extra


def test_a_free_account_chooses_its_project(browser_and_url):  # noqa: F811
    page = open_home(browser_and_url, extra=choose_answers())
    page.wait_for_selector(".free-chooser")
    assert page.query_selector("a[href='#new']") is None
    chooser = page.inner_text(".free-chooser")
    assert "choose the project you keep editing" in chooser
    # The notice is in the chooser, not twice.
    assert page.query_selector(".plan-notice") is None
    choices = page.evaluate(
        "[...document.querySelectorAll('.free-chooser input[type=radio]')].map(i => i.value)"
    )
    assert choices == ["jeremie/Sketches", "jeremie/Drafts"]  # its own only
    page.click(".free-chooser button[type=submit]")
    page.wait_for_function(
        "document.querySelector('.free-chooser .error').textContent.length > 0"
    )
    assert not page.evaluate("calls.some(c => c.path === '/api/me/free-project')")
    # A choice made once: the browser asks first; dismissed, nothing is sent.
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.check(".free-chooser input[value='jeremie/Drafts']")
    page.click(".free-chooser button[type=submit]")
    page.wait_for_timeout(100)
    assert not page.evaluate("calls.some(c => c.path === '/api/me/free-project')")
    messages = []

    def accept(dialog):
        messages.append(dialog.message)
        dialog.accept()

    page.once("dialog", accept)
    page.click(".free-chooser button[type=submit]")
    page.wait_for_function("!document.querySelector('.free-chooser')")
    assert "Keep editing Drafts?" in messages[0]
    post = page.evaluate("calls.find(c => c.path === '/api/me/free-project')")
    assert post["method"] == "POST" and post["body"] == {"project": "jeremie/Drafts"}
    page.wait_for_selector(".project-card[data-project='jeremie/Drafts'] .free-project")
    assert "Drafts is the project you keep editing" in page.inner_text(".plan-notice")
    assert page.errors == []
    page.close()


def test_a_free_account_to_choose_cannot_create_first(browser_and_url):  # noqa: F811
    extra = choose_answers()
    extra["GET /api/me/organizations"] = [200, {"organizations": []}]
    page = open_home(browser_and_url, "#new", extra)
    page.wait_for_selector("main .free-note")
    assert "choose the project you keep editing" in page.inner_text("main .free-note")
    page.click("main .free-note a[href='#']")
    page.wait_for_selector(".free-chooser")
    page.close()


def test_free_projects_all_in_the_trash(browser_and_url):  # noqa: F811
    extra = choose_answers()
    extra["GET /api/me/projects"] = [200, {"projects": []}]
    page = open_home(browser_and_url, extra=extra)
    page.wait_for_selector(".free-chooser")
    assert "restore the one you want" in page.inner_text(".free-chooser")
    assert page.query_selector(".free-chooser form") is None
    page.close()


def test_a_seat_only_free_outside_its_organization(browser_and_url):  # noqa: F811
    # A Studio seat counts in its organization only: outside it, Free.
    extra = free_me(level="studio", seatIn=["uplustype"], notices=[])
    page = open_home(browser_and_url, extra=extra)
    page.wait_for_selector(".project-card")
    assert page.inner_text("h2 .badge.level") == "Studio"
    page.click("a[href='#new'] button")
    assert owner_choices(page) == ["jeremie", "uplustype"]
    page.close()
    # Its Free project taken, and no organization of its own.
    extra = free_me(
        level="studio", seatIn=["uplustype"], notices=[], freeProject="jeremie/Sketches"
    )
    extra["GET /api/me/organizations"] = [
        200,
        {"organizations": [{"login": "uplustype", "name": "U+Type", "role": "member"}]},
    ]
    page = open_home(browser_and_url, "#new", extra)
    page.wait_for_selector("main .free-note.seat-note")
    note = page.inner_text("main .free-note")
    assert "Your Studio seat counts in uplustype only" in note
    assert FREE_LIMIT_PROJECT in note
    assert page.errors == []
    page.close()


def test_before_the_opening_nothing_changes(browser_and_url):  # noqa: F811
    # hive-api says guest or solo before subscriptions open; freeProject is
    # null and nothing is to choose, which must not offer a project to a guest.
    guest = free_me(level="guest", notices=[])
    page = open_home(browser_and_url, extra=guest)
    page.wait_for_selector(".project-card")
    assert page.query_selector("a[href='#new']") is None
    assert page.query_selector(".guest-note") is not None
    assert page.query_selector(".free-chooser") is None
    assert page.query_selector(".badge.free-project") is None
    page.close()
    solo = free_me(level="solo", accountType="full", ownPlan=True, notices=[])
    page = open_home(browser_and_url, "#new", solo)
    assert owner_choices(page) == ["jeremie", "uplustype"]
    assert "you, or an organization you own" in page.inner_text("form")
    assert page.errors == []
    page.close()


def test_the_terms_are_asked_before_anything_else(browser_and_url):  # noqa: F811
    terms = {
        "version": "2026-10-20",
        "url": "https://fontrahive.com/terms",
        "text": "Fontra Hive has new terms of use and sale.",
    }
    page = open_home(
        browser_and_url,
        "",
        {
            "GET /api/me": [200, {"user": {**ME, "termsToAccept": terms}}],
            "POST /api/me/accept-terms": [200, {"user": {**ME, "termsToAccept": None}}],
        },
    )
    page.wait_for_selector(".terms-panel")
    assert page.query_selector(".project-card") is None
    assert page.get_attribute(".terms-panel a", "href") == "https://fontrahive.com/terms#en"
    page.click(".terms-panel button[type=submit]")  # not ticked: refused here
    page.wait_for_function(
        "document.querySelector('.terms-panel .error').textContent.length > 0"
    )
    assert not page.evaluate("calls.some(c => c.path === '/api/me/accept-terms')")
    # The three boxes of the sign-up: one is not enough.
    page.check(".terms-panel input[name=accept]")
    page.click(".terms-panel button[type=submit]")
    page.wait_for_function(
        "document.querySelector('.terms-panel .error').textContent.includes('three')"
    )
    assert not page.evaluate("calls.some(c => c.path === '/api/me/accept-terms')")
    assert page.is_visible(".terms-panel a[href='/privacy']")
    page.check(".terms-panel input[name=privacy]")
    page.check(".terms-panel input[name=age]")
    page.click(".terms-panel button[type=submit]")
    page.wait_for_selector(".project-card")
    sent = page.evaluate("calls.find(c => c.path === '/api/me/accept-terms')")
    assert sent["body"] == {"version": "2026-10-20", "readPrivacy": True, "certifyAge": True}
    assert page.errors == []
    page.close()


def test_the_profile_lets_one_stop_emails(browser_and_url):  # noqa: F811
    me = {**ME, "emailPreferences": {"invitations": True, "news": True}}
    page = open_home(
        browser_and_url,
        "#profile",
        {
            "GET /api/me": [200, {"user": me}],
            "GET /api/auth/sessions": [200, {"sessions": []}],
            "PATCH /api/me": [200, {"user": me}],
        },
    )
    page.wait_for_selector(".emails-panel")
    assert page.is_checked(".emails-panel input[name=email-invitations]")
    assert page.is_checked(".emails-panel input[name=email-news]")
    page.uncheck(".emails-panel input[name=email-news]")
    page.click(".emails-panel button[type=submit]")
    page.wait_for_function("document.querySelector('.emails-panel .ok').textContent === 'Saved.'")
    sent = page.evaluate("calls.find(c => c.path === '/api/me' && c.method === 'PATCH')")
    assert sent["body"] == {"emailPreferences": {"invitations": True, "news": False}}
    assert page.errors == []
    page.close()


def test_an_import_refused_before_the_file_is_sent(browser_and_url):  # noqa: F811
    new_one = project("uplustype", "New-One", "admin")
    page = open_home(
        browser_and_url,
        "#new",
        {
            "GET /api/projects/uplustype/New-One": [200, {"project": new_one}],
            "GET /api/hive/projects/uplustype%2FNew-One/repository": [
                200,
                {"exists": False},
            ],
            # (fetch is mocked: the answer comes from here)
            "GET /api/hive/projects/uplustype%2FNew-One/import/check": [
                429,
                "Free includes 10 imports a day: try again tomorrow.",
            ],
        },
    )
    uploads = []
    page.route(
        lambda url: url.endswith("/import"),
        lambda route: (uploads.append(1), route.fulfill(status=200, body="{}")),
    )
    page.wait_for_selector("form select[name=owner]")
    page.select_option("select[name=owner]", "uplustype")
    page.fill("input[name=name]", "New-One")
    page.check("input[value=font]")
    page.set_input_files(
        "input[type=file]",
        files=[{"name": "font.zip", "mimeType": "application/zip", "buffer": b"PK"}],
    )
    page.click("form button[type=submit]")
    page.wait_for_selector(".no-font")
    assert "Free includes 10 imports a day" in page.inner_text(".notice")
    assert uploads == []
    assert page.errors == []
    page.close()


WRITERS = {
    "domains": [
        {
            "id": "fontsettings",
            "label": "Font settings",
            "who": "listed",
            "people": [{"username": "fabio", "name": "Fabio Rossi", "avatar": None}],
            "you": True,
        },
        {
            "id": "kerning",
            "label": "Kerning",
            "who": "managers",
            "people": [],
            "you": True,
        },
        {
            "id": "plugindata",
            "label": "Plug-in data",
            "who": "all",
            "people": [],
            "you": True,
        },
    ],
    "designers": [
        {"username": "ana", "name": "Ana López", "avatar": None},
        {"username": "fabio", "name": "Fabio Rossi", "avatar": None},
    ],
    "canChange": True,
}


def test_who_can_change_what_goes_beyond_the_glyph(browser_and_url):  # noqa: F811
    saved = {
        **WRITERS,
        "domains": [
            {**WRITERS["domains"][0], "people": []},
            {
                **WRITERS["domains"][1],
                "who": "listed",
                "people": [WRITERS["designers"][0]],
            },
            WRITERS["domains"][2],
        ],
    }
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
            "GET /api/projects/uplustype/Mutator/writers": [200, WRITERS],
            "PUT /api/projects/uplustype/Mutator/writers": [200, saved],
        },
    )
    page.wait_for_selector(".writers fieldset")
    panel = page.query_selector(".writers")
    assert panel.query_selector("h3").text_content() == (
        "Who can change what goes beyond the glyph"
    )
    legends = page.eval_on_selector_all(
        ".writers legend", "ls => ls.map(l => l.textContent)"
    )
    assert legends == ["Font settings", "Kerning", "Plug-in data"]
    checked = page.eval_on_selector_all(
        ".writers input[type=radio]:checked", "rs => rs.map(r => r.value)"
    )
    assert checked == ["listed", "managers", "all"]
    # "These people" shows the designers to tick, only where chosen.
    shown = page.eval_on_selector_all(
        ".writers .writers-people", "ps => ps.map(p => !p.hidden)"
    )
    assert shown == [True, False, False]
    ticked = page.eval_on_selector_all(
        "[data-domain=fontsettings] input[type=checkbox]",
        "cs => cs.map(c => [c.value, c.checked])",
    )
    assert ticked == [["ana", False], ["fabio", True]]
    # Untick Fabio, keep the kerning to Ana: one PUT with the three domains.
    page.click("[data-domain=fontsettings] input[value=fabio]")
    page.click("[data-domain=kerning] input[value=listed]")
    assert page.evaluate(
        "!document.querySelector('[data-domain=kerning] .writers-people').hidden"
    )
    page.click("[data-domain=kerning] input[value=ana]")
    page.click(".writers button")
    page.wait_for_selector(".writers .ok:not(:empty)")
    put = page.evaluate("calls.filter(c => c.method === 'PUT').map(c => c.body)")
    assert put == [
        {
            "fontsettings": {"who": "listed", "people": []},
            "kerning": {"who": "listed", "people": ["ana"]},
            "plugindata": {"who": "all"},
        }
    ]
    assert page.query_selector(".writers .ok").text_content() == "Saved."
    assert page.errors == []
    page.close()


def test_people_who_are_not_admins_see_the_settings_only(browser_and_url):  # noqa: F811
    page = open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        {
            "GET /api/projects/uplustype/Mutator": [
                200,
                {"project": project("uplustype", "Mutator", "observer")},
            ],
            "GET /api/hive/projects/uplustype%2FMutator/repository": [
                200,
                {"exists": True},
            ],
            "GET /api/projects/uplustype/Mutator/writers": [
                200,
                {**WRITERS, "canChange": False},
            ],
        },
    )
    page.wait_for_selector(".writers fieldset")
    assert page.query_selector(".writers button") is None
    assert page.eval_on_selector_all(
        ".writers input", "is => is.every(i => i.disabled)"
    )
    assert "Only the project's admins" in page.query_selector(".writers").text_content()
    assert page.errors == []
    page.close()


def test_an_older_hive_api_shows_no_section(browser_and_url):  # noqa: F811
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
        },
    )
    page.wait_for_selector("h2 button")
    page.wait_for_timeout(100)
    assert page.query_selector(".writers") is None
    assert page.errors == []
    page.close()


# --- the Download panel: a snapshot -----------------------------------------------------


def test_download_a_snapshot(browser_and_url):  # noqa: F811
    hive = "/api/hive/projects/uplustype%2FMutator"
    snapshot = {"name": "round-1", "title": "Round 1", "sha": "5" * 40, "author": "Mei",
                "time": 1795000000, "base": None, "changes": 3, "glyphs": []}
    page = open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        {
            "GET /api/projects/uplustype/Mutator": [
                200, {"project": project("uplustype", "Mutator", "admin")}],
            f"GET {hive}/repository": [200, {"exists": True}],
            f"GET {hive}/snapshots?branch=main": [
                200, {"branch": "main", "head": "6" * 40, "snapshots": [snapshot],
                      "pending": 0, "pendingAuthors": []}],
            "GET /api/hive/export-formats": [
                200, {"formats": [{"format": "fontra", "label": "Fontra package"}]}],
            f"GET {hive}/export": [200, {"zip": 1}],
        },
    )
    choice = "select[aria-label='Snapshot to download']"
    page.wait_for_selector(choice)
    assert page.eval_on_selector_all(
        choice + " option", "os => os.map(o => [o.value, o.textContent.split(' · ')[0]])"
    ) == [["", "None: the latest version"], ["round-1", "Round 1"]]
    page.select_option(choice, "round-1")
    page.click("text=Fontra package")
    page.wait_for_function("calls.some(c => c.path.endsWith('/export'))")
    export = page.evaluate("calls.find(c => c.path.endsWith('/export'))")
    assert export["query"].startswith("?format=fontra&ref=snapshot%2Fround-1&run=")
    assert page.errors == []
    page.close()
