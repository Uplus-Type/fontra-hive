"""The units of a merge (fontra_hive.mergeunits) and the merge by units
(fontra_hive.merge.UnitMerge): a part of a branch taken, the rest left as
the target has it, and the base of what an earlier partial merge took."""

import json

import pytest

from conftest import FIXTURE
from fontra_hive import merge, mergeunits
from fontra_hive.merge import MISSING, UnitMerge, _dump_json
from fontra_hive.mergeunits import apply, unit_area, units_of

GLYPH_A = (FIXTURE / "glyphs" / "A^1.json").read_bytes()
GLYPH_INFO = (FIXTURE / "glyph-info.csv").read_bytes()
FONT_DATA = (FIXTURE / "font-data.json").read_bytes()
PATH_A = "glyphs/A^1.json"
BOLD = "MutatorSansBoldCondensed/foreground"
LIGHT = "MutatorSansLightCondensed/foreground"
WIDE = "MutatorSansLightWide/foreground"


def edit(data, change):
    glyph = json.loads(data)
    change(glyph)
    return _dump_json(glyph)


def advance(layer, dx):
    def change(glyph):
        glyph["layers"][layer]["glyph"]["xAdvance"] += dx

    return change


def x(data, layer):
    return json.loads(data)["layers"][layer]["glyph"]["xAdvance"]


class Blobs(dict):
    def put(self, data):
        if data is None:
            return None
        blob = merge._blob_id(data)
        self[blob] = data
        return blob

    def tree(self, files):
        return {path: self.put(data) for path, data in files.items() if data is not None}


# --- units ---------------------------------------------------------------------------


def test_a_glyph_is_its_own_keys_and_its_sources():
    units = units_of(PATH_A, GLYPH_A, name="A")
    assert sorted(units) == sorted(
        [("glyph", "A")] + [("source", "A", s["layerName"]) for s in json.loads(GLYPH_A)["sources"]]
    )
    # A layer no source uses stays with the glyph's own keys.
    assert list(units[("glyph", "A")]["layers"]) == ["MutatorSansLightCondensed/support"]
    assert list(units[("source", "A", LIGHT)]["layers"]) == [LIGHT]


def test_a_layer_named_after_a_source_goes_with_it():
    data = edit(GLYPH_A, lambda g: g["layers"].update({BOLD + "^background": {"glyph": {}}}))
    units = units_of(PATH_A, data, name="A")
    assert list(units[("source", "A", BOLD)]["layers"]) == [BOLD, BOLD + "^background"]


def test_sources_that_cannot_be_keyed_make_one_unit():
    def twice(glyph):
        glyph["sources"].append(dict(glyph["sources"][0]))

    data = edit(GLYPH_A, twice)
    assert not mergeunits.keyable(data, GLYPH_A)
    assert list(units_of(PATH_A, data, name="A", keyed=False)) == [("glyph", "A")]
    assert list(units_of(PATH_A, b"not json", name="A")) == [("glyph", "A")]


def test_nothing_changed_keeps_the_bytes():
    units = units_of(PATH_A, GLYPH_A, name="A")
    assert apply(PATH_A, GLYPH_A, {}, name="A") is GLYPH_A
    assert apply(PATH_A, GLYPH_A, units, name="A") is GLYPH_A
    # Built again from its units, in the order of a version: the same file.
    assert apply(PATH_A, None, units, name="A", order=(GLYPH_A,)) == GLYPH_A


def test_a_source_replaced_removed_and_added():
    theirs = edit(GLYPH_A, advance(BOLD, 10))
    bold = units_of(PATH_A, theirs, name="A")[("source", "A", BOLD)]
    data = apply(PATH_A, GLYPH_A, {("source", "A", BOLD): bold}, name="A")
    assert data == theirs
    removed = apply(PATH_A, GLYPH_A, {("source", "A", WIDE): MISSING}, name="A")
    assert WIDE not in json.loads(removed)["layers"]
    assert [s["layerName"] for s in json.loads(removed)["sources"]] == [
        LIGHT,
        BOLD,
        "MutatorSansBoldWide/foreground",
    ]
    wide = units_of(PATH_A, GLYPH_A, name="A")[("source", "A", WIDE)]
    back = apply(PATH_A, removed, {("source", "A", WIDE): wide}, name="A")
    assert units_of(PATH_A, back, name="A") == units_of(PATH_A, GLYPH_A, name="A")
    # Everything removed: no file.
    everything = {u: MISSING for u in units_of(PATH_A, GLYPH_A, name="A")}
    assert apply(PATH_A, GLYPH_A, everything, name="A") is None


