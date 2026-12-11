"""g3-s4, decision b (brief G3 § 5.3): the annotations, the userData of the
font, of a glyph and of a layer, and the font's DisplayStrings are read at
import into the customData (``com.fontrahive.glyphs.userData``,
``.annotations``, ``.displayStrings``) and written back at export, without
any interface; a font without template keeps them too.

Each: the way round (import, export, import again: the same; exported again:
the same file); a font born in Hive (no template); fontra-glyphs writes none
of Hive's keys into the userData of the file."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as bench  # noqa: E402
import glyphsdiff  # noqa: E402

FONT_USER_DATA = {"com.example.font": {"kept": 1, "list": ["a", "b"]}, "plain": "text"}
GLYPH_USER_DATA = {"com.example.glyph": "H's own"}
LAYER_USER_DATA = {"com.example.layer": [1, 2, 3]}
ANNOTATIONS = [
    {"pos": (100, 200), "text": "Check this stem", "type": "Text", "width": 160},
    {"angle": 30.5, "pos": (300, 400), "type": "Arrow"},
]


def rich(raw):
    raw["userData"] = dict(FONT_USER_DATA)
    raw["DisplayStrings"] = ["HHOH", "nnonn"]
    H = bench.glyph_of(raw, "H")
    H["userData"] = dict(GLYPH_USER_DATA)
    light = bench.layer_of(H, bench.LIGHT)
    light["userData"] = dict(LAYER_USER_DATA)
    light["annotations"] = [dict(a) for a in ANNOTATIONS]


def test_kept_at_import(tmp_path):
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)
    font = bench.custom_of(package)
    assert font[gi.USER_DATA] == FONT_USER_DATA
    assert font[gi.DISPLAY_STRINGS] == ["HHOH", "nnonn"]
    H = bench.custom_of(package, "H")
    assert H["glyph"][gi.USER_DATA] == GLYPH_USER_DATA
    layer = H["layers"][bench.LIGHT]
    assert layer[gi.USER_DATA] == LAYER_USER_DATA
    assert [a["text"] for a in layer[gi.ANNOTATIONS] if "text" in a] == ["Check this stem"]
    assert gi.USER_DATA not in H["layers"][bench.BOLD]
    # A glyph without any: nothing added.
    assert gi.USER_DATA not in bench.custom_of(package, "n")["glyph"]


def test_the_way_round(tmp_path):
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    one, out1, two, _ = bench.round_trip(tmp_path, source)
    # Exported unchanged: the file it came from.
    assert glyphsdiff.is_empty(glyphsdiff.diff(source, out1)), glyphsdiff.summary(glyphsdiff.diff(source, out1))
    # Imported again: the same keys.
    for key in (gi.USER_DATA, gi.DISPLAY_STRINGS):
        assert bench.custom_of(two)[key] == bench.custom_of(one)[key]
    assert bench.custom_of(two, "H")["glyph"][gi.USER_DATA] == GLYPH_USER_DATA
    assert bench.custom_of(two, "H")["layers"][bench.LIGHT] == bench.custom_of(one, "H")["layers"][bench.LIGHT]
    assert bench.no_hive_keys_in_user_data(out1) == []


def test_a_layer_changed_in_hive_keeps_its_user_data_and_annotations(tmp_path):
    """fontra-glyphs writes the layer anew: what Hive keeps goes back on it."""
    bench.needs_glyphs()

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.imported(tmp_path / "p", source=source)

    def wider(glyph):
        glyph.layers[bench.LIGHT].glyph.xAdvance += 10

    bench.edit_glyph(package, "H", wider)
    out = tmp_path / "out.glyphs"
    report = bench.export_to(package, out)
    assert report.written == ["H"], report.to_json()
    layer = bench.layer_of(bench.glyph_of(bench.raw_of(out), "H"), bench.LIGHT)
    assert layer["width"] == 660
    assert layer["userData"] == LAYER_USER_DATA
    assert [a.get("text") for a in layer["annotations"]] == ["Check this stem", None]
    assert bench.glyph_of(bench.raw_of(out), "H")["userData"] == GLYPH_USER_DATA
    assert bench.no_hive_keys_in_user_data(out) == []


def test_a_font_without_template(tmp_path):
    """Born in Hive with these keys (a file imported, its template taken
    away): the skeleton has them; imported again and exported again: the
    same file."""
    bench.needs_glyphs()
    from fontra_hive import glyphsimport as gi

    source = bench.rich_hivetest(tmp_path / "rich.glyphs", rich)
    package = bench.without_template(bench.imported(tmp_path / "p", source=source))
    out = tmp_path / "born.glyphs"
    report = bench.skeleton_export(package, out)
    assert report.skeleton and not report.refused, report.to_json()
    raw = bench.raw_of(out)
    assert raw["userData"] == FONT_USER_DATA
    assert raw["DisplayStrings"] == ["HHOH", "nnonn"]
    H = bench.glyph_of(raw, "H")
    assert H["userData"] == GLYPH_USER_DATA
    light = bench.layer_of(H, bench.LIGHT)
    assert light["userData"] == LAYER_USER_DATA and len(light["annotations"]) == 2
    bench.keep(out, "g3s4-b-born.glyphs")

    again = bench.imported(tmp_path / "again", source=out)
    assert bench.custom_of(again)[gi.USER_DATA] == FONT_USER_DATA
    out2 = tmp_path / "born2.glyphs"
    bench.export_to(again, out2)
    assert glyphsdiff.is_empty(glyphsdiff.diff(out, out2)), glyphsdiff.summary(glyphsdiff.diff(out, out2))


def test_a_font_born_in_hive_without_any(tmp_path):
    """HiveBorn: none of these keys, nothing written."""
    bench.needs_glyphs()
    import test_glyphs_brace

    package = test_glyphs_brace.hiveborn().write(tmp_path)
    out = tmp_path / "hiveborn.glyphs"
    report = bench.skeleton_export(package, out)
    assert not report.refused, report.to_json()
    raw = bench.raw_of(out)
    assert "userData" not in raw and "DisplayStrings" not in raw
    assert all("annotations" not in L for g in raw["glyphs"] for L in g["layers"])
