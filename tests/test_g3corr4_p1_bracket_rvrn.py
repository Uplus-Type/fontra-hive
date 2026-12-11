"""g3-corr4, point 1 (Jérémie's decision of 11 December 2026, 13 h 19): a
bracket goes with rvrn, as in GlyphsApp. A bracket placed (the panel's *Add
bracket layer*, a pair written in Font info, *Make it a bracket*) in a font
whose rule processing (``featureTags``) is not rvrn:

- for someone with *Font settings*: the bracket is made and rvrn written
  with it, in the same change the server derives, and the person is told
  « Rule processing set to rvrn, as GlyphsApp does for bracket layers »;
- for anyone else: refused with a sentence that says to ask an admin or a
  manager to set the font's Rule processing to rvrn (Font info › Rules),
  nothing changed. G3R-5 holds: the server never writes ``featureTags`` in
  the name of someone without *Font settings*.

A font imported from a ``.glyphs`` with *Feature for Feature Variations*
keeps that choice: its brackets go with that feature (the export keeps the
parameter, point 3)."""

from __future__ import annotations

import asyncio
import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, rules_change, run  # noqa: E402
from test_g3corr2_rules import rule  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

DOLLAR = "dollar.BRACKET.varAlt01"
A1 = "A.BRACKET.varAlt01"
SET = "Rule processing set to rvrn, as GlyphsApp does for bracket layers"


def born_in_hive(tmp_path, tags=("rclt",), parameters=None, hand=None, extra=()):
    """HiveTest as a font born in Hive would be: no rule, no bracket, the
    rule processing Fontra gives a new font (rclt). ``parameters``: the
    kept custom parameters of the font (a .glyphs with Feature for Feature
    Variations); ``hand``: a rule made by hand before; ``extra``: glyphs
    copied (source, name)."""
    package = imported(tmp_path / "p")

    async def go():
        from fontra.backends import getFileSystemBackend
        from fontra.core.classes import ConditionalSubstitutions, structure

        backend = getFileSystemBackend(package)
        try:
            await backend.deleteGlyph(DOLLAR)
            custom = dict(await backend.getCustomData())
            custom.pop(bs.SKIP_EXPORT, None)
            if parameters is not None:
                custom[bs.CUSTOM_PARAMETERS] = parameters
            await backend.putCustomData(custom)
            for source, name in extra:
                glyph = await backend.getGlyph(source)
                glyph.name = name
                await backend.putGlyph(name, glyph, [])
            rules = [hand] if hand else []
            await backend.putConditionalSubstitutions(
                structure({"featureTags": list(tags), "rules": rules}, ConditionalSubstitutions)
            )
        finally:
            await backend.aclose()

    run(go())
    return package


async def settle(b):
    await b.handler.finishWriting()
    for _ in range(3):
        await asyncio.sleep(0)


async def by_panel(b, who):
    name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
    await b.edit(change, rollback, who=who)


async def by_font_info(b, who):
    now = copy.deepcopy(await b.rules())
    after = dict(now, rules=now["rules"] + [rule("", {"A": "A.new"}, ("Weight", 500, 900))])
    await b.edit(*rules_change(now, after), who=who)


WAYS = {"panel": by_panel, "font-info": by_font_info}


