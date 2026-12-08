"""The import pass from Glyphs (fontra_hive.glyphsimport) and its way back
(fontra_hive.glyphsexport): export flags, bracket layers, colors and metrics
keys kept in the .fontra; changed in Hive, written back; a .glyphs imported
into a new branch and merged in part.

On tests/data/glyphs/HiveTest.glyphs and variants of it made here. The tests
that need Fontra and fontra-glyphs are skipped without them; the one that
compiles needs fontc as well.
"""

import asyncio
import copy
import importlib.util
import json
import pathlib
import shutil
import sys

import pytest

from fontra_hive import export, glyphsexport, glyphsimport as gi
from fontra_hive.gitstore import GitRepoStore

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from test_glyphs_export import (  # noqa: E402
    HIVETEST,
    LIGHT,
    ME,
    compile_with_fontc,
    export_to,
    find_fontc,
    imported,
    needs_glyphs,
    tables,
    text_noise,
)

DATA = pathlib.Path(__file__).parent / "data" / "glyphs"
BOLD = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E02"  # HiveTest's second master
BRK1, BRK2 = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E11", "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E12"
DOLLAR_ALT = "dollar.BRACKET.varAlt01"


def run(coro):
    return asyncio.run(coro)


def hivetest_module():
    spec = importlib.util.spec_from_file_location("make_hivetest", DATA / "make_hivetest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_variant(path: pathlib.Path, change) -> pathlib.Path:
    """HiveTest changed by ``change(font)`` (its dict, as make_hivetest
    writes it), written at ``path``."""
    module = hivetest_module()
    font = copy.deepcopy(module.font)
    change(font)
    path.write_text(module.dump(font) + "\n", encoding="utf-8")
    return path


def glyph_of(font: dict, name: str) -> dict:
    return next(g for g in font["glyphs"] if g["glyphname"] == name)


def sorted_dict(d: dict) -> dict:
    return {k: d[k] for k in sorted(d)}


def read(package: pathlib.Path):
    """The font of a package, read by Fontra: (custom data, rules, glyph
    map, {name: glyph})."""
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            glyphMap = await backend.getGlyphMap()
            glyphs = {name: await backend.getGlyph(name) for name in glyphMap}
            return (
                await backend.getCustomData(),
                await backend.getConditionalSubstitutions(),
                glyphMap,
                glyphs,
            )
        finally:
            await backend.aclose()

    return run(go())


def statuses(glyph) -> list:
    return [s.customData.get(gi.STATUS) for s in glyph.sources]


# --- pure helpers, without Fontra -----------------------------------------------------


def test_colors_both_ways():
    assert gi.color_key(4) == 4 and gi.color_key("8") == 8 and gi.color_key(None) is None
    assert gi.color_key([255, 200, 0, 255]) == (255, 200, 0, 255)
    assert gi.color_rgba(4) == (0.67, 0.95, 0.38, 1)
    assert gi.color_rgba((255, 200, 0, 255)) == (1.0, 0.7843, 0.0, 1.0)
    assert gi.color_rgba((128, 255)) == (0.502, 0.502, 0.502, 1.0)  # gray, alpha
    assert gi.color_label(4) == "Light green" and gi.color_label((255, 200, 0, 255)) == "255,200,0,255"
    # Back: one of the twelve by its index, else RGBA in 0–255.
    assert gi.glyphs_color([0.67, 0.95, 0.38, 1]) == 4
    assert gi.glyphs_color([1.0, 0.7843, 0.0, 1.0]) == (255, 200, 0, 255)
    assert gi.glyphs_color([0.2, 0.2, 0.2]) == (51, 51, 51, 255)
    definitions = [{"color": [0.67, 0.95, 0.38, 1], "label": "Light green", "value": 0}]
    assert gi.status_of_color(4, definitions) == 0
    assert gi.status_of_color(8, definitions) is None


def test_bracket_rules_and_names():
    axes = [("Weight", 300, 900)]
    layer = {"attr": {"axisRules": [{"min": 600}]}, "name": "[600]"}
    assert gi.is_bracket_layer(layer, 3) and not gi.is_bracket_layer({"name": "[600]"}, 3)
    assert gi.axis_rules(layer, 3) == [(600, None)]
    box = gi.box_of(gi.axis_rules(layer, 3), axes)
    assert box == (("Weight", 600, 900),)
    assert gi.rule_name(box) == "BRACKET.Weight_600_900"
    assert gi.replacement_name("dollar", 1) == DOLLAR_ALT
    # Glyphs 2: the rule in the layer's name.
    assert gi.is_bracket_layer({"name": "Bold ]500]"}, 2)
    assert gi.axis_rules({"name": "Bold ]500]"}, 2) == [(None, 500)]
    assert gi.box_of([(None, None)], axes) == ()
    assert gi.feature_tags({}) == ["rvrn"]
    assert gi.feature_tags(
        {"customParameters": [{"name": "Feature for Feature Variations", "value": "rclt"}]}
    ) == ["rclt"]
    # Back to Glyphs 3's axisRules: the axis' extremes left out.
    assert glyphsexport._axis_rules({"Weight": (700, 900)}, axes) == [{"min": 700}]
    assert glyphsexport._axis_rules({"Weight": (400, 600)}, axes) == [{"min": 400, "max": 600}]
    assert glyphsexport._box([("Weight", 600, None)], axes) == {"Weight": (600, 900)}
    assert glyphsexport._box([("Weight", None, None)], axes) == {}


def test_metrics_keys_and_new_keys_in_place():
    raw = {"glyphname": "I", "metricLeft": "=H", "metricRight": "=H", "unicode": 73}
    assert gi.metrics_keys(raw, 3) == {"left": "=H", "right": "=H"}
    assert gi.metrics_keys({"leftMetricsKey": "=n", "widthMetricsKey": "=600"}, 2) == {
        "left": "=n",
        "width": "=600",
    }
    assert glyphsexport._set_keys(raw, {"left": "=H+10", "width": "=600"}, 3)
    assert list(raw) == ["glyphname", "metricLeft", "metricWidth", "unicode"]
    assert raw["metricLeft"] == "=H+10" and "metricRight" not in raw
    glyph = {"glyphname": "A", "layers": []}
    glyphsexport._put(glyph, "export", 0)
    glyphsexport._put(glyph, "color", 3)
    assert list(glyph) == ["color", "export", "glyphname", "layers"]


# --- the pass, on HiveTest ------------------------------------------------------------


def test_the_pass_keeps_what_fontra_leaves_out(tmp_path):
    needs_glyphs()
    package = imported(tmp_path)
    custom, substitutions, glyphMap, glyphs = read(package)

    assert custom[gi.SKIP_EXPORT] == ["H.draft"]
    # The colors HiveTest uses, and only those: index 4, index 8, an RGBA.
    definitions = custom[gi.STATUS_DEFINITIONS]
    assert [(d["label"], d["value"]) for d in definitions] == [
        ("Light green", 0),
        ("Purple", 1),
        ("255,200,0,255", 2),
    ]
    assert definitions[2]["color"] == pytest.approx([1.0, 0.7843, 0.0, 1.0])
    assert not any(d.get("isDefault") for d in definitions)
    assert statuses(glyphs["H"]) == statuses(glyphs["I"]) == [0, 0]
    assert statuses(glyphs["n"]) == [1, 1] and statuses(glyphs["o"]) == [2, 2]
    assert statuses(glyphs["A"]) == [None, None]
    assert not any(gi.GLYPHS_COLOR in g.customData for g in glyphs.values())

    assert glyphs["I"].customData[gi.METRICS_KEYS] == {"left": "=H", "right": "=H"}
    assert glyphs["u"].customData[gi.METRICS_KEYS] == {"left": "=|n", "right": "=|n"}
    assert glyphs["space"].customData[gi.METRICS_KEYS] == {"width": "=240"}
    assert gi.METRICS_KEYS not in glyphs["A"].customData

    # The bracket layers of dollar: a glyph of their own, and a rule.
    assert glyphMap[DOLLAR_ALT] == []
    dollar, alt = glyphs["dollar"], glyphs[DOLLAR_ALT]
    assert not any(
        L.customData.get(gi.GLYPHS_LAYER_ID) in (BRK1, BRK2) for L in dollar.layers.values()
    )
    assert [(s.layerName, s.locationBase) for s in alt.sources] == [(BRK1, LIGHT), (BRK2, BOLD)]
    assert set(alt.layers) == {BRK1, BRK2}
    info = alt.customData[gi.BRACKET]
    assert info["parent"] == "dollar" and info["implicit"] == []
    assert info["axisRules"] == [{"min": 600}]
    assert [(e["layerId"], e["master"], e["name"]) for e in info["layers"]] == [
        (BRK1, LIGHT, "[600]"),
        (BRK2, BOLD, "[600]"),
    ]
    assert substitutions.featureTags == ["rvrn"]
    (rule,) = substitutions.rules
    assert rule.name == "BRACKET.Weight_600_900"
    assert rule.substitutions == {"dollar": DOLLAR_ALT}
    ((condition,),) = [c.conditions for c in rule.conditionSets]
    assert (condition.name, condition.minValue, condition.maxValue) == ("Weight", 600, 900)
    # The .fontra as written on disk (what the Download and git see).
    data = json.loads((package / "font-data.json").read_text("utf-8"))
    assert data["customData"][gi.SKIP_EXPORT] == ["H.draft"]


def change_in_hive(package: pathlib.Path) -> None:
    """In Hive: A not exported any more and H.draft exported; n's status
    that of H; o's Bold source another status; I's left key changed; the
    bracket rule from 700."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import unstructure

    from fontra_hive import bracketsync

    async def go():
        backend = getFileSystemBackend(package)
        try:
            custom = dict(await backend.getCustomData())
            custom[gi.SKIP_EXPORT] = ["A"]
            await backend.putCustomData(custom)
            glyphMap = await backend.getGlyphMap()
            n = await backend.getGlyph("n")
            for source in n.sources:
                source.customData[gi.STATUS] = 0
            await backend.putGlyph("n", n, glyphMap["n"])
            o = await backend.getGlyph("o")
            o.sources[1].customData[gi.STATUS] = 1
            await backend.putGlyph("o", o, glyphMap["o"])
            I = await backend.getGlyph("I")
            I.customData[gi.METRICS_KEYS] = {"left": "=H+10", "right": "=H"}
            await backend.putGlyph("I", I, glyphMap["I"])
            substitutions = await backend.getConditionalSubstitutions()
            before = unstructure(substitutions)["rules"]
            substitutions.rules[0].conditionSets[0].conditions[0].minValue = 700
            await backend.putConditionalSubstitutions(substitutions)
            # What the server writes after a change of the rules in Font info
            # (audit G3-1): the bracket's info follows its rule.
            await bracketsync.sync_backend(backend, set(), before, unstructure(substitutions)["rules"])
        finally:
            await backend.aclose()

    run(go())


def test_changed_in_hive_goes_back_to_glyphs(tmp_path):
    needs_glyphs()
    package = imported(tmp_path)
    change_in_hive(package)
    out = tmp_path / "changed.glyphs"
    report = export_to(package, out)
    assert report.written == [] and report.added == [] and report.deleted == []
    assert sorted(report.propertiesWritten) == ["A", "H.draft", "I", "dollar", "n", "o"]
    assert report.summary() == "Glyphs: properties of 6 glyphs"

    differences = glyphsdiff.diff(HIVETEST, out)
    assert differences["font"] == {}
    assert not differences["glyphs"]["added"] and not differences["glyphs"]["removed"]
    changed = differences["glyphs"]["changed"]
    assert changed == {
        "H.draft": {"keys": {"export": [0, None]}},
        "I": {"keys": {"metricLeft": ["=H", "=H+10"]}},
        "n": {"keys": {"color": [8, 4]}},
        "o": {"layers": {BOLD: ["color"]}},
        "A": {"keys": {"export": [None, 0]}},
        "dollar": {"layers": {BRK1: ["attr"], BRK2: ["attr"]}},
    }, glyphsdiff.summary(differences)
    glyphs = {g["glyphname"]: g for g in glyphsdiff.load(out)["glyphs"]}
    bold = next(L for L in glyphs["o"]["layers"] if L["layerId"] == BOLD)
    assert bold["color"] == 8  # Purple: the status of value 1
    for layer in glyphs["dollar"]["layers"]:
        if layer["layerId"] in (BRK1, BRK2):
            assert layer["attr"] == {"axisRules": [{"min": 700}]}
    # The bracket glyph is not written as a glyph.
    assert DOLLAR_ALT not in glyphs
    # Lines changed: those, and nothing else.
    assert text_noise(HIVETEST, out) <= 2 * 7


def variant_with_layer_data(path: pathlib.Path) -> pathlib.Path:
    """HiveTest, plus: a color on o's Bold layer (Yellow, index 3); a key on
    u's Bold layer; dollar's bracket on the Light master only (Bold's is
    implicit)."""

    def change(font):
        o = glyph_of(font, "o")
        o["layers"][1] = sorted_dict({**o["layers"][1], "color": 3})
        u = glyph_of(font, "u")
        u["layers"][1] = sorted_dict({**u["layers"][1], "metricLeft": "=n"})
        dollar = glyph_of(font, "dollar")
        dollar["layers"] = [L for L in dollar["layers"] if L["layerId"] != BRK2]

    return write_variant(path, change)


def test_layer_colors_layer_keys_and_an_implicit_bracket(tmp_path):
    needs_glyphs()
    source = variant_with_layer_data(tmp_path / "Variant.glyphs")
    package = imported(tmp_path / "p", source, "Variant.glyphs")
    custom, substitutions, glyphMap, glyphs = read(package)
    labels = [d["label"] for d in custom[gi.STATUS_DEFINITIONS]]
    assert labels == ["Yellow", "Light green", "Purple", "255,200,0,255"]
    assert statuses(glyphs["o"]) == [3, 0]  # RGBA on Light (the glyph's), Yellow on Bold
    assert gi.METRICS_KEYS not in glyphs["u"].sources[0].customData
    assert glyphs["u"].sources[1].customData[gi.METRICS_KEYS] == {"left": "=n"}
    alt = glyphs[DOLLAR_ALT]
    assert [(s.layerName, s.locationBase) for s in alt.sources] == [
        (BRK1, LIGHT),
        (gi.IMPLICIT_PREFIX + BOLD, BOLD),
    ]
    assert alt.customData[gi.BRACKET]["implicit"] == [gi.IMPLICIT_PREFIX + BOLD]
    # Bold's own layer, copied.
    boldLayer = next(
        L for n, L in glyphs["dollar"].layers.items() if n == BOLD
    )
    assert alt.layers[gi.IMPLICIT_PREFIX + BOLD].glyph == boldLayer.glyph

    for force in (False, True):
        out = tmp_path / f"variant-{force}.glyphs"
        report = export_to(package, out, force=force)
        assert report.refused == [] and report.propertiesWritten == []
        assert glyphsdiff.is_empty(glyphsdiff.diff(source, out)), glyphsdiff.summary(
            glyphsdiff.diff(source, out)
        )
        assert out.read_bytes() == source.read_bytes()


def test_a_bracket_source_added_in_hive_is_a_new_bracket_layer(tmp_path):
    """The implicit bracket of Bold drawn in Hive: a source of the
    replacement glyph that is no bracket layer of the file becomes one, with
    the rule."""
    needs_glyphs()
    from fontra.backends import getFileSystemBackend

    source = variant_with_layer_data(tmp_path / "Variant.glyphs")
    package = imported(tmp_path / "p", source, "Variant.glyphs")

    async def draw():
        backend = getFileSystemBackend(package)
        try:
            alt = await backend.getGlyph(DOLLAR_ALT)
            info = alt.customData[gi.BRACKET]
            info["implicit"] = []  # drawn: no longer the master's own layer
            await backend.putGlyph(DOLLAR_ALT, alt, [])
        finally:
            await backend.aclose()

    run(draw())
    out = tmp_path / "drawn.glyphs"
    report = export_to(package, out)
    assert report.written == ["dollar"] and report.refused == []
    dollar = glyph_of(glyphsdiff.load(out), "dollar")
    brackets = [L for L in dollar["layers"] if "attr" in L]
    assert [(L["associatedMasterId"], L["name"], L["attr"]) for L in brackets] == [
        (LIGHT, "[600]", {"axisRules": [{"min": 600}]}),
        (BOLD, "[600]", {"axisRules": [{"min": 600}]}),
    ]


# --- the binaries of the Download -----------------------------------------------------


def test_the_download_of_the_imported_font_compiles_as_the_original(tmp_path):
    """HiveTest imported with the pass, Download TTF (fontc on the .fontra):
    the binary of fontc on HiveTest.glyphs, table by table."""
    needs_glyphs()
    fontc = find_fontc()
    if fontc is None:
        pytest.skip("fontc is not installed")
    package = imported(tmp_path)
    original = tmp_path / "original.ttf"
    compile_with_fontc(fontc, HIVETEST, original)
    events = []
    downloaded = run(export.build(package, tmp_path / "work", "HiveTest", "ttf", events.append))
    engines = [e.get("engine") for e in events if e.get("stage") == "build"]
    a, b = tables(original), tables(downloaded)
    different = sorted(tag for tag in set(a) | set(b) if a.get(tag) != b.get(tag))
    report = {
        tag: [line for line in (set(a.get(tag, [])) ^ set(b.get(tag, [])))][:12]
        for tag in different
    }
    assert different == [], (engines, report)
    assert "H.draft" not in b["GlyphOrder"] and DOLLAR_ALT in b["GlyphOrder"]


# --- the way back from production: a new branch, merged in part -----------------------

USERS = {
    "users": {"jeremie": {"name": "Jérémie"}, "mei": {"name": "Mei Chen"}},
    "organizations": {
        "org": {"name": "Org", "members": {"jeremie": "owner"}, "base_role": "designer"}
    },
    "projects": {"Mutator": {"owner": "org", "collaborators": {"mei": "manager"}}},
}


def production_file(path: pathlib.Path) -> pathlib.Path:
    """HiveTest as engineering sends it back: a version 1.1, a vertical
    metric, a feature, a new color on A, a glyph redrawn (H wider)."""

    def change(font):
        font["versionMinor"] = 1
        font["fontMaster"][0]["customParameters"][0]["value"] = 820
        font["features"].append({"code": "sub n by u;", "tag": "ss02"})
        index = font["glyphs"].index(glyph_of(font, "A"))
        font["glyphs"][index] = sorted_dict({**font["glyphs"][index], "color": 1})
        H = glyph_of(font, "H")
        H["layers"][0]["width"] = H["layers"][0]["width"] + 20

    return write_variant(path, change)


def test_a_glyphs_file_imported_into_a_new_branch_then_merged_font_settings_only(tmp_path):
    needs_glyphs()
    from aiohttp import web

    from fontra_hive import importer
    from r2c_bench import body, make_manager, request, store_of

    package = imported(tmp_path / "main")
    manager = make_manager(tmp_path, package, users=USERS)
    store = store_of(manager)
    try:
        mainHead = store.head("main")
        hBefore = store.read_file(mainHead, "glyphs/H^1.json")
    finally:
        store.close()

    upload = production_file(tmp_path / "HiveTest.glyphs")
    work = tmp_path / "work"
    work.mkdir()
    font = importer.convertToFontra(upload, "HiveTest.glyphs", work)
    done = manager.importIntoNewBranch(
        manager.rootPath / "Mutator.git", None, "main", "production", font, filename="HiveTest.glyphs"
    )
    assert done["branch"]["name"] == "production"
    with pytest.raises(web.HTTPConflict):
        manager.importIntoNewBranch(
            manager.rootPath / "Mutator.git", None, "main", "production", font, filename="x.glyphs"
        )
    with pytest.raises(web.HTTPBadRequest):
        manager.importIntoNewBranch(
            manager.rootPath / "Mutator.git", None, "main", "bad..name", font, filename="x.glyphs"
        )
    store = store_of(manager)
    try:
        assert store.head("main") == mainHead  # main does not change
        branchHead = store.head("production")
        assert store.commit_info(branchHead).parents == (mainHead,)
        assert store.commit_info(branchHead).message.startswith("Import HiveTest.glyphs")
        assert store.branch_info()["production"]["imported"] == "HiveTest.glyphs"
        assert store.read_file(branchHead, "hive/glyphs/HiveTest.glyphs") == upload.read_bytes()
    finally:
        store.close()

    # No import from the Branches menu without Hive's import route.
    async def branches():
        return await body(await manager.branchesHandler(request("Mutator", "mei")))

    assert run(branches())["can"]["import"] is False

    async def preview():
        return await body(
            await manager.mergePreviewHandler(
                request("Mutator", "mei", **{"from": "production", "preset": "hive:font-settings-only"})
            )
        )

    seen = run(preview())

    async def merge():
        return await body(
            await manager.mergeHandler(
                request(
                    "Mutator",
                    "mei",
                    method="POST",
                    body={"preset": {"id": "hive:font-settings-only", "version": seen["preset"]["version"]}},
                    **{"from": "production", "fromHead": seen["fromHead"], "intoHead": seen["intoHead"]},
                )
            )
        )

    run(merge())
    store = store_of(manager)
    try:
        head = store.head("main")
        assert head != mainHead
        # The Glyphs source of production, its font info and features...
        assert store.read_file(head, "hive/glyphs/HiveTest.glyphs") == upload.read_bytes()
        data = json.loads(store.read_file(head, "font-data.json"))
        assert data["fontInfo"].get("versionMinor") == 1
        assert "ss02" in store.read_file(head, "features.txt").decode("utf-8")
        # ... and not its glyphs.
        assert store.read_file(head, "glyphs/H^1.json") == hBefore
    finally:
        store.close()
