"""Merging a part of a branch (R2d, session 2): the routes (merge-preview's
catalog, merge with a selection, dryRun, branches, delete), the commit with
one parent and what refs/hive/meta keeps of it, the base per unit, the
refusals; on a CJK font made here (2,000 ideographs, shared components, two
sources, kerning).

The four scenarios of the design brief (§7): two partial merges then the
rest give the tree of a whole merge made at once; a glyph taken then
retouched on main keeps the retouch; no false conflict; Update from main
after a partial merge."""

import json
import time

import pytest

pytest.importorskip("fontra")

from aiohttp import web  # noqa: E402

from conftest import run  # noqa: E402
from fontra_hive import merge  # noqa: E402
from fontra_hive.gitstore import Signature, hive_glyphs  # noqa: E402
from fontra_hive.projectmanager import glyphPath  # noqa: E402
from r2c_bench import body, make_manager, request, store_of  # noqa: E402

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie"},
        "mei": {"name": "Mei Chen"},
        "ana": {"name": "Ana López"},
        "leo": {"name": "Leo Martin"},
        "fabio": {"name": "Fabio Rossi"},
        "olga": {"name": "Olga"},
    },
    "organizations": {
        "org": {
            "name": "Org",
            "members": {"jeremie": "owner", "ana": "member", "leo": "member", "fabio": "member"},
            "base_role": "designer",
        }
    },
    "projects": {
        "Mutator": {
            "owner": "org",
            "collaborators": {"mei": "manager", "olga": "observer"},
            # Fabio and Leo: no font settings, no kerning, no plug-in data.
            "writers": {"fontsettings": ["ana"], "kerning": ["ana"], "plugindata": ["ana"]},
        },
    },
}

ANA = Signature("Ana López", "ana@example.com")
LEO = Signature("Leo Martin", "leo@example.com")
MEI = Signature("Mei Chen", "mei@example.com")
LIGHT, BOLD = "light", "bold"
STATUS = "fontra.development.status"
RADICALS = 40
dump = merge._dump_json


# --- a CJK font, made here -----------------------------------------------------------


def ideograph(i: int) -> str:
    return f"uni{0x4E00 + i:04X}"


def radical(i: int) -> str:
    return f"rad{i:02d}"


def square(x0, y0, x1, y1):
    points = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return {"points": [{"x": x, "y": y} for x, y in points], "isClosed": True}


def glyph_json(name, light, bold, components=()):
    def layer(contours, width):
        inner = {"xAdvance": width}
        if contours:
            inner["path"] = {"contours": contours}
        if components:
            inner["components"] = [{"name": c} for c in components]
        return {"glyph": inner}

    return {
        "name": name,
        "sources": [
            {"name": "Light", "layerName": LIGHT, "locationBase": LIGHT},
            {"name": "Bold", "layerName": BOLD, "locationBase": BOLD},
        ],
        "layers": {LIGHT: layer(light, 1000), BOLD: layer(bold, 1000)},
    }


def kerning_csv(values):
    return merge._write_kerning(
        {"kern": {"groups1": {}, "groups2": {}, "sources": [LIGHT, BOLD], "values": values}}
    )


FONT_DATA = {
    "unitsPerEm": 1000,
    "fontInfo": {"familyName": "CJK Test"},
    "axes": {
        "axes": [
            {
                "name": "weight",
                "label": "weight",
                "tag": "wght",
                "minValue": 300,
                "defaultValue": 300,
                "maxValue": 700,
            }
        ]
    },
    "sources": {
        LIGHT: {"name": "Light", "location": {"weight": 300}},
        BOLD: {"name": "Bold", "location": {"weight": 700}},
    },
}
# As Hive's import makes a project now (lot g3-s5): the option
# GlyphsApp-compatible in the font, so that the versions of font-data.json
# the tests write keep it (an import keeps it, a branch never differs by it).
FONT_DATA.setdefault("customData", {})["com.fontrahive.glyphsappCompatible"] = False


