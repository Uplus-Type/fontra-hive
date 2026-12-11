"""g3-s4, decision e (brief G3 § 5.3): a component's automatic alignment
and attachment anchor, set in the GlyphsApp panel (the component's
customData, fontra-glyphs' keys ``com.glyphsapp.component.alignment`` and
``.anchor``), go to the file and come back; the export freezes no
component whose alignment Hive sets (``0``, automatic, too), in a font
without template and in a master added in Hive; a bracket made of a
component (g3-corr2) likewise.

The panel's section is tested in test_g3s4_e_components_js.py."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as bench  # noqa: E402
import glyphsdiff  # noqa: E402

ALIGNMENT = "com.glyphsapp.component.alignment"
ANCHOR = "com.glyphsapp.component.anchor"


def components_of(rawLayer):
    return [s for s in rawLayer.get("shapes") or [] if "ref" in s]


def test_set_in_hive_and_back(tmp_path):
    bench.needs_glyphs()

    package = bench.imported(tmp_path / "p")

    def set_them(glyph):
        A, acute = glyph.layers[bench.LIGHT].glyph.components
        A.customData[ALIGNMENT] = -1  # automatic alignment off
        acute.customData[ALIGNMENT] = 0  # back on
        acute.customData[ANCHOR] = "top"

    bench.edit_glyph(package, "Aacute", set_them)
    out = tmp_path / "out.glyphs"
    report = bench.export_to(package, out)
    assert report.written == ["Aacute"], report.to_json()
    light = bench.layer_of(bench.glyph_of(bench.raw_of(out), "Aacute"), bench.LIGHT)
    A, acute = components_of(light)
    assert A["alignment"] == -1
    assert "alignment" not in acute and acute["anchor"] == "top"
    # Only that layer changed.
    differences = glyphsdiff.diff(bench.HIVETEST, out)
    assert list(differences["glyphs"]["changed"]) == ["Aacute"], glyphsdiff.summary(differences)
    bench.keep(out, "g3s4-e-components.glyphs")

    again = bench.imported(tmp_path / "again", source=out)
    comps = bench.custom_of(again, "Aacute")["components"][bench.LIGHT]
    assert comps == [("A", {ALIGNMENT: -1}), ("acutecomb", {ANCHOR: "top"})]
    out2 = tmp_path / "out2.glyphs"
    bench.export_to(again, out2)
    assert out2.read_bytes() == out.read_bytes()


def test_the_way_round_of_hivetest(tmp_path):
    bench.needs_glyphs()
    _, out1, _, _ = bench.round_trip(tmp_path, bench.HIVETEST)
    assert glyphsdiff.is_empty(glyphsdiff.diff(bench.HIVETEST, out1))


def test_a_font_without_template_freezes_only_what_hive_does_not_set(tmp_path):
    bench.needs_glyphs()

    package = bench.without_template(bench.imported(tmp_path / "p"))

    def automatic(glyph):
        glyph.layers[bench.LIGHT].glyph.components[0].customData[ALIGNMENT] = 0

    bench.edit_glyph(package, "Aacute", automatic)
    out = tmp_path / "born.glyphs"
    report = bench.skeleton_export(package, out)
    assert report.skeleton, report.to_json()
    Aacute = bench.glyph_of(bench.raw_of(out), "Aacute")
    light = components_of(bench.layer_of(Aacute, bench.LIGHT))
    bold = components_of(bench.layer_of(Aacute, bench.BOLD))
    assert "alignment" not in light[0]  # set automatic in Hive: left automatic
    assert light[1]["alignment"] == -1  # the file's
    assert bold[0]["alignment"] == -1  # no setting: frozen, as before
    bench.keep(out, "g3s4-e-born.glyphs")
    again = bench.imported(tmp_path / "again", source=out)
    out2 = tmp_path / "born2.glyphs"
    bench.export_to(again, out2)
    assert glyphsdiff.is_empty(glyphsdiff.diff(out, out2)), glyphsdiff.summary(glyphsdiff.diff(out, out2))


def test_a_bracket_made_of_a_component(tmp_path):
    """dollar's bracket holds a component of H (as a pair dollar → H makes
    it, g3-corr2): its alignment set in Hive goes to dollar's bracket layer."""
    bench.needs_glyphs()
    from fontra.core.classes import Component, StaticGlyph

    package = bench.imported(tmp_path / "p")

    def of_component(glyph):
        for i, (layerName, layer) in enumerate(sorted(glyph.layers.items())):
            if layerName.endswith("background"):
                continue
            layer.glyph = StaticGlyph(xAdvance=layer.glyph.xAdvance, components=[Component(name="H")])
            if i == 0:
                layer.glyph.components[0].customData[ALIGNMENT] = -1

    bench.edit_glyph(package, "dollar.BRACKET.varAlt01", of_component)
    out = tmp_path / "out.glyphs"
    report = bench.export_to(package, out)
    assert not report.refused and "dollar" in report.written, report.to_json()
    dollar = bench.glyph_of(bench.raw_of(out), "dollar")
    brackets = [L for L in dollar["layers"] if "axisRules" in (L.get("attr") or {})]
    shapes = [components_of(L) for L in brackets]
    assert sorted(len(s) for s in shapes) == [1, 1]
    assert sorted(str(s[0].get("alignment")) for s in shapes) == ["-1", "None"]

    package2 = bench.without_template(bench.imported(tmp_path / "p2"))
    bench.edit_glyph(package2, "dollar.BRACKET.varAlt01", of_component)
    out2 = tmp_path / "born.glyphs"
    bench.skeleton_export(package2, out2)
    dollar = bench.glyph_of(bench.raw_of(out2), "dollar")
    brackets = [L for L in dollar["layers"] if "axisRules" in (L.get("attr") or {})]
    # No setting: frozen; set in Hive: as Hive has it.
    assert sorted(components_of(L)[0].get("alignment") for L in brackets) == [-1, -1]
