"""Lot g3-s5d, point 2: the summary of the ``.glyphs`` export no longer lists the
layers Hive interpolates for the masters or the brackets (the list can be very
long). The other lines stay: the GlyphsApp-compatible note, the rules made by
hand, the glyphs left out, the copies of a bracket that cannot be interpolated."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from fontra_hive.glyphsexport import NOT_COMPATIBLE_NOTE, ExportReport  # noqa: E402

LAYERS = [f"A{n}/AD914185-{n:04d}" for n in range(300)]


def test_the_interpolated_layers_are_not_in_the_summary():
    report = ExportReport(written=["A"], interpolated=LAYERS)
    summary = report.summary()
    assert summary == "Glyphs: 1 glyph written"
    assert "interpolated" not in summary and "AD914185" not in summary
    # The report still has them, for what reads it (the JSON of the export).
    assert report.to_json()["interpolated"] == LAYERS
    assert report.to_json()["summary"] == summary
    # One layer says nothing either.
    assert "layer" not in ExportReport(written=["A"], interpolated=LAYERS[:1]).summary()


def test_the_other_lines_stay():
    hand = "rule testrule (A → A.alt): not written into the .glyphs as bracket layers"
    copy = (
        "A.BRACKET.varAlt01: no source at SemiBold, and it cannot be interpolated there "
        "(its sources are not compatible): a copy of its drawing at Light is written"
    )
    report = ExportReport(
        written=["A", "B"],
        decomposed=["Aflat"],
        refused=["R.alt: reason"],
        interpolated=LAYERS,
        notes=[NOT_COMPATIBLE_NOTE],
        problems=[hand, copy],
    )
    summary = report.summary()
    assert "1 decomposed: Aflat" in summary
    assert "1 left out: R.alt" in summary
    assert NOT_COMPATIBLE_NOTE in summary
    # The problems are named by what comes before the colon, as before.
    assert summary.endswith("2 problems: rule testrule (A → A.alt), A.BRACKET.varAlt01"), summary
    assert "interpolated for the masters" not in summary and "AD914185" not in summary
    # Same order as before: the glyphs, decomposed, left out, the note, the problems.
    order = [summary.index(text) for text in ("2 glyphs written", "decomposed", "left out", NOT_COMPATIBLE_NOTE, "2 problems")]
    assert order == sorted(order)