def cjk_files(n: int) -> dict[str, bytes]:
    files = {"font-data.json": dump(FONT_DATA), "features.txt": b"languagesystem DFLT dflt;\n"}
    rows = {}
    for i in range(RADICALS):
        name = radical(i)
        files[glyphPath(name)] = dump(
            glyph_json(name, [square(0, 0, 100 + i, 800)], [square(0, 0, 150 + i, 800)])
        )
        rows[name] = {"code points": f"U+{0x2F00 + i:04X}"}
    for i in range(n):
        name = ideograph(i)
        parts = (radical(i % RADICALS), radical((i * 7 + 3) % RADICALS))
        files[glyphPath(name)] = dump(glyph_json(name, [], [], parts))
        rows[name] = {"code points": f"U+{0x4E00 + i:04X}"}
    files["glyph-info.csv"] = merge._write_glyph_info(rows)
    files["kerning.csv"] = kerning_csv({ideograph(0): {ideograph(1): {LIGHT: -10, BOLD: -20}}})
    return files


def cjk_manager(tmp_path, n=2000):
    folder = tmp_path / "cjk.fontra"
    for path, data in cjk_files(n).items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(data)
    manager = make_manager(tmp_path, folder, users=USERS)
    store = store_of(manager)
    try:
        store.create_branch("cjk", store.head())
        store.set_branch_info("cjk", {"createdBy": "ana", "createdByName": "Ana López"})
    finally:
        store.close()
    return manager


def change_glyphs(store, branch, names, change, author=ANA, message="Edit"):
    files = {}
    for name in names:
        glyph = json.loads(store.read_file(store.head(branch), glyphPath(name)))
        change(glyph)
        files[glyphPath(name)] = dump(glyph)
    return store.commit(
        files,
        branch=branch,
        message=f"{message}\n\nHive-Glyphs: {' '.join(names)}\n",
        author=author,
    )


def wider(source, dx):
    def change(glyph):
        glyph["layers"][source]["glyph"]["xAdvance"] += dx

    return change


def approved(glyph):
    glyph["sources"][0].setdefault("customData", {})[STATUS] = 4


def width(store, ref, name, source):
    return json.loads(store.read_file(ref, glyphPath(name)))["layers"][source]["glyph"]["xAdvance"]


def branch_work(store, n=2000):
    """On cjk: 600 ideographs' Bold, 300 of them Light too, 200 Light
    sources approved, a radical used by many, the kerning, a glyph made and
    one deleted, the font info and the features."""
    for start in range(0, 600, 100):
        who = ANA if start < 300 else LEO
        change_glyphs(
            store, "cjk", [ideograph(i) for i in range(start, start + 100)], wider(BOLD, 10), who
        )
    change_glyphs(store, "cjk", [ideograph(i) for i in range(300)], wider(LIGHT, -5))
    change_glyphs(store, "cjk", [ideograph(i) for i in range(200)], approved)
    change_glyphs(store, "cjk", [radical(5)], wider(LIGHT, 7), LEO)
    head = store.head("cjk")
    info = merge._read_glyph_info(store.read_file(head, "glyph-info.csv"))
    made = "uni9FA0"
    info[made] = {"code points": "U+9FA0"}
    gone = ideograph(n - 1)
    del info[gone]
    fontData = dict(FONT_DATA, fontInfo={"familyName": "CJK Test 2"})
    store.commit(
        {
            glyphPath(made): dump(
                glyph_json(made, [square(0, 0, 500, 500)], [square(0, 0, 600, 600)])
            ),
            glyphPath(gone): None,
            "glyph-info.csv": merge._write_glyph_info(info),
            "kerning.csv": kerning_csv(
                {
                    ideograph(0): {ideograph(1): {LIGHT: -15, BOLD: -25}},
                    ideograph(2): {ideograph(3): {LIGHT: -30}},
                }
            ),
            "font-data.json": dump(fontData),
            "features.txt": b"languagesystem DFLT dflt;\n# vert\n",
        },
        branch="cjk",
        message=f"More\n\nHive-Glyphs: {made} {gone}\n",
        author=ANA,
    )


