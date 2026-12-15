"""Lot g3-s5c, point 3, the server's side (HiveTest, the bench of
test_g3corr2_rules.py): *Make it a bracket* made, or refused with a sentence
and nothing changed; never ``False``."""

from __future__ import annotations

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from test_g3corr2_rules import Bench, ReadOnlyError, glyph_json, run, with_hand_rule  # noqa: E402


@pytest.mark.parametrize("sequence", ["option on", "after a reload"])
def test_the_server_makes_the_bracket_or_says_why(tmp_path, sequence):
    """A rule made by hand whose parent has no source at a master: the server
    refuses with a sentence, nothing changed, the way a page opened again
    does (a new bench) as the open one."""
    package = with_hand_rule(tmp_path)

    async def go():
        for opening in range(2 if sequence == "after a reload" else 1):
            async with Bench(package) as b:
                glyph = await glyph_json(b, "A")  # opened again, it has no sources any more (none in its JSON)
                change = {"p": ["glyphs", "A"], "f": "=", "a": ["sources", []]}
                back = {"p": ["glyphs", "A"], "f": "=", "a": ["sources", glyph.get("sources", [])]}
                await b.edit(change, back)
                rules, glyphMap = await b.rules(), await b.glyphMap()
                index = [r["name"] for r in rules["rules"]].index("testrule")
                with pytest.raises(ReadOnlyError, match="no drawing") as raised:
                    await b.handler.hiveMakeItABracket(index, "A", "A.alt", connection=b.designer)
                assert "Nothing changed." in str(raised.value)
                assert await b.rules() == rules and await b.glyphMap() == glyphMap

    run(go())
