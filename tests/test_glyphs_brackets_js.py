"""Brackets made and deleted in Hive (G3 session 1, claude/brief-g3-creer-depuis-hive.md
§ 3 and § 4.1, point 2): the GlyphsApp panel (``client/plugin/glyphsapp.js``)
in a headless browser, against the fake editor of glyphsapp_bench.py.

- the pure functions: the next free name, Glyphs 3's ``axisRules`` of a
  range, two ranges that overlap (a border shared is no overlap), the range
  typed in the panel, the bracket glyph as the import pass makes one, the
  rules without a pair, the feature of the first rule;
- *Add bracket layer*: one change of glyphs (the glyph and its place in
  the glyph map: the server places its pair in the rules, audit G3-1) and
  one undo, on the parent; ``varAlt02`` after ``varAlt01``; an empty range
  and one that overlaps refused; the designer's (``edit``): greyed for an
  observer only; a locked parent refused; a refusal of the server taken
  back;
- *Delete* (under the parent, and in the bracket's banner): the glyph and
  its sources, one change of glyphs, one undo on the parent; a locked
  bracket refused;
- *Change the range*: a change of the bracket's info (its glyph); refuses a
  range that overlaps another bracket.

What the server does with these changes (the rules, the list of glyphs not
exported, the first rule's feature) is tested through its own handler:
test_g3corr_brackets_sync.py.

Skipped without Playwright or Chromium."""

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import (  # noqa: E402
    BRACKET,
    DESIGNER,
    HIVETEST,
    REPLACEMENT,
    SKIP,
    STATUS,
    browser_page,
    font_now,
    open_panel,
    select,
    settle,
)

PANEL = "hive-glyphsapp-panel"
LAYER_ID = "com.glyphsapp.layer.layerId"
WEIGHT = [{"name": "Weight", "tag": "wght", "min": 300, "default": 300, "max": 900}]
TWO = WEIGHT + [{"name": "Width", "tag": "wdth", "min": 50, "default": 100, "max": 200}]


def drawn(width):
    return {
        "xAdvance": width,
        "path": {"coordinates": [0, 0, width, 0, width, 700], "pointTypes": [0, 0, 0], "contourInfo": [{"endPoint": 2, "isClosed": True}]},
        "components": [],
        "anchors": [],
        "guidelines": [],
    }


def with_layers(font):
    """HiveTest of the bench, each source of each glyph with a layer."""
    font = copy.deepcopy(font)
    for glyph in font["glyphs"].values():
        for source in glyph["sources"]:
            glyph["layers"][source["layerName"]] = {
                "glyph": drawn(500 if source["layerName"] == "light" else 600),
                "customData": {},
            }
    return font


FONT = with_layers(HIVETEST)


@pytest.fixture(scope="module")
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        page.evaluate("async () => { window.G = await import('./glyphsapp.js'); }")
        yield page
        assert not page.errors, page.errors
        browser.close()


def js(page, expression, *args):
    return page.evaluate(f"(args) => {{ const G = window.G; return ({expression}); }}", list(args))


def state(page, key):
    return page.evaluate(f"() => JSON.parse(JSON.stringify(window.state.{key}))")


def problem(page):
    return page.locator(f"{PANEL} .error").inner_text()


def add(page, values):
    """Type a range into the new bracket's fields (``{(axis, end): text}``)
    and click *Add bracket layer*."""
    for (axis, end), text in values.items():
        page.locator(f"{PANEL} .new-range input[data-axis='{axis}'][data-end='{end}']").fill(text)
    page.locator(f"{PANEL} button.add-bracket").click()
    settle(page)


# --- what the panel needs of Fontra ---------------------------------------------------


def test_fontras_font_controller_has_what_add_and_delete_use():
    """The panel makes and deletes a glyph as FontController.newGlyph and
    deleteGlyph do (glyphsapp.js, canChangeGlyphs): if Fontra renames these,
    this test says it, and the panel refuses in words instead of breaking."""
    fontra = pytest.importorskip("fontra")
    folder = pathlib.Path(fontra.__file__).parent / "client" / "js"
    bundles = sorted(folder.glob("fontra-core.*.js"))
    if not bundles:
        pytest.skip("Fontra's client is not built")
    text = "\n".join(b.read_text("utf-8", errors="replace") for b in bundles)
    for needed in (
        "_glyphsPromiseCache",
        "_glyphsPromiseCacheChanged",
        "makeVariableGlyphController",
        "pushUndoRecordForGlyph",
        "glyphChanged",
        "applyChange",
        "editFinal",
        "findGlyphsThatUseGlyph",
    ):
        assert needed in text, f"Fontra's FontController changed: no {needed!r} (glyphsapp.js)"


