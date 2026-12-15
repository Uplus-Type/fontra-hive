"""Lot g3-corr9 (Jérémie's decision of 15 December 2026, § 12.6 point 1 of
``claude/g3-s5-option-glyphsapp-compatible.md``): a master the parent was given
after its bracket was made. A has Light only, its bracket is made, then A
receives Bold: the export writes the bracket layer Hive interpolates at Bold,
marked; an import takes it out when it was not touched, the bracket as it was
(no source added, never the parent's drawing), and keeps it, said, when it was
changed in GlyphsApp."""

from __future__ import annotations

import copy
import pathlib
import shutil
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")
sys.path.insert(0, str(pathlib.Path(__file__).parent))

import g3s4_bench as bench  # noqa: E402
import glyphsdiff  # noqa: E402
from g3corr8_bench import Bench, advances, drawn, edit_glyph, font_sources, keep_sources, make_pair, run  # noqa: E402
from test_g3corr2_rules import add_glyph_like, read  # noqa: E402
from test_g3corr8_brackets import A1, bracket_layers, raw_glyph, substitutions  # noqa: E402
from test_g3s4_masters import SEMIBOLD, _converted, add_semibold  # noqa: E402
from test_glyphs_export import compile_with_fontc, export_to, find_fontc, imported  # noqa: E402
from test_glyphs_skeleton import skeleton_export  # noqa: E402

from fontra_hive import glyphsimport as gi  # noqa: E402

LIGHT, BOLD = bench.LIGHT, bench.BOLD


def late(tmp_path, *, template=True, target="A.new", first=LIGHT, then=BOLD):
    """A with its source at ``first`` only, its bracket made, then A given its
    source at ``then``. ``template``: the project came from a .glyphs;
    ``target``: ``A.new`` (the bracket is a copy) or ``A.alt``, a glyph of the
    font (the bracket is a component of it)."""
    package = imported(tmp_path / "p")
    if not template:
        from fontra_hive import glyphscompat

        shutil.rmtree(package / "hive")
        glyphscompat.stamp_package(package, True)
    kept = {}

    def grab(glyph):
        for source in glyph.sources:
            kept[source.locationBase] = copy.deepcopy((source, glyph.layers[source.layerName]))

    edit_glyph(package, "A", grab)
    keep_sources(package, "A", [first])
    if target == "A.alt":

        async def alt():
            async with Bench(package) as b:
                await add_glyph_like(b, "H", "A.alt")

        run(alt())
    make_pair(package, "A", target, manager=True)

    def give(glyph):
        source, layer = kept[then]
        glyph.sources.append(source)
        glyph.layers[source.layerName] = layer

    edit_glyph(package, "A", give)
    return package


def write(package, out):
    if (package / "hive" / "glyphs").is_dir():
        return export_to(package, out)
    return skeleton_export(package, out)


def glyphs_of(package, names=("A", A1)):
    return read(package, list(names))[0]


def told(tmp_path, path):
    """``(report of the import's pass, what the person is told)``."""
    from fontra_hive import importer

    report = bench.run(gi.apply(path, _converted(tmp_path, path)))
    return report, importer.glyphs_told(report)


CASES = [(template, target) for template in (True, False) for target in ("A.new", "A.alt")]
each_case = pytest.mark.parametrize(
    "template, target", CASES, ids=[f"{'template' if t else 'born'}-{'copy' if g == 'A.new' else 'component'}" for t, g in CASES]
)


