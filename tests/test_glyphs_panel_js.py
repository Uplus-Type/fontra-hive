"""The GlyphsApp panel of the editor (``client/plugin/glyphsapp.js``, G2
session 4) in a headless browser, against a fake editor holding HiveTest
as the import makes it (glyphsapp_bench.py): the pure functions (a
bracket's label and range, the rules once a range changes, Glyphs'
notation of a value, instances, parameters), then the panel: *Export*
(a font setting, D12: greyed without *Font settings*), the color of all
the sources, *Other Glyphs color…*, the brackets under their parent and
the banner of a bracket glyph, its range changed, the notice of the
canvas, and with no glyph the font's instances and parameters, the
default master and D16. Skipped without Playwright or Chromium."""

import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import (  # noqa: E402
    BRACKET,
    DEFINITIONS,
    DESIGNER,
    INSTANCES,
    PARAMETERS,
    REPLACEMENT,
    SKIP,
    STATUS,
    browser_page,
    font_now,
    hivetest,
    open_panel,
    select,
    settle,
)

PANEL = "hive-glyphsapp-panel"


@pytest.fixture(scope="module")
def page():
    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        page.evaluate("async () => { window.G = await import('./glyphsapp.js'); }")
        yield page
        assert not page.errors, page.errors
        browser.close()


# --- pure functions -----------------------------------------------------------------

WEIGHT = [{"name": "Weight", "tag": "wght", "min": 300, "default": 300, "max": 900}]
TWO = WEIGHT + [{"name": "Width", "tag": "wdth", "min": 50, "default": 100, "max": 200}]


def js(page, expression, *args):
    return page.evaluate(f"(args) => {{ const G = window.G; return ({expression}); }}", list(args))


def test_the_label_of_a_bracket_as_glyphs_names_its_layers(page):
    label = "G.bracketLabel(args[0], args[1])"
    assert js(page, label, {"Weight": [600, 900]}, WEIGHT) == "[600]"
    assert js(page, label, {"Weight": [300, 600]}, WEIGHT) == "[wg‹600]"
    assert js(page, label, {"Weight": [400, 600]}, WEIGHT) == "[400‹wg‹600]"
    # Two axes: Glyphs 3's form, even with a lower bound only.
    assert js(page, label, {"Weight": [600, 900]}, TWO) == "[600‹wg]"
    assert js(page, label, {"Weight": [600, 900], "Width": [50, 75]}, TWO) == "[600‹wg, wd‹75]"
    assert js(page, "G.bracketRange(args[0], args[1])", {"Weight": [600, 900], "Width": [50, 75]}, TWO) == (
        "Weight 600–900; Width 50–75"
    )


def test_the_box_of_a_rule_and_of_the_imports_record(page):
    conditions = [{"name": "Weight", "minValue": 600, "maxValue": None}, {"name": "Width", "minValue": 50, "maxValue": 200}]
    assert js(page, "G.ruleBox(args[0], args[1])", conditions, TWO) == {"Weight": [600, 900]}
    assert js(page, "G.axisRulesBox(args[0], args[1])", [{"min": 600}], WEIGHT) == {"Weight": [600, 900]}
    axes = [{"name": "Weight", "tag": "wght", "minValue": 300, "defaultValue": 300, "maxValue": 700,
             "mapping": [[300, 300], [400, 600], [700, 900]]}, {"name": "Italic", "values": [0, 1], "defaultValue": 0}]
    assert js(page, "G.designAxes(args[0])", axes) == WEIGHT


