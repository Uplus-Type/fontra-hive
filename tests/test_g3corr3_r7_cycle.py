"""g3-corr3, G3R-7 (claude/audit-securite-2026-12-11-g3-reverification.md):
a pair whose bracket would make a cycle of components is refused with a
sentence, nothing changed: a target that uses its parent, or one of the
parent's brackets, at any depth (in GlyphsApp a bracket is a layer of its
parent); a parent copied into a bracket it uses itself."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, run  # noqa: E402
from test_g3corr2_rules import add_glyph_like, add_rules, glyph_json, rule  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

A1 = "A.BRACKET.varAlt01"


async def _only_components(b, name, components):
    glyph = await glyph_json(b, name)
    before = await glyph_json(b, name)
    for layer in glyph["layers"].values():
        layer["glyph"]["path"] = {"coordinates": [], "pointTypes": [], "contourInfo": []}
        layer["glyph"]["components"] = [{"name": c} for c in components]
    await b.edit({"p": ["glyphs"], "f": "=", "a": [name, glyph]}, {"p": ["glyphs"], "f": "=", "a": [name, before]})


@pytest.mark.parametrize(
    "chain",
    [
        [("B", [A1])],  # B holds the bracket to be made
        [("B", ["C"]), ("C", ["A"])],  # B holds A, two steps down
        [("B", ["A"])],  # B holds the parent
    ],
    ids=["the-bracket", "the-parent-deep", "the-parent"],
)
def test_a_target_that_holds_its_parent_is_refused(tmp_path, chain):
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            for name, _ in chain:
                await add_glyph_like(b, "A", name)
            for name, components in chain:
                await _only_components(b, name, components)
            before = await b.rules()
            with pytest.raises(ReadOnlyError) as refused:
                await add_rules(b, rule("", {"A": "B"}, ("Weight", 500, 900)))
            state["said"] = str(refused.value)
            state["glyphMap"] = await b.glyphMap()
            state["same"] = await b.rules() == before

    run(go())
    assert "cycle of components" in state["said"]
    assert A1 not in state["glyphMap"] and state["same"]


def test_a_parent_that_holds_its_own_bracket_to_be_made_is_refused(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_glyph_like(b, "H", "Q")
            await _only_components(b, "Q", [A1.replace("A.", "Q.")])
            with pytest.raises(ReadOnlyError) as refused:
                await add_rules(b, rule("", {"Q": "Q.new"}, ("Weight", 500, 900)))
            assert "cycle of components" in str(refused.value)

    run(go())


def test_a_target_of_components_without_cycle_goes(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_glyph_like(b, "A", "B")
            await _only_components(b, "B", ["H"])
            await add_rules(b, rule("", {"A": "B"}, ("Weight", 500, 900)))
            assert A1 in await b.glyphMap()

    run(go())