def main_work(store):
    """main's own: two glyphs the branch did not touch."""
    change_glyphs(store, "main", [ideograph(1000)], wider(BOLD, 3), MEI)
    change_glyphs(store, "main", [ideograph(700)], wider(LIGHT, 2), MEI)


def preview(manager, who="mei", **query):
    async def go():
        return await body(
            await manager.mergePreviewHandler(request("Mutator", who, **{"from": "cjk", **query}))
        )

    return run(go())


def merge_(manager, who="mei", body_=None, **query):
    async def go():
        return await body(
            await manager.mergeHandler(
                request("Mutator", who, method="POST", body=body_ or {}, **{"from": "cjk", **query})
            )
        )

    return run(go())


def refused(manager, error, who="mei", body_=None, **query):
    async def go():
        with pytest.raises(error) as raised:
            await manager.mergeHandler(
                request("Mutator", who, method="POST", body=body_ or {}, **{"from": "cjk", **query})
            )
        return raised.value

    return run(go())


def names_list(indices):
    return [ideograph(i) for i in indices]


def jis(indices):
    """A project glyph set, as the browser sends it: the names it read."""
    return {"type": "glyphSet", "name": "JIS 1", "glyphs": names_list(indices)}


@pytest.fixture
def cjk(tmp_path):
    manager = cjk_manager(tmp_path)
    store = store_of(manager)
    try:
        branch_work(store)
        main_work(store)
    finally:
        store.close()
    return manager


# --- §7, 1: two partial merges, then the rest = one whole merge ------------------------


def test_two_partial_merges_then_the_rest_are_one_whole_merge(cjk):
    manager = cjk
    store = store_of(manager)
    try:
        store.create_branch("main-copy", store.head("main"))
    finally:
        store.close()

    started = time.perf_counter()
    seen = preview(manager)
    previewSeconds = time.perf_counter() - started
    catalog = seen["catalog"]
    # 600 ideographs (300 with both sources), a radical, a glyph made, one
    # deleted, two pairs, the font info, the features.
    assert seen["left"] == len(catalog["units"]) == 900 + 1 + 4 + 4 + 2 + 1 + 1
    assert seen["conflicts"] == [] and not seen["partlyMerged"]
    # What the browser filters with.
    first = catalog["glyphs"][ideograph(0)]
    assert first["codePoints"] == [0x4E00]
    assert first["authors"] == ["Ana López"] and first["time"]
    assert first["sources"][LIGHT]["status"] == 4
    assert first["components"] == [radical(0), radical(3)]
    assert catalog["glyphs"][radical(5)]["usedBy"] > 90
    assert catalog["glyphs"]["uni9FA0"]["change"] == "created"
    assert catalog["glyphs"][ideograph(1999)]["change"] == "deleted"

    # 1. A glyph set, and the kerning of its glyphs.
    selection = {
        "version": 1,
        "include": [jis(range(100)), {"type": "area", "area": "kerning", "of": "selectedGlyphs"}],
    }
    started = time.perf_counter()
    first = merge_(
        manager,
        body_={"selection": selection},
        fromHead=seen["fromHead"],
        intoHead=seen["intoHead"],
    )
    mergeSeconds = time.perf_counter() - started
    assert first["partial"] and first["counts"]["glyphs"] == 100
    assert first["counts"]["areas"]["kerning"] == 2
    assert first["left"] == seen["left"] - first["units"]

    # 2. A list (a .txt file's text): the approved sources, 200 glyphs by
    # their characters, a radical by its name.
    text = "# round 2\n" + "".join(chr(0x4E00 + i) for i in range(200, 300)) + "\n"
    text += "\n".join(chr(0x4E00 + i) for i in range(300, 400)) + "\nrad05\nnot-a-glyph\n"
    second = merge_(
        manager,
        body_={
            "selection": {
                "include": [{"type": "status", "status": 4}, {"type": "list", "text": text}],
            }
        },
    )
    assert second["unmatched"] == [
        {"count": 1, "entries": ["not-a-glyph"], "part": "include", "index": 1}
    ]
    seen = preview(manager)
    assert seen["partlyMerged"] and seen["conflicts"] == []
    assert seen["left"] == second["left"]

    # 3. The rest: a whole merge, two parents, against the base per unit.
    rest = merge_(manager)
    assert not rest["fastForward"]
    # The same branch merged whole, at once, into the copy of main.
    once = merge_(manager, **{"into": "main-copy"})
    assert not once["fastForward"]

    store = store_of(manager)
    try:
        main, copy = store.head("main"), store.head("main-copy")
        assert store.list_tree(main) == store.list_tree(copy)
        assert len(store.commit_info(main).parents) == 2
        info = store.branch_info()["cjk"]
        assert info["mergedInto"] == "main"
        assert [r["commit"] for r in info["partialMerges"]] == [first["head"], second["head"]]
    finally:
        store.close()
    print(f"preview {previewSeconds:.2f} s, partial merge {mergeSeconds:.2f} s")


