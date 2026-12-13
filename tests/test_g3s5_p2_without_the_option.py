"""Lot g3-s5, point 2: without the option GlyphsApp-compatible, the
behaviour before G3 (Jérémie's decisions of 13 December 2026; his answer of
11 h 18: the rules are then *Font settings*):

- a rule stays a rule: no rewriting to ``.BRACKET``, no glyph made, no
  bracket synchronised by the server, no refusal of GlyphsApp's (a rule of
  two sets of conditions is accepted);
- the rule processing is free, without guard nor confirmation;
- *Make it a bracket* is refused (the panel does not offer it);
- the ``.glyphs`` export writes the imported brackets as G2 did, and says
  that the rules made by hand are not written as brackets;
- Font info opens read-only for a designer without *Font settings*.

With the option, nothing changes from ``baa3a82``: a project imported from a
``.glyphs`` keeps G3's behaviour. Turning the option on or off changes no
other file of the font."""

from __future__ import annotations

import asyncio
import copy
import json
import pathlib
import shutil
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import make_mocked_request  # noqa: E402

from conftest import as_imported, run, set_glyphsapp_compatible  # noqa: E402
from g3corr_bench import Bench, rules_change  # noqa: E402
from test_g3corr2_rules import rule  # noqa: E402
from test_g3corr4_p1_bracket_rvrn import born_in_hive  # noqa: E402
from test_glyphs_export import export_to, imported  # noqa: E402

from fontra_hive import glyphscompat as gc  # noqa: E402
from fontra_hive import glyphsexport  # noqa: E402
from fontra_hive.access import DevDirectory, token_for  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import DEV_USER_COOKIE, DevHiveProjectManager  # noqa: E402

A1 = "A.BRACKET.varAlt01"
ME = Signature("Import", "import@example.com")


def born(tmp_path, **kwargs):
    """A font born in Hive (no Glyphs source): not GlyphsApp-compatible."""
    package = born_in_hive(tmp_path, **kwargs)
    shutil.rmtree(package / "hive" / "glyphs")
    return package


def two_sets(pairs):
    return {
        "name": "two",
        "conditionSets": [
            {"conditions": [{"name": "Weight", "minValue": 300, "maxValue": 400}]},
            {"conditions": [{"name": "Weight", "minValue": 700, "maxValue": 900}]},
        ],
        "substitutions": dict(pairs),
    }


def test_born_in_hive_a_pair_stays_a_pair_and_two_sets_are_accepted(tmp_path):
    package = born(tmp_path, extra=(("A", "A.alt"),))
    state = {}

    async def go():
        async with Bench(package) as b:
            assert not await b.handler._glyphsCompatible()
            now = copy.deepcopy(await b.rules())
            after = dict(
                now,
                rules=now["rules"]
                + [rule("mine", {"A": "A.alt"}, ("Weight", 500, None)), rule("", {"H": "H.new"}, ("Weight", 600, 900)), two_sets({"H": "A.alt"})],
            )
            # The rules are font settings: the designer (edit only) is refused.
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.edit(*rules_change(now, after))
            await b.edit(*rules_change(now, after), who=b.manager)
            state["rules"] = copy.deepcopy(await b.rules())
            state["glyphMap"] = await b.glyphMap()
            state["sent"] = list(b.manager.sent) + list(b.designer.sent)

    run(go())
    rules = state["rules"]["rules"]
    assert [r["name"] for r in rules] == ["mine", "", "two"]  # no BRACKET.* name
    assert rules[0]["substitutions"] == {"A": "A.alt"}
    assert rules[0]["conditionSets"][0]["conditions"][0]["maxValue"] is None  # as written
    assert rules[1]["substitutions"] == {"H": "H.new"}  # a name the font does not have
    assert len(rules[2]["conditionSets"]) == 2
    assert not [n for n in state["glyphMap"] if ".BRACKET." in n]
    assert state["rules"]["featureTags"] == ["rclt"]
    # Nothing derived by the server: the pages got the person's change only.
    for change in state["sent"]:
        assert ".BRACKET." not in json.dumps(change)