def test_a_range_changed_moves_the_pair_alone(page):
    rules = [{"name": "BRACKET.Weight_600_900", "conditionSets": [{"conditions": [{"name": "Weight", "minValue": 600, "maxValue": 900}]}],
              "substitutions": {"dollar": "dollar.BRACKET.varAlt01", "cent": "cent.BRACKET.varAlt01"}}]
    moved = js(page, "G.rulesWithRange(args[0], 'dollar', 'dollar.BRACKET.varAlt01', {Weight: [700, 900]}, args[1])", rules, WEIGHT)
    assert moved == [
        {**rules[0], "substitutions": {"cent": "cent.BRACKET.varAlt01"}},
        {"name": "BRACKET.Weight_700_900", "conditionSets": [{"conditions": [{"name": "Weight", "minValue": 700, "maxValue": 900}]}],
         "substitutions": {"dollar": "dollar.BRACKET.varAlt01"}},
    ]
    # Back to 600: it joins the rule of that range; the empty one goes.
    back = js(page, "G.rulesWithRange(args[0], 'dollar', 'dollar.BRACKET.varAlt01', {Weight: [600, 900]}, args[1])", moved, WEIGHT)
    assert back == [rules[0]]


def test_glyphs_notation_of_a_value(page):
    parse = "G.parseGlyphsValue(args[0])"
    assert js(page, parse, "1") == 1
    assert js(page, parse, "(2, 3,)") == [2, 3]
    assert js(page, parse, '"Hive Test"') == "Hive Test"
    assert js(page, parse, "{wght = {300 = 300; 900 = 900;};}") == {"wght": {"300": 300, "900": 900}}
    assert js(page, parse, "()") == []
    for unreadable in ("(1, 2", "", "{a = 1}", '"open', "1 2"):
        with pytest.raises(Exception):
            js(page, parse, unreadable)
    roundtrip = "G.parseGlyphsValue(G.formatGlyphsValue(args[0]))"
    for value in (1, "Bold Italic", "12", [1, "a b"], {"wght": {"300": 300}}):
        assert js(page, roundtrip, value) == value


def test_export_lists_and_statuses(page):
    assert js(page, "G.skipListWith(args[0], ['A', 'A.alt'], false)", ["H.draft"]) == ["H.draft", "A", "A.alt"]
    assert js(page, "G.skipListWith(args[0], ['A'], true)", ["H.draft", "A"]) == ["H.draft"]
    definitions = [{"color": [0.5, 0.09, 0.79, 1], "label": "Purple", "value": 0}, {"label": "x", "value": 3}]
    assert js(page, "G.nextStatusValue(args[0])", definitions) == 4
    orange = js(page, "G.definitionsWithGlyphsColor(args[0], 1)", definitions)
    assert orange["added"] and orange["value"] == 4 and orange["definitions"][-1]["label"] == "Orange"
    purple = js(page, "G.definitionsWithGlyphsColor(args[0], 8)", definitions)
    assert (purple["added"], purple["value"]) == (False, 0)
    assert js(page, "G.misplacedStatuses(args[0])", definitions) == ["x"]
    assert js(page, "G.commonStatus(args[0])", [{"customData": {STATUS: 1}}, {"customData": {STATUS: 1}}]) == 1
    assert js(page, "G.commonStatus(args[0])", [{"customData": {STATUS: 1}}, {"customData": {}}]) is None


def test_instances_and_parameters(page):
    sources = {"b": {"name": "Bold", "location": {"Weight": 900}}, "s": {"name": "S", "isSparse": True, "location": {}},
               "l": {"name": "Light", "location": {}}}
    axes = [{"name": "Weight", "tag": "wght", "minValue": 300, "defaultValue": 300, "maxValue": 900}]
    assert js(page, "G.instancesOfMasters(args[0], args[1])", sources, axes) == [
        {"name": "Bold", "axesValues": [900]}, {"name": "Light", "axesValues": [300]},
    ]
    moved = js(page, "G.instanceWith(args[0], 'axesValues', [700])", {"name": "R", "axesValues": [600], "instanceInterpolations": {"a": 1}})
    assert moved == {"name": "R", "axesValues": [700]}
    kept = js(page, "G.instanceWith(args[0], 'axesValues', [700])", {"axesValues": [600], "instanceInterpolations": {"a": 1}, "manualInterpolation": 1})
    assert kept["instanceInterpolations"] == {"a": 1}
    assert js(page, "G.instanceWith({name: 'R'}, 'exports', false)") == {"name": "R", "exports": 0}
    assert js(page, "G.instanceWith({name: 'R', exports: 0}, 'exports', true)") == {"name": "R"}
    assert js(page, "G.parametersWith([], -1, {name: 'Don\\'t use Production Names', value: 1})") == [
        {"name": "Don't use Production Names", "value": 1}
    ]
    for refused in ("glyphOrder", "Variable Font Origin", ""):
        with pytest.raises(Exception):
            js(page, "G.parametersWith([], -1, {name: args[0], value: 1})", refused)
    with pytest.raises(Exception):
        js(page, "G.parametersWith([{name: 'a', value: 1}, {name: 'b', value: 1}], 1, {name: 'a', value: 2})")


