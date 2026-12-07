"""G1-4 (security audit of G1, 7 Dec 2026): a replacement glyph of bracket
layers, forged or duplicated in Hive, wrote over another glyph at the export
to Glyphs. The audit's proof, turned round.

``to_glyphs_glyph`` believed the bracket info of any glyph
``*.BRACKET.*``: ``zz.BRACKET.varAlt01`` naming ``A`` as its parent and
``A``'s Light master as its layer put the drawing of ``I`` into ``A``;
``layers: ["x"]`` made the export fail. Now a replacement is believed only
when its name is ``<parent>.BRACKET.varAltNN`` for a glyph of the font, its
info is what the import pass writes, and its layers go to free places of
the parent (no source of it, no layer another replacement takes). Otherwise
it is written as a glyph of its own, and the report says so (``problems``,
in the Download panel's summary)."""

import copy

import pytest

from conftest import run
from fontra_hive import glyphsexport, glyphsimport as gi

from test_glyphs_export import HIVETEST, LIGHT, export_to, imported, needs_glyphs
from test_glyphs_import import DOLLAR_ALT

def put(package, name, glyph):
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            await backend.putGlyph(name, glyph, [])
        finally:
            await backend.aclose()

    run(go())


def get(package, name):
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            return await backend.getGlyph(name)
        finally:
            await backend.aclose()

    return run(go())


def forge(package, info, name="zz.BRACKET.varAlt01", drawing_from="I"):
    from fontra.core.classes import GlyphSource, VariableGlyph

    source = get(package, drawing_from)
    layer = source.layers[source.sources[0].layerName]
    glyph = VariableGlyph(
        name=name,
        sources=[GlyphSource(name="", layerName="forged", locationBase=LIGHT)],
        layers={"forged": copy.deepcopy(layer)},
        customData={gi.BRACKET: info},
    )
    put(package, name, glyph)


def glyph_in(font, name):
    return next(g for g in font["glyphs"] if g["glyphname"] == name)


def shapes(font, name, layerId):
    g = glyph_in(font, name)
    return next(L for L in g["layers"] if L["layerId"] == layerId).get("shapes")


ONTO_A = {
    "parent": "A",
    "layers": [
        {"layerName": "forged", "parentLayerName": LIGHT, "layerId": LIGHT, "name": "", "master": LIGHT}
    ],
    "implicit": [],
}


def test_a_forged_replacement_leaves_its_parent_alone(tmp_path):
    needs_glyphs()
    import glyphsdiff

    for case, (name, info) in {
        "named for another parent": ("zz.BRACKET.varAlt01", ONTO_A),
        "onto a master of its parent": ("A.BRACKET.varAlt01", ONTO_A),
    }.items():
        package = imported(tmp_path / case)
        forge(package, info, name=name)
        out = tmp_path / f"{case}.glyphs"
        report = export_to(package, out)
        exported, original = glyphsdiff.load(out), glyphsdiff.load(HIVETEST)
        assert shapes(exported, "A", LIGHT) == shapes(original, "A", LIGHT), case
        # A glyph of its own (or one fontra-glyphs refuses, also said).
        assert name in report.added or any(r.startswith(name + ":") for r in report.refused)
        assert any(p.startswith(name + ":") for p in report.problems), report.problems
        assert "problem" in report.summary()


@pytest.mark.parametrize(
    "info",
    [
        {"parent": "A", "layers": ["x"]},
        {"parent": "A", "layers": "x"},
        {"parent": "A", "layers": [{"layerName": "forged"}]},
        {"parent": "A", "layers": [], "implicit": "forged"},
        {"parent": ["A"], "layers": []},
    ],
)
def test_bracket_info_not_made_by_the_import_is_reported_not_fatal(tmp_path, info):
    needs_glyphs()
    import glyphsdiff

    package = imported(tmp_path / "imp")
    forge(package, info, name="A.BRACKET.varAlt01")
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)  # no exception
    assert report.problems and "A.BRACKET.varAlt01" in report.summary()
    exported, original = glyphsdiff.load(out), glyphsdiff.load(HIVETEST)
    assert glyph_in(exported, "A") == glyph_in(original, "A")