def test_without_the_option_the_rule_processing_is_free(tmp_path):
    package = born(tmp_path)

    async def go():
        async with Bench(package) as b:
            # A rule (and a bracket glyph left there, as after the option
            # was turned off): rvrn, then calt, without question.
            now = copy.deepcopy(await b.rules())
            after = dict(now, rules=[rule("BRACKET.Weight_500_900", {"A": "A.alt"}, ("Weight", 500, 900))])
            await b.edit(*rules_change(now, after), who=b.manager)
            for tags in (["rvrn"], ["calt"], []):
                before = copy.deepcopy(await b.rules())
                await b.edit(
                    {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", tags]},
                    {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", before["featureTags"]]},
                    who=b.manager,
                )
                assert (await b.rules())["featureTags"] == tags
            assert not b.manager.told  # no message, no question

    run(go())


def test_without_the_option_no_bracket_is_made_by_the_server(tmp_path):
    """Add bracket layer is not offered; a bracket glyph sent anyway is a
    glyph: no rule written for it, no refusal of GlyphsApp's."""
    package = born(tmp_path)

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(change, rollback)  # the designer: glyphs are edit
            assert name in await b.glyphMap()
            assert (await b.rules())["rules"] == [] and (await b.rules())["featureTags"] == ["rclt"]
            with pytest.raises(ReadOnlyError, match="not GlyphsApp-compatible"):
                await b.handler.hiveMakeItABracket(0, "A", "A.alt", connection=b.manager)

    run(go())


def test_a_project_imported_from_a_glyphs_keeps_g3(tmp_path):
    """With the option (the import's), a pair is a bracket, the guards hold."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            assert await b.handler._glyphsCompatible()
            now = copy.deepcopy(await b.rules())
            after = dict(now, rules=now["rules"] + [rule("", {"A": "A.new"}, ("Weight", 500, 600))])
            await b.edit(*rules_change(now, after))  # the designer: rules are drawing
            assert A1 in await b.glyphMap()
            now = copy.deepcopy(await b.rules())
            after = dict(now, rules=now["rules"] + [two_sets({"H": "H.new"})])
            with pytest.raises(ReadOnlyError, match="2 sets of conditions"):
                await b.edit(*rules_change(now, after), who=b.manager)

    run(go())


def test_the_option_set_by_hand_on_a_font_born_in_hive_gives_g3(tmp_path):
    package = born(tmp_path)
    gc.stamp_package(package, True)

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(change, rollback, who=b.manager)
            return await b.pairs()

    assert run(go())["A"][0][0] == A1


# --- the export ---------------------------------------------------------------------


def test_the_export_without_the_option_writes_as_g2_and_says_the_hand_rules(tmp_path):
    """HiveTest imported, the option turned off: its bracket (dollar) goes
    back as it came; a rule made by hand is said, without Make it a bracket;
    the rule processing is not written into the file (G2)."""
    package = imported(tmp_path / "p")
    gc.stamp_package(package, False)

    async def go():
        from fontra.backends import getFileSystemBackend
        from fontra.core.classes import ConditionalSubstitutions, structure, unstructure

        backend = getFileSystemBackend(package)
        try:
            subs = unstructure(await backend.getConditionalSubstitutions())
            subs["rules"].append(rule("testrule", {"A": "A.alt"}, ("Weight", 650, 900)))
            subs["featureTags"] = ["rclt"]
            await backend.putConditionalSubstitutions(structure(subs, ConditionalSubstitutions))
        finally:
            await backend.aclose()

    run(go())
    out = tmp_path / "off.glyphs"
    report = export_to(package, out)
    said = [p for p in report.problems if p.startswith("rule testrule")]
    assert said and "not written into the .glyphs as bracket layers" in said[0]
    assert "Make it a bracket" not in said[0] and "GlyphsApp-compatible" in said[0]
    assert not [p for p in report.problems if p.startswith("rules: ")]  # no rvrn said
    text = out.read_text("utf-8")
    assert "Feature for Feature Variations" not in text
    assert text.count("axisRules") >= 1  # dollar's bracket layers, as imported
    # The same font with the option: the rule processing is said, as in G3.
    gc.stamp_package(package, True)
    report = export_to(package, tmp_path / "on.glyphs")
    assert [p for p in report.problems if p.startswith("rules: written with rvrn")]
    assert [p for p in report.problems if "Make it a bracket" in p]


def test_hand_rules_said_pure():
    from types import SimpleNamespace

    rules = [SimpleNamespace(name="r", substitutions={"A": "A.alt"})]
    on = glyphsexport.hand_rules_said(rules, {"A", "A.alt"})
    off = glyphsexport.hand_rules_said(rules, {"A", "A.alt"}, compatible=False)
    assert "Make it a bracket" in on[0] and "Make it a bracket" not in off[0]


# --- toggling it, Font info, the access route ---------------------------------------

USERS = {
    "users": {"jeremie": {"name": "Jérémie"}, "ana": {"name": "Ana"}, "fabio": {"name": "Fabio"}},
    "organizations": {
        "uplustype": {"name": "U+Type", "members": {"jeremie": "owner", "ana": "member", "fabio": "member"}, "base_role": "designer"}
    },
    "projects": {"Mutator": {"owner": "uplustype", "writers": {"fontsettings": ["fabio"]}}},
}


@pytest.fixture
def manager(tmp_path, fixture_fontra):
    path = tmp_path / "hive-dev-users.json"
    path.write_text(json.dumps(USERS), encoding="utf-8")
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Mutator.git")
    store.import_directory(as_imported(fixture_fontra), message="Import", author=ME)
    store.create_branch("draft", "main")
    store.close()
    return DevHiveProjectManager(root, directory=DevDirectory(path), commitDelay=0.05)


def request(user, path, method="GET", body=None):
    req = make_mocked_request(
        method, path, headers={"Cookie": f"{DEV_USER_COOKIE}={user}"}, match_info={"name": "Mutator"}
    )

    async def as_json(*args, **kwargs):
        return body

    req.json = as_json
    return req


def tree(manager, branch):
    store = GitRepoStore.open(manager.rootPath / "Mutator.git")
    try:
        head = store.head(branch)
        return {p: store.read_blob(s) for p, s in store.list_tree(head).items()}
    finally:
        store.close()


def test_turning_it_on_and_off_changes_no_other_file_of_the_font(manager):
    before = {b: tree(manager, b) for b in ("main", "draft")}
    path = "/api/hive/projects/Mutator/glyphsapp-compatible"

    async def go():
        handler = await manager.getRemoteSubject("Mutator", token_for("ana"))
        for on in (True, False, True):
            response = await manager.glyphsCompatibleHandler(request("jeremie", path, "PUT", {"on": on}))
            assert json.loads(response.body)["on"] is on
            await handler.finishWriting()
        await manager.aclose()

    run(go())
    for branch, files in before.items():
        after = tree(manager, branch)
        assert set(after) == set(files)
        for name, data in files.items():
            if name == gc.FONT_DATA:
                assert gc.font_data_with(after[name], False) == data, branch  # the option only
            else:
                assert after[name] == data, (branch, name)
        assert gc.kept(gc.custom_data_of(after[gc.FONT_DATA])) is True


def fontinfo(user):
    return make_mocked_request(
        "GET", "/fontinfo.html?project=Mutator", headers={"Cookie": f"{DEV_USER_COOKIE}={user}"}
    )


async def opens(manager, user):
    try:
        await manager.viewHandler(fontinfo(user), view="fontinfo")
    except web.HTTPFound as moved:
        return moved.location
    except web.HTTPNotFound:
        return "page"  # no Fontra client built here: not redirected
    return "page"


def test_font_info_opens_read_only_without_the_option(manager):
    async def go():
        off = await opens(manager, "ana"), await opens(manager, "fabio")
        set_glyphsapp_compatible(manager.rootPath / "Mutator.git", True)
        on = await opens(manager, "ana"), await opens(manager, "fabio")
        return off, on

    (offAna, offFabio), (onAna, onFabio) = run(go())
    assert "read-only=true" in offAna and offFabio == "page"
    assert onAna == "page" and onFabio == "page"


def test_the_access_route_says_the_option_of_the_branch(manager):
    set_glyphsapp_compatible(manager.rootPath / "Mutator.git", True, branch="draft")

    async def go():
        found = {}
        for query in ("", "?branch=draft"):
            req = request("ana", f"/api/hive/projects/Mutator/access{query}")
            found[query] = json.loads((await manager.accessHandler(req)).body)
        return found

    found = run(go())
    assert found[""]["glyphsappCompatible"] is False
    assert found["?branch=draft"]["glyphsappCompatible"] is True


# --- the pages' pure functions, in Node -----------------------------------------

CLIENT = pathlib.Path(__file__).parent.parent / "src" / "fontra_hive" / "client"
NODE = shutil.which("node")
SCRIPT = """
globalThis.window = { __hiveViewsNoAutoStart: true, addEventListener() {} };
globalThis.document = { addEventListener() {} };
globalThis.HTMLElement = class {};
globalThis.customElements = { define() {}, get() {} };
const G = await import(process.argv[2]);
const V = await import(process.argv[3]);
const KEY = "com.fontrahive.glyphsappCompatible";
process.stdout.write(JSON.stringify({
  of: [G.glyphsappCompatibleOf({ [KEY]: false }, true), G.glyphsappCompatibleOf({}, true),
       G.glyphsappCompatibleOf({}, null), G.glyphsappCompatibleOf({ [KEY]: "x" }, false)],
  badge: [V.closedDomainBadge("fontinfo", ["edit"], false).title, V.closedDomainBadge("fontinfo", ["edit"], true).title,
          V.closedDomainBadge("fontinfo", ["edit"]).title],
}));
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_pages_read_the_option(tmp_path):
    """The panel: the font's key, else the access route's answer, else
    unknown (null: as before). Font info's badge: the Rules are the
    designer's only with the option."""
    import subprocess

    script = tmp_path / "run.mjs"
    script.write_text(SCRIPT, encoding="utf-8")
    done = subprocess.run(
        [NODE, str(script), (CLIENT / "plugin" / "glyphsapp.js").resolve().as_uri(),
         (CLIENT / "views" / "hive-views.js").resolve().as_uri()],
        capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found["of"] == [False, True, None, False]
    off, on, default = found["badge"]
    assert "Rules are yours" not in off and "Rules are yours" in on and default == on
