"""G3-8 (claude/audit-securite-2026-12-09-g3.md), the corrections (g3-corr):
Undo and Redo of a bracket of the panel. The panel sends changes of glyphs
only (G3-1), so its undo takes back the glyph alone, on the parent's stack,
and the server places or takes away the pair of that glyph alone: never a
list of rules of another moment. The audit's three scenarios
(``undo_g3.mjs``: U1, U2, U3) and its refutation (U0), with the server's own
handler (g3corr_bench.py).

The audit's ``test_rf8*`` apply the panel's changes without a server: with
the panel sending glyphs only, no pair is made there at all, so they can no
longer pass as written; these are those tests with the server."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, run  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

DOLLAR = "dollar.BRACKET.varAlt01"


def test_rf8_undo_of_a_bracket_keeps_the_rule_of_another(tmp_path):
    """The audit's test_rf8 (undo_g3.mjs, U1) with the server: bracket of A,
    bracket of H, Undo on A: H keeps its rule."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            a, aChange, aRollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(aChange, aRollback)
            h, hChange, hRollback = await b.bracket("H", {"Weight": (300, 400)})
            await b.edit(hChange, hRollback)
            await b.edit(aRollback, aChange)  # Undo on A
            pairs = await b.pairs()
            assert a not in await b.glyphMap() and "A" not in pairs
            assert pairs["H"] == [(h, "BRACKET.Weight_300_400")]
            assert pairs["dollar"] == [(DOLLAR, "BRACKET.Weight_600_900")]

    run(go())


def test_rf8b_undo_of_a_delete_keeps_a_rule_made_since(tmp_path):
    """U2: Delete of dollar's bracket, bracket of A, Undo of the Delete."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            dChange, dRollback = await b.unbracket(DOLLAR)
            await b.edit(dChange, dRollback)
            a, aChange, aRollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(aChange, aRollback)
            await b.edit(dRollback, dChange)  # Undo of the Delete
            pairs = await b.pairs()
            assert pairs["A"] == [(a, "BRACKET.Weight_500_900")]
            assert pairs["dollar"] == [(DOLLAR, "BRACKET.Weight_600_900")]

    run(go())


def test_rf8c_redo_of_a_bracket_keeps_a_rule_made_since(tmp_path):
    """U3: bracket of A, Undo, bracket of H, Redo of A."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            a, aChange, aRollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(aChange, aRollback)
            await b.edit(aRollback, aChange)
            h, hChange, hRollback = await b.bracket("H", {"Weight": (300, 400)})
            await b.edit(hChange, hRollback)
            await b.edit(aChange, aRollback)  # Redo of A
            pairs = await b.pairs()
            assert pairs["H"] == [(h, "BRACKET.Weight_300_400")]
            assert pairs["A"] == [(a, "BRACKET.Weight_500_900")]

    run(go())


def test_ok_undo_right_after_add_gives_back_the_rules(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            a, aChange, aRollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(aChange, aRollback)
            await b.edit(aRollback, aChange)
            assert await b.rules() == before

    run(go())
