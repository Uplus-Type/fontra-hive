"""The rules of conditional substitution are drawing, and their pairs are
brackets (g3-corr2, Jérémie's decisions of 9 December 2026, 18 h 12 –
18 h 16; claude/brief-g3-creer-depuis-hive.md § 3):

1. every rule is the designer's (``edit``), by the panel as in Font info's
   Rules; only the rule processing (``featureTags``) stays *Font settings*,
   read on what a change writes;
2. a pair ``glyph → glyph`` is a bracket wherever it comes from: to a name
   the font does not have, the bracket is made as *Add bracket layer* makes
   it (the first free ``<parent>.BRACKET.varAltNN``, written back into the
   rule); to a glyph of the font (``A.alt``), the glyph is left as it is and
   the bracket holds, at each master of the parent, a component of it; the
   rule takes the name ``BRACKET.<axis>_<min>_<max>`` of its range, both
   ends written, and the pairs of one range are grouped, as the import does;
3. guards, with a sentence, nothing changed: several sets of conditions, a
   rule GlyphsApp cannot write as one bracket, a target without a source at
   one of the parent's masters, a range over another bracket of the glyph;
4. the rules made by hand before are not turned into brackets of
   themselves: the panel's *Make it a bracket* (the server's
   ``hiveMakeItABracket``) takes the same way, and the export says they are
   not written into the ``.glyphs``.

For each decision, the way there and back: Font info → bracket → export
``.glyphs`` → import again = the same. Through the server's own handler
(g3corr_bench.py) on HiveTest as the import makes it (Weight: user 300–700,
design 300–900, a mapping)."""

from __future__ import annotations

import asyncio
import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from g3corr_bench import Bench, rules_change, run  # noqa: E402
from test_glyphs_export import HIVETEST, export_to, imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

DOLLAR = "dollar.BRACKET.varAlt01"
A1 = "A.BRACKET.varAlt01"
H1 = "H.BRACKET.varAlt01"
LIGHT, BOLD = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E01", "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E02"


def rule(name, pairs, *conditions, sets=None):
    """A rule as Font info writes it: ``conditions`` ``(axis, min, max)``,
    None for an end left empty."""
    return {
        "name": name,
        "conditionSets": sets
        if sets is not None
        else [{"conditions": [{"name": a, "minValue": lo, "maxValue": hi} for a, lo, hi in conditions]}],
        "substitutions": dict(pairs),
    }


TESTRULE = rule("testrule", {"A": "A.alt"}, ("Weight", 650, None))


async def add_rules(b, *rules, who=None):
    """Font info: the rules added at the end, one change (and its undo)."""
    before = await b.rules()
    after = copy.deepcopy(before)
    after["rules"] += [copy.deepcopy(r) for r in rules]
    await b.edit(*rules_change(before, after), who=who)


async def glyph_json(b, name):
    from fontra.core.classes import unstructure

    found = await b.handler.getGlyph(name)
    return unstructure(found) if found is not None else None


async def add_glyph_like(b, source, name, codePoints=(), keep=None, who=None):
    """``name``, a copy of ``source`` (``keep``: the masters kept, by source
    id), made as Fontra makes a glyph."""
    glyph = await glyph_json(b, source)
    glyph["name"] = name
    if keep is not None:
        glyph["sources"] = [s for s in glyph["sources"] if s.get("locationBase") in keep]
        glyph["layers"] = {k: v for k, v in glyph["layers"].items() if k in {s["layerName"] for s in glyph["sources"]}}
    change = {"c": [{"p": ["glyphs"], "f": "=", "a": [name, glyph]}, {"p": ["glyphMap"], "f": "=", "a": [name, list(codePoints)]}]}
    rollback = {"c": [{"p": ["glyphs"], "f": "d", "a": [name]}, {"p": ["glyphMap"], "f": "d", "a": [name]}]}
    await b.edit(change, rollback, who=who)


