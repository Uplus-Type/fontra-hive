"""The merge dialog's retouches (R2d): what is taken beyond the glyph, shown
in words and field by field, then the glyphs; a block that takes nothing
folds into a line; the sentence says all that is taken; the button says
why it cannot. In a headless browser, against the fake page and server of
test_merge_dialog_js. Text written by people (a field's name, a value, a
glyph's name) is shown as text. Skipped without Playwright.

With HIVE_CAPTURES (check.sh), the three captures of the brief's §4."""

import json
import os
import pathlib

import pytest

pytest.importorskip("playwright.sync_api")

from test_merge_dialog_js import (  # noqa: E402,F401
    INTO,
    PRESETS,
    SEL,
    browser_and_url,
    calls,
    dry,
    fake,
    open_dialog,
    open_page,
    preview,
    source,
    wait_ready,
    wait_resolved,
)

FROM = "MyStuff"
BASE = "b" * 40
TRAP = '<img src=x onerror="window.trapped=1">'


def catalog(glyphs=("A", "B"), font_info=True, axes=True, trap=False):
    """What MyStuff brings: two glyphs changed (their Light source), the
    font info and the axes and sources (``font_info``, ``axes``); no
    kerning. ``trap``: a glyph whose name is HTML."""
    names = list(glyphs) + ([TRAP] if trap else [])
    cat = {
        "version": 1,
        "glyphMap": {n: [0x41 + i] if n != TRAP else [] for i, n in enumerate(names)},
        "glyphs": {},
        "units": [],
        "groups": {"kern": {"1": {}, "2": {}}},
        "fontSources": {"light": {"name": "Light", "location": {}}},
        "featureGlyphs": [],
    }
    for i, name in enumerate(names):
        cat["glyphs"][name] = {
            "codePoints": [0x41 + i] if name != TRAP else [],
            "change": "changed",
            "sources": {"light": source("Light", 0)},
            "components": [],
            "authors": ["Mei Chen"],
            "time": 1764000000 + i,
        }
        cat["units"].append({"key": ["source", name, "light"], "area": "glyphs", "glyph": name})
    if font_info:
        cat["units"].append({"key": ["fontData", "fontInfo"], "area": "fontInfo", "glyph": None})
    if axes:
        cat["units"].append({"key": ["fontData", "axes"], "area": "axesAndSources", "glyph": None})
        cat["units"].append({"key": ["fontData", "sources"], "area": "axesAndSources", "glyph": None})
    return cat


def beyond(trap=False):
    """merge-preview's beyondTheGlyph (fontdiff.py, without the detail)."""
    family = f"family name {TRAP}" if trap else "family name, version"
    return [
        {"area": "fontInfo", "domain": "fontsettings", "domainLabel": "Font settings",
         "summary": f"Font info: {family} changed"},
        {"area": "axes", "domain": "fontsettings", "domainLabel": "Font settings",
         "summary": "Axes: wght 100–900 → 200–900"},
        {"area": "sources", "domain": "fontsettings", "domainLabel": "Font settings",
         "summary": "Sources: Black added"},
        {"area": "mappings", "domain": "fontsettings", "domainLabel": "Font settings",
         "summary": "Cross-axis mapping: 1 mapping added"},
    ]


def font_diff(trap=False):
    """font-diff from where the branches met to MyStuff: field by field."""
    info_fields = [
        {"label": "family name", "before": "MyFont", "after": "MyFont Pro"},
        {"label": "version", "before": "1.0", "after": "1.1"},
    ]
    if trap:
        info_fields = [{"label": TRAP, "before": "MyFont", "after": TRAP}]
    return {
        "branch": FROM,
        "from": BASE,
        "to": "f" * 40,
        "changes": [
            {"area": "fontInfo", "domain": "fontsettings", "summary": beyond(trap)[0]["summary"],
             "fields": info_fields, "truncated": False},
            {"area": "axes", "domain": "fontsettings", "summary": "Axes: wght 100–900 → 200–900",
             "fields": [{"label": "wght range", "before": "100–900", "after": "200–900"}],
             "truncated": False},
            {"area": "sources", "domain": "fontsettings", "summary": "Sources: Black added",
             "fields": [{"label": "Black", "before": None, "after": "wght=900"}], "truncated": False},
            {"area": "mappings", "domain": "fontsettings", "summary": "Cross-axis mapping: 1 mapping added",
             "fields": [{"label": "mapping 1", "before": None, "after": "wght=900 → wdth=50"}],
             "truncated": False},
        ],
        "glyphs": [{"name": "A", "kind": "changed"}, {"name": "B", "kind": "changed"}],
        "glyphsTotal": 2,
    }


