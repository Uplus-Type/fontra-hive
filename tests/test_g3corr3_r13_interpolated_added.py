"""g3-corr3, G3R-13 (claude/audit-securite-2026-12-11-g3-reverification.md):
a layer Hive interpolated for the .glyphs is taken out at the import only if
what Hive keeps of a layer beside its drawing is what the export wrote:
guides, metrics keys, annotations, hints, attributes, a userData of its own,
an anchor's orientation other than its anchor's in the glyph's masters.
Otherwise it is kept as a layer changed in GlyphsApp, and said."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
import test_g3s4_masters as m  # noqa: E402

from fontra_hive import glyphsimport, importer  # noqa: E402


def _reimport(tmp_path, change):
    _, out, _ = m.exported_with_semibold(tmp_path)
    raw = s4.raw_of(out)
    change(s4.layer_of(s4.glyph_of(raw, "I"), m.SEMIBOLD), raw)
    changed = s4.write_glyphs(raw, tmp_path / "changed.glyphs")
    return s4.run(glyphsimport.apply(changed, m._converted(tmp_path, changed)))


@pytest.mark.parametrize(
    "what",
    ["guides", "metricLeft", "annotations", "hints", "attr", "userData"],
)
def test_something_added_keeps_the_layer(tmp_path, what):
    def change(layer, raw):
        if what == "guides":
            layer["guides"] = [{"pos": (0, 400)}]
        elif what == "metricLeft":
            layer["metricLeft"] = "H"
        elif what == "annotations":
            layer["annotations"] = [{"pos": (10, 10), "text": "look", "type": "Text"}]
        elif what == "hints":
            layer["hints"] = [{"horizontal": 1, "origin": (0, 0), "target": (0, 1), "type": "Stem"}]
        elif what == "attr":
            layer["attr"] = {"color": 2}
        else:
            layer["userData"] = {**(layer.get("userData") or {}), "mine": 1}

    report = _reimport(tmp_path, change)
    assert "I/SemiBold" in report.interpolatedKept, report.to_json()
    assert any("I (SemiBold)" in line for line in importer.glyphs_told(report))


def test_nothing_added_takes_it_out(tmp_path):
    report = _reimport(tmp_path, lambda layer, raw: None)
    assert "I/SemiBold" in report.interpolatedOut


def test_an_orientation_as_the_masters_have_it_is_not_added():
    raw = {
        "layers": [
            {"layerId": "L", "anchors": [{"name": "top", "orientation": "center"}]},
            {"layerId": "S", "anchors": [{"name": "top", "orientation": "center"}], "userData": {glyphsimport.INTERPOLATED: "m"}},
        ]
    }
    assert glyphsimport.interpolated_added(raw, raw["layers"][1], 3) == []
    raw["layers"][1]["anchors"][0]["orientation"] = "right"
    assert glyphsimport.interpolated_added(raw, raw["layers"][1], 3) == ["an anchor's orientation"]
