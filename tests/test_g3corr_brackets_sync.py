"""G3-1 and G3-8 (claude/audit-securite-2026-12-09-g3.md), the corrections
(g3-corr): the brackets of the GlyphsApp panel and the rules ``BRACKET.*``
of Font info are kept in line by the server, at each change it accepts;
making, deleting and changing the range of a bracket are the designer's
(``edit``), by the panel as by Font info's zone of the bracket rules; the
rule processing (``featureTags``), the other rules and a change that mixes
both stay *Font settings*; the panel sends changes of glyphs only, so an
undo or a redo never puts back a list of rules of another moment.

Through the server's own handler (HiveFontHandler: guards, sync) on HiveTest
as the import makes it (g3corr_bench.py)."""

from __future__ import annotations

import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from g3corr_bench import Bench, rules_change, run  # noqa: E402
from test_glyphs_export import export_to, imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402
from fontra_hive import writedomains as wd  # noqa: E402

DOLLAR = "dollar.BRACKET.varAlt01"


def bracket_layers(path, glyphName):
    raw = next(g for g in glyphsdiff.load(path)["glyphs"] if g["glyphname"] == glyphName)
    return [L for L in raw.get("layers") or [] if "axisRules" in (L.get("attr") or {})]


# --- G3-1: the panel, with the right to edit alone -------------------------------------


