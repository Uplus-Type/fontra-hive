"""A small font made of variable components, for the tests that draw a past
version of a glyph (client/plugin/versionglyph.js, versionglyph.py).

Run ``python3 tests/varcomponents.py`` to write ``tests/data/VarComponents.fontra``
again (the font as it is "now"); :func:`past` and :func:`without` give the
other versions the tests compare with.

- One font axis, ``weight``, mapped (user 100–900, source 20–200), and two
  font sources: Regular (80) and Bold (200). Every glyph source has a
  ``locationBase``, so a glyph's sources move with the font's.
- ``stem`` has its own axis ``height``; ``bar`` its own axis ``length``.
- ``hook``: a contour with curves, and ``bar`` as a component (rotated, at
  its own ``length``): a component inside a component.
- ``t``: ``stem``, ``bar`` and ``hook``, each at its own axes, which change
  between Regular and Bold.

Made for these tests, by Jérémie Hornus / U+Type; same license as the code.
"""

from __future__ import annotations

import copy
import json
import pathlib
import sys

FONT_DIR = pathlib.Path(__file__).parent / "data" / "VarComponents.fontra"

LINE_METRICS = {
    "ascender": {"value": 750, "zone": 16},
    "xHeight": {"value": 500, "zone": 16},
    "baseline": {"value": 0, "zone": -16},
    "descender": {"value": -250, "zone": -16},
}


def rect(x0, y0, x1, y1):
    return {
        "points": [
            {"x": x0, "y": y0},
            {"x": x1, "y": y0},
            {"x": x1, "y": y1},
            {"x": x0, "y": y1},
        ],
        "isClosed": True,
    }


def hookContour(w):
    # A quarter circle, two cubic segments: the curves are drawn too.
    return {
        "points": [
            {"x": 0, "y": 0},
            {"x": w, "y": 0},
            {"x": w + 40, "y": 0, "type": "cubic"},
            {"x": w + 80, "y": 40, "type": "cubic"},
            {"x": w + 80, "y": 80, "smooth": True},
            {"x": w + 80, "y": 120, "type": "cubic"},
            {"x": w + 40, "y": 150, "type": "cubic"},
            {"x": w, "y": 150},
            {"x": 0, "y": 150},
        ],
        "isClosed": True,
    }


def layer(contours=(), components=(), xAdvance=500):
    return {
        "glyph": {
            "path": {"contours": list(contours)},
            "components": list(components),
            "xAdvance": xAdvance,
        }
    }


def component(name, location=None, **transformation):
    t = {
        "translateX": 0,
        "translateY": 0,
        "rotation": 0,
        "scaleX": 1,
        "scaleY": 1,
        "skewX": 0,
        "skewY": 0,
        "tCenterX": 0,
        "tCenterY": 0,
    }
    t.update(transformation)
    return {"name": name, "transformation": t, "location": location or {}}


def source(name, layerName, base, location=None):
    return {
        "name": name,
        "layerName": layerName,
        "locationBase": base,
        "location": location or {},
    }


