"""Write a font born in Hive: a ``.fontra`` package that never saw Glyphs,
for the tests of the export to Glyphs without template. Pure Python (the
package's JSON written by hand).

    python3 tests/data/make_hiveborn.py <folder>            -> <folder>/HiveBorn.fontra
    python3 tests/data/make_hiveborn.py <folder> --discrete -> with an Italic axis

Neutral names, drawings made of rectangles. Two axes: Weight (100 to 900,
mapped to 150 to 850) and Width (0 to 100, no mapping); four sources: Light,
Bold, Light Wide and a sparse one, Support, at the middle of Weight, that
only H has (its line metrics are Light's, as a sparse source made from a
layer of the Light UFO has them). Components as UFO makes them, without
alignment setting: Aacute (A and acute). No .notdef (fontc makes one); with
``notdef=True``, a .notdef drawn. With ``discrete=True``: a discrete axis
Italic (0, 1) and a fifth source, Light Italic. None of the keys the Glyphs
import adds.
"""

import json
import pathlib
import sys

SOURCES = {
    "light": ("Light", {"Weight": 150, "Width": 0}, 700),
    "bold": ("Bold", {"Weight": 850, "Width": 0}, 800),
    "wide": ("Light Wide", {"Weight": 150, "Width": 100}, 700),
}
SUPPORT = ("support", "Support", {"Weight": 500, "Width": 0}, 700)
ITALIC = ("italic", "Light Italic", {"Weight": 150, "Width": 0, "Italic": 1}, 700)


def file_name(name: str) -> str:
    """Fontra's file name of a glyph (fontra.backends.filenames)."""
    digits = []
    for i in range(0, len(name), 5):
        digit, bit = 0, 1
        for c in name[i : i + 5]:
            if c.isupper():
                digit |= bit
            bit <<= 1
        digits.append(digit)
    while digits and digits[-1] == 0:
        digits.pop()
    base = name if name[0] != "." else "%2E" + name[1:]
    return base + ("^" + "".join("0123456789ABCDEFGHIJKLMNOPQRSTUV"[d] for d in digits) if digits else "")


def rect(x0, y0, x1, y1):
    return {
        "points": [{"x": x0, "y": y0}, {"x": x1, "y": y0}, {"x": x1, "y": y1}, {"x": x0, "y": y1}],
        "isClosed": True,
    }


def metrics(ascender):
    return {
        "ascender": {"value": ascender, "zone": 16},
        "capHeight": {"value": ascender, "zone": 16},
        "xHeight": {"value": 500, "zone": 16},
        "baseline": {"value": 0, "zone": -16},
        "descender": {"value": -200, "zone": -16},
    }


def drawing(name, weight, wide):
    """``(contours, components, advance)`` of a glyph at a source."""
    stem = 40 + weight
    width = 500 + (200 if wide else 0)
    if name == "H":
        return [rect(50, 0, 50 + stem, 700), rect(width - 50 - stem, 0, width - 50, 700),
                rect(50, 330, width - 50, 330 + stem // 2)], [], width
    if name == "A":
        return [rect(40, 0, 40 + stem, 700), rect(width - 40 - stem, 0, width - 40, 700),
                rect(40, 300, width - 40, 300 + stem // 2)], [], width
    if name == "O":
        return [rect(40, 0, width - 40, 700)], [], width
    if name == "acute":
        return [rect(100, 750, 100 + stem, 900)], [], 300
    if name == "Aacute":
        return [], [{"name": "A"}, {"name": "acute", "transformation": {"translateX": width // 2 - 150}}], width
    if name == "space":
        return [], [], 250 + (50 if wide else 0)
    if name == ".notdef":
        return [rect(50, -200, width - 50, 700)], [], width
    raise KeyError(name)


def write(folder, *, discrete=False, notdef=False, name="HiveBorn") -> pathlib.Path:
    folder = pathlib.Path(folder)
    package = folder / f"{name}.fontra"
    (package / "glyphs").mkdir(parents=True)
    axes = [
        {"name": "Weight", "label": "Weight", "tag": "wght", "minValue": 100,
         "defaultValue": 100, "maxValue": 900, "mapping": [[100, 150], [900, 850]]},
        {"name": "Width", "label": "Width", "tag": "wdth", "minValue": 0,
         "defaultValue": 0, "maxValue": 100},
    ]
    sources = {
        sid: {"name": label, "location": dict(location), "lineMetricsHorizontalLayout": metrics(asc)}
        for sid, (label, location, asc) in SOURCES.items()
    }
    sid, label, location, asc = SUPPORT
    sources[sid] = {"name": label, "isSparse": True, "location": dict(location),
                    "lineMetricsHorizontalLayout": metrics(asc)}
    if discrete:
        axes.append({"name": "Italic", "label": "Italic", "tag": "ital", "values": [0, 1],
                     "defaultValue": 0})
        for s in sources.values():
            s["location"]["Italic"] = 0
        sid, label, location, asc = ITALIC
        sources[sid] = {"name": label, "location": dict(location),
                        "lineMetricsHorizontalLayout": metrics(asc), "italicAngle": -10}
    fontData = {
        "unitsPerEm": 1000,
        "fontInfo": {"familyName": "Hive Born", "versionMajor": 1, "versionMinor": 0,
                     "designer": "Fontra Hive tests"},
        "axes": {"axes": axes},
        "sources": sources,
    }
    (package / "font-data.json").write_text(json.dumps(fontData, indent=0) + "\n", "utf-8")

    glyphs = [("A", [0x41]), ("H", [0x48]), ("O", [0x4F]), ("acute", [0xB4]),
              ("Aacute", [0xC1]), ("space", [0x20])]
    if notdef:
        glyphs.insert(0, (".notdef", []))
    lines = ["glyph name;code points"]
    for glyphName, codes in glyphs:
        lines.append(f"{glyphName};" + ",".join(f"U+{c:04X}" for c in codes))
        glyphSources, layers = [], {}
        where = [(sid, SOURCES[sid]) for sid in SOURCES]
        if glyphName == "H":
            where.append((SUPPORT[0], (SUPPORT[1], SUPPORT[2], SUPPORT[3])))
        if discrete:
            where.append((ITALIC[0], (ITALIC[1], ITALIC[2], ITALIC[3])))
        for sid, (label, location, _) in where:
            weight = 0 if location["Weight"] < 300 else (60 if location["Weight"] < 700 else 120)
            contours, components, advance = drawing(glyphName, weight, location["Width"] > 50)
            glyph = {"xAdvance": advance}
            if contours:
                glyph["path"] = {"contours": contours}
            if components:
                glyph["components"] = components
            layerName = f"{sid}/foreground"
            glyphSources.append({"name": label, "layerName": layerName, "locationBase": sid})
            layers[layerName] = {"glyph": glyph}
        data = {"name": glyphName, "sources": glyphSources, "layers": layers}
        (package / "glyphs" / f"{file_name(glyphName)}.json").write_text(
            json.dumps(data, indent=0) + "\n", "utf-8"
        )
    (package / "glyph-info.csv").write_text("\n".join(lines) + "\n", "utf-8")
    return package


if __name__ == "__main__":
    print(write(sys.argv[1], discrete="--discrete" in sys.argv))
