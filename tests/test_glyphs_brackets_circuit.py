"""The way of a bracket made in Hive (G3 session 1, claude/brief-g3-creer-depuis-hive.md
§ 3 and § 4.1, point 5): the same circuit as what came from GlyphsApp.

On a project of HiveTest (main: the import, then a commit made in Hive
that adds a bracket to A from 500, made by the GlyphsApp panel itself):

1. the Download in Glyphs (.glyphs) writes it as two bracket layers of A,
   ``[500]``, ``axisRules = ({min = 500;})``;
2. that file, changed as in GlyphsApp (the bracket layer of Light 30 units
   wider), comes back by *Import into a new branch*;
3. merged into main with *Glyphs only*: main's bracket glyph is the
   production's (its info now names its layers in the .glyphs), its rule
   unchanged;
4. the TTF and the WOFF2 of the Download use it: the bracket glyph is in
   the font, wider in Light, and the feature variations of ``rvrn`` send A
   to it from 500 (dollar to its own from 600, as before);
5. *Restore* in Font history: the whole font as before the merge brings the
   bracket back as it was made; as at the import, takes it away with its
   rule.

Skipped without Playwright and Chromium, Fontra and fontra-glyphs; the
compilation without fontc."""

import asyncio
import concurrent.futures
import json
import pathlib
import shutil
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from glyphsapp_bench import browser_page, font_now, open_panel, settle  # noqa: E402
from test_glyphs_brackets_export import in_thread, keep, panel_data, put_back  # noqa: E402
from test_glyphs_export import LIGHT, ME, find_fontc, imported, needs_glyphs  # noqa: E402

PANEL = "hive-glyphsapp-panel"
NAME = "A.BRACKET.varAlt01"
USERS = {
    "users": {"jeremie": {"name": "Jérémie"}, "mei": {"name": "Mei Chen"}},
    "organizations": {
        "org": {"name": "Org", "members": {"jeremie": "owner"}, "base_role": "designer"}
    },
    "projects": {"Mutator": {"owner": "org", "collaborators": {"mei": "manager"}}},
}


def run(coro):
    """A coroutine in a thread of its own: Playwright's sync API keeps an
    event loop running in this one."""
    return in_thread(asyncio.run, coro)


