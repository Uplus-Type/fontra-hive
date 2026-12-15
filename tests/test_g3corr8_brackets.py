"""Lot g3-corr8: the findings of g3-reverif5 on the brackets of glyphs that
have few sources, or sources placed by position (audit of 15 December 2026,
``claude/audit-securite-2026-12-15-g3-reverification-5.md``): the server's
handler, the panel's functions in Node, the real export and import."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")
sys.path.insert(0, str(pathlib.Path(__file__).parent))

import glyphsdiff  # noqa: E402
from g3corr8_bench import (  # noqa: E402
    Bench,
    add_source,
    advances,
    drawn,
    edit_glyph,
    font_sources,
    keep_sources,
    make_pair,
    panel_bracket,
    place_sources,
    put_font_source,
    run,
    server_bracket,
)
from test_g3corr2_rules import ReadOnlyError, add_glyph_like, add_rules, read, rule, rules_change  # noqa: E402
from test_g3s4_masters import SEMIBOLD, add_semibold  # noqa: E402
from test_glyphs_export import compile_with_fontc, export_to, find_fontc, imported  # noqa: E402
from test_glyphs_skeleton import hiveborn, skeleton_export  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402

A1 = "A.BRACKET.varAlt01"


def raw_glyph(path, name):
    return next(g for g in glyphsdiff.load(path)["glyphs"] if g["glyphname"] == name)


def bracket_layers(path, name) -> dict:
    """``{master id: raw bracket layer}`` of a glyph of a .glyphs file."""
    return {
        L["associatedMasterId"]: L
        for L in raw_glyph(path, name)["layers"]
        if (L.get("attr") or {}).get("axisRules")
    }


# --- G3R5-2: a location names only the axes off their default ----------------------------

HIVEBORN_DEFAULTS = {"Weight": 150, "Width": 0}
AXES = [
    {"name": "Weight", "minValue": 100, "defaultValue": 400, "maxValue": 900, "mapping": [[100, 10], [400, 50], [900, 90]]},
    {"name": "Width", "minValue": 0, "defaultValue": 0, "maxValue": 100},
    {"name": "Italic", "values": [0, 1], "defaultValue": 0},
]
MASTERS = {
    "regular": {"location": {"Weight": 50, "Width": 0, "Italic": 0}},
    "bold": {"location": {"Weight": 90}},
    "boldwide": {"location": {"Weight": 90, "Width": 100}},
    "bolditalic": {"location": {"Weight": 90, "Italic": 1}},
}


def at(glyph):
    defaults = bs.axis_defaults(bs.design_axes(AXES))
    found = {m: bs.master_source(glyph, m, MASTERS, defaults) for m in MASTERS}
    return {m: s["layerName"] for m, s in found.items() if s is not None}


def test_the_defaults_are_every_axis_in_design_coordinates():
    axes = bs.design_axes(AXES)
    assert axes == [("Weight", 10, 90), ("Width", 0, 100)]
    assert bs.axis_defaults(axes) == {"Weight": 50, "Width": 0, "Italic": 0}


def test_a_source_is_at_the_one_master_whose_whole_place_it_has():
    def glyph(*sources, axes=()):
        return {"axes": list(axes), "sources": [{"layerName": n, "locationBase": b, "location": w} for n, b, w in sources]}

    # Written sparse: the axes left out are at their default, the discrete one too.
    assert at(glyph(("r", None, {}), ("b", None, {"Weight": 90}))) == {"regular": "r", "bold": "b"}
    assert at(glyph(("w", None, {"Weight": 90, "Width": 100}))) == {"boldwide": "w"}
    assert at(glyph(("i", None, {"Weight": 90, "Italic": 1}))) == {"bolditalic": "i"}
    # Written whole; with an axis the font has no more.
    assert at(glyph(("b", None, {"Weight": 90, "Width": 0, "Italic": 0, "Gone": 3}))) == {"bold": "b"}
    # Based on a font source, moved from it: where it is, not where it is based.
    assert at(glyph(("m", "regular", {"Weight": 90}))) == {"bold": "m"}
    # Between the masters, and at a pole of the glyph's own axis: at none.
    assert at(glyph(("x", None, {"Weight": 70}))) == {}
    assert at(glyph(("p", "bold", {"pole": 1}), axes=[{"name": "pole"}])) == {}
    # The based one first, whatever the order.
    assert at(glyph(("placed", None, {"Weight": 90}), ("based", "bold", {})))["bold"] == "based"


@pytest.fixture
def four_corners(tmp_path):
    """HiveBorn (Weight, Width) with a fourth master, Bold Wide, where A has no
    source; A's sources placed as Fontra writes them, and one of them between
    the masters."""
    package = hiveborn().write(tmp_path / "hb")
    put_font_source(package, "boldwide", "wide", "Bold Wide", {"Weight": 850, "Width": 100})
    return package


def test_the_server_and_the_panel_take_each_placed_source_at_its_own_master(tmp_path, four_corners):
    based = advances(server_bracket(four_corners, "A", {"Weight": (500, 850)}))
    place_sources(four_corners, "A", defaults=HIVEBORN_DEFAULTS)
    found = {
        "server": advances(server_bracket(four_corners, "A", {"Weight": (500, 850)})),
        "panel": advances(panel_bracket(tmp_path, four_corners, "A", {"Weight": [500, 850]})),
    }
    assert found == {"server": based, "panel": based}
    assert based.get("boldwide", 700) == 700  # never Bold's 500


# --- G3R5-1: the bracket of a glyph with placed sources goes to the .glyphs ---------------


def test_the_bracket_of_placed_sources_is_in_the_glyphs_file_and_comes_back(tmp_path):
    """The same bracket layers, at the same masters, as the same glyph with
    based sources; imported again, the same bracket."""
    written, back = {}, {}
    for label in ("based", "placed"):
        package = imported(tmp_path / label)
        if label == "placed":
            place_sources(package, "A")
        make_pair(package, "A", "A.new")
        out = tmp_path / f"{label}.glyphs"
        report = export_to(package, out)
        assert not report.problems, report.problems
        written[label] = {m: (L["name"], L["width"], L["shapes"], L["attr"]) for m, L in bracket_layers(out, "A").items()}
        assert set(written[label]) == set(font_sources(package))
        glyphs, _, _ = read(imported(tmp_path / f"{label}-again", source=out), [A1])
        back[label] = advances(glyphs[A1])
    assert written["placed"] == written["based"] and back["placed"] == back["based"]


def test_two_axes_each_bracket_layer_goes_to_its_own_master(tmp_path, four_corners):
    """No template, locations written without the axes at their default: the
    bracket layer of Bold is Bold's, the one of Bold Wide is Bold Wide's."""
    place_sources(four_corners, "A", defaults=HIVEBORN_DEFAULTS)
    from fontra_hive import glyphscompat as gc

    gc.stamp_package(four_corners, True)
    make_pair(four_corners, "A", "A.new", lo=500, manager=True)
    out = tmp_path / "o.glyphs"
    skeleton_export(four_corners, out)
    names = {m["id"]: m["name"] for m in glyphsdiff.load(out)["fontMaster"]}
    parent = {L["layerId"]: L["width"] for L in raw_glyph(out, "A")["layers"] if not L.get("associatedMasterId")}
    found = {m: L["width"] for m, L in bracket_layers(out, "A").items()}
    assert len(found) == 4 and found == parent, (names, found, parent)


def test_a_bracket_source_placed_at_a_master_is_written_too(tmp_path):
    """A source of the bracket itself, added in Hive by position."""
    package = imported(tmp_path / "p")
    make_pair(package, "A", "A.new")
    place_sources(package, A1)
    report = export_to(package, tmp_path / "o.glyphs")
    assert set(bracket_layers(tmp_path / "o.glyphs", "A")) == set(font_sources(package)), report.problems


def substitutions(path) -> dict:
    """``{glyph: replacement}`` of the GSUB's feature variations."""
    from fontTools.ttLib import TTFont

    gsub, found = TTFont(path)["GSUB"].table, {}
    for record in gsub.FeatureVariations.FeatureVariationRecord:
        for substitution in record.FeatureTableSubstitution.SubstitutionRecord:
            for index in substitution.Feature.LookupListIndex:
                for subtable in gsub.LookupList.Lookup[index].SubTable:
                    found.update(getattr(getattr(subtable, "ExtSubTable", subtable), "mapping", {}))
    return found


