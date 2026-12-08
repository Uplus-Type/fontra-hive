"""The export to Glyphs and the import, after the corrections of the audit
of G3 (claude/audit-securite-2026-12-09-g3.md, g3-corr). One part per
finding; the audit's own proofs (``Claude outputs/audit-g3``) are run
beside these by the script of the session."""

from __future__ import annotations

import asyncio
import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from test_glyphs_export import export_to, imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def raw_glyph(path, name):
    return next(g for g in glyphsdiff.load(path)["glyphs"] if g["glyphname"] == name)


def bracket_layers(raw):
    return [L for L in raw.get("layers") or [] if "axisRules" in (L.get("attr") or {})]


def write_bracket(package, parent, box, *, name=None, sync=True, edit=None):
    """A bracket as the panel makes it, written into the package; ``sync``:
    and what the server writes after it (its rule); ``edit(glyph)``: a
    change of the glyph's JSON before it is written. Returns its name."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import VariableGlyph, structure, unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            font = await bs.font_of_backend(backend)
            made = name or bs.first_free_name(parent, font.glyphMap)
            glyph = bs.bracket_glyph(made, parent, await font.glyph(parent), font.sources, box, font.axes)
            if edit is not None:
                edit(glyph)
            await backend.putGlyph(made, structure(glyph, VariableGlyph), [])
            if sync:
                await bs.sync_backend(backend, {made})
            return made
        finally:
            await backend.aclose()

    return run(go())


# --- G3-1 ------------------------------------------------------------------------------


def test_g3_1_a_bracket_without_rule_is_written_as_a_glyph_and_said(tmp_path):
    """Hive takes the rule for what makes a bracket active: one without
    (made before the server kept them in line, or written by hand) is no
    bracket layer of the .glyphs either, and the export says why."""
    package = imported(tmp_path / "p")
    name = write_bracket(package, "A", {"Weight": (500, 900)}, sync=False)
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    assert bracket_layers(raw_glyph(out, "A")) == []
    assert raw_glyph(out, name)
    assert [p for p in report.problems if name in p and "no rule" in p], report.problems


def test_g3_1_with_its_rule_it_is_a_bracket_layer(tmp_path):
    package = imported(tmp_path / "p")
    name = write_bracket(package, "A", {"Weight": (500, 900)})
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    assert [L["attr"]["axisRules"] for L in bracket_layers(raw_glyph(out, "A"))] == [[{"min": 500}]] * 2
    assert not [p for p in report.problems if name in p], report.problems


# --- G3-2 ------------------------------------------------------------------------------

M1, M2 = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E01", "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E02"


def ids_to(*ids):
    """An edit of the bracket glyph: its layers keep these Glyphs layer ids."""

    def edit(glyph):
        for source, layerId in zip(glyph["sources"], ids):
            glyph["layers"][source["layerName"]]["customData"][bs.GLYPHS_LAYER_ID] = layerId

    return edit


def test_g3_2_a_layer_id_of_a_master_never_replaces_the_master(tmp_path):
    package = imported(tmp_path / "p")
    name = write_bracket(package, "A", {"Weight": (500, 900)}, edit=ids_to(M1, M2))
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    A = raw_glyph(out, "A")
    ids = [L["layerId"] for L in A["layers"]]
    assert len(ids) == len(set(ids)), ids
    masters = [L for L in A["layers"] if L["layerId"] in (M1, M2)]
    assert len(masters) == 2 and all("axisRules" not in (L.get("attr") or {}) for L in masters)
    assert len(bracket_layers(A)) == 2
    assert len([p for p in report.problems if name in p and "layer id" in p]) == 2, report.problems


def test_g3_2_two_sources_with_one_id_are_two_layers(tmp_path):
    package = imported(tmp_path / "p")
    write_bracket(package, "A", {"Weight": (500, 900)}, edit=ids_to("SAME-ID", "SAME-ID"))
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    layers = bracket_layers(raw_glyph(out, "A"))
    assert len(layers) == 2 and len({L["layerId"] for L in layers}) == 2


# --- G3-3 ------------------------------------------------------------------------------


def flat_axis_file(tmp_path) -> pathlib.Path:
    """HiveTest with an axis Width declared before Weight, every master at
    Width 100 (an axis without range); dollar's bracket written as GlyphsApp
    3 writes it, one entry per axis of the file: ``({}, {min = 600;})``."""
    import re

    from test_glyphs_export import HIVETEST

    text = HIVETEST.read_text(encoding="utf-8")
    one = "axes = (\n{\nname = Weight;\ntag = wght;\n}\n);"
    assert one in text
    text = text.replace(one, "axes = (\n{\nname = Width;\ntag = wdth;\n},\n{\nname = Weight;\ntag = wght;\n}\n);", 1)
    text, n = re.subn(r"axesValues = \(\n(\d+)\n\);", r"axesValues = (\n100,\n\1\n);", text)
    assert n >= 5
    text, m = re.subn(r"axisRules = \(\n\{\nmin = 600;\n\}\n\);", "axisRules = (\n{\n},\n{\nmin = 600;\n}\n);", text)
    assert m == 2
    path = tmp_path / "HiveFlat.glyphs"
    path.write_text(text, encoding="utf-8")
    return path


def rules_of(package):
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            return (unstructure(await backend.getConditionalSubstitutions()) or {}).get("rules") or []
        finally:
            await backend.aclose()

    return run(go())


def glyph_of(package, name):
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            return unstructure(await backend.getGlyph(name))
        finally:
            await backend.aclose()

    return run(go())


def test_g3_3_an_axis_without_range_at_the_import(tmp_path):
    package = imported(tmp_path / "p", source=flat_axis_file(tmp_path), name="HiveFlat.glyphs")
    rule = next(r for r in rules_of(package) if (r.get("substitutions") or {}).get("dollar"))
    assert rule["name"] == "BRACKET.Weight_600_900"
    assert rule["conditionSets"][0]["conditions"] == [{"name": "Weight", "minValue": 600, "maxValue": 900}]
    info = glyph_of(package, "dollar.BRACKET.varAlt01")["customData"][bs.BRACKET]
    assert info["axes"] == ["Width", "Weight"] and info["axisRules"] == [{}, {"min": 600}]


def test_g3_3_an_axis_without_range_at_the_export(tmp_path):
    package = imported(tmp_path / "p", source=flat_axis_file(tmp_path), name="HiveFlat.glyphs")
    name = write_bracket(package, "A", {"Weight": (500, 900)})  # as the panel: the font's axes, named
    assert glyph_of(package, name)["customData"][bs.BRACKET]["axes"] == ["Weight"]
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    assert [L["attr"]["axisRules"] for L in bracket_layers(raw_glyph(out, "A"))] == [[{}, {"min": 500}]] * 2
    assert [L["attr"]["axisRules"] for L in bracket_layers(raw_glyph(out, "dollar"))] == [[{}, {"min": 600}]] * 2
    assert not [p for p in report.problems if name in p], report.problems
    # Read back: the same ranges.
    again = imported(tmp_path / "again", source=out, name="HiveFlat.glyphs")
    pairs = {p: (r["name"]) for r in rules_of(again) for p in r["substitutions"]}
    assert pairs == {"dollar": "BRACKET.Weight_600_900", "A": "BRACKET.Weight_500_900"}


def test_g3_3_a_brace_layer_on_a_file_with_an_axis_without_range(tmp_path):
    """A source of H at Weight 600 (Fontra's Add source), exported: a brace
    layer whose coordinates have one value per axis of the file; read back
    at its place."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import GlyphSource, Layer

    package = imported(tmp_path / "p", source=flat_axis_file(tmp_path), name="HiveFlat.glyphs")

    async def add():
        backend = getFileSystemBackend(package)
        try:
            glyph = await backend.getGlyph("H")
            first = next(iter(glyph.layers.values()))
            glyph.sources.append(GlyphSource(name="brace600", layerName="brace600", location={"Weight": 600}))
            glyph.layers["brace600"] = Layer(glyph=copy.deepcopy(first.glyph))
            await backend.putGlyph("H", glyph, (await backend.getGlyphMap())["H"])
        finally:
            await backend.aclose()

    run(add())
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    braces = [L for L in raw_glyph(out, "H")["layers"] if "coordinates" in (L.get("attr") or {})]
    assert [L["attr"]["coordinates"] for L in braces] == [[100, 600]]
    again = imported(tmp_path / "again", source=out, name="HiveFlat.glyphs")
    places = [s["location"] for s in glyph_of(again, "H")["sources"] if s.get("location")]
    assert places == [{"Weight": 600}]


# --- G3-4 ------------------------------------------------------------------------------


def delete_bracket(package, name):
    """The panel's Delete, and what the server writes after it."""
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            await backend.deleteGlyph(name)
            await bs.sync_backend(backend, {name})
        finally:
            await backend.aclose()

    run(go())


def ranges(package, parent):
    return {
        r["substitutions"][parent]: [(c["name"], c["minValue"], c["maxValue"]) for c in r["conditionSets"][0]["conditions"]]
        for r in rules_of(package)
        if parent in (r.get("substitutions") or {})
    }


def test_g3_4_the_names_stay_after_a_delete_and_a_round_trip(tmp_path):
    one = imported(tmp_path / "one")
    write_bracket(one, "dollar", {"Weight": (300, 400)})  # varAlt02
    out1 = tmp_path / "out1.glyphs"
    export_to(one, out1)
    two = imported(tmp_path / "two", source=out1, name="HiveTest.glyphs")
    assert ranges(two, "dollar") == {
        "dollar.BRACKET.varAlt01": [("Weight", 600, 900)],
        "dollar.BRACKET.varAlt02": [("Weight", 300, 400)],
    }
    delete_bracket(two, "dollar.BRACKET.varAlt01")
    made = write_bracket(two, "dollar", {"Weight": (450, 550)})
    assert made == "dollar.BRACKET.varAlt01"  # the first free name
    out2 = tmp_path / "out2.glyphs"
    export_to(two, out2)
    three = imported(tmp_path / "three", source=out2, name="HiveTest.glyphs")
    assert ranges(three, "dollar") == {
        "dollar.BRACKET.varAlt01": [("Weight", 450, 550)],
        "dollar.BRACKET.varAlt02": [("Weight", 300, 400)],
    }
    # Exported again unchanged: the same file.
    out3 = tmp_path / "out3.glyphs"
    export_to(three, out3)
    assert out3.read_bytes() == out2.read_bytes()


# --- G3-5 ------------------------------------------------------------------------------


def test_g3_5_a_range_on_no_axis_of_the_font_is_written_as_a_glyph(tmp_path):
    """The rule of a bracket on an axis the font does not have (deleted
    since, or written so by someone with Font settings): no bracket layer
    without range; the replacement is written as a glyph, and said."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import ConditionalSubstitutions, structure, unstructure

    package = imported(tmp_path / "p")
    name = write_bracket(package, "A", {"Weight": (500, 900)})

    async def elsewhere():
        backend = getFileSystemBackend(package)
        try:
            subs = unstructure(await backend.getConditionalSubstitutions())
            for rule in subs["rules"]:
                if rule["substitutions"].get("A") == name:
                    rule["conditionSets"] = [{"conditions": [{"name": "Width", "minValue": 0, "maxValue": 50}]}]
            await backend.putConditionalSubstitutions(structure(subs, ConditionalSubstitutions))
        finally:
            await backend.aclose()

    run(elsewhere())
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    assert bracket_layers(raw_glyph(out, "A")) == []
    assert raw_glyph(out, name)
    assert [p for p in report.problems if name in p and "no axis" in p], report.problems


# --- G3-6 ------------------------------------------------------------------------------


def hiveborn():
    import importlib.util

    data = pathlib.Path(__file__).parent / "data"
    spec = importlib.util.spec_from_file_location("make_hiveborn", data / "make_hiveborn.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def set_rules(package, rules):
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import ConditionalSubstitutions, structure, unstructure

    async def go():
        backend = getFileSystemBackend(package)
        try:
            subs = unstructure(await backend.getConditionalSubstitutions())
            subs["rules"] = rules
            await backend.putConditionalSubstitutions(structure(subs, ConditionalSubstitutions))
        finally:
            await backend.aclose()

    run(go())


def two_axes_project(tmp_path):
    """HiveBorn (Weight, Width) with a bracket of A (Weight ≥ 600, Width ≤
    50), exported, imported back: a project with a template; then its rule
    as the import before 44081ae made it, the axes in another order."""
    from fontra_hive import glyphsexport

    born = hiveborn().write(tmp_path / "born")
    write_bracket(born, "A", {"Weight": (600, 850), "Width": (0, 50)})
    skeleton = tmp_path / "HiveBorn.glyphs"
    run(glyphsexport.export(born, None, skeleton))
    package = imported(tmp_path / "p", source=skeleton, name="HiveBorn.glyphs")
    rules = rules_of(package)
    name = next(n for r in rules for p, n in r["substitutions"].items() if p == "A")
    wrong = copy.deepcopy(rules)
    for rule in wrong:
        if rule["substitutions"].get("A") == name:
            # Weight 600– and Width –50 read with Width first: Width 600–100, Weight 150–50.
            rule["conditionSets"] = [{"conditions": [
                {"name": "Width", "minValue": 600, "maxValue": 100},
                {"name": "Weight", "minValue": 150, "maxValue": 50},
            ]}]
    set_rules(package, wrong)
    return package, skeleton, name


def test_g3_6_a_rule_made_with_the_axes_in_another_order_keeps_the_layers(tmp_path):
    package, skeleton, name = two_axes_project(tmp_path)
    out = tmp_path / "again.glyphs"
    report = export_to(package, out)
    before = [L["attr"]["axisRules"] for L in bracket_layers(raw_glyph(skeleton, "A"))]
    after = [L["attr"]["axisRules"] for L in bracket_layers(raw_glyph(out, "A"))]
    assert after == before == [[{"min": 600}, {"max": 50}]] * len(before)
    assert [p for p in report.problems if name in p and "another order" in p], report.problems


def test_g3_6_a_range_changed_in_hive_is_written(tmp_path):
    """Refutation: a rule changed in Hive (no reading of the axes in another
    order) is written, as before."""
    package, skeleton, name = two_axes_project(tmp_path)
    rules = rules_of(package)
    for rule in rules:
        if rule["substitutions"].get("A") == name:
            rule["conditionSets"] = [{"conditions": [{"name": "Weight", "minValue": 700, "maxValue": 850}]}]
    set_rules(package, rules)
    out = tmp_path / "changed.glyphs"
    export_to(package, out)
    assert [L["attr"]["axisRules"] for L in bracket_layers(raw_glyph(out, "A"))][0] == [{"min": 700}]


def list_script():
    import importlib.util

    path = pathlib.Path(__file__).parent.parent / "scripts" / "list-g3-projects.py"
    spec = importlib.util.spec_from_file_location("list_g3_projects", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def into_repository(package, root, name):
    from fontra_hive.gitstore import GitRepoStore, Signature

    root.mkdir(parents=True, exist_ok=True)
    store = GitRepoStore.create(root / f"{name}.git")
    try:
        store.import_directory(package, message="Import", author=Signature("T", "t@example.com"))
    finally:
        store.close()


def test_g3_6_the_projects_concerned_are_listed(tmp_path, capsys):
    package, _, name = two_axes_project(tmp_path)
    into_repository(package, tmp_path / "repos", "Misread")
    into_repository(imported(tmp_path / "plain"), tmp_path / "repos", "OneAxis")
    script = list_script()
    assert script.main([str(tmp_path / "repos"), "--json", str(tmp_path / "found.json")]) == 0
    import json

    found = json.loads((tmp_path / "found.json").read_text("utf-8"))["findings"]
    assert [(f["project"], f["finding"], f["glyph"], f["kind"]) for f in found] == [("Misread", "G3-6", name, "misread")]
    assert "2 repositories read, 1 findings in 1 projects" in capsys.readouterr().out


# --- G3-7 ------------------------------------------------------------------------------


def test_g3_7_what_the_export_makes_is_never_written_twice(tmp_path):
    from fontra.backends import getFileSystemBackend

    from fontra_hive import glyphsexport, glyphssettings as gs

    born = hiveborn().write(tmp_path / "born")

    async def force():
        backend = getFileSystemBackend(born)
        try:
            sources = await backend.getSources()
            light = sources["light"]
            light.customData = dict(light.customData or {})
            light.customData[gs.CUSTOM_PARAMETERS] = [
                {"name": "Axis Location", "value": [{"Axis": "Weight", "Location": 12345}]},
                {"name": "Link Metrics With Master", "value": "bold"},
            ]
            await backend.putSources(sources)
            custom = dict(await backend.getCustomData())
            custom[gs.CUSTOM_PARAMETERS] = [{"name": "Variable Font Origin", "value": "bold"}]
            await backend.putCustomData(custom)
        finally:
            await backend.aclose()

    run(force())
    out = tmp_path / "HiveBorn.glyphs"
    report = run(glyphsexport.export(born, None, out))
    raw = glyphsdiff.load(out)
    light = next(m for m in raw["fontMaster"] if m.get("name") == "Light")
    locations = [p for p in light.get("customParameters") or [] if p.get("name") == "Axis Location"]
    assert len(locations) == 1 and "12345" not in str(locations), locations
    assert [p for p in light["customParameters"] if p.get("name") == "Link Metrics With Master"]  # the others kept
    origins = [p for p in raw.get("customParameters") or [] if p.get("name") == "Variable Font Origin"]
    assert len(origins) <= 1 and "bold" not in str(origins), origins
    said = [p for p in report.problems if "made by the export" in p]
    assert len(said) == 2, report.problems


# --- G3-10 -----------------------------------------------------------------------------


def set_feature_tags(package, tags):
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            subs = await backend.getConditionalSubstitutions()
            subs.featureTags = list(tags)
            await backend.putConditionalSubstitutions(subs)
        finally:
            await backend.aclose()

    run(go())


def ffv(path):
    return [p for p in glyphsdiff.load(path).get("customParameters") or [] if p.get("name") == "Feature for Feature Variations"]


def feature_tags_of(package):
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            return list((await backend.getConditionalSubstitutions()).featureTags)
        finally:
            await backend.aclose()

    return run(go())


def test_g3_10_the_rule_processing_goes_to_the_glyphs_file_and_comes_back(tmp_path):
    package = imported(tmp_path / "p")
    assert feature_tags_of(package) == ["rvrn"] and ffv(tmp_path / "p" / "upload") == []
    set_feature_tags(package, ["rclt"])
    out = tmp_path / "rclt.glyphs"
    export_to(package, out)
    assert ffv(out) == [{"name": "Feature for Feature Variations", "value": "rclt"}]
    again = imported(tmp_path / "again", source=out, name="HiveTest.glyphs")
    assert feature_tags_of(again) == ["rclt"]
    # Back to rvrn: the parameter goes (GlyphsApp's default).
    set_feature_tags(again, ["rvrn"])
    out2 = tmp_path / "rvrn.glyphs"
    export_to(again, out2)
    assert ffv(out2) == []
    # Unchanged: the file as it was.
    out3 = tmp_path / "same.glyphs"
    export_to(imported(tmp_path / "three", source=out, name="HiveTest.glyphs"), out3)
    assert out3.read_bytes() == out.read_bytes()


def test_g3_10_write_feature_tags():
    from types import SimpleNamespace

    from fontra_hive.glyphsexport import write_feature_tags

    subs = lambda tags, rules=("r",): SimpleNamespace(featureTags=tags, rules=list(rules))  # noqa: E731
    raw = {"customParameters": [{"name": "A", "value": 1}, {"name": "Feature for Feature Variations", "value": "rvrn"}]}
    assert write_feature_tags(raw, subs(["rclt"])) == []
    assert raw["customParameters"] == [{"name": "A", "value": 1}, {"name": "Feature for Feature Variations", "value": "rclt"}]
    write_feature_tags(raw, subs(["rvrn"]))
    assert raw["customParameters"] == [{"name": "A", "value": 1}]
    raw = {"customParameters": [{"name": "Feature for Feature Variations", "value": "rclt"}]}
    write_feature_tags(raw, subs(["rvrn"], rules=()))  # no rules: the file's
    assert raw["customParameters"] == [{"name": "Feature for Feature Variations", "value": "rclt"}]
    said = write_feature_tags({}, subs(["calt", "rclt"]))
    assert said and "calt is written" in said[0]


# --- G3-11 -----------------------------------------------------------------------------


def brace_project(tmp_path):
    """HiveBorn (Weight, Width), whose H has a brace layer at {500, 0},
    exported, imported back (a project with a template), then the brace's
    place dropped as the import before 44081ae dropped it (fontra-glyphs:
    the only brace layer of a glyph in a font of two axes)."""
    from fontra.backends import getFileSystemBackend

    from fontra_hive import glyphsexport

    born = hiveborn().write(tmp_path / "born")
    skeleton = tmp_path / "HiveBorn.glyphs"
    run(glyphsexport.export(born, None, skeleton))
    package = imported(tmp_path / "p", source=skeleton, name="HiveBorn.glyphs")

    async def lose_place():
        backend = getFileSystemBackend(package)
        try:
            glyph = await backend.getGlyph("H")
            lost = [s for s in glyph.sources if s.location and s.locationBase is None]
            assert len(lost) == 1, glyph.sources
            lost[0].location = {}
            # H drawn since (so the export writes it, not the template's H).
            master = next(s for s in glyph.sources if s.locationBase is not None)
            glyph.layers[master.layerName].glyph.xAdvance += 10
            await backend.putGlyph("H", glyph, (await backend.getGlyphMap())["H"])
        finally:
            await backend.aclose()

    run(lose_place())
    return package, skeleton


def braces(path, name):
    return [L["attr"]["coordinates"] for L in raw_glyph(path, name)["layers"] if "coordinates" in (L.get("attr") or {})]


def test_g3_11_a_brace_layer_that_lost_its_place_gets_it_back(tmp_path):
    package, skeleton = brace_project(tmp_path)
    assert braces(skeleton, "H") == [[500, 0]]
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    assert braces(out, "H") == [[500, 0]]
    # A brace layer still, by its name too (without the correction: written
    # as a layer of the master Light, named "Light").
    names = [L.get("name") for L in raw_glyph(out, "H")["layers"] if "coordinates" in (L.get("attr") or {})]
    assert names == ["{500,0}"], names
    assert [p for p in report.problems if p.startswith("H:") and "lost its place" in p], report.problems


def test_g3_11_the_projects_concerned_are_listed(tmp_path):
    package, _ = brace_project(tmp_path)
    into_repository(package, tmp_path / "repos", "Brace")
    script = list_script()
    script.main([str(tmp_path / "repos"), "--json", str(tmp_path / "found.json")])
    import json

    found = json.loads((tmp_path / "found.json").read_text("utf-8"))["findings"]
    assert [(f["project"], f["finding"], f["glyph"]) for f in found] == [("Brace", "G3-11", "H")]
