"""Write HiveTest.glyphs (Glyphs 3), the synthetic font of the export tests.
Pure Python.

    python3 tests/data/glyphs/make_hivetest.py   -> tests/data/glyphs/HiveTest.glyphs

Neutral names, drawings made of rectangles; each case an export to Glyphs
must keep: two masters on wght; bracket layers (dollar, wght >= 600); a
component with automatic alignment off (Aacute); colors (index 4, index 8,
RGBA); metrics keys (I: =H; u: =|n; space: width =240); a glyph not exported
(H.draft); MMK kerning groups, a glyph-to-group exception (I -> @o), a group
without pairs on glyphs without a writing direction (copyright, registered:
group "symbols"); hand-written features (ss01 indented, a contextual calt), a
class, an automatic prefix; a background with a component (o); a layer that
is no master (Aacute, "sketch"); a guide in a glyph, an anchor without a
position.
"""
import re
from pathlib import Path

M1, M2 = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E01", "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E02"
BRK1, BRK2 = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E11", "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E12"
SKETCH = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E21"


class Raw(str):
    """Text written as it is (node tuples, positions)."""


def q(s):
    if isinstance(s, Raw):
        return str(s)
    if isinstance(s, (int, float)):
        return str(s)
    if re.fullmatch(r"[A-Za-z_.][A-Za-z0-9_.]*", s) and s not in ("YES", "NO"):
        return s
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dump(v):
    if isinstance(v, dict):
        return "{\n" + "".join(f"{q(k)} = {dump(x)};\n" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        if not v:
            return "(\n)"
        return "(\n" + ",\n".join(dump(x) for x in v) + "\n)"
    return q(v)


def rect(x0, y0, x1, y1, inner=False):
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if inner:
        pts = pts[::-1]
    return {"closed": 1, "nodes": [Raw(f"({x},{y},l)") for x, y in pts]}


def comp(ref, x=0, y=0, alignment=None):
    c = {}
    if alignment is not None:
        c["alignment"] = alignment
    if x or y:
        c["pos"] = Raw(f"({x},{y})")
    c["ref"] = ref
    return c


def layer(mid, width, shapes=(), anchors=None, **extra):
    L = {}
    if anchors:
        L["anchors"] = anchors
    L.update({k: v for k, v in extra.items() if k in ("associatedMasterId", "attr", "background", "guides")})
    L["layerId"] = mid
    if "name" in extra:
        L["name"] = extra["name"]
    if shapes:
        L["shapes"] = list(shapes)
    L["width"] = width
    return {k: L[k] for k in sorted(L)}


def glyph(name, layers, unicode=None, **extra):
    g = {k: v for k, v in extra.items()}
    g["glyphname"] = name
    g["layers"] = layers
    if unicode is not None:
        g["unicode"] = unicode
    return {k: g[k] for k in sorted(g)}


def two(fn):
    """One layer per master: fn(master id, stem, is bold)."""
    return [fn(M1, 50, False), fn(M2, 130, True)]


def H_shapes(t, w):
    return [rect(40, 0, 40 + t, 700), rect(w - 40 - t, 0, w - 40, 700), rect(40, 320, w - 40, 320 + t // 2)]


glyphs = [
    glyph(".notdef", two(lambda m, t, b: layer(m, 500, [rect(50, 0, 450, 700), rect(50 + t, t, 450 - t, 700 - t, True)]))),
    glyph("space", two(lambda m, t, b: layer(m, 240)), unicode=32, metricWidth="=240"),
    glyph("H", two(lambda m, t, b: layer(m, 600 + t, H_shapes(t, 600 + t))), unicode=72,
          color=4, kernLeft="H", kernRight="H"),
    glyph("H.draft", two(lambda m, t, b: layer(m, 600 + t, H_shapes(t, 600 + t)[:2])), export=0),
    glyph("I", two(lambda m, t, b: layer(m, 80 + t, [rect(40, 0, 40 + t, 700)])), unicode=73,
          color=4, kernLeft="H", kernRight="H", metricLeft="=H", metricRight="=H"),
    glyph("n", two(lambda m, t, b: layer(m, 520 + t, [rect(40, 0, 40 + t, 500), rect(480, 0, 480 + t, 450),
                                                      rect(40, 450, 480 + t, 500)])), unicode=110,
          color=8, kernLeft="n", kernRight="n"),
    glyph("u", two(lambda m, t, b: layer(m, 520 + t, [rect(40, 50, 40 + t, 500), rect(480, 0, 480 + t, 500),
                                                      rect(40, 0, 480 + t, 50)])), unicode=117,
          metricLeft="=|n", metricRight="=|n"),
    glyph("o", two(lambda m, t, b: layer(m, 540 + t, [rect(40, 0, 500 + t, 500), rect(40 + t, t, 500, 500 - t, True)],
                                         background={"shapes": [comp("n")]})), unicode=111,
          color=Raw("(255,200,0,255)"), kernLeft="o", kernRight="o"),
    glyph("acutecomb", two(lambda m, t, b: layer(m, 0, [rect(-60, 560, -60 + t, 680)],
                                                 anchors=[{"name": "_top", "pos": Raw("(-50,500)")}])), unicode=769),
    glyph("A", two(lambda m, t, b: layer(m, 600 + t, [rect(30, 0, 30 + t, 700), rect(570, 0, 570 + t, 700),
                                                      rect(30, 680 - t, 570 + t, 700), rect(30, 300, 570 + t, 300 + t // 2)],
                                         anchors=[{"name": "top", "pos": Raw(f"({300 + t // 2},700)")}, {"name": "bottom"}],
                                         guides=[{"pos": Raw("(0,350)")}])), unicode=65,
          kernLeft="A", kernRight="A"),
    glyph("Aacute", [
        layer(M1, 650, [comp("A"), comp("acutecomb", 360, 200, alignment=-1)]),
        layer(M2, 730, [comp("A"), comp("acutecomb", 410, 200, alignment=-1)]),
        layer(SKETCH, 650, [comp("A")], associatedMasterId=M1, name="sketch"),
    ], unicode=193, kernLeft="A", kernRight="A"),
    glyph("dollar", [
        layer(M1, 560, [rect(40, 0, 520, 700), rect(90, 50, 470, 650, True), rect(260, -80, 300, 780)]),
        layer(M2, 640, [rect(40, 0, 600, 700), rect(170, 130, 470, 570, True), rect(280, -80, 360, 780)]),
        layer(BRK1, 560, [rect(40, 0, 520, 700), rect(90, 50, 470, 650, True)],
              associatedMasterId=M1, attr={"axisRules": [{"min": 600}]}, name="[600]"),
        layer(BRK2, 640, [rect(40, 0, 600, 700), rect(170, 130, 470, 570, True)],
              associatedMasterId=M2, attr={"axisRules": [{"min": 600}]}, name="[600]"),
    ], unicode=36),
    glyph("copyright", two(lambda m, t, b: layer(m, 700, [rect(40, 0, 660, 620), rect(40 + t, t, 660 - t, 620 - t, True)])),
          unicode=169, kernLeft="symbols", kernRight="symbols"),
    glyph("registered", two(lambda m, t, b: layer(m, 700, [rect(40, 0, 660, 620), rect(40 + t, t, 660 - t, 620 - t, True)])),
          unicode=174, kernLeft="symbols", kernRight="symbols"),
]

metric_values = lambda: [{"over": 12, "pos": 750}, {"over": 12, "pos": 700}, {"over": 10, "pos": 500},  # noqa: E731
                         {"over": -12}, {"pos": -250}]
font = {
    ".appVersion": "3436",
    ".formatVersion": 3,
    "DisplayStrings": ["HIHnuo $AÁ ©®", "Hon"],
    "axes": [{"name": "Weight", "tag": "wght"}],
    "classes": [{"code": "n u", "name": "Bowls"}],
    "customParameters": [
        {"name": "glyphOrder", "value": [g["glyphname"] for g in glyphs]},
        {"name": "fsType", "value": []},
        {"name": "Use Typo Metrics", "value": 1},
    ],
    "date": Raw('"2026-12-06 22:00:00 +0000"'),
    "familyName": "Hive Test",
    "featurePrefixes": [{"automatic": 1, "code": "languagesystem DFLT dflt;\nlanguagesystem latn dflt;\n",
                         "name": "Languagesystems"}],
    "features": [
        {"code": "    sub A by Aacute;\n", "tag": "ss01"},
        {"code": "sub n' o by u;", "tag": "calt"},
    ],
    "fontMaster": [
        {"axesValues": [300], "customParameters": [{"name": "typoAscender", "value": 800},
                                                   {"name": "typoDescender", "value": -250}],
         "guides": [{"name": "middle", "pos": Raw("(0,350)")}],
         "id": M1, "metricValues": metric_values(), "name": "Light"},
        {"axesValues": [900], "customParameters": [{"name": "typoAscender", "value": 800},
                                                   {"name": "typoDescender", "value": -250}],
         "id": M2, "metricValues": metric_values(), "name": "Bold"},
    ],
    "glyphs": glyphs,
    "instances": [
        {"axesValues": [300], "instanceInterpolations": {M1: 1}, "name": "Light", "weightClass": 300},
        {"axesValues": [600], "instanceInterpolations": {M1: 0.5, M2: 0.5}, "name": "Regular"},
        {"axesValues": [900], "instanceInterpolations": {M2: 1}, "isBold": 1, "name": "Bold", "weightClass": 700},
    ],
    "kerningLTR": {
        M1: {"@MMK_L_H": {"@MMK_R_o": -10}, "@MMK_L_o": {"@MMK_R_H": -8, "@MMK_R_n": -5},
             "@MMK_L_A": {"@MMK_R_o": -12}, "I": {"@MMK_R_o": -20}},
        M2: {"@MMK_L_H": {"@MMK_R_o": -14}, "@MMK_L_o": {"@MMK_R_H": -10, "@MMK_R_n": -6},
             "@MMK_L_A": {"@MMK_R_o": -16}, "I": {"@MMK_R_o": -26}},
    },
    "metrics": [{"type": "ascender"}, {"type": "cap height"}, {"type": "x-height"}, {"type": "baseline"},
                {"type": "descender"}],
    "properties": [
        {"key": "copyrights", "values": [{"language": "dflt", "value": "Copyright 2026, test font for Fontra Hive."}]},
        {"key": "designers", "values": [{"language": "dflt", "value": "Fontra Hive tests"}]},
        {"key": "vendorID", "value": "NONE"},
    ],
    "unitsPerEm": 1000,
    "userData": {"com.example.test": "kept"},
    "versionMajor": 1,
    "versionMinor": 0,
}



def main():
    out = Path(__file__).resolve().parent / "HiveTest.glyphs"
    out.write_text(dump(font) + "\n", encoding="utf-8")
    print(out, len(glyphs), "glyphs")


if __name__ == "__main__":
    main()
