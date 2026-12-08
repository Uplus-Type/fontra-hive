"""A bracket made in Hive, exported to Glyphs and read back (G3 session 1,
claude/brief-g3-creer-depuis-hive.md § 3, § 4.1 points 2 and 5).

The bracket is made by the GlyphsApp panel itself (*Add bracket layer*, in
a headless browser: glyphsapp_bench.py), on the data of a real package; what
the panel changed is put back into the package as the editor sends it, then
the export to Glyphs, then the import of what it wrote:

- HiveTest (a font with its Glyphs source): ``A`` gets a bracket from 500.
  The ``.glyphs`` has two new bracket layers in ``A``, one per master, named
  ``[500]``, ``axisRules = ({min = 500;})``, with the layer ids the panel
  gave; nothing else changes. Imported again: the same bracket (glyph,
  sources, layers, rule), its info now naming the layers of the ``.glyphs``;
  exported again: the same file, byte for byte.
- HiveBorn (a font born in Hive, two axes, no template): ``A`` gets a bracket
  where Weight ≥ 600 and Width ≤ 50: ``[600‹wg, wd‹50]``, both axes in its
  rule; read back, the same bracket.
- dollar's bracket deleted in the panel: dollar's two bracket layers leave
  the ``.glyphs``, and the rule the package.
- The name of a bracket layer as the export writes it is the panel's label.

With ``HIVE_KEEP_GLYPHS=<folder>``, the files written are copied there (for
GlyphsApp). Skipped without Playwright and Chromium, Fontra and fontra-glyphs."""

import asyncio
import concurrent.futures
import importlib.util
import os
import pathlib
import shutil
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from glyphsapp_bench import BRACKET, REPLACEMENT, browser_page, font_now, open_panel, settle  # noqa: E402
from test_glyphs_export import HIVETEST, export_to, imported, needs_glyphs  # noqa: E402

PANEL = "hive-glyphsapp-panel"
DATA = pathlib.Path(__file__).parent / "data"
LAYER_ID = "com.glyphsapp.layer.layerId"


def run(coro):
    return asyncio.run(coro)


def keep(path: pathlib.Path, name: str) -> None:
    """A copy for GlyphsApp, when asked (HIVE_KEEP_GLYPHS=<folder>)."""
    folder = os.environ.get("HIVE_KEEP_GLYPHS")
    if folder:
        pathlib.Path(folder).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, pathlib.Path(folder) / name)


def in_thread(function, *args, **kwargs):
    """``function`` in a thread of its own: Playwright's sync API keeps an
    event loop running in this one."""
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(function, *args, **kwargs).result()


