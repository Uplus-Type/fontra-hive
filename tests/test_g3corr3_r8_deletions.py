"""g3-corr3, G3R-8 (claude/audit-securite-2026-12-11-g3-reverification.md):
a glyph a bracket needs is not deleted silently. The target of a bracket of
components, and a bracket glyph another glyph uses as a component, stay,
with a sentence; the export says a component of a glyph the font does not
have."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from g3corr_bench import Bench, run  # noqa: E402
from test_g3corr2_rules import add_glyph_like, add_rules, glyph_json, rule  # noqa: E402
from test_glyphs_export import export_to, imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

A1, H1 = "A.BRACKET.varAlt01", "H.BRACKET.varAlt01"


def _delete(name, glyph):
    change = {"c": [{"p": ["glyphs"], "f": "d", "a": [name]}, {"p": ["glyphMap"], "f": "d", "a": [name]}]}
    rollback = {"c": [{"p": ["glyphs"], "f": "=", "a": [name, glyph]}, {"p": ["glyphMap"], "f": "=", "a": [name, []]}]}
    return change, rollback


def test_the_target_of_a_bracket_of_components_stays(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            await add_glyph_like(b, "A", "A.alt")
            await add_rules(b, rule("", {"A": "A.alt"}, ("Weight", 500, 900)))
            with pytest.raises(ReadOnlyError) as refused:
                await b.edit(*_delete("A.alt", await glyph_json(b, "A.alt")))
            assert f"{A1} is made of A.alt" in str(refused.value)
            assert "A.alt" in await b.glyphMap()
            # Its pair out first: then it goes.
            subs = await b.rules()
            after = {**subs, "rules": [r for r in subs["rules"] if "A" not in r["substitutions"]]}
            from g3corr_bench import rules_change

            await b.edit(*rules_change(subs, after))
            await b.edit(*_delete("A.alt", await glyph_json(b, "A.alt")))
            assert "A.alt" not in await b.glyphMap()

    run(go())


def test_a_bracket_used_as_a_component_stays(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("H", {"Weight": (300, 400)})
            await b.edit(change, rollback)
            await add_glyph_like(b, "H", "X")
            glyph = await glyph_json(b, "X")
            before = await glyph_json(b, "X")
            for layer in glyph["layers"].values():
                layer["glyph"]["components"] = [{"name": name}]
            await b.edit({"p": ["glyphs"], "f": "=", "a": ["X", glyph]}, {"p": ["glyphs"], "f": "=", "a": ["X", before]})
            delete, undelete = await b.unbracket(name)
            with pytest.raises(ReadOnlyError) as refused:
                await b.edit(delete, undelete)
            assert "X uses H.BRACKET.varAlt01" in str(refused.value)
            assert H1 in await b.glyphMap()
            # X and the bracket deleted together: both go.
            both = {"c": [delete, {"p": ["glyphs"], "f": "d", "a": ["X"]}, {"p": ["glyphMap"], "f": "d", "a": ["X"]}]}
            back = {"c": [undelete, {"p": ["glyphs"], "f": "=", "a": ["X", glyph]}, {"p": ["glyphMap"], "f": "=", "a": ["X", []]}]}
            await b.edit(both, back)
            assert H1 not in await b.glyphMap() and "X" not in await b.glyphMap()

    run(go())


def test_the_export_says_a_component_of_nothing(tmp_path):
    package = imported(tmp_path / "p")

    def ghost(glyph):
        from fontra.core.classes import Component

        for layer in glyph.layers.values():
            layer.glyph.components.append(Component(name="ghost"))

    s4.edit_glyph(package, "H", ghost)
    report = export_to(package, tmp_path / "out.glyphs")
    assert any("H: a component of a glyph the font does not have: ghost" in p for p in report.to_json()["problems"])


def test_deleted_glyphs_pure():
    change = {"c": [{"p": ["glyphs"], "f": "d", "a": ["A"]}, {"p": ["glyphMap"], "f": "d", "a": ["B"]}]}
    assert bs.deleted_glyphs(change) == {"A", "B"}
    assert bs.deleted_glyphs({"p": ["glyphs", "A", "layers"], "f": "d", "a": ["x"]}) == set()
