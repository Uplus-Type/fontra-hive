"""g3-corr5, G3R2-5 (claude/audit-securite-2026-12-11-g3-reverification-2.md):
``with_file_interpolations`` gave an instance the ``instanceInterpolations``
of an instance of the file at the same ``axesValues``, an instance with
``manualInterpolation`` comprised: its weights, made by hand for it, went to
another. Only the weights GlyphsApp computed are candidates now."""

from __future__ import annotations

import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from test_glyphs_export import export_to, imported  # noqa: E402

from fontra_hive import fontdiff, glyphssettings  # noqa: E402

LIGHT, BOLD = s4.LIGHT, s4.BOLD
DISPLAY = {"name": "Display", "axesValues": [600], "manualInterpolation": 1, "instanceInterpolations": {LIGHT: 0.2, BOLD: 0.8}}


def test_a_manual_instance_lends_its_weights_to_none():
    file = [copy.deepcopy(DISPLAY)]
    written = glyphssettings.with_file_interpolations([copy.deepcopy(DISPLAY), {"name": "Book", "axesValues": [600]}], file)
    assert written[0] == DISPLAY  # its own, as it is
    assert "instanceInterpolations" not in written[1]
    # Not to an instance renamed at its place either.
    written = glyphssettings.with_file_interpolations([{"name": "Display", "axesValues": [600]}], file)
    assert written == [{"name": "Display", "axesValues": [600]}]


def test_a_computed_one_at_the_same_place_is_still_found_past_a_manual_one():
    computed = {"name": "Regular", "axesValues": [600], "instanceInterpolations": {LIGHT: 0.5, BOLD: 0.5}}
    file = [copy.deepcopy(DISPLAY), copy.deepcopy(computed)]
    written = glyphssettings.with_file_interpolations([{"name": "Medium", "axesValues": [600]}], file)
    assert written[0]["instanceInterpolations"] == {LIGHT: 0.5, BOLD: 0.5}


def test_the_export_gives_a_new_instance_no_hand_made_weights(tmp_path):
    """A .glyphs with Display (manual, at Regular's place) imported; Book
    added in Hive at the same place: written without weights (GlyphsApp
    computes them), Display with its own."""

    def manual(raw):
        display = copy.deepcopy(raw["instances"][1])
        display.update(name="Display", manualInterpolation=1, instanceInterpolations={LIGHT: 0.2, BOLD: 0.8})
        raw["instances"].append(display)

    source = s4.rich_hivetest(tmp_path / "manual.glyphs", manual)
    package = imported(tmp_path / "p", source=source)
    place = s4.raw_of(source)["instances"][1]["axesValues"]

    def add_book(custom):
        custom[fontdiff.INSTANCES_KEY].append({"name": "Book", "axesValues": list(place)})

    out0 = tmp_path / "same.glyphs"
    export_to(package, out0)
    assert out0.read_bytes() == source.read_bytes()  # unchanged: the same file
    s4.edit_font_custom(package, add_book)
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    instances = {i["name"]: i for i in s4.raw_of(out)["instances"]}
    assert "instanceInterpolations" not in instances["Book"]
    assert instances["Display"]["instanceInterpolations"] == {LIGHT: 0.2, BOLD: 0.8}
    assert instances["Display"].get("manualInterpolation") == 1
