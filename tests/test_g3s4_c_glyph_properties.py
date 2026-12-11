"""g3-s4, decision c (brief G3 § 5.3): a glyph's properties of GlyphsApp
(category, subcategory, script, production name, case, direction, note,
tags) in ``com.fontrahive.glyphs.glyph`` of the glyph's customData, read at
import and written back; Fontra's lock (``fontra.glyph.locked``) written
``locked = 1``, and a glyph locked in the file locked in Hive.

The panel's line is tested in test_g3s4_c_glyph_properties_js.py."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as bench  # noqa: E402
import glyphsdiff  # noqa: E402

H_PROPERTIES = {
    "category": "Letter",
    "subCategory": "Uppercase",
    "script": "latin",
    "production": "uni0048",
    "case": "upper",
    "direction": "LTR",
    "note": "The stems set the others.",
    "tags": ["stem", "test"],
}


def rich(raw):
    H = bench.glyph_of(raw, "H")
    H.update(H_PROPERTIES)
    bench.glyph_of(raw, "n")["locked"] = 1


def test_kept_at_import(tmp_path):
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)
    H = bench.custom_of(package, "H")["glyph"]
    assert H[gi.GLYPH] == H_PROPERTIES and gi.LOCKED not in H
    n = bench.custom_of(package, "n")["glyph"]
    assert n[gi.GLYPH] == {} and n[gi.LOCKED] is True
    assert gi.GLYPH not in bench.custom_of(package, "o")["glyph"]


def test_the_way_round(tmp_path):
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    one, out1, two, _ = bench.round_trip(tmp_path, source)
    assert glyphsdiff.is_empty(glyphsdiff.diff(source, out1)), glyphsdiff.summary(glyphsdiff.diff(source, out1))
    for name in ("H", "n", "o"):
        assert bench.custom_of(two, name)["glyph"] == bench.custom_of(one, name)["glyph"]
    assert bench.no_hive_keys_in_user_data(out1) == []


def test_changed_in_hive(tmp_path):
    """A property changed, one taken off, a glyph locked, one unlocked: the
    file says it; imported again, the same; exported again, the same file."""
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)

    def h(glyph):
        glyph.customData[gi.GLYPH] = {**glyph.customData[gi.GLYPH], "category": "Symbol", "note": None, "tags": ["stem"]}

    def lock(glyph):
        glyph.customData[gi.LOCKED] = True

    def unlock(glyph):
        del glyph.customData[gi.LOCKED]

    def new_property(glyph):
        glyph.customData[gi.GLYPH] = {"production": "uni006F"}

    bench.edit_glyph(package, "H", h)
    bench.edit_glyph(package, "A", lock)
    bench.edit_glyph(package, "n", unlock)
    bench.edit_glyph(package, "o", new_property)
    out = tmp_path / "out.glyphs"
    report = bench.export_to(package, out)
    raw = bench.raw_of(out)
    H = bench.glyph_of(raw, "H")
    assert H["category"] == "Symbol" and "note" not in H and H["tags"] == ["stem"] and H["production"] == "uni0048"
    assert bench.glyph_of(raw, "A")["locked"] == 1
    assert "locked" not in bench.glyph_of(raw, "n")
    assert bench.glyph_of(raw, "o")["production"] == "uni006F"
    # Only these glyphs changed, only in these keys.
    differences = glyphsdiff.diff(source, out)
    assert sorted(differences["glyphs"]["changed"]) == ["A", "H", "n", "o"], glyphsdiff.summary(differences)
    assert set(report.propertiesWritten) >= {"A", "H", "n", "o"}
    bench.keep(out, "g3s4-c-changed.glyphs")

    again = bench.imported(tmp_path / "again", source=out)
    assert bench.custom_of(again, "H")["glyph"][gi.GLYPH] == {
        k: v for k, v in {**H_PROPERTIES, "category": "Symbol", "tags": ["stem"]}.items() if k != "note"
    }
    assert bench.custom_of(again, "A")["glyph"][gi.LOCKED] is True
    assert gi.LOCKED not in bench.custom_of(again, "n")["glyph"]
    out2 = tmp_path / "out2.glyphs"
    bench.export_to(again, out2)
    assert out2.read_bytes() == out.read_bytes()


def test_a_project_imported_before_keeps_the_file_s(tmp_path):
    """Imported before g3-s4 (no key): the properties and the lock of the
    template stay as they are."""
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)

    def before(glyph):
        glyph.customData.pop(gi.GLYPH, None)
        glyph.customData.pop(gi.LOCKED, None)

    bench.edit_glyph(package, "H", before)
    bench.edit_glyph(package, "n", before)
    out = tmp_path / "out.glyphs"
    bench.export_to(package, out)
    assert glyphsdiff.is_empty(glyphsdiff.diff(source, out)), glyphsdiff.summary(glyphsdiff.diff(source, out))


def test_a_font_without_template(tmp_path):
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.without_template(bench.imported(tmp_path / "p", source=source))
    out = tmp_path / "born.glyphs"
    report = bench.skeleton_export(package, out)
    assert report.skeleton and not report.refused, report.to_json()
    raw = bench.raw_of(out)
    H = bench.glyph_of(raw, "H")
    assert {k: H[k] for k in H_PROPERTIES} == H_PROPERTIES
    assert bench.glyph_of(raw, "n")["locked"] == 1
    assert "category" not in bench.glyph_of(raw, "o")  # GlyphsApp makes it from the name
    bench.keep(out, "g3s4-c-born.glyphs")
    again = bench.imported(tmp_path / "again", source=out)
    assert bench.custom_of(again, "H")["glyph"][gi.GLYPH] == H_PROPERTIES
    out2 = tmp_path / "born2.glyphs"
    bench.export_to(again, out2)
    assert glyphsdiff.is_empty(glyphsdiff.diff(out, out2)), glyphsdiff.summary(glyphsdiff.diff(out, out2))
