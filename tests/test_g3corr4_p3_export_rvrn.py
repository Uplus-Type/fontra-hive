"""g3-corr4, point 3 (Jérémie's decision of 11 December 2026, 13 h 19): at
the export, the .glyphs says rvrn for its brackets (no parameter Feature
for Feature Variations), as GlyphsApp does for bracket layers, and the
export says so when the rule processing said another; unless the original
.glyphs (the template) had Feature for Feature Variations itself: its
choice is kept, so that the round trip stays the same file.

And the round trip of the whole decision: a font born in Hive (rclt,
Fontra's default; no template), its first bracket refused to a designer,
made by a manager (rvrn set with it), exported, imported again."""

from __future__ import annotations

import copy
import pathlib
import shutil
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from g3corr_bench import Bench, run  # noqa: E402
from test_g3corr4_p1_bracket_rvrn import born_in_hive  # noqa: E402
from test_g3corr_export import feature_tags_of, ffv, set_feature_tags  # noqa: E402
from test_glyphs_export import HIVETEST, export_to, imported  # noqa: E402

from fontra_hive import glyphscompat  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402
from fontra_hive.glyphsexport import write_feature_tags  # noqa: E402

FFV = "Feature for Feature Variations"
SAID = "written with rvrn (no Feature for Feature Variations), as GlyphsApp does for bracket layers"


def with_ffv(tmp_path, value="rclt") -> pathlib.Path:
    """HiveTest.glyphs with Feature for Feature Variations = ``value``, as
    GlyphsApp writes it (after the font's other parameters)."""
    text = HIVETEST.read_text("utf-8")
    old = 'name = "Use Typo Metrics";\nvalue = 1;\n}\n);\ndate'
    assert text.count(old) == 1
    text = text.replace(old, f'name = "Use Typo Metrics";\nvalue = 1;\n}},\n{{\nname = "{FFV}";\nvalue = {value};\n}}\n);\ndate')
    path = tmp_path / "HiveTest-ffv.glyphs"
    path.write_text(text, "utf-8")
    return path


def test_rclt_is_written_as_rvrn_and_said(tmp_path):
    package = imported(tmp_path / "p")
    set_feature_tags(package, ["rclt"])
    out = tmp_path / "rclt.glyphs"
    report = export_to(package, out)
    assert ffv(out) == []
    assert any(SAID in p and "Rule processing is rclt" in p for p in report.problems), report.problems
    # rvrn: nothing said, no parameter.
    set_feature_tags(package, ["rvrn"])
    out2 = tmp_path / "rvrn.glyphs"
    report2 = export_to(package, out2)
    assert ffv(out2) == [] and not any("Feature for Feature Variations" in p for p in report2.problems)
    assert out2.read_bytes() == HIVETEST.read_bytes()


def test_a_glyphs_file_with_feature_for_feature_variations_comes_back_as_it_is(tmp_path):
    source = with_ffv(tmp_path)
    package = imported(tmp_path / "p", source=source, name="HiveTest.glyphs")
    assert feature_tags_of(package) == ["rclt"]
    out = tmp_path / "same.glyphs"
    report = export_to(package, out)
    assert out.read_bytes() == source.read_bytes()
    assert not any(FFV in p for p in report.problems)
    # Imported again: the same rule processing, exported again: the same file.
    again = imported(tmp_path / "again", source=out, name="HiveTest.glyphs")
    assert feature_tags_of(again) == ["rclt"]
    out2 = tmp_path / "again.glyphs"
    export_to(again, out2)
    assert out2.read_bytes() == source.read_bytes()
    # Its rule processing changed in Hive: the file keeps its choice, and says it.
    set_feature_tags(package, ["rvrn"])
    out3 = tmp_path / "rvrn.glyphs"
    report3 = export_to(package, out3)
    assert ffv(out3) == [{"name": FFV, "value": "rclt"}]
    assert any("kept as the original .glyphs has it (rclt)" in p and "Rule processing is rvrn" in p for p in report3.problems)


def test_write_feature_tags():
    from types import SimpleNamespace

    subs = lambda tags, rules=("r",): SimpleNamespace(featureTags=tags, rules=list(rules))  # noqa: E731
    # No template parameter: the parameter goes, rvrn; another rule processing is said.
    raw = {"customParameters": [{"name": "A", "value": 1}, {"name": FFV, "value": "rclt"}]}
    said = write_feature_tags(raw, subs(["rclt"]), template={"customParameters": [{"name": "A", "value": 1}]})
    assert raw["customParameters"] == [{"name": "A", "value": 1}] and said and SAID in said[0]
    raw = {"customParameters": [{"name": FFV, "value": "rclt"}]}
    assert write_feature_tags(raw, subs(["rvrn"])) == [] and "customParameters" not in raw
    assert write_feature_tags({}, subs([], rules=())) == []  # no rules: nothing said
    # The template's choice: kept as it has it, even when Hive's list lost it.
    template = {"customParameters": [{"name": "A", "value": 1}, {"name": FFV, "value": "calt"}]}
    raw = {"customParameters": [{"name": "A", "value": 1}]}
    said = write_feature_tags(raw, subs(["calt"]), template=template)
    assert raw["customParameters"] == template["customParameters"] and said == []
    said = write_feature_tags(raw, subs(["rvrn"]), template=template)
    assert raw["customParameters"] == template["customParameters"] and "kept as the original .glyphs has it (calt)" in said[0]


def test_the_round_trip_of_a_font_born_in_hive(tmp_path):
    """Born in Hive (rclt, no template); Mei's first bracket refused; Zoé's
    made, rvrn with it; the export says rvrn without a word; imported
    again: rvrn, the bracket, exported again: the same file."""
    package = born_in_hive(tmp_path)
    shutil.rmtree(package / "hive" / "glyphs")  # no template: a font born in Hive
    # GlyphsApp-compatible turned on by an admin (lot g3-s5): born in Hive,
    # the project is not, by default.
    glyphscompat.stamp_package(package, True)
    state = {}

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
            with pytest.raises(ReadOnlyError, match="Ask an admin or a manager"):
                await b.edit(change, rollback)  # Mei
            assert (await b.rules())["featureTags"] == ["rclt"] and name not in await b.glyphMap()
            await b.edit(change, rollback, who=b.manager)  # Zoé
            state["rules"] = copy.deepcopy(await b.rules())
            state["told"] = list(b.manager.told)

    run(go())
    assert state["rules"]["featureTags"] == ["rvrn"]
    assert state["told"] and state["told"][0][0].startswith("Rule processing set to rvrn")
    out = tmp_path / "born.glyphs"
    report = export_to(package, out)
    assert report.skeleton
    assert ffv(out) == [] and not any(FFV in p for p in report.problems)
    raw = glyphsdiff.load(out)
    bracket = [layer for g in raw["glyphs"] if g["glyphname"] == "A" for layer in g["layers"] if (layer.get("attr") or {}).get("axisRules")]
    assert bracket, "A has its bracket layers"
    again = imported(tmp_path / "again", source=out, name="born.glyphs")
    assert feature_tags_of(again) == ["rvrn"]
    out2 = tmp_path / "again.glyphs"
    export_to(again, out2)
    assert out2.read_bytes() == out.read_bytes()