def test_without_them_the_panel_says_so(page):
    open_panel(page, font=FONT, selected="A")
    page.evaluate("() => { delete window.editor.fontController.makeVariableGlyphController; }")
    add(page, {("Weight", "min"): "500"})
    assert problem(page) == "Not made: this version of Fontra cannot make a glyph from this panel."
    assert state(page, "finals") == []


# --- pure functions -----------------------------------------------------------------


def test_the_next_free_name(page):
    name = "G.nextReplacementName('A', args[0])"
    assert js(page, name, []) == "A.BRACKET.varAlt01"
    assert js(page, name, ["A", "A.BRACKET.varAlt01"]) == "A.BRACKET.varAlt02"
    # The first free: what the import numbers them once exported and read back.
    assert js(page, name, ["A.BRACKET.varAlt02"]) == "A.BRACKET.varAlt01"


def test_glyphs_3_axis_rules_of_a_range(page):
    rules = "G.axisRulesOf(args[0], args[1])"
    assert js(page, rules, {"Weight": [600, 900]}, WEIGHT) == [{"min": 600}]  # HiveTest's
    assert js(page, rules, {"Weight": [300, 600]}, WEIGHT) == [{"max": 600}]
    assert js(page, rules, {"Weight": [400, 600]}, WEIGHT) == [{"min": 400, "max": 600}]
    assert js(page, rules, {"Width": [50, 75]}, TWO) == [{}, {"max": 75}]
    assert js(page, rules, {"Weight": [600, 900]}, TWO) == [{"min": 600}]


def test_two_ranges_overlap_beyond_a_border(page):
    overlap = "G.boxesOverlap(args[0], args[1], args[2])"
    assert js(page, overlap, {"Weight": [600, 900]}, {"Weight": [300, 600]}, WEIGHT) is False
    assert js(page, overlap, {"Weight": [500, 900]}, {"Weight": [300, 600]}, WEIGHT) is True
    assert js(page, overlap, {"Weight": [600, 900]}, {"Weight": [700, 800]}, WEIGHT) is True
    # Another axis: apart on Width, so apart.
    assert js(page, overlap, {"Weight": [600, 900], "Width": [50, 75]}, {"Width": [100, 200]}, TWO) is False
    # An axis a range does not narrow is the whole axis.
    assert js(page, overlap, {"Weight": [600, 900]}, {"Width": [100, 200]}, TWO) is True


def test_the_range_typed_in_the_panel(page):
    range_ = "G.rangeFrom(args[0], args[1])"
    assert js(page, range_, {"Weight": ["600", ""]}, WEIGHT) == {"box": {"Weight": [600, 900]}}
    assert js(page, range_, {"Weight": ["", "450"]}, WEIGHT) == {"box": {"Weight": [300, 450]}}
    assert js(page, range_, {"Weight": ["", ""]}, WEIGHT) == {"problem": "A bracket needs a range narrower than the whole axis."}
    assert js(page, range_, {"Weight": ["700", "500"]}, WEIGHT) == {"problem": "Weight: from 300 to 900, the lower first."}
    assert js(page, range_, {"Weight": ["600", "600"]}, WEIGHT) == {"problem": "Weight: the range is empty, from 600 to 600."}
    assert js(page, range_, {"Weight": ["200", ""]}, WEIGHT) == {"problem": "Weight: from 300 to 900, the lower first."}
    problem = "G.rangeProblem('dollar', args[0], args[1], args[2])"
    others = [{"name": REPLACEMENT, "box": {"Weight": [600, 900]}}]
    assert js(page, problem, {"Weight": [700, 900]}, others, WEIGHT) == "It overlaps dollar [600] (Weight 600–900)."
    assert js(page, problem, {"Weight": [300, 600]}, others, WEIGHT) is None