@each_case
def test_the_export_writes_the_bracket_at_the_late_master_marked(tmp_path, template, target):
    package = late(tmp_path, template=template, target=target)
    assert list(advances(glyphs_of(package)[A1])) == [LIGHT]
    report = write(package, tmp_path / "o.glyphs")
    assert not report.problems, report.problems
    layers = bracket_layers(tmp_path / "o.glyphs", "A")
    assert set(layers) == {LIGHT, BOLD}
    light, bold = layers[LIGHT], layers[BOLD]
    # The bracket's drawing, not A's at Bold (730).
    assert (bold["width"], bold["name"], bold["attr"]) == (light["width"], light["name"], light["attr"])
    assert bold["width"] == 650
    assert bold["userData"] == {gi.INTERPOLATED: gi.drawing_print(bold)}
    assert gi.INTERPOLATED not in (light.get("userData") or {})
    if target == "A.alt":
        assert [(s["ref"], s["alignment"]) for s in bold["shapes"]] == [("A.alt", -1)]
    else:
        assert bold["shapes"] == light["shapes"]
    # A's own master layers are A's, unmarked.
    masters = {L["layerId"]: L for L in raw_glyph(tmp_path / "o.glyphs", "A")["layers"] if not L.get("associatedMasterId")}
    assert {m: L["width"] for m, L in masters.items()} == {LIGHT: 650, BOLD: 730}
    assert not any(gi.INTERPOLATED in (L.get("userData") or {}) for L in masters.values())


def drawing(glyph, template) -> dict:
    """What each source draws. Without template, less the components' custom
    data: the skeleton writes every component of the font with its alignment
    off (``freeze_components``), the bracket's own layers too."""
    found = drawn(glyph)
    if template:
        return found
    return {m: (w, xy, [c[:3] for c in components], anchors) for m, (w, xy, components, anchors) in found.items()}


@each_case
def test_not_touched_the_bracket_comes_back_as_it_was(tmp_path, template, target):
    package = late(tmp_path, template=template, target=target)
    out = tmp_path / "o.glyphs"
    write(package, out)
    again = imported(tmp_path / "again", source=out)
    before, after = glyphs_of(package), glyphs_of(again)
    for name in ("A", A1):
        assert drawing(after[name], template) == drawing(before[name], template), name
        assert len(after[name]["sources"]) == len(before[name]["sources"]), name
    assert after[A1]["customData"][gi.BRACKET]["implicit"] == []  # nothing of the parent's
    report, said = told(tmp_path, out)
    assert any(w.startswith("A/Bold") for w in report.interpolatedOut)
    assert not report.interpolatedKept and not report.interpolatedDoubtful and said == []
    # The way round again: the same file.
    export_to(again, tmp_path / "o2.glyphs")
    assert glyphsdiff.is_empty(glyphsdiff.diff(out, tmp_path / "o2.glyphs"))


def retouch_width(layer):
    layer["width"] += 40


def retouch_range(layer):
    layer["attr"]["axisRules"][0]["min"] = 700


@each_case
def test_retouched_in_glyphsapp_it_is_kept_and_said(tmp_path, template, target):
    package = late(tmp_path, template=template, target=target)
    write(package, tmp_path / "o.glyphs")
    raw = bench.raw_of(tmp_path / "o.glyphs")
    layer = next(
        L for L in bench.glyph_of(raw, "A")["layers"]
        if L.get("associatedMasterId") == BOLD and "axisRules" in (L.get("attr") or {})
    )
    retouch_width(layer)
    changed = bench.write_glyphs(raw, tmp_path / "changed.glyphs")
    after = glyphs_of(imported(tmp_path / "again", source=changed))
    assert advances(after[A1]) == {LIGHT: 650, BOLD: 690}
    assert advances(after["A"]) == {LIGHT: 650, BOLD: 730}
    report, said = told(tmp_path, changed)
    assert len(report.interpolatedKept) == 1 and report.interpolatedKept[0].startswith("A/Bold")
    assert any("A (Bold" in line and "changed in GlyphsApp" in line for line in said), said


