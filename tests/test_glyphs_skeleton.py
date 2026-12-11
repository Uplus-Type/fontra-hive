"""The export to Glyphs of a font without template (born in Hive): a
skeleton built from its settings (fontra_hive.glyphssettings.build_skeleton),
then the glyphs as for any export; a font with a discrete axis as one file
per value, zipped. And the Glyphs download offered for every version.

Fonts: HiveTest imported, its template taken away (a font born in Hive with
the keys of the import); HiveBorn, written by tests/data/make_hiveborn.py
(no key at all, components as UFO makes them, a sparse source; with a
discrete axis for the zip). Skipped without Fontra and fontra-glyphs; the
binaries without fontc. The tables fontc builds differently are printed
(``-s``) for the journal.
"""

import asyncio
import importlib.util
import pathlib
import shutil
import sys
import zipfile

import pytest

from fontra_hive import export
from fontra_hive import glyphssettings as gs
from fontra_hive.gitstore import GitRepoStore

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from test_glyphs_export import (  # noqa: E402
    HIVETEST,
    ME,
    compile_with_fontc,
    find_fontc,
    imported,
    needs_glyphs,
    tables,
)

DATA = pathlib.Path(__file__).parent / "data"


def run(coro):
    return asyncio.run(coro)


def hiveborn():
    spec = importlib.util.spec_from_file_location("make_hiveborn", DATA / "make_hiveborn.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def skeleton_export(package, out):
    from fontra_hive import glyphsexport

    return run(glyphsexport.export(package, None, out))


def without_template(tmp_path):
    package = imported(tmp_path)
    shutil.rmtree(package / "hive")
    return package


def give_glyph_order(package, order) -> None:
    """public.glyphOrder in the font's customData."""
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            custom = dict(await backend.getCustomData())
            custom["public.glyphOrder"] = list(order)
            await backend.putCustomData(custom)
        finally:
            await backend.aclose()

    run(go())


def components(data) -> list:
    return [
        shape
        for glyph in data["glyphs"]
        for layer in glyph["layers"]
        for owner in (layer, layer.get("background") or {})
        for shape in owner.get("shapes") or []
        if "ref" in shape
    ]


# --- HiveTest, its template taken away ----------------------------------------------------


def test_hivetest_without_its_template(tmp_path):
    needs_glyphs()
    package = without_template(tmp_path)
    out = tmp_path / "HiveTest.glyphs"
    report = skeleton_export(package, out)
    assert report.skeleton and len(report.added) == 14 and report.refused == []
    assert report.summary().startswith("Glyphs: new file, 14 glyphs")
    data, original = glyphsdiff.load(out), glyphsdiff.load(HIVETEST)
    assert data[".appVersion"] == gs.APP_VERSION and data[".formatVersion"] == 3
    # The settings the import kept: masters, instances, custom parameters.
    assert [m["id"] for m in data["fontMaster"]] == [m["id"] for m in original["fontMaster"]]
    assert [i["name"] for i in data["instances"]] == ["Light", "Regular", "Bold"]
    names = [p["name"] for p in data["customParameters"]]
    assert "fsType" in names and "Use Typo Metrics" in names
    # HiveTest has no Axis Mappings: glyphsLib makes the axis' mapping from
    # its instances' weight classes, Fontra keeps it, the skeleton writes it.
    mappings = next(p for p in data["customParameters"] if p["name"] == "Axis Mappings")
    assert mappings["value"] == {"wght": {"300": 300, "400": 600, "700": 900}}
    for master in data["fontMaster"]:
        names = {p["name"] for p in master["customParameters"]}
        assert names == {"Axis Location", "typoAscender", "typoDescender"}
    # The bracket layers are bracket layers again; H.draft is not exported.
    glyphs = {g["glyphname"]: g for g in data["glyphs"]}
    assert "dollar.BRACKET.varAlt01" not in glyphs
    brackets = [L for L in glyphs["dollar"]["layers"] if "associatedMasterId" in L]
    assert len(brackets) == 2
    assert all(L["attr"] == {"axisRules": [{"min": 600}]} for L in brackets)
    assert glyphs["H.draft"].get("export") == 0
    assert all(shape.get("alignment") is not None for shape in components(data))


def test_hivetest_without_its_template_compiles_to_the_same_drawing(tmp_path):
    """glyf, gvar, hmtx, cmap, GSUB, GPOS: the same as the binary of
    HiveTest.glyphs. The template's glyphOrder parameter is not a setting,
    and fontc numbers the kerning classes by glyph order. So the package is
    given the original's order as public.glyphOrder (a font born in Hive
    from a UFO in that order), which a skeleton follows. The other tables
    that differ are printed, for the journal (one line each there)."""
    needs_glyphs()
    fontc = find_fontc()
    if fontc is None:
        pytest.skip("fontc is not installed")
    package = without_template(tmp_path)
    order = next(
        p["value"] for p in glyphsdiff.load(HIVETEST)["customParameters"] if p["name"] == "glyphOrder"
    )
    give_glyph_order(package, order)
    out = tmp_path / "HiveTest.glyphs"
    skeleton_export(package, out)
    compile_with_fontc(fontc, HIVETEST, tmp_path / "original.ttf")
    compile_with_fontc(fontc, out, tmp_path / "skeleton.ttf")
    original, skeleton = tables(tmp_path / "original.ttf"), tables(tmp_path / "skeleton.ttf")
    for tag in ("GlyphOrder", "glyf", "gvar", "hmtx", "cmap", "GSUB", "GPOS"):
        assert original.get(tag) == skeleton.get(tag), tag
    others = sorted(t for t in set(original) | set(skeleton) if original.get(t) != skeleton.get(t))
    print(f"\n[HiveTest without template] other tables built differently: {others}")
    from test_glyphs_settings import changed_lines

    for tag in others:
        print(f"  {tag}: {changed_lines(original.get(tag) or [], skeleton.get(tag) or [])}")


# --- a font born in Hive -------------------------------------------------------------------


def test_a_font_born_in_hive(tmp_path):
    needs_glyphs()
    from fontra_glyphs.backend import GlyphsBackend

    package = hiveborn().write(tmp_path)
    out = tmp_path / "HiveBorn.glyphs"
    report = skeleton_export(package, out)
    assert report.skeleton and report.refused == [] and len(report.added) == 6
    data = glyphsdiff.load(out)
    assert data[".appVersion"] == gs.APP_VERSION
    assert data["familyName"] == "Hive Born"
    assert {"key": "designers", "values": [{"language": "dflt", "value": "Fontra Hive tests"}]} in data["properties"]
    # Hive's order (Fontra's Sources panel), g3-s4.
    assert [m["name"] for m in data["fontMaster"]] == ["Light", "Light Wide", "Bold"]
    assert [a["tag"] for a in data["axes"]] == ["wght", "wdth"]
    # Axis Mappings for both axes (one has a mapping), Axis Location on each master.
    mappings = next(p for p in data["customParameters"] if p["name"] == "Axis Mappings")
    assert mappings["value"] == {"wght": {"100": 150, "900": 850}, "wdth": {"0": 0, "100": 100}}
    for master in data["fontMaster"]:
        assert any(p["name"] == "Axis Location" for p in master["customParameters"])
    # One instance per master.
    assert [i["name"] for i in data["instances"]] == ["Light", "Light Wide", "Bold"]
    # The sparse source: a brace layer of H.
    H = next(g for g in data["glyphs"] if g["glyphname"] == "H")
    assert any("coordinates" in (L.get("attr") or {}) for L in H["layers"])
    # Every component frozen where Fontra puts it.
    shapes = components(data)
    assert shapes and all(s["alignment"] == -1 for s in shapes)
    assert report.componentsFrozen == len(shapes)

    async def readBack():
        backend = GlyphsBackend.fromPath(out)
        try:
            glyphMap = await backend.getGlyphMap()
            return glyphMap, await backend.getGlyph("Aacute"), await backend.getAxes()
        finally:
            await backend.aclose()

    glyphMap, aacute, axes = run(readBack())
    assert sorted(glyphMap) == ["A", "Aacute", "H", "O", "acute", "space"]
    assert [c.name for c in next(iter(aacute.layers.values())).glyph.components] == ["A", "acute"]
    assert [a.name for a in axes.axes] == ["Weight", "Width"]


def test_a_font_born_in_hive_compiles(tmp_path):
    needs_glyphs()
    fontc = find_fontc()
    if fontc is None:
        pytest.skip("fontc is not installed")
    package = hiveborn().write(tmp_path)
    out = tmp_path / "HiveBorn.glyphs"
    skeleton_export(package, out)
    compile_with_fontc(fontc, out, tmp_path / "HiveBorn.ttf")
    compile_with_fontc(fontc, package, tmp_path / "package.ttf")
    a, b = gvar_by_glyph(tmp_path / "package.ttf"), gvar_by_glyph(tmp_path / "HiveBorn.ttf")
    print(f"\n[HiveBorn] gvar differs for {sorted(n for n in set(a) | set(b) if a.get(n) != b.get(n))}")


# --- a discrete axis: one file per value ------------------------------------------------------


def test_a_discrete_axis_gives_one_file_per_value(tmp_path):
    needs_glyphs()
    package = hiveborn().write(tmp_path, discrete=True)
    events = []
    result = run(export.build(package, tmp_path / "work", "HiveBorn", "glyphs", events.append))
    assert result.name == "HiveBorn-glyphs.zip"
    assert events[-1]["summary"].startswith("Glyphs: 2 files, one per value of Italic")
    folder = tmp_path / "unzipped"
    with zipfile.ZipFile(result) as archive:
        assert sorted(archive.namelist()) == ["HiveBorn-Italic-0.glyphs", "HiveBorn-Italic-1.glyphs"]
        archive.extractall(folder)
    upright = glyphsdiff.load(folder / "HiveBorn-Italic-0.glyphs")
    italic = glyphsdiff.load(folder / "HiveBorn-Italic-1.glyphs")
    # Fontra writes the sources in the order of their ids; the skeleton
    # writes them in Hive's (g3-s4): Light, the default, first, without
    # Variable Font Origin.
    assert [m["name"] for m in upright["fontMaster"]] == ["Light", "Light Wide", "Bold"]
    assert "Variable Font Origin" not in [p["name"] for p in upright.get("customParameters") or []]
    assert [m["name"] for m in italic["fontMaster"]] == ["Light Italic"]
    # All that they have in common, in each: glyphs, settings.
    for data in (upright, italic):
        # Glyphs' standard order (test_glyphs_order.py).
        assert [g["glyphname"] for g in data["glyphs"]] == ["A", "H", "O", "Aacute", "space", "acute"]
        assert data["familyName"] == "Hive Born"
        assert [a["tag"] for a in data["axes"]] == ["wght", "wdth"]
    assert export.combination_stem("HiveBorn", {"Italic": 1.0}) == "HiveBorn-Italic-1"


def gvar_by_glyph(path) -> dict:
    """``{glyph: [(peaks, deltas)]}``, the variations of each glyph."""
    from fontTools.ttLib import TTFont

    font = TTFont(str(path))
    out = {}
    for name, variations in font["gvar"].variations.items():
        out[name] = sorted(
            (sorted(v.axes.items()), [tuple(c) if c else None for c in v.coordinates])
            for v in variations
        )
    return out


def test_the_gvar_difference_of_trial_5_is_the_notdef_fontc_makes(tmp_path):
    """Trial 5 (session 0: MutatorSans, a discrete axis) left one difference
    of gvar unexplained: .notdef had one set of deltas fewer built from the
    .glyphs than from the .fontra.

    MutatorSans has no .notdef: fontc makes one, from the vertical metrics
    of each source. From the .fontra, every font source counts, the sparse
    ones too; MutatorSans' are layers of the Light UFO, with Light's
    metrics, at the middle of Weight, where the masters' metrics would
    interpolate to others: that .notdef varies there, one set of deltas.
    From the .glyphs, a sparse source is a brace layer of the glyphs that
    have it, not a master: the .notdef fontc makes varies between the
    masters only. One set fewer, and no other glyph differs.

    The discrete axis has nothing to do with it: the same with and without
    it (here: the upright file of the zip, and the font without the axis);
    and with a .notdef drawn, no difference at all."""
    needs_glyphs()
    fontc = find_fontc()
    if fontc is None:
        pytest.skip("fontc is not installed")
    maker = hiveborn()

    def builds(name, **options):
        folder = tmp_path / name
        package = maker.write(folder, **options)
        if options.get("discrete"):
            package = run(export.instantiated(package, {"Italic": 0}, folder / "upright" / "HiveBorn.fontra"))
        out = folder / "HiveBorn.glyphs"
        skeleton_export(package, out)
        compile_with_fontc(fontc, package, folder / "fontra.ttf")
        compile_with_fontc(fontc, out, folder / "glyphs.ttf")
        return gvar_by_glyph(folder / "fontra.ttf"), gvar_by_glyph(folder / "glyphs.ttf")

    for name, options in (("discrete", {"discrete": True}), ("plain", {})):
        fromFontra, fromGlyphs = builds(name, **options)
        different = sorted(n for n in set(fromFontra) | set(fromGlyphs) if fromFontra.get(n) != fromGlyphs.get(n))
        print(f"\n[{name}] gvar: {different}; .notdef: {len(fromFontra.get('.notdef', []))} sets "
              f"from the .fontra, {len(fromGlyphs.get('.notdef', []))} from the .glyphs")
        assert different == [".notdef"], name
        assert len(fromFontra[".notdef"]) == len(fromGlyphs.get(".notdef", [])) + 1, name
    fromFontra, fromGlyphs = builds("drawn", notdef=True)
    assert fromFontra == fromGlyphs


# --- the Download offers Glyphs for every version ---------------------------------------------


def test_every_version_offers_the_glyphs_download(tmp_path, fixture_fontra):
    """A project without its Glyphs source (born in Hive) has the Glyphs
    download too, in the Download panel (template false) and in File ›
    Export as."""
    needs_glyphs()
    from fontra_hive.projectmanager import DevHiveProjectManager, HiveExportManager

    store = GitRepoStore.create(tmp_path / "plain.git")
    store.import_directory(fixture_fontra, message="Import", author=ME)
    snapshot = store.create_snapshot("Proofs", author=ME)
    store.close()
    found = DevHiveProjectManager._glyphsVersions(tmp_path / "plain.git")
    assert found["available"] is True and found["label"] == "Glyphs (.glyphs)"
    assert found["branches"] == [{"name": "main", "template": False}]
    assert found["snapshots"] == [{"name": snapshot.name, "template": False}]

    imported(tmp_path / "g")
    found = DevHiveProjectManager._glyphsVersions(tmp_path / "g" / "project.git")
    assert found["branches"] == [{"name": "main", "template": True}]

    class Backend:
        def __init__(self, path):
            self.store = GitRepoStore.open(path)
            self.head = self.store.head("main")

    plain = Backend(tmp_path / "plain.git")
    try:
        assert HiveExportManager(plain).getSupportedExportFormats()[-1] == "glyphs"
        assert "glyphs" not in HiveExportManager().getSupportedExportFormats()  # Try: no project
    finally:
        plain.store.close()


def test_the_download_of_a_font_born_in_hive(tmp_path, fixture_fontra):
    """export.build, as the runner calls it, on a package without template."""
    needs_glyphs()
    events = []
    result = run(export.build(fixture_fontra, tmp_path / "work", "Mutator", "glyphs", events.append))
    assert result.name == "Mutator.glyphs"
    assert events[-1]["stage"] == "built" and events[-1]["summary"].startswith("Glyphs: new file")
    data = glyphsdiff.load(result)
    assert data[".appVersion"] == gs.APP_VERSION and data["glyphs"]
