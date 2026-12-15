"""Lot g3-s5c, point 3: *Make it a bracket* never ends in a click with no
effect. The case Jérémie saw on dev (15 December 2026): a rule made by hand
(C → C.alt, Weight 600–900) offered it in a project with the option, and a
click did nothing, nothing in the console, the same after a reload. The cause:
when the bracket could not be made (the parent has no layer at a master to
copy, every master is sparse…), ``derive`` gave nothing, the server answered
``False``, and the panel did not look at the answer. The gesture is made, or
the sentence says why and nothing changed."""

from __future__ import annotations

import asyncio
import copy
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

import fontra_hive.bracketsync as bs  # noqa: E402

RULE = {
    "name": "Ces",
    "conditionSets": [{"conditions": [{"name": "weight", "minValue": 600, "maxValue": 900}]}],
    "substitutions": {"C": "C.alt"},
}


def glyph(name, ids):
    return {
        "name": name,
        "axes": [],
        "sources": [
            {"name": i, "layerName": f"{name}-{i}", "location": {}, "locationBase": i, "inactive": False, "customData": {}}
            for i in ids
        ],
        "layers": {
            f"{name}-{i}": {"glyph": {"xAdvance": 500, "path": {"contours": [], "coordinates": [], "pointTypes": []}, "components": [], "anchors": [], "guidelines": []}, "customData": {}}
            for i in ids
        },
        "customData": {},
    }


def derive_said(glyphs, sources=None, target="C.alt"):
    sources = sources or {"L": {"name": "Light", "location": {"weight": 400}}, "B": {"name": "Bold", "location": {"weight": 900}}}

    async def read(name):
        return glyphs.get(name)

    rules = [copy.deepcopy(RULE)]
    rules[0]["substitutions"] = {"C": target}
    font = bs.Font(glyphMap={n: [] for n in glyphs}, rules=rules, featureTags=["rvrn"], customData={}, sources=sources, axes=[("weight", 400, 900)], glyph=read)
    said = []
    derived = asyncio.run(bs.derive(font, set(), rules, rules, touchedRules=[(0, "C")], said=said))
    return derived, said


def test_derive_says_why_it_made_nothing():
    # The cases of the click with no effect: nothing derived, and the reason.
    # (since the fill of g3-s5c, a parent with no source at a master is no cause: only no drawing at all is)
    derived, said = derive_said({"C": glyph("C", [])}, target="C.new")
    assert derived is None and said and "no bracket made" in said[0], said
    sparse = {"L": {"name": "Light", "location": {"weight": 400}, "isSparse": True}, "B": {"name": "Bold", "location": {"weight": 900}, "isSparse": True}}
    derived, said = derive_said({"C": glyph("C", ["L", "B"]), "C.alt": glyph("C.alt", ["L", "B"])}, sparse)
    assert derived is None and said, said
    # The control: what can be made is made, and nothing is said.
    derived, said = derive_said({"C": glyph("C", ["L", "B"]), "C.alt": glyph("C.alt", ["L", "B"])})
    assert derived is not None and not said
