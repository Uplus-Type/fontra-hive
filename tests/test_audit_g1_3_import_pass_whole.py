"""G1-3 (security audit of G1, 7 Dec 2026): a pass of a Glyphs import that
failed midway left the package half done, in silence (bracket layers and
export flags lost). The audit's proof, turned round.

Now the pass works on a copy of the package, which takes its place only
when the whole pass went through (``importer.glyphs_pass``); a pass that
fails leaves the package exactly as ``copyFont`` made it, and the person is
told (``warnings`` in the import's answer). A replacement glyph whose file
name would be too long is not made: its bracket layers stay in their
glyph, the rest of the pass goes through, and the person is told too."""

import copy
import json
import os
import pathlib
import shutil
from types import SimpleNamespace
from unittest import mock

import pytest

from conftest import files_of, run
from fontra_hive import glyphsimport as gi, importer

from test_glyphs_export import export_to, imported, needs_glyphs
from test_glyphs_import import DOLLAR_ALT, glyph_of, read, write_variant

LONG = "a" * 238


def long_bracket_variant(path, name=LONG):
    """HiveTest with a copy of dollar (bracket layers) named ``name``."""

    def change(font):
        g = copy.deepcopy(glyph_of(font, "dollar"))
        g["glyphname"] = name
        g.pop("unicode", None)
        font["glyphs"].insert(1, g)

    return write_variant(path, change)


def convert(tmp_path, upload, name="HiveTest.glyphs"):
    work = tmp_path / "work"
    work.mkdir(parents=True)
    warnings = []
    font = importer.convertToFontra(upload, name, work, warnings)
    return font, warnings


def layers_of(font: dict, name: str) -> int:
    return len(next(g for g in font["glyphs"] if g["glyphname"] == name)["layers"])


def test_a_name_too_long_leaves_out_only_its_brackets(tmp_path):
    needs_glyphs()
    import glyphsdiff

    upload = long_bracket_variant(tmp_path / "long.glyphs")
    font, warnings = convert(tmp_path / "c", upload)
    assert warnings == [importer.BRACKETS_LEFT_IN_GLYPH]
    custom, rules, glyphMap, glyphs = read(font)
    # The rest of the pass went through.
    assert DOLLAR_ALT in glyphMap and "H.draft" in custom.get(gi.SKIP_EXPORT, [])
    assert [r.name for r in rules.rules] and len(custom.get(gi.STATUS_DEFINITIONS) or []) == 3
    # The long glyph keeps its bracket layers; no replacement for it.
    assert any("^" in name for name in glyphs[LONG].layers)
    assert not any(name.startswith(LONG + gi.BRACKET_INFIX) for name in glyphMap)

    package = imported(tmp_path / "imp", source=upload, name="HiveTest.glyphs")
    out = tmp_path / "export.glyphs"
    export_to(package, out)
    exported, original = glyphsdiff.load(out), glyphsdiff.load(upload)
    assert layers_of(exported, "dollar") == layers_of(original, "dollar") == 4
    assert layers_of(exported, LONG) == layers_of(original, LONG)
    draft = next(g for g in exported["glyphs"] if g["glyphname"] == "H.draft")
    assert str(draft.get("export")) == "0"


def test_a_pass_that_fails_midway_leaves_the_package_as_converted(tmp_path, monkeypatch):
    needs_glyphs()
    from fontra.backends.fontra import FontraBackend

    upload = long_bracket_variant(tmp_path / "short.glyphs", name="adollar")
    monkeypatch.setattr(importer, "glyphs_pass", lambda source, destination: [])
    reference, _ = convert(tmp_path / "ref", upload)
    monkeypatch.undo()

    written = []
    original = FontraBackend.putGlyph
    originalRules = FontraBackend.putConditionalSubstitutions

    def in_the_pass(backend) -> bool:  # copyFont writes too, elsewhere
        return pathlib.Path(backend.path).name.endswith("-pass.fontra")

    async def putGlyph(self, name, glyph, codePoints):
        if in_the_pass(self):
            written.append(name)
        return await original(self, name, glyph, codePoints)

    async def disk_full(self, *args, **kwargs):
        if not in_the_pass(self):
            return await originalRules(self, *args, **kwargs)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(FontraBackend, "putGlyph", putGlyph)
    monkeypatch.setattr(FontraBackend, "putConditionalSubstitutions", disk_full)
    font, warnings = convert(tmp_path / "failed", upload)
    assert written, "the pass stopped before writing: not the case of the audit"
    assert warnings == [importer.PASS_FAILED]
    assert files_of(font) == files_of(reference)
    assert sorted(p.name for p in font.parent.iterdir() if p.suffix == ".fontra") == [
        "converted.fontra"
    ]


def test_the_copy_shares_no_file_the_pass_writes(tmp_path):
    """The glyphs' files of the copy are links to the package's: the pass
    writes new files, the package's stay as they were (seen through links
    of their own, made before the pass)."""
    needs_glyphs()
    upload = long_bracket_variant(tmp_path / "short.glyphs", name="adollar")
    work = tmp_path / "work"
    work.mkdir()
    real_pass = importer.glyphs_pass
    seen = {}

    def watched(source, destination):
        before = files_of(destination)
        witness = destination.with_name("witness")
        for relative in before:
            (witness / relative).parent.mkdir(parents=True, exist_ok=True)
            os.link(destination / relative, witness / relative)
        told = real_pass(source, destination)
        seen.update(before=before, after=files_of(witness), now=files_of(destination))
        return told

    with mock.patch.object(importer, "glyphs_pass", watched):
        importer.convertToFontra(upload, "HiveTest.glyphs", work)
    assert seen["after"] == seen["before"]  # not one file written into
    assert seen["now"] != seen["before"]  # and the pass went through


def test_the_import_answer_says_what_was_left_out(tmp_path, monkeypatch, fixture_fontra):
    from test_import_limits import FakeApi, make_manager

    def converted(upload, filename, work, warnings=None):
        warnings.append(importer.PASS_FAILED)
        font = work / "font.fontra"
        shutil.copytree(fixture_fontra, font)
        return font

    monkeypatch.setattr(importer, "convertToFontra", converted)
    manager = make_manager(tmp_path, FakeApi())
    access = run(manager._projectAccess(None, "ana/AnaSans"))

    def request(**query):
        data = b"{}"

        class Part:
            name = "file"
            filename = "Font.glyphs"

            async def read_chunk(self, size):
                nonlocal data
                chunk, data = data[:size], data[size:]
                return chunk

        class Reader:
            part = Part()

            async def next(self):
                part, self.part = self.part, None
                return part

        return SimpleNamespace(multipart=mock.AsyncMock(return_value=Reader()), query=query)

    for query in ({}, {}, {"branch": "production"}):  # new project, again, into a branch
        answer = json.loads(run(manager._import(request(**query), access)).body)
        assert answer["warnings"] == [importer.PASS_FAILED], answer
    monkeypatch.setattr(
        importer,
        "convertToFontra",
        lambda upload, filename, work, warnings=None: converted(upload, filename, work, []),
    )
    answer = json.loads(run(manager._import(request(), access)).body)
    assert "warnings" not in answer


def test_the_pages_show_the_warnings():
    root = pathlib.Path(__file__).parent.parent / "src" / "fontra_hive" / "client"
    home = (root / "account" / "home.js").read_text("utf-8")
    views = (root / "views" / "hive-views.js").read_text("utf-8")
    assert "importWarnings(await importWithProgress(" in home
    assert "imported.warnings" in views
