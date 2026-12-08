"""The export to Glyphs and the import, after the corrections of the audit
of G3 (claude/audit-securite-2026-12-09-g3.md, g3-corr). One part per
finding; the audit's own proofs (``Claude outputs/audit-g3``) are run
beside these by the script of the session."""

from __future__ import annotations

import asyncio
import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from test_glyphs_export import export_to, imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def raw_glyph(path, name):
    return next(g for g in glyphsdiff.load(path)["glyphs"] if g["glyphname"] == name)


def bracket_layers(raw):
    return [L for L in raw.get("layers") or [] if "axisRules" in (L.get("attr") or {})]


def write_bracket(package, parent, box, *, name=None, sync=True, edit=None):
    """A bracket as the panel makes it, written into the package; ``sync``:
    and what the server writes after it (its rule); ``edit(glyph)``: a
    change of the glyph's JSON before it is written. Returns its name."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import VariableGlyph, structure, unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            font = await bs.font_of_backend(backend)
            made = name or bs.first_free_name(parent, font.glyphMap)
            glyph = bs.bracket_glyph(made, parent, await font.glyph(parent), font.sources, box, font.axes)
            if edit is not None:
                edit(glyph)
            await backend.putGlyph(made, structure(glyph, VariableGlyph), [])
            if sync:
                await bs.sync_backend(backend, {made})
            return made
        finally:
            await backend.aclose()

    return run(go())


# --- G3-1 ------------------------------------------------------------------------------


def test_g3_1_a_bracket_without_rule_is_written_as_a_glyph_and_said(tmp_path):
    """Hive takes the rule for what makes a bracket active: one without
    (made before the server kept them in line, or written by hand) is no
    bracket layer of the .glyphs either, and the export says why."""
    package = imported(tmp_path / "p")
    name = write_bracket(package, "A", {"Weight": (500, 900)}, sync=False)
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    assert bracket_layers(raw_glyph(out, "A")) == []
    assert raw_glyph(out, name)
    assert [p for p in report.problems if name in p and "no rule" in p], report.problems


def test_g3_1_with_its_rule_it_is_a_bracket_layer(tmp_path):
    package = imported(tmp_path / "p")
    name = write_bracket(package, "A", {"Weight": (500, 900)})
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    assert [L["attr"]["axisRules"] for L in bracket_layers(raw_glyph(out, "A"))] == [[{"min": 500}]] * 2
    assert not [p for p in report.problems if name in p], report.problems
