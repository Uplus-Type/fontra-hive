"""The export to Glyphs (fontra_hive.glyphsexport): a font imported from
Glyphs, written back into the .glyphs it came from.

Made on tests/data/glyphs/HiveTest.glyphs, a synthetic font with each case
the export must keep. The tests that need Fontra and fontra-glyphs are
skipped without them; the one that compiles needs fontc as well.
"""

import asyncio
import importlib.util
import io
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

from fontra_hive import export, fontdiff, mergeunits
from fontra_hive.gitstore import GitRepoStore, Signature

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402

DATA = pathlib.Path(__file__).parent / "data" / "glyphs"
HIVETEST = DATA / "HiveTest.glyphs"
LIGHT = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E01"  # HiveTest's first master
ME = Signature("Jérémie Hornus", "jeremie@hive")


def run(coro):
    return asyncio.run(coro)


def needs_glyphs():
    pytest.importorskip("fontra")
    pytest.importorskip("fontra_glyphs")


# --- the test font -----------------------------------------------------------------


def test_the_test_font_is_what_its_script_writes(tmp_path):
    spec = importlib.util.spec_from_file_location("make_hivetest", DATA / "make_hivetest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.dump(module.font) + "\n" == HIVETEST.read_text("utf-8")
    assert glyphsdiff.is_empty(glyphsdiff.diff(HIVETEST, HIVETEST))


def make_package(destination: pathlib.Path) -> pathlib.Path:
    """HiveTest as a .glyphspackage: fontinfo.plist, one file per glyph,
    order.plist (written with the test font's own writer)."""
    spec = importlib.util.spec_from_file_location("make_hivetest", DATA / "make_hivetest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from fontTools.ufoLib.filenames import userNameToFileName

    package = destination / "HiveTest.glyphspackage"
    (package / "glyphs").mkdir(parents=True)
    info = {k: v for k, v in module.font.items() if k != "glyphs"}
    (package / "fontinfo.plist").write_text(module.dump(info) + "\n", "utf-8")
    names = []
    for glyph in module.font["glyphs"]:
        names.append(glyph["glyphname"])
        name = userNameToFileName(glyph["glyphname"], suffix=".glyph")
        (package / "glyphs" / name).write_text(module.dump(glyph) + "\n", "utf-8")
    (package / "order.plist").write_text(module.dump(names) + "\n", "utf-8")
    return package


# --- the template, without Fontra --------------------------------------------------


def test_where_the_template_lives(tmp_path):
    from fontra_hive import glyphsexport

    package = tmp_path / "font.fontra"
    package.mkdir()
    (package / "font-data.json").write_text("{}")
    assert glyphsexport.template_in(package) is None
    assert glyphsexport.keep_template(HIVETEST, package)
    assert glyphsexport.template_in(package) == package / "hive" / "glyphs" / "HiveTest.glyphs"
    assert not glyphsexport.keep_template(package / "font-data.json", package)

    store = GitRepoStore.create(tmp_path / "p.git")
    head = store.import_directory(package, message="Import HiveTest.glyphs", author=ME)
    assert store.glyphs_template(head) == "hive/glyphs/HiveTest.glyphs"
    assert store.folder_files(head, "hive/glyphs") == {
        "hive/glyphs/HiveTest.glyphs": store.file_sha(head, "hive/glyphs/HiveTest.glyphs")
    }
    # A font imported again from another format has no Glyphs source any more.
    shutil.rmtree(package / "hive")
    again = store.import_directory(package, message="Import font.ufo", author=ME)
    assert store.glyphs_template(again) is None
    assert store.folder_files(again, "hive/glyphs") == {}
    store.close()


def test_a_glyphspackage_template_is_a_folder(tmp_path):
    from fontra_hive import glyphsexport

    pytest.importorskip("fontTools")
    source = make_package(tmp_path)
    (source / ".DS_Store").write_bytes(b"mac")
    package = tmp_path / "font.fontra"
    package.mkdir()
    assert glyphsexport.keep_template(source, package)
    kept = package / "hive" / "glyphs" / "HiveTest.glyphspackage"
    assert glyphsexport.template_in(package) == kept
    assert not (kept / ".DS_Store").exists() and (kept / "order.plist").exists()
    store = GitRepoStore.create(tmp_path / "p.git")
    head = store.import_directory(package, message="Import", author=ME)
    assert store.glyphs_template(head) == "hive/glyphs/HiveTest.glyphspackage"
    store.close()


def test_the_template_too_large_is_not_kept(tmp_path, monkeypatch):
    from fontra_hive import glyphsexport

    monkeypatch.setattr(glyphsexport, "MAX_TEMPLATE_BYTES", 1000)
    package = tmp_path / "font.fontra"
    package.mkdir()
    assert not glyphsexport.keep_template(HIVETEST, package)
    assert glyphsexport.template_in(package) is None


def test_the_template_is_a_font_setting():
    unit = ("file", "hive/glyphs/HiveTest.glyphs")
    assert mergeunits.unit_area(unit) == "fontInfo"
    assert mergeunits.unit_area(("file", "hive/glyphs/X.glyphspackage/glyphs/A_.glyph")) == "fontInfo"
    assert mergeunits.unit_area(("file", "notes.txt")) == "other"
    from fontra_hive import fontrestore

    assert fontrestore.is_font_path("hive/glyphs/HiveTest.glyphs")
    assert not fontrestore.is_font_path("hive/other")


def test_the_history_tells_the_glyphs_source():
    assert fontdiff.glyphs_source_changes("a", "a") == []
    (added,) = fontdiff.glyphs_source_changes(None, "a")
    assert (added.area, added.summary, added.domain) == (
        "fontInfo",
        "Glyphs source added",
        "fontsettings",
    )
    (changed,) = fontdiff.glyphs_source_changes("a", "b")
    assert changed.summary == "Glyphs source updated"
    (removed,) = fontdiff.glyphs_source_changes("a", None)
    assert removed.summary == "Glyphs source removed"


def test_a_merge_that_changes_the_glyphs_source_needs_the_font_settings():
    old, new = {"hive/glyphs/F.glyphs": "1"}, {"hive/glyphs/F.glyphs": "2"}
    # Nothing changes: no domain.
    assert fontdiff.glyphs_source_domains(old, old, old, old) == ([], set())
    # Production's file brought into main: the font settings.
    changes, domains = fontdiff.glyphs_source_domains(old, new, old, old)
    assert domains == {"fontsettings"} and changes[0].summary == "Glyphs source updated"
    # main's file brought to a branch that never changed its own: allowed.
    assert fontdiff.glyphs_source_domains(old, new, new, old)[1] == set()
    # ... but not over a branch that changed it.
    other = {"hive/glyphs/F.glyphs": "3"}
    assert fontdiff.glyphs_source_domains(other, new, new, old)[1] == {"fontsettings"}
    # Merged file by file.
    assert fontdiff.glyphs_source_after(old, old, new) == new
    assert fontdiff.glyphs_source_after(old, new, old) == new
    assert fontdiff.glyphs_source_after(old, {}, old) == {}


def test_download_names():
    assert export.download_name("HiveTest", "glyphs") == "HiveTest.glyphs"
    assert export.download_name("HiveTest", "glyphs", package=True) == "HiveTest.glyphspackage.zip"
    assert "glyphs" not in export.supported_formats()  # never for every project
    assert export.all_formats()["glyphs"][0] == "Glyphs (.glyphs)"


def test_the_report_in_one_sentence():
    from fontra_hive.glyphsexport import ExportReport

    assert ExportReport().summary() == "Glyphs: nothing changed"
    report = ExportReport(
        written=["H", "I", "n"],
        added=["A.alt"],
        decomposed=["Aslant"],
        refused=["R.alt: Intermediate layers within smart glyphs are not yet implemented"],
        kerningWritten=True,
    )
    assert report.summary() == (
        "Glyphs: 3 glyphs written, 1 added, kerning; 1 decomposed: Aslant; 1 left out: R.alt"
    )
    assert report.to_json()["summary"] == report.summary()


# --- with fontra-glyphs ------------------------------------------------------------


def test_fontra_glyphs_is_what_the_export_expects():
    """The export replaces functions of fontra_glyphs.backend and drives its
    methods: an update of fontra-glyphs that changes them breaks this test,
    not an export."""
    needs_glyphs()
    from fontra_hive import glyphsexport

    assert glyphsexport.check_fontra_glyphs() == []


def imported(tmp_path, source=HIVETEST, name="HiveTest.glyphs"):
    """The font as the Hive import makes it, committed, then read back as the
    Download reads it (the whole tree of the commit)."""
    from fontra_hive import importer

    work = tmp_path / "work"
    work.mkdir(parents=True)
    if source.is_dir():
        upload = tmp_path / "upload.zip"
        import zipfile

        with zipfile.ZipFile(upload, "w") as zf:
            for path in sorted(source.rglob("*")):
                zf.write(path, f"{source.name}/{path.relative_to(source).as_posix()}")
        font = importer.convertToFontra(upload, "upload.zip", work)
    else:
        upload = tmp_path / "upload"
        shutil.copyfile(source, upload)
        font = importer.convertToFontra(upload, name, work)
    store = GitRepoStore.create(tmp_path / "project.git")
    head = store.import_directory(font, message=f"Import {name}", author=ME)
    package = tmp_path / "read" / "HiveTest.fontra"
    store.export(head, package)
    store.close()
    return package


def export_to(package, out, force=False):
    from fontra_hive import glyphsexport

    template = glyphsexport.template_in(package)
    return run(glyphsexport.export(package, template, out, force=force))


def text_noise(a: pathlib.Path, b: pathlib.Path) -> int:
    import difflib

    la = a.read_text("utf-8").splitlines()
    lb = b.read_text("utf-8").splitlines()
    return sum(
        1
        for line in difflib.unified_diff(la, lb, lineterm="", n=0)
        if line[:1] in "+-" and line[:3] not in ("+++", "---")
    )


def test_imported_then_exported_is_the_original(tmp_path):
    needs_glyphs()
    package = imported(tmp_path)
    assert (package / "hive" / "glyphs" / "HiveTest.glyphs").read_bytes() == HIVETEST.read_bytes()
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    assert out.read_bytes() == HIVETEST.read_bytes()
    assert report.unchanged == 14 and not (report.written or report.added or report.deleted)
    assert not (report.kerningWritten or report.featuresWritten or report.refused)
    assert report.summary() == "Glyphs: nothing changed"


def test_force_writes_everything_and_changes_nothing(tmp_path):
    """Every glyph, the kerning and the features written again: the same file,
    without a line of noise, and the kerning group without pairs kept."""
    needs_glyphs()
    package = imported(tmp_path)
    out = tmp_path / "force.glyphs"
    report = export_to(package, out, force=True)
    assert len(report.written) == 14 and report.kerningWritten and report.featuresWritten
    assert report.refused == [] and report.decomposed == []
    differences = glyphsdiff.diff(HIVETEST, out)
    assert glyphsdiff.is_empty(differences), glyphsdiff.summary(differences)
    assert text_noise(HIVETEST, out) == 0
    assert out.read_bytes() == HIVETEST.read_bytes()
    # The group "symbols" has no pair: fontra-glyphs drops it, the export puts it back.
    assert sorted(report.groupsRestored) == ["left:symbols", "right:symbols"]
    glyphs = {g["glyphname"]: g for g in glyphsdiff.load(out)["glyphs"]}
    for name in ("copyright", "registered"):
        assert glyphs[name]["kernLeft"] == glyphs[name]["kernRight"] == "symbols"


def change_like_session_0(package: pathlib.Path) -> dict:
    """The changes of session 0's second test, on HiveTest: a glyph deleted,
    one added, a contour moved, a kerning value, a feature rule."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import (
        Component,
        GlyphSource,
        Layer,
        OpenTypeFeatures,
        StaticGlyph,
        VariableGlyph,
    )

    async def change():
        backend = getFileSystemBackend(package)
        try:
            await backend.deleteGlyph("space")
            A = await backend.getGlyph("A")
            sources = [
                GlyphSource(
                    name=s.name,
                    layerName=s.layerName,
                    location=dict(s.location),
                    locationBase=s.locationBase,
                )
                for s in A.sources
            ]
            layers = {
                s.layerName: Layer(
                    glyph=StaticGlyph(
                        xAdvance=A.layers[s.layerName].glyph.xAdvance,
                        components=[Component(name="A")],
                    )
                )
                for s in A.sources
            }
            await backend.putGlyph(
                "A.hive", VariableGlyph(name="A.hive", sources=sources, layers=layers), [0xE000]
            )
            H = await backend.getGlyph("H")
            layerName = H.sources[0].layerName
            path = H.layers[layerName].glyph.path
            for i in range(path.contourInfo[0].endPoint + 1):
                path.coordinates[2 * i] += 10
            glyphMap = await backend.getGlyphMap()
            await backend.putGlyph("H", H, glyphMap["H"])
            kerning = await backend.getKerning()
            kern = kerning["kern"]
            light = kern.sourceIdentifiers.index(LIGHT)
            values = list(kern.values["@H"]["@o"])
            old = values[light]
            values[light] = old + 12
            kern.values["@H"]["@o"] = values
            await backend.putKerning(kerning)
            features = (await backend.getFeatures()).text
            assert "feature ss01 {\n" in features
            features = features.replace("feature ss01 {\n", "feature ss01 {\nsub A.hive by A;\n", 1)
            await backend.putFeatures(OpenTypeFeatures(text=features))
            return {"layer": H.layers[layerName].customData.get("com.glyphsapp.layer.layerId", layerName), "old": old}
        finally:
            await backend.aclose()

    return run(change())


def test_a_font_changed_in_hive_exports_exactly_its_changes(tmp_path):
    needs_glyphs()
    package = imported(tmp_path)
    done = change_like_session_0(package)
    out = tmp_path / "changed.glyphs"
    report = export_to(package, out)
    assert report.deleted == ["space"] and report.added == ["A.hive"]
    assert report.written == ["H"] and report.kerningWritten and report.featuresWritten
    differences = glyphsdiff.diff(HIVETEST, out)
    glyphs = differences["glyphs"]
    assert glyphs["removed"] == ["space"] and glyphs["added"] == ["A.hive"]
    assert glyphs["after"] == {"A.hive": "A"}
    assert not glyphs["order changed"]
    assert glyphs["changed"] == {"H": {"layers": {done["layer"]: ["shapes"]}}}
    font = differences["font"]
    assert sorted(font) == ["customParameters", "features", "kerningLTR"], font
    assert font["kerningLTR"] == [[LIGHT, "@MMK_L_H", "@MMK_R_o", done["old"], done["old"] + 12]]
    assert font["features"] == {"added": [], "removed": [], "changed": ["ss01"]}
    assert font["customParameters"] == {"added": [], "removed": [], "changed": ["glyphOrder"]}
    data = glyphsdiff.load(out)
    order = next(p for p in data["customParameters"] if p["name"] == "glyphOrder")["value"]
    assert "space" not in order and order[order.index("A") + 1] == "A.hive"
    added = next(g for g in data["glyphs"] if g["glyphname"] == "A.hive")
    assert added["unicode"] == "E000" or added["unicode"] == 57344


def slanted(package: pathlib.Path, skew: float, scale: float = 1.0, name: str = "Aslant"):
    """A new glyph of a component A, slanted (``skew`` degrees)."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import Component, GlyphSource, Layer, StaticGlyph, VariableGlyph
    from fontTools.misc.transform import DecomposedTransform

    async def add():
        backend = getFileSystemBackend(package)
        try:
            A = await backend.getGlyph("A")
            transformation = DecomposedTransform(translateX=20, skewX=skew, scaleX=scale, scaleY=scale)
            sources = [
                GlyphSource(name=s.name, layerName=s.layerName, location=dict(s.location), locationBase=s.locationBase)
                for s in A.sources
            ]
            layers = {
                s.layerName: Layer(
                    glyph=StaticGlyph(
                        xAdvance=A.layers[s.layerName].glyph.xAdvance,
                        components=[Component(name="A", transformation=transformation)],
                    )
                )
                for s in A.sources
            }
            await backend.putGlyph(name, VariableGlyph(name=name, sources=sources, layers=layers), [])
        finally:
            await backend.aclose()

    run(add())


def test_a_slanted_component_is_written_with_its_slant(tmp_path):
    needs_glyphs()
    from fontra_glyphs.backend import GlyphsBackend

    package = imported(tmp_path)
    slanted(package, 12)
    out = tmp_path / "slanted.glyphs"
    report = export_to(package, out)
    assert report.added == ["Aslant"] and report.refused == [] and report.decomposed == []
    glyph = next(g for g in glyphsdiff.load(out)["glyphs"] if g["glyphname"] == "Aslant")
    for layer in glyph["layers"]:
        (shape,) = layer["shapes"]
        assert shape["ref"] == "A"
        assert [round(v, 6) for v in shape["slant"]] == [12, 0]
        assert [round(v, 6) for v in shape["pos"]] == [20, 0]

    async def readBack():
        backend = GlyphsBackend.fromPath(out)
        try:
            return await backend.getGlyph("Aslant")
        finally:
            await backend.aclose()

    back = run(readBack())
    for layer in back.layers.values():
        (component,) = layer.glyph.components
        assert abs(component.transformation.skewX - 12) < 1e-6


def test_a_matrix_glyphs_cannot_say_is_decomposed(tmp_path):
    needs_glyphs()
    package = imported(tmp_path)
    slanted(package, 12, scale=0, name="Aflat")  # slanted and collapsed: no Glyphs form
    out = tmp_path / "flat.glyphs"
    report = export_to(package, out)
    assert report.added == ["Aflat"] and report.decomposed == ["Aflat"]
    assert "1 decomposed: Aflat" in report.summary()
    glyph = next(g for g in glyphsdiff.load(out)["glyphs"] if g["glyphname"] == "Aflat")
    for layer in glyph["layers"]:
        assert not any("ref" in shape for shape in layer.get("shapes", []))


def test_a_glyphspackage_comes_back_as_a_glyphspackage(tmp_path):
    needs_glyphs()
    source = make_package(tmp_path / "src")
    package = imported(tmp_path, source)
    template = package / "hive" / "glyphs" / "HiveTest.glyphspackage"
    assert template.is_dir()
    out = tmp_path / "out.glyphspackage"
    report = export_to(package, out)
    assert report.package and report.unchanged == 14

    def files(folder):
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    assert files(out) == files(source)
    # Changed: only the files that change.
    change_like_session_0(package)
    changed = tmp_path / "changed.glyphspackage"
    export_to(package, changed)
    before, after = files(source), files(changed)
    differ = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    assert "fontinfo.plist" in differ and "order.plist" in differ
    glyphFiles = {p for p in differ if p.startswith("glyphs/")}
    assert len(glyphFiles) == 3  # H changed, space deleted, A.hive added
    assert glyphsdiff.diff(glyphsdiff.load(source), glyphsdiff.load(changed))["glyphs"]["added"] == ["A.hive"]


def test_the_download_builds_a_glyphs_file(tmp_path):
    """export.build, as the runner calls it: the file, and what it did for
    the Download panel."""
    needs_glyphs()
    package = imported(tmp_path)
    events = []
    result = run(export.build(package, tmp_path / "work", "HiveTest", "glyphs", events.append))
    assert result.name == "HiveTest.glyphs"
    assert result.read_bytes() == HIVETEST.read_bytes()
    assert events[0] == {"stage": "build", "engine": "glyphs"}
    assert events[-1]["stage"] == "built" and events[-1]["summary"] == "Glyphs: nothing changed"

    source = make_package(tmp_path / "src")
    (tmp_path / "p2").mkdir()
    package = imported(tmp_path / "p2", source)
    result = run(export.build(package, tmp_path / "work2", "HiveTest", "glyphs"))
    assert result.name == "HiveTest.glyphspackage.zip"
    import zipfile

    with zipfile.ZipFile(result) as zf:
        assert "HiveTest.glyphspackage/fontinfo.plist" in zf.namelist()


def test_no_glyphs_format_without_a_template(tmp_path, fixture_fontra):
    """A project without its Glyphs source offers no Glyphs download, in the
    Download panel nor in File › Export as."""
    needs_glyphs()
    from fontra_hive.projectmanager import DevHiveProjectManager, HiveExportManager

    store = GitRepoStore.create(tmp_path / "plain.git")
    store.import_directory(fixture_fontra, message="Import", author=ME)
    store.close()
    found = DevHiveProjectManager._glyphsVersions(tmp_path / "plain.git")
    assert found["branches"] == [] and found["snapshots"] == []

    package = imported(tmp_path / "g")
    store = GitRepoStore.open(tmp_path / "g" / "project.git")
    try:
        snapshot = store.create_snapshot("Proofs", author=ME)
    finally:
        store.close()
    found = DevHiveProjectManager._glyphsVersions(tmp_path / "g" / "project.git")
    # The snapshot by its name (a slug), as the snapshots route lists it.
    assert found["branches"] == ["main"] and found["snapshots"] == [snapshot.name] == ["proofs"]

    class Backend:
        def __init__(self, path):
            self.store = GitRepoStore.open(path)
            self.head = self.store.head("main")

    plain, glyphs = Backend(tmp_path / "plain.git"), Backend(tmp_path / "g" / "project.git")
    try:
        assert "glyphs" not in HiveExportManager(plain).getSupportedExportFormats()
        assert "glyphs" not in HiveExportManager().getSupportedExportFormats()
        assert HiveExportManager(glyphs).getSupportedExportFormats()[-1] == "glyphs"
    finally:
        plain.store.close()
        glyphs.store.close()
    assert package.is_dir()


# --- the binaries ---------------------------------------------------------------------


def find_fontc():
    found = export.can_run_fontc()
    if found is not None:
        return found
    cargo = pathlib.Path.home() / ".cargo" / "bin" / "fontc"
    return cargo if cargo.is_file() and os.access(cargo, os.X_OK) else None


def compile_with_fontc(fontc, source: pathlib.Path, destination: pathlib.Path):
    build = destination.parent / (destination.stem + "-build")
    build.mkdir(parents=True)
    result = subprocess.run(
        [str(fontc), str(source), "--build-dir", str(build), "--output-file", str(destination)],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0 and destination.is_file(), result.stdout[-2000:] + result.stderr[-2000:]


def tables(path: pathlib.Path) -> dict:
    from fontTools.ttLib import TTFont

    font = TTFont(str(path))
    found = {}
    for tag in sorted(set(font.keys()) - {"GlyphOrder"}):
        text = io.StringIO()
        font.saveXML(text, tables=[tag])
        found[tag] = [
            line
            for line in text.getvalue().splitlines()
            if not any(k in line for k in ("modified", "checkSumAdjustment", "ttLibVersion"))
        ]
    found["GlyphOrder"] = font.getGlyphOrder()
    return found


def test_the_exported_file_compiles_to_the_same_binary(tmp_path):
    """fontc compiles the original and the export (every glyph, the kerning
    and the features written again): the same tables, one by one."""
    needs_glyphs()
    fontc = find_fontc()
    if fontc is None:
        pytest.skip("fontc is not installed")
    package = imported(tmp_path)
    out = tmp_path / "force.glyphs"
    export_to(package, out, force=True)
    compile_with_fontc(fontc, HIVETEST, tmp_path / "original.ttf")
    compile_with_fontc(fontc, out, tmp_path / "exported.ttf")
    original, exported = tables(tmp_path / "original.ttf"), tables(tmp_path / "exported.ttf")
    assert sorted(original) == sorted(exported)
    different = [tag for tag in original if original[tag] != exported[tag]]
    assert different == []
    assert "H.draft" not in original["GlyphOrder"]  # not exported, in both
    assert "dollar.BRACKET.varAlt01" in original["GlyphOrder"]  # the bracket layers