def test_its_range_changed_in_glyphsapp_it_is_kept_and_said(tmp_path):
    """Its drawing as written, its range another: a bracket of its own, not
    one Hive can take out without a word."""
    package = late(tmp_path)
    write(package, tmp_path / "o.glyphs")
    raw = bench.raw_of(tmp_path / "o.glyphs")
    layer = next(
        L for L in bench.glyph_of(raw, "A")["layers"]
        if L.get("associatedMasterId") == BOLD and "axisRules" in (L.get("attr") or {})
    )
    retouch_range(layer)
    changed = bench.write_glyphs(raw, tmp_path / "changed.glyphs")
    after = glyphs_of(imported(tmp_path / "again", source=changed), ("A", A1, "A.BRACKET.varAlt02"))
    assert advances(after[A1])[LIGHT] == 650
    assert after["A.BRACKET.varAlt02"] is not None
    report, said = told(tmp_path, changed)
    assert len(report.interpolatedKept) == 1 and said


def test_the_brackets_own_layer_deleted_in_glyphsapp_the_bracket_is_not_lost(tmp_path):
    package = late(tmp_path)
    write(package, tmp_path / "o.glyphs")
    raw = bench.raw_of(tmp_path / "o.glyphs")
    glyph = bench.glyph_of(raw, "A")
    glyph["layers"] = [
        L for L in glyph["layers"]
        if not (L.get("associatedMasterId") == LIGHT and "axisRules" in (L.get("attr") or {}))
    ]
    changed = bench.write_glyphs(raw, tmp_path / "changed.glyphs")
    after = glyphs_of(imported(tmp_path / "again", source=changed))
    assert after[A1] is not None and advances(after[A1])[BOLD] == 650
    assert len(told(tmp_path, changed)[0].interpolatedKept) == 1


def test_the_only_source_at_the_other_master_is_copied(tmp_path):
    """A had Bold only, then Light: a drawing without a source at the default
    does not interpolate; the bracket's is its copy, as Hive shows it."""
    package = late(tmp_path, first=BOLD, then=LIGHT)
    report = write(package, tmp_path / "o.glyphs")
    assert not report.problems, report.problems
    layers = bracket_layers(tmp_path / "o.glyphs", "A")
    assert {m: L["width"] for m, L in layers.items()} == {LIGHT: 730, BOLD: 730}
    after = glyphs_of(imported(tmp_path / "again", source=tmp_path / "o.glyphs"))
    assert advances(after[A1]) == {BOLD: 730}


def test_a_third_master_is_interpolated_between_the_brackets_sources(tmp_path):
    """The bracket at Light and Bold, then A receives SemiBold (500, a third
    of the way): what the bracket is there in Hive, rounded."""
    package = imported(tmp_path / "p")
    make_pair(package, "A", "A.new")
    add_semibold(package, glyphs=("A",))
    report = export_to(package, tmp_path / "o.glyphs")
    assert not report.problems, report.problems
    layers = bracket_layers(tmp_path / "o.glyphs", "A")
    assert {m: L["width"] for m, L in layers.items()} == {LIGHT: 650, SEMIBOLD: 677, BOLD: 730}
    xs = [n[0] for s in layers[SEMIBOLD]["shapes"] for n in s["nodes"]]
    assert all(x == int(x) for x in xs)
    parent = next(L for L in raw_glyph(tmp_path / "o.glyphs", "A")["layers"] if L["layerId"] == SEMIBOLD)
    assert parent["width"] == 670 and gi.INTERPOLATED not in (parent.get("userData") or {})
    after = glyphs_of(imported(tmp_path / "again", source=tmp_path / "o.glyphs"))
    assert set(advances(after[A1])) == {LIGHT, BOLD} and SEMIBOLD in advances(after["A"])


