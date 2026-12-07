"""The order of the glyphs in the ``.glyphs`` of a font without template
(born in Hive): Fontra has no glyph order, and Glyphs keeps the file's. With
``public.glyphOrder`` in the font's customData (a UFO's, kept by the
import), that order, the other glyphs after, and the glyphOrder parameter,
as glyphsLib writes it; else Glyphs' standard order (category, subcategory,
script, Unicode, from glyphsLib's data), no parameter. A font with template
keeps the template's order (test_glyphs_export.py: HiveTest exported is the
original, byte for byte). Skipped without glyphsLib; the exports without
Fontra and fontra-glyphs."""

import asyncio
import importlib.util
import json
import pathlib
import random
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

DATA = pathlib.Path(__file__).parent / "data"
STANDARD = ["A", "H", "O", "Aacute", "space", "acute"]  # HiveBorn's glyphs


def run(coro):
    return asyncio.run(coro)


def hiveborn():
    spec = importlib.util.spec_from_file_location("make_hiveborn", DATA / "make_hiveborn.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_glyphs_standard_order():
    pytest.importorskip("glyphsLib")
    from fontra_hive.glyphsexport import glyphs_order

    glyphMap = {
        "period": [0x2E], "acute": [0xB4], "a.alt": [], "one": [0x31], "space": [0x20],
        "dollar": [0x24], "a": [0x61], "Aacute": [0xC1], "A": [0x41], "acutecomb": [0x301],
        "H.draft": [], "H": [0x48], "alpha": [0x3B1],
    }
    order, parameter = glyphs_order(glyphMap, {})
    assert parameter is None
    # Letters: upper case, then lower case (Latin, then Greek); numbers;
    # separators; punctuation; symbols; marks (nonspacing first); a
    # variant after its base.
    assert order == [
        "A", "H", "H.draft", "Aacute", "a", "a.alt", "alpha", "one", "space", "period", "dollar",
        "acutecomb", "acute",
    ]


def test_public_glyph_order_first_the_others_after():
    pytest.importorskip("glyphsLib")
    from fontra_hive.glyphsexport import glyphs_order

    glyphMap = {"A": [0x41], "B": [0x42], "C": [0x43], "space": [0x20]}
    custom = {"public.glyphOrder": ["space", "C", "gone", "A", "C"]}
    assert glyphs_order(glyphMap, custom) == (["space", "C", "A", "B"], ["space", "C", "gone", "A", "C"])


def shuffled(package, seed=7):
    """The package's glyphs in a mixed order (glyph-info.csv)."""
    info = package / "glyph-info.csv"
    header, *lines = info.read_text("utf-8").splitlines()
    random.Random(seed).shuffle(lines)
    if [line.split(";", 1)[0] for line in lines] == STANDARD:
        lines.reverse()
    info.write_text("\n".join([header, *lines]) + "\n", "utf-8")
    return [line.split(";", 1)[0] for line in lines]


def export(package, out):
    from fontra_hive import glyphsexport

    return run(glyphsexport.export(package, None, out))


def test_a_font_born_in_hive_comes_out_in_glyphs_order(tmp_path):
    pytest.importorskip("fontra")
    pytest.importorskip("fontra_glyphs")
    import glyphsdiff

    package = hiveborn().write(tmp_path)
    mixed = shuffled(package)
    assert mixed != STANDARD
    out = tmp_path / "HiveBorn.glyphs"
    export(package, out)
    data = glyphsdiff.load(out)
    assert [g["glyphname"] for g in data["glyphs"]] == STANDARD
    assert "glyphOrder" not in [p["name"] for p in data.get("customParameters") or []]


def test_with_public_glyph_order_it_comes_out_in_that_order(tmp_path):
    pytest.importorskip("fontra")
    pytest.importorskip("fontra_glyphs")
    import glyphsdiff

    package = hiveborn().write(tmp_path)
    shuffled(package)
    wanted = ["space", "O", "H", "acute", "A", "Aacute"]
    fontData = json.loads((package / "font-data.json").read_text("utf-8"))
    fontData["customData"] = {"public.glyphOrder": wanted}
    (package / "font-data.json").write_text(json.dumps(fontData, indent=0) + "\n", "utf-8")
    out = tmp_path / "HiveBorn.glyphs"
    export(package, out)
    data = glyphsdiff.load(out)
    assert [g["glyphname"] for g in data["glyphs"]] == wanted
    parameter = next(p for p in data["customParameters"] if p["name"] == "glyphOrder")
    assert parameter["value"] == wanted
    assert data["customParameters"][0]["name"] == "glyphOrder"


def test_one_file_per_discrete_value_in_the_same_order(tmp_path):
    pytest.importorskip("fontra")
    pytest.importorskip("fontra_glyphs")
    import zipfile

    import glyphsdiff
    from fontra_hive import export as exporting

    package = hiveborn().write(tmp_path, discrete=True)
    shuffled(package)
    result = run(exporting.build(package, tmp_path / "work", "HiveBorn", "glyphs"))
    with zipfile.ZipFile(result) as archive:
        archive.extractall(tmp_path / "unzipped")
    for name in ("HiveBorn-Italic-0.glyphs", "HiveBorn-Italic-1.glyphs"):
        data = glyphsdiff.load(tmp_path / "unzipped" / name)
        assert [g["glyphname"] for g in data["glyphs"]] == STANDARD
