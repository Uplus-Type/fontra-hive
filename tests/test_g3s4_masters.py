"""g3-s4, the constat of Jérémie (11 December 2026, 9 h 06 – 9 h 12): a master
of Hive (a font source that is not sparse, here SemiBold at Weight 500) that
only a few glyphs have was exported as a master GlyphsApp found empty in all
the others (« Incompatible masters »), and first.

- The masters keep Hive's order (Fontra writes a package's sources in the
  order of their ids: an id that sorts first came first): Light, SemiBold,
  Bold.
- A glyph without a source at a master gets a layer interpolated there by
  Hive, marked in its userData (``com.fontrahive.interpolated``, a print of
  the drawing written); its brackets too.
- Imported again unchanged: those layers are taken out, the glyphs are
  interpolated at SemiBold again, as in Hive; a layer changed in GlyphsApp
  stays, a source of its glyph, and the import says it.

GlyphsHiveTest is HiveTest (the project of dev). With HIVE_KEEP_GLYPHS, the
file for GlyphsApp 3 (to open, save without change, and import again)."""

import copy
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as bench  # noqa: E402
import glyphsdiff  # noqa: E402

SEMIBOLD = "5c1e9f2a"  # an id Fontra could give, which sorts before Light's
INTERPOLATED = "com.fontrahive.interpolated"


def add_semibold(package, glyphs=("H", "n"), at=500):
    """SemiBold at Weight ``at`` (design), as Fontra's Sources panel adds a
    source (Light's line metrics), and a source of it in ``glyphs`` only
    (their Light layer, 20 units wider)."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import GlyphSource, Layer

    async def go():
        backend = getFileSystemBackend(package)
        try:
            sources = dict(await backend.getSources())
            semibold = copy.deepcopy(sources[bench.LIGHT])
            semibold.name, semibold.location = "SemiBold", {"Weight": at}
            sources[SEMIBOLD] = semibold
            await backend.putSources(sources)
            glyphMap = await backend.getGlyphMap()
            for name in glyphs:
                glyph = await backend.getGlyph(name)
                layer = copy.deepcopy(glyph.layers[bench.LIGHT])
                layer.customData.pop("com.glyphsapp.layer.layerId", None)
                layer.glyph.xAdvance += 20
                glyph.sources.append(GlyphSource(name="", layerName=SEMIBOLD, locationBase=SEMIBOLD))
                glyph.layers[SEMIBOLD] = Layer(glyph=layer.glyph)
                await backend.putGlyph(name, glyph, glyphMap[name])
        finally:
            await backend.aclose()

    bench.run(go())


def font_of(package) -> dict:
    """Each glyph's sources (name, base, place) and the drawing of each, in
    the order of their bases (fontra-glyphs reads them in the masters'
    order)."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            out = {}
            for name in await backend.getGlyphMap():
                glyph = await backend.getGlyph(name)
                out[name] = sorted(
                    (
                        (s.name, s.locationBase, dict(s.location), unstructure(glyph.layers[s.layerName].glyph))
                        for s in glyph.sources
                    ),
                    key=lambda item: (str(item[1]), str(sorted(item[2].items()))),
                )
            return out, list((await backend.getSources()).keys())
        finally:
            await backend.aclose()

    return bench.run(go())


def masters_of(raw):
    return [m["name"] for m in raw["fontMaster"]]


def shape_print(layer):
    """What GlyphsApp compares for compatibility: the shapes (contours by
    their nodes' types, components by glyph) and the anchors' names."""
    shapes = [
        ("c", s["ref"]) if "ref" in s else ("p", tuple(n[2] for n in s.get("nodes") or []))
        for s in layer.get("shapes") or []
    ]
    return shapes, sorted(a.get("name") for a in layer.get("anchors") or [])


def assert_compatible(raw):
    """Each glyph has a layer at each master, the master layers alike, and a
    bracket layer at each master for each of its ranges."""
    ids = [m["id"] for m in raw["fontMaster"]]
    for glyph in raw["glyphs"]:
        layers = {L["layerId"]: L for L in glyph["layers"] if not L.get("associatedMasterId")}
        assert sorted(layers) == sorted(ids), (glyph["glyphname"], sorted(layers))
        prints = {str(shape_print(layers[i])) for i in ids}
        assert len(prints) == 1, (glyph["glyphname"], prints)
        ranges = {}
        for L in glyph["layers"]:
            if "axisRules" in (L.get("attr") or {}):
                ranges.setdefault(str(L["attr"]["axisRules"]), set()).add(L["associatedMasterId"])
        for rule, masters in ranges.items():
            assert masters == set(ids), (glyph["glyphname"], rule, masters)