def test_the_bracket_glyph_is_what_the_import_makes(page):
    parent = FONT["glyphs"]["n"]  # Purple on both sources
    sources = {"light": {"name": "Light"}, "support": {"name": "Support", "isSparse": True}, "bold": {"name": "Bold"}}
    ids = iter(["ID-LIGHT", "ID-BOLD"])
    made = page.evaluate(
        """([parent, sources, ids]) => {
             let i = 0;
             return window.G.bracketGlyph("n.BRACKET.varAlt01", "n", parent, sources, {Weight: [600, 900]},
               [{name: "Weight", tag: "wght", min: 300, default: 300, max: 900}], () => ids[i++]);
           }""",
        [parent, sources, list(ids)],
    )
    glyph = made["glyph"]
    assert glyph["name"] == "n.BRACKET.varAlt01"
    # One source per master (the sparse one is no master), explicit, named by
    # its Glyphs layer id, the parent's color kept (as the import does).
    assert glyph["sources"] == [
        {"name": "", "layerName": "ID-LIGHT", "location": {}, "locationBase": "light", "inactive": False, "customData": {STATUS: 1}},
        {"name": "", "layerName": "ID-BOLD", "location": {}, "locationBase": "bold", "inactive": False, "customData": {STATUS: 1}},
    ]
    assert glyph["layers"]["ID-LIGHT"] == {"glyph": parent["layers"]["light"]["glyph"], "customData": {LAYER_ID: "ID-LIGHT"}}
    assert glyph["layers"]["ID-BOLD"]["glyph"]["xAdvance"] == 600
    assert glyph["customData"] == {
        BRACKET: {"parent": "n", "axisRules": [{"min": 600}], "axes": ["Weight"], "layers": [], "implicit": []}
    }
    # A parent with no drawing at all: nothing to copy (g3-s5c: a master it has no source at is filled).
    nothing = page.evaluate(
        """(parent) => window.G.bracketGlyph("x.BRACKET.varAlt01", "x", {...parent, layers: {}}, {light: {}}, {Weight: [600, 900]},
             [{name: "Weight", tag: "wght", min: 300, default: 300, max: 900}], () => "ID")""",
        parent,
    )
    assert nothing == {"problem": "x has no drawing (no source with a layer) to copy."}
    layerId = js(page, "G.newLayerId()")
    assert layerId == layerId.upper() and len(layerId) == 36 and layerId.count("-") == 4
    assert js(page, "G.newLayerId() !== G.newLayerId()") is True


def test_the_rules_without_a_pair_and_the_first_feature(page):
    rules = [
        {"name": "BRACKET.Weight_600_900", "conditionSets": [], "substitutions": {"dollar": REPLACEMENT, "A": "A.BRACKET.varAlt01"}},
        {"name": "BRACKET.Weight_300_400", "conditionSets": [], "substitutions": {"dollar": "dollar.BRACKET.varAlt02"}},
    ]
    after = js(page, "G.rulesWithout(args[0], 'dollar', args[1])", rules, REPLACEMENT)
    assert [r["substitutions"] for r in after] == [{"A": "A.BRACKET.varAlt01"}, {"dollar": "dollar.BRACKET.varAlt02"}]
    after = js(page, "G.rulesWithout(args[0], 'dollar', 'dollar.BRACKET.varAlt02')", rules)
    assert [r["name"] for r in after] == ["BRACKET.Weight_600_900"]  # left with no pair: gone
    assert js(page, "G.bracketFeatureTags(args[0])", []) == ["rvrn"]
    assert js(page, "G.bracketFeatureTags(args[0])", [{"name": "Feature for Feature Variations", "value": "rclt"}]) == ["rclt"]
    assert js(page, "G.bracketFeatureTags(args[0])", [{"name": "Feature for Feature Variations", "value": "rclt", "disabled": True}]) == ["rvrn"]


# --- the panel: Add bracket layer -------------------------------------------------------


GLYPHS_ONLY = [("glyphs", "=", "A.BRACKET.varAlt01"), ("glyphMap", "=", "A.BRACKET.varAlt01")]


