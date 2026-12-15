"""Lot g3-s5c, point 5: a bracket is made for a glyph that has not one source
at each master, as a substitution allows (Jérémie's constats of 15 December
2026: *Add bracket layer* on A, Weight 600–900, said « A has no layer at a
master to copy »; *Make it a bracket* on « Ces » (C → C.alt) did nothing).

- a source placed at the position of a master (no ``locationBase``, as a font
  born in Hive makes them) counts as the layer of that master;
- the bracket has a source at the masters where the glyph has one (Jérémie's
  decision of 15 December 2026, G3R5-6, b: the export interpolates the others
  for the file, as it does for the glyph); a glyph with a source between the
  masters has its bracket at all of them, with the drawing Hive interpolates
  there, else a copy of the glyph's source;
- the target of a pair to a glyph of the font gives its advance at each of
  those masters, the same way;
- what does not calculate (a glyph with no drawing at all) is refused, with a
  sentence.

Pure: ``bracketsync`` on plain data (no Fontra font, no browser)."""

from __future__ import annotations

import asyncio
import copy
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))

import fontra_hive.bracketsync as bs  # noqa: E402

AXES = [("weight", 400, 900)]
MASTERS = {"L": {"name": "Light", "location": {"weight": 400}}, "B": {"name": "Bold", "location": {"weight": 900}}}
BOX = {"weight": (600, 900)}


def drawn(advance):
    return {"xAdvance": advance, "path": {"contours": [], "coordinates": [10.4, 20.6], "pointTypes": []}, "components": [], "anchors": [], "guidelines": []}


def glyph(name, placements, base=True):
    """``placements``: ``{master id: advance}``; ``base``: the source is based
    on the master (``locationBase``), else placed at its position (a font born in Hive)."""
    sources, layers = [], {}
    for sourceId, advance in placements.items():
        layerName = f"{name}-{sourceId}"
        source = {"name": sourceId, "layerName": layerName, "location": {}, "locationBase": None, "inactive": False, "customData": {bs.STATUS: 2}}
        if base:
            source["locationBase"] = sourceId
        else:
            source["location"] = dict(MASTERS[sourceId]["location"])
        sources.append(source)
        layers[layerName] = {"glyph": drawn(advance), "customData": {}}
    return {"name": name, "axes": [], "sources": sources, "layers": layers, "customData": {}}


def font_of(glyphs, rules=None, interpolate=None, sources=None):
    async def read(name):
        return copy.deepcopy(glyphs.get(name))

    return bs.Font(
        glyphMap={n: [] for n in glyphs}, rules=rules or [], featureTags=["rvrn"], customData={},
        sources=sources or MASTERS, axes=AXES, glyph=read, interpolate=interpolate,
    )


def run(coro):
    return asyncio.run(coro)


def rule(target):
    return {
        "name": "Ces",
        "conditionSets": [{"conditions": [{"name": "weight", "minValue": 600, "maxValue": 900}]}],
        "substitutions": {"C": target},
    }


def made_by_derive(glyphs, rules, interpolate=None):
    font = font_of(glyphs, rules, interpolate)
    said = []
    derived = run(bs.derive(font, set(), rules, rules, touchedRules=[(0, "C")], said=said))
    return font, derived, said


# --- A with one source ---------------------------------------------------------------


def test_a_glyph_with_one_source_has_a_bracket_with_one_source():
    for master in MASTERS:
        one = glyph("C", {master: 500})
        filled = run(bs.filled_layers(font_of({"C": one}), "C", one))
        assert filled == {}
        made = bs.bracket_glyph("C.BRACKET.varAlt01", "C", one, MASTERS, BOX, AXES, filled=filled)
        assert [s["locationBase"] for s in made["sources"]] == [master]
        assert [made["layers"][s["layerName"]]["glyph"]["xAdvance"] for s in made["sources"]] == [500]
        assert all(s["customData"] == {bs.STATUS: 2} for s in made["sources"])  # the parent's color


def with_one_between(one):
    """The glyph with a source more, between the masters."""
    one["sources"].append({"name": "between", "layerName": "between", "location": {"weight": 600}, "locationBase": None, "inactive": False, "customData": {}})
    one["layers"]["between"] = {"glyph": drawn(555), "customData": {}}
    return one


def test_the_drawing_hive_interpolates_is_used_when_there_is_one():
    one = with_one_between(glyph("C", {"L": 500}))

    async def interpolate(name, sourceId, fontSource):
        assert (name, sourceId) == ("C", "B") and fontSource["location"] == {"weight": 900}
        return drawn(777.4)

    font = font_of({"C": one}, interpolate=interpolate)
    filled = run(bs.filled_layers(font, "C", one))
    assert filled["B"][0]["xAdvance"] == 777  # interpolated, to whole units
    assert filled["B"][0]["path"]["coordinates"] == [10, 21]
    # An interpolation that fails: the copy of the source.
    async def fails(name, sourceId, fontSource):
        raise ValueError("not compatible")

    assert run(bs.filled_layers(font_of({"C": one}, interpolate=fails), "C", one))["B"][0]["xAdvance"] == 500


