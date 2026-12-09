"""The range of a rule made in Font info (g3-corr2): a rule ``A → A.alt``
on Weight from 650 with its upper end left empty did not substitute over
its whole range in the editor, while a rule made by the panel did.

The cause is in Fontra (``prepareConditionalSubstitutions``,
shaper-controller.js): an end left empty takes the axis' extreme **in user
coordinates** (``axis.maxValue``) and then maps it as if it were a design
value; a font with an axis mapping (HiveTest: user 300–700, design 300–900)
gets a rule that stops before the end of the axis. The panel and the
import write both ends, in design coordinates: Fontra maps them right.

The correction is Hive's (Fontra is not changed): the rules the server
writes always have both ends, in design coordinates. These tests run
Fontra's own function (fontra_rules.py, node) on the rules the server
leaves."""

from __future__ import annotations

import copy
import json
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import fontra_rules  # noqa: E402
from g3corr_bench import Bench, rules_change, run  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

TESTRULE = {
    "name": "testrule",
    "conditionSets": [{"conditions": [{"name": "Weight", "minValue": 650, "maxValue": None}]}],
    "substitutions": {"A": "A.alt"},
}


def font_axes(package):
    return json.loads((package / "font-data.json").read_text("utf-8"))["axes"]["axes"]


async def add_glyph_like(b, source, name, who=None):
    """``name``, a copy of ``source`` (its sources and layers), made as
    Fontra makes a glyph (a change of glyphs and of the glyph map)."""
    from fontra.core.classes import unstructure

    glyph = unstructure(await b.handler.getGlyph(source))
    glyph["name"] = name
    change = {"c": [{"p": ["glyphs"], "f": "=", "a": [name, glyph]}, {"p": ["glyphMap"], "f": "=", "a": [name, []]}]}
    rollback = {"c": [{"p": ["glyphs"], "f": "d", "a": [name]}, {"p": ["glyphMap"], "f": "d", "a": [name]}]}
    await b.edit(change, rollback, who=who)


def test_fontra_reads_an_open_end_in_user_coordinates(tmp_path):
    """The cause, in Fontra itself: the same range, with its upper end
    written or left empty, does not give the same rule in the editor. If
    Fontra corrects it one day, this test says so (skipped)."""
    fontra_rules.needs_fontra()
    package = imported(tmp_path / "p")
    axes = font_axes(package)
    weight = axes[0]
    assert weight.get("mapping"), "HiveTest has a mapping on Weight"
    written = copy.deepcopy(TESTRULE)
    written["conditionSets"][0]["conditions"][0]["maxValue"] = 900  # design max
    out = fontra_rules.ranges([TESTRULE, written], axes, ["A", "A.alt"])
    (open_lo, open_hi) = out[0][0][0]["wght"]
    (lo, hi) = out[1][0][0]["wght"]
    assert hi == pytest.approx(weight["maxValue"])  # both ends written: up to the end
    if open_hi == pytest.approx(weight["maxValue"]):
        pytest.skip("Fontra now reads an open end right")
    assert open_hi < weight["maxValue"]  # the editor stops before the end of the axis


def test_a_rule_made_in_font_info_substitutes_over_its_whole_range(tmp_path):
    """testrule (A → A.alt, Weight from 650, upper end empty) written in Font
    info by a designer: in the editor, it substitutes from 650 to the end of
    the axis, as a bracket made by the panel over the same range."""
    package = imported(tmp_path / "p")
    axes = font_axes(package)
    weight = axes[0]

    async def go():
        async with Bench(package) as b:
            await add_glyph_like(b, "A", "A.alt")
            before = await b.rules()
            after = copy.deepcopy(before)
            after["rules"].append(copy.deepcopy(TESTRULE))
            await b.edit(*rules_change(before, after))  # Ana, designer: edit only
            fromFontInfo = (await b.rules())["rules"]
            name, change, rollback = await b.bracket("H", {"Weight": (650, 900)})
            await b.edit(change, rollback)  # the panel, same range
            return fromFontInfo, (await b.rules())["rules"], list(await b.glyphMap())

    fromFontInfo, rules, names = run(go())
    out = fontra_rules.ranges(rules, axes, names)
    used = {}
    for (conditionSets, substitutions) in out:
        for parent in substitutions:
            used[parent] = conditionSets[0]["wght"]
    start = fontra_rules.user_value(weight, 650)
    assert used["H"] == pytest.approx([start, weight["maxValue"]])  # the panel's
    assert used["A"] == pytest.approx(used["H"])  # Font info's: the same range
    for rule in fromFontInfo:
        for condition in rule["conditionSets"][0]["conditions"]:
            assert condition["minValue"] is not None and condition["maxValue"] is not None, rule
