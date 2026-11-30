"""Merge presets (R2d, session 3) on the routes: the list for the merge
dialog, merge-preview and merge with a preset (with a linked .txt list),
the 409 when the preset changed between the preview and the merge, the
trailer and partial-merges/, the presets built into Hive, a glyph set the
project does not have, and that a preset gives no right. On the CJK font of
test_partial_merge.py, with the presets of hive-dev's file (hive-api's own
are tested in hive-api, and through it in test_hive_integration.py)."""

import copy
import hashlib
import json
import os
import time

import pytest

pytest.importorskip("fontra")

from aiohttp import web  # noqa: E402

from conftest import run  # noqa: E402
from fontra_hive import merge  # noqa: E402
from fontra_hive.projectmanager import PRESET_CHANGED  # noqa: E402
from r2c_bench import body, make_manager, request, store_of  # noqa: E402
from test_partial_merge import (  # noqa: E402
    MEI,
    USERS,
    branch_work,
    cjk_files,
    ideograph,
    main_work,
)

# The list of a client, generated: the first 100 ideographs by their
# characters, and one code point the font does not have.
LIST = "# generated\n" + "".join(chr(0x4E00 + i) + "\n" for i in range(100)) + "U+9F00\n"
SHA = hashlib.sha256(LIST.encode()).hexdigest()


def presets(version=1, text=LIST):
    return {
        "project": [
            {
                "id": "p-jis",
                "name": "JIS list",
                "version": version,
                "selection": {
                    "version": 1,
                    "include": [
                        {"type": "list", "file": "f-jis"},
                        {"type": "area", "area": "kerning", "of": "selectedGlyphs"},
                    ],
                },
                "files": [{"id": "f-jis", "name": "jis.txt", "version": version, "text": text}],
            }
        ],
        "organization": [
            {
                "id": "o-jis1",
                "name": "JIS 1 and kerning",
                "version": 3,
                "selection": {
                    "version": 1,
                    "include": [
                        {"type": "glyphSet", "name": "JIS 1"},
                        {"type": "area", "area": "kerning"},
                    ],
                },
            }
        ],
    }


def users(**kw):
    data = copy.deepcopy(USERS)
    found = presets(**kw)
    data["projects"]["Mutator"]["mergePresets"] = found["project"]
    data["organizations"]["org"]["mergePresets"] = found["organization"]
    return data


def rewrite(manager, data):
    """hive-dev's file again (a preset changed): read at its next use."""
    path = manager.directory.path
    before = path.stat().st_mtime
    path.write_text(json.dumps(data), encoding="utf-8")
    later = max(time.time(), before) + 5
    os.utime(path, (later, later))


@pytest.fixture
def cjk(tmp_path):
    folder = tmp_path / "cjk.fontra"
    for path, data in cjk_files(2000).items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(data)
    manager = make_manager(tmp_path, folder, users=users())
    store = store_of(manager)
    try:
        store.create_branch("cjk", store.head())
        store.set_branch_info("cjk", {"createdBy": "ana", "createdByName": "Ana López"})
        branch_work(store)
        main_work(store)
    finally:
        store.close()
    return manager


def call(handler, who="mei", method="GET", body_=None, match=None, **query):
    async def go():
        req = request("Mutator", who, method=method, body=body_, **query)
        if match:
            req.match_info.update(match)
        return await body(await handler(req))

    return run(go())


def refused(handler, error, who="mei", method="POST", body_=None, **query):
    async def go():
        req = request("Mutator", who, method=method, body=body_ or {}, **query)
        with pytest.raises(error) as raised:
            await handler(req)
        return raised.value

    return run(go())


def preview(manager, **query):
    return call(manager.mergePreviewHandler, **{"from": "cjk", **query})


def merge_(manager, body_, **query):
    return call(manager.mergeHandler, method="POST", body_=body_, **{"from": "cjk", **query})


# --- the list ------------------------------------------------------------------------------