def test_add_bracket_layer_is_one_change_of_glyphs_and_one_undo(page):
    open_panel(page, font=FONT, selected="A")
    assert page.locator(f"{PANEL} button.add-bracket").count() == 1
    add(page, {("Weight", "min"): "500"})
    assert problem(page) == ""
    font = font_now(page)
    name = "A.BRACKET.varAlt01"
    glyph = font["glyphs"][name]
    assert [s["locationBase"] for s in glyph["sources"]] == ["light", "bold"]
    assert all(s["layerName"] in glyph["layers"] for s in glyph["sources"])
    assert [glyph["layers"][s["layerName"]]["glyph"]["xAdvance"] for s in glyph["sources"]] == [500, 600]
    assert glyph["customData"][BRACKET] == {
        "parent": "A", "axisRules": [{"min": 500}], "axes": ["Weight"], "layers": [], "implicit": []
    }
    finals = state(page, "finals")
    assert len(finals) == 1, finals  # one change for the server
    paths = [(c["p"][0], c["f"], c["a"][0]) for c in finals[0]["change"]["c"]]
    assert paths == GLYPHS_ONLY  # no rule, no list: the server's
    rollback = [(c["p"][0], c["f"], c["a"][0]) for c in finals[0]["rollback"]["c"]]
    assert rollback == [("glyphs", "d", name), ("glyphMap", "d", name)]
    assert [r["name"] for r in font["rules"]] == ["BRACKET.Weight_600_900"]  # the panel left them
    undo = state(page, "undo")
    assert [(u["glyphName"], u["label"]) for u in undo] == [("A", f"add {name}")]  # one undo, on the parent
    rows = page.locator(f"{PANEL} .bracket .label").all_inner_texts()
    assert rows == ["A [500] · Weight 500–900"]  # its range, from its info until the server's rule

    assert page.evaluate("() => window.undo('A')") == f"add {name}"
    font = font_now(page)
    assert name not in font["glyphs"]
    assert page.locator(f"{PANEL} .bracket").count() == 0


def test_the_next_bracket_is_varalt02_and_an_overlap_is_refused(page):
    open_panel(page, font=FONT, selected="dollar")
    add(page, {("Weight", "min"): "700"})
    assert problem(page) == "It overlaps dollar [600] (Weight 600–900)."
    assert state(page, "finals") == []
    add(page, {("Weight", "min"): "", ("Weight", "max"): "600"})
    assert problem(page) == ""
    font = font_now(page)
    assert "dollar.BRACKET.varAlt02" in font["glyphs"]
    assert font["glyphs"]["dollar.BRACKET.varAlt02"]["customData"][BRACKET]["axisRules"] == [{"max": 600}]
    rows = page.locator(f"{PANEL} .bracket .label").all_inner_texts()
    assert rows == ["dollar [600] · Weight 600–900", "dollar [wg‹600] · Weight 300–600"]


def test_an_empty_range_is_refused(page):
    open_panel(page, font=FONT, selected="A")
    add(page, {})
    assert problem(page) == "A bracket needs a range narrower than the whole axis."
    add(page, {("Weight", "min"): "600", ("Weight", "max"): "600"})
    assert problem(page) == "Weight: the range is empty, from 600 to 600."
    assert state(page, "finals") == [] and state(page, "undo") == []


def test_a_parent_not_exported_sends_its_glyph_alone_too(page):
    open_panel(page, font=FONT, selected="H.draft")
    add(page, {("Weight", "min"): "600"})
    font = font_now(page)
    assert "H.draft.BRACKET.varAlt01" in font["glyphs"]
    paths = [(c["p"][0], c["a"][0]) for c in state(page, "finals")[0]["change"]["c"]]
    assert paths == [("glyphs", "H.draft.BRACKET.varAlt01"), ("glyphMap", "H.draft.BRACKET.varAlt01")]
    assert font["customData"][SKIP] == ["H.draft"]  # the server adds the bracket


def test_the_designer_may_an_observer_may_not(page):
    open_panel(page, font=FONT, capabilities=DESIGNER, selected="dollar")
    assert not page.locator(f"{PANEL} button.add-bracket").is_disabled()
    assert not page.locator(f"{PANEL} button.delete-bracket").is_disabled()
    open_panel(page, font=FONT, capabilities=["read", "comment"], selected="dollar")
    assert page.locator(f"{PANEL} button.add-bracket").is_disabled()
    assert page.locator(f"{PANEL} button.delete-bracket").is_disabled()
    select(page, REPLACEMENT)
    assert page.locator(f"{PANEL} button.delete-bracket").is_disabled()
    assert page.locator(f"{PANEL} button.apply-range").is_disabled()


def test_a_locked_glyph_is_left_alone(page):
    font = copy.deepcopy(FONT)
    font["glyphs"]["A"]["customData"]["fontra.glyph.locked"] = True
    font["glyphs"][REPLACEMENT]["customData"]["fontra.glyph.locked"] = True
    open_panel(page, font=font, selected="A")
    add(page, {("Weight", "min"): "600"})
    assert problem(page) == "Not made: A is locked."
    select(page, "dollar")
    page.locator(f"{PANEL} button.delete-bracket[data-glyph='{REPLACEMENT}']").click()
    settle(page)
    assert problem(page) == f"Not deleted: {REPLACEMENT} is locked."
    assert state(page, "finals") == []