FONT_SETTINGS = [
    {"type": "area", "area": a} for a in ("fontInfo", "axesAndSources", "features", "statusDefinitions")
]
KERNING = [{"type": "area", "area": "kerning"}]


def preset(pid, name, include):
    return {"id": pid, "name": name, "scope": "hive", "version": 1,
            "selection": {"version": 1, "include": include, "exclude": [], "add": [], "remove": []},
            "files": [], "inapplicable": []}


def data_for(cat, beyond_changes, diff=None):
    data = fake(cat)
    data["withCatalog"] = preview(cat, beyondTheGlyph=beyond_changes, base=BASE, **{"from": FROM})
    data["everything"] = preview(beyondTheGlyph=beyond_changes, base=BASE, **{"from": FROM})
    data["presets"] = dict(PRESETS, presets=[
        preset("hive:kerning-only", "Kerning only", KERNING),
        preset("hive:font-settings-only", "Font settings only", FONT_SETTINGS),
    ])
    data["presetPreviews"] = {
        p["id"]: dict(p, selection=p["selection"], inapplicable=[], glyphSetsToRead=[])
        for p in data["presets"]["presets"]
    }
    if diff is not None:
        data["answers"]["GET /api/hive/projects/Mutator/font-diff"] = [[200, diff]]
    data["answers"]["POST /api/hive/projects/Mutator/merge"] = [[200, dry(3)]]
    return data


def only(page):
    page.click(".hive-merge label.mode-choice:has-text('Only')")
    page.wait_for_selector(".merge-only .only-main:not([hidden])", timeout=20000)
    wait_resolved(page)


def open_only(browser_and_url, data):
    page = open_page(browser_and_url, data)
    open_dialog(page, **{"from": FROM})
    only(page)
    return page


def sentence(page):
    return page.inner_text(".merge-only .sentence")


def why(page):
    return page.inner_text(".merge-only .why")


def choose(page, pid):
    before = page.evaluate("Number(document.querySelector('.merge-only').dataset.resolved || 0)")
    page.select_option(".merge-only .preset-menu", pid)
    wait_resolved(page, before + 1)


def wait_detail(page):
    """font-diff read: the sentence says the fields."""
    page.wait_for_function("calls.some(c => c.path.endsWith('/font-diff'))")
    page.wait_for_timeout(100)


def rows(page):
    return page.eval_on_selector_all(
        ".merge-only .beyond .area-row",
        "rs => rs.map(r => [r.dataset.area, r.className.split(' ').filter(c => c !== 'area-row').join(' '),"
        " r.querySelector('input.area-box').checked, r.querySelector('input.area-box').disabled])",
    )


def capture(page, name):
    folder = os.environ.get("HIVE_CAPTURES")
    if folder:
        pathlib.Path(folder).mkdir(parents=True, exist_ok=True)
        page.locator(".hive-merge").screenshot(path=os.path.join(folder, f"{name}.png"))


# --- Font settings only: the two blocks, the detail, the folded grid ------------------------


