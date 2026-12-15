"""A bench for lot g3-corr8 (audit g3-reverif5): fonts whose glyphs have few
sources, or sources placed by position; the bracket the server makes
(``bracketsync``, read by the server's own handler) and the one the panel
makes (``glyphsapp.js`` in Node, with Fontra's own VariableGlyphController:
``panel_brackets.mjs``)."""

from __future__ import annotations

import copy
import json
import os
import pathlib
import shutil
import subprocess

import pytest
from g3corr_bench import Bench, run
from g3s4_bench import edit_glyph
from test_g3corr2_rules import add_rules, rule

from fontra_hive import bracketsync as bs

FONTRA = pathlib.Path(os.environ.get("G3_FONTRA") or pathlib.Path.home() / "GitHub" / "fontra")
PANEL_MJS = pathlib.Path(__file__).parent / "panel_brackets.mjs"
GLYPHSAPP_JS = pathlib.Path(bs.__file__).parent / "client" / "plugin" / "glyphsapp.js"
BOX = {"Weight": (600, 900)}


def backend_do(package, func):
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            return await func(backend)
        finally:
            await backend.aclose()

    return run(go())


def font_sources(package) -> dict:
    async def go(b):
        return dict(await b.getSources())

    return backend_do(package, go)


def put_font_source(package, sourceId, like, name, location):
    async def go(b):
        sources = dict(await b.getSources())
        sources[sourceId] = copy.deepcopy(sources[like])
        sources[sourceId].name, sources[sourceId].location = name, location
        await b.putSources(sources)

    backend_do(package, go)


def keep_sources(package, name, keep):
    """The sources of ``name`` at the font sources ``keep`` only."""

    def change(glyph):
        glyph.sources = [s for s in glyph.sources if s.locationBase in keep]
        glyph.layers = {s.layerName: glyph.layers[s.layerName] for s in glyph.sources}

    edit_glyph(package, name, change)


def place_sources(package, name, defaults=None):
    """The sources of ``name`` by position, without ``locationBase``;
    ``defaults``: written as Fontra's *Add source* does, without the axes at
    their default."""
    sources = font_sources(package)

    def change(glyph):
        for s in glyph.sources:
            where = dict(sources[s.locationBase].location)
            if defaults is not None:
                where = {k: v for k, v in where.items() if v != defaults[k]}
            s.name, s.location, s.locationBase = s.name or sources[s.locationBase].name, where, None

    edit_glyph(package, name, change)


def add_source(package, name, like, location, edit=None):
    """A source of ``name`` placed at ``location`` (between the masters), a
    copy of its drawing at the font source ``like``; ``edit``: a change of it."""
    from fontra.core.classes import GlyphSource, Layer

    def change(glyph):
        source = next(s for s in glyph.sources if s.locationBase == like)
        drawing = copy.deepcopy(glyph.layers[source.layerName].glyph)
        if edit is not None:
            edit(drawing)
        glyph.sources.append(GlyphSource(name="between", layerName="between", location=location))
        glyph.layers["between"] = Layer(glyph=drawing)

    edit_glyph(package, name, change)


def make_pair(package, parent, target, axis="Weight", lo=600, hi=None, name="Ces", manager=False):
    """The pair written in Font info's Rules by a designer (``manager``: by a
    manager, who may set the rule processing with it)."""

    async def go():
        async with Bench(package) as b:
            await add_rules(b, rule(name, {parent: target}, (axis, lo, hi)), who=b.manager if manager else None)

    run(go())


def server_bracket(package, name, box=BOX):
    async def go():
        async with Bench(package) as b:
            font = await bs.font_of_handler(b.handler)
            glyph = await font.glyph(name)
            filled = await bs.filled_layers(font, name, glyph)
            return bs.bracket_glyph(f"{name}.BRACKET.varAlt01", name, glyph, font.sources, box, font.axes, filled=filled)

    return run(go())


def panel_bracket(tmp_path, package, name, box=BOX):
    from fontra.core.classes import unstructure

    if shutil.which("node") is None or not (FONTRA / "src-js").is_dir():
        pytest.skip("Node or Fontra's src-js is not there")

    async def go(b):
        return {
            "axes": unstructure(await b.getAxes())["axes"],
            "sources": {k: unstructure(v) for k, v in (await b.getSources()).items()},
            "glyphs": {n: unstructure(await b.getGlyph(n)) for n in await b.getGlyphMap()},
            "name": name,
            "box": box,
        }

    data = tmp_path / "panel.json"
    data.write_text(json.dumps(backend_do(package, go)))
    done = subprocess.run(
        ["node", os.fspath(PANEL_MJS), os.fspath(GLYPHSAPP_JS), os.fspath(FONTRA), os.fspath(data)],
        capture_output=True, text=True, timeout=120,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def drawn(glyph) -> dict:
    """``{master: (advance, coordinates, components, anchors by name)}``."""
    found = {}
    for s in glyph["sources"]:
        g = glyph["layers"][s["layerName"]]["glyph"]
        components = []
        for c in g.get("components") or []:
            t = c.get("transformation") or {}
            components.append((c["name"], t.get("translateX", 0), t.get("translateY", 0), c.get("customData") or {}))
        found[s["locationBase"]] = (
            g.get("xAdvance"),
            list((g.get("path") or {}).get("coordinates") or []),
            components,
            sorted((a["name"], a["x"], a["y"], str(a.get("customData") or {})) for a in g.get("anchors") or []),
        )
    return found


def advances(glyph) -> dict:
    return {k: v[0] for k, v in drawn(glyph).items()}
