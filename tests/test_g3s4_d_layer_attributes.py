"""g3-s4, decision d (brief G3 § 5.3): a layer's attributes (color, SVG,
sbix, icolor: its ``attr`` but for the keys of a bracket or a brace layer)
and its vertical metrics (``vertWidth``, ``vertOrigin``) in
``com.fontrahive.glyphs.layerAttributes`` of the layer's customData, read at
import and written back, without any interface; a bracket layer keeps its
own attributes with its rule."""

import copy
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as bench  # noqa: E402
import glyphsdiff  # noqa: E402

COLOR_LAYER = "C0L0R000-0000-4000-8000-000000000001"
SBIX_LAYER = "5B1X0000-0000-4000-8000-000000000002"
ICOLOR_LAYER = "1C0L0R00-0000-4000-8000-000000000003"


def rich(raw):
    H = bench.glyph_of(raw, "H")
    light = bench.layer_of(H, bench.LIGHT)
    light["vertWidth"] = 1100
    light["vertOrigin"] = 80
    color = copy.deepcopy(light)
    for key in ("vertWidth", "vertOrigin"):
        color.pop(key)
    color.update({"associatedMasterId": bench.LIGHT, "layerId": COLOR_LAYER, "name": "Color 1", "attr": {"color": 1}})
    sbix = {"associatedMasterId": bench.LIGHT, "attr": {"sbixSize": 128}, "layerId": SBIX_LAYER, "name": "iColor 128", "width": 650}
    icolor = copy.deepcopy(color)
    icolor.update({"layerId": ICOLOR_LAYER, "name": "Color", "attr": {"colorPalette": "*", "svg": 1}})
    H["layers"] += [color, sbix, icolor]
    # dollar's bracket layer: an attribute beside its rule.
    dollar = bench.glyph_of(raw, "dollar")
    bracket = next(L for L in dollar["layers"] if "axisRules" in (L.get("attr") or {}))
    bracket["attr"]["color"] = 2


def test_kept_at_import(tmp_path):
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)
    layers = bench.custom_of(package, "H")["layers"]
    assert layers[bench.LIGHT][gi.LAYER_ATTRIBUTES] == {"vertWidth": 1100, "vertOrigin": 80}
    byId = {data.get(gi.GLYPHS_LAYER_ID, name): data for name, data in layers.items()}
    assert byId[COLOR_LAYER][gi.LAYER_ATTRIBUTES] == {"attr": {"color": 1}}
    assert byId[SBIX_LAYER][gi.LAYER_ATTRIBUTES] == {"attr": {"sbixSize": 128}}
    assert byId[ICOLOR_LAYER][gi.LAYER_ATTRIBUTES] == {"attr": {"colorPalette": "*", "svg": 1}}
    # The bracket layer went into its bracket glyph with its attribute, not
    # its rule (which is the bracket's info and rule).
    bracket = bench.custom_of(package, "dollar.BRACKET.varAlt01")["layers"]
    assert [d[gi.LAYER_ATTRIBUTES] for d in bracket.values() if gi.LAYER_ATTRIBUTES in d] == [{"attr": {"color": 2}}]


def test_the_way_round(tmp_path):
    bench.needs_glyphs()

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    one, out1, two, _ = bench.round_trip(tmp_path, source)
    assert glyphsdiff.is_empty(glyphsdiff.diff(source, out1)), glyphsdiff.summary(glyphsdiff.diff(source, out1))
    for name in ("H", "dollar.BRACKET.varAlt01"):
        assert bench.custom_of(two, name)["layers"] == bench.custom_of(one, name)["layers"]
    assert bench.no_hive_keys_in_user_data(out1) == []


def test_changed_layers_keep_them(tmp_path):
    """The layers rewritten by fontra-glyphs (drawing changed; the bracket's
    range changed) keep their attributes; the rule is still written."""
    bench.needs_glyphs()
    from fontra_hive import bracketsync

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)

    def wider(glyph):
        for layer in glyph.layers.values():
            layer.glyph.xAdvance += 10

    bench.edit_glyph(package, "H", wider)
    bench.edit_glyph(package, "dollar.BRACKET.varAlt01", wider)
    out = tmp_path / "out.glyphs"
    report = bench.export_to(package, out)
    assert not report.refused, report.to_json()
    raw = bench.raw_of(out)
    H = bench.glyph_of(raw, "H")
    light = bench.layer_of(H, bench.LIGHT)
    assert (light["width"], light["vertWidth"], light["vertOrigin"]) == (660, 1100, 80)
    assert bench.layer_of(H, COLOR_LAYER)["attr"] == {"color": 1}
    assert bench.layer_of(H, ICOLOR_LAYER)["attr"] == {"colorPalette": "*", "svg": 1}
    bracket = next(L for L in bench.glyph_of(raw, "dollar")["layers"] if "axisRules" in (L.get("attr") or {}))
    assert bracket["attr"]["color"] == 2 and bracket["attr"]["axisRules"]
    bench.keep(out, "g3s4-d-changed.glyphs")
    assert bracketsync  # the rule's module, imported by the export


def test_a_font_without_template(tmp_path):
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.without_template(bench.imported(tmp_path / "p", source=source))
    out = tmp_path / "born.glyphs"
    report = bench.skeleton_export(package, out)
    assert report.skeleton and not report.refused, report.to_json()
    H = bench.glyph_of(bench.raw_of(out), "H")
    light = bench.layer_of(H, bench.LIGHT)
    assert (light["vertWidth"], light["vertOrigin"]) == (1100, 80)
    assert sorted(str(L.get("attr")) for L in H["layers"] if L.get("attr")) == sorted(
        [str({"color": 1}), str({"sbixSize": 128}), str({"colorPalette": "*", "svg": 1})]
    )
    bench.keep(out, "g3s4-d-born.glyphs")
    again = bench.imported(tmp_path / "again", source=out)
    assert bench.custom_of(again, "H")["layers"][bench.LIGHT][gi.LAYER_ATTRIBUTES] == {"vertWidth": 1100, "vertOrigin": 80}
    out2 = tmp_path / "born2.glyphs"
    bench.export_to(again, out2)
    assert glyphsdiff.is_empty(glyphsdiff.diff(out, out2)), glyphsdiff.summary(glyphsdiff.diff(out, out2))
