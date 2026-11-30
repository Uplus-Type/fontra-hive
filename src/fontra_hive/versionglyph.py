"""A glyph as it was at one version of the font, drawn by Fontra's own code.

The editor draws a past version (the history panel's preview, a merge
conflict) with Fontra's JavaScript classes, taken from the page's
FontController (``client/plugin/versionglyph.js``). A page without Fontra's
client (the project list) asks the server instead, and the server uses
Fontra's Python classes the same way: :class:`fontra.core.instancer.FontInstancer`
over the files of that commit. Nothing here interpolates by itself.

- :func:`font_axes` reads the axes and the sources of ``font-data.json`` at a
  commit (one small file): what the browser needs to instantiate a glyph of
  that version with the axes of that version.
- :func:`glyph_outline` gives one glyph at a commit, components decomposed at
  their own locations, as contours (Fontra's unpacked contours).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fontra.backends.fontra import deserializeGlyph
from fontra.backends.filenames import stringToFileName
from fontra.core.classes import Axes, Font, FontSource, VariableGlyph, structure
from fontra.core.instancer import FontInstancer, GlyphInstance, GlyphNotFoundError

FONT_DATA = "font-data.json"


def glyph_path(glyph_name: str) -> str:
    return f"glyphs/{stringToFileName(glyph_name)}.json"


def font_axes(store, sha: str) -> dict[str, Any]:
    """``{"axes": {...}, "sources": {...}}`` of ``font-data.json`` at ``sha``,
    as stored (Fontra's format). Empty when the file is absent."""
    try:
        data = json.loads(store.read_file(sha, FONT_DATA))
    except KeyError:
        data = {}
    return {
        "axes": data.get("axes") or {"axes": []},
        "sources": data.get("sources") or {},
    }


class VersionReader:
    """The three calls ``FontInstancer`` makes on a backend, answered from
    the files of one commit. Glyphs a component names that the commit does
    not have are noted in :attr:`missing`."""

    def __init__(self, store, sha: str):
        self.store = store
        self.sha = sha
        self.missing: set[str] = set()
        self._font: Font | None = None

    def _fontData(self) -> Font:
        if self._font is None:
            self._font = structure(font_axes(self.store, self.sha), Font)
        return self._font

    async def getAxes(self) -> Axes:
        return self._fontData().axes

    async def getSources(self) -> dict[str, FontSource]:
        return self._fontData().sources

    async def getGlyph(self, glyphName: str) -> VariableGlyph | None:
        try:
            data = self.store.read_file(self.sha, glyph_path(glyphName))
        except KeyError:
            self.missing.add(glyphName)
            return None
        return deserializeGlyph(data.decode("utf-8"), glyphName)


def _sourceOfLayer(glyph: VariableGlyph, layerName: str):
    base = layerName.split("^")[0]
    for name in (layerName, base):
        for source in glyph.sources:
            if source.layerName == name:
                return source
    return None


async def _outline(
    store, sha: str, glyphName: str, layerName: str | None, location: dict | None
) -> dict[str, Any] | None:
    reader = VersionReader(store, sha)
    fontInstancer = FontInstancer(reader)
    errors: list[str] = []
    # Fontra logs what it cannot draw (an interpolation error, a missing
    # component) once per process: here, each answer says it.
    fontInstancer.glyphError = errors.append
    try:
        glyphInstancer = await fontInstancer.getGlyphInstancer(glyphName, True)
    except GlyphNotFoundError:
        return None
    reader.missing.discard(glyphName)
    glyph = glyphInstancer.glyph
    shown = None
    sourceName = None
    if layerName and layerName in glyph.layers:
        # A layer of the version, as it is: its components at the location
        # of its source, font axes only (as Fontra's getLayerGlyphController).
        shown = layerName
        source = _sourceOfLayer(glyph, layerName)
        sourceLocation = (
            fontInstancer.getGlyphSourceLocation(source) if source is not None else {}
        )
        if location:
            sourceLocation = {**sourceLocation, **location}
        if source is not None:
            sourceName = fontInstancer.getGlyphSourceName(source)
        parentLocation = {
            name: value
            for name, value in sourceLocation.items()
            if name in glyphInstancer.fontAxisNames
        }
        instance = GlyphInstance(
            glyphName,
            glyph.layers[layerName].glyph,
            None,
            parentLocation,
            fontInstancer,
        )
    else:
        # Fontra falls back to the default source when the glyph does not
        # interpolate, and says why through glyphError().
        instance = glyphInstancer.instantiate(location or {})
    decomposed = await instance.decomposed()
    return {
        "glyph": glyphName,
        "layerName": shown,
        "sourceName": sourceName,
        "xAdvance": instance.glyph.xAdvance,
        "contours": decomposed.path.unpackedContours(),
        "missing": sorted(reader.missing),
        "errors": errors,
    }


def glyph_outline(
    store,
    sha: str,
    glyphName: str,
    layerName: str | None = None,
    location: dict | None = None,
) -> dict[str, Any] | None:
    """One glyph at ``sha``, drawn by Fontra's instancer: ``layerName`` as
    it is (its components at its source's location), else the glyph at
    ``location`` (source coordinates, font and glyph axes). None when the
    glyph does not exist at that commit. Synchronous: for a thread."""
    return asyncio.run(_outline(store, sha, glyphName, layerName, location))