def test_font_settings_only(browser_and_url):
    page = open_only(browser_and_url, data_for(catalog(), beyond(), font_diff()))
    wait_detail(page)
    # The detail of the branch: from where the branches met to MyStuff.
    [asked] = calls(page, "GET", "/font-diff")
    assert asked["query"] == {"branch": FROM, "from": BASE, "to": "f" * 40}
    # Nothing chosen: both blocks open, the sentence says what MyStuff changed.
    assert sentence(page) == "Nothing taken yet: MyStuff changed 2 glyphs, font info and axes and sources"
    assert why(page) == "Nothing chosen: a preset, a rule, or glyphs in the grid."
    assert page.is_visible(".merge-only .grid")

    choose(page, "hive:font-settings-only")
    wait_ready(page)
    # The sentence says all that is taken, the fields in brackets.
    assert sentence(page) == (
        "Takes font info (family name, version) · axes and sources (wght range, Black, mapping 1)"
        " · no glyphs"
    )
    # Beyond the glyph first, an area per row: taken, its domain; the areas
    # the preset asks that MyStuff did not change, greyed.
    assert rows(page) == [
        ["fontInfo", "taken", True, False],
        ["axesAndSources", "taken", True, False],
        ["features", "unchanged", False, True],
        ["statusDefinitions", "unchanged", False, True],
    ]
    assert page.inner_text(".merge-only .area-row[data-area=features] .no-change") == "no change on MyStuff"
    assert page.inner_text(".merge-only .area-row[data-area=fontInfo] .domain") == "Font settings"
    # Two sentences, the third behind "▸ 1 more".
    lines = ".merge-only .area-row[data-area=axesAndSources] .font-summary-line"
    assert page.eval_on_selector_all(lines, "ls => ls.map(l => l.textContent)") == [
        "Axes: wght 100–900 → 200–900",
        "Sources: Black added",
    ]
    page.click(".merge-only .area-row[data-area=axesAndSources] button.font-summary-more")
    assert len(page.query_selector_all(lines)) == 3
    # The rule rows say it too.
    assert page.eval_on_selector_all(
        ".merge-only .rule small.no-change", "s => s.map(e => e.textContent)"
    ) == ["no change on MyStuff", "no change on MyStuff"]
    # The grid folds into a line; Show unfolds it.
    assert not page.is_visible(".merge-only .grid")
    assert page.inner_text(".merge-only .glyphs-head") == "2 changed glyphs, none taken · Show"
    # The detail, as in Font history: before and after, field by field.
    page.click(".merge-only .area-row[data-area=fontInfo] .area-detail-toggle")
    detail = ".merge-only .area-row[data-area=fontInfo] .area-detail"
    page.wait_for_selector(detail)
    assert page.eval_on_selector_all(
        detail + " tr", "rs => rs.map(r => [...r.children].map(c => c.textContent))"
    ) == [["", "Before", "After"], ["family name", "MyFont", "MyFont Pro"], ["version", "1.0", "1.1"]]
    assert page.inner_text(detail + " .note") == "From where MyStuff and main last met to MyStuff now."
    # The button: what it does (the title of session 4).
    assert page.inner_text(".merge-only .merge-selected") == "Merge font info and axes and sources into main"
    capture(page, "01-font-settings-only")
    page.click(".merge-only .glyphs-head button.show-block")
    assert page.is_visible(".merge-only .grid")
    assert page.inner_text(".merge-only .glyphs-head").startswith("Glyphs")
    # Its height as its content: two cells, not a frame of 340 px.
    height = page.eval_on_selector(".merge-only .grid", "g => g.getBoundingClientRect().height")
    assert height < 200
    # A box left out: the rule goes.
    page.click(".merge-only .area-row[data-area=axesAndSources] input.area-box")
    wait_resolved(page)
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.includes('no axes and sources')"
    )
    assert [r["area"] for r in page.evaluate("window.dialog.hiveOnly.state.selection.include")] == [
        "fontInfo", "features", "statusDefinitions",
    ]
    assert page.errors == []
    page.close()


# --- Kerning only on a branch that changed no kerning --------------------------------------


def test_kerning_only_on_a_branch_without_kerning(browser_and_url):
    page = open_only(browser_and_url, data_for(catalog(), beyond(), font_diff()))
    wait_detail(page)
    choose(page, "hive:kerning-only")
    page.wait_for_function(
        "document.querySelector('.merge-only .why').textContent.includes('nothing to take')"
    )
    # The button says the real reason, not a problem in red.
    assert why(page) == "MyStuff changed no kerning: nothing to take."
    assert "problem" not in page.get_attribute(".merge-only .why", "class")
    assert page.is_disabled(".merge-only .merge-selected")
    assert sentence(page) == "Nothing taken yet: MyStuff changed 2 glyphs, font info and axes and sources"
    # Kerning greyed, "no change on MyStuff"; the areas MyStuff changed, to take.
    assert rows(page) == [
        ["fontInfo", "", False, False],
        ["axesAndSources", "", False, False],
        ["kerning", "unchanged", False, True],
    ]
    assert page.inner_text(".merge-only .area-row[data-area=kerning]") == "Kerning\nno change on MyStuff"
    # No glyph taken: the grid is a line.
    assert not page.is_visible(".merge-only .grid")
    assert page.inner_text(".merge-only .glyphs-head") == "2 changed glyphs, none taken · Show"
    capture(page, "02-kerning-only-no-kerning")
    # The font info taken by its box: the sentence and the button follow.
    page.click(".merge-only .area-row[data-area=fontInfo] input.area-box")
    wait_ready(page)
    assert sentence(page) == "Takes font info (family name, version) · no glyphs · no axes and sources"
    assert page.inner_text(".merge-only .merge-selected") == "Merge font info into main"
    assert page.errors == []
    page.close()