def test_the_lines_about_the_exported_files(page):
    answer = {"template": False, "instances": 3, "customParameters": 1,
              "files": [{"file": "HiveBorn-Italic-0.glyphs", "masters": ["Bold", "Light"], "default": "Light"},
                        {"file": "HiveBorn-Italic-1.glyphs", "masters": ["Light Italic"], "default": "Light Italic"}]}
    notes = js(page, "G.fileNotes(args[0])", answer)
    assert notes == [
        "Default master: Light. It is not the first master of HiveBorn-Italic-0.glyphs; the file says it with Variable Font Origin.",
        "This font has 3 instances and 1 custom parameter of Glyphs. They go into its .glyphs, not into the fonts of the Download (TTF, WOFF2), which are built from the font itself.",
    ]
    # With its Glyphs source, the Download's fonts are built from the .glyphs.
    assert js(page, "G.fileNotes(args[0])", {**answer, "template": True, "files": []}) == []
    assert js(page, "G.bracketNotice('dollar', {Weight: [600, 900]}, args[0])", WEIGHT) == "Beyond 600, dollar [600] is used"


def test_too_many_combinations_are_said_as_the_download_says_them(page):
    """Audit G2-1: beyond export.MAX_COMBINATIONS, the route names no file
    and says why; the panel says the server's sentence, the Download's."""
    from fontra_hive.export import TOO_MANY_COMBINATIONS

    answer = {"template": False, "files": [], "instances": None, "customParameters": 0,
              "refused": TOO_MANY_COMBINATIONS}
    assert js(page, "G.fileNotes(args[0])", answer) == [TOO_MANY_COMBINATIONS]


# --- the panel ------------------------------------------------------------------------


def text(page, selector):
    return page.locator(f"{PANEL} {selector}").all_inner_texts()


def test_the_panel_is_called_glyphsapp_with_its_own_icon(page):
    open_panel(page, selected="A")
    assert page.locator(f"{PANEL} .header").inner_text().startswith("GlyphsApp")
    assert page.evaluate("() => window.panel.iconPath") == "./glyphsapp.svg"
    assert page.evaluate("() => window.panel.identifier") == "hive-glyphsapp"


def test_export_writes_the_list_and_a_bracket_glyph_follows(page):
    open_panel(page, selected="A")
    box = page.locator(f"{PANEL} input.export")
    assert box.is_checked() and box.is_enabled()
    box.uncheck()
    settle(page)
    assert font_now(page)["customData"][SKIP] == ["H.draft", "A"]
    select(page, "dollar")
    page.locator(f"{PANEL} input.export").uncheck()
    settle(page)
    assert font_now(page)["customData"][SKIP] == ["H.draft", "A", "dollar", REPLACEMENT]
    select(page, REPLACEMENT)
    replacement = page.locator(f"{PANEL} input.export")
    assert not replacement.is_checked() and replacement.is_disabled()
    assert "follows dollar" in page.locator(f"{PANEL} section").first.inner_text()
    select(page, "dollar")
    page.locator(f"{PANEL} input.export").check()
    settle(page)
    assert font_now(page)["customData"][SKIP] == ["H.draft", "A"]


