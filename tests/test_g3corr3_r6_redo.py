"""g3-corr3, G3R-6 (claude/audit-securite-2026-12-11-g3-reverification.md):
a change that makes a bracket glyph under a name the font has now (the Redo
of a bracket undone after someone made another under that first free name,
the Undo of a Delete) is refused with a sentence: nothing replaced."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, run  # noqa: E402
from test_g3corr2_rules import glyph_json  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

A1 = "A.BRACKET.varAlt01"


def test_a_redo_does_not_replace_a_bracket_made_since(tmp_path):
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            a, aChange, aRollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(aChange, aRollback)
            await b.edit(aRollback, aChange)  # Mei: Undo
            z, zChange, zRollback = await b.bracket("A", {"Weight": (300, 400)})
            assert z == a == A1
            await b.edit(zChange, zRollback, who=b.manager)
            with pytest.raises(ReadOnlyError) as refused:
                await b.edit(aChange, aRollback)  # Mei: Redo
            state["said"] = str(refused.value)
            state["info"] = (await glyph_json(b, A1))["customData"][bs.BRACKET]

    run(go())
    assert "made again since" in state["said"]
    assert bs.info_box(state["info"], [("Weight", 300, 900)]) == {"Weight": (300, 400)}


def test_a_redo_on_a_free_name_goes(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            a, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(change, rollback)
            await b.edit(rollback, change)  # Undo
            await b.edit(change, rollback)  # Redo
            assert A1 in await b.glyphMap()

    run(go())


def test_made_brackets_pure():
    change = {"c": [{"p": ["glyphs"], "f": "=", "a": [A1, {}]}, {"p": ["glyphMap"], "f": "=", "a": [A1, []]}]}
    assert bs.made_brackets(change) == {A1}
    assert bs.made_again_refusal(change, {A1: []})
    assert bs.made_again_refusal(change, {}) is None
    # Code points of a glyph, an edit inside a bracket: not a making.
    assert bs.made_brackets({"p": ["glyphMap"], "f": "=", "a": [A1, [65]]}) == set()
    assert bs.made_brackets({"p": ["glyphs", A1, "customData"], "f": "=", "a": ["x", 1]}) == set()