def test_glyph_info_row_by_row():
    units = units_of("glyph-info.csv", GLYPH_INFO)
    assert units[("info", "A")] == {"code points": "U+0041,U+0061"}
    assert apply("glyph-info.csv", GLYPH_INFO, {("info", "A"): units[("info", "A")]}) is GLYPH_INFO
    new = apply(
        "glyph-info.csv",
        GLYPH_INFO,
        {("info", "A.alt"): MISSING, ("info", "Z"): {"code points": "U+005A"}},
    )
    rows = merge._read_glyph_info(new)
    assert "A.alt" not in rows and rows["Z"] == {"code points": "U+005A"}


def test_font_data_key_by_key():
    data = json.dumps(
        {
            "unitsPerEm": 1000,
            "axes": {"axes": []},
            "customData": {"a": 1, "fontra.projectGlyphSets": []},
        }
    ).encode()
    units = units_of("font-data.json", data)
    assert set(units) == {
        ("fontData", "unitsPerEm"),
        ("fontData", "axes"),
        ("fontData", "customData", "a"),
        ("fontData", "customData", "fontra.projectGlyphSets"),
    }
    new = apply(
        "font-data.json",
        data,
        {("fontData", "customData", "a"): MISSING, ("fontData", "unitsPerEm"): 2000},
    )
    assert json.loads(new) == {
        "unitsPerEm": 2000,
        "axes": {"axes": []},
        "customData": {"fontra.projectGlyphSets": []},
    }
    assert units_of("font-data.json", FONT_DATA)[("fontData", "sources")]


def test_the_areas_of_units():
    assert unit_area(("source", "A", BOLD)) == "glyphs"
    assert unit_area(("info", "A")) == "glyphInfo"
    assert unit_area(("pair", "kern", "A", "V")) == "kerning"
    assert unit_area(("group", "kern", "1", "O")) == "kerning"
    assert unit_area(("fontData", "fontInfo")) == "fontInfo"
    assert unit_area(("fontData", "unitsPerEm")) == "fontInfo"
    assert unit_area(("fontData", "axes")) == "axesAndSources"
    assert unit_area(("fontData", "sources")) == "axesAndSources"
    assert unit_area(("fontData", "features")) == "features"
    assert unit_area(("fontData", "conditionalSubstitutions")) == "features"
    assert (
        unit_area(("fontData", "customData", "fontra.sourceStatusFieldDefinitions"))
        == "statusDefinitions"
    )
    assert unit_area(("fontData", "customData", "fontra.projectGlyphSets")) == "pluginData"
    assert unit_area(("fontData", "customData", "com.example")) == "fontInfo"
    assert unit_area(("file", "features.txt")) == "features"
    assert unit_area(("file", "background-images/x.png")) == "glyphs"
    assert unit_area(("file", "notes.txt")) == "other"


def test_units_from_json():
    assert mergeunits.from_json(["source", "A", BOLD]) == ("source", "A", BOLD)
    assert mergeunits.from_json(["fontData", "customData", "a"]) == ("fontData", "customData", "a")
    for bad in (["source", "A"], ["fontData", "x", "y"], ["nope", "A"], "A", [], ["glyph", 3]):
        assert mergeunits.from_json(bad) is None


# --- merging by units ----------------------------------------------------------------


def three(base, ours, theirs):
    blobs = Blobs()
    return blobs, blobs.tree(base), blobs.tree(ours), blobs.tree(theirs)


def test_only_the_units_chosen_and_no_conflict_elsewhere():
    theirs = edit(edit(GLYPH_A, advance(BOLD, 10)), advance(LIGHT, 5))
    ours = edit(GLYPH_A, advance(LIGHT, -3))
    blobs, b, o, t = three({PATH_A: GLYPH_A}, {PATH_A: ours}, {PATH_A: theirs})
    um = UnitMerge(b, o, t, blobs.__getitem__)
    assert um.changed() == [
        (("source", "A", LIGHT), PATH_A, True),
        (("source", "A", BOLD), PATH_A, False),
    ]
    # Bold only: no conflict on Light, which main keeps.
    result = um.merge(units={("source", "A", BOLD)})
    assert result.conflicts == []
    merged = result.changes[PATH_A]
    assert x(merged, BOLD) == x(GLYPH_A, BOLD) + 10
    assert x(merged, LIGHT) == x(GLYPH_A, LIGHT) - 3
    # Light chosen: its conflict, and only it.
    result = um.merge(units={("source", "A", LIGHT)})
    assert [c.parts for c in result.conflicts] == [[f"layer {LIGHT}"]]
    # Nothing chosen: nothing changes.
    result = um.merge(units=set())
    assert (result.changes, result.conflicts, result.theirs_only) == ({}, [], [])
    # Everything: the same as the merge of the trees.
    whole = merge.merge_trees(b, o, t, blobs.__getitem__)
    assert [c.to_json() for c in um.merge().conflicts] == [c.to_json() for c in whole.conflicts]


