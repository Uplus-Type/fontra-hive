"""Lot g3-corr8: the findings of g3-reverif5 on the brackets of glyphs that
have few sources, or sources placed by position (audit of 15 December 2026,
``claude/audit-securite-2026-12-15-g3-reverification-5.md``): the server's
handler, the panel's functions in Node, the real export and import."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")
sys.path.insert(0, str(pathlib.Path(__file__).parent))

from g3corr8_bench import (  # noqa: E402
    advances,
    panel_bracket,
    place_sources,
    put_font_source,
    server_bracket,
)
from test_glyphs_skeleton import hiveborn  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402

# --- G3R5-2: a location names only the axes off their default ----------------------------

HIVEBORN_DEFAULTS = {"Weight": 150, "Width": 0}
AXES = [
    {"name": "Weight", "minValue": 100, "defaultValue": 400, "maxValue": 900, "mapping": [[100, 10], [400, 50], [900, 90]]},
    {"name": "Width", "minValue": 0, "defaultValue": 0, "maxValue": 100},
    {"name": "Italic", "values": [0, 1], "defaultValue": 0},
]
MASTERS = {
    "regular": {"location": {"Weight": 50, "Width": 0, "Italic": 0}},
    "bold": {"location": {"Weight": 90}},
    "boldwide": {"location": {"Weight": 90, "Width": 100}},
    "bolditalic": {"location": {"Weight": 90, "Italic": 1}},
}


def at(glyph):
    defaults = bs.axis_defaults(bs.design_axes(AXES))
    found = {m: bs.master_source(glyph, m, MASTERS, defaults) for m in MASTERS}
    return {m: s["layerName"] for m, s in found.items() if s is not None}


def test_the_defaults_are_every_axis_in_design_coordinates():
    axes = bs.design_axes(AXES)
    assert axes == [("Weight", 10, 90), ("Width", 0, 100)]
    assert bs.axis_defaults(axes) == {"Weight": 50, "Width": 0, "Italic": 0}


def test_a_source_is_at_the_one_master_whose_whole_place_it_has():
    def glyph(*sources, axes=()):
        return {"axes": list(axes), "sources": [{"layerName": n, "locationBase": b, "location": w} for n, b, w in sources]}

    # Written sparse: the axes left out are at their default, the discrete one too.
    assert at(glyph(("r", None, {}), ("b", None, {"Weight": 90}))) == {"regular": "r", "bold": "b"}
    assert at(glyph(("w", None, {"Weight": 90, "Width": 100}))) == {"boldwide": "w"}
    assert at(glyph(("i", None, {"Weight": 90, "Italic": 1}))) == {"bolditalic": "i"}
    # Written whole; with an axis the font has no more.
    assert at(glyph(("b", None, {"Weight": 90, "Width": 0, "Italic": 0, "Gone": 3}))) == {"bold": "b"}
    # Based on a font source, moved from it: where it is, not where it is based.
    assert at(glyph(("m", "regular", {"Weight": 90}))) == {"bold": "m"}
    # Between the masters, and at a pole of the glyph's own axis: at none.
    assert at(glyph(("x", None, {"Weight": 70}))) == {}
    assert at(glyph(("p", "bold", {"pole": 1}), axes=[{"name": "pole"}])) == {}
    # The based one first, whatever the order.
    assert at(glyph(("placed", None, {"Weight": 90}), ("based", "bold", {})))["bold"] == "based"


@pytest.fixture
def four_corners(tmp_path):
    """HiveBorn (Weight, Width) with a fourth master, Bold Wide, where A has no
    source; A's sources placed as Fontra writes them, and one of them between
    the masters."""
    package = hiveborn().write(tmp_path / "hb")
    put_font_source(package, "boldwide", "wide", "Bold Wide", {"Weight": 850, "Width": 100})
    return package


def test_the_server_and_the_panel_take_each_placed_source_at_its_own_master(tmp_path, four_corners):
    based = advances(server_bracket(four_corners, "A", {"Weight": (500, 850)}))
    place_sources(four_corners, "A", defaults=HIVEBORN_DEFAULTS)
    found = {
        "server": advances(server_bracket(four_corners, "A", {"Weight": (500, 850)})),
        "panel": advances(panel_bracket(tmp_path, four_corners, "A", {"Weight": [500, 850]})),
    }
    assert found == {"server": based, "panel": based}
    assert based.get("boldwide", 700) == 700  # never Bold's 500
