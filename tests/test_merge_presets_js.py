"""The *Merge presets* sections of Hive's home page (R2d, session 3): a
project's (its presets, its organization's, Hive's own), an
organization's; New list preset…, replacing a list, renaming, deleting; the
lines of a list and what matched no glyph; read-only for whoever may not
change them. In a headless browser against a mocked hive-api and Fontra
server, as test_home_js.py. Skipped without Playwright. The lists are
generated."""

import base64

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

from test_account_js import browser_and_url  # noqa: E402,F401
from test_home_js import open_home, project  # noqa: E402

PROJECT_API = "/api/projects/uplustype/Mutator/merge-presets"
HIVE_API = "/api/hive/projects/uplustype%2FMutator/merge-presets"
ORG_API = "/api/orgs/uplustype/merge-presets"
LIST = "".join(chr(0x4E00 + i) + "\n" for i in range(3000)) + "".join(
    f"U+{0x9F00 + i:04X}\n" for i in range(12)
)
PERSON = {"username": "mei", "name": "Mei Chen", "avatar": None}


def file_entry(lines=3012, name="jis1.txt", version=1):
    return {
        "id": "f-jis",
        "name": name,
        "version": version,
        "sha256": "ab" * 32,
        "size": 24_048,
        "lines": lines,
        "updatedAt": "2026-11-30T12:00:00+00:00",
        "updatedBy": PERSON,
    }


def preset(pid, name, scope, selection, files=(), can_change=True, owner=None):
    return {
        "id": pid,
        "name": name,
        "scope": scope,
        "owner": owner or ("uplustype/Mutator" if scope == "project" else "uplustype"),
        "version": 1,
        "selection": {"version": 1, "exclude": [], "add": [], "remove": [], **selection},
        "files": list(files),
        "createdAt": "2026-11-30T12:00:00+00:00",
        "createdBy": PERSON,
        "updatedAt": "2026-11-30T12:00:00+00:00",
        "updatedBy": PERSON,
        "canChange": can_change,
    }


JIS = preset(
    "p-jis",
    "JIS 1",
    "project",
    {
        "include": [
            {"type": "list", "file": "f-jis"},
            {"type": "area", "area": "kerning", "of": "selectedGlyphs"},
        ]
    },
    files=[file_entry()],
)
ORG_PRESET = preset(
    "o-jis",
    "JIS 1 approved",
    "organization",
    {
        "include": [{"type": "glyphSet", "name": "JIS 1"}],
        "exclude": [{"type": "pattern", "pattern": "*.vert"}],
    },
)
BUILTINS = [
    {
        "id": "hive:kerning-only",
        "name": "Kerning only",
        "scope": "hive",
        "owner": "Hive",
        "version": 1,
        "selection": {"version": 1, "include": [{"type": "area", "area": "kerning"}]},
        "files": [],
        "inapplicable": [],
    }
]


def listing(can_change=True, org_owner=False, presets=None):
    found = presets if presets is not None else [dict(JIS, canChange=can_change), ORG_PRESET]
    return {
        "presets": [
            dict(p, canChange=can_change if p["scope"] == "project" else org_owner) for p in found
        ],
        "canChange": can_change,
        "organization": {"login": "uplustype", "name": "U+Type", "canChange": org_owner},
        "limits": {},
    }


def match(count=12):
    return {
        "preset": "p-jis",
        "branch": "main",
        "files": [
            {
                "id": "f-jis",
                "name": "jis1.txt",
                "version": 1,
                "lines": 3012,
                "entries": 3012,
                "glyphs": 3000,
                "unmatched": {
                    "count": count,
                    "entries": [f"U+{0x9F00 + i:04X}" for i in range(count)],
                },
            }
        ],
    }


def project_page(browser_and_url, role="manager", data=None, extra=None):  # noqa: F811
    capabilities = {
        "manager": ["read", "comment", "edit", "merge", "export", "invite"],
        "designer": ["read", "comment", "edit"],
        "admin": ["read", "comment", "edit", "merge", "export", "invite", "administer"],
    }[role]
    answers = {
        "GET /api/projects/uplustype/Mutator": [
            200,
            {"project": dict(project("uplustype", "Mutator", role), capabilities=capabilities)},
        ],
        "GET /api/hive/projects/uplustype%2FMutator/repository": [200, {"exists": True}],
        f"GET {PROJECT_API}": [200, data or listing(can_change=role != "designer")],
        f"GET {HIVE_API}": [200, {"presets": BUILTINS, "default": "main", "glyphSets": []}],
        f"GET {HIVE_API}/p-jis/match": [200, match()],
        **(extra or {}),
    }
    page = open_home(browser_and_url, "#project/uplustype/Mutator", answers)
    page.wait_for_selector(".merge-presets h3")
    return page


