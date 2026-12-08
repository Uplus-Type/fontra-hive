"""The metrics keys in the GlyphsApp panel (``client/plugin/glyphsapp.js``,
G2 session 5) in a headless browser, against the fake editor of
glyphsapp_bench.py with a mocked ``metrics`` route: the pure functions
(a key written or removed, which key a side follows, one side moved as
Glyphs' button moves it), then the panel: the key fields of the glyph and
of its current source (one change, one undo), a side that does not follow
its key shown with its own Update, *Update metrics* for the glyph, for
the glyphs of the text and for the whole font (a preview, then one POST),
and what a refusal or a missing route leaves. Skipped without Playwright
or Chromium."""

import json
import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from glyphsapp_bench import (  # noqa: E402
    DESIGNER,
    browser_page,
    font_now,
    hivetest,
    open_panel,
    select,
    settle,
)

PANEL = "hive-glyphsapp-panel"
KEYS = "com.fontrahive.metricsKeys"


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


def layer(x0, width, anchor=None, component=None):
    return {
        "glyph": {
            "path": {"coordinates": [x0, 0, x0 + 100, 0, x0 + 100, 700, x0, 700], "pointTypes": [0, 0, 0, 0], "contourInfo": [{"endPoint": 3, "isClosed": True}]},
            "components": [{"name": "dot", "transformation": {"translateX": component, "translateY": 0}}] if component is not None else [],
            "anchors": [{"name": "top", "x": anchor, "y": 700}] if anchor is not None else [],
            "xAdvance": width,
        }
    }


def font(glyph_keys=None, source_keys=None):
    data = hivetest()
    h = data["glyphs"]["H"]
    h["layers"] = {"light": layer(50, 200, anchor=100, component=10), "bold": layer(60, 260)}
    if glyph_keys:
        h["customData"] = {KEYS: glyph_keys}
    if source_keys:
        h["sources"][0]["customData"][KEYS] = source_keys
    return data


def answer(layers=(), problems=(), count=None, glyph="H"):
    out = [{"glyph": glyph, "layers": list(layers)}] if layers else []
    return {
        "checked": 1,
        "outOfSync": out,
        "outOfSyncCount": count if count is not None else len(out),
        "problems": list(problems),
        "problemsCount": len(problems),
        "notes": [],
    }


LIGHT = {
    "layer": "light", "source": "Light", "dx": 20, "xAdvance": 220,
    "sides": {"left": {"key": "=40", "now": 50, "target": 70}, "width": {"key": "=H", "now": 200, "target": 220}},
}
BOLD = {"layer": "bold", "source": "Bold", "dx": 0, "xAdvance": 280, "sides": {"width": {"key": "=H", "now": 260, "target": 280}}}


# --- pure functions -----------------------------------------------------------------


def test_a_key_written_or_removed(page):
    assert js(page, "G.keysOf({'%s': {left: '=H', right: ' ', width: 5}})" % KEYS) == {"left": "=H"}
    assert js(page, "G.keysWith({left: '=H'}, 'right', ' =|H ')") == {"left": "=H", "right": "=|H"}
    assert js(page, "G.keysWith({left: '=H'}, 'left', '')") is None
    assert js(page, "G.keysWith(undefined, 'width', '=240')") == {"width": "=240"}


def test_the_key_of_the_source_goes_first(page):
    assert js(page, "G.effectiveKey({left: '=H'}, {left: '=I'}, 'left')") == {"text": "=I", "from": "source"}
    assert js(page, "G.effectiveKey({left: '=H'}, {}, 'left')") == {"text": "=H", "from": "glyph"}
    assert js(page, "G.effectiveKey({}, {}, 'left')") is None


def test_one_side_moves_as_glyphs_button_moves_it(page):
    assert js(page, "G.sideChange('left', 50, 70)") == {"dx": 20, "dAdvance": 20}
    assert js(page, "G.sideChange('right', 50, 30)") == {"dx": 0, "dAdvance": -20}
    assert js(page, "G.sideChange('width', 200, 240)") == {"dx": 0, "advance": 240}
    moved = js(
        page,
        "(() => { const l = {path: {coordinates: [1, 2, 3, 4]}, components: [{transformation: {translateX: 5}}], anchors: [{x: 7}], xAdvance: 100}; G.moveLayer(l, {dx: 10, dAdvance: 10}); return l; })()",
    )
    assert moved["path"]["coordinates"] == [11, 2, 13, 4]
    assert moved["components"][0]["transformation"]["translateX"] == 15
    assert moved["anchors"][0]["x"] == 17 and moved["xAdvance"] == 110