# --- the commit and what is kept ---------------------------------------------------------


def test_the_commit_has_one_parent_and_says_what_it_took(cjk):
    manager = cjk
    seen = preview(manager)
    selection = {
        "preset": {"name": "JIS 1 approved", "version": 3},
        "include": [jis(range(100)), {"type": "area", "area": "kerning", "of": "selectedGlyphs"}],
    }
    done = merge_(manager, body_={"selection": selection})
    store = store_of(manager)
    try:
        head = store.head("main")
        assert done["head"] == head
        info = store.commit_info(head)
        assert info.parents == (seen["intoHead"],)
        title, *_ = info.message.split("\n")
        assert title == "Merge 100 glyphs and kerning from cjk into main (partial)"
        assert "Hive-Partial-Merge: cjk" in info.message
        assert f"Hive-Merge-Head: {seen['fromHead']}" in info.message
        assert f"Hive-Merge-Base: {seen['base']}" in info.message
        assert "Hive-Selection: JIS 1 approved" in info.message
        assert "Hive-Font: kerning" in info.message
        assert "Selection: glyph set JIS 1, kerning of these glyphs" in info.message
        assert hive_glyphs(info.message) == set(names_list(range(100)))
        assert "Hive-Merge:" not in info.message  # not a whole merge

        record = json.loads(store.meta_file(f"partial-merges/{head}.json"))
        assert record["from"] == "cjk" and record["into"] == "main"
        assert record["head"] == seen["fromHead"] and record["by"] == "mei"
        assert record["selection"] == selection
        # Each glyph's two sources changed (its own keys did not), two pairs.
        assert record["units"] == done["units"] == 100 * 2 + 2
        assert sorted(record["paths"]["kerning.csv"]) == [
            ["pair", "kern", ideograph(0), ideograph(1)],
            ["pair", "kern", ideograph(2), ideograph(3)],
        ]
        listed = store.branch_info()["cjk"]["partialMerges"]
        assert listed == [
            {
                "commit": head,
                "into": "main",
                "head": seen["fromHead"],
                "at": listed[0]["at"],
                "by": "mei",
                "units": 202,
            }
        ]
        # The branch is not merged: what was left out stays on it.
        assert "mergedInto" not in store.branch_info()["cjk"]
        assert width(store, head, ideograph(100), BOLD) == 1000
        assert width(store, head, ideograph(99), BOLD) == 1010
        # The font info, not chosen, stays main's.
        assert json.loads(store.read_file(head, "font-data.json"))["fontInfo"] == {
            "familyName": "CJK Test"
        }
    finally:
        store.close()

    # A version in the glyph's history.
    async def history():
        return await body(await manager.logHandler(request("Mutator", "mei", glyph=ideograph(5))))

    log = run(history())
    assert log["commits"][0]["message"].startswith("Merge 100 glyphs and kerning from cjk")