def rows(page):
    return page.eval_on_selector_all(
        ".merge-presets tr",
        """rs => rs.map(r => ({
            scope: r.dataset.scope,
            name: r.querySelector('.preset-name strong').textContent,
            words: r.querySelector('.preset-name small').textContent,
            label: r.querySelector('.badge').textContent,
            file: r.querySelector('.preset-file').textContent,
            buttons: [...r.querySelectorAll('button')].map(b => b.textContent),
            note: r.querySelector('.preset-actions small')?.textContent || null,
        }))""",
    )


def calls(page, method):
    return page.evaluate(f"calls.filter(c => c.method === '{method}')")


# --- a project's section ------------------------------------------------------------------


def test_a_projects_presets_with_its_organizations_and_hives(browser_and_url):  # noqa: F811
    page = project_page(browser_and_url)
    found = rows(page)
    assert [(r["scope"], r["name"], r["label"]) for r in found] == [
        ("project", "JIS 1", "This project"),
        ("organization", "JIS 1 approved", "U+Type"),
        ("hive", "Kerning only", "Hive"),
    ]
    assert found[0]["words"] == "The list jis1.txt, kerning of these glyphs."
    assert found[1]["words"] == "Glyph set JIS 1; except *.vert."
    assert found[2]["words"] == "Kerning."
    assert found[0]["file"].startswith("jis1.txt3,012 lines · 24 KB")
    assert found[0]["buttons"] == ["Rename", "Replace the list…", "Delete"]
    # The organization's: changed in its settings, by its owners.
    assert found[1]["buttons"] == [] and found[1]["note"] == "Kept by the organization's owners"
    assert found[2]["buttons"] == [] and found[2]["file"] == "Built into Hive"
    assert page.query_selector(".merge-presets .new-list-preset") is not None
    assert page.errors == []
    page.close()


def test_an_organizations_owner_is_sent_to_its_settings(browser_and_url):  # noqa: F811
    page = project_page(browser_and_url, role="admin", data=listing(org_owner=True))
    link = page.query_selector(".merge-presets tr[data-scope=organization] a")
    assert link.text_content() == "Change it in the organization's settings"
    assert link.get_attribute("href") == "#org/uplustype"
    page.close()


def test_new_list_preset_says_its_lines_and_what_matched_nothing(browser_and_url):  # noqa: F811
    created = {"preset": JIS}
    page = project_page(
        browser_and_url,
        data=listing(presets=[]),
        extra={
            f"POST {PROJECT_API}": [201, created],
            f"GET {HIVE_API}": [200, {"presets": []}],
        },
    )
    notes = page.eval_on_selector_all(".merge-presets p.note", "ps => ps.map(p => p.textContent)")
    assert "No preset for this project yet." in notes
    page.click(".merge-presets .new-list-preset summary")
    page.fill(".merge-presets .new-list-preset input:not([type=file])", " JIS 1 ")
    page.set_input_files(
        ".merge-presets .new-list-preset input[type=file]",
        {"name": "jis1.txt", "mimeType": "text/plain", "buffer": b"\xef\xbb\xbf" + LIST.encode()},
    )
    page.click(".merge-presets .new-list-preset button[type=submit]")
    page.wait_for_selector(".merge-presets .preset-message")
    assert page.inner_text(".merge-presets .preset-message") == (
        "Created JIS 1. jis1.txt: 3,012 lines, 12 matched no glyph in this project."
    )
    [post] = calls(page, "POST")
    assert post["path"] == PROJECT_API
    assert post["body"]["name"] == "JIS 1"
    assert post["body"]["file"]["name"] == "jis1.txt"
    # The file's bytes as they are, its BOM too: hive-api checks and takes it off.
    sent = base64.b64decode(post["body"]["file"]["content"])
    assert sent == b"\xef\xbb\xbf" + LIST.encode()
    # Which ones, as text.
    page.click(".merge-presets details.unmatched summary")
    entries = page.eval_on_selector_all(
        ".merge-presets details.unmatched li", "ls => ls.map(l => l.textContent)"
    )
    assert entries[:2] == ["U+9F00", "U+9F01"] and len(entries) == 12
    assert page.errors == []
    page.close()


