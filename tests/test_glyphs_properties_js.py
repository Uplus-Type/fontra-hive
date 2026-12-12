"""What the GlyphsApp panel creates of a .glyphs's font level beyond G2
(G3 session 1, claude/brief-g3-creer-depuis-hive.md § 5.2, points 3 and 4):
a master's own custom parameters (in the customData of its source) and the
properties Fontra has no field for (``com.fontrahive.glyphs.properties``),
in a headless browser against the fake editor of glyphsapp_bench.py.

- the pure functions: a property written (not localized, localized, one
  Font info has a field for: its main language stays Font info's), taken
  out, its main language;
- the panel: *Custom parameters* of the font or of a master (a font
  setting: the sources), *Axis Location* refused; *Properties*: added,
  another language, changed, taken out; greyed without *Font settings*;
  a font imported before the keys existed says where its settings are.

Skipped without Playwright or Chromium."""

import copy
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import (  # noqa: E402
    DESIGNER,
    HIVETEST,
    INSTANCES,
    PARAMETERS,
    browser_page,
    font_now,
    open_panel,
    settle,
)

PANEL = "hive-glyphsapp-panel"
PROPERTIES = "com.fontrahive.glyphs.properties"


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


def js_error(page, expression, *args):
    return page.evaluate(
        f"(args) => {{ const G = window.G; try {{ {expression}; return null; }} catch (e) {{ return e.message; }} }}",
        list(args),
    )


def state(page, key):
    return page.evaluate(f"() => JSON.parse(JSON.stringify(window.state.{key}))")


# --- pure functions -----------------------------------------------------------------


def test_a_property_written(page):
    put = "G.propertiesWith(args[0], args[1], args[2], args[3], args[4])"
    # Not localized: a value.
    assert js(page, put, [], "postscriptFontName", None, "HiveTest-Light", None) == [
        {"key": "postscriptFontName", "value": "HiveTest-Light"}
    ]
    assert js(page, put, [{"key": "postscriptFontName", "value": "A"}], "postscriptFontName", None, "B", None) == [
        {"key": "postscriptFontName", "value": "B"}
    ]
    # Localized: a value per language, dflt when none is given.
    assert js(page, put, [], "familyNames", "FRA", "Essai", None) == [
        {"key": "familyNames", "values": [{"language": "FRA", "value": "Essai"}]}
    ]
    assert js(page, put, [{"key": "familyNames", "values": [{"language": "FRA", "value": "Essai"}]}], "familyNames", "", "Test", None) == [
        {"key": "familyNames", "values": [{"language": "FRA", "value": "Essai"}, {"language": "dflt", "value": "Test"}]}
    ]
    # One Font info has a field for: its other languages only, the main one Font info's.
    assert js(page, put, [], "designers", "FRA", "Jeanne", "Jane") == [
        {"key": "designers", "values": [{"language": "dflt", "value": "Jane"}, {"language": "FRA", "value": "Jeanne"}]}
    ]
    error = "G.propertiesWith(args[0], args[1], args[2], args[3], args[4])"
    assert js_error(page, error, [], "designers", "FRA", "Jeanne", "") == "Font info has no designer yet: write it there first"
    assert js_error(page, error, [], "designers", "dflt", "X", "Jane") == "The dflt value of designers is Font info's designer"
    assert js_error(page, error, [], "vendorID", None, "UPLS", None) == "vendorID is Font info's vendorID"
    assert js_error(page, error, [], " ", None, "x", None) == "A property needs a key"
    assert js_error(page, error, [], "postscriptFontName", None, "", None) == "A property needs a value"


def test_a_property_taken_out(page):
    names = [{"key": "familyNames", "values": [{"language": "dflt", "value": "T"}, {"language": "FRA", "value": "E"}]},
             {"key": "postscriptFontName", "value": "P"}]
    out = "G.propertiesWithout(args[0], args[1], args[2])"
    assert js(page, out, names, "familyNames", "FRA") == [
        {"key": "familyNames", "values": [{"language": "dflt", "value": "T"}]}, names[1]
    ]
    assert js(page, out, names, "postscriptFontName", None) == [names[0]]
    designers = [{"key": "designers", "values": [{"language": "dflt", "value": "Jane"}, {"language": "FRA", "value": "Jeanne"}]}]
    assert js(page, out, designers, "designers", "FRA") == []  # only Font info's left: nothing to keep
    assert js(page, out, designers, "designers", "dflt") == designers  # Font info's: not here
    assert js(page, "G.mainLanguage(args[0])", {"values": [{"language": "FRA"}, {"language": "ENG"}]}) == "ENG"
    assert js(page, "G.mainLanguage(args[0])", {"values": [{"language": "FRA"}]}) == "FRA"


# --- the panel: a master's custom parameters ------------------------------------------------


def parameter_at(page, index):
    return page.locator(f"{PANEL} .parameter[data-index='{index}']")