def test_the_ttf_has_the_bracket_of_placed_sources(tmp_path):
    fontc = find_fontc()
    if fontc is None:
        pytest.skip("fontc is not installed")
    package = imported(tmp_path / "p")
    place_sources(package, "A")
    make_pair(package, "A", "A.new")
    export_to(package, tmp_path / "o.glyphs")
    compile_with_fontc(fontc, tmp_path / "o.glyphs", tmp_path / "o.ttf")
    assert substitutions(tmp_path / "o.ttf").get("A") == A1


# --- G3R5-3: a parent without any drawing is refused, wherever its pair goes ---------------


@pytest.mark.parametrize("target", ["A.new", "A.alt"])
def test_a_parent_without_drawing_is_refused_and_nothing_changed(tmp_path, target):
    package = imported(tmp_path / "p")
    keep_sources(package, "A", [])

    async def go():
        async with Bench(package) as b:
            await add_glyph_like(b, "H", "A.alt")
            before = await b.glyphMap(), await b.rules()
            with pytest.raises(ReadOnlyError, match=r"A has no drawing .* Draw A first\. Nothing changed\."):
                await add_rules(b, rule("Ces", {"A": target}, ("Weight", 650, 900)))
            assert before == (await b.glyphMap(), await b.rules())

    run(go())