def test_new_list_preset_has_hives_own_file_button(browser_and_url):  # noqa: F811
    # Jérémie, 30 Nov.: a general example for the name, and Hive's button in
    # place of the browser's file field (in the browser's language), with the
    # chosen file's name beside it, as text.
    page = project_page(browser_and_url, data=listing(presets=[]))
    page.click(".merge-presets .new-list-preset summary")
    form = ".merge-presets .new-list-preset"
    assert page.get_attribute(f"{form} input:not([type=file])", "placeholder") == (
        "e.g. Glyphs for round 2"
    )
    assert not page.is_visible(f"{form} input[type=file]")
    assert page.inner_text(f"{form} .file-choice button") == "Choose a .txt file…"
    assert page.inner_text(f"{form} .file-chosen") == "No file chosen"
    with page.expect_file_chooser() as chooser:
        page.click(f"{form} .file-choice button")
    trap = '<img src=x onerror="window.trapped=1">.txt'
    chooser.value.set_files({"name": trap, "mimeType": "text/plain", "buffer": b"A\n"})
    page.wait_for_function(
        "t => document.querySelector('.merge-presets .file-chosen').textContent === t", arg=trap
    )
    assert page.query_selector(f"{form} .file-chosen img") is None
    assert not page.evaluate("window.trapped")
    # The button does not send the form.
    assert calls(page, "POST") == []
    assert page.errors == []
    page.close()


def test_only_a_txt_list_and_1_mb_at_most_said_before_sending(browser_and_url):  # noqa: F811
    page = project_page(browser_and_url, data=listing(presets=[]))
    page.click(".merge-presets .new-list-preset summary")
    page.fill(".merge-presets .new-list-preset input:not([type=file])", "JIS 1")
    for name, data, words in (
        ("jis1.csv", b"A\n", "A list is a .txt file."),
        ("big.txt", b"A" * 1_000_001, "A list is 1 MB at most."),
    ):
        page.set_input_files(
            ".merge-presets .new-list-preset input[type=file]",
            {"name": name, "mimeType": "text/plain", "buffer": data},
        )
        page.click(".merge-presets .new-list-preset button[type=submit]")
        page.wait_for_function(
            "w => document.querySelector('.merge-presets .new-list-preset .error')"
            ".textContent === w",
            arg=words,
        )
    assert calls(page, "POST") == []
    page.close()


def test_replace_a_list_rename_delete(browser_and_url):  # noqa: F811
    path = f"{PROJECT_API}/p-jis"
    page = project_page(
        browser_and_url,
        extra={
            f"PUT {path}/files/f-jis": [200, {"preset": JIS}],
            f"PATCH {path}": [200, {"preset": dict(JIS, name="JIS level 1")}],
            f"DELETE {path}": [204, None],
        },
    )
    page.set_input_files(
        ".merge-presets tr[data-preset=p-jis] input[type=file]",
        {"name": "jis1-v2.txt", "mimeType": "text/plain", "buffer": LIST.encode()},
    )
    page.wait_for_selector(".merge-presets .preset-message")
    assert page.inner_text(".merge-presets .preset-message") == (
        "jis1.txt: 3,012 lines, 12 matched no glyph in this project."
    )
    [put] = calls(page, "PUT")
    assert put["path"] == f"{path}/files/f-jis"
    assert put["body"]["name"] == "jis1-v2.txt"
    assert base64.b64decode(put["body"]["content"]) == LIST.encode()

    page.click(".merge-presets tr[data-preset=p-jis] button:text('Rename')")
    page.fill(".merge-presets form.rename input", "JIS level 1")
    page.click(".merge-presets form.rename button[type=submit]")
    page.wait_for_function("calls.some(c => c.method === 'PATCH')")
    assert calls(page, "PATCH")[0]["body"] == {"name": "JIS level 1"}
    page.wait_for_selector(".merge-presets .preset-message:has-text('Renamed')")

    asked = []
    page.once("dialog", lambda dialog: (asked.append(dialog.message), dialog.accept()))
    page.click(".merge-presets tr[data-preset=p-jis] button:text('Delete')")
    page.wait_for_function("calls.some(c => c.method === 'DELETE')")
    assert asked and asked[0].startswith("Delete the preset JIS 1?")
    assert calls(page, "DELETE")[0]["path"] == path
    assert page.errors == []
    page.close()


def test_a_refusal_is_said(browser_and_url):  # noqa: F811
    page = project_page(
        browser_and_url,
        extra={
            f"PUT {PROJECT_API}/p-jis/files/f-jis": [
                422,
                {"detail": "This file is not UTF-8 text: save it as UTF-8 and try again."},
            ]
        },
    )
    page.set_input_files(
        ".merge-presets tr[data-preset=p-jis] input[type=file]",
        {"name": "latin.txt", "mimeType": "text/plain", "buffer": "Ça\n".encode("latin-1")},
    )
    page.wait_for_selector(".merge-presets .preset-problem")
    assert page.inner_text(".merge-presets .preset-problem").startswith("This file is not UTF-8")
    page.close()