def test_the_custom_parameters_of_a_master(page):
    open_panel(page, font=HIVETEST)
    scope = page.locator(f"{PANEL} select.parameter-scope")
    assert scope.locator("option").all_inner_texts() == ["Font", "Master Light", "Master Bold"]
    scope.select_option("light")
    settle(page)
    new = parameter_at(page, -1)
    new.locator("input.name").fill("Master Icon Glyph Name")
    new.locator("textarea.value").fill("H")
    new.locator("button.add-parameter").click()
    settle(page)
    font = font_now(page)
    assert font["sources"]["light"]["customData"][PARAMETERS] == [{"name": "Master Icon Glyph Name", "value": "H"}]
    assert font["customData"][PARAMETERS] == []  # the font's untouched
    assert state(page, "edits")[-1] == {"label": "custom parameters of a master", "rootKey": "sources"}
    # Still the master's after the panel is drawn again.
    assert page.locator(f"{PANEL} select.parameter-scope").input_value() == "light"
    assert parameter_at(page, 0).locator("input.name").input_value() == "Master Icon Glyph Name"

    # Made by the export: refused.
    new = parameter_at(page, -1)
    new.locator("input.name").fill("Axis Location")
    new.locator("textarea.value").fill("({Axis = Weight; Location = 300;})")
    new.locator("button.add-parameter").click()
    settle(page)
    assert "Axis Location is written by the export itself" in new.locator(".error").inner_text()
    assert len(font_now(page)["sources"]["light"]["customData"][PARAMETERS]) == 1

    parameter_at(page, 0).locator("button.delete").click()
    settle(page)
    assert PARAMETERS not in font_now(page)["sources"]["light"]["customData"]


def test_greyed_without_font_settings(page):
    open_panel(page, font=HIVETEST, capabilities=DESIGNER)
    page.locator(f"{PANEL} select.parameter-scope").select_option("bold")
    settle(page)
    assert parameter_at(page, -1).locator("button.add-parameter").is_disabled()
    assert page.locator(f"{PANEL} .properties button.add-property").is_disabled()


# --- the panel: properties ---------------------------------------------------------------


def property_named(page, key):
    return page.locator(f"{PANEL} .property[data-key='{key}']")


def add_property(page, key, language, value):
    new = page.locator(f"{PANEL} .property[data-index='-1']")
    new.locator("input.key").fill(key)
    new.locator("input.language").fill(language)
    new.locator("input.value").fill(value)
    new.locator("button.add-property").click()
    settle(page)


def test_properties_added_changed_taken_out(page):
    font = copy.deepcopy(HIVETEST)
    font["fontInfo"] = {"designer": "Jane"}
    open_panel(page, font=font)
    add_property(page, "familyNames", "FRA", "Essai Hive")
    add_property(page, "postscriptFontName", "", "HiveTest-Light")
    assert font_now(page)["customData"][PROPERTIES] == [
        {"key": "familyNames", "values": [{"language": "FRA", "value": "Essai Hive"}]},
        {"key": "postscriptFontName", "value": "HiveTest-Light"},
    ]
    assert state(page, "edits")[-1] == {"label": "properties", "rootKey": "customData"}

    # Another language, then a value changed.
    family = property_named(page, "familyNames")
    family.locator("input.new-language").fill("DEU")
    family.locator("input.new-value").fill("Versuch")
    family.locator("button.add-language").click()
    settle(page)
    family = property_named(page, "familyNames")
    family.locator(".language[data-language='FRA'] input.value").fill("Essai")
    family.locator(".language[data-language='FRA'] input.value").press("Tab")
    settle(page)
    assert font_now(page)["customData"][PROPERTIES][0] == {
        "key": "familyNames", "values": [{"language": "FRA", "value": "Essai"}, {"language": "DEU", "value": "Versuch"}]
    }

    # Font info's own: its main language shown, not changed here.
    add_property(page, "designers", "FRA", "Jeanne")
    designers = property_named(page, "designers")
    assert designers.locator(".language[data-language='dflt'] input.value").is_disabled()
    assert designers.locator(".language[data-language='dflt'] input.value").input_value() == "Jane"
    add_property(page, "vendorID", "", "UPLS")
    assert "vendorID is Font info's vendorID" in page.locator(f"{PANEL} .property[data-index='-1'] .error").inner_text()

    # Taken out: a language, then a property.
    property_named(page, "familyNames").locator(".language[data-language='DEU'] button.delete-language").click()
    settle(page)
    property_named(page, "postscriptFontName").locator("button.delete").click()
    settle(page)
    assert font_now(page)["customData"][PROPERTIES] == [
        {"key": "familyNames", "values": [{"language": "FRA", "value": "Essai"}]},
        {"key": "designers", "values": [{"language": "dflt", "value": "Jane"}, {"language": "FRA", "value": "Jeanne"}]},
    ]


def test_a_font_imported_before_the_keys(page):
    font = copy.deepcopy(HIVETEST)
    del font["customData"][INSTANCES]
    del font["customData"][PARAMETERS]
    open_panel(page, font=font, file={"template": True, "files": [], "instances": 3, "customParameters": 0})
    note = page.locator(f"{PANEL} .properties .note").inner_text()
    assert note.startswith("As in the Glyphs file this font was imported from.")
    assert page.locator(f"{PANEL} .properties button.add-property").count() == 0


def test_feature_for_feature_variations_is_font_infos_rule_processing(page):
    """Audit G3-10: the rules' feature has one place, Font info's Rule
    processing. G3R2-3 (g3-corr5): the parameter a .glyphs had is the
    brackets' feature for the server and the export alike; the panel
    neither adds it nor takes it out nor changes it."""
    error = js_error(page, "G.parametersWith([], -1, {name: 'Feature for Feature Variations', value: 'rclt'})")
    assert "Rule processing" in error
    error = js_error(page, "G.parametersWith([{name: 'Feature for Feature Variations', value: 'rclt'}], 0, null)")
    assert "Rule processing" in error
