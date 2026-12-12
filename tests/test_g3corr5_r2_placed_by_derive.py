"""g3-corr5, G3R2-2 (claude/audit-securite-2026-12-11-g3-reverification-2.md):
what a change places is read on what ``derive`` does (the pairs of brackets
that appear), not on the change alone. Two ways placed a designer's bracket
in a font whose rule processing is not rvrn, without the refusal of
g3-corr4: a bracket glyph whose info is written second, and a pair of a
rule made by hand that a designer touches in Font info. For a manager, the
same two ways now set rvrn with the bracket, and say so."""

from __future__ import annotations

import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, rules_change, run  # noqa: E402
from test_g3corr2_rules import rule  # noqa: E402
from test_g3corr4_p1_bracket_rvrn import SET, born_in_hive, settle  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

A1 = "A.BRACKET.varAlt01"
DOLLAR = "dollar.BRACKET.varAlt01"
HAND = rule("testrule", {"A": "A.alt"}, ("Weight", 650, 900))


async def info_second(b, who, refused):
    """The bracket glyph first (a copy of A, without its info), then its
    info: two edits; ``refused``: the refusals, collected."""
    name, change, _ = await b.bracket("A", {"Weight": (500, 900)})
    glyph = change["c"][0]["a"][1]
    plain = copy.deepcopy(glyph)
    plain["customData"] = {k: v for k, v in (plain.get("customData") or {}).items() if k != bs.BRACKET}
    steps = [
        (
            {"c": [{"p": ["glyphs"], "f": "=", "a": [name, plain]}, {"p": ["glyphMap"], "f": "=", "a": [name, []]}]},
            {"c": [{"p": ["glyphs"], "f": "d", "a": [name]}, {"p": ["glyphMap"], "f": "d", "a": [name]}]},
        ),
        (
            {"p": ["glyphs", name], "f": "=", "a": ["customData", glyph["customData"]]},
            {"p": ["glyphs", name], "f": "=", "a": ["customData", plain["customData"]]},
        ),
    ]
    for change, rollback in steps:
        try:
            await b.edit(change, rollback, who=who)
        except ReadOnlyError as error:
            refused.append(str(error))


async def hand_rule_touched(b, who, refused):
    before = copy.deepcopy(await b.rules())
    after = copy.deepcopy(before)
    after["rules"][0]["conditionSets"][0]["conditions"][0]["minValue"] = 700
    try:
        await b.edit(*rules_change(before, after), who=who)
    except ReadOnlyError as error:
        refused.append(str(error))


WAYS = {
    "info-second": (info_second, {}),
    "hand-rule": (hand_rule_touched, {"hand": HAND, "extra": [("A", "A.alt")]}),
}


@pytest.mark.parametrize("way", sorted(WAYS))
def test_a_designer_is_refused_by_both_ways_nothing_changes(tmp_path, way):
    do, kwargs = WAYS[way]
    package = born_in_hive(tmp_path, **kwargs)
    state = {"refused": []}

    async def go():
        async with Bench(package) as b:
            before = copy.deepcopy(await b.rules())
            await do(b, b.designer, state["refused"])
            await settle(b)
            state["before"], state["after"] = before, copy.deepcopy(await b.rules())
            info = None
            if A1 in await b.glyphMap():
                from fontra.core.classes import unstructure

                info = (unstructure(await b.handler.getGlyph(A1)).get("customData") or {}).get(bs.BRACKET)
            state["info"] = info

    run(go())
    assert len(state["refused"]) == 1, state["refused"]
    assert "the font's Rule processing is rclt, and a bracket goes with rvrn" in state["refused"][0]
    assert "Ask an admin or a manager" in state["refused"][0]
    assert state["after"] == state["before"]
    assert state["info"] is None  # the info was not written either


@pytest.mark.parametrize("way", sorted(WAYS))
def test_a_manager_by_both_ways_sets_rvrn_with_the_bracket_and_is_told(tmp_path, way):
    do, kwargs = WAYS[way]
    package = born_in_hive(tmp_path, **kwargs)
    state = {"refused": []}

    async def go():
        async with Bench(package) as b:
            await do(b, b.manager, state["refused"])
            await settle(b)
            state["rules"] = copy.deepcopy(await b.rules())
            state["told"] = [t[0] for t in b.manager.told]

    run(go())
    assert state["refused"] == []
    assert state["rules"]["featureTags"] == ["rvrn"]
    assert ("A", A1) in bs.named_bracket_pairs(state["rules"]["rules"])
    assert [t for t in state["told"] if t.startswith(SET)] == [SET + "."]


@pytest.mark.parametrize("way", sorted(WAYS))
def test_in_rvrn_both_ways_pass_for_a_designer(tmp_path, way):
    do, kwargs = WAYS[way]
    package = born_in_hive(tmp_path, tags=("rvrn",), **kwargs)
    state = {"refused": []}

    async def go():
        async with Bench(package) as b:
            await do(b, b.designer, state["refused"])
            await settle(b)
            state["rules"] = copy.deepcopy(await b.rules())
            state["told"] = list(b.designer.told)

    run(go())
    assert state["refused"] == []
    assert ("A", A1) in bs.named_bracket_pairs(state["rules"]["rules"])
    assert state["rules"]["featureTags"] == ["rvrn"] and state["told"] == []


def test_what_moves_an_existing_bracket_places_none(tmp_path):
    """HiveTest, rclt confirmed by Zoé: Mei moves dollar's bracket to another
    range in Font info, then reorders the rules: no bracket appears, nothing
    refused (the decision is about a bracket placed)."""
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            fs = lambda tags: {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", tags]}  # noqa: E731
            await b.confirmed(fs(["rclt"]), fs(["rvrn"]), ["rclt"])
            before = copy.deepcopy(await b.rules())
            after = copy.deepcopy(before)
            after["rules"][0]["conditionSets"][0]["conditions"][0]["minValue"] = 650
            await b.edit(*rules_change(before, after))
            now = copy.deepcopy(await b.rules())
            state["pairs"] = bs.named_bracket_pairs(now["rules"])
            state["tags"] = now["featureTags"]

    run(go())
    assert state["pairs"] == {("dollar", DOLLAR)}
    assert state["tags"] == ["rclt"]


def test_appeared_brackets_pure():
    box = ("Weight", 500, 900)
    a = rule("", {"A": A1}, box)
    hand = rule("testrule", {"A": "A.alt"}, box)
    assert bs.appeared_brackets(None, [], [a]) == [("A", A1)]
    assert bs.appeared_brackets(None, [a], [a]) == []
    assert bs.appeared_brackets(None, [hand], [hand]) == []  # a hand pair is no bracket
    derived = {"c": [{"p": ["conditionalSubstitutions"], "f": "=", "a": ["rules", [a]]}]}
    assert bs.appeared_brackets(derived, [hand], [hand]) == [("A", A1)]
    moved = rule("", {"A": A1}, ("Weight", 600, 900))
    assert bs.appeared_brackets(None, [a], [moved]) == []
    assert bs.appeared_brackets(None, [a], []) == []
    assert bs.placed_words(["A → A.alt"], [("A", A1), ("B", "B.BRACKET.varAlt01")]) == [
        "A → A.alt",
        "B → B.BRACKET.varAlt01",
    ]