def test_a_refusal_of_the_server_is_taken_back(page):
    open_panel(page, font=FONT, selected="A")
    page.evaluate("() => { window.state.refuse = 'Read only: your role cannot change this font.'; }")
    add(page, {("Weight", "min"): "600"})
    assert problem(page) == "Not changed: Read only: your role cannot change this font."
    font = font_now(page)
    assert "A.BRACKET.varAlt01" not in font["glyphs"]
    assert state(page, "undo") == []


def test_a_bracket_glyph_offers_no_bracket_of_its_own(page):
    open_panel(page, font=FONT, selected=REPLACEMENT)
    assert page.locator(f"{PANEL} button.add-bracket").count() == 0
    assert page.locator(f"{PANEL} .banner button.delete-bracket").count() == 1


# --- the panel: Delete ------------------------------------------------------------------


def test_delete_under_the_parent(page):
    open_panel(page, font=FONT, selected="dollar")
    page.locator(f"{PANEL} button.delete-bracket[data-glyph='{REPLACEMENT}']").click()
    settle(page)
    font = font_now(page)
    assert REPLACEMENT not in font["glyphs"]
    finals = state(page, "finals")
    assert len(finals) == 1
    paths = [(c["p"][0], c["f"], c["a"][0]) for c in finals[0]["change"]["c"]]
    assert paths == [("glyphs", "d", REPLACEMENT), ("glyphMap", "d", REPLACEMENT)]  # the rule: the server's
    assert [(u["glyphName"], u["label"]) for u in state(page, "undo")] == [("dollar", f"delete {REPLACEMENT}")]
    page.evaluate("() => window.undo('dollar')")
    font = font_now(page)
    assert font["glyphs"][REPLACEMENT]["customData"][BRACKET]["parent"] == "dollar"


def test_delete_in_the_banner_goes_back_to_the_parent(page):
    open_panel(page, font=FONT, selected=REPLACEMENT)
    page.locator(f"{PANEL} .banner button.delete-bracket").click()
    settle(page)
    assert state(page, "opened") == ["dollar"]
    assert REPLACEMENT not in font_now(page)["glyphs"]
    assert [u["glyphName"] for u in state(page, "undo")] == ["dollar"]


def test_change_the_range_is_a_change_of_the_glyph_and_refuses_an_overlap(page):
    font = copy.deepcopy(FONT)
    second = "dollar.BRACKET.varAlt02"
    font["glyphs"][second] = copy.deepcopy(font["glyphs"][REPLACEMENT])
    font["glyphs"][second]["name"] = second
    font["rules"].append(
        {"name": "BRACKET.Weight_300_400", "conditionSets": [{"conditions": [{"name": "Weight", "minValue": 300, "maxValue": 400}]}],
         "substitutions": {"dollar": second}}
    )
    open_panel(page, font=font, selected=REPLACEMENT)
    page.locator(f"{PANEL} .banner input[data-end='min']").fill("350")
    page.locator(f"{PANEL} button.apply-range").click()
    settle(page)
    assert problem(page) == "It overlaps dollar [wg‹400] (Weight 300–400)."
    assert state(page, "glyphEdits") == []
    page.locator(f"{PANEL} .banner input[data-end='min']").fill("400")
    page.locator(f"{PANEL} button.apply-range").click()
    settle(page)
    assert problem(page) == ""
    assert state(page, "glyphEdits") == [{"name": REPLACEMENT, "label": f"range of {REPLACEMENT}"}]
    info = font_now(page)["glyphs"][REPLACEMENT]["customData"][BRACKET]
    assert info["axisRules"] == [{"min": 400}] and info["axes"] == ["Weight"]
    assert font_now(page)["rules"][0]["conditionSets"][0]["conditions"][0]["minValue"] == 600  # the server's


def test_a_parent_not_exported_has_its_range_too(page):
    font = copy.deepcopy(FONT)
    font["customData"][SKIP] = ["H.draft", "dollar", REPLACEMENT]
    font["rules"] = []
    open_panel(page, font=font, selected=REPLACEMENT)
    assert page.locator(f"{PANEL} button.apply-range").count() == 1
    assert "is not exported" in page.locator(f"{PANEL} .banner").inner_text()