def now() -> dict:
    """The font as it is now: {"fontData", "glyphMap", "glyphs"}."""
    fontData = {
        "axes": {
            "axes": [
                {
                    "name": "weight",
                    "label": "Weight",
                    "tag": "wght",
                    "minValue": 100,
                    "defaultValue": 400,
                    "maxValue": 900,
                    "mapping": [[100, 20], [400, 80], [900, 200]],
                }
            ]
        },
        "sources": {
            "regular": {
                "name": "Regular",
                "location": {"weight": 80},
                "lineMetricsHorizontalLayout": LINE_METRICS,
            },
            "bold": {
                "name": "Bold",
                "location": {"weight": 200},
                "lineMetricsHorizontalLayout": LINE_METRICS,
            },
        },
    }
    stem = {
        "name": "stem",
        "axes": [{"name": "height", "minValue": 300, "defaultValue": 500, "maxValue": 800}],
        "sources": [
            source("Regular", "regular", "regular"),
            source("Bold", "bold", "bold"),
            source("Regular tall", "regular-tall", "regular", {"height": 800}),
            source("Bold tall", "bold-tall", "bold", {"height": 800}),
        ],
        "layers": {
            "regular": layer([rect(0, 0, 80, 500)], xAdvance=80),
            "bold": layer([rect(0, 0, 200, 500)], xAdvance=200),
            "regular-tall": layer([rect(0, 0, 80, 800)], xAdvance=80),
            "bold-tall": layer([rect(0, 0, 200, 800)], xAdvance=200),
        },
    }
    bar = {
        "name": "bar",
        "axes": [{"name": "length", "minValue": 100, "defaultValue": 300, "maxValue": 600}],
        "sources": [
            source("Regular", "regular", "regular"),
            source("Bold", "bold", "bold"),
            source("Regular long", "regular-long", "regular", {"length": 600}),
            source("Bold long", "bold-long", "bold", {"length": 600}),
        ],
        "layers": {
            "regular": layer([rect(0, 0, 300, 60)], xAdvance=300),
            "bold": layer([rect(0, 0, 300, 110)], xAdvance=300),
            "regular-long": layer([rect(0, 0, 600, 60)], xAdvance=600),
            "bold-long": layer([rect(0, 0, 600, 110)], xAdvance=600),
        },
    }
    hook = {
        "name": "hook",
        "sources": [source("Regular", "regular", "regular"), source("Bold", "bold", "bold")],
        "layers": {
            "regular": layer(
                [hookContour(60)],
                [component("bar", {"length": 150}, translateX=60, translateY=150, rotation=90)],
                xAdvance=220,
            ),
            "bold": layer(
                [hookContour(110)],
                [component("bar", {"length": 200}, translateX=110, translateY=150, rotation=90)],
                xAdvance=300,
            ),
        },
    }
    t = {
        "name": "t",
        "sources": [source("Regular", "regular", "regular"), source("Bold", "bold", "bold")],
        "layers": {
            "regular": layer(
                [],
                [
                    component("stem", {"height": 700}, translateX=40),
                    component("bar", {"length": 380}, translateY=450),
                    component("hook", {}, translateX=120, scaleX=0.8, scaleY=0.8),
                ],
                xAdvance=420,
            ),
            "bold": layer(
                [],
                [
                    component("stem", {"height": 650}, translateX=30),
                    component("bar", {"length": 460}, translateY=430),
                    component("hook", {}, translateX=230, scaleX=0.8, scaleY=0.8),
                ],
                xAdvance=540,
            ),
        },
    }
    glyphs = {g["name"]: g for g in (stem, bar, hook, t)}
    glyphMap = {"stem": [], "bar": [], "hook": [], "t": [ord("t")]}
    return {"fontData": fontData, "glyphMap": glyphMap, "glyphs": glyphs}


def past(font: dict) -> dict:
    """An earlier version: the Bold source sat at 180, the bar was thinner,
    and t's bar was shorter in Regular. Drawing it with today's data would
    be visibly wrong."""
    font = copy.deepcopy(font)
    font["fontData"]["sources"]["bold"]["location"]["weight"] = 180
    bar = font["glyphs"]["bar"]["layers"]
    for name, (length, thickness) in {
        "regular": (300, 50),
        "bold": (300, 100),
        "regular-long": (600, 50),
        "bold-long": (600, 100),
    }.items():
        bar[name]["glyph"]["path"]["contours"] = [rect(0, 0, length, thickness)]
    t = font["glyphs"]["t"]["layers"]["regular"]["glyph"]
    t["components"][1]["location"] = {"length": 340}
    return font


def without(font: dict, glyphName: str) -> dict:
    """The same version without one glyph (a base glyph absent then)."""
    font = copy.deepcopy(font)
    del font["glyphs"][glyphName]
    del font["glyphMap"][glyphName]
    return font


def glyphFileName(glyphName: str) -> str:
    # Fontra's file names (fontra.backends.filenames): a capital gets "^1";
    # these names are all lowercase.
    assert glyphName == glyphName.lower()
    return f"{glyphName}.json"


def files(font: dict) -> dict[str, str]:
    """The font as a .fontra package: relative path → text."""
    out = {
        "font-data.json": json.dumps(font["fontData"], indent=0) + "\n",
        "glyph-info.csv": "glyph name;code points\n"
        + "".join(
            f"{name};{','.join(f'U+{c:04X}' for c in codes)}\n"
            for name, codes in sorted(font["glyphMap"].items())
        ),
    }
    for name, glyph in sorted(font["glyphs"].items()):
        out[f"glyphs/{glyphFileName(name)}"] = json.dumps(glyph, indent=0) + "\n"
    return out


def write(font: dict, directory: pathlib.Path) -> pathlib.Path:
    for relative, text in files(font).items():
        path = directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return directory


def demoFont(font: dict, name: str = "VarComponents") -> dict:
    """The font in the format of Try Fontra's demo (client/try/demo-font.json),
    for the real editor in a test page."""
    return {
        "format": "fontra-hive-try/1",
        "glyphMap": font["glyphMap"],
        "glyphs": font["glyphs"],
        "axes": font["fontData"]["axes"],
        "sources": font["fontData"]["sources"],
        "unitsPerEm": 1000,
        "fontInfo": {"familyName": name},
        "customData": {},
        "kerning": {},
        "features": {"text": ""},
        "glyphInfos": {},
        "conditionalSubstitutions": {"featureTags": [], "rules": []},
    }


if __name__ == "__main__":
    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else FONT_DIR
    write(now(), target)
    print(f"written: {target}")