def components_of(glyph):
    return {
        source["locationBase"]: (
            [c["name"] for c in glyph["layers"][source["layerName"]]["glyph"].get("components") or []],
            glyph["layers"][source["layerName"]]["glyph"].get("path"),
            glyph["layers"][source["layerName"]]["glyph"].get("xAdvance"),
        )
        for source in glyph["sources"]
    }


def by_name(rules):
    return {r["name"]: r for r in rules}


def read(package, names):
    """``(glyphs, conditional substitutions, glyph map)`` of a package, JSON."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            glyphMap = await backend.getGlyphMap()
            glyphs = {n: unstructure(await backend.getGlyph(n)) if n in glyphMap else None for n in names}
            return glyphs, unstructure(await backend.getConditionalSubstitutions()), dict(glyphMap)
        finally:
            await backend.aclose()

    return run(go())


def normal(glyph):
    from fontra.core.classes import VariableGlyph, structure, unstructure

    return unstructure(structure(glyph, VariableGlyph))


def round_trip(tmp_path, package, names, tag="rt"):
    """Export to Glyphs, import what it wrote, export again: ``(report,
    (glyphs, substitutions, glyph map) before, the same read back, the
    file, the second file)``."""
    out = tmp_path / f"{tag}.glyphs"
    report = export_to(package, out)
    before = read(package, names)
    again = imported(tmp_path / f"{tag}-again", source=out, name="HiveTest.glyphs")
    after = read(again, names)
    out2 = tmp_path / f"{tag}-2.glyphs"
    export_to(again, out2)
    return report, before, after, out, out2


def same_rules(a, b):
    """The same rules, the same feature (the order of the rules aside: the
    import makes them in the order of the glyphs)."""
    key = lambda r: r["name"]  # noqa: E731
    assert a["featureTags"] == b["featureTags"]
    assert sorted(a["rules"], key=key) == sorted(b["rules"], key=key)


def same_bracket(made, back):
    made, back = normal(made), normal(back)
    order = lambda sources: sorted(sources, key=lambda s: s["layerName"])  # noqa: E731
    assert order(back["sources"]) == order(made["sources"])
    assert back["layers"] == made["layers"]
    a, b = made["customData"][bs.BRACKET], back["customData"][bs.BRACKET]
    assert (a["parent"], a["axisRules"]) == (b["parent"], b["axisRules"])


def bracket_layers(path, glyphName):
    raw = next(g for g in glyphsdiff.load(path)["glyphs"] if g["glyphname"] == glyphName)
    return [L for L in raw.get("layers") or [] if "axisRules" in (L.get("attr") or {})]


# --- 1. every rule is drawing; the rule processing stays Font settings ----------------------


def test_d1_every_rule_is_the_designers_the_rule_processing_stays_font_settings(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            # Font info's New rule, its name and range, then its pair: Ana
            # (edit only), whatever the rule's name.
            await add_rules(b, rule("", {}, sets=[{"conditions": []}]))
            before = await b.rules()
            ranged = copy.deepcopy(before)
            ranged["rules"][-1]["name"] = "BRACKET.Weight_300_400"
            ranged["rules"][-1]["conditionSets"][0]["conditions"] = [{"name": "Weight", "minValue": 300, "maxValue": 400}]
            await b.edit(*rules_change(before, ranged))
            paired = copy.deepcopy(ranged)
            paired["rules"][-1]["substitutions"] = {"A": A1}
            await b.edit(*rules_change(ranged, paired))
            assert (await b.pairs())["A"] == [(A1, "BRACKET.Weight_300_400")]
            assert A1 in await b.glyphMap()
            # The order of the rules: drawing too.
            now = await b.rules()
            moved = copy.deepcopy(now)
            moved["rules"].reverse()
            await b.edit(*rules_change(now, moved))
            assert [r["name"] for r in (await b.rules())["rules"]] == ["BRACKET.Weight_300_400", "BRACKET.Weight_600_900"]
            # The rule processing: Font settings, alone or with rules.
            now = await b.rules()
            tags = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", ["rclt"]]}
            back = {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", now["featureTags"]]}
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.edit(tags, back)
            mixed = copy.deepcopy(now)
            mixed["featureTags"] = ["rclt"]
            mixed["rules"].reverse()
            mixedChange = {"p": [], "f": "=", "a": ["conditionalSubstitutions", mixed]}
            mixedBack = {"p": [], "f": "=", "a": ["conditionalSubstitutions", now]}
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.edit(mixedChange, mixedBack)
            assert await b.rules() == now
            # Zoé, Font settings: in a font with brackets, rclt asks her to
            # confirm (g3-corr4, point 2), then passes.
            with pytest.raises(ReadOnlyError, match="Rule processing to confirm"):
                await b.edit(tags, back, who=b.manager)
            await b.confirmed(tags, back, ["rclt"])
            assert (await b.rules())["featureTags"] == ["rclt"]
            await b.edit(back, tags, who=b.manager)

    run(go())


def test_d1_round_trip(tmp_path):
    """A rule written by the designer in Font info: its bracket, exported,
    imported again: the same."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_rules(b, rule("BRACKET.Weight_300_400", {"A": A1}, ("Weight", 300, 400)))
            return await b.rules()

    rules = run(go())
    assert by_name(rules["rules"])["BRACKET.Weight_300_400"]["substitutions"] == {"A": A1}
    report, (glyphs, subs, _), (glyphs2, subs2, _), out, out2 = round_trip(tmp_path, package, [A1, "A"])
    assert not [p for p in report.problems if A1 in p or "by hand" in p], report.problems
    assert [L["attr"]["axisRules"] for L in bracket_layers(out, "A")] == [[{"max": 400}]] * 2
    same_rules(subs, subs2)
    same_bracket(glyphs[A1], glyphs2[A1])
    assert out2.read_bytes() == out.read_bytes()