def files_of(folder: pathlib.Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def bracket_made_in_hive(page, package: pathlib.Path) -> dict:
    """The panel's Add bracket layer on A, from 500, into ``package``.
    Returns the files that changed (path -> bytes, None for gone)."""
    before = files_of(package)
    data = in_thread(panel_data, package)
    open_panel(page, font=data, selected="A")
    page.locator(f"{PANEL} .new-range input[data-axis='Weight'][data-end='min']").fill("500")
    page.locator(f"{PANEL} button.add-bracket").click()
    settle(page)
    assert page.locator(f"{PANEL} .error").inner_text() == ""
    in_thread(put_back, package, data, font_now(page))
    after = files_of(package)
    changes = {p: b for p, b in after.items() if before.get(p) != b}
    changes.update({p: None for p in before if p not in after})
    return changes


def checkout(store, sha, folder: pathlib.Path) -> pathlib.Path:
    """The package of a commit, as the Download reads it."""
    package = folder / "HiveTest.fontra"
    if folder.exists():
        shutil.rmtree(folder)
    store.export(sha, package)
    return package


def built(package, work, fmt) -> pathlib.Path:
    from fontra_hive import export

    events = []
    work.mkdir(parents=True, exist_ok=True)
    return run(export.build(package, work, "HiveTest", fmt, events.append))


def glyph_file(store, sha, name):
    from fontra_hive.projectmanager import glyphPath

    try:
        data = store.read_file(sha, glyphPath(name))
    except KeyError:  # not in that commit
        return None
    return json.loads(data)


def substitutions_of_variations(path) -> dict:
    """``{glyph: (replacement, [(axis, min)])}``: what the feature variations
    of the GSUB table substitute, and from where (normalized). A region where
    two rules overlap has a record of its own: the lowest start is kept."""
    from fontTools.ttLib import TTFont

    font = TTFont(path)
    gsub = font["GSUB"].table
    axes = [a.axisTag for a in font["fvar"].axes]
    found = {}
    for record in gsub.FeatureVariations.FeatureVariationRecord:
        conditions = record.ConditionSet.ConditionTable
        for substitution in record.FeatureTableSubstitution.SubstitutionRecord:
            for index in substitution.Feature.LookupListIndex:
                for subtable in gsub.LookupList.Lookup[index].SubTable:
                    for glyph, replacement in getattr(subtable, "mapping", {}).items():
                        where = [(axes[c.AxisIndex], round(c.FilterRangeMinValue, 3)) for c in conditions]
                        if glyph not in found or where[0][1] < found[glyph][1][0][1]:
                            found[glyph] = (replacement, where)
    return found


@pytest.fixture
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        assert not page.errors, page.errors
        browser.close()


def test_a_bracket_made_in_hive_goes_the_whole_way(tmp_path, page):
    needs_glyphs()
    import openstep_plist

    from fontra_hive import glyphssettings, importer
    from r2c_bench import body, make_manager, request, store_of

    imported_ = in_thread(imported, tmp_path / "main")
    manager = in_thread(make_manager, tmp_path, imported_, users=USERS)
    work = tmp_path / "made"
    shutil.copytree(imported_, work / "HiveTest.fontra")
    changes = bracket_made_in_hive(page, work / "HiveTest.fontra")
    store = store_of(manager)
    try:
        importSha = store.head("main")
        madeSha = store.commit(changes, message="Add bracket layer A.BRACKET.varAlt01", author=ME)
        made = glyph_file(store, madeSha, NAME)
        rulesMade = json.loads(store.read_file(madeSha, "font-data.json"))["conditionalSubstitutions"]["rules"]
    finally:
        store.close()
    assert made is not None and made["customData"]["com.fontrahive.bracket"]["parent"] == "A"
    assert [r["name"] for r in rulesMade] == ["BRACKET.Weight_600_900", "BRACKET.Weight_500_900"]

    # 1. The Download in Glyphs.
    store = store_of(manager)
    try:
        package = checkout(store, madeSha, tmp_path / "out1")
    finally:
        store.close()
    out = built(package, tmp_path / "work1", "glyphs")
    A = next(g for g in glyphsdiff.load(out)["glyphs"] if g["glyphname"] == "A")
    bracketLayers = [L for L in A["layers"] if "axisRules" in (L.get("attr") or {})]
    assert [L["name"] for L in bracketLayers] == ["[500]", "[500]"]
    assert [L["layerId"] for L in bracketLayers] == [s["layerName"] for s in made["sources"]]

    # 2. Changed as in GlyphsApp, back into a new branch.
    raw = openstep_plist.loads(out.read_text("utf-8"), use_numbers=True)
    rawA = next(g for g in raw["glyphs"] if g["glyphname"] == "A")
    light = next(L for L in rawA["layers"] if "axisRules" in (L.get("attr") or {}) and L["associatedMasterId"] == LIGHT)
    light["width"] = light["width"] + 30
    production = tmp_path / "production" / "HiveTest.glyphs"
    production.parent.mkdir()
    glyphssettings.write_raw(raw, production)
    keep(production, "HiveTest-bracket-A-production.glyphs")
    convert = tmp_path / "convert"
    convert.mkdir()
    font = in_thread(importer.convertToFontra, production, "HiveTest.glyphs", convert)
    done = in_thread(
        manager.importIntoNewBranch,
        manager.rootPath / "Mutator.git", None, "main", "production", font, filename="HiveTest.glyphs",
    )
    assert done["branch"]["name"] == "production"

    # 3. Merged into main, the glyphs only.
    async def preview():
        return await body(
            await manager.mergePreviewHandler(request("Mutator", "mei", **{"from": "production", "preset": "hive:glyphs-only"}))
        )

    seen = run(preview())

    async def merge():
        return await body(
            await manager.mergeHandler(
                request(
                    "Mutator",
                    "mei",
                    method="POST",
                    body={"preset": {"id": "hive:glyphs-only", "version": seen["preset"]["version"]}},
                    **{"from": "production", "fromHead": seen["fromHead"], "intoHead": seen["intoHead"]},
                )
            )
        )

    run(merge())
    store = store_of(manager)
    try:
        mergedSha = store.head("main")
        assert mergedSha != madeSha
        merged = glyph_file(store, mergedSha, NAME)
        rulesMerged = json.loads(store.read_file(mergedSha, "font-data.json"))["conditionalSubstitutions"]["rules"]
        assert glyph_file(store, mergedSha, "A") == glyph_file(store, madeSha, "A")
        package = checkout(store, mergedSha, tmp_path / "out2")
    finally:
        store.close()
    assert [s["layerName"] for s in merged["sources"]] == [s["layerName"] for s in made["sources"]]
    lightLayer = next(s["layerName"] for s in merged["sources"] if s["locationBase"] == LIGHT)
    widthMade = made["layers"][lightLayer]["glyph"]["xAdvance"]
    assert merged["layers"][lightLayer]["glyph"]["xAdvance"] == widthMade + 30
    entries = merged["customData"]["com.fontrahive.bracket"]["layers"]
    assert [e["name"] for e in entries] == ["[500]", "[500]"]  # it names its layers in the .glyphs now
    assert rulesMerged == rulesMade

    # 4. The fonts of the Download use it.
    fontc = find_fontc()
    if fontc is None:
        pytest.skip("fontc is not installed: the rest of the way needs it")
    from fontTools.ttLib import TTFont

    for fmt in ("ttf", "woff2"):
        binary = built(package, tmp_path / f"work-{fmt}", fmt)
        keep(binary, f"HiveTest-bracket-A.{fmt}")
        font = TTFont(binary)
        assert NAME in font.getGlyphOrder(), fmt
        assert font["hmtx"][NAME][0] == widthMade + 30, fmt  # Light is the default
        found = substitutions_of_variations(binary)
        assert found["A"][0] == NAME, (fmt, found)
        assert found["dollar"][0] == "dollar.BRACKET.varAlt01", (fmt, found)
        # From 500 in design coordinates: user 366.7 (HiveTest maps user 400
        # to design 600), 0.167 normalized, 1/3 after avar; dollar from 600: 0.5.
        ((axis, start),) = found["A"][1]
        assert axis == "wght" and abs(start - 1 / 3) < 0.01, (fmt, found)
        assert found["dollar"][1] == [("wght", 0.5)], (fmt, found)

    # 5. Restore, in Font history.
    def restore(ref):
        response = run(manager.restoreFontHandler(request("Mutator", "mei", method="POST", ref=ref)))
        assert response.status == 200, response.body
        return json.loads(response.body)

    restore(madeSha)
    store = store_of(manager)
    try:
        head = store.head("main")
        assert glyph_file(store, head, NAME) == made
    finally:
        store.close()
    restore(importSha)
    store = store_of(manager)
    try:
        head = store.head("main")
        assert glyph_file(store, head, NAME) is None
        rules = json.loads(store.read_file(head, "font-data.json"))["conditionalSubstitutions"]["rules"]
        assert [r["name"] for r in rules] == ["BRACKET.Weight_600_900"]
    finally:
        store.close()
