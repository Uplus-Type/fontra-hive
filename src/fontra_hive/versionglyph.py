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

**The budget of a drawing** (audit R2D-1): components nested in components
can cost twice as much at each level (a glyph that uses another twice, which
uses another twice…). The browser loads :data:`MAX_COMPONENT_DEPTH` levels
(``versionglyph.js``); the server draws the same levels, and at most
:data:`MAX_CONTOURS` contours (a component counts as one). Beyond, the
drawing is simplified and says so (``simplified``, ``simplification``): a
component deeper than that is drawn as its box (the bounds of its outline,
computed once per glyph and location), and once the contours are spent the
rest is left out. The points are counted too (RV-R2D-3): the number of
points of each glyph is read from its file **before** it is instantiated,
and a drawing has at most :data:`MAX_POINTS`; a component whose points do
not fit is drawn as its box, read from its sources without instantiating
it. The decomposition follows Fontra's
(``GlyphInstance.decomposed``: each component instantiated at its parent's
location completed by its own, transformed, a cycle stopped), done here so
that it can be counted; the interpolation stays Fontra's. Only the drawing
is simplified, never a font.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fontra.backends.fontra import deserializeGlyph
from fontra.backends.filenames import stringToFileName
from fontra.core.classes import Axes, Font, FontSource, VariableGlyph, structure
from fontra.core.instancer import FontInstancer, GlyphInstance, GlyphNotFoundError
from fontra.core.path import PackedPath, joinPaths

FONT_DATA = "font-data.json"

# The levels of components drawn below a glyph (the browser's
# MAX_COMPONENT_DEPTH, client/plugin/versionglyph.js): deeper, a box.
MAX_COMPONENT_DEPTH = 8
# The contours of one drawing, a component counting as one: beyond, left out.
MAX_CONTOURS = 20_000
# The points of one drawing (RV-R2D-3), counted before instantiating each
# glyph: a component beyond is drawn as its box.
MAX_POINTS = 200_000
# How far below the drawing a box looks for the bounds of a component.
MAX_BOX_DEPTH = 32
# What could not be drawn, said once each, at most this many.
MAX_ERRORS_SAID = 20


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
    # component) once per process: here, each answer says it, once.
    def glyphError(message):
        if message not in errors and len(errors) < MAX_ERRORS_SAID:
            errors.append(message)

    fontInstancer.glyphError = glyphError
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
    budget = Budget()
    # The glyph asked for is drawn whole: its points count all the same.
    budget.pointsLeft = max(0, budget.pointsLeft - _pathPoints(instance.glyph.path))
    paths = await _decomposed(fontInstancer, instance, None, [], 0, budget)
    return {
        "glyph": glyphName,
        "layerName": shown,
        "sourceName": sourceName,
        "xAdvance": instance.glyph.xAdvance,
        "contours": joinPaths(paths).unpackedContours(),
        "missing": sorted(reader.missing),
        "errors": errors,
        "simplified": budget.simplified,
        "simplification": budget.sentence(),
    }


# --- the decomposition, counted ------------------------------------------------------


