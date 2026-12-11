"""g3-corr3, G3R-5 (claude/audit-securite-2026-12-11-g3-reverification.md):
the server never writes the rule processing (``featureTags``, Font
settings) in a designer's name: placing the first pair of a font without
rules keeps the rule processing it has; it is set (rvrn, or the kept
parameter Feature for Feature Variations) only where there is none."""

from __future__ import annotations

import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, rules_change, run  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402


def _fs(tags):
    return {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", tags]}


@pytest.mark.parametrize("way", ["panel", "font-info"])
def test_the_rule_processing_stays_for_a_designer(tmp_path, way):
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            before = copy.deepcopy(await b.rules())
            await b.edit(_fs(["rclt"]), _fs(before["featureTags"]), who=b.manager)
            now = copy.deepcopy(await b.rules())
            await b.edit(*rules_change(now, dict(now, rules=[])))  # Mei: every rule out
            if way == "panel":
                name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
                await b.edit(change, rollback)
            else:
                rule = {
                    "name": "",
                    "conditionSets": [{"conditions": [{"name": "Weight", "minValue": 500, "maxValue": 900}]}],
                    "substitutions": {"A": "A.new"},
                }
                empty = copy.deepcopy(await b.rules())
                await b.edit(*rules_change(empty, dict(empty, rules=[rule])))
            state["after"] = await b.rules()

    run(go())
    assert [r["name"] for r in state["after"]["rules"]] == ["BRACKET.Weight_500_900"]
    assert state["after"]["featureTags"] == ["rclt"]


def test_a_font_without_rule_processing_gets_rvrn():
    font = bs.Font(glyphMap={}, rules=[], featureTags=[], customData={}, sources={}, axes=[("Weight", 300, 900)], glyph=None)
    plan = bs.Plan(font)
    plan.place_pair("A", "A.BRACKET.varAlt01", {"Weight": (500, 900)})
    assert plan.featureTags == ["rvrn"]
    font.featureTags = ["rclt"]
    plan = bs.Plan(font)
    plan.place_pair("A", "A.BRACKET.varAlt01", {"Weight": (500, 900)})
    assert plan.featureTags == ["rclt"]