def test_export_is_greyed_without_font_settings(page):
    open_panel(page, capabilities=DESIGNER, selected="A")
    box = page.locator(f"{PANEL} input.export")
    assert box.is_disabled()
    badge = page.locator(f"{PANEL} .badge").first
    assert badge.inner_text() == "Font settings · ask a manager"
    assert "kept to some people" in badge.get_attribute("title")
    # The color is the glyph's: a designer still sets it, but not a color
    # the font has no status for (that is a font setting).
    assert page.locator(f"{PANEL} select.color").is_enabled()
    assert page.locator(f"{PANEL} select.color option[value='glyphs:1']").is_disabled()
    # Read only: nothing.
    open_panel(page, capabilities=["read", "comment"], selected="A")
    assert page.locator(f"{PANEL} input.export").is_disabled()
    assert page.locator(f"{PANEL} select.color").is_disabled()


def test_a_color_on_all_the_sources_in_one_change(page):
    open_panel(page, selected="n")
    assert page.locator(f"{PANEL} select.color option").first.inner_text() == "Purple"
    page.locator(f"{PANEL} select.color").select_option("status:0")
    settle(page)
    n = font_now(page)["glyphs"]["n"]
    assert [s["customData"][STATUS] for s in n["sources"]] == [0, 0]
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": "n", "label": "color of all sources"}]
    page.locator(f"{PANEL} select.color").select_option("none")
    settle(page)
    assert [s["customData"] for s in font_now(page)["glyphs"]["n"]["sources"]] == [{}, {}]


def test_another_glyphs_color_is_added_once(page):
    open_panel(page, selected="n")
    page.locator(f"{PANEL} select.color").select_option("glyphs:1")  # Orange
    settle(page)
    definitions = font_now(page)["customData"][DEFINITIONS]
    assert definitions[-1] == {"color": [0.99, 0.62, 0.11, 1], "label": "Orange", "value": 3}
    assert [s["customData"][STATUS] for s in font_now(page)["glyphs"]["n"]["sources"]] == [3, 3]
    select(page, "A")
    # Orange is now one of the font's statuses, no more an "other" color.
    assert page.locator(f"{PANEL} select.color option[value='glyphs:1']").count() == 0
    page.locator(f"{PANEL} select.color").select_option("status:3")
    settle(page)
    assert len(font_now(page)["customData"][DEFINITIONS]) == 4


def test_brackets_under_their_parent_and_the_banner(page):
    open_panel(page, selected="dollar")
    rows = page.locator(f"{PANEL} .bracket")
    assert rows.count() == 1
    assert rows.locator(".label").inner_text() == "dollar [600] · Weight 600–900"
    assert rows.locator(".technical").inner_text() == REPLACEMENT
    rows.click()
    settle(page)
    assert page.evaluate("() => window.state.opened") == [REPLACEMENT]
    banner = page.locator(f"{PANEL} .banner")
    assert banner.locator("div").first.inner_text() == "Bracket of dollar, used from 600 to 900"
    banner.locator("button.back").click()
    settle(page)
    assert page.evaluate("() => window.state.opened") == [REPLACEMENT, "dollar"]


def test_the_range_changed_on_the_spot(page):
    """A change of the bracket's info (its glyph): the server moves its pair
    into the rule of that range (audit G3-1, test_g3corr_brackets_sync.py)."""
    open_panel(page, selected=REPLACEMENT)
    page.locator(f"{PANEL} input[data-end='min']").fill("700")
    page.locator(f"{PANEL} button.apply-range").click()
    settle(page)
    info = font_now(page)["glyphs"][REPLACEMENT]["customData"][BRACKET]
    assert info["axisRules"] == [{"min": 700}] and info["axes"] == ["Weight"]
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": REPLACEMENT, "label": f"range of {REPLACEMENT}"}]
    # Nonsense is refused, said, not written.
    page.locator(f"{PANEL} input[data-end='min']").fill("950")
    page.locator(f"{PANEL} button.apply-range").click()
    settle(page)
    assert "Weight: from 300 to 900" in page.locator(f"{PANEL} .error").first.inner_text()
    assert font_now(page)["glyphs"][REPLACEMENT]["customData"][BRACKET]["axisRules"] == [{"min": 700}]