def test_more_than_200_glyphs_no_trailer_and_still_in_the_history(cjk):
    manager = cjk
    merge_(manager, body_={"selection": {"include": [jis(range(250))]}})
    store = store_of(manager)
    try:
        info = store.commit_info(store.head("main"))
        assert hive_glyphs(info.message) is None
        assert "Selection: glyph set JIS 1" in info.message
    finally:
        store.close()

    async def history():
        return await body(await manager.logHandler(request("Mutator", "mei", glyph=ideograph(240))))

    assert "(partial)" in run(history())["commits"][0]["message"]


def test_a_source_by_its_status_leaves_the_rest_of_the_glyph(cjk):
    manager = cjk
    done = merge_(manager, body_={"selection": {"include": [{"type": "status", "status": 4}]}})
    assert done["counts"] == {
        "glyphs": 200,
        "changedGlyphs": done["counts"]["changedGlyphs"],
        "areas": {"glyphs": 200},
    }
    store = store_of(manager)
    try:
        head = store.head("main")
        glyph = json.loads(store.read_file(head, glyphPath(ideograph(10))))
        assert glyph["sources"][0]["customData"] == {STATUS: 4}
        assert glyph["layers"][LIGHT]["glyph"]["xAdvance"] == 995  # Light taken
        assert glyph["layers"][BOLD]["glyph"]["xAdvance"] == 1000  # Bold left
    finally:
        store.close()


# --- §7, 2 and 3: retouched on main, no false conflict -----------------------------------


def test_a_glyph_taken_then_retouched_on_main_keeps_the_retouch(cjk):
    manager = cjk
    merge_(manager, body_={"selection": {"include": [jis(range(10))]}})
    store = store_of(manager)
    try:
        change_glyphs(store, "main", [ideograph(3)], wider(BOLD, 1), MEI, "Retouch")
    finally:
        store.close()
    seen = preview(manager)
    # No false conflict, and what was taken is not left.
    assert seen["conflicts"] == []
    assert not any(u.get("glyph") == ideograph(3) for u in seen["catalog"]["units"])
    assert ideograph(3) not in seen["catalog"]["glyphs"]
    # A second partial merge, then the rest: the retouch stays.
    merge_(manager, body_={"selection": {"include": [jis(range(10, 20))]}})
    merge_(manager)
    store = store_of(manager)
    try:
        head = store.head("main")
        assert width(store, head, ideograph(3), BOLD) == 1011
        assert width(store, head, ideograph(15), BOLD) == 1010
        assert width(store, head, ideograph(500), BOLD) == 1010
    finally:
        store.close()


def test_a_unit_taken_and_changed_again_on_the_branch(cjk):
    manager = cjk
    merge_(manager, body_={"selection": {"include": [jis(range(10))]}})
    store = store_of(manager)
    try:
        change_glyphs(store, "main", [ideograph(3)], wider(BOLD, 1), MEI, "Retouch")
        change_glyphs(store, "cjk", [ideograph(4)], wider(BOLD, 2), ANA, "Again")
        change_glyphs(store, "cjk", [ideograph(3)], wider(BOLD, 5), ANA, "Again")
    finally:
        store.close()
    seen = preview(manager)
    # 4: changed again on the branch only: no conflict. 3: both: one.
    assert [c["glyph"] for c in seen["conflicts"]] == [ideograph(3)]
    units = {tuple(u["key"]): u for u in seen["catalog"]["units"]}
    assert ("source", ideograph(4), BOLD) in units
    assert units[("source", ideograph(3), BOLD)].get("conflict")


# --- §7, 4: Update from main after a partial merge -----------------------------------------


def test_update_from_main_after_a_partial_merge(cjk):
    manager = cjk
    merge_(manager, body_={"selection": {"include": [jis(range(10))]}})
    store = store_of(manager)
    try:
        change_glyphs(store, "main", [ideograph(3)], wider(BOLD, 1), MEI, "Retouch")
    finally:
        store.close()
    # Ana brings her branch up to date: no conflict on the glyphs taken.
    updated = merge_(manager, who="ana", **{"from": "main", "into": "cjk"})
    assert not updated["fastForward"]
    store = store_of(manager)
    try:
        assert width(store, store.head("cjk"), ideograph(3), BOLD) == 1011
    finally:
        store.close()
    seen = preview(manager)
    assert seen["conflicts"] == [] and not seen["partlyMerged"]
    merge_(manager)
    store = store_of(manager)
    try:
        head = store.head("main")
        assert width(store, head, ideograph(3), BOLD) == 1011
        assert width(store, head, ideograph(300), BOLD) == 1010
    finally:
        store.close()