def test_the_glyphs_of_a_text_once_each(page):
    lines = [{"glyphs": [{"glyphName": "H"}, {"glyphName": "n"}, {"glyphName": "H"}]}, {"glyphs": [{"glyphName": "A"}]}]
    assert js(page, "G.textGlyphNames(args[0])", lines) == ["H", "n", "A"]
    assert js(page, "G.textGlyphNames(args[0], 2)", lines) == ["H", "n"]
    assert js(page, "G.textGlyphNames(null)") == []


def test_the_sentences(page):
    assert js(page, "G.previewSentence({outOfSyncCount: 1})") == "1 glyph does not follow its metrics keys."
    assert js(page, "G.previewSentence({outOfSyncCount: 12})") == "12 glyphs do not follow their metrics keys."
    assert js(page, "G.previewSentence({outOfSyncCount: 0})") == "Every glyph follows its metrics keys."
    assert js(page, "G.driftLine('left', {now: 50, target: 70, key: '=40'})") == "Left 50 · =40 gives 70"


def test_a_problem_with_or_without_a_side(page):
    """Audit G2-5: a glyph whose calculation stopped is a problem with no
    side; the panel says the server's sentence alone."""
    assert js(page, "G.problemLine({side: 'width', key: '=H*9', text: 'it goes beyond'})") == (
        "Width =H*9: it goes beyond. It stays as it is."
    )
    assert js(page, "G.problemLine({side: null, key: null, text: 'zz cannot be calculated (RuntimeError)'})") == (
        "zz cannot be calculated (RuntimeError). It stays as it is."
    )


# --- the panel ----------------------------------------------------------------------


def test_the_keys_of_the_glyph_and_of_its_source_are_shown(page):
    open_panel(page, font({"left": "=40"}, {"width": "=240"}), selected="H", layer="light", metrics=answer())
    assert page.locator(f"{PANEL} input.key-glyph-left").input_value() == "=40"
    assert page.locator(f"{PANEL} input.key-glyph-width").input_value() == ""
    assert page.locator(f"{PANEL} input.key-source-width").input_value() == "=240"
    assert "Source Light" in page.locator(f"{PANEL} .source-keys").inner_text()
    assert page.locator(f"{PANEL} .in-sync").inner_text() == "Follows its keys."
    # The name of the source is the font source's, not an identifier.
    data = font({"left": "=40"}, {"width": "=240"})
    data["glyphs"]["H"]["sources"][0]["name"] = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E01"
    open_panel(page, data, selected="H", layer="light", metrics=answer())
    assert page.locator(f"{PANEL} .source-keys .scope").inner_text() == "Source Light"
    # Between sources: no source fields.
    open_panel(page, font({"left": "=40"}), selected="H", metrics=answer())
    assert page.locator(f"{PANEL} .source-keys").count() == 0
    assert "Between sources" in page.locator(f"{PANEL} section.metrics").inner_text()


def test_a_key_of_the_glyph_is_written_in_one_change(page):
    open_panel(page, font(), selected="H", layer="light", metrics=answer())
    field = page.locator(f"{PANEL} input.key-glyph-left")
    field.fill(" =I ")
    field.dispatch_event("change")
    settle(page)
    assert font_now(page)["glyphs"]["H"]["customData"][KEYS] == {"left": "=I"}
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": "H", "label": "metrics key left"}]
    field = page.locator(f"{PANEL} input.key-glyph-left")
    field.fill("")
    field.dispatch_event("change")
    settle(page)
    assert KEYS not in font_now(page)["glyphs"]["H"]["customData"]


def test_a_key_of_the_source_stays_on_that_source(page):
    open_panel(page, font(), selected="H", layer="bold", metrics=answer())
    field = page.locator(f"{PANEL} input.key-source-right")
    field.fill("=|H")
    field.dispatch_event("change")
    settle(page)
    sources = font_now(page)["glyphs"]["H"]["sources"]
    assert sources[1]["customData"][KEYS] == {"right": "=|H"}
    assert KEYS not in sources[0]["customData"]