def test_the_range_is_the_designers_greyed_for_an_observer(page):
    open_panel(page, capabilities=DESIGNER, selected=REPLACEMENT)
    assert not page.locator(f"{PANEL} button.apply-range").is_disabled()
    open_panel(page, capabilities=["read", "comment"], selected=REPLACEMENT)
    assert page.locator(f"{PANEL} button.apply-range").is_disabled()
    assert page.locator(f"{PANEL} input[data-end='min']").is_disabled()


def test_the_notice_of_the_canvas(page):
    open_panel(page, selected="dollar")
    notice = "(location) => window.panel.noticeFor('dollar', location)"
    assert page.evaluate(notice, {"Weight": 700}) == "Beyond 600, dollar [600] is used"
    assert page.evaluate(notice, {"Weight": 500}) is None
    assert page.evaluate("() => window.panel.noticeFor('A', {Weight: 700})") is None
    # The layer draws it, upright, under the glyph.
    drawn = page.evaluate(
        """() => {
          const layer = window.editor.visualizationLayers.definitions.find((d) => d.identifier === "hive.glyphsapp.bracket-notice");
          const calls = [];
          const context = { save() {}, restore() {}, scale(x, y) { calls.push(["scale", x, y]); },
                            fillText(t) { calls.push(["text", t]); }, set fillStyle(v) {}, set font(v) {} };
          window.state.location = { Weight: 800 };
          layer.draw({ context, positionedGlyph: { glyphName: "dollar" }, parameters: {} });
          window.state.location = { Weight: 400 };
          layer.draw({ context, positionedGlyph: { glyphName: "dollar" }, parameters: {} });
          return calls;
        }"""
    )
    assert drawn == [["scale", 1, -1], ["text", "Beyond 600, dollar [600] is used"]]


def test_the_status_definitions_out_of_place_are_said(page):
    font = hivetest()
    font["customData"][DEFINITIONS] = font["customData"][DEFINITIONS][1:]  # one deleted in Font info
    open_panel(page, font=font, selected="n")
    assert "Purple, 255,200,0,255" in page.locator(f"{PANEL} .misplaced").inner_text()
    open_panel(page, selected="n")
    assert page.locator(f"{PANEL} .misplaced").count() == 0


def test_the_font_its_instances(page):
    open_panel(page, file={"template": True, "files": [], "instances": 3, "customParameters": 0})
    assert page.locator(f"{PANEL} .instance").count() == 3
    regular = page.locator(f"{PANEL} .instance[data-index='1']")
    regular.locator("input.name").fill("Medium")
    regular.locator("input.name").press("Tab")
    settle(page)
    page.locator(f"{PANEL} button.add-instance").click()
    settle(page)
    instances = font_now(page)["customData"][INSTANCES]
    assert [i["name"] for i in instances] == ["Light", "Medium", "Bold", "Instance"]
    assert instances[3] == {"name": "Instance", "axesValues": [300]}
    assert instances[1]["instanceInterpolations"] == {"L": 0.5, "B": 0.5}  # only renamed
    added = page.locator(f"{PANEL} .instance[data-index='3']")
    added.locator("input.axis").fill("750")
    added.locator("input.axis").press("Tab")
    settle(page)
    added = page.locator(f"{PANEL} .instance[data-index='3']")
    added.locator("input.exports").uncheck()
    settle(page)
    assert font_now(page)["customData"][INSTANCES][3] == {"name": "Instance", "axesValues": [750], "exports": 0}
    page.locator(f"{PANEL} .instance[data-index='3'] button.duplicate").click()
    settle(page)
    page.locator(f"{PANEL} .instance[data-index='0'] button.delete").click()
    settle(page)
    names = [i["name"] for i in font_now(page)["customData"][INSTANCES]]
    assert names == ["Medium", "Bold", "Instance", "Instance copy"]


