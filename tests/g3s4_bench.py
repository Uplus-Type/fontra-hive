"""Shared by the tests of g3-s4 (claude/brief-g3-creer-depuis-hive.md § 4.4,
decisions b to f, and the masters a few glyphs have): a richer HiveTest,
written from HiveTest.glyphs with what GlyphsApp keeps and Fontra's model
has no place for, and the way round (import, export, import again, export
again).

``HIVE_KEEP_GLYPHS=<folder>``: the files written are copied there (for
GlyphsApp 3)."""

import asyncio
import copy
import os
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from test_glyphs_export import HIVETEST, export_to, imported, needs_glyphs  # noqa: E402,F401

LIGHT = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E01"
BOLD = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E02"


def run(coro):
    return asyncio.run(coro)


def keep(path: pathlib.Path, name: str) -> None:
    folder = os.environ.get("HIVE_KEEP_GLYPHS")
    if folder:
        pathlib.Path(folder).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, pathlib.Path(folder) / name)


def raw_of(path) -> dict:
    """The file as fontra-glyphs reads it (openstep_plist)."""
    from fontra_glyphs.utils import openstepPlistFromPath

    return openstepPlistFromPath(path)


def write_glyphs(raw: dict, path: pathlib.Path) -> pathlib.Path:
    """A .glyphs file as fontra-glyphs writes one."""
    from fontra_hive import glyphssettings

    glyphssettings.write_raw(raw, path)
    return path


def glyph_of(raw: dict, name: str) -> dict:
    return next(g for g in raw["glyphs"] if g["glyphname"] == name)


def layer_of(rawGlyph: dict, layerId: str) -> dict:
    return next(L for L in rawGlyph["layers"] if L.get("layerId") == layerId)


def rich_hivetest(path: pathlib.Path, change=None) -> pathlib.Path:
    """HiveTest.glyphs, with ``change(raw)`` applied, written at ``path``."""
    raw = raw_of(HIVETEST)
    if change is not None:
        change(raw)
    return write_glyphs(raw, path)


def custom_of(package, glyphName=None) -> dict:
    """The customData of the font (``glyphName`` None) or of a glyph, with
    the customData of each of its layers (``{"glyph": …, "layers": {name: …},
    "anchors": {layer: [customData…]}, "components": {layer: [customData…]}}``)."""
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            if glyphName is None:
                return dict(await backend.getCustomData())
            glyph = await backend.getGlyph(glyphName)
            return {
                "glyph": dict(glyph.customData),
                "sources": [(s.name, s.layerName, s.locationBase, dict(s.location)) for s in glyph.sources],
                "layers": {n: dict(L.customData) for n, L in glyph.layers.items()},
                "anchors": {n: [(a.name, dict(a.customData)) for a in L.glyph.anchors] for n, L in glyph.layers.items()},
                "components": {n: [(c.name, dict(c.customData)) for c in L.glyph.components] for n, L in glyph.layers.items()},
            }
        finally:
            await backend.aclose()

    return run(go())


def edit_glyph(package, glyphName, func):
    """``func(glyph)`` on a glyph of the package, written back."""
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            glyph = await backend.getGlyph(glyphName)
            func(glyph)
            glyphMap = await backend.getGlyphMap()
            await backend.putGlyph(glyphName, glyph, glyphMap[glyphName])
        finally:
            await backend.aclose()

    run(go())


def edit_font_custom(package, func):
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            custom = dict(await backend.getCustomData())
            func(custom)
            await backend.putCustomData(custom)
        finally:
            await backend.aclose()

    run(go())


def round_trip(tmp_path, source: pathlib.Path, name="HiveTest.glyphs"):
    """Imported, exported; that file imported again and exported again.
    Returns ``(first package, first file, second package, second file)``;
    the two files are the same, byte for byte."""
    one = imported(tmp_path / "one", source=source, name=name)
    out1 = tmp_path / "out1.glyphs"
    report = export_to(one, out1)
    assert not report.refused, report.to_json()
    two = imported(tmp_path / "two", source=out1, name=name)
    out2 = tmp_path / "out2.glyphs"
    export_to(two, out2)
    assert out2.read_bytes() == out1.read_bytes(), glyphsdiff.summary(glyphsdiff.diff(out1, out2))
    return one, out1, two, out2


def without_template(package: pathlib.Path) -> pathlib.Path:
    """The package as a font born in Hive would be: no template."""
    shutil.rmtree(package / "hive")
    return package


def skeleton_export(package, out):
    from fontra_hive import glyphsexport

    return run(glyphsexport.export(package, None, out))


def no_hive_keys_in_user_data(path) -> list:
    """The userData of the file (font, glyphs, layers, anchors) that holds a
    key of Hive's customData (``com.fontrahive.glyphs.*``): fontra-glyphs
    must write none of them."""
    found = []

    def look(where, data):
        if isinstance(data, dict):
            for key, value in data.items():
                if key == "userData" and isinstance(value, dict):
                    found.extend(f"{where}: {k}" for k in value if str(k).startswith("com.fontrahive.glyphs"))
                look(f"{where}/{key}", value)
        elif isinstance(data, list):
            for i, item in enumerate(data):
                look(f"{where}[{i}]", item)

    look("", glyphsdiff.load(path))
    return found
