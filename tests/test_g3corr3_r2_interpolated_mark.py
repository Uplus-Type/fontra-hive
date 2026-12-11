"""g3-corr3, G3R-2 (claude/audit-securite-2026-12-11-g3-reverification.md):
the mark of a layer Hive interpolated for the .glyphs
(``com.fontrahive.interpolated``) is written by the export alone
(``mark_interpolated``), never from the userData Hive keeps (b), nor are the
keys of fontra-glyphs (``xyz.fontra.*``); what is left out is said. And the
import is careful: a marked master layer whose glyph has other traces of a
source at that master is kept, and said."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from test_glyphs_export import export_to, imported  # noqa: E402

from fontra_hive import glyphsexport as ge  # noqa: E402
from fontra_hive import glyphsimport as gi  # noqa: E402

KEY = "com.fontrahive.glyphs.userData"


def _set(package, glyph, layer, value):
    s4.edit_glyph(package, glyph, lambda g: g.layers[layer].customData.__setitem__(KEY, value))


def test_a_forged_mark_is_not_written_and_the_master_stays(tmp_path):
    package = imported(tmp_path / "p")
    first = tmp_path / "first.glyphs"
    export_to(package, first)
    mark = gi.drawing_print(s4.layer_of(s4.glyph_of(s4.raw_of(first), "A"), s4.LIGHT))
    _set(package, "A", s4.LIGHT, {gi.INTERPOLATED: mark, "xyz.fontra.layer-name": "x", "mine": 1})
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    layer = s4.layer_of(s4.glyph_of(s4.raw_of(out), "A"), s4.LIGHT)
    userData = layer.get("userData") or {}
    assert gi.INTERPOLATED not in userData and userData.get("mine") == 1
    assert userData.get("xyz.fontra.layer-name") != "x"
    said = " ".join(report.to_json().get("problems", []))
    assert f"userData.{gi.INTERPOLATED}" in said and "userData.xyz.fontra.layer-name" in said, said
    again = imported(tmp_path / "again", source=out)
    sources = s4.custom_of(again, "A")["sources"]
    assert any(s[1] == s4.LIGHT or s[2] == s4.LIGHT for s in sources), sources


def test_a_glyphs_user_data_drops_the_same_keys(tmp_path):
    package = imported(tmp_path / "p")
    s4.edit_glyph(package, "H", lambda g: g.customData.__setitem__(KEY, {gi.INTERPOLATED: "x", "ok": 2}))
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    userData = s4.glyph_of(s4.raw_of(out), "H").get("userData") or {}
    assert gi.INTERPOLATED not in userData and userData.get("ok") == 2
    assert any("glyph's userData" in p for p in report.to_json()["problems"])


def test_kept_user_data_pure():
    said = []
    assert ge.kept_user_data({gi.INTERPOLATED: "a", "xyz.fontra.source-name": "b", "c": 1}, said) == {"c": 1}
    assert sorted(said) == [f"userData.{gi.INTERPOLATED}", "userData.xyz.fontra.source-name"]
    assert ge.kept_user_data("x", said) == {}
    assert ge.kept_user_data(None) == {}


def _master(layerId, marked=True, **more):
    layer = {"layerId": layerId, "shapes": [], **more}
    if marked:
        layer["userData"] = {gi.INTERPOLATED: "m"}
    return layer


def test_the_import_does_not_trust_a_mark_with_other_traces():
    masters = ["L", "B"]
    plain = {"layers": [_master("L"), _master("B", marked=False)]}
    assert gi.interpolated_doubt(plain, plain["layers"][0], masters) is None
    # A bracket layer at that master, not marked: a source was there.
    withBracket = {
        "layers": [_master("L"), _master("B", marked=False), {"layerId": "x", "associatedMasterId": "L", "attr": {"axisRules": [{"min": 1}]}}]
    }
    assert gi.interpolated_doubt(withBracket, withBracket["layers"][0], masters)
    # The bracket layer Hive interpolated with it (marked): trusted.
    marked = {"layers": [_master("L"), _master("B", marked=False), {"layerId": "x", "associatedMasterId": "L", "userData": {gi.INTERPOLATED: "m"}}]}
    assert gi.interpolated_doubt(marked, marked["layers"][0], masters) is None
    # A brace layer attached to that master: its own place.
    brace = {"layers": [_master("L"), _master("B", marked=False), {"layerId": "y", "associatedMasterId": "L", "attr": {"coordinates": [600]}, "name": "{600}"}]}
    assert gi.interpolated_doubt(brace, brace["layers"][0], masters) is None
    # A background drawn.
    drawn = {"layers": [_master("L", background={"shapes": [{"nodes": []}]}), _master("B", marked=False)]}
    assert gi.interpolated_doubt(drawn, drawn["layers"][0], masters)
    # Every master layer marked.
    every = {"layers": [_master("L"), _master("B")]}
    assert gi.interpolated_doubt(every, every["layers"][0], masters)


def test_a_doubtful_layer_is_said():
    from fontra_hive import importer

    report = gi.ImportReport(interpolatedDoubtful=["A/Light"])
    told = importer.glyphs_told(report)
    assert any("A (Light)" in line and "not trusted" in line for line in told), told