def exported_with_semibold(tmp_path):
    package = bench.imported(tmp_path / "one")
    add_semibold(package)
    out = tmp_path / "semibold.glyphs"
    report = bench.export_to(package, out)
    assert not report.refused, report.to_json()
    return package, out, report


def test_the_order_and_a_layer_for_each_master(tmp_path):
    bench.needs_glyphs()
    package, out, report = exported_with_semibold(tmp_path)
    raw = bench.raw_of(out)
    assert masters_of(raw) == ["Light", "SemiBold", "Bold"]
    # Light is the default (first): no Variable Font Origin.
    assert "Variable Font Origin" not in [p.get("name") for p in raw.get("customParameters") or []]
    assert_compatible(raw)
    # The glyphs that have SemiBold keep it as Hive has it, unmarked.
    H = bench.layer_of(bench.glyph_of(raw, "H"), SEMIBOLD)
    assert H["width"] == 670 and INTERPOLATED not in (H.get("userData") or {})
    # The others: interpolated, marked with the print of what is written.
    from fontra_hive import glyphsimport as gi

    I = bench.layer_of(bench.glyph_of(raw, "I"), SEMIBOLD)
    assert I["width"] == 157  # 130 + (210 − 130) × 1/3, rounded
    assert I["userData"][INTERPOLATED] == gi.drawing_print(I)
    assert "I/SemiBold" in report.interpolated and "H/SemiBold" not in report.interpolated
    # dollar's bracket: a bracket layer at SemiBold too, marked.
    dollar = bench.glyph_of(raw, "dollar")
    brackets = [L for L in dollar["layers"] if L.get("associatedMasterId") == SEMIBOLD]
    assert len(brackets) == 1 and INTERPOLATED in brackets[0]["userData"]
    assert brackets[0]["attr"]["axisRules"]
    # The components of an interpolated layer stay where Hive puts them.
    Aacute = bench.layer_of(bench.glyph_of(raw, "Aacute"), SEMIBOLD)
    assert all(s.get("alignment") == -1 for s in Aacute["shapes"] if "ref" in s)
    bench.keep(out, "GlyphsHiveTest-SemiBold.glyphs")


def test_imported_again_unchanged_is_the_font_before(tmp_path):
    bench.needs_glyphs()
    package, out, _ = exported_with_semibold(tmp_path)
    from fontra_hive import glyphsimport

    before, _ = font_of(package)
    again = bench.imported(tmp_path / "again", source=out)
    after, sourceIds = font_of(again)
    assert SEMIBOLD in sourceIds
    assert sorted(after) == sorted(before)
    for name in before:
        assert [s[:3] for s in after[name]] == [s[:3] for s in before[name]], name
    # No SemiBold source added to the glyphs.
    assert [n for n in after if any(s[1] == SEMIBOLD for s in after[n])] == ["H", "n"]
    assert [s[3] for s in after["H"]] == [s[3] for s in before["H"]]
    # Exported again: the same file.
    out2 = tmp_path / "again.glyphs"
    bench.export_to(again, out2)
    assert out2.read_bytes() == out.read_bytes(), glyphsdiff.summary(glyphsdiff.diff(out, out2))


def test_what_the_import_says(tmp_path):
    bench.needs_glyphs()
    from fontra_hive import glyphsimport, importer

    _, out, _ = exported_with_semibold(tmp_path)
    report = bench.run(glyphsimport.apply(out, _converted(tmp_path, out)))
    assert "I/SemiBold" in report.interpolatedOut and not report.interpolatedKept
    assert any(where.startswith("dollar/SemiBold") for where in report.interpolatedOut)
    assert importer.glyphs_told(report) == []


def _converted(tmp_path, source):
    """The .fontra fontra-glyphs makes of ``source``, without Hive's pass."""
    from fontra.backends import getFileSystemBackend
    from fontra.backends.copy import copyFont

    destination = tmp_path / "converted.fontra"

    async def go():
        src = getFileSystemBackend(source)
        dst = getFileSystemBackend(destination) if destination.exists() else None
        from fontra.backends.fontra import FontraBackend

        dst = FontraBackend.createFromPath(destination)
        try:
            await copyFont(src, dst)
        finally:
            await src.aclose()
            await dst.aclose()

    bench.run(go())
    return destination