def test_a_bracket_that_does_not_interpolate_is_copied_and_said(tmp_path):
    """Its sources are not compatible: a copy of its default drawing, said;
    still not the parent's, and taken out again at the import."""
    package = imported(tmp_path / "p")
    make_pair(package, "A", "A.new")

    def break_bold(glyph):
        layer = next(glyph.layers[s.layerName] for s in glyph.sources if s.locationBase == BOLD)
        path = layer.glyph.path
        layer.glyph.path = type(path)(
            coordinates=path.coordinates + [0, 0, 9, 0, 9, 9],
            pointTypes=path.pointTypes + [0, 0, 0],
            contourInfo=path.contourInfo + [type(path.contourInfo[0])(endPoint=len(path.pointTypes) + 2, isClosed=True)],
        )

    edit_glyph(package, A1, break_bold)
    add_semibold(package, glyphs=("A",))
    report = export_to(package, tmp_path / "o.glyphs")
    assert [p for p in report.problems if p.startswith(f"{A1}: no source at SemiBold") and "a copy of its drawing at Light" in p]
    layers = bracket_layers(tmp_path / "o.glyphs", "A")
    assert layers[SEMIBOLD]["shapes"] == layers[LIGHT]["shapes"]
    after = glyphs_of(imported(tmp_path / "again", source=tmp_path / "o.glyphs"))
    assert set(advances(after[A1])) == {LIGHT, BOLD}


def test_a_bracket_glyphsapp_has_at_one_master_goes_back_as_it_came(tmp_path):
    """The control: a file whose bracket has a layer at Light only (GlyphsApp's
    own way to say "the parent's elsewhere") is exported as it was: no layer
    added, the master's own drawing at Bold."""

    def one(raw):
        dollar = bench.glyph_of(raw, "dollar")
        dollar["layers"] = [
            L for L in dollar["layers"]
            if not ("axisRules" in (L.get("attr") or {}) and L["associatedMasterId"] == BOLD)
        ]

    source = bench.rich_hivetest(tmp_path / "one.glyphs", one)
    package = imported(tmp_path / "p", source=source)
    info = glyphs_of(package, ["dollar.BRACKET.varAlt01"])["dollar.BRACKET.varAlt01"]["customData"][gi.BRACKET]
    assert info["implicit"] == [gi.IMPLICIT_PREFIX + BOLD]
    report = export_to(package, tmp_path / "o.glyphs")
    assert not report.interpolated and not report.problems
    assert set(bracket_layers(tmp_path / "o.glyphs", "dollar")) == {LIGHT}


def test_the_other_way_a_master_the_bracket_has_and_not_its_parent(tmp_path):
    """Not changed by this lot: A loses Bold after its bracket. The file has
    A's layer interpolated at Bold and the bracket's own; the import keeps
    both and says it does not trust the mark."""
    package = imported(tmp_path / "p")
    make_pair(package, "A", "A.new")
    keep_sources(package, "A", [LIGHT])
    export_to(package, tmp_path / "o.glyphs")
    assert {m: L["width"] for m, L in bracket_layers(tmp_path / "o.glyphs", "A").items()} == {LIGHT: 650, BOLD: 730}
    after = glyphs_of(imported(tmp_path / "again", source=tmp_path / "o.glyphs"))
    assert advances(after[A1]) == {LIGHT: 650, BOLD: 730} and advances(after["A"]) == {LIGHT: 650, BOLD: 650}
    report, said = told(tmp_path, tmp_path / "o.glyphs")
    assert report.interpolatedDoubtful == ["A/Bold"] and said


def test_the_ttf_has_the_brackets_drawing_at_the_late_master(tmp_path):
    """fontc compiles this .glyphs: at Bold the bracket is its own drawing
    (650), not A's (730)."""
    fontc = find_fontc()
    if fontc is None:
        pytest.skip("fontc is not installed")
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    package = late(tmp_path)
    write(package, tmp_path / "o.glyphs")
    compile_with_fontc(fontc, tmp_path / "o.glyphs", tmp_path / "o.ttf")
    assert substitutions(tmp_path / "o.ttf").get("A") == A1
    font = TTFont(tmp_path / "o.ttf")
    top = next(a.maxValue for a in font["fvar"].axes if a.axisTag == "wght")
    bold = instantiateVariableFont(font, {"wght": top})
    assert (bold["hmtx"]["A"][0], bold["hmtx"][A1][0]) == (730, 650)