# --- 2. a pair is a bracket ---------------------------------------------------------------


def test_d2_a_pair_to_a_new_name_is_made_as_add_bracket_layer(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_rules(b, rule("new", {"A": "A.new"}, ("Weight", 650, None)))
            rules = (await b.rules())["rules"]
            made = await glyph_json(b, A1)
            parent = await glyph_json(b, "A")
            return rules, made, parent, await b.glyphMap(), await b.axes()

    rules, made, parent, glyphMap, axes = run(go())
    assert "A.new" not in glyphMap
    assert by_name(rules)["BRACKET.Weight_650_900"] == rule("BRACKET.Weight_650_900", {"A": A1}, ("Weight", 650, 900))
    assert bs.info_box(made["customData"][bs.BRACKET], axes) == {"Weight": (650, 900)}
    masters = {s["locationBase"]: parent["layers"][s["layerName"]]["glyph"] for s in parent["sources"] if s.get("locationBase")}
    copied = {s["locationBase"]: made["layers"][s["layerName"]]["glyph"] for s in made["sources"]}
    assert copied == masters  # a copy of each master, as Add bracket layer


def test_d2_a_pair_to_a_glyph_of_the_font_keeps_it_and_makes_a_bracket_of_components(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_glyph_like(b, "A", "A.alt", codePoints=[0xE000])
            alt = await glyph_json(b, "A.alt")
            await add_rules(b, copy.deepcopy(TESTRULE))
            # The same glyph for another parent, another range.
            await add_rules(b, rule("H too", {"H": "A.alt"}, ("Weight", None, 400)))
            return (
                alt,
                await glyph_json(b, "A.alt"),
                await glyph_json(b, A1),
                await glyph_json(b, H1),
                await b.rules(),
                await b.glyphMap(),
            )

    alt, altAfter, a1, h1, rules, glyphMap = run(go())
    assert altAfter == alt and glyphMap["A.alt"] == [0xE000]  # neither renamed nor moved
    widths = {s["locationBase"]: alt["layers"][s["layerName"]]["glyph"]["xAdvance"] for s in alt["sources"]}
    for made in (a1, h1):
        assert {k: (c, w) for k, (c, _, w) in components_of(made).items()} == {
            k: (["A.alt"], widths[k]) for k in (LIGHT, BOLD)
        }
        assert all(not (p or {}).get("coordinates") for _, p, _ in components_of(made).values())
    named = by_name(rules["rules"])
    assert named["BRACKET.Weight_650_900"]["substitutions"] == {"A": A1}
    assert named["BRACKET.Weight_300_400"]["substitutions"] == {"H": H1}
    assert "testrule" not in named and "H too" not in named


def test_d2_the_pairs_of_one_range_are_grouped(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_rules(b, rule("one", {"A": "A.x"}, ("Weight", 650, None)))
            await add_rules(b, rule("two", {"H": "H.x"}, ("Weight", 650, 900)))
            # A pair over dollar's range joins dollar's rule.
            await add_rules(b, rule("three", {"n": "n.x"}, ("Weight", 600, None)))
            return (await b.rules())["rules"]

    rules = run(go())
    assert [r["name"] for r in rules] == ["BRACKET.Weight_600_900", "BRACKET.Weight_650_900"]
    assert rules[0]["substitutions"] == {"dollar": DOLLAR, "n": "n.BRACKET.varAlt01"}
    assert rules[1]["substitutions"] == {"A": A1, "H": H1}


def test_d2_round_trip_a_glyph_of_the_font(tmp_path):
    """A → A.alt from Font info: in the .glyphs, A's bracket layers hold a
    component of A.alt; imported again, the same bracket, the same rule,
    A.alt as it was; exported again, the same file."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_glyph_like(b, "A", "A.alt")
            await add_rules(b, copy.deepcopy(TESTRULE))

    run(go())
    report, (glyphs, subs, _), (glyphs2, subs2, map2), out, out2 = round_trip(tmp_path, package, [A1, "A.alt", "A"])
    assert not [p for p in report.problems if A1 in p or "by hand" in p], report.problems
    layers = bracket_layers(out, "A")
    assert len(layers) == 2
    assert all([c.get("ref") or c.get("name") for c in L.get("shapes") or []] == ["A.alt"] for L in layers), layers
    assert [L["attr"]["axisRules"] for L in layers] == [[{"min": 650}]] * 2
    same_rules(subs, subs2)
    same_bracket(glyphs[A1], glyphs2[A1])
    assert normal(glyphs2["A.alt"])["layers"] == normal(glyphs["A.alt"])["layers"]
    assert out2.read_bytes() == out.read_bytes()


def test_d2_round_trip_a_new_name(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_rules(b, rule("new", {"H": "H.wide"}, ("Weight", 700, 800)))

    run(go())
    report, (glyphs, subs, _), (glyphs2, subs2, _), out, out2 = round_trip(tmp_path, package, [H1])
    assert [L["attr"]["axisRules"] for L in bracket_layers(out, "H")] == [[{"min": 700, "max": 800}]] * 2
    same_rules(subs, subs2)
    same_bracket(glyphs[H1], glyphs2[H1])
    assert out2.read_bytes() == out.read_bytes()


# --- 3. the guards ----------------------------------------------------------------------------


GUARDED = [
    (
        "two sets",
        rule("two", {"A": "A.x"}, sets=[
            {"conditions": [{"name": "Weight", "minValue": 300, "maxValue": 400}]},
            {"conditions": [{"name": "Weight", "minValue": 800, "maxValue": 900}]},
        ]),
        "2 sets of conditions",
    ),
    ("no range", rule("free", {"A": "A.x"}, sets=[{"conditions": []}]), "has no range"),
    ("whole axis", rule("whole", {"A": "A.x"}, ("Weight", None, None)), "has no range"),
    ("no such axis", rule("width", {"A": "A.x"}, ("Width", 50, 75)), "Width is not an axis of the font"),
    ("empty", rule("empty", {"A": "A.x"}, ("Weight", 800, 700)), "is empty"),
    # (g3-s5c: a target with no source at a master is no refusal any more: the master takes the
    # drawing Hive interpolates there, or a copy of its source; see test_g3s5c_brackets_few_sources.py)
    ("overlap", rule("over", {"dollar": "dollar.x"}, ("Weight", 700, 800)), "has a bracket over that range already"),
    ("from a bracket", rule("bracket", {DOLLAR: "x"}, ("Weight", 300, 400)), "is a bracket glyph"),
    ("no such glyph", rule("ghost", {"ghost": "ghost.x"}, ("Weight", 300, 400)), "has no glyph ghost"),
]


@pytest.mark.parametrize("case, written, said", GUARDED, ids=[c[0] for c in GUARDED])
def test_d3_the_guards_say_why_and_change_nothing(tmp_path, case, written, said):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_glyph_like(b, "A", "A.lightonly", keep={LIGHT})
            rules, glyphMap = await b.rules(), await b.glyphMap()
            with pytest.raises(ReadOnlyError, match=said):
                await add_rules(b, written)
            with pytest.raises(ReadOnlyError, match=said):
                await add_rules(b, written, who=b.manager)  # whoever writes it
            assert await b.rules() == rules
            assert await b.glyphMap() == glyphMap

    run(go())


def test_d3_round_trip(tmp_path):
    """Refused, nothing changed: the export is HiveTest itself, and so is
    its import exported again."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_glyph_like(b, "A", "A.lightonly", keep={LIGHT})
            for _, written, said in GUARDED:
                with pytest.raises(ReadOnlyError, match=said):
                    await add_rules(b, written)
            await b.edit(*await b.unbracket("A.lightonly"))  # the glyph of the test, deleted

    run(go())
    report, (_, subs, _), (_, subs2, _), out, out2 = round_trip(tmp_path, package, [])
    assert out.read_bytes() == HIVETEST.read_bytes()
    same_rules(subs, subs2)
    assert out2.read_bytes() == out.read_bytes()


# --- 4. rules made by hand before -------------------------------------------------------------


def with_hand_rule(tmp_path):
    """HiveTest with A.alt and H.alt, and a rule made by hand before
    g3-corr2 (Weight from 650, its upper end empty), written into the
    package as an older Hive would have left it."""
    package = imported(tmp_path / "p")

    async def go():
        from fontra.backends import getFileSystemBackend
        from fontra.core.classes import ConditionalSubstitutions, structure, unstructure

        backend = getFileSystemBackend(package)
        try:
            for source, name in (("A", "A.alt"), ("H", "H.alt")):
                glyph = await backend.getGlyph(source)
                glyph.name = name
                await backend.putGlyph(name, glyph, [])
            subs = unstructure(await backend.getConditionalSubstitutions())
            subs["rules"].append(rule("testrule", {"A": "A.alt", "H": "H.alt"}, ("Weight", 650, None)))
            await backend.putConditionalSubstitutions(structure(subs, ConditionalSubstitutions))
        finally:
            await backend.aclose()

    run(go())
    return package


def test_d4_a_rule_made_by_hand_is_not_turned_into_brackets_of_itself(tmp_path):
    package = with_hand_rule(tmp_path)

    async def go():
        async with Bench(package) as b:
            hand = by_name((await b.rules())["rules"])["testrule"]
            name, change, rollback = await b.bracket("n", {"Weight": (300, 400)})
            await b.edit(change, rollback)  # the panel, another glyph
            now = await b.rules()  # Font info: dollar's range, another rule
            changed = copy.deepcopy(now)
            changed["rules"][0]["conditionSets"][0]["conditions"][0]["minValue"] = 620
            await b.edit(*rules_change(now, changed))
            return hand, by_name((await b.rules())["rules"]), await b.glyphMap()

    hand, rules, glyphMap = run(go())
    assert rules["testrule"] == hand
    assert A1 not in glyphMap and H1 not in glyphMap


def test_d4_make_it_a_bracket(tmp_path):
    package = with_hand_rule(tmp_path)

    async def go():
        async with Bench(package) as b:
            index = [r["name"] for r in (await b.rules())["rules"]].index("testrule")
            done = await b.handler.hiveMakeItABracket(index, "A", "A.alt", connection=b.designer)
            await b.handler.finishWriting()
            return done, by_name((await b.rules())["rules"]), await glyph_json(b, A1)

    done, rules, made = run(go())
    assert done is True
    assert rules["testrule"]["substitutions"] == {"H": "H.alt"}  # the other pair: as it was
    assert rules["BRACKET.Weight_650_900"] == rule("BRACKET.Weight_650_900", {"A": A1}, ("Weight", 650, 900))
    assert {k: c for k, (c, _, _) in components_of(made).items()} == {LIGHT: ["A.alt"], BOLD: ["A.alt"]}


def test_d4_make_it_a_bracket_has_the_same_guards(tmp_path):
    package = with_hand_rule(tmp_path)

    async def go():
        async with Bench(package) as b:
            rules, glyphMap = await b.rules(), await b.glyphMap()
            index = [r["name"] for r in rules["rules"]].index("testrule")
            with pytest.raises(ReadOnlyError, match="changed since"):
                await b.handler.hiveMakeItABracket(index, "H", "H.other", connection=b.designer)
            assert await b.rules() == rules and await b.glyphMap() == glyphMap
            # H.alt loses its Bold source (g3-s5c): the master takes a copy of its Light source,
            # the bracket is made, a layer at each master.
            glyph = await glyph_json(b, "H.alt")
            kept = [s for s in glyph["sources"] if s.get("locationBase") != BOLD]
            change = {"p": ["glyphs", "H.alt"], "f": "=", "a": ["sources", kept]}
            back = {"p": ["glyphs", "H.alt"], "f": "=", "a": ["sources", glyph["sources"]]}
            await b.edit(change, back)
            done = await b.handler.hiveMakeItABracket(index, "H", "H.alt", connection=b.designer)
            await b.handler.finishWriting()
            made = await glyph_json(b, H1)
            return done, {k: c for k, (c, _, _) in components_of(made).items()}

    done, held = run(go())
    assert done is True and held == {LIGHT: ["H.alt"], BOLD: ["H.alt"]}


def test_d4_the_export_says_a_rule_made_by_hand_is_not_written(tmp_path):
    package = with_hand_rule(tmp_path)
    out = tmp_path / "hand.glyphs"
    report = export_to(package, out)
    said = [p for p in report.problems if "testrule" in p]
    assert said and "not written into the .glyphs" in said[0] and "A → A.alt" in said[0], report.problems
    assert bracket_layers(out, "A") == []


def test_d4_round_trip(tmp_path):
    """Made a bracket, both pairs: exported, imported again, the same; the
    rule made by hand is gone (its pairs are brackets now)."""
    package = with_hand_rule(tmp_path)

    async def go():
        async with Bench(package) as b:
            for parent, target in (("A", "A.alt"), ("H", "H.alt")):
                index = [r["name"] for r in (await b.rules())["rules"]].index("testrule")
                await b.handler.hiveMakeItABracket(index, parent, target, connection=b.designer)
                await b.handler.finishWriting()
            return by_name((await b.rules())["rules"])

    rules = run(go())
    assert "testrule" not in rules
    assert rules["BRACKET.Weight_650_900"]["substitutions"] == {"A": A1, "H": H1}
    report, (glyphs, subs, _), (glyphs2, subs2, _), out, out2 = round_trip(tmp_path, package, [A1, H1])
    assert not [p for p in report.problems if "by hand" in p], report.problems
    same_rules(subs, subs2)
    same_bracket(glyphs[A1], glyphs2[A1])
    same_bracket(glyphs[H1], glyphs2[H1])
    assert out2.read_bytes() == out.read_bytes()
