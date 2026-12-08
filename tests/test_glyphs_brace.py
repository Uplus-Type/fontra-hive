"""Brace layers made in Hive (G3 session 1, claude/brief-g3-creer-depuis-hive.md
§ 4.1, point 3): a source of one glyph at a place where the font has no
master, made as Fontra's *Add source* makes it (``panel-designspace-
navigation.js``, ``addSourceFromInterpolation``: no ``locationBase``, the
whole location, the source and its layer named alike), then exported to
Glyphs and read back.

- HiveTest (with its Glyphs source): H gets a source at Weight 600. The
  ``.glyphs`` has one more layer in H, a brace layer: ``{600}``,
  ``attr.coordinates = (600)``, attached to a master; nothing else changes.
  fontra-glyphs reads it back as a source of H at Weight 600 with the same
  drawing; the import of Hive keeps it, and exports it again the same.
- HiveBorn (born in Hive, two axes, no template): A gets a source at
  Weight 400, Width 0: a brace layer ``{400,0}``; read back by Hive's
  import, at its place (fontra-glyphs alone loses the place of a glyph's
  only brace layer in a font of two axes; the import pass puts it back).
- The smart glyphs of the inventory (§ 5.1): a glyph with a glyph axis
  whose sources are at its two poles is written with its smart axis and
  read back; a source between the poles is refused (fontra-glyphs), and
  the report says so.

With ``HIVE_KEEP_GLYPHS=<folder>``, the files written are copied there (for
GlyphsApp). Skipped without Fontra and fontra-glyphs."""

import asyncio
import copy
import importlib.util
import os
import pathlib
import shutil
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from test_glyphs_export import HIVETEST, export_to, imported, needs_glyphs  # noqa: E402

DATA = pathlib.Path(__file__).parent / "data"


def run(coro):
    return asyncio.run(coro)


def keep(path: pathlib.Path, name: str) -> None:
    """A copy for GlyphsApp, when asked (HIVE_KEEP_GLYPHS)."""
    folder = os.environ.get("HIVE_KEEP_GLYPHS")
    if folder:
        pathlib.Path(folder).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, pathlib.Path(folder) / name)