class Budget:
    """What one drawing may still spend, and what it had to simplify."""

    def __init__(
        self,
        depth: int = MAX_COMPONENT_DEPTH,
        contours: int = MAX_CONTOURS,
        boxDepth: int = MAX_BOX_DEPTH,
        points: int = MAX_POINTS,
    ):
        self.depth = depth
        self.points = points
        self.pointsLeft = points
        self.pointCounts: dict[str, int] = {}  # glyph -> its points, read once
        self.sourceBounds: dict = {}  # glyph -> bounds of its sources
        self.heavy = 0  # components drawn as their box: too many points
        self.left = contours
        self.contours = contours
        self.boxDepth = boxDepth
        self.boxWork = contours  # glyphs looked at for the boxes
        self.boxes = 0  # components drawn as their box
        self.cut = 0  # components or contours left out
        self.bounds: dict = {}  # (glyph, location) -> bounds, for the boxes

    def spend(self, n: int) -> bool:
        if n > self.left:
            self.cut += 1
            return False
        self.left -= n
        return True

    def spendPoints(self, glyph: VariableGlyph) -> bool:
        """Whether the points of ``glyph`` (the most of its layers, read
        from its file, not instantiated) still fit; spent if so."""
        name = glyph.name
        if name not in self.pointCounts:
            self.pointCounts[name] = max(
                (_pathPoints(layer.glyph.path) for layer in glyph.layers.values()), default=0
            )
        n = self.pointCounts[name]
        if n > self.pointsLeft:
            return False
        self.pointsLeft -= n
        return True

    @property
    def simplified(self) -> bool:
        return bool(self.boxes or self.cut or self.heavy)

    def sentence(self) -> str | None:
        """What was simplified, in words (None: nothing)."""
        parts = []
        if self.boxes:
            parts.append(
                f"components more than {self.depth} levels deep are drawn as their boxes"
            )
        if self.heavy:
            parts.append(
                f"the drawing stops at {self.points:,} points, the components beyond"
                " are drawn as their boxes"
            )
        if self.cut:
            parts.append(
                f"the drawing stops at {self.contours:,} contours, the rest is left out"
            )
        if not parts:
            return None
        text = "; ".join(parts)
        return f"Simplified: {text}."


def _packed(path) -> PackedPath:
    return path if isinstance(path, PackedPath) else path.asPackedPath()


def _pathPoints(path) -> int:
    """The points of a path, counted without copying it."""
    if isinstance(path, PackedPath):
        return len(path.pointTypes)
    return sum(len(contour.points) for contour in getattr(path, "contours", []) or [])


class _Heavy:
    """A component whose points do not fit: not instantiated, its box only
    (``bounds``: those of its sources, or None)."""

    def __init__(self, bounds):
        self.bounds = bounds


def _locationKey(location: dict) -> tuple:
    return tuple(sorted(location.items()))


async def _component(
    fontInstancer, parent: GlyphInstance, component, stack: list, budget: "Budget"
):
    """The instance of ``component`` of ``parent``, as Fontra makes it
    (GlyphInstance.decomposeComponent): None for a glyph the version does
    not have, or a cycle (each said once, through glyphError); a
    :class:`_Heavy` when its points do not fit in ``budget`` (read before
    instantiating it)."""
    if component.name in stack:
        fontInstancer.glyphError(f"cyclical component reference in glyph {component.name}")
        return None, None
    try:
        instancer = await fontInstancer.getGlyphInstancer(component.name, True)
    except GlyphNotFoundError:
        fontInstancer.glyphError(
            f"glyph {parent.glyphName} references non-existing glyph: {component.name}"
        )
        return None, None
    location = parent.parentLocation | component.location
    if not budget.spendPoints(instancer.glyph):
        bounds = await _sourceBounds(fontInstancer, instancer.glyph, list(stack), 0, budget)
        return _Heavy(bounds), location
    return instancer.instantiate(location), location


def _transformOf(component, transform):
    own = component.transformation.toTransform()
    return own if transform is None else transform.transform(own)


async def _decomposed(
    fontInstancer, instance: GlyphInstance, transform, stack: list, depth: int, budget: Budget
) -> list[PackedPath]:
    """The paths of ``instance`` and of its components, within ``budget``."""
    path = _packed(instance.glyph.path)
    paths: list[PackedPath] = []
    if depth == 0:
        # The glyph asked for is drawn whole: its own file, read once.
        budget.left = max(0, budget.left - len(path.contourInfo))
    elif not budget.spend(len(path.contourInfo)):
        return paths
    paths.append(path if transform is None else path.transformed(transform))
    stack.append(instance.glyphName)
    try:
        for component in instance.glyph.components:
            if not budget.spend(1):
                continue
            child, location = await _component(fontInstancer, instance, component, stack, budget)
            if child is None:
                continue
            childTransform = _transformOf(component, transform)
            if isinstance(child, _Heavy):
                if child.bounds is not None:
                    budget.heavy += 1
                    paths.append(_rectangle(_transformedBounds(childTransform, child.bounds)))
                continue
            if depth + 1 > budget.depth:
                box = await _box(fontInstancer, child, location, childTransform, stack, budget)
                if box is not None:
                    budget.boxes += 1
                    paths.append(box)
                continue
            paths.extend(
                await _decomposed(fontInstancer, child, childTransform, stack, depth + 1, budget)
            )
    finally:
        stack.pop()
    return paths