def test_rf1_a_bracket_made_with_edit_alone_gets_its_rule_from_the_server(tmp_path):
    """The audit's test_rf1, written again for the decision: with the
    designer's right alone, the bracket made by the panel (a change of
    glyphs) gets its rule, made by the server, and the export writes the
    same layers as a bracket made with Font settings."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
            assert wd.changeDomains(change) == {wd.EDIT}
            await b.edit(change, rollback)  # Mei: edit only
            pairs = await b.pairs()
            assert pairs["A"] == [(name, "BRACKET.Weight_500_900")]
            assert pairs["dollar"] == [(DOLLAR, "BRACKET.Weight_600_900")]
            return name

    name = run(go())
    out = tmp_path / "made.glyphs"
    report = export_to(package, out)
    layers = bracket_layers(out, "A")
    assert [(L.get("name"), L["attr"]["axisRules"]) for L in layers] == [("[500]", [{"min": 500}])] * 2
    assert not [p for p in report.problems if name in p], report.problems


def test_the_server_sends_its_part_to_every_page_the_senders_too(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            for c in (b.designer, b.manager):
                b.handler.clientData[c.clientUUID] = {"changes-match-pattern": {"conditionalSubstitutions": None, "glyphMap": None}}
            name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(change, rollback)
            import asyncio

            await asyncio.sleep(0.05)
            for c in (b.designer, b.manager):
                rules = [x for x in c.sent if "conditionalSubstitutions" in str(x)]
                assert rules, c.sent

    run(go())


def test_a_bracket_deleted_takes_its_pair_away(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            change, rollback = await b.unbracket(DOLLAR)
            await b.edit(change, rollback)
            assert DOLLAR not in await b.glyphMap()
            assert "dollar" not in await b.pairs()
            assert (await b.rules())["rules"] == []  # its rule had no other pair

    run(go())


def test_the_range_changed_in_the_info_moves_the_pair(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            axes = await b.axes()
            glyph = await b.handler.getGlyph(DOLLAR)
            info = bs.info_with_box(glyph.customData[bs.BRACKET], {"Weight": (700, 900)}, axes)
            old = copy.deepcopy(glyph.customData[bs.BRACKET])
            change = {"p": ["glyphs", DOLLAR, "customData"], "f": "=", "a": [bs.BRACKET, info]}
            rollback = {"p": ["glyphs", DOLLAR, "customData"], "f": "=", "a": [bs.BRACKET, old]}
            await b.edit(change, rollback)
            assert (await b.pairs())["dollar"] == [(DOLLAR, "BRACKET.Weight_700_900")]
            await b.edit(rollback, change)  # the undo
            assert (await b.pairs())["dollar"] == [(DOLLAR, "BRACKET.Weight_600_900")]

    run(go())


def test_drawing_in_a_bracket_leaves_its_rule_alone(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            glyph = await b.handler.getGlyph(DOLLAR)
            layer = next(iter(glyph.layers))
            change = {"p": ["glyphs", DOLLAR, "layers", layer, "glyph"], "f": "=", "a": ["xAdvance", 777]}
            rollback = {"p": ["glyphs", DOLLAR, "layers", layer, "glyph"], "f": "=", "a": ["xAdvance", 1]}
            assert bs.touched_brackets(change) == set()
            await b.edit(change, rollback)
            assert await b.rules() == before

    run(go())


def test_a_parent_not_exported_gets_no_rule_its_bracket_joins_the_list(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            skipped = list((await b.handler.getData("customData")).get(bs.SKIP_EXPORT) or [])
            assert skipped, "HiveTest has a glyph not exported"
            parent = skipped[0]
            name, change, rollback = await b.bracket(parent, {"Weight": (600, 900)})
            await b.edit(change, rollback)
            assert parent not in await b.pairs()
            assert name in (await b.handler.getData("customData"))[bs.SKIP_EXPORT]
            await b.edit(rollback, change)
            assert name not in (await b.handler.getData("customData"))[bs.SKIP_EXPORT]

    run(go())


# --- G3-1: Font info, the zone of the bracket rules ---------------------------------------


def test_a_pair_taken_out_in_font_info_deletes_the_bracket(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            after = copy.deepcopy(before)
            after["rules"] = []
            change, rollback = rules_change(before, after)
            await b.edit(change, rollback)  # Mei, edit only
            assert DOLLAR not in await b.glyphMap()
            await b.edit(rollback, change)  # Font info's undo: the pair back, the bracket made again
            assert DOLLAR in await b.glyphMap()
            info = (await b.handler.getGlyph(DOLLAR)).customData[bs.BRACKET]
            assert bs.info_box(info, await b.axes()) == {"Weight": (600, 900)}

    run(go())


def test_a_pair_added_in_font_info_makes_the_bracket(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            after = copy.deepcopy(before)
            after["rules"][0]["substitutions"]["A"] = "A.BRACKET.varAlt01"
            change, rollback = rules_change(before, after)
            await b.edit(change, rollback)
            glyph = await b.handler.getGlyph("A.BRACKET.varAlt01")
            assert glyph is not None
            assert bs.info_box(glyph.customData[bs.BRACKET], await b.axes()) == {"Weight": (600, 900)}
            parent = await b.handler.getGlyph("A")
            assert len(glyph.sources) == len([s for s in parent.sources if s.locationBase and not s.location])

    run(go())


def test_a_pair_to_a_name_that_is_no_replacement_gets_the_first_free_one(tmp_path):
    """A pair ``A → A.alt`` (no glyph) in a rule BRACKET.*: only someone with
    Font settings may write it; the bracket is made under the first free name,
    written back into the rule."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            after = copy.deepcopy(before)
            after["rules"][0]["substitutions"]["A"] = "A.alt"
            change, rollback = rules_change(before, after)
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.edit(change, rollback)  # Mei: not a pair of a bracket
            await b.edit(change, rollback, who=b.manager)
            assert (await b.pairs())["A"] == [("A.BRACKET.varAlt01", "BRACKET.Weight_600_900")]
            assert "A.alt" not in await b.glyphMap()

    run(go())