def test_the_presets_a_person_may_use_here(cjk):
    listed = call(cjk.mergePresetsHandler)
    assert [(p["id"], p["scope"]) for p in listed["presets"]] == [
        ("hive:glyphs-only", "hive"),
        ("hive:kerning-only", "hive"),
        ("hive:font-settings-only", "hive"),
        ("hive:everything-except-font-settings", "hive"),
        ("hive:approved-sources-only", "hive"),
        ("p-jis", "project"),
        ("o-jis1", "organization"),
    ]
    assert listed["default"] == "main" and listed["glyphSets"] == []
    # No text here; the glyph set this font does not have.
    assert "text" not in listed["presets"][5]["files"][0]
    assert listed["presets"][5]["files"][0]["lines"] == 102
    assert listed["presets"][6]["inapplicable"] == [
        {"part": "include", "index": 0, "name": "JIS 1"}
    ]
    # Designers use them too (Take from branch…); an observer does not merge.
    assert len(call(cjk.mergePresetsHandler, who="leo")["presets"]) == 7
    error = refused(cjk.mergePresetsHandler, web.HTTPForbidden, who="olga", method="GET")
    assert "no merge presets" in error.text


def test_a_list_against_the_projects_glyphs(cjk):
    found = call(cjk.mergePresetMatchHandler, match={"preset": "p-jis"})
    [file] = found["files"]
    assert (found["branch"], file["id"], file["name"]) == ("main", "f-jis", "jis.txt")
    assert (file["lines"], file["entries"], file["glyphs"]) == (102, 101, 100)
    assert file["unmatched"] == {"count": 1, "entries": ["U+9F00"]}


# --- a merge by preset ---------------------------------------------------------------------------


def test_a_merge_by_preset_with_its_linked_file(cjk):
    seen = preview(cjk, preset="p-jis")
    preset = seen["preset"]
    assert (preset["id"], preset["name"], preset["version"]) == ("p-jis", "JIS list", 1)
    rule = preset["selection"]["include"][0]
    assert rule["text"] == LIST
    assert rule["file"] == {"id": "f-jis", "name": "jis.txt", "version": 1, "sha256": SHA}
    assert preset["inapplicable"] == [] and preset["glyphSetsToRead"] == []

    done = merge_(
        cjk,
        {"preset": {"id": "p-jis", "version": 1}},
        fromHead=seen["fromHead"],
        intoHead=seen["intoHead"],
    )
    assert done["unmatched"][0]["entries"] == ["U+9F00"]
    assert done["preset"] == {"id": "p-jis", "name": "JIS list", "scope": "project", "version": 1}
    store = store_of(cjk)
    try:
        head = store.head("main")
        info = store.commit_info(head)
        assert info.parents == (seen["intoHead"],)
        assert info.message.startswith("Merge 100 glyphs and kerning from cjk into main (partial)")
        assert "Hive-Selection: JIS list" in info.message
        assert "Selection: the list jis.txt (101 lines), kerning of these glyphs" in info.message
        record = json.loads(store.meta_file(f"partial-merges/{head}.json"))
        assert record["selection"]["preset"] == done["preset"]
        [listed] = record["lists"]
        assert listed["sha256"] == SHA and listed["entries"] == 101
        assert listed["file"] == {"id": "f-jis", "name": "jis.txt", "version": 1, "sha256": SHA}
        assert sorted(record["paths"]["kerning.csv"]) == [
            ["pair", "kern", ideograph(0), ideograph(1)],
            ["pair", "kern", ideograph(2), ideograph(3)],
        ]
    finally:
        store.close()


def test_a_preset_changed_between_the_preview_and_the_merge(cjk):
    seen = preview(cjk, preset="p-jis")
    heads = {"fromHead": seen["fromHead"], "intoHead": seen["intoHead"]}
    # Its file replaced: a new version of the preset.
    rewrite(cjk, users(version=2, text="U+4E00\n"))
    error = refused(
        cjk.mergeHandler,
        web.HTTPConflict,
        body_={"preset": {"id": "p-jis", "version": 1}},
        **{"from": "cjk"},
        **heads,
    )
    assert error.text == PRESET_CHANGED == "This preset changed since the preview: look again."
    # Gone.
    data = users()
    data["projects"]["Mutator"]["mergePresets"] = []
    rewrite(cjk, data)
    error = refused(
        cjk.mergeHandler,
        web.HTTPConflict,
        body_={"preset": {"id": "p-jis", "version": 1}},
        **{"from": "cjk"},
    )
    assert "gone" in error.text
    # A built-in preset at a version it never had.
    error = refused(
        cjk.mergeHandler,
        web.HTTPConflict,
        body_={"preset": {"id": "hive:kerning-only", "version": 2}},
        **{"from": "cjk"},
    )
    assert error.text == PRESET_CHANGED
    # Without its version: which one?
    error = refused(
        cjk.mergeHandler,
        web.HTTPUnprocessableEntity,
        body_={"preset": {"id": "p-jis"}},
        **{"from": "cjk"},
    )
    assert "version" in error.text
    store = store_of(cjk)
    try:
        assert store.head("main") == seen["intoHead"]  # nothing merged
    finally:
        store.close()