def hiveborn():
    spec = importlib.util.spec_from_file_location("make_hiveborn", DATA / "make_hiveborn.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def add_source(package, glyphName, name, location, fromLayerOf, xAdvance=None, shift=0) -> dict:
    """A source of ``glyphName`` at ``location`` (design coordinates, every
    axis), as Fontra's Add source makes it; its layer a copy of the layer of
    the master ``fromLayerOf`` (moved by ``shift``, its width ``xAdvance``).
    Returns the layer, as JSON."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import GlyphSource, Layer, unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            glyph = await backend.getGlyph(glyphName)
            master = next(s for s in glyph.sources if s.locationBase == fromLayerOf and not s.location)
            layer = copy.deepcopy(glyph.layers[master.layerName])
            layer.customData.pop("com.glyphsapp.layer.layerId", None)
            if shift:
                layer.glyph.path = layer.glyph.path.transformed(_translation(shift))
            if xAdvance is not None:
                layer.glyph.xAdvance = xAdvance
            glyph.sources.append(GlyphSource(name=name, layerName=name, location=dict(location), locationBase=None))
            glyph.layers[name] = Layer(glyph=layer.glyph, customData=layer.customData)
            glyphMap = await backend.getGlyphMap()
            await backend.putGlyph(glyphName, glyph, glyphMap[glyphName])
            return unstructure(layer.glyph)
        finally:
            await backend.aclose()

    return run(go())


def _translation(dx):
    from fontTools.misc.transform import Transform

    return Transform().translate(dx, 0)


def read_glyph(path, glyphName):
    """A glyph as fontra-glyphs reads it from a .glyphs file."""
    from fontra_glyphs.backend import GlyphsBackend

    async def go():
        backend = GlyphsBackend.fromPath(path)
        try:
            return await backend.getGlyph(glyphName)
        finally:
            await backend.aclose()

    return run(go())


def raw_glyph(path, glyphName) -> dict:
    return next(g for g in glyphsdiff.load(path)["glyphs"] if g["glyphname"] == glyphName)


def brace_layers(raw) -> list:
    return [L for L in raw["layers"] if "coordinates" in (L.get("attr") or {})]


def test_a_brace_layer_made_in_hive_with_a_glyphs_source(tmp_path):
    needs_glyphs()
    from fontra.core.classes import unstructure

    package = imported(tmp_path / "one")
    LIGHT = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E01"
    drawing = add_source(package, "H", "Weight=600", {"Weight": 600}, LIGHT, xAdvance=700, shift=20)
    out = tmp_path / "brace.glyphs"
    report = export_to(package, out)
    assert report.written == ["H"] and not report.refused, report.to_json()

    differences = glyphsdiff.diff(HIVETEST, out)
    assert differences["font"] == {}, glyphsdiff.summary(differences)
    assert list(differences["glyphs"]["changed"]) == ["H"], glyphsdiff.summary(differences)
    added = differences["glyphs"]["changed"]["H"]
    assert list(added) == ["layers"] and list(added["layers"].values()) == ["added"], added
    (layer,) = brace_layers(raw_glyph(out, "H"))
    assert layer["name"] == "{600}"
    assert layer["attr"] == {"coordinates": [600]}
    assert layer["associatedMasterId"] in {m["id"] for m in glyphsdiff.load(out)["fontMaster"]}
    assert layer["width"] == 700
    # What fontra-glyphs adds: Fontra's names of the source and of its layer.
    assert layer.get("userData") == {"xyz.fontra.layer-name": "Weight=600", "xyz.fontra.source-name": "Weight=600"}
    keep(out, "HiveTest-brace-H.glyphs")

    # Read back by fontra-glyphs: a source of H at Weight 600, the same drawing.
    H = read_glyph(out, "H")
    source = next(s for s in H.sources if s.location == {"Weight": 600})
    assert source.locationBase is None and source.name == "Weight=600"
    assert unstructure(H.layers[source.layerName].glyph) == drawing

    # Imported by Hive again, exported again: the same file.
    again = imported(tmp_path / "two", source=out, name="HiveTest.glyphs")
    out2 = tmp_path / "again.glyphs"
    export_to(again, out2)
    assert out2.read_bytes() == out.read_bytes()


def test_a_brace_layer_made_in_a_font_born_in_hive(tmp_path):
    needs_glyphs()
    from fontra.core.classes import unstructure
    from fontra_hive import glyphsexport

    package = hiveborn().write(tmp_path)
    drawing = add_source(package, "A", "Weight=400", {"Weight": 400, "Width": 0}, "light", xAdvance=560)
    out = tmp_path / "HiveBorn.glyphs"
    report = run(glyphsexport.export(package, None, out))
    assert report.skeleton and not report.refused, report.to_json()
    (layer,) = brace_layers(raw_glyph(out, "A"))
    assert layer["name"] == "{400,0}" and layer["attr"] == {"coordinates": [400, 0]}
    keep(out, "HiveBorn-brace-A.glyphs")
    # The sparse source of the font stays what it was: a brace layer of H.
    assert [L["attr"]["coordinates"] for L in brace_layers(raw_glyph(out, "H"))] == [[500, 0]]

    # Read back by Hive's import: A's source at its place. fontra-glyphs
    # alone loses the place of a glyph's only brace layer in a font of two
    # axes (fixSmartComponentSourceLocationsFromGlyphs): the import pass
    # puts it back from the file (glyphsimport.brace_location).
    again = imported(tmp_path / "two", source=out, name="HiveBorn.glyphs")
    A, H = read_package_glyphs(again, ["A", "H"])
    sources = [s for s in A.sources if s.locationBase is None]
    assert [s.location for s in sources] == [{"Weight": 400, "Width": 0}], A.sources
    assert unstructure(A.layers[sources[0].layerName].glyph) == drawing
    assert [s.location for s in H.sources if s.locationBase is None] == [{"Weight": 500, "Width": 0}], H.sources


def read_package_glyphs(package, names):
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            return [await backend.getGlyph(n) for n in names]
        finally:
            await backend.aclose()

    return run(go())


def test_the_place_of_a_brace_layer_and_the_order_of_the_axes():
    import types

    from fontra_hive import glyphsimport as gi

    axes = ["Weight", "Width"]
    assert gi.brace_location({"attr": {"coordinates": [400, 0]}}, 3, axes) == {"Weight": 400, "Width": 0}
    assert gi.brace_location({"name": "Light {400, 0}"}, 2, axes) == {"Weight": 400, "Width": 0}
    assert gi.brace_location({"name": "[600]"}, 2, axes) is None
    assert gi.brace_location({"attr": {"axisRules": [{"min": 600}]}}, 3, axes) is None
    # fontra-glyphs keeps the axes' names as a set: the file's order comes
    # from its axes (that of axisRules and coordinates).
    font = types.SimpleNamespace(
        axes=[types.SimpleNamespace(name="Weight"), types.SimpleNamespace(name="Width")],
        axisNames={"Width", "Weight"},
        locationByMasterID={"a": {"Weight": 150, "Width": 0}, "b": {"Weight": 850, "Width": 100}},
    )
    assert gi.axis_order(font) == ["Weight", "Width"]
    assert gi._axes(font) == [("Weight", 150, 850), ("Width", 0, 100)]


def smart_glyph(package, name, poles_only=True) -> None:
    """``name``: a glyph with a glyph axis Height (0 to 100, default 0) and
    two sources per master, at its two poles (and one between them, when
    not ``poles_only``)."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import GlyphAxis, GlyphSource, Layer, StaticGlyph, VariableGlyph
    from fontra.core.path import PackedPathPointPen

    def bar(height, width):
        pen = PackedPathPointPen()
        pen.beginPath()
        for x, y in ((0, 0), (width, 0), (width, height), (0, height)):
            pen.addPoint((x, y), segmentType="line")
        pen.endPath()
        return StaticGlyph(xAdvance=width, path=pen.getPath())

    async def go():
        backend = getFileSystemBackend(package)
        try:
            sources, layers = [], {}
            masters = [k for k, s in (await backend.getSources()).items() if not s.isSparse]
            places = [0, 100] if poles_only else [0, 50, 100]
            for master in masters:
                for height in places:
                    layerName = f"{master}-height{height}"
                    sources.append(GlyphSource(name=layerName, layerName=layerName, location={"Height": height}, locationBase=master))
                    layers[layerName] = Layer(glyph=bar(100 + 5 * height, 100))
            glyph = VariableGlyph(name=name, axes=[GlyphAxis(name="Height", minValue=0, defaultValue=0, maxValue=100)], sources=sources, layers=layers)
            await backend.putGlyph(name, glyph, [])
        finally:
            await backend.aclose()

    run(go())


def test_a_smart_glyph_at_its_poles_is_written_and_read_back(tmp_path):
    needs_glyphs()
    from fontra_hive import glyphsexport

    package = hiveborn().write(tmp_path)
    smart_glyph(package, "_part.bar")
    out = tmp_path / "smart.glyphs"
    report = run(glyphsexport.export(package, None, out))
    assert "_part.bar" in report.added and not report.refused, report.to_json()
    raw = raw_glyph(out, "_part.bar")
    assert [(p["name"], p.get("bottomValue", 0), p["topValue"]) for p in raw["partsSettings"]] == [("Height", 0, 100)]
    # Each layer at a pole (glyphsLib's Pole: 1 the bottom, 2 the top).
    assert sorted(L["partSelection"]["Height"] for L in raw["layers"]) == [1, 1, 1, 2, 2, 2]
    keep(out, "HiveBorn-smart.glyphs")
    glyph = read_glyph(out, "_part.bar")
    assert [(a.name, a.minValue, a.defaultValue, a.maxValue) for a in glyph.axes] == [("Height", 0, 0, 100)]
    # Height 0 is the axis' default: fontra-glyphs may leave it out.
    assert sorted(s.location.get("Height", 0) for s in glyph.sources) == [0, 0, 0, 100, 100, 100]


def test_a_smart_glyph_between_its_poles_is_refused_and_said(tmp_path):
    needs_glyphs()
    from fontra_hive import glyphsexport

    package = hiveborn().write(tmp_path)
    smart_glyph(package, "_part.bar", poles_only=False)
    out = tmp_path / "smart.glyphs"
    report = run(glyphsexport.export(package, None, out))
    assert [r.split(":")[0] for r in report.refused] == ["_part.bar"], report.to_json()
    assert "_part.bar" not in [g["glyphname"] for g in glyphsdiff.load(out)["glyphs"]]