def test_the_range_of_a_rule_changed_in_font_info_moves_the_info(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            after = copy.deepcopy(before)
            after["rules"][0]["conditionSets"][0]["conditions"][0]["minValue"] = 650
            change, rollback = rules_change(before, after)
            await b.edit(change, rollback)
            info = (await b.handler.getGlyph(DOLLAR)).customData[bs.BRACKET]
            assert bs.info_box(info, await b.axes()) == {"Weight": (650, 900)}

    run(go())


def test_font_settings_stay_font_settings(tmp_path):
    """The rule processing, a rule that is not a bracket's, a change that
    mixes both: refused to the designer, whatever the page shows."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            tags = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", ["rclt"]]}
            back = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", before["featureTags"]]}
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.edit(tags, back)
            hand = copy.deepcopy(before)
            hand["rules"].append({"name": "alternates", "conditionSets": [{"conditions": [{"name": "Weight", "minValue": 300, "maxValue": 400}]}], "substitutions": {"A": "dollar"}})
            change, rollback = rules_change(before, hand)
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.edit(change, rollback)
            mixed = copy.deepcopy(hand)
            mixed["rules"][0]["substitutions"]["A"] = "A.BRACKET.varAlt01"
            change, rollback = rules_change(before, mixed)
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.edit(change, rollback)
            # A rule BRACKET.* put ahead of a rule made by hand: Font settings too.
            await b.edit(*rules_change(before, hand), who=b.manager)
            ahead = copy.deepcopy(hand)
            ahead["rules"] = [ahead["rules"][1], ahead["rules"][0]]
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.edit(*rules_change(hand, ahead))
            # The manager may.
            await b.edit(tags, back, who=b.manager)
            assert (await b.rules())["featureTags"] == ["rclt"]
            assert await b.glyphMap() == await b.glyphMap()

    run(go())


def test_bracket_rules_only_reads_what_is_written():
    rule = {"name": "BRACKET.Weight_600_900", "conditionSets": [], "substitutions": {"dollar": DOLLAR}}
    hand = {"name": "x", "conditionSets": [], "substitutions": {"A": "B"}}
    base = {"featureTags": ["rvrn"], "rules": [hand, rule]}
    ok = copy.deepcopy(base)
    ok["rules"][1]["substitutions"]["A"] = "A.BRACKET.varAlt03"
    assert bs.bracket_rules_only(base, ok)
    being_typed = copy.deepcopy(base)
    being_typed["rules"][1]["substitutions"]["A"] = ""
    assert bs.bracket_rules_only(base, being_typed)
    new_rule = copy.deepcopy(base)
    new_rule["rules"].append({"name": "", "conditionSets": [{"conditions": []}], "substitutions": {}})
    assert bs.bracket_rules_only(base, new_rule)  # Font info's "New rule": it substitutes nothing yet
    renamed = copy.deepcopy(base)
    renamed["rules"][0]["name"] = "BRACKET.x"
    assert not bs.bracket_rules_only(base, renamed)  # a rule made by hand passed off as a bracket's
    other = copy.deepcopy(base)
    other["rules"][1]["substitutions"]["A"] = "B"
    assert not bs.bracket_rules_only(base, other)


def test_a_pair_whose_bracket_is_a_component_stays(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            glyph = await b.handler.getGlyph("A")
            layer = next(iter(glyph.layers))
            from fontra.core.classes import Component, unstructure

            comp = unstructure(Component(name=DOLLAR))
            change = {"p": ["glyphs", "A", "layers", layer, "glyph", "components"], "f": "+", "a": [0, comp]}
            rollback = {"p": ["glyphs", "A", "layers", layer, "glyph", "components"], "f": "-", "a": [0, 1]}
            await b.edit(change, rollback)
            before = await b.rules()
            after = copy.deepcopy(before)
            after["rules"] = []
            if getattr(b.handler.backend, "findGlyphsThatUseGlyph", None) is None:
                pytest.skip("this backend does not say which glyphs use a glyph")
            with pytest.raises(ReadOnlyError, match="as a component"):
                await b.edit(*rules_change(before, after))
            assert DOLLAR in await b.glyphMap()

    run(go())


def test_the_first_rule_of_a_font_goes_to_rvrn(tmp_path):
    """As the import and the panel did: a font's first rule (Fontra's own
    default being rclt) goes to rvrn, written by the server."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await b.edit(*await b.unbracket(DOLLAR))
            tags = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", ["rclt"]]}
            await b.edit(tags, tags, who=b.manager)
            assert (await b.rules()) == {"featureTags": ["rclt"], "rules": []}
            name, change, rollback = await b.bracket("A", {"Weight": (600, 900)})
            await b.edit(change, rollback)  # Mei
            assert (await b.rules())["featureTags"] == ["rvrn"]

    run(go())
