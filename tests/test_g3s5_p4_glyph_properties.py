"""Lot g3-s5, point 4: the empty properties of a glyph in the GlyphsApp
panel show in grey what glyphsLib deduces of its name and its Unicode
(category, sub-category, script, production name, case, direction;
Jérémie's decision of 13 December 2026, 9 h 23); nothing is written until
another value is typed. Here the deduction (glyphdeduced.py), its route,
and the panel's pure functions (in Node); the panel in a browser:
test_g3s5_p4_glyph_properties_js.py."""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

CLIENT = pathlib.Path(__file__).parent.parent / "src" / "fontra_hive" / "client"
NODE = shutil.which("node")

SCRIPT = """
globalThis.HTMLElement = class {};
globalThis.customElements = { define() {}, get() {} };
const G = await import(process.argv[2]);
process.stdout.write(JSON.stringify({
  unicodes: [G.unicodesParameter([65, 0x1F600, -1, 1.5]), G.unicodesParameter(null)],
  deduced: [G.deducedText({ category: "Letter" }, "category"), G.deducedText({}, "case"), G.deducedText(null, "x")],
  put: [
    G.glyphPropertiesWithDeduced(null, "category", "Letter", { category: "Letter" }),
    G.glyphPropertiesWithDeduced(null, "category", " Letter ", { category: "Letter" }),
    G.glyphPropertiesWithDeduced(null, "category", "Number", { category: "Letter" }),
    G.glyphPropertiesWithDeduced({ category: "Number" }, "category", "Letter", { category: "Letter" }),
    G.glyphPropertiesWithDeduced(null, "case", "upper", {}),
  ],
}));
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_pure_functions_in_node(tmp_path):
    script = tmp_path / "run.mjs"
    script.write_text(SCRIPT, encoding="utf-8")
    done = subprocess.run(
        [NODE, str(script), (CLIENT / "plugin" / "glyphsapp.js").resolve().as_uri()],
        capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found["unicodes"] == ["0041,1F600", ""]
    assert found["deduced"] == ["Letter", "", ""]
    same, spaced, other, back, nothing = found["put"]
    assert same is None and spaced is None  # what GlyphsApp deduces: nothing written
    assert other == {"category": "Number"}
    assert back == {"category": "Letter"}  # a value written before: changed
    assert nothing == {"case": "upper"}


# --- the deduction, and its route ------------------------------------------------


def test_what_glyphslib_deduces():
    pytest.importorskip("glyphsLib")
    from fontra_hive.glyphdeduced import deduced, unicodes_of

    assert deduced("A", [0x41]) == {"category": "Letter", "script": "latin", "production": "A", "case": "upper"}
    assert deduced("a.sc")["case"] == "smallCaps" and deduced("a.sc")["script"] == "latin"
    assert deduced("alef-ar") == {"category": "Letter", "script": "arabic", "production": "uni0627", "direction": "RTL"}
    assert deduced("zero.tf")["subCategory"] == "Decimal Digit"
    assert deduced("", [0x628])["production"] == "uni0628"  # by its Unicode
    assert deduced("x" * 300) == {} and deduced(None) == {}
    assert unicodes_of([0x41, "u+00e9", "zz", True, -3]) == ["0041", "00E9"]


def test_the_route_answers_whoever_reads_the_project(tmp_path, fixture_fontra):
    pytest.importorskip("fontra")
    pytest.importorskip("glyphsLib")
    from aiohttp import web
    from aiohttp.test_utils import make_mocked_request

    from conftest import as_imported, run
    from fontra_hive.access import DevDirectory
    from fontra_hive.gitstore import GitRepoStore, Signature
    from fontra_hive.projectmanager import DEV_USER_COOKIE, DevHiveProjectManager

    users = {
        "users": {"rita": {"name": "Rita"}, "out": {"name": "Out"}},
        "organizations": {},
        "projects": {"Mutator": {"owner": "rita", "collaborators": {}}},
    }
    (tmp_path / "u.json").write_text(json.dumps(users), encoding="utf-8")
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Mutator.git")
    store.import_directory(as_imported(fixture_fontra), message="Import", author=Signature("I", "i@x"))
    store.close()
    manager = DevHiveProjectManager(root, directory=DevDirectory(tmp_path / "u.json"))

    def ask(user, query):
        req = make_mocked_request(
            "GET", f"/api/hive/projects/Mutator/glyph-deduced?{query}",
            headers={"Cookie": f"{DEV_USER_COOKIE}={user}"}, match_info={"name": "Mutator"},
        )

        async def go():
            try:
                return json.loads((await manager.glyphDeducedHandler(req)).body)
            except web.HTTPException as error:
                return error.status

        return run(go())

    assert ask("rita", "name=A&unicodes=0041")["deduced"]["case"] == "upper"
    assert ask("rita", "name=&unicodes=0627")["deduced"]["direction"] == "RTL"
    assert ask("out", "name=A") in (403, 404)