def hiveborn():
    spec = importlib.util.spec_from_file_location("make_hiveborn", DATA / "make_hiveborn.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def panel_data(package) -> dict:
    """What the editor's FontController holds of the package, as JSON: all
    its glyphs."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            glyphs = {}
            for name in await backend.getGlyphMap():
                glyph = unstructure(await backend.getGlyph(name))
                for source in glyph["sources"]:
                    source.setdefault("customData", {})
                    source.setdefault("location", {})
                for layer in glyph["layers"].values():
                    layer.setdefault("customData", {})
                glyph.setdefault("customData", {})
                glyph.setdefault("axes", [])
                glyphs[name] = glyph
            substitutions = unstructure(await backend.getConditionalSubstitutions())
            return {
                "axes": unstructure(await backend.getAxes())["axes"],
                "sources": {k: unstructure(v) for k, v in (await backend.getSources()).items()},
                "customData": dict(await backend.getCustomData()),
                "rules": substitutions.get("rules", []),
                "featureTags": substitutions.get("featureTags", ["rclt"]),
                "glyphs": glyphs,
            }
        finally:
            await backend.aclose()

    return run(go())


def put_back(package, before: dict, font: dict) -> None:
    """What the panel changed, into the package, as the editor's change
    would: glyphs made, changed and deleted (the panel sends nothing else);
    then what the server writes after such a change (the rules,
    ``bracketsync.derive``, audit G3-1)."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import ConditionalSubstitutions, VariableGlyph, structure

    from fontra_hive import bracketsync

    async def go():
        backend = getFileSystemBackend(package)
        try:
            glyphMap = await backend.getGlyphMap()
            touched = set()
            for name, glyph in font["glyphs"].items():
                if before["glyphs"].get(name) != glyph:
                    await backend.putGlyph(name, structure(glyph, VariableGlyph), glyphMap.get(name, []))
                    touched.add(name)
            for name in before["glyphs"]:
                if name not in font["glyphs"]:
                    await backend.deleteGlyph(name)
                    touched.add(name)
            if font["rules"] != before["rules"] or font["featureTags"] != before["featureTags"]:
                await backend.putConditionalSubstitutions(
                    structure({"featureTags": font["featureTags"], "rules": font["rules"]}, ConditionalSubstitutions)
                )
            if font["customData"] != before["customData"]:
                await backend.putCustomData(font["customData"])
            await bracketsync.sync_backend(backend, touched)
        finally:
            await backend.aclose()

    run(go())


def read(package, names) -> tuple[dict, dict]:
    """``(glyphs, conditional substitutions)`` of a package, as JSON."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            glyphs = {n: unstructure(await backend.getGlyph(n)) for n in names}
            return glyphs, unstructure(await backend.getConditionalSubstitutions())
        finally:
            await backend.aclose()

    return run(go())


@pytest.fixture
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        assert not page.errors, page.errors
        browser.close()


def add_in_panel(page, data, parent, values):
    open_panel(page, font=data, selected=parent)
    for (axis, end), text in values.items():
        page.locator(f"{PANEL} .new-range input[data-axis='{axis}'][data-end='{end}']").fill(text)
    page.locator(f"{PANEL} button.add-bracket").click()
    settle(page)
    assert page.locator(f"{PANEL} .error").inner_text() == ""
    return font_now(page)


def normal(glyph: dict) -> dict:
    """A glyph as Fontra writes it (defaults left out), from the panel's JSON."""
    from fontra.core.classes import VariableGlyph, structure, unstructure

    return unstructure(structure(glyph, VariableGlyph))


def same_bracket(made: dict, read_back: dict) -> None:
    """The bracket read back is the one made: its sources, layers (drawing and
    Glyphs layer id), parent, range and implicit sources. Its info names the
    layers of the .glyphs now (a bracket made in Hive had none)."""
    made, read_back = normal(made), normal(read_back)
    assert read_back["name"] == made["name"]
    # In the order of the masters of each package (a skeleton's file may
    # put another master first, and its import follows the file).
    byName = lambda sources: sorted(sources, key=lambda s: s["layerName"])  # noqa: E731
    assert byName(read_back["sources"]) == byName(made["sources"]), (read_back["sources"], made["sources"])
    assert read_back["layers"] == made["layers"]
    a, b = made["customData"][BRACKET], read_back["customData"][BRACKET]
    assert (b["parent"], b["axisRules"], b.get("implicit", [])) == (a["parent"], a["axisRules"], a.get("implicit", []))
    assert a.get("layers") in (None, [])
    assert sorted(e["layerName"] for e in b["layers"]) == sorted(s["layerName"] for s in made["sources"])
    assert all(e["layerId"] == e["layerName"] for e in b["layers"])


def test_the_name_of_a_bracket_layer_is_the_panels_label():
    from fontra_hive.glyphsexport import bracket_label

    weight = [("Weight", 300, 900)]
    two = weight + [("Width", 50, 200)]
    tags = {"Weight": "wght", "Width": "wdth"}
    assert bracket_label({"Weight": (600, 900)}, weight, tags) == "[600]"
    assert bracket_label({"Weight": (300, 600)}, weight, tags) == "[wg‹600]"
    assert bracket_label({"Weight": (400, 600)}, weight, tags) == "[400‹wg‹600]"
    assert bracket_label({"Weight": (600, 900)}, two, tags) == "[600‹wg]"
    assert bracket_label({"Weight": (600, 900), "Width": (50, 75)}, two, tags) == "[600‹wg, wd‹75]"
    assert bracket_label({"Weight": (600.5, 900)}, weight, {}) == "[600.5]"
    assert bracket_label({}, weight, tags) == "[]"


def test_a_bracket_made_in_hive_goes_to_glyphs_and_comes_back(tmp_path, page):
    needs_glyphs()
    package = in_thread(imported, tmp_path / "one")
    before = in_thread(panel_data, package)
    after = add_in_panel(page, before, "A", {("Weight", "min"): "500"})
    name = "A.BRACKET.varAlt01"
    made = after["glyphs"][name]
    ids = [s["layerName"] for s in made["sources"]]
    assert len(ids) == 2 and all(made["layers"][i]["customData"][LAYER_ID] == i for i in ids)
    in_thread(put_back, package, before, after)

    out = tmp_path / "bracket.glyphs"
    report = in_thread(export_to, package, out)
    assert name not in report.added and name not in report.written, report.to_json()
    assert not [p for p in report.problems if name in p], report.problems
    differences = glyphsdiff.diff(HIVETEST, out)
    assert differences["font"] == {}, glyphsdiff.summary(differences)
    glyphs = differences["glyphs"]
    assert not (glyphs["added"] or glyphs["removed"] or glyphs["order changed"]), glyphsdiff.summary(differences)
    assert list(glyphs["changed"]) == ["A"], glyphsdiff.summary(differences)
    assert glyphs["changed"]["A"] == {"layers": {i: "added" for i in ids}}
    A = next(g for g in glyphsdiff.load(out)["glyphs"] if g["glyphname"] == "A")
    masters = [m["id"] for m in glyphsdiff.load(out)["fontMaster"]]
    bracketLayers = [L for L in A["layers"] if "axisRules" in (L.get("attr") or {})]
    assert [L["layerId"] for L in bracketLayers] == ids
    assert [L["associatedMasterId"] for L in bracketLayers] == masters
    assert all(L["name"] == "[500]" and L["attr"] == {"axisRules": [{"min": 500}]} for L in bracketLayers)
    keep(out, "HiveTest-bracket-A.glyphs")

    # Imported again (production coming back): the same bracket.
    again = in_thread(imported, tmp_path / "two", source=out, name="HiveTest.glyphs")
    glyphs, substitutions = in_thread(read, again, [name, "A"])
    same_bracket(made, glyphs[name])
    assert [e["name"] for e in glyphs[name]["customData"][BRACKET]["layers"]] == ["[500]", "[500]"]
    rule = next(r for r in substitutions["rules"] if r["substitutions"] == {"A": name})
    assert rule["name"] == "BRACKET.Weight_500_900"
    assert rule["conditionSets"][0]["conditions"] == [{"name": "Weight", "minValue": 500, "maxValue": 900}]
    assert all("^" not in layerName for layerName in glyphs["A"]["layers"])  # its bracket layers left A
    # And exported again: the same file.
    out2 = tmp_path / "again.glyphs"
    in_thread(export_to, again, out2)
    assert out2.read_bytes() == out.read_bytes()


def test_a_bracket_of_a_font_born_in_hive_on_two_axes(tmp_path, page):
    needs_glyphs()
    from fontra_hive import glyphsexport

    package = hiveborn().write(tmp_path)
    before = in_thread(panel_data, package)
    after = add_in_panel(page, before, "A", {("Weight", "min"): "600", ("Width", "max"): "50"})
    name = "A.BRACKET.varAlt01"
    made = after["glyphs"][name]
    assert made["customData"][BRACKET]["axisRules"] == [{"min": 600}, {"max": 50}]
    assert [s["locationBase"] for s in made["sources"]] == ["light", "bold", "wide"]
    in_thread(put_back, package, before, after)

    out = tmp_path / "HiveBorn.glyphs"
    report = in_thread(lambda: run(glyphsexport.export(package, None, out)))
    assert report.skeleton and name not in report.added, report.to_json()
    A = next(g for g in glyphsdiff.load(out)["glyphs"] if g["glyphname"] == "A")
    bracketLayers = [L for L in A["layers"] if "axisRules" in (L.get("attr") or {})]
    assert [L["layerId"] for L in bracketLayers] == [s["layerName"] for s in made["sources"]]
    assert {L["name"] for L in bracketLayers} == {"[600‹wg, wd‹50]"}
    assert all(L["attr"]["axisRules"] == [{"min": 600}, {"max": 50}] for L in bracketLayers)
    keep(out, "HiveBorn-bracket-A.glyphs")

    again = in_thread(imported, tmp_path / "two", source=out, name="HiveBorn.glyphs")
    glyphs, substitutions = in_thread(read, again, [name])
    same_bracket(made, glyphs[name])
    rule = next(r for r in substitutions["rules"] if r["substitutions"] == {"A": name})
    assert rule["conditionSets"][0]["conditions"] == [
        {"name": "Weight", "minValue": 600, "maxValue": 850},
        {"name": "Width", "minValue": 0, "maxValue": 50},
    ]


def test_a_bracket_deleted_in_hive_leaves_the_glyphs_file(tmp_path, page):
    needs_glyphs()
    package = in_thread(imported, tmp_path)
    before = in_thread(panel_data, package)
    open_panel(page, font=before, selected="dollar")
    page.locator(f"{PANEL} button.delete-bracket[data-glyph='{REPLACEMENT}']").click()
    settle(page)
    after = font_now(page)
    assert REPLACEMENT not in after["glyphs"]
    in_thread(put_back, package, before, after)
    assert in_thread(read, package, [])[1]["rules"] == []  # the server took its pair away
    out = tmp_path / "deleted.glyphs"
    in_thread(export_to, package, out)
    differences = glyphsdiff.diff(HIVETEST, out)
    assert list(differences["glyphs"]["changed"]) == ["dollar"], glyphsdiff.summary(differences)
    assert set(differences["glyphs"]["changed"]["dollar"]["layers"].values()) == {"removed"}
    dollar = next(g for g in glyphsdiff.load(out)["glyphs"] if g["glyphname"] == "dollar")
    assert not [L for L in dollar["layers"] if "axisRules" in (L.get("attr") or {})]