def test_read_only_for_a_designer(browser_and_url):  # noqa: F811
    page = project_page(browser_and_url, role="designer")
    assert "Only the project's managers and admins change its presets." in page.inner_text(
        ".merge-presets p.note"
    )
    assert page.query_selector_all(".merge-presets button") == []
    assert page.query_selector(".merge-presets .new-list-preset") is None
    page.close()


def test_names_and_lists_are_text(browser_and_url):  # noqa: F811
    trap = '<img src=x onerror="window.trapped=1">'
    data = listing(
        presets=[
            dict(
                JIS,
                name=trap,
                files=[file_entry(name=trap + ".txt")],
                selection={"version": 1, "include": [{"type": "pattern", "pattern": trap}]},
            )
        ]
    )
    page = project_page(browser_and_url, data=data)
    assert page.query_selector(".merge-presets img") is None
    assert rows(page)[0]["name"] == trap
    assert page.evaluate("window.trapped") is None
    page.close()


def test_no_section_with_an_older_hive_api_or_without_merging(browser_and_url):  # noqa: F811
    page = open_home(
        browser_and_url,
        "#project/uplustype/Mutator",
        {
            "GET /api/projects/uplustype/Mutator": [
                200,
                {"project": project("uplustype", "Mutator", "admin")},
            ],
            "GET /api/hive/projects/uplustype%2FMutator/repository": [200, {"exists": True}],
            f"GET {PROJECT_API}": [404, {"detail": "Not Found"}],
        },
    )
    page.wait_for_selector("h2")
    page.wait_for_selector(".panel")
    page.wait_for_timeout(200)
    assert page.query_selector(".merge-presets") is None
    page.close()


# --- an organization's section ---------------------------------------------------------------

ORG_ANSWERS = {
    "GET /api/orgs/uplustype": [
        200,
        {"organization": {"login": "uplustype", "name": "U+Type", "baseRole": "designer"}},
    ],
}


def org_page(browser_and_url, owner=True, extra=None):  # noqa: F811
    data = {
        "presets": [
            dict(ORG_PRESET, canChange=owner),
            dict(JIS, scope="organization", owner="uplustype", canChange=owner),
        ],
        "canChange": owner,
        "organization": {"login": "uplustype", "name": "U+Type", "canChange": owner},
        "limits": {},
    }
    members = {
        "members": [
            {"username": "jeremie", "name": "Jérémie Hornus", "email": "j@x", "role": "owner"},
            {"username": "fabio", "name": "Fabio Rossi", "email": "f@x", "role": "member"},
        ],
        "canManage": owner,
    }
    answers = {
        **ORG_ANSWERS,
        "GET /api/orgs/uplustype/members": [200, members],
        f"GET {ORG_API}": [200, data],
        **(extra or {}),
    }
    page = open_home(browser_and_url, "#org/uplustype", answers)
    page.wait_for_selector(".merge-presets table.presets")
    return page


def test_an_organizations_presets_for_its_owners(browser_and_url):  # noqa: F811
    page = org_page(
        browser_and_url,
        extra={
            f"POST {ORG_API}": [201, {"preset": dict(JIS, scope="organization", owner="uplustype")}]
        },
    )
    found = rows(page)
    assert [(r["name"], r["label"]) for r in found] == [
        ("JIS 1 approved", "This organization"),
        ("JIS 1", "This organization"),
    ]
    assert found[0]["buttons"] == ["Rename", "Add a list…", "Delete"]
    assert "every project of the organization" in page.inner_text(".merge-presets p.note")
    page.click(".merge-presets .new-list-preset summary")
    page.fill(".merge-presets .new-list-preset input:not([type=file])", "JIS 1")
    page.set_input_files(
        ".merge-presets .new-list-preset input[type=file]",
        {"name": "jis1.txt", "mimeType": "text/plain", "buffer": LIST.encode()},
    )
    page.click(".merge-presets .new-list-preset button[type=submit]")
    page.wait_for_selector(".merge-presets .preset-message")
    # No project here: the lines only.
    assert (
        page.inner_text(".merge-presets .preset-message") == "Created JIS 1. jis1.txt: 3,012 lines."
    )
    assert [c["path"] for c in calls(page, "POST")] == [ORG_API]
    assert not page.evaluate("calls.some(c => c.path.includes('/match'))")
    assert page.errors == []
    page.close()


def test_an_organizations_presets_read_only_for_its_members(browser_and_url):  # noqa: F811
    page = org_page(browser_and_url, owner=False)
    assert "Only the organization's owners change its presets." in page.inner_text(
        ".merge-presets p.note"
    )
    assert page.query_selector_all(".merge-presets button") == []
    page.close()
