"""What the GlyphsApp panel produces, exported (G2 session 4, § 4.6 and
§ 4.7 of the brief): HiveTest imported, its data given to the panel in a
headless browser (glyphsapp_bench.py), the gestures made there, what the
panel wrote put back into the package as the editor would send it, then
the export to Glyphs compared with the original by glyphsdiff.

- ``A`` not exported, ``n`` in Orange on all its sources (*Other Glyphs
  color…*), the range of dollar's bracket from 700: exactly ``export = 0``
  on ``A``, the ``color`` of ``n``, the ``attr`` of dollar's two bracket
  layers;
- an instance renamed and one added: only ``instances`` changes; a
  parameter that cannot be read is not written.

Skipped without Playwright and Chromium, Fontra and fontra-glyphs."""

import asyncio
import concurrent.futures
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from glyphsapp_bench import (  # noqa: E402
    REPLACEMENT,
    browser_page,
    font_now,
    open_panel,
    select,
    settle,
)
from test_glyphs_export import HIVETEST, export_to, imported, needs_glyphs  # noqa: E402

PANEL = "hive-glyphsapp-panel"
GLYPHS = ("A", "n", "dollar", REPLACEMENT)


def run(coro):
    return asyncio.run(coro)


def in_thread(function, *args, **kwargs):
    """``function`` in a thread of its own: Playwright's sync API keeps an
    event loop running in this one, and the import, the backend and the
    export start their own."""
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(function, *args, **kwargs).result()


def panel_data(package) -> dict:
    """What the editor's FontController holds of the package, as JSON."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            axes = unstructure(await backend.getAxes())
            glyphs = {}
            for name in GLYPHS:
                glyph = unstructure(await backend.getGlyph(name))
                for source in glyph["sources"]:
                    source.setdefault("customData", {})
                glyph.setdefault("customData", {})
                glyphs[name] = glyph
            return {
                "axes": axes["axes"],
                "sources": {k: unstructure(v) for k, v in (await backend.getSources()).items()},
                "customData": dict(await backend.getCustomData()),
                "rules": unstructure(await backend.getConditionalSubstitutions())["rules"],
                "glyphs": glyphs,
            }
        finally:
            await backend.aclose()

    return run(go())


def put_back(package, font: dict) -> None:
    """What the panel changed, into the package (the edits the editor sends),
    then what the server writes after them (the rules follow the brackets'
    info, ``bracketsync``: audit G3-1)."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import ConditionalSubstitutions, VariableGlyph, structure

    from fontra_hive import bracketsync

    async def go():
        backend = getFileSystemBackend(package)
        try:
            await backend.putCustomData(font["customData"])
            tags = (await backend.getConditionalSubstitutions()).featureTags
            await backend.putConditionalSubstitutions(
                structure({"featureTags": tags, "rules": font["rules"]}, ConditionalSubstitutions)
            )
            glyphMap = await backend.getGlyphMap()
            for name in GLYPHS:
                await backend.putGlyph(name, structure(font["glyphs"][name], VariableGlyph), glyphMap[name])
            await bracketsync.sync_backend(backend, {REPLACEMENT})
        finally:
            await backend.aclose()

    run(go())


@pytest.fixture
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        assert not page.errors, page.errors
        browser.close()


def test_the_three_gestures_are_the_three_changes(tmp_path, page):
    needs_glyphs()
    package = in_thread(imported, tmp_path)
    open_panel(page, font=in_thread(panel_data, package), selected="A")

    page.locator(f"{PANEL} input.export").uncheck()
    settle(page)
    select(page, "n")
    page.locator(f"{PANEL} select.color").select_option("glyphs:1")  # Orange
    settle(page)
    select(page, REPLACEMENT)
    page.locator(f"{PANEL} input[data-end='min']").fill("700")
    page.locator(f"{PANEL} button.apply-range").click()
    settle(page)

    in_thread(put_back, package, font_now(page))
    out = tmp_path / "gestures.glyphs"
    in_thread(export_to, package, out)
    differences = glyphsdiff.diff(HIVETEST, out)
    assert differences["font"] == {}, glyphsdiff.summary(differences)
    glyphs = differences["glyphs"]
    assert not (glyphs["added"] or glyphs["removed"] or glyphs["order changed"])
    changed = glyphs["changed"]
    assert sorted(changed) == ["A", "dollar", "n"], glyphsdiff.summary(differences)
    assert changed["A"] == {"keys": {"export": [None, 0]}}
    assert changed["n"] == {"keys": {"color": [8, 1]}}
    assert list(changed["dollar"]) == ["layers"]
    assert list(changed["dollar"]["layers"].values()) == [["attr"], ["attr"]]
    dollar = next(g for g in glyphsdiff.load(out)["glyphs"] if g["glyphname"] == "dollar")
    rules = [L["attr"]["axisRules"] for L in dollar["layers"] if "axisRules" in (L.get("attr") or {})]
    assert rules == [[{"min": 700}], [{"min": 700}]]


def test_an_instance_renamed_and_one_added_alone_and_no_unreadable_parameter(tmp_path, page):
    needs_glyphs()
    package = in_thread(imported, tmp_path)
    open_panel(page, font=in_thread(panel_data, package), file={"template": True, "files": [], "instances": 3, "customParameters": 0})

    regular = page.locator(f"{PANEL} .instance[data-index='1'] input.name")
    regular.fill("Medium")
    regular.press("Tab")
    settle(page)
    page.locator(f"{PANEL} button.add-instance").click()
    settle(page)
    added = page.locator(f"{PANEL} .instance[data-index='3']")
    added.locator("input.name").fill("SemiBold")
    added.locator("input.name").press("Tab")
    settle(page)
    added = page.locator(f"{PANEL} .instance[data-index='3']")
    added.locator("input.axis").fill("750")
    added.locator("input.axis").press("Tab")
    settle(page)
    new = page.locator(f"{PANEL} .parameter[data-index='-1']")
    new.locator("input.name").fill("Don't use Production Names")
    new.locator("textarea.value").fill("(1,")
    new.locator("button.add-parameter").click()
    settle(page)

    in_thread(put_back, package, font_now(page))
    out = tmp_path / "instances.glyphs"
    report = in_thread(export_to, package, out)
    assert report.settingsWritten == ["instances"], report.to_json()
    differences = glyphsdiff.diff(HIVETEST, out)
    assert sorted(differences["font"]) == ["instances"], glyphsdiff.summary(differences)
    glyphs = differences["glyphs"]
    assert not (glyphs["added"] or glyphs["removed"] or glyphs["changed"] or glyphs["order changed"])
    instances = glyphsdiff.load(out)["instances"]
    assert [i["name"] for i in instances] == ["Light", "Medium", "Bold", "SemiBold"]
    assert instances[3]["axesValues"] == [750]
    assert instances[1] == {**glyphsdiff.load(HIVETEST)["instances"][1], "name": "Medium"}