def test_a_preset_built_into_hive(cjk):
    done = merge_(cjk, {"preset": {"id": "hive:kerning-only", "version": 1}})
    store = store_of(cjk)
    try:
        info = store.commit_info(store.head("main"))
        assert "Hive-Selection: Kerning only" in info.message
        assert "kerning" in info.message.split("\n", 1)[0]
        assert done["counts"]["areas"] == {"kerning": 2}
        assert done["counts"]["glyphs"] == 0
    finally:
        store.close()
    # Unknown here.
    error = refused(
        cjk.mergePreviewHandler, web.HTTPNotFound, method="GET", preset="nope", **{"from": "cjk"}
    )
    assert error.text == "No such preset for this project."


def test_an_organizations_glyph_set_this_project_does_not_have(cjk):
    seen = preview(cjk, preset="o-jis1")
    assert seen["preset"]["inapplicable"] == [
        {
            "part": "include",
            "index": 0,
            "type": "glyphSet",
            "name": "JIS 1",
            "reason": "This project has no glyph set called JIS 1.",
        }
    ]
    # The other rules apply: the kerning, whole.
    done = merge_(cjk, {"preset": {"id": "o-jis1", "version": 3}, "dryRun": True})
    assert done["inapplicable"][0]["name"] == "JIS 1"
    assert done["counts"]["areas"] == {"kerning": 2}
    assert "head" not in done


def test_a_glyph_set_this_project_has_comes_with_its_glyphs(cjk):
    store = store_of(cjk)
    try:
        head = store.head("main")
        fontData = json.loads(store.read_file(head, "font-data.json"))
        fontData["customData"] = {
            "fontra.projectGlyphSets": [{"name": "JIS 1", "url": "https://example.com/jis1.txt"}]
        }
        store.commit(
            {"font-data.json": merge._dump_json(fontData)},
            branch="main",
            message="Glyph sets",
            author=MEI,
        )
    finally:
        store.close()
    seen = preview(cjk, preset="o-jis1")
    assert seen["preset"]["inapplicable"] == []
    assert seen["preset"]["glyphSetsToRead"] == ["JIS 1"]
    error = refused(
        cjk.mergeHandler,
        web.HTTPUnprocessableEntity,
        body_={"preset": {"id": "o-jis1", "version": 3}, "dryRun": True},
        **{"from": "cjk"},
    )
    assert "JIS 1 comes with its glyph names" in error.text
    done = merge_(
        cjk,
        {
            "preset": {"id": "o-jis1", "version": 3},
            "glyphSets": {"JIS 1": [ideograph(i) for i in range(10)]},
            "dryRun": True,
        },
    )
    assert done["counts"]["glyphs"] == 10
    assert done["preset"]["name"] == "JIS 1 and kerning"


def _glyph_sets(manager, branch, glyphSets):
    store = store_of(manager)
    try:
        head = store.head(branch)
        fontData = json.loads(store.read_file(head, "font-data.json"))
        fontData["customData"] = {"fontra.projectGlyphSets": glyphSets}
        store.commit(
            {"font-data.json": merge._dump_json(fontData)},
            branch=branch,
            message="Glyph sets",
            author=MEI,
        )
    finally:
        store.close()


JIS1_TSV = "char\tcode\n" + "".join(f"{chr(0x4E00 + i)}\t{0x4E00 + i:04X}\n" for i in range(10))