def test_a_layer_changed_in_glyphsapp_is_kept(tmp_path):
    """I's SemiBold layer changed (as in GlyphsApp: one node moved, saved
    with its mark): I gains a SemiBold source, the others do not; the
    import says it."""
    bench.needs_glyphs()
    from fontra_hive import glyphsimport, importer

    package, out, _ = exported_with_semibold(tmp_path)
    raw = bench.raw_of(out)
    I = bench.layer_of(bench.glyph_of(raw, "I"), SEMIBOLD)
    node = list(I["shapes"][0]["nodes"][0])
    node[0] += 7
    I["shapes"][0]["nodes"][0] = tuple(node)
    # GlyphsApp writes the date and its own userData: not in the print.
    raw["date"] = "2026-12-11 10:00:00 +0000"
    changed = bench.write_glyphs(raw, tmp_path / "changed.glyphs")
    bench.keep(changed, "GlyphsHiveTest-SemiBold-I-changed.glyphs")

    again = bench.imported(tmp_path / "again", source=changed)
    after, _ = font_of(again)
    withSemiBold = sorted(n for n in after if any(s[1] == SEMIBOLD for s in after[n]))
    assert withSemiBold == ["H", "I", "n"]
    report = bench.run(glyphsimport.apply(changed, _converted(tmp_path, changed)))
    assert report.interpolatedKept == ["I/SemiBold"]
    told = importer.glyphs_told(report)
    assert any("I (SemiBold)" in line for line in told), told


def test_the_mark_ignores_what_glyphsapp_changes_alone():
    """The print: not the keys' order, the userData, a component's
    alignment, 100 written 100.0; the drawing, yes."""
    from fontra_hive import glyphsimport as gi

    layer = {
        "layerId": "X",
        "shapes": [
            {"closed": 1, "nodes": [(10, 0, "l"), (20.0, 5, "c"), (30, 5, "cs")]},
            {"pos": (100, 0), "ref": "acutecomb", "alignment": -1},
        ],
        "anchors": [{"name": "top", "pos": (300, 700)}],
        "width": 600,
    }
    other = {
        "width": 600.0,
        "userData": {INTERPOLATED: "x", "com.example": 1},
        "anchors": [{"pos": (300.0, 700.0), "name": "top", "orientation": "center"}],
        "shapes": [
            {"nodes": [[10, 0, "l"], [20, 5, "c"], [30, 5, "cs"]], "closed": 1},
            {"ref": "acutecomb", "pos": (100, 0)},
        ],
        "layerId": "X",
    }
    assert gi.drawing_print(layer) == gi.drawing_print(other)
    moved = copy.deepcopy(layer)
    moved["shapes"][1]["pos"] = (101, 0)
    assert gi.drawing_print(moved) != gi.drawing_print(layer)
    smooth = copy.deepcopy(layer)
    smooth["shapes"][0]["nodes"][2] = (30, 5, "c")
    assert gi.drawing_print(smooth) != gi.drawing_print(layer)
    wider = dict(layer, width=601)
    assert gi.drawing_print(wider) != gi.drawing_print(layer)


def test_a_font_without_template(tmp_path):
    """Born in Hive (no template): the skeleton has SemiBold in Hive's order,
    a layer for each master; imported again, the font before."""
    bench.needs_glyphs()
    package = bench.without_template(bench.imported(tmp_path / "one"))
    add_semibold(package)
    before, _ = font_of(package)
    out = tmp_path / "born.glyphs"
    report = bench.skeleton_export(package, out)
    assert report.skeleton and not report.refused, report.to_json()
    raw = bench.raw_of(out)
    assert masters_of(raw) == ["Light", "SemiBold", "Bold"]
    assert_compatible(raw)
    bench.keep(out, "GlyphsHiveTest-SemiBold-born.glyphs")
    again = bench.imported(tmp_path / "again", source=out)
    after, _ = font_of(again)
    assert sorted(n for n in after if any(s[1] == SEMIBOLD for s in after[n])) == ["H", "n"]
    out2 = tmp_path / "born2.glyphs"
    bench.export_to(again, out2)
    assert glyphsdiff.is_empty(glyphsdiff.diff(out, out2)), glyphsdiff.summary(glyphsdiff.diff(out, out2))


def test_the_order_of_the_masters():
    """Hive's order is Fontra's Sources panel's (by place); with a file,
    its masters keep their order, a master added in Hive goes after the
    master before it in Hive's order (first when none is)."""
    from fontra_hive import glyphssettings as gs

    axes = [{"name": "Weight", "minValue": 100, "defaultValue": 300, "maxValue": 900}]
    masters = [["b", {"location": {"Weight": 900}}], ["l", {"location": {"Weight": 300}}]]
    template = [["l", {}], ["b", {}]]
    added = masters + [["0new", {"location": {"Weight": 500}}], ["xl", {"location": {"Weight": 100}}]]
    assert [k for k, _ in gs.order_like_template(added, template, axes)] == ["xl", "l", "0new", "b"]
    assert [k for k, _ in gs.hive_order(added, axes)] == ["xl", "l", "0new", "b"]
    # The file's own order stays, even when it is not Hive's.
    template = [["b", {}], ["l", {}]]
    assert [k for k, _ in gs.order_like_template(masters, template, axes)] == ["b", "l"]
