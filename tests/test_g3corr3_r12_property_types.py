"""g3-corr3, G3R-12 (claude/audit-securite-2026-12-11-g3-reverification.md):
a glyph's properties (c) and a component's alignment and anchor (e) are
written only of the type GlyphsApp reads; otherwise the file's stays and the
export says it."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from test_glyphs_export import HIVETEST, export_to, imported  # noqa: E402

from fontra_hive import glyphsexport as ge  # noqa: E402

KEY = "com.fontrahive.glyphs.glyph"


@pytest.mark.parametrize(
    "key,value",
    [
        ("tags", "not-a-list"),
        ("tags", ["a", 3]),
        ("case", 42),
        ("case", "Upper"),
        ("direction", "up"),
        ("category", {"x": ["y"]}),
        ("note", 5),
        ("production", ["uni0048"]),
    ],
)
def test_a_property_of_the_wrong_type_is_not_written(tmp_path, key, value):
    package = imported(tmp_path / "p")
    s4.edit_glyph(package, "H", lambda g: g.customData.__setitem__(KEY, {key: value}))
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    written = s4.glyph_of(s4.raw_of(out), "H").get(key)
    original = s4.glyph_of(s4.raw_of(HIVETEST), "H").get(key)
    assert written == original, written
    assert any(f"H: not written, not of the type GlyphsApp reads: {key}" in p for p in report.to_json()["problems"])


def test_a_property_of_the_right_type_is_written(tmp_path):
    package = imported(tmp_path / "p")
    want = {"category": "Letter", "case": "upper", "direction": "LTR", "tags": ["a", "b"], "note": "n"}
    s4.edit_glyph(package, "H", lambda g: g.customData.__setitem__(KEY, want))
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    raw = s4.glyph_of(s4.raw_of(out), "H")
    assert all(raw.get(k) == v for k, v in want.items()), raw


@pytest.mark.parametrize(
    "key,value",
    [("com.glyphsapp.component.alignment", 7), ("com.glyphsapp.component.alignment", "x"), ("com.glyphsapp.component.anchor", 3)],
)
def test_a_components_setting_of_the_wrong_type_is_not_written(tmp_path, key, value):
    package = imported(tmp_path / "p")

    def forge(glyph):
        for layer in glyph.layers.values():
            for component in layer.glyph.components:
                component.customData[key] = value

    s4.edit_glyph(package, "Aacute", forge)
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    field = "alignment" if key.endswith("alignment") else "anchor"
    for layer in s4.glyph_of(s4.raw_of(out), "Aacute")["layers"]:
        for shape in layer.get("shapes") or []:
            if "ref" in shape:
                assert shape.get(field) != value, shape
    assert any("Aacute: not written, not of the type GlyphsApp reads" in p for p in report.to_json()["problems"])


def test_glyph_property_ok_pure():
    assert ge.glyph_property_ok("tags", ["a"]) and not ge.glyph_property_ok("tags", "a")
    assert ge.glyph_property_ok("case", "smallCaps") and not ge.glyph_property_ok("case", 1)
    assert ge.glyph_property_ok("direction", "RTL") and not ge.glyph_property_ok("direction", "rtl")
    assert not ge.glyph_property_ok("unknown", "x")
