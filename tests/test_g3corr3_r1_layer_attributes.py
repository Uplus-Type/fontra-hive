"""g3-corr3, G3R-1 (claude/audit-securite-2026-12-11-g3-reverification.md):
the attributes of a layer kept by Hive (d, ``com.fontrahive.glyphs.
layerAttributes``) never write ``axisRules`` nor ``coordinates``: those make
a bracket or a brace layer, and only the export (the bracket's info) and
fontra-glyphs (the source's place) write them. A forged key is said in the
export's problems; the rest of the attributes is written."""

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

KEY = "com.fontrahive.glyphs.layerAttributes"


def _forge(package, value, glyph="A", layer=s4.LIGHT):
    s4.edit_glyph(package, glyph, lambda g: g.layers[layer].customData.__setitem__(KEY, value))


@pytest.mark.parametrize(
    "forged",
    [
        {"axisRules": [{"min": 500}]},
        {"coordinates": [600]},
        {"axisRules": [{"min": 500}], "coordinates": [600], "color": 3},
    ],
    ids=["axisRules", "coordinates", "both-and-a-color"],
)
def test_a_master_layer_stays_a_master_layer(tmp_path, forged):
    package = imported(tmp_path / "p")
    _forge(package, {"attr": forged})
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    layer = s4.layer_of(s4.glyph_of(s4.raw_of(out), "A"), s4.LIGHT)
    attr = layer.get("attr") or {}
    assert "axisRules" not in attr and "coordinates" not in attr, attr
    if "color" in forged:
        assert attr.get("color") == 3
    said = " ".join(report.to_json().get("problems", []))
    for key in ("axisRules", "coordinates"):
        if key in forged:
            assert f"attr.{key}" in said, said


def test_a_bracket_layer_keeps_its_rule(tmp_path):
    """The bracket layers of dollar (HiveTest): their ``axisRules`` come
    from the bracket's info."""
    package = imported(tmp_path / "p")
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    rules = [
        (L.get("attr") or {}).get("axisRules")
        for L in s4.glyph_of(s4.raw_of(out), "dollar")["layers"]
        if (L.get("attr") or {}).get("axisRules")
    ]
    assert rules


def test_kept_attributes_pure():
    said = []
    assert ge.kept_attributes({"attr": {"axisRules": [1], "color": 2}, "vertWidth": 5}, said) == {
        "attr": {"color": 2},
        "vertWidth": 5,
    }
    assert said == ["attr.axisRules"]
    said = []
    assert ge.kept_attributes({"attr": "x"}, said) == {} and said == ["attr not of its form"]
    assert ge.kept_attributes(None) == {}
    assert ge.kept_attributes({"attr": {"coordinates": [1]}}) == {}