# --- branches, delete ------------------------------------------------------------------


def branches(manager, who="mei"):
    async def go():
        return await body(await manager.branchesHandler(request("Mutator", who)))

    return {b["name"]: b for b in run(go())["branches"]}


def test_what_a_partly_merged_branch_has_left(cjk):
    manager = cjk
    assert branches(manager)["cjk"]["partlyMerged"] is False
    first = merge_(manager, body_={"selection": {"include": [jis(range(100))]}})
    listed = branches(manager)["cjk"]
    assert listed["partlyMerged"] and listed["left"] == first["left"] > 0
    assert not listed["merged"] and listed["ahead"] > 0
    # Taking everything left: merged, though never merged whole.
    last = merge_(manager, body_={"selection": {"include": [{"type": "everything"}]}})
    assert last["left"] == 0 and last["merged"]
    listed = branches(manager)["cjk"]
    assert listed["left"] == 0 and listed["merged"]
    store = store_of(manager)
    try:
        info = store.branch_info()["cjk"]
        assert info["mergedInto"] == "main" and info["mergedBy"] == "mei"
        assert len(store.commit_info(store.head("main")).parents) == 1
    finally:
        store.close()

    async def delete():
        return await body(
            await manager.deleteBranchHandler(request("Mutator", "mei", branch="cjk"))
        )

    deleted = run(delete())
    # Merged, and kept all the same: a partial merge has one parent, nothing
    # else reaches the branch's commits (audit R2D-3).
    assert deleted["merged"] and deleted["archived"] == "archive/cjk" and deleted["left"] == 0


def test_deleting_a_branch_with_something_left_keeps_it(cjk):
    manager = cjk
    merge_(manager, body_={"selection": {"include": [jis(range(100))]}})

    async def delete():
        return await body(
            await manager.deleteBranchHandler(request("Mutator", "mei", branch="cjk"))
        )

    deleted = run(delete())
    assert not deleted["merged"] and deleted["left"] > 0
    assert deleted["archived"] == "archive/cjk"


# --- what travels together, what would not hold, dryRun ---------------------------------------


def test_a_dry_run_says_and_writes_nothing(cjk):
    manager = cjk
    seen = preview(manager)
    plan = merge_(
        manager,
        body_={
            "dryRun": True,
            "selection": {"include": [{"type": "list", "text": "uni9FA0\n" + chr(0x4E05)}]},
        },
    )
    # The glyph made comes with its row of glyph-info.csv.
    assert plan["added"] == [["info", "uni9FA0"]]
    # uni4E05 uses rad05, changed on the branch and not chosen.
    assert plan["signalled"]["components"] == {
        "glyphs": [ideograph(5)],
        "components": [radical(5)],
    }
    assert plan["blocking"] is None and plan["conflicts"] == []
    assert plan["title"].startswith("Merge 2 glyphs from cjk into main (partial)")
    store = store_of(manager)
    try:
        assert store.head("main") == seen["intoHead"]
        assert store.meta_file(f"partial-merges/{seen['intoHead']}.json") is None
    finally:
        store.close()
    # A radical chosen: how many glyphs of main use it.
    plan = merge_(
        manager,
        body_={"dryRun": True, "selection": {"include": [{"type": "list", "text": "rad05"}]}},
    )
    assert plan["signalled"]["usedOnTarget"][0]["glyph"] == radical(5)
    assert plan["signalled"]["usedOnTarget"][0]["count"] > 90