# --- glyphs chosen: the block beyond the glyph folded ---------------------------------------


def test_glyphs_chosen_fold_the_block_beyond_the_glyph(browser_and_url):
    page = open_only(browser_and_url, data_for(catalog(), beyond(), font_diff()))
    wait_detail(page)
    before = page.evaluate("Number(document.querySelector('.merge-only').dataset.resolved || 0)")
    page.evaluate("s => window.dialog.hiveOnly.setSelection(s)", SEL(add=["A", "B"]))
    wait_resolved(page, before + 1)
    wait_ready(page)
    assert sentence(page) == "Takes 2 of 2 changed glyphs · no font info · no axes and sources"
    assert page.inner_text(".merge-only .beyond") == (
        "Beyond the glyph: Font info, Axes and sources changed, none taken · Show"
    )
    assert page.query_selector(".merge-only .beyond .area-row") is None
    assert page.is_visible(".merge-only .grid")
    assert page.inner_text(".merge-only .glyphs-head") == "Glyphs\n2 of 2 changed glyphs taken"
    capture(page, "03-glyphs-beyond-folded")
    page.click(".merge-only .beyond button.show-block")
    assert [r[0] for r in rows(page)] == ["fontInfo", "axesAndSources"]
    page.click(".merge-only .beyond button.hide-block")
    assert page.query_selector(".merge-only .beyond .area-row") is None
    assert page.errors == []
    page.close()


# --- a branch that changed glyphs only ----------------------------------------------------


def test_a_branch_of_glyphs_only_has_no_block_beyond_the_glyph(browser_and_url):
    page = open_only(browser_and_url, data_for(catalog(font_info=False, axes=False), []))
    assert page.is_hidden(".merge-only .beyond")
    assert page.query_selector(".merge-only .area-row") is None
    # Nothing beyond the glyph: no detail asked.
    page.wait_for_timeout(200)
    assert calls(page, "GET", "/font-diff") == []
    assert sentence(page) == "Nothing taken yet: MyStuff changed 2 glyphs"
    # A rule that asks for it: said.
    choose(page, "hive:font-settings-only")
    page.wait_for_selector(".merge-only .beyond .nothing-beyond")
    assert page.inner_text(".merge-only .beyond .block-title") == "Beyond the glyph"
    assert page.inner_text(".merge-only .beyond .nothing-beyond") == "MyStuff changed nothing beyond the glyph"
    assert why(page) == (
        "MyStuff changed no font info, no axes and sources, no features and no development status:"
        " nothing to take."
    )
    assert page.errors == []
    page.close()


# --- the words and the boxes, pure ----------------------------------------------------------


