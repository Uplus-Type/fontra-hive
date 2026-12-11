"""g3-corr3, G3R-9 (claude/audit-securite-2026-12-11-g3-reverification.md):
a range written into a bracket's info (Change the range, a page forced)
that overlaps another bracket of the glyph is refused with the guard's
sentence, nothing changed, as a range written in a rule is."""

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


async def _move(b, name, box):
    axes = await b.axes()
    info = (await glyph_json(b, name))["customData"][bs.BRACKET]
    moved = bs.info_with_box(info, box, axes)
    await b.edit(
        {"p": ["glyphs", name, "customData"], "f": "=", "a": [bs.BRACKET, moved]},
        {"p": ["glyphs", name, "customData"], "f": "=", "a": [bs.BRACKET, info]},
    )


def test_a_range_over_another_bracket_is_refused(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("dollar", {"Weight": (300, 400)})
            await b.edit(change, rollback)
            before = await b.rules()
            with pytest.raises(ReadOnlyError) as refused:
                await _move(b, name, {"Weight": (500, 900)})
            assert "has a bracket over that range already" in str(refused.value)
            assert await b.rules() == before
            # A range beside it goes.
            await _move(b, name, {"Weight": (300, 500)})
            rules = (await b.rules())["rules"]
            assert any(r["name"] == "BRACKET.Weight_300_500" and r["substitutions"].get("dollar") == name for r in rules)

    run(go())


def test_a_bracket_made_whole_over_another_is_refused(tmp_path):
    """A page forced: Add bracket layer's change with a range over dollar's."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("dollar", {"Weight": (700, 800)})
            with pytest.raises(ReadOnlyError):
                await b.edit(change, rollback)
            assert name not in await b.glyphMap()

    run(go())


def test_written_infos_pure():
    info = {"parent": "A", "axisRules": [{"min": 500}]}
    whole = {"c": [{"p": ["glyphs"], "f": "=", "a": ["A.BRACKET.varAlt01", {"customData": {bs.BRACKET: info}}]}]}
    assert bs.written_infos(whole) == {"A.BRACKET.varAlt01": info}
    key = {"p": ["glyphs", "A.BRACKET.varAlt01", "customData"], "f": "=", "a": [bs.BRACKET, info]}
    assert bs.written_infos(key) == {"A.BRACKET.varAlt01": info}
    assert bs.written_infos({"p": ["glyphs", "A", "customData"], "f": "=", "a": [bs.BRACKET, info]}) == {}