def test_the_range_of_a_bracket_made_before_may_still_change(tmp_path):
    """The control: the bracket is there, its parent has lost its drawing since."""
    package = imported(tmp_path / "p")
    make_pair(package, "A", "A.new")
    keep_sources(package, "A", [])

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            after = {**before, "rules": [dict(r) for r in before["rules"]]}
            mine = next(r for r in after["rules"] if "A" in r["substitutions"])
            mine["conditionSets"] = [{"conditions": [{"name": "Weight", "minValue": 700, "maxValue": 900}]}]
            mine["substitutions"] = {"A": mine["substitutions"]["A"]}
            await b.edit(*rules_change(before, after))
            return [r["name"] for r in (await b.rules())["rules"] if "A" in r["substitutions"]]

    assert run(go()) == ["BRACKET.Weight_700_900"]


# --- G3R5-4, G3R5-5: a layer Hive interpolates for a bracket is the export's ----------------


ALIGNMENT, ATTACHED = "com.glyphsapp.component.alignment", "com.glyphsapp.component.anchor"
ORIENTATION = "com.fontrahive.glyphs.orientation"


@pytest.fixture
def between(tmp_path):
    """HiveTest with a third master, SemiBold (500), where A and Aacute have no
    source, and a source of theirs between the masters (700): SemiBold is
    filled for their bracket."""
    package = imported(tmp_path / "p")
    add_semibold(package)
    light, bold = [k for k in font_sources(package) if k != SEMIBOLD]

    def wider(drawing):
        drawing.xAdvance += 51
        for component in drawing.components:
            component.transformation.translateX += 31

    for name in ("A", "Aacute"):
        add_source(package, name, bold, {"Weight": 700}, wider)
    return package


def test_the_components_of_a_filled_layer_keep_their_place_in_glyphsapp(tmp_path, between):
    """The automatic alignment off and the anchor kept, in the server's layer,
    the panel's, and the one the export writes for the parent: the same."""
    light = next(k for k, v in font_sources(between).items() if v.name == "Light")

    def automatic(glyph):
        for source in glyph.sources:
            for component in glyph.layers[source.layerName].glyph.components:
                component.customData = {ATTACHED: "top"} if component.name == "acutecomb" else {}

    edit_glyph(between, "Aacute", automatic)
    made = server_bracket(between, "Aacute")
    components = {c[0]: c[3] for c in drawn(made)[SEMIBOLD][2]}
    assert components == {"A": {ALIGNMENT: -1}, "acutecomb": {ATTACHED: "top", ALIGNMENT: -1}}
    # A layer copied, not interpolated, stays as it is.
    assert {c[0]: c[3] for c in drawn(made)[light][2]} == {"A": {}, "acutecomb": {ATTACHED: "top"}}
    assert [c[3] for c in drawn(panel_bracket(tmp_path, between, "Aacute"))[SEMIBOLD][2]] == list(components.values())
    make_pair(between, "Aacute", "Aacute.new")
    out = tmp_path / "o.glyphs"
    export_to(between, out)

    def shapes(layer):
        return [(s["ref"], s.get("alignment"), s.get("anchor")) for s in layer["shapes"]]

    parent = next(L for L in raw_glyph(out, "Aacute")["layers"] if L["layerId"] == SEMIBOLD)
    assert shapes(bracket_layers(out, "Aacute")[SEMIBOLD]) == shapes(parent)
    assert [s[1] for s in shapes(parent)] == [-1, -1]


def test_the_anchors_of_a_filled_layer_keep_their_orientation(tmp_path, between):
    def turn(glyph):
        for source in glyph.sources:
            for anchor in glyph.layers[source.layerName].glyph.anchors:
                anchor.customData = {ORIENTATION: "center"}

    edit_glyph(between, "A", turn)
    for made in (server_bracket(between, "A"), panel_bracket(tmp_path, between, "A")):
        anchors = drawn(made)[SEMIBOLD][3]
        assert anchors and all(a[3] == str({ORIENTATION: "center"}) for a in anchors), anchors


def test_a_filled_layer_is_rounded_alike_by_the_server_the_panel_and_the_export(tmp_path, between):
    """SemiBold is half way between Light and 700 on this axis: an odd
    difference gives a half, which goes up everywhere."""
    for name in ("A", "Aacute"):
        server, panel = drawn(server_bracket(between, name)), drawn(panel_bracket(tmp_path, between, name))
        assert server == panel, name
        advance, coordinates, components, anchors = server[SEMIBOLD]
        numbers = [advance, *coordinates, *(v for c in components for v in c[1:3]), *(v for a in anchors for v in a[1:3])]
        assert all(v == int(v) for v in numbers), (name, numbers)
        make_pair(between, name, f"{name}.new", name=f"Ces {name}")
        out = tmp_path / f"{name}.glyphs"
        export_to(between, out)
        parent = next(L for L in raw_glyph(out, name)["layers"] if L["layerId"] == SEMIBOLD)
        bracket = bracket_layers(out, name)[SEMIBOLD]
        for key in ("width", "shapes", "anchors"):
            assert bracket.get(key) == parent.get(key), (name, key)