def test_the_glyph_sets_addresses_and_options_as_the_target_says(cjk):
    """For the page of the project, which has no font open (R2d, correctifs
    2): merge-presets and the preview with a preset give each glyph set's
    address and options, read in font-data.json of the target (then of
    the branch), nothing more, and nothing for a glyph set it does not
    have. The server only passes the address on: it never fetches it."""
    # Not yet a glyph set: nothing to say, the preset's rule left out.
    listed = call(cjk.mergePresetsHandler)
    assert listed["glyphSets"] == [] and listed["glyphSetInfos"] == []
    seen = preview(cjk, preset="o-jis1")
    assert seen["preset"]["glyphSets"] == {}
    assert seen["preset"]["inapplicable"][0]["name"] == "JIS 1"

    jis1 = {
        "name": "JIS 1",
        "url": "data:text/plain," + JIS1_TSV.replace("\t", "%09").replace("\n", "%0A"),
        "dataFormat": "tsv/csv",
        "commentChars": "#",
        "hasHeader": True,
        "glyphNameColumn": "char",
        "codePointColumn": "code",
        "codePointIsDecimal": False,
    }
    _glyph_sets(
        cjk,
        "main",
        [
            dict(jis1, note="not sent", hasHeader=True),
            {"name": "Latin", "url": "https://github.com/o/r/blob/main/latin.txt",
             "dataFormat": "glyph-names", "hasHeader": "yes", "codePointColumn": True},
            {"url": "https://example.com/no-name.txt"},
            "not a glyph set",
        ],
    )
    # The branch says other things: the target's word wins, and a glyph
    # set only the branch has is not the default branch's.
    _glyph_sets(
        cjk,
        "cjk",
        [
            {"name": "JIS 1", "url": "https://example.com/other.txt"},
            {"name": "Branch only", "url": "https://example.com/branch.txt"},
        ],
    )
    listed = call(cjk.mergePresetsHandler)
    assert listed["glyphSets"] == ["JIS 1", "Latin"]
    assert listed["glyphSetInfos"] == [
        jis1,
        {
            "name": "Latin",
            "url": "https://github.com/o/r/blob/main/latin.txt",
            "dataFormat": "glyph-names",
        },
    ]
    assert next(p for p in listed["presets"] if p["id"] == "o-jis1")["inapplicable"] == []

    seen = preview(cjk, preset="o-jis1")
    assert seen["preset"]["glyphSetsToRead"] == ["JIS 1"]
    assert seen["preset"]["glyphSets"] == {"JIS 1": jis1}
    assert seen["preset"]["inapplicable"] == []

    # A glyph set only the branch has: read from the branch's font.
    rewrite(
        cjk,
        _with_org_preset(
            {
                "id": "o-branch",
                "name": "Branch set",
                "version": 1,
                "selection": {"version": 1, "include": [{"type": "glyphSet", "name": "Branch only"}]},
            }
        ),
    )
    seen = preview(cjk, preset="o-branch")
    assert seen["preset"]["glyphSets"] == {
        "Branch only": {"name": "Branch only", "url": "https://example.com/branch.txt"}
    }


def _with_org_preset(preset):
    data = users()
    data["organizations"]["org"]["mergePresets"].append(preset)
    return data


def test_a_preset_gives_no_right(cjk):
    # Leo, a designer, may not merge into main, preset or not.
    error = refused(
        cjk.mergeHandler,
        web.HTTPForbidden,
        who="leo",
        body_={"preset": {"id": "hive:kerning-only", "version": 1}},
        **{"from": "cjk"},
    )
    assert "managers and admins" in error.text
    # Fabio may not write the kerning (R2c): not through a preset either.
    store = store_of(cjk)
    try:
        store.create_branch("fabio-work", store.head("main"))
        store.set_branch_info("fabio-work", {"createdBy": "fabio", "createdByName": "Fabio"})
    finally:
        store.close()
    error = refused(
        cjk.mergeHandler,
        web.HTTPForbidden,
        who="fabio",
        body_={"preset": {"id": "hive:kerning-only", "version": 1}},
        **{"from": "cjk", "into": "fabio-work"},
    )
    assert "kerning" in error.text.lower()
