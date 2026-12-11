"""g3-corr3, G3R-11 (claude/audit-securite-2026-12-11-g3-reverification.md):
what does not have the shape of Fontra's rules is refused with a sentence
before the guards, nothing changed: not an error of Fontra's reader, nor a
target Fontra turns into a string after them (which made a pair that never
became a bracket)."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, run  # noqa: E402
from test_g3corr2_rules import rule  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

FORGED = {
    "rules-not-a-list": {"x": 1},
    "a-rule-not-an-object": ["BRACKET.x"],
    "a-bound-not-a-number": [rule("BRACKET.x", {"H": "H.wide"}, ("Weight", "abc", 900))],
    "a-bound-true": [rule("BRACKET.x", {"H": "H.wide"}, ("Weight", True, 900))],
    "a-target-not-a-name": [{"name": "x", "conditionSets": [], "substitutions": {"H": 7}}],
    "a-key-a-rule-has-not": [dict(rule("x", {"H": "H.wide"}, ("Weight", 300, 400)), extra=1)],
    "a-condition-without-axis": [rule("x", {"H": "H.wide"}, (None, 300, 400))],
}


@pytest.mark.parametrize("who", ["designer", "manager"])
@pytest.mark.parametrize("forged", sorted(FORGED))
def test_a_forged_shape_is_refused_with_a_sentence(tmp_path, forged, who):
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            change = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["rules", FORGED[forged]]}
            back = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["rules", before["rules"]]}
            with pytest.raises(ReadOnlyError) as refused:
                await b.edit(change, back, who=getattr(b, who))
            state["said"] = str(refused.value)
            state["same"] = await b.rules() == before

    run(go())
    assert "nothing changed" in state["said"] and state["same"], state


def test_the_rule_processing_of_another_shape_is_refused_for_a_manager(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            change = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", "rvrn"]}
            back = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", before["featureTags"]]}
            with pytest.raises(ReadOnlyError):
                await b.edit(change, back, who=b.manager)
            assert await b.rules() == before

    run(go())


def test_shape_refusal_pure():
    good = {"featureTags": ["rvrn"], "rules": [rule("x", {"A": "A.alt"}, ("Weight", 300, None)), {"name": None, "conditionSets": [], "substitutions": {}}]}
    assert bs.shape_refusal(good) is None
    assert bs.shape_refusal({"rules": [rule("x", {"A": "A.alt"}, ("Weight", float("nan"), 1))]})