def test_the_sentence_the_reason_and_the_boxes(browser_and_url):
    page = open_page(browser_and_url, fake(catalog()))
    found = page.evaluate("""async () => {
      const m = await import('/merge/mergedialog.js');
      const totals = {glyphs: 3005, kerning: 60, fontInfo: 1, features: 2, glyphInfo: 1};
      const result = (glyphs, areas) => ({counts: {glyphs, changedGlyphs: 3005, areas}});
      const sel = (include = [], exclude = []) => ({version: 1, include, exclude, add: [], remove: []});
      const kern = {type: 'area', area: 'kerning'};
      return {
        many: m.selectionSentence(sel([{type: 'area', area: 'fontInfo'}]), result(0, {fontInfo: 1}), totals,
          {fields: {fontInfo: ['family name', 'version', 'designer', 'copyright', 'vendor']}, from: 'MyStuff'}),
        part: m.selectionSentence(sel([{type: 'everything'}], [kern]), result(3005, {glyphs: 3005, features: 1}), totals,
          {from: 'MyStuff'}),
        kerning: m.selectionSentence(sel([kern]), result(0, {kerning: 60}), totals, {from: 'MyStuff'}),
        nothing: m.nothingToTake(sel(), totals, 'MyStuff'),
        unchanged: m.nothingToTake(sel([{type: 'area', area: 'pluginData'}]), totals, 'MyStuff'),
        unmatched: m.nothingToTake(sel([{type: 'pattern', pattern: 'zz*'}]), totals, 'MyStuff'),
        on: m.toggleArea(sel([{type: 'area', area: 'kerning', of: 'selectedGlyphs'}], [kern]), 'kerning', true),
        onEverything: m.toggleArea(sel([{type: 'everything'}], [kern]), 'kerning', true),
        off: m.toggleArea(sel([kern]), 'kerning', false),
        offEverything: m.toggleArea(sel([{type: 'everything'}]), 'kerning', false),
        areas: ['fontInfo', 'customData', 'axes', 'mappings', 'sources', 'features',
          'conditionalSubstitutions', 'statusDefinitions', 'kerning', 'pluginData', 'glyphInfo']
          .map(a => m.mergeAreaOf(a)),
      };
    }""")
    assert found["many"] == (
        "Takes font info (family name, version, designer and 2 more) · no glyphs · no features · no kerning"
    )
    assert found["part"] == "Takes 3,005 of 3,005 changed glyphs · features · no font info · no kerning"
    assert found["kerning"] == "Takes all the kerning · no glyphs · no font info · no features"
    assert found["nothing"] == "Nothing chosen: a preset, a rule, or glyphs in the grid."
    assert found["unchanged"] == "MyStuff changed no plug-in data: nothing to take."
    assert found["unmatched"] == "Nothing on MyStuff matches what is chosen: nothing to take."
    assert found["on"] == {"version": 1, "include": [{"type": "area", "area": "kerning"}], "exclude": [], "add": [], "remove": []}
    assert found["onEverything"]["include"] == [{"type": "everything"}]
    assert found["onEverything"]["exclude"] == []
    assert found["off"]["include"] == []
    assert found["offEverything"]["exclude"] == [{"type": "area", "area": "kerning"}]
    assert found["areas"] == [
        "fontInfo", "fontInfo", "axesAndSources", "axesAndSources", "axesAndSources", "features",
        "features", "statusDefinitions", "kerning", "pluginData", "glyphInfo",
    ]
    page.close()


# --- text written by people, as text --------------------------------------------------------


def test_a_field_a_value_and_a_glyph_name_are_text(browser_and_url):
    page = open_only(browser_and_url, data_for(catalog(trap=True), beyond(trap=True), font_diff(trap=True)))
    wait_detail(page)
    choose(page, "hive:font-settings-only")
    page.click(".merge-only .area-row[data-area=fontInfo] .area-detail-toggle")
    page.wait_for_selector(".merge-only .area-row[data-area=fontInfo] .area-detail table")
    page.click(".merge-only .glyphs-head button.show-block")
    page.wait_for_selector(f".merge-only .cell[data-glyph='{TRAP}']")
    page.wait_for_timeout(300)
    assert not page.evaluate("window.trapped")
    assert page.query_selector(".merge-only img") is None
    # The field's name in the sentence, the summary, and the detail's
    # field and value: all as written.
    assert f"font info ({TRAP})" in sentence(page)
    assert page.inner_text(".merge-only .area-row[data-area=fontInfo] .font-summary-line") == (
        f"Font info: family name {TRAP} changed"
    )
    cells = page.eval_on_selector_all(
        ".merge-only .area-row[data-area=fontInfo] .area-detail td",
        "ds => ds.map(d => d.textContent)",
    )
    assert cells == [TRAP, "MyFont", TRAP]
    assert page.inner_text(f".merge-only .cell[data-glyph='{TRAP}'] .cell-name") == TRAP
    assert page.errors == []
    page.close()