def test_a_file_made_or_deleted_on_the_branch():
    blobs, b, o, t = three(
        {PATH_A: GLYPH_A},
        {PATH_A: GLYPH_A},
        {"glyphs/B^1.json": GLYPH_A.replace(b'"A"', b'"B"', 1)},
    )
    um = UnitMerge(b, o, t, blobs.__getitem__)
    changed = um.changed()
    assert {u[0][1] for u in changed} == {"A", "B"}
    # Not chosen: neither made nor deleted.
    assert um.merge(units=set()).changes == {}
    made = um.merge(units={u for u, p, _ in changed if u[1] == "B"})
    assert list(made.changes) == ["glyphs/B^1.json"]
    assert json.loads(made.changes["glyphs/B^1.json"])["name"] == "B"
    gone = um.merge(units={u for u, p, _ in changed if u[1] == "A"})
    assert gone.changes == {PATH_A: None}


def test_the_base_of_a_unit_taken():
    taken = edit(GLYPH_A, advance(BOLD, 10))  # the branch's Bold, taken
    retouched = edit(taken, advance(BOLD, 1))  # then retouched on main
    bold = ("source", "A", BOLD)
    takenValue = units_of(PATH_A, taken, name="A")[bold]
    blobs, b, o, t = three({PATH_A: GLYPH_A}, {PATH_A: retouched}, {PATH_A: taken})
    # Without the base per unit: a conflict that is not one.
    assert UnitMerge(b, o, t, blobs.__getitem__).merge().conflicts
    um = UnitMerge(b, o, t, blobs.__getitem__, {PATH_A: {bold: takenValue}})
    assert um.changed() == []
    result = um.merge()
    assert result.conflicts == [] and result.changes == {}  # main keeps its retouch
    # The branch changes it again: a three-way merge against the version taken.
    again = edit(taken, lambda g: g["layers"][BOLD]["glyph"].update(yAdvance=1200))
    blobs, b, o, t = three({PATH_A: GLYPH_A}, {PATH_A: retouched}, {PATH_A: again})
    um = UnitMerge(b, o, t, blobs.__getitem__, {PATH_A: {bold: takenValue}})
    assert um.changed() == [(bold, PATH_A, True)]


def test_the_base_of_a_glyph_made_and_taken():
    made = GLYPH_A.replace(b'"A"', b'"B"', 1)
    path = "glyphs/B^1.json"
    values = {path: units_of(path, made, name="B")}
    blobs, b, o, t = three({}, {path: edit(made, advance(BOLD, 2))}, {path: made})
    um = UnitMerge(b, o, t, blobs.__getitem__, values)
    assert um.changed() == [] and um.merge().conflicts == []


def test_the_kerning_pair_by_pair():
    pytest.importorskip("fontra")

    def kerning(values, groups1=None):
        return merge._write_kerning(
            {
                "kern": {
                    "groups1": groups1 or {},
                    "groups2": {},
                    "sources": ["s1", "s2"],
                    "values": values,
                }
            }
        )

    base = kerning({"A": {"V": {"s1": -10}}})
    theirs = kerning({"A": {"V": {"s1": -20}}, "T": {"o": {"s2": -30}}}, {"O": ["O", "Q"]})
    units = units_of("kerning.csv", theirs)
    assert units[("pair", "kern", "T", "o")] == {"s2": -30}
    assert units[("group", "kern", "1", "O")] == ["O", "Q"]
    blobs, b, o, t = three({"kerning.csv": base}, {"kerning.csv": base}, {"kerning.csv": theirs})
    um = UnitMerge(b, o, t, blobs.__getitem__)
    result = um.merge(units={("pair", "kern", "A", "V")})
    after = units_of("kerning.csv", result.changes["kerning.csv"])
    assert after[("pair", "kern", "A", "V")] == {"s1": -20}
    assert ("pair", "kern", "T", "o") not in after
    assert ("group", "kern", "1", "O") not in after