@pytest.mark.parametrize("way", sorted(WAYS))
def test_a_manager_makes_the_first_bracket_of_a_font_born_in_hive_rvrn_goes_with_it(tmp_path, way):
    package = born_in_hive(tmp_path)
    state = {}

    async def go():
        async with Bench(package) as b:
            assert (await b.rules())["featureTags"] == ["rclt"]
            # Mei's page shows the rules (it subscribes to their changes).
            b.handler.clientData[b.designer.clientUUID] = {"changes-match-pattern": {"conditionalSubstitutions": None}}
            await WAYS[way](b, b.manager)
            await settle(b)
            state["rules"] = await b.rules()
            state["glyphs"] = await b.glyphMap()
            state["told"] = list(b.manager.told)
            state["toldMei"] = list(b.designer.told)
            # What the other pages received: the bracket and rvrn, one change.
            state["sent"] = [c for c in b.designer.sent if "featureTags" in str(c)]

    run(go())
    assert state["rules"]["featureTags"] == ["rvrn"]
    assert [r["name"] for r in state["rules"]["rules"]] == ["BRACKET.Weight_500_900"]
    assert A1 in state["glyphs"]
    assert len(state["told"]) == 1 and state["told"][0][0] == SET + "."
    assert "was rclt" in state["told"][0][1] and "Font info › Rules" in state["told"][0][1]
    assert state["toldMei"] == []  # only the person whose bracket it is
    assert len(state["sent"]) == 1
    paths = [(c["p"], c["a"][0]) for c in state["sent"][0]["c"] if c["p"] == ["conditionalSubstitutions"]]
    assert (["conditionalSubstitutions"], "rules") in paths and (["conditionalSubstitutions"], "featureTags") in paths


@pytest.mark.parametrize("way", sorted(WAYS))
def test_a_designer_is_refused_the_first_bracket_of_a_font_born_in_hive(tmp_path, way):
    package = born_in_hive(tmp_path)
    state = {}

    async def go():
        async with Bench(package) as b:
            before, glyphs = copy.deepcopy(await b.rules()), await b.glyphMap()
            with pytest.raises(ReadOnlyError) as refused:
                await WAYS[way](b, b.designer)
            await settle(b)
            state["error"] = str(refused.value)
            state["same"] = (await b.rules()) == before and (await b.glyphMap()) == glyphs
            state["told"] = list(b.designer.told)

    run(go())
    assert state["same"], "nothing changes"
    assert "the font's Rule processing is rclt" in state["error"]
    assert "Ask an admin or a manager to set the font's Rule processing to rvrn (Font info › Rules)" in state["error"]
    assert "nothing changed" in state["error"]
    assert state["told"] == []


def test_the_server_never_writes_the_rule_processing_for_a_designer(tmp_path):
    """G3R-5 in the decision of g3-corr4: Zoé (manager) set rclt on a font
    without brackets; Mei (designer) makes a bracket by the panel: refused,
    rclt stays; Zoé's bracket sets rvrn."""
    package = born_in_hive(tmp_path, tags=("rvrn",))
    state = {}

    async def go():
        async with Bench(package) as b:
            tags = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", ["rclt"]]}
            back = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", ["rvrn"]]}
            await b.edit(tags, back, who=b.manager)
            name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
            with pytest.raises(ReadOnlyError, match="Ask an admin or a manager"):
                await b.edit(change, rollback)  # Mei
            state["mei"] = copy.deepcopy(await b.rules())
            await b.edit(change, rollback, who=b.manager)
            state["zoe"] = copy.deepcopy(await b.rules())

    run(go())
    assert state["mei"] == {"featureTags": ["rclt"], "rules": []}
    assert state["zoe"]["featureTags"] == ["rvrn"] and len(state["zoe"]["rules"]) == 1


def test_a_designer_makes_a_bracket_where_the_rule_processing_is_rvrn_already(tmp_path):
    package = born_in_hive(tmp_path, tags=("rvrn",))
    state = {}

    async def go():
        async with Bench(package) as b:
            await by_panel(b, b.designer)
            await settle(b)
            state["rules"], state["told"] = await b.rules(), list(b.designer.told)

    run(go())
    assert state["rules"]["featureTags"] == ["rvrn"] and len(state["rules"]["rules"]) == 1
    assert state["told"] == []