def test_a_source_the_target_would_not_have_blocks(tmp_path):
    manager = cjk_manager(tmp_path, n=50)
    store = store_of(manager)
    try:
        withBlack = json.loads(json.dumps(FONT_DATA))
        withBlack["sources"]["black"] = {"name": "Black", "location": {"weight": 700}}
        glyph = json.loads(store.read_file(store.head("cjk"), glyphPath(ideograph(1))))
        glyph["sources"].append({"name": "Black", "layerName": "black", "locationBase": "black"})
        glyph["layers"]["black"] = {"glyph": {"xAdvance": 1100}}
        store.commit(
            {"font-data.json": dump(withBlack), glyphPath(ideograph(1)): dump(glyph)},
            branch="cjk",
            message=f"Black\n\nHive-Glyphs: {ideograph(1)}\n",
            author=ANA,
        )
    finally:
        store.close()
    selection = {"include": [{"type": "list", "text": ideograph(1)}]}
    error = refused(manager, web.HTTPConflict, body_={"selection": selection})
    assert json.loads(error.text) == {
        "blocking": "1 glyph has layers for the source Black, which main after this merge "
        "would not have. Take Axes and sources too, or leave these changes out."
    }
    plan = merge_(manager, body_={"dryRun": True, "selection": selection})
    assert plan["blocking"].startswith("1 glyph has layers for the source Black")
    # With the axes and sources: it holds together.
    selection["include"].append({"type": "area", "area": "axesAndSources"})
    done = merge_(manager, body_={"selection": selection})
    assert done["head"]


# --- refusals ------------------------------------------------------------------------------


def test_who_may_merge_a_part(cjk):
    manager = cjk
    selection = {"selection": {"include": [jis(range(10))]}}
    # A designer cannot merge into main; an observer cannot even edit.
    error = refused(manager, web.HTTPForbidden, who="ana", body_=selection)
    assert error.text == "Only managers and admins can merge into main."
    refused(manager, web.HTTPForbidden, who="olga", body_=selection, into="cjk2")


def test_take_from_branch_needs_the_targets_access_and_domains(cjk):
    manager = cjk
    store = store_of(manager)
    try:
        head = store.head("main")
        for name, maker in (("fabio", "fabio"), ("ana-kept", "ana")):
            store.create_branch(name, head)
            info = {"createdBy": maker, "createdByName": maker}
            if name == "ana-kept":
                info["writers"] = ["ana"]
            store.set_branch_info(name, info)
    finally:
        store.close()
    glyphs = {"selection": {"include": [jis(range(10))]}}
    kerning = {"selection": {"include": [{"type": "area", "area": "kerning"}]}}
    # Into his own branch, Fabio takes glyphs, not the kerning (kept to Ana).
    done = merge_(manager, who="fabio", body_=glyphs, into="fabio")
    assert done["partial"] and done["counts"]["glyphs"] == 10
    error = refused(manager, web.HTTPForbidden, who="fabio", body_=kerning, into="fabio")
    assert error.text.startswith("Kerning is kept")
    # Into a branch kept to Ana: no (session 1's guard).
    error = refused(manager, web.HTTPForbidden, who="fabio", body_=glyphs, into="ana-kept")
    assert "Ana" in error.text or "ana" in error.text
    # Ana may.
    assert merge_(manager, who="ana", body_=glyphs, into="ana-kept")["partial"]
    store = store_of(manager)
    try:
        info = store.branch_info()["cjk"]
        assert {r["into"] for r in info["partialMerges"]} == {"fabio", "ana-kept"}
        assert "mergedInto" not in info
    finally:
        store.close()


