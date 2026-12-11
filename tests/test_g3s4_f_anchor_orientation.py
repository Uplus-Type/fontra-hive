"""g3-s4, decision f (brief G3 § 5.3, Jérémie, 8 December 2026, 23 h 19): an
anchor's orientation (left, center, right), read at import by Hive itself
(glyphsLib leaves it out), kept with the anchor (its customData,
``com.fontrahive.glyphs.orientation``), written back at export — an anchor
made in Hive too — and never into the anchor's userData (fontra-glyphs
writes an anchor's customData there).

The panel's section is tested in test_g3s4_f_anchor_orientation_js.py."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as bench  # noqa: E402
import glyphsdiff  # noqa: E402

ORIENTATION = "com.fontrahive.glyphs.orientation"


def rich(raw):
    A = bench.glyph_of(raw, "A")
    light = bench.layer_of(A, bench.LIGHT)
    top, bottom = light["anchors"]
    top["orientation"] = "center"
    bottom["userData"] = {"com.example.anchor": 1}
    bold = bench.layer_of(A, bench.BOLD)
    bold["anchors"][0]["orientation"] = "right"


def anchors_of(rawLayer):
    return {a.get("name"): (a.get("orientation"), a.get("userData")) for a in rawLayer.get("anchors") or []}


def test_kept_at_import(tmp_path):
    bench.needs_glyphs()
    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)
    anchors = bench.custom_of(package, "A")["anchors"]
    assert anchors[bench.LIGHT] == [("top", {ORIENTATION: "center"}), ("bottom", {"com.example.anchor": 1})]
    assert anchors[bench.BOLD][0] == ("top", {ORIENTATION: "right"})


def test_the_way_round(tmp_path):
    bench.needs_glyphs()
    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    one, out1, two, _ = bench.round_trip(tmp_path, source)
    assert glyphsdiff.is_empty(glyphsdiff.diff(source, out1)), glyphsdiff.summary(glyphsdiff.diff(source, out1))
    assert bench.custom_of(two, "A")["anchors"] == bench.custom_of(one, "A")["anchors"]
    assert bench.no_hive_keys_in_user_data(out1) == []


def test_set_in_hive_on_a_layer_fontra_glyphs_writes(tmp_path):
    """A's Light layer changed (fontra-glyphs writes it anew, glyphsLib
    without orientations): top set back to left, an anchor made in Hive set
    to right; the Bold layer, untouched, keeps the file's."""
    bench.needs_glyphs()
    from fontra.core.classes import Anchor

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)

    def change(glyph):
        layer = glyph.layers[bench.LIGHT].glyph
        layer.xAdvance += 20
        layer.anchors[0].customData[ORIENTATION] = "left"
        layer.anchors.append(Anchor(name="ogonek", x=500, y=0, customData={ORIENTATION: "right"}))

    bench.edit_glyph(package, "A", change)
    out = tmp_path / "out.glyphs"
    report = bench.export_to(package, out)
    assert report.written == ["A"], report.to_json()
    A = bench.glyph_of(bench.raw_of(out), "A")
    assert anchors_of(bench.layer_of(A, bench.LIGHT)) == {
        "top": (None, None),
        "bottom": (None, {"com.example.anchor": 1}),
        "ogonek": ("right", None),
    }
    assert anchors_of(bench.layer_of(A, bench.BOLD))["top"] == ("right", None)
    assert bench.no_hive_keys_in_user_data(out) == []
    bench.keep(out, "g3s4-f-orientation.glyphs")

    again = bench.imported(tmp_path / "again", source=out)
    light = dict(bench.custom_of(again, "A")["anchors"][bench.LIGHT])
    assert light["ogonek"] == {ORIENTATION: "right"} and light["top"] == {}
    out2 = tmp_path / "out2.glyphs"
    bench.export_to(again, out2)
    assert out2.read_bytes() == out.read_bytes()


def test_a_project_imported_before_keeps_the_file_s(tmp_path):
    """No key (imported before g3-s4), the layer written anew: the
    orientation the file had stays."""
    bench.needs_glyphs()
    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)

    def before(glyph):
        for layer in glyph.layers.values():
            for anchor in layer.glyph.anchors:
                anchor.customData.pop(ORIENTATION, None)
        glyph.layers[bench.LIGHT].glyph.xAdvance += 20

    bench.edit_glyph(package, "A", before)
    out = tmp_path / "out.glyphs"
    bench.export_to(package, out)
    A = bench.glyph_of(bench.raw_of(out), "A")
    assert anchors_of(bench.layer_of(A, bench.LIGHT))["top"] == ("center", None)
    assert anchors_of(bench.layer_of(A, bench.BOLD))["top"] == ("right", None)


def test_a_font_without_template(tmp_path):
    bench.needs_glyphs()
    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.without_template(bench.imported(tmp_path / "p", source=source))
    out = tmp_path / "born.glyphs"
    report = bench.skeleton_export(package, out)
    assert report.skeleton and not report.refused, report.to_json()
    A = bench.glyph_of(bench.raw_of(out), "A")
    assert anchors_of(bench.layer_of(A, bench.LIGHT)) == {"top": ("center", None), "bottom": (None, {"com.example.anchor": 1})}
    assert bench.no_hive_keys_in_user_data(out) == []
    bench.keep(out, "g3s4-f-born.glyphs")
    again = bench.imported(tmp_path / "again", source=out)
    out2 = tmp_path / "born2.glyphs"
    bench.export_to(again, out2)
    assert glyphsdiff.is_empty(glyphsdiff.diff(out, out2)), glyphsdiff.summary(glyphsdiff.diff(out, out2))