def test_a_glyphs_file_with_feature_for_feature_variations_keeps_its_choice(tmp_path):
    """Imported with Feature for Feature Variations = rclt: the brackets go
    with rclt (the export keeps the parameter): a designer's bracket is
    made, nothing written to the rule processing, nothing said."""
    ffv = [{"name": "Feature for Feature Variations", "value": "rclt"}]
    package = born_in_hive(tmp_path, tags=("rclt",), parameters=ffv)
    state = {}

    async def go():
        async with Bench(package) as b:
            await by_panel(b, b.designer)
            await settle(b)
            state["rules"], state["told"] = await b.rules(), list(b.designer.told)

    run(go())
    assert state["rules"]["featureTags"] == ["rclt"] and len(state["rules"]["rules"]) == 1
    assert state["told"] == []


def test_make_it_a_bracket_goes_with_rvrn(tmp_path):
    hand = rule("testrule", {"A": "A.alt"}, ("Weight", 650, 900))
    package = born_in_hive(tmp_path, hand=hand, extra=[("A", "A.alt")])
    state = {}

    async def go():
        async with Bench(package) as b:
            before = copy.deepcopy(await b.rules())
            with pytest.raises(ReadOnlyError, match="A → A.alt: the font's Rule processing is rclt"):
                await b.handler.hiveMakeItABracket(0, "A", "A.alt", connection=b.designer)
            state["mei"] = (await b.rules()) == before and A1 not in await b.glyphMap()
            assert await b.handler.hiveMakeItABracket(0, "A", "A.alt", connection=b.manager)
            await settle(b)
            state["rules"], state["told"] = await b.rules(), list(b.manager.told)

    run(go())
    assert state["mei"]
    assert state["rules"]["featureTags"] == ["rvrn"]
    assert [r["name"] for r in state["rules"]["rules"]] == ["BRACKET.Weight_650_900"]
    assert state["told"] and state["told"][0][0] == SET + "."


def test_what_places_a_bracket():
    axes = [("Weight", 300, 900)]
    box = ("Weight", 500, 900)
    a = rule("BRACKET.Weight_500_900", {"A": A1}, box)
    # A pair new to the rules: placed.
    assert bs.placed_brackets(None, [], [rule("", {"A": "A.new"}, box)], axes) == ["A → A.new"]
    # A pair moved to another range, the rules reordered, a pair taken out: none.
    moved = rule("BRACKET.Weight_600_900", {"A": A1}, ("Weight", 600, 900))
    assert bs.placed_brackets(None, [a], [moved], axes) == []
    h = rule("", {"H": "H.new"}, box)
    assert bs.placed_brackets(None, [a, h], [h, a], axes) == []
    assert bs.placed_brackets(None, [a], [], axes) == []
    # A parent not exported: no rule.
    assert bs.placed_brackets(None, [], [rule("", {"A": "A.new"}, box)], axes, skip=["A"]) == []
    # A pair being typed, a rule without range: none.
    assert bs.placed_brackets(None, [], [rule("", {"A": ""}, box)], axes) == []
    # The panel: a bracket glyph made whole, with its info and a range.
    glyph = {"name": A1, "customData": {bs.BRACKET: {"parent": "A", "axisRules": [{"min": 500}], "layers": [], "implicit": []}}}
    made = {"c": [{"p": ["glyphs"], "f": "=", "a": [A1, glyph]}, {"p": ["glyphMap"], "f": "=", "a": [A1, []]}]}
    assert bs.placed_brackets(made, None, None, axes) == [f"A → {A1}"]
    # Without info: none.
    bare = copy.deepcopy(made)
    bare["c"][0]["a"][1] = {"name": A1}
    assert bs.placed_brackets(bare, None, None, axes) == []


def test_the_sentences():
    assert bs.rule_processing_set(["rvrn"]) == SET + "."
    refusal = bs.rule_processing_refusal("A → A.new", ["rclt"], ["rvrn"])
    assert refusal.startswith("A → A.new: the font's Rule processing is rclt, and a bracket goes with rvrn")
    assert refusal.endswith("Ask an admin or a manager to set the font's Rule processing to rvrn (Font info › Rules).")
    assert bs.tags_words([]) == "none"