def test_two_identical_replacements_give_one_set_of_bracket_layers(tmp_path):
    needs_glyphs()
    import glyphsdiff

    package = imported(tmp_path / "imp")
    twin = get(package, DOLLAR_ALT)
    put(package, "dollar.BRACKET.varAlt02", copy.deepcopy(twin))
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    exported, original = glyphsdiff.load(out), glyphsdiff.load(HIVETEST)
    assert len(glyph_in(exported, "dollar")["layers"]) == len(glyph_in(original, "dollar")["layers"])
    assert glyph_in(exported, "dollar")["layers"] == glyph_in(original, "dollar")["layers"]
    assert any(p.startswith("dollar.BRACKET.varAlt02:") for p in report.problems)


def test_the_import_s_replacements_are_still_believed(tmp_path):
    needs_glyphs()
    package = imported(tmp_path / "imp")
    out = tmp_path / "out.glyphs"
    report = export_to(package, out)
    assert report.problems == [] and report.summary() == "Glyphs: nothing changed"
    assert out.read_bytes() == HIVETEST.read_bytes()


def test_the_rules_of_a_believable_replacement():
    from types import SimpleNamespace

    def glyph(name, info=None, sources=("M1",), layers=None):
        return SimpleNamespace(
            name=name,
            customData={gi.BRACKET: info} if info is not None else {},
            sources=[SimpleNamespace(layerName=s) for s in sources],
            layers=layers if layers is not None else {s: SimpleNamespace(customData={}) for s in sources},
        )

    names = {"A", "A.BRACKET.varAlt01", "B"}
    assert glyphsexport.replacement_parent("A.BRACKET.varAlt01", {"parent": "A"}, names) == "A"
    assert glyphsexport.replacement_parent("A.BRACKET.varAlt01", {"parent": "B"}, names) is None
    assert glyphsexport.replacement_parent("A.BRACKET.x", {"parent": "A"}, names) is None
    assert glyphsexport.replacement_parent("C.BRACKET.varAlt01", {"parent": "C"}, names) is None
    assert glyphsexport.replacement_parent("A.BRACKET.varAlt01", "A", names) is None

    entry = {"layerName": "L", "parentLayerName": "M1^[600]", "layerId": "ID1", "name": "[600]"}
    good = glyph("A.BRACKET.varAlt01", {"parent": "A", "layers": [entry], "implicit": []})
    parent = glyph("A")
    problems = []
    assert glyphsexport.accept_replacements(parent, [(good.name, good)], {"M1"}, problems) == [
        (good.name, good)
    ]
    assert problems == []
    for bad in (
        {**entry, "parentLayerName": "M1"},  # a source of the parent
        {**entry, "parentLayerName": "M2^[600]"},  # not a master of the template
        {**entry, "parentLayerName": "M1^background"},
        {**entry, "parentLayerName": "M1^x/background"},
        {**entry, "layerId": 3},
    ):
        g = glyph("A.BRACKET.varAlt01", {"parent": "A", "layers": [bad], "implicit": []})
        problems = []
        assert glyphsexport.accept_replacements(parent, [(g.name, g)], {"M1"}, problems) == []
        assert len(problems) == 1
    # A layer of the parent there already, or its layer id: taken.
    taken = glyph("A", layers={"M1": SimpleNamespace(customData={}), "M1^[600]": SimpleNamespace(customData={})})
    assert glyphsexport.accept_replacements(taken, [(good.name, good)], {"M1"}, []) == []
    sameId = glyph("A", layers={"M1": SimpleNamespace(customData={gi.GLYPHS_LAYER_ID: "ID1"})})
    assert glyphsexport.accept_replacements(sameId, [(good.name, good)], {"M1"}, []) == []
    # Two replacements for one place: the first by name keeps it.
    twin = glyph("A.BRACKET.varAlt02", good.customData[gi.BRACKET])
    problems = []
    kept = glyphsexport.accept_replacements(parent, [(twin.name, twin), (good.name, good)], {"M1"}, problems)
    assert kept == [(good.name, good)] and problems[0].startswith("A.BRACKET.varAlt02:")


def test_the_report_says_its_problems():
    report = glyphsexport.ExportReport(problems=["zz.BRACKET.varAlt01: written as a glyph"])
    assert report.summary() == "Glyphs: nothing changed; 1 problem: zz.BRACKET.varAlt01"
    assert report.to_json()["problems"] == report.problems