def test_the_bracket_of_a_pair_to_a_new_name_is_made_from_one_source():
    font, derived, said = made_by_derive({"C": glyph("C", {"L": 500})}, [rule("C.new")])
    assert derived is not None and not said, said
    assert run(bs.rules_refusal(font, [rule("C.new")], [(0, "C")])) is None


# --- a font born in Hive: sources placed at the position of a master -------------------


def test_a_source_at_the_position_of_a_master_is_the_layer_of_that_master():
    born = glyph("C", {"L": 500, "B": 650}, base=False)
    assert all(not s["locationBase"] and s["location"] for s in born["sources"])
    filled = run(bs.filled_layers(font_of({"C": born}), "C", born))
    assert filled == {}  # nothing to fill: both masters are found
    made = bs.bracket_glyph("C.BRACKET.varAlt01", "C", born, MASTERS, BOX, AXES)
    assert made is not None
    assert [made["layers"][s["layerName"]]["glyph"]["xAdvance"] for s in made["sources"]] == [500, 650]
    font, derived, said = made_by_derive({"C": born}, [rule("C.new")])
    assert derived is not None and not said, said


def test_a_born_glyph_with_one_source_placed_at_a_master():
    born = glyph("C", {"B": 650}, base=False)
    assert run(bs.filled_layers(font_of({"C": born}), "C", born)) == {}
    made = bs.bracket_glyph("C.BRACKET.varAlt01", "C", born, MASTERS, BOX, AXES)
    assert [(s["locationBase"], made["layers"][s["layerName"]]["glyph"]["xAdvance"]) for s in made["sources"]] == [("B", 650)]


# --- « Ces »: C → C.alt, both with one source --------------------------------------------


def test_ces_makes_the_bracket_whatever_the_sources_of_c_and_c_alt():
    for label, c, alt, masters in (
        ("one source each", glyph("C", {"L": 500}), glyph("C.alt", {"L": 520}), ["L"]),
        ("born, placed", glyph("C", {"L": 500, "B": 600}, base=False), glyph("C.alt", {"L": 520}, base=False), ["L", "B"]),
        ("different masters", glyph("C", {"L": 500}), glyph("C.alt", {"B": 540}), ["L"]),
    ):
        glyphs = {"C": c, "C.alt": alt}
        font, derived, said = made_by_derive(glyphs, [rule("C.alt")])
        assert derived is not None and not said, (label, said)
        assert run(bs.rules_refusal(font, [rule("C.alt")], [(0, "C")])) is None, label
        filled = run(bs.filled_layers(font, "C.alt", alt, at=bs.bracket_masters(c, MASTERS, AXES)))
        made = bs.component_glyph("C.BRACKET.varAlt01", "C", c, "C.alt", alt, MASTERS, BOX, AXES, filled=filled)
        assert made is not None, label
        assert [s["locationBase"] for s in made["sources"]] == masters, label
        for source in made["sources"]:
            components = made["layers"][source["layerName"]]["glyph"]["components"]
            assert [c["name"] for c in components] == ["C.alt"], label


def test_the_advance_of_the_component_is_the_targets_at_that_master():
    alt = glyph("C.alt", {"L": 520, "B": 560})
    made = bs.component_glyph("C.BRACKET.varAlt01", "C", glyph("C", {"L": 500, "B": 600}), "C.alt", alt, MASTERS, BOX, AXES, filled={})
    assert [made["layers"][s["layerName"]]["glyph"]["xAdvance"] for s in made["sources"]] == [520, 560]


# --- what does not calculate -----------------------------------------------------------------


def test_a_glyph_with_no_drawing_is_refused_with_a_sentence():
    empty = {"name": "C", "axes": [], "sources": [], "layers": {}, "customData": {}}
    font, derived, said = made_by_derive({"C": empty}, [rule("C.new")])
    assert derived is None and said and "no drawing" in said[0], said
    refusal = run(bs.rules_refusal(font, [rule("C.new")], [(0, "C")]))
    assert refusal and "C has no drawing" in refusal and "Draw C first" in refusal, refusal
    # The target of a pair with no drawing.
    glyphs = {"C": glyph("C", {"L": 500}), "C.alt": {"name": "C.alt", "axes": [], "sources": [], "layers": {}, "customData": {}}}
    font, derived, said = made_by_derive(glyphs, [rule("C.alt")])
    assert derived is None and said and "C.alt has no drawing" in said[0], said
    refusal = run(bs.rules_refusal(font, [rule("C.alt")], [(0, "C")]))
    assert refusal and "C.alt has no drawing" in refusal and "C.alt" in refusal, refusal