def test_a_side_that_does_not_follow_has_its_own_update(page):
    open_panel(page, font({"left": "=40", "width": "=H"}), selected="H", layer="light", metrics=answer([LIGHT, BOLD]))
    assert "out-of-sync" in page.locator(f"{PANEL} input.key-glyph-left").get_attribute("class")
    lines = page.locator(f"{PANEL} .drift").all_inner_texts()
    assert any("Light: Left 50 · =40 gives 70" in line for line in lines)
    assert any("Bold: Width 260 · =H gives 280" in line for line in lines)
    page.locator(f"{PANEL} .drift-left button.update-side").click()
    settle(page)
    light = font_now(page)["glyphs"]["H"]["layers"]["light"]["glyph"]
    assert light["path"]["coordinates"][0::2] == [70, 170, 170, 70]
    assert light["xAdvance"] == 220
    assert light["anchors"][0]["x"] == 120 and light["components"][0]["transformation"]["translateX"] == 30
    assert font_now(page)["glyphs"]["H"]["layers"]["bold"]["glyph"]["xAdvance"] == 260  # the other layer is left alone
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": "H", "label": "update left"}]


def test_update_metrics_of_the_glyph_is_one_undo(page):
    open_panel(page, font({"left": "=40", "width": "=H"}), selected="H", layer="light", metrics=answer([LIGHT, BOLD]))
    page.locator(f"{PANEL} button.update-glyph").click()
    settle(page)
    layers = font_now(page)["glyphs"]["H"]["layers"]
    assert layers["light"]["glyph"]["xAdvance"] == 220 and layers["light"]["glyph"]["path"]["coordinates"][0] == 70
    assert layers["bold"]["glyph"]["xAdvance"] == 280 and layers["bold"]["glyph"]["path"]["coordinates"][0] == 60
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": "H", "label": "update metrics"}]


# --- one Update at a time, from what the layer has now (hotfix g2-metrics) ----------------

UPDATES = ("button.update-side", "button.update-glyph", "button.update-text")


def hold_metrics(page):
    """The next answers of the metrics route wait for release_metrics."""
    page.evaluate("() => { window.state.hold = new Promise((r) => (window.releaseMetrics = r)); }")


def release_metrics(page):
    page.evaluate("() => { window.releaseMetrics(); window.state.hold = null; }")
    settle(page)


def updates_disabled(page):
    return [page.locator(f"{PANEL} {selector}").first.is_disabled() for selector in UPDATES]


def light_left(page):
    return font_now(page)["glyphs"]["H"]["layers"]["light"]["glyph"]["path"]["coordinates"][0]


def test_two_quick_clicks_on_update_move_the_side_once(page):
    open_panel(page, font({"left": "=40", "width": "=H"}), selected="H", layer="light", metrics=answer([LIGHT, BOLD]))
    hold_metrics(page)
    # Two clicks before anything is drawn again: the second finds the button off.
    off = page.evaluate(
        """() => {
          const button = document.querySelector("hive-glyphsapp-panel").shadowRoot.querySelector(".drift-left button.update-side");
          button.click();
          const off = button.disabled;
          button.click();
          return off;
        }"""
    )
    assert off is True
    page.evaluate("() => window.panel.gesture")
    assert updates_disabled(page) == [True, True, True]  # until the keys are looked at again
    release_metrics(page)
    assert light_left(page) == 70
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": "H", "label": "update left"}]
    # The answer that comes back is a step behind (the server reads the font as
    # committed): it still says 50. A third click measures the layer: nothing to do.
    assert updates_disabled(page) == [False, False, False]
    page.locator(f"{PANEL} .drift-left button.update-side").click()
    settle(page)
    assert light_left(page) == 70
    assert font_now(page)["glyphs"]["H"]["layers"]["light"]["glyph"]["xAdvance"] == 220
    assert len(page.evaluate("() => window.state.glyphEdits")) == 1
    assert "nothing changed" in page.locator(f"{PANEL} .metrics-note").inner_text()


