"""G3-1 and G3-8 (claude/audit-securite-2026-12-09-g3.md), the corrections
(g3-corr): the brackets of the GlyphsApp panel and the rules ``BRACKET.*``
of Font info are kept in line by the server, at each change it accepts;
making, deleting and changing the range of a bracket are the designer's
(``edit``), by the panel as by Font info's Rules; since g3-corr2 every rule
is (each pair a bracket), and the rule processing (``featureTags``) alone
stays *Font settings*; the panel sends changes of glyphs only, so an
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
    """A pair ``A → A.alt`` (no glyph) in a rule: the designer's since
    g3-corr2 (every pair is a bracket); the bracket is made under the first
    free name, written back into the rule."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            after = copy.deepcopy(before)
            after["rules"][0]["substitutions"]["A"] = "A.alt"
            change, rollback = rules_change(before, after)
            await b.edit(change, rollback)  # Mei, edit only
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
    """g3-corr2: the rule processing alone stays *Font settings*, whatever
    the page shows; a rule that is not a bracket's yet, a change of the
    order: the designer's (its pairs become brackets)."""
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
            await b.edit(*rules_change(before, hand))  # Mei: a pair to dollar, a bracket of components
            assert (await b.pairs())["A"] == [("A.BRACKET.varAlt01", "BRACKET.Weight_300_400")]
            now = await b.rules()
            ahead = copy.deepcopy(now)
            ahead["rules"] = [ahead["rules"][1], ahead["rules"][0]]
            await b.edit(*rules_change(now, ahead))
            assert [r["name"] for r in (await b.rules())["rules"]] == ["BRACKET.Weight_300_400", "BRACKET.Weight_600_900"]
            # The manager may change the rule processing: in a font with
            # brackets, once she confirms it (g3-corr4, point 2).
            with pytest.raises(ReadOnlyError, match="Rule processing to confirm"):
                await b.edit(tags, back, who=b.manager)
            await b.confirmed(tags, back, ["rclt"])
            assert (await b.rules())["featureTags"] == ["rclt"]

    run(go())


def test_bracket_rules_only_reads_what_is_written():
    """g3-corr2: read on what a change writes, the rules are ``edit`` and
    the rule processing (any other key) *Font settings*."""
    rule = {"name": "BRACKET.Weight_600_900", "conditionSets": [], "substitutions": {"dollar": DOLLAR}}
    hand = {"name": "x", "conditionSets": [], "substitutions": {"A": "B"}}
    base = {"featureTags": ["rvrn"], "rules": [hand, rule]}
    other = copy.deepcopy(base)
    other["rules"][1]["substitutions"]["A"] = "B"
    assert bs.substitutions_domains(base, other) == {wd.EDIT}
    renamed = copy.deepcopy(base)
    renamed["rules"][0]["name"] = "BRACKET.x"
    assert bs.substitutions_domains(base, renamed) == {wd.EDIT}
    tags = copy.deepcopy(base)
    tags["featureTags"] = ["rclt"]
    assert bs.substitutions_domains(base, tags) == {wd.FONTSETTINGS}
    both = copy.deepcopy(other)
    both["featureTags"] = ["rclt"]
    assert bs.substitutions_domains(base, both) == {wd.EDIT, wd.FONTSETTINGS}
    assert bs.substitutions_domains(base, copy.deepcopy(base)) == set()
    moved = copy.deepcopy(base)
    moved["rules"].reverse()
    assert bs.touched_rules(base["rules"], moved["rules"]) == []
    assert bs.touched_rules(base["rules"], other["rules"]) == [1]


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


def test_a_pair_whose_bracket_is_a_component_stays_whatever_the_backend_knows(tmp_path):
    """The refusal does not wait on the backend's record of the components
    (11 December 2026: the test above failed now and then on the Mac):
    Fontra's backend of a .fontra folder loses a glyph written while it
    reads the components at the opening, and an edit accepted a moment
    before may still wait to be written. Here the backend says no glyph
    uses the bracket: the server's own glyphs still say A does."""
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

            async def nobody(name):
                return []

            b.handler.backend.findGlyphsThatUseGlyph = nobody
            before = await b.rules()
            after = copy.deepcopy(before)
            after["rules"] = []
            with pytest.raises(ReadOnlyError, match="A uses dollar.BRACKET.varAlt01 as a component"):
                await b.edit(*rules_change(before, after))
            assert DOLLAR in await b.glyphMap()
            # A component taken out, not yet known to the backend: the pair goes.
            await b.edit(rollback, change)

            async def stale(name):
                return ["A"]

            b.handler.backend.findGlyphsThatUseGlyph = stale
            await b.edit(*rules_change(before, after))
            assert DOLLAR not in await b.glyphMap()

    run(go())


def test_the_first_rule_of_a_font_keeps_its_rule_processing(tmp_path):
    """The rule processing is Font settings: the server never writes it in
    a designer's name (audit G3R-5). A bracket goes with rvrn (g3-corr4,
    Jérémie's decision of 11 December 2026): where the rule processing is
    another, a designer's bracket is refused, nothing changed, and a
    manager's sets rvrn with it."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await b.edit(*await b.unbracket(DOLLAR))
            tags = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", ["rclt"]]}
            await b.edit(tags, tags, who=b.manager)
            assert (await b.rules()) == {"featureTags": ["rclt"], "rules": []}
            name, change, rollback = await b.bracket("A", {"Weight": (600, 900)})
            with pytest.raises(ReadOnlyError, match="Rule processing is rclt"):
                await b.edit(change, rollback)  # Mei
            assert (await b.rules()) == {"featureTags": ["rclt"], "rules": []}
            assert name not in await b.glyphMap()
            none = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", []]}
            await b.edit(none, tags, who=b.manager)
            with pytest.raises(ReadOnlyError, match="Rule processing is none"):
                await b.edit(change, rollback)  # Mei
            assert (await b.rules())["featureTags"] == []
            await b.edit(change, rollback, who=b.manager)  # Zoé
            assert (await b.rules())["featureTags"] == ["rvrn"]