def test_a_half_goes_up_not_to_the_even_unit():
    rounded = bs._rounded_glyph({"xAdvance": 690.5, "path": {"coordinates": [0.5, -0.5, 2.5, 1.49]}, "anchors": [{"name": "top", "x": 2.5, "y": 1}]})
    assert (rounded["xAdvance"], rounded["path"]["coordinates"], rounded["anchors"][0]["x"]) == (691, [1, 0, 3, 1], 3)


# --- G3R5-6: a bracket has sources at its parent's masters (Jérémie, 15 December 2026, b) ---


def masters_of(glyph) -> list:
    return [s.get("locationBase") for s in glyph["sources"]]


def both(tmp_path, package, name):
    server, panel = server_bracket(package, name), panel_bracket(tmp_path, package, name)
    assert drawn(server) == drawn(panel)
    return server


@pytest.mark.parametrize("kept", [0, 1])
def test_one_source_one_bracket_source_the_same_drawing(tmp_path, kept):
    package = imported(tmp_path / "p")
    mine = list(font_sources(package))[kept]
    keep_sources(package, "A", [mine])
    made = both(tmp_path, package, "A")
    assert masters_of(made) == [mine] and advances(made)[mine] == [650, 730][kept]


def test_a_master_only_a_few_glyphs_have_is_not_in_the_bracket(tmp_path):
    package = imported(tmp_path / "p")
    add_semibold(package)
    made = both(tmp_path, package, "A")
    assert masters_of(made) == [k for k in font_sources(package) if k != SEMIBOLD]
    assert SEMIBOLD in masters_of(both(tmp_path, package, "H"))  # H has a source there


def test_a_source_between_the_masters_has_the_bracket_at_all_of_them(tmp_path, between):
    made = both(tmp_path, between, "A")
    assert masters_of(made) == list(font_sources(between))


def test_an_only_source_between_the_masters_is_copied_at_the_default_one(tmp_path):
    package = imported(tmp_path / "p")
    light, bold = font_sources(package)
    add_source(package, "A", bold, {"Weight": 700})

    def only(glyph):
        glyph.sources = [s for s in glyph.sources if s.layerName == "between"]
        glyph.layers = {"between": glyph.layers["between"]}

    edit_glyph(package, "A", only)
    made = both(tmp_path, package, "A")
    assert masters_of(made) == [light] and advances(made)[light] == 730


def test_a_pole_of_the_glyphs_own_axis_is_no_place_between_the_masters():
    axes = bs.design_axes(AXES)
    glyph = {
        "axes": [{"name": "pole"}],
        "sources": [
            {"layerName": "a", "locationBase": "regular", "location": {}},
            {"layerName": "b", "locationBase": "regular", "location": {"pole": 1}},
        ],
        "layers": {"a": {}, "b": {}},
    }
    assert bs.bracket_masters(glyph, MASTERS, axes) == ["regular"]


@pytest.mark.parametrize("case", ["one source", "a third master", "a component"])
def test_a_file_not_touched_comes_back_as_the_font_it_was(tmp_path, case):
    """The export gives the parent and its bracket a layer at each master; an
    import of the file, nothing changed, has the sources the font had."""
    package = imported(tmp_path / "p")
    target = "A.new"
    if case == "a third master":
        add_semibold(package)
    else:
        keep_sources(package, "A", [list(font_sources(package))[0]])
    if case == "a component":
        target = "A.alt"

        async def alt():
            async with Bench(package) as b:
                await add_glyph_like(b, "H", "A.alt")

        run(alt())
    make_pair(package, "A", target)
    out = tmp_path / "o.glyphs"
    report = export_to(package, out)
    assert not report.problems, report.problems
    masters = {m["id"] for m in glyphsdiff.load(out)["fontMaster"]}
    layers = raw_glyph(out, "A")["layers"]
    assert {L["layerId"] for L in layers if not L.get("associatedMasterId")} == masters
    assert set(bracket_layers(out, "A")) == masters
    before, _, _ = read(package, ["A", A1])
    after, _, _ = read(imported(tmp_path / "again", source=out), ["A", A1])
    for name in ("A", A1):
        assert advances(after[name]) == advances(before[name]), name
        assert sorted(masters_of(after[name])) == sorted(masters_of(before[name])), name