def test_the_heads_moved_nothing_chosen_a_selection_unreadable(cjk):
    manager = cjk
    seen = preview(manager)
    selection = {"selection": {"include": [jis(range(10))]}}
    refused(manager, web.HTTPConflict, body_=selection, intoHead="0" * 40)
    refused(manager, web.HTTPConflict, body_=selection, fromHead="0" * 40)
    error = refused(manager, web.HTTPConflict, body_={"selection": {"include": []}})
    assert error.text == "Nothing is selected among the changes of cjk."
    error = refused(
        manager, web.HTTPUnprocessableEntity, body_={"selection": {"include": [{"type": "magic"}]}}
    )
    assert error.text == "No rule called 'magic'."
    refused(manager, web.HTTPUnprocessableEntity, body_={"selection": "everything"})
    refused(manager, web.HTTPUnprocessableEntity, body_={"selection": {}, "resolveAll": "both"})
    store = store_of(manager)
    try:
        assert store.head("main") == seen["intoHead"]
    finally:
        store.close()


def test_conflicts_of_the_units_chosen_only_and_resolved_in_groups(cjk):
    manager = cjk
    store = store_of(manager)
    try:
        change_glyphs(
            store, "main", [ideograph(i) for i in range(5)], wider(BOLD, 1), MEI, "Main too"
        )
    finally:
        store.close()
    # Not chosen: no conflict.
    done = merge_(manager, body_={"selection": {"include": [jis(range(5, 10))]}})
    assert done["conflicts"] == []
    # Chosen: the conflicts, then a side for all of them, or by group.
    selection = {"include": [jis(range(5))]}
    error = refused(manager, web.HTTPConflict, body_={"selection": selection})
    assert len(json.loads(error.text)["conflicts"]) == 5
    done = merge_(
        manager,
        body_={
            "selection": selection,
            "resolveAll": "ours",
            "resolveGroups": [{"rule": {"type": "list", "text": ideograph(0)}, "side": "theirs"}],
        },
    )
    sides = {c["glyph"]: c["side"] for c in done["resolved"]}
    assert sides == {ideograph(0): "theirs", **{ideograph(i): "ours" for i in range(1, 5)}}
    store = store_of(manager)
    try:
        head = store.head("main")
        assert width(store, head, ideograph(0), BOLD) == 1010
        assert width(store, head, ideograph(1), BOLD) == 1001
        assert "Conflicts resolved:" in store.commit_info(head).message
    finally:
        store.close()
    # Settled: the next merge does not ask again.
    assert preview(manager)["conflicts"] == []


def test_the_preview_without_the_catalog(cjk):
    seen = preview(cjk, units="0")
    assert "catalog" not in seen and "left" not in seen


# --- a CJK font, at its scale ------------------------------------------------------------------


def test_a_cjk_selection_by_block_and_the_kerning_of_its_glyphs(cjk):
    manager = cjk
    started = time.perf_counter()
    seen = preview(manager)
    seconds = time.perf_counter() - started
    selection = {
        "include": [
            {"type": "unicode", "block": "CJK Unified Ideographs"},
            {"type": "area", "area": "kerning", "of": "selectedGlyphs"},
        ],
        "exclude": [{"type": "pattern", "pattern": "uni4E0*"}],
    }
    plan = merge_(manager, body_={"dryRun": True, "selection": selection})
    # 600 changed, uni4E00–uni4E0F left out, the glyph made comes (U+9FA0),
    # the one deleted too (it was an ideograph); the pair 2/3 is out.
    assert plan["counts"]["glyphs"] == 600 - 16 + 2
    assert plan["counts"]["areas"].get("kerning", 0) == 0
    size = len(json.dumps(seen["catalog"]))
    print(f"preview {seconds:.2f} s, catalog {size / 1e6:.2f} MB, {seen['left']} units")


def test_the_components_read_without_reading_the_whole_file():
    from fontra_hive.partialmerge import _components, components_in

    files = cjk_files(50)
    for path, data in files.items():
        if path.startswith("glyphs/"):
            assert list(components_in(data)) == _components(json.loads(data)), path
    tricky = glyph_json("x", [], [], ["氵", 'q"uote'])
    tricky["layers"][BOLD]["glyph"]["components"].append(
        {"name": "b", "customData": {"k": [1, 2]}}  # a list inside: read whole
    )
    assert components_in(dump(tricky)) == ("氵", 'q"uote', "b")
    assert components_in(dump(glyph_json("y", [square(0, 0, 1, 1)], []))) == ()