def test_a_font_born_in_hive_has_one_instance_per_master_until_changed(page):
    font = hivetest()
    del font["customData"][INSTANCES]
    del font["customData"][PARAMETERS]
    open_panel(page, font=font, file={"template": False, "files": [], "instances": None, "customParameters": 0})
    assert "One instance per master" in page.locator(f"{PANEL} .instances").inner_text()
    assert page.locator(f"{PANEL} .instance input.name").evaluate_all("(e) => e.map((x) => x.value)") == ["Light", "Bold"]
    page.locator(f"{PANEL} .instance[data-index='1'] input.weightClass").fill("700")
    page.locator(f"{PANEL} .instance[data-index='1'] input.weightClass").press("Tab")
    settle(page)
    assert font_now(page)["customData"][INSTANCES] == [
        {"name": "Light", "axesValues": [300]}, {"name": "Bold", "axesValues": [900], "weightClass": 700},
    ]


def test_a_font_of_the_first_release_keeps_its_templates_instances(page):
    font = hivetest()
    del font["customData"][INSTANCES]
    del font["customData"][PARAMETERS]
    open_panel(page, font=font, file={"template": True, "files": [], "instances": None, "customParameters": 0})
    assert page.locator(f"{PANEL} .instance").count() == 0
    assert "Import that file again" in page.locator(f"{PANEL} .instances").inner_text()


def test_the_fonts_parameters(page):
    open_panel(page, file={"template": True, "files": [], "instances": 3, "customParameters": 0})
    new = page.locator(f"{PANEL} .parameter[data-index='-1']")
    new.locator("input.name").fill("Don't use Production Names")
    new.locator("textarea.value").fill("1")
    new.locator("button.add-parameter").click()
    settle(page)
    assert font_now(page)["customData"][PARAMETERS] == [{"name": "Don't use Production Names", "value": 1}]
    row = page.locator(f"{PANEL} .parameter[data-index='0']")
    assert row.locator("textarea.value").input_value() == "1"
    # Unreadable: said, not written.
    row.locator("textarea.value").fill("(1, 2")
    row.locator("textarea.value").press("Tab")
    settle(page)
    assert font_now(page)["customData"][PARAMETERS] == [{"name": "Don't use Production Names", "value": 1}]
    assert page.evaluate("() => window.state.edits.length") == 1
    error = page.evaluate(
        "() => [...window.panel.shadowRoot.querySelectorAll('.parameter .error')].map((e) => e.textContent).join(' ')"
    )
    assert error.startswith("Not written:")
    # A parameter the export makes is refused.
    new = page.locator(f"{PANEL} .parameter[data-index='-1']")
    new.locator("input.name").fill("glyphOrder")
    new.locator("textarea.value").fill("(a, b)")
    new.locator("button.add-parameter").click()
    settle(page)
    assert len(font_now(page)["customData"][PARAMETERS]) == 1


def test_the_font_is_greyed_without_font_settings(page):
    open_panel(page, capabilities=DESIGNER, file={"template": True, "files": [], "instances": 3, "customParameters": 0})
    assert page.locator(f"{PANEL} .instance input.name").first.is_disabled()
    assert page.locator(f"{PANEL} button.add-instance").is_disabled()
    assert page.locator(f"{PANEL} .parameter textarea").first.is_disabled()


def test_the_default_master_and_d16_in_the_panel(page):
    file = {"template": False, "instances": 2, "customParameters": 0,
            "files": [{"file": "HiveBorn-Italic-0.glyphs", "masters": ["Bold", "Light", "Light Wide"], "default": "Light"},
                      {"file": "HiveBorn-Italic-1.glyphs", "masters": ["Light Italic"], "default": "Light Italic"}]}
    open_panel(page, file=file)
    notes = page.locator(f"{PANEL} .file-note").all_inner_texts()
    assert notes[0].startswith("Default master: Light. It is not the first master of HiveBorn-Italic-0.glyphs")
    assert "not into the fonts of the Download" in notes[1]
    # The order of the masters is not the panel's business: nothing to change.
    assert page.locator(f"{PANEL} .file-note button, {PANEL} .file-note input").count() == 0
