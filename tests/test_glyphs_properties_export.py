"""A master's custom parameter and a property made in the GlyphsApp panel,
exported to Glyphs (G3 session 1, claude/brief-g3-creer-depuis-hive.md
§ 5.2): HiveTest imported, the gestures made in the panel (headless browser,
glyphsapp_bench.py), what the panel changed put back into the package as
the editor sends it, then the export compared with the original by
glyphsdiff, and the file imported again.

- *Master Icon Glyph Name* = H on the master Light, *familyNames* in FRA:
  exactly ``fontMaster`` (Light's ``customParameters``) and ``properties``
  change; imported again, both are where the panel put them.

Skipped without Playwright and Chromium, Fontra and fontra-glyphs."""

import asyncio
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from glyphsapp_bench import PARAMETERS, browser_page, font_now, open_panel, settle  # noqa: E402
from test_glyphs_brackets_export import in_thread, panel_data  # noqa: E402
from test_glyphs_export import HIVETEST, LIGHT, export_to, imported, needs_glyphs  # noqa: E402

PANEL = "hive-glyphsapp-panel"
PROPERTIES = "com.fontrahive.glyphs.properties"


def run(coro):
    return asyncio.run(coro)


def put_settings(package, font: dict) -> None:
    """The font's custom data and its sources, as the panel left them."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import FontSource, structure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            await backend.putCustomData(font["customData"])
            await backend.putSources({k: structure(v, FontSource) for k, v in font["sources"].items()})
        finally:
            await backend.aclose()

    run(go())


def settings_of(package) -> tuple[dict, dict]:
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            return dict(await backend.getCustomData()), {k: dict(v.customData) for k, v in (await backend.getSources()).items()}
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


def test_a_master_parameter_and_a_property_made_in_the_panel(tmp_path, page):
    needs_glyphs()
    package = in_thread(imported, tmp_path / "one")
    open_panel(page, font=in_thread(panel_data, package), file={"template": True, "files": [], "instances": 3, "customParameters": 0})

    page.locator(f"{PANEL} select.parameter-scope").select_option(LIGHT)
    settle(page)
    new = page.locator(f"{PANEL} .parameter[data-index='-1']")
    new.locator("input.name").fill("Master Icon Glyph Name")
    new.locator("textarea.value").fill("H")
    new.locator("button.add-parameter").click()
    settle(page)
    new = page.locator(f"{PANEL} .property[data-index='-1']")
    new.locator("input.key").fill("familyNames")
    new.locator("input.language").fill("FRA")
    new.locator("input.value").fill("Essai Hive")
    new.locator("button.add-property").click()
    settle(page)
    assert page.locator(f"{PANEL} .error").all_inner_texts() == [""] * page.locator(f"{PANEL} .error").count()

    in_thread(put_settings, package, font_now(page))
    out = tmp_path / "settings.glyphs"
    report = in_thread(export_to, package, out)
    assert sorted(report.settingsWritten) == ["masters", "properties"], report.to_json()
    differences = glyphsdiff.diff(HIVETEST, out)
    assert sorted(differences["font"]) == ["fontMaster", "properties"], glyphsdiff.summary(differences)
    glyphs = differences["glyphs"]
    assert not (glyphs["added"] or glyphs["removed"] or glyphs["changed"] or glyphs["order changed"])
    data, original = glyphsdiff.load(out), glyphsdiff.load(HIVETEST)
    light = next(m for m in data["fontMaster"] if m["id"] == LIGHT)
    lightBefore = next(m for m in original["fontMaster"] if m["id"] == LIGHT)
    assert light["customParameters"] == (lightBefore.get("customParameters") or []) + [
        {"name": "Master Icon Glyph Name", "value": "H"}
    ]
    assert {k: v for k, v in light.items() if k != "customParameters"} == {
        k: v for k, v in lightBefore.items() if k != "customParameters"
    }
    assert [m for m in data["fontMaster"] if m["id"] != LIGHT] == [m for m in original["fontMaster"] if m["id"] != LIGHT]
    assert data["properties"] == original["properties"] + [
        {"key": "familyNames", "values": [{"language": "FRA", "value": "Essai Hive"}]}
    ]

    # Imported again: where the panel put them.
    again = in_thread(imported, tmp_path / "two", source=out, name="HiveTest.glyphs")
    customData, sources = in_thread(settings_of, again)
    assert {"name": "Master Icon Glyph Name", "value": "H"} in sources[LIGHT][PARAMETERS]
    assert {"key": "familyNames", "values": [{"language": "FRA", "value": "Essai Hive"}]} in customData[PROPERTIES]
