"""g3-corr3, G3R-10 (claude/audit-securite-2026-12-11-g3-reverification.md):
Fontra's lock (``fontra.glyph.locked``) is respected by Font info as by the
panel: no bracket made on a locked parent, the range of a locked bracket and
its pair stay; with a sentence, nothing changed."""

from __future__ import annotations

import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from g3corr_bench import Bench, rules_change, run  # noqa: E402
from test_g3corr2_rules import add_rules, rule  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

A1 = "A.BRACKET.varAlt01"
DOLLAR = "dollar.BRACKET.varAlt01"


def _lock(package, name):
    s4.edit_glyph(package, name, lambda g: g.customData.__setitem__("fontra.glyph.locked", True))


def test_no_bracket_on_a_locked_parent(tmp_path):
    package = imported(tmp_path / "p")
    _lock(package, "A")

    async def go():
        async with Bench(package) as b:
            before = await b.rules()
            with pytest.raises(ReadOnlyError) as refused:
                await add_rules(b, rule("", {"A": "A.new"}, ("Weight", 500, 900)))
            assert "A is locked" in str(refused.value)
            assert A1 not in await b.glyphMap() and await b.rules() == before

    run(go())


@pytest.mark.parametrize("gesture", ["pair-out", "range"])
def test_a_locked_bracket_keeps_its_pair_and_range(tmp_path, gesture):
    package = imported(tmp_path / "p")
    _lock(package, DOLLAR)

    async def go():
        async with Bench(package) as b:
            subs = copy.deepcopy(await b.rules())
            after = copy.deepcopy(subs)
            for r in after["rules"]:
                if r["substitutions"].get("dollar") == DOLLAR:
                    if gesture == "pair-out":
                        r["substitutions"].pop("dollar")
                    else:
                        r["conditionSets"][0]["conditions"][0]["minValue"] = 700
            after["rules"] = [r for r in after["rules"] if r["substitutions"]]
            with pytest.raises(ReadOnlyError) as refused:
                await b.edit(*rules_change(subs, after))
            assert f"{DOLLAR} is locked" in str(refused.value)
            assert await b.rules() == subs and DOLLAR in await b.glyphMap()

    run(go())
