"""g3-corr3, G3R-5 (claude/audit-securite-2026-12-11-g3-reverification.md):
the server never writes the rule processing (``featureTags``, Font
settings) in a designer's name. Since g3-corr4 (a bracket goes with rvrn,
Jérémie's decision of 11 December 2026), a designer's bracket in a font
whose rule processing is not rvrn is refused, nothing changed: the rule
processing stays; for someone with Font settings, rvrn is written with
it (tests/test_g3corr4_p1_bracket_rvrn.py)."""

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
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402


def _fs(tags):
    return {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", tags]}


@pytest.mark.parametrize("way", ["panel", "font-info"])
def test_the_rule_processing_stays_for_a_designer(tmp_path, way):
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            now = copy.deepcopy(await b.rules())
            await b.edit(*rules_change(now, dict(now, rules=[])))  # Mei: every rule out
            empty = copy.deepcopy(await b.rules())
            await b.edit(_fs(["rclt"]), _fs(empty["featureTags"]), who=b.manager)  # no bracket left
            before = copy.deepcopy(await b.rules())
            glyphs = await b.glyphMap()
            with pytest.raises(ReadOnlyError, match="Ask an admin or a manager"):
                if way == "panel":
                    name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
                    await b.edit(change, rollback)
                else:
                    rule = {
                        "name": "",
                        "conditionSets": [{"conditions": [{"name": "Weight", "minValue": 500, "maxValue": 900}]}],
                        "substitutions": {"A": "A.new"},
                    }
                    await b.edit(*rules_change(before, dict(before, rules=[rule])))
            state["same"] = (await b.rules()) == before and (await b.glyphMap()) == glyphs
            state["after"] = await b.rules()

    run(go())
    assert state["same"]
    assert state["after"] == {"featureTags": ["rclt"], "rules": []}


def test_derive_writes_the_rule_processing_it_is_told_only():
    font = bs.Font(glyphMap={}, rules=[], featureTags=[], customData={}, sources={}, axes=[("Weight", 300, 900)], glyph=None)
    plan = bs.Plan(font)
    plan.place_pair("A", "A.BRACKET.varAlt01", {"Weight": (500, 900)})
    assert plan.featureTags == []  # the plan never writes it of itself
    font.featureTags = ["rclt"]
    plan = bs.Plan(font)
    plan.place_pair("A", "A.BRACKET.varAlt01", {"Weight": (500, 900)})
    assert plan.featureTags == ["rclt"]
    assert bs.bracket_feature_tags({}) == ["rvrn"]
    ffv = {bs.CUSTOM_PARAMETERS: [{"name": "Feature for Feature Variations", "value": "rclt"}]}
    assert bs.bracket_feature_tags(ffv) == ["rclt"]