def test_update_metrics_of_the_glyph_twice_is_once(page):
    open_panel(page, font({"left": "=40", "width": "=H"}), selected="H", layer="light", metrics=answer([LIGHT, BOLD]))
    page.locator(f"{PANEL} button.update-glyph").click()
    settle(page)
    page.locator(f"{PANEL} button.update-glyph").click()  # the same answer, a step behind
    settle(page)
    layers = font_now(page)["glyphs"]["H"]["layers"]
    assert layers["light"]["glyph"]["path"]["coordinates"][0] == 70 and layers["light"]["glyph"]["xAdvance"] == 220
    assert layers["bold"]["glyph"]["path"]["coordinates"][0] == 60 and layers["bold"]["glyph"]["xAdvance"] == 280
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": "H", "label": "update metrics"}]


def test_two_updates_at_once_one_runs(page):
    """Called twice before the first has finished (and the glyph's Update
    while the text's one runs): one change."""
    open_panel(page, font({"left": "=40", "width": "=H"}), selected="H", layer="light", metrics=answer([LIGHT, BOLD]))
    page.evaluate(
        """async () => {
          const p = window.panel;
          const entry = {key: "=40", now: 50, target: 70};
          await Promise.all([p.updateSide("H", "light", "left", entry), p.updateSide("H", "light", "left", entry)]);
        }"""
    )
    settle(page)
    assert light_left(page) == 70
    assert len(page.evaluate("() => window.state.glyphEdits")) == 1
    lines = [{"glyphs": [{"glyphName": "H"}]}]
    open_panel(page, font({"left": "=40", "width": "=H"}), selected="H", layer="light", metrics=answer([LIGHT, BOLD]), lines=lines)
    hold_metrics(page)
    page.locator(f"{PANEL} button.update-text").click()  # waits for its answer
    assert updates_disabled(page) == [True, True, True]
    # Refused while it runs (not awaited: it would wait for the held answer).
    page.evaluate("() => { window.panel.updateGlyph('H', [%s]); }" % json.dumps(LIGHT))
    release_metrics(page)
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": "H", "label": "update metrics"}]
    assert light_left(page) == 70


def test_the_s_of_production(page):
    """The S of 8 Dec: left side bearing 350, its left key says 60 (=O, the
    letter: the left side bearing of the O). Two clicks: 60, not -230. A key
    =0 gives 0, however many clicks."""
    for key, target in (("=O", 60), ("=0", 0)):
        data = font({"left": key})
        data["glyphs"]["H"]["layers"]["light"] = layer(350, 900)
        s = {"layer": "light", "source": "Light", "dx": target - 350, "xAdvance": 900 + target - 350,
             "sides": {"left": {"key": key, "now": 350, "target": target}}, "targets": {"left": target}}
        open_panel(page, data, selected="H", layer="light", metrics=answer([s]))
        assert f"Light: Left 350 · {key} gives {target}" in page.locator(f"{PANEL} .drift-left").inner_text()
        for _ in range(2):
            page.locator(f"{PANEL} .drift-left button.update-side").click()
            settle(page)
        light = font_now(page)["glyphs"]["H"]["layers"]["light"]["glyph"]
        assert light["path"]["coordinates"][0] == target, key
        assert light["xAdvance"] == 900 + target - 350, key
        assert len(page.evaluate("() => window.state.glyphEdits")) == 1, key


def test_a_double_click_on_the_batch_sends_one_request(page):
    update = {"changed": True, "glyphs": 1, "head": "abc", "result": "1 glyph updated."}
    open_panel(page, font({"left": "=40"}), selected="H", metrics=answer([LIGHT]), update=update)
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    page.evaluate(
        """() => {
          const button = document.querySelector("hive-glyphsapp-panel").shadowRoot.querySelector("button.font-update");
          button.click();
          button.click();
          return window.panel.updateFont();
        }"""
    )
    settle(page)
    posts = page.evaluate("() => window.state.fetches.filter((f) => f.route === 'update')")
    assert posts == [{"route": "update", "method": "POST", "glyphs": None}]


def test_nothing_to_update_when_the_glyph_follows(page):
    open_panel(page, font({"left": "=40"}), selected="H", layer="light", metrics=answer())
    assert page.locator(f"{PANEL} button.update-glyph").is_disabled()


def test_a_key_hive_cannot_apply_is_said_and_left_alone(page):
    problem = {"glyph": "H", "layer": "light", "source": "Light", "side": "left", "key": "=H+", "text": "Not understood"}
    open_panel(page, font({"left": "=H+"}), selected="H", layer="light", metrics=answer(problems=[problem, dict(problem, layer="bold")]))
    texts = page.locator(f"{PANEL} .key-problem").all_inner_texts()
    assert texts == ["Left =H+: Not understood. It stays as it is."]


