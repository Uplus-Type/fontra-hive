"""Lot g3-s5c, point 2: the ``.glyphs`` export of a project without the option
GlyphsApp-compatible always says a note (the Download's notice, and
*File › Export as*, show the report's summary): the project's rules are
written as rules, not as bracket layers. It is no error: the export is made.
The sentence about a rule made by hand stays, after the note. With the
option, nothing changes."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from fontra_hive import glyphsexport  # noqa: E402
from fontra_hive.glyphsexport import NOT_COMPATIBLE_NOTE, ExportReport  # noqa: E402

NOTE = (
    "This project is not GlyphsApp-compatible: its conditional substitution rules are written as rules, "
    "not as bracket layers (bracket layers that came from GlyphsApp are kept). "
    "An admin can turn GlyphsApp-compatible on in Project settings."
)


def test_the_note_and_the_summary_pure():
    assert NOT_COMPATIBLE_NOTE == NOTE
    report = ExportReport(written=["A"], notes=[NOTE], problems=["rule testrule (A → A.alt): not written"])
    summary = report.summary()
    assert NOTE in summary
    # The note first, no error ("1 problem" is the rule made by hand), then the sentence about the rule.
    assert summary.index(NOTE) < summary.index("1 problem") and summary.endswith("rule testrule (A → A.alt)")
    assert report.to_json()["notes"] == [NOTE]
    # No note: the summary is what it was.
    assert ExportReport(written=["A"]).summary() == "Glyphs: 1 glyph written"
    assert "note" not in ExportReport(written=["A"]).summary().lower()


def test_the_download_notice_keeps_the_whole_summary():
    from fontra_hive import export

    summary = ExportReport(written=["A"], notes=[NOTE], problems=["rule testrule (A → A.alt): not written"]).summary()
    assert len(summary) <= export.SUMMARY_CHARACTERS  # the notice cuts at that length: the rule's sentence stays


# --- the export itself (HiveTest, as test_g3s5_p2_without_the_option.py) -----------

from conftest import run  # noqa: E402
from test_g3s5_p2_without_the_option import gc, imported, export_to, rule  # noqa: E402


def with_a_hand_rule(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        from fontra.backends import getFileSystemBackend
        from fontra.core.classes import ConditionalSubstitutions, structure, unstructure

        backend = getFileSystemBackend(package)
        try:
            subs = unstructure(await backend.getConditionalSubstitutions())
            subs["rules"].append(rule("testrule", {"A": "A.alt"}, ("Weight", 650, 900)))
            await backend.putConditionalSubstitutions(structure(subs, ConditionalSubstitutions))
        finally:
            await backend.aclose()

    run(go())
    return package


def test_the_export_says_the_note_without_the_option_and_not_with_it(tmp_path):
    package = with_a_hand_rule(tmp_path)
    gc.stamp_package(package, False)
    off = export_to(package, tmp_path / "off.glyphs")
    assert off.notes == [NOTE]
    assert off.problems and off.problems[0].startswith("rule testrule")  # the sentence about the rule stays
    assert off.summary().index(NOTE) < off.summary().index("problem")
    assert off.to_json()["notes"] == [NOTE]
    assert (tmp_path / "off.glyphs").exists()  # no error: the file is made
    gc.stamp_package(package, True)
    on = export_to(package, tmp_path / "on.glyphs")
    assert on.notes == [] and "not GlyphsApp-compatible" not in on.summary()
    assert [p for p in on.problems if "Make it a bracket" in p]  # with the option, as it was


def test_a_project_without_a_rule_made_by_hand_says_the_note_too(tmp_path):
    package = imported(tmp_path / "p")
    gc.stamp_package(package, False)
    report = export_to(package, tmp_path / "off.glyphs")
    assert report.notes == [NOTE] and NOTE in report.summary()