async def _bounds(fontInstancer, instance: GlyphInstance, location, stack, level, budget):
    """The control bounds of ``instance`` with its components (xMin, yMin,
    xMax, yMax), kept per (glyph, location): a component used twice at
    each level is looked at once. None: nothing to bound."""
    key = (instance.glyphName, _locationKey(location))
    if key in budget.bounds:
        return budget.bounds[key]
    if budget.boxWork <= 0:
        return None
    budget.boxWork -= 1
    bounds = _packed(instance.glyph.path).getControlBounds()
    if level < budget.boxDepth:
        stack.append(instance.glyphName)
        try:
            for component in instance.glyph.components:
                child, childLocation = await _component(
                    fontInstancer, instance, component, stack, budget
                )
                if child is None:
                    continue
                if isinstance(child, _Heavy):
                    inner = child.bounds
                else:
                    inner = await _bounds(
                        fontInstancer, child, childLocation, stack, level + 1, budget
                    )
                if inner is not None:
                    bounds = _union(
                        bounds, _transformedBounds(component.transformation.toTransform(), inner)
                    )
        finally:
            stack.pop()
    budget.bounds[key] = bounds
    return bounds


def _union(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _transformedBounds(transform, bounds):
    xMin, yMin, xMax, yMax = bounds
    corners = ((xMin, yMin), (xMin, yMax), (xMax, yMin), (xMax, yMax))
    points = [transform.transformPoint(p) for p in corners]
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    return (min(xs), min(ys), max(xs), max(ys))


async def _sourceBounds(fontInstancer, glyph: VariableGlyph, stack, level, budget):
    """The control bounds of all the layers of ``glyph`` and of their
    components, read from the files, nothing instantiated (a component
    whose points do not fit): once per glyph. None: nothing to bound."""
    name = glyph.name
    if name in budget.sourceBounds:
        return budget.sourceBounds[name]
    if budget.boxWork <= 0:
        return None
    budget.boxWork -= 1
    bounds = None
    stack.append(name)
    try:
        for layer in glyph.layers.values():
            bounds = _union(bounds, _packed(layer.glyph.path).getControlBounds())
            if level >= budget.boxDepth:
                continue
            for component in layer.glyph.components:
                if component.name in stack:
                    continue
                try:
                    instancer = await fontInstancer.getGlyphInstancer(component.name, True)
                except GlyphNotFoundError:
                    continue
                inner = await _sourceBounds(fontInstancer, instancer.glyph, stack, level + 1, budget)
                if inner is not None:
                    bounds = _union(
                        bounds, _transformedBounds(component.transformation.toTransform(), inner)
                    )
    finally:
        stack.pop()
    budget.sourceBounds[name] = bounds
    return bounds


async def _box(fontInstancer, instance, location, transform, stack, budget):
    """A component too deep to draw: the rectangle of its bounds."""
    bounds = await _bounds(fontInstancer, instance, location, stack, 0, budget)
    if bounds is None:
        return None
    return _rectangle(_transformedBounds(transform, bounds))


def _rectangle(bounds) -> PackedPath:
    xMin, yMin, xMax, yMax = bounds
    return PackedPath.fromUnpackedContours(
        [
            {
                "points": [
                    {"x": xMin, "y": yMin},
                    {"x": xMin, "y": yMax},
                    {"x": xMax, "y": yMax},
                    {"x": xMax, "y": yMin},
                ],
                "isClosed": True,
            }
        ]
    )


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