def test_the_glyphs_of_the_text_one_undo_each(page):
    lines = [{"glyphs": [{"glyphName": "H"}, {"glyphName": "n"}, {"glyphName": "H"}]}]
    open_panel(page, font({"left": "=40"}), selected="n", layer="light", metrics=answer([LIGHT, BOLD]), lines=lines)
    page.locator(f"{PANEL} button.update-text").click()
    settle(page)
    asked = [json.loads(f["glyphs"]) for f in page.evaluate("() => window.state.fetches") if f["route"] == "metrics" and f["glyphs"]]
    assert ["H", "n"] in asked
    assert page.evaluate("() => window.state.glyphEdits") == [{"name": "H", "label": "update metrics"}]
    assert "1 glyph of the text updated" in page.locator(f"{PANEL} .metrics-note").inner_text()
    assert font_now(page)["glyphs"]["H"]["layers"]["light"]["glyph"]["xAdvance"] == 220


def test_the_whole_font_a_preview_then_one_request(page):
    names = answer([LIGHT], count=2)
    names["outOfSync"].append({"glyph": "n", "layers": [BOLD]})
    update = {"changed": True, "glyphs": 2, "head": "abc", "result": "2 glyphs updated."}
    open_panel(page, font({"left": "=40"}), selected="H", metrics=names, update=update)
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    assert page.locator(f"{PANEL} .preview").inner_text() == "2 glyphs do not follow their metrics keys."
    assert page.locator(f"{PANEL} .preview-names").inner_text() == "H, n"
    assert page.evaluate("() => window.state.fetches.filter((f) => f.route === 'update')") == []
    page.locator(f"{PANEL} button.font-update").click()
    settle(page)
    posts = page.evaluate("() => window.state.fetches.filter((f) => f.route === 'update')")
    assert posts == [{"route": "update", "method": "POST", "glyphs": None}]
    note = page.locator(f"{PANEL} .metrics-note").inner_text()
    assert note.startswith("2 glyphs updated.") and "Font history" in note
    assert page.locator(f"{PANEL} button.font-update").count() == 0
    assert font_now(page)["glyphs"]["H"]["layers"]["light"]["glyph"]["xAdvance"] == 200  # the server did it, not the panel


def test_the_font_view_has_the_same_flow(page):
    open_panel(page, font({"left": "=40"}), metrics=answer([LIGHT]))
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    assert page.locator(f"{PANEL} button.font-update").inner_text() == "Update 1 glyph as a batch"
    page.locator(f"{PANEL} button.font-cancel").click()
    settle(page)
    assert page.locator(f"{PANEL} button.font-preview").count() == 1


def test_a_refused_update_is_said(page):
    open_panel(page, font({"left": "=40"}), selected="H", metrics=answer([LIGHT]), update={"status": 403, "text": "Not yours to change."})
    page.locator(f"{PANEL} button.font-preview").click()
    settle(page)
    page.locator(f"{PANEL} button.font-update").click()
    settle(page)
    assert "Not changed: Not yours to change." in page.locator(f"{PANEL} .error").first.inner_text()


def test_read_only_changes_nothing(page):
    open_panel(page, font({"left": "=40"}), capabilities=["read", "comment"], selected="H", layer="light", metrics=answer([LIGHT]))
    for selector in ("input.key-glyph-left", "input.key-source-left", "button.update-side", "button.update-glyph", "button.update-text", "button.font-preview"):
        assert page.locator(f"{PANEL} {selector}").first.is_disabled(), selector


def test_a_designer_may_change_keys(page):
    open_panel(page, font(), capabilities=DESIGNER, selected="H", layer="light", metrics=answer())
    assert page.locator(f"{PANEL} input.key-glyph-left").is_enabled()


def test_without_the_route_the_panel_still_shows_the_keys(page):
    open_panel(page, font({"left": "=40"}), selected="H", layer="light")  # metrics: 404
    assert page.locator(f"{PANEL} input.key-glyph-left").input_value() == "=40"
    assert page.locator(f"{PANEL} .drift").count() == 0
    select(page, "A")
    assert page.locator(f"{PANEL} input.key-glyph-left").input_value() == ""
