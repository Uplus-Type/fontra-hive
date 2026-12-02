"""The keyboard shortcut sets (client/shortcuts/): the mark that says what was
applied in a browser (shortcut-sets.js), and the sets in Fontra's real
editor — every action of the sets exists there, the keys do what they
should, before the editor opens and while it is open. Skipped without
Playwright; the editor's tests without Fontra's built client."""

import json
import pathlib
import subprocess
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

from test_try_js import TRY_PAGE_QUERY, Handler, browser, server  # noqa: E402,F401

ROOT = pathlib.Path(__file__).parent.parent
SHORTCUTS = ROOT / "src" / "fontra_hive" / "client" / "shortcuts"
GLYPHS = json.loads((SHORTCUTS / "fontra-shortcuts-glyphs.json").read_text())
ROBOFONT = json.loads((SHORTCUTS / "fontra-shortcuts-robofont.json").read_text())


def fnv1a(text):
    """shortcut-sets.js's versionOf, over UTF-16 code units."""
    value = 0x811C9DC5
    data = text.encode("utf-16-le")
    for i in range(0, len(data), 2):
        value ^= data[i] | (data[i + 1] << 8)
        value = (value * 0x01000193) & 0xFFFFFFFF
    return f"{value:08x}"


def version(name):
    return fnv1a((SHORTCUTS / f"fontra-shortcuts-{name}.json").read_text(encoding="utf-8"))


# --- the sets' files ---------------------------------------------------------


def test_the_sets_are_up_to_date_and_without_collision():
    """tools/build_preset.py wrote them (never by hand) and finds no
    collision with Fontra's defaults."""
    done = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "build_preset.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "glyphs: 21 actions, no collision" in done.stdout
    assert "robofont: 5 actions, no collision" in done.stdout


def test_keys_a_browser_keeps_are_not_in_the_sets():
    """Cmd-1 to Cmd-4 switch tabs (Safari, Chrome, Firefox): not in RoboFont's,
    on either layout; Join Contours keeps Cmd-J in Glyphs' (not in the set)."""
    keys = [(s["baseKey"], s.get("commandKey", False)) for v in ROBOFONT.values() for s in v]
    for k in ("1", "2", "3", "4", "&", "é", '"', "'"):
        assert (k, True) not in keys
    assert "action.join-contours" not in GLYPHS
    assert "actions.glyph-editor-appearance.fontra.lineMetrics" not in GLYPHS
    assert ROBOFONT["action.join-contours"] == []


def test_every_action_has_a_title_and_a_command():
    labels = json.loads((SHORTCUTS / "shortcut-labels.json").read_text())
    for name, preset in (("glyphs", GLYPHS), ("robofont", ROBOFONT)):
        for action in preset:
            assert labels["titles"][action]
            assert labels["commands"][name][action]


# --- the mark, in a page of the site ----------------------------------------


@pytest.fixture
def bare(server, browser):  # noqa: F811
    """A page of the site with shortcut-sets.js and an empty localStorage."""
    context = browser.new_context()
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{server}/bare.html")
    page.add_script_tag(url="/hive/shortcuts/shortcut-sets.js")
    page.errors = errors
    yield page
    assert errors == []
    context.close()


# Fontra wrote these when the editor registered the actions: the action's
# whole info. The person changed Undo themselves.
FONTRA_WROTE = {
    "fontra-actions-action.undo": {
        "topic": "0030-action-topics.menu.edit",
        "titleKey": "action.undo",
        "defaultShortCuts": [{"baseKey": "z", "commandKey": True}],
        "customShortCuts": [{"baseKey": "u", "commandKey": True}],
        "sortIndex": 0,
    },
    "fontra-actions-actions.tools.pointer-tool": {
        "topic": "0010-action-topics.tools",
        "titleKey": "editor.pointer-tool",
        "defaultShortCuts": [],
        "sortIndex": 1,
    },
}


def seed(page, items):
    page.evaluate(
        "(items) => { localStorage.clear(); for (const [k, v] of Object.entries(items))"
        " localStorage.setItem(k, typeof v === 'string' ? v : JSON.stringify(v)); }",
        items,
    )


def stored(page, key):
    raw = page.evaluate("(k) => localStorage.getItem(k)", key)
    return None if raw is None else json.loads(raw)


def sync(page, name, **options):
    return page.evaluate(
        "([name, options]) => HiveShortcutSets.sync(name, options)", [name, options]
    )


def test_the_version_is_a_print_of_the_file(bare):
    for name in ("glyphs", "robofont"):
        text = (SHORTCUTS / f"fontra-shortcuts-{name}.json").read_text(encoding="utf-8")
        assert bare.evaluate("(t) => HiveShortcutSets.versionOf(t)", text) == version(name)
    assert bare.evaluate("HiveShortcutSets.versionOf('é∑')") == fnv1a("é∑")


def test_another_set_resets_then_writes_the_set(bare):
    seed(bare, FONTRA_WROTE)
    result = sync(bare, "glyphs")
    assert result["action"] == "set"
    assert bare.evaluate("localStorage.getItem('hive-shortcut-set')") == f"glyphs@{version('glyphs')}"
    # Reset as Fontra's "Reset all shortcuts", the rest of the info kept.
    undo = stored(bare, "fontra-actions-action.undo")
    assert undo["customShortCuts"] is None
    assert undo["defaultShortCuts"] == [{"baseKey": "z", "commandKey": True}]
    # The set's actions: kept whole when Fontra wrote them, made otherwise.
    pointer = stored(bare, "fontra-actions-actions.tools.pointer-tool")
    assert pointer["customShortCuts"] == [{"baseKey": "v"}]
    assert pointer["titleKey"] == "editor.pointer-tool"
    union = stored(bare, "fontra-actions-action.selection-transformation.path-operations.union")
    assert union == {"customShortCuts": [{"baseKey": "o", "commandKey": True, "shiftKey": True}]}
    assert stored(bare, "fontra-actions-action.join-contours") is None  # Fontra's Cmd-J
    for action, shortCuts in GLYPHS.items():
        assert stored(bare, f"fontra-actions-{action}")["customShortCuts"] == shortCuts


def test_the_same_set_and_version_keeps_the_persons_changes(bare):
    seed(bare, FONTRA_WROTE)
    sync(bare, "glyphs")
    # Changed in Fontra's Shortcuts settings afterwards.
    bare.evaluate(
        """() => {
          const key = 'fontra-actions-actions.tools.pointer-tool';
          const info = JSON.parse(localStorage.getItem(key));
          info.customShortCuts = [{baseKey: 'q'}];
          localStorage.setItem(key, JSON.stringify(info));
          localStorage.setItem('fontra-actions-action.undo',
            JSON.stringify({customShortCuts: [{baseKey: 'y', commandKey: true}]}));
        }"""
    )
    assert sync(bare, "glyphs") == {"action": "none", "changed": []}
    assert stored(bare, "fontra-actions-actions.tools.pointer-tool")["customShortCuts"] == [
        {"baseKey": "q"}
    ]
    assert stored(bare, "fontra-actions-action.undo")["customShortCuts"] == [
        {"baseKey": "y", "commandKey": True}
    ]


def test_a_new_version_rewrites_only_the_sets_actions(bare):
    seed(bare, FONTRA_WROTE)
    sync(bare, "glyphs")
    bare.evaluate(
        """() => {
          localStorage.setItem('fontra-actions-action.undo',
            JSON.stringify({customShortCuts: [{baseKey: 'y', commandKey: true}]}));
          localStorage.setItem('fontra-actions-actions.tools.pointer-tool',
            JSON.stringify({customShortCuts: [{baseKey: 'q'}]}));
          // The set changed on the server since: an older version was applied,
          // and it had an action the new one has not.
          localStorage.setItem('hive-shortcut-set', 'glyphs@00000000');
          const actions = JSON.parse(localStorage.getItem('hive-shortcut-set-actions'));
          localStorage.setItem('hive-shortcut-set-actions',
            JSON.stringify([...actions, 'action.dropped']));
          localStorage.setItem('fontra-actions-action.dropped',
            JSON.stringify({customShortCuts: [{baseKey: 'k'}]}));
        }"""
    )
    result = sync(bare, "glyphs")
    assert result["action"] == "update"
    assert stored(bare, "fontra-actions-actions.tools.pointer-tool")["customShortCuts"] == [
        {"baseKey": "v"}
    ]
    assert stored(bare, "fontra-actions-action.dropped")["customShortCuts"] is None
    # Not one of the set's: the person's change stays.
    assert stored(bare, "fontra-actions-action.undo")["customShortCuts"] == [
        {"baseKey": "y", "commandKey": True}
    ]
    assert bare.evaluate("localStorage.getItem('hive-shortcut-set')") == f"glyphs@{version('glyphs')}"


def test_back_to_fontra_brings_every_default_back(bare):
    seed(bare, FONTRA_WROTE)
    sync(bare, "glyphs")
    result = sync(bare, "fontra")
    assert result["action"] == "set"
    keys = bare.evaluate(
        "Object.keys(localStorage).filter(k => k.startsWith('fontra-actions-'))"
    )
    assert len(keys) >= len(GLYPHS)
    for key in keys:
        assert stored(bare, key)["customShortCuts"] is None, key
    assert stored(bare, "fontra-actions-action.undo")["titleKey"] == "action.undo"
    assert bare.evaluate("localStorage.getItem('hive-shortcut-set')") == "fontra@default"
    assert sync(bare, "fontra")["action"] == "none"


def test_robofont_after_glyphs_leaves_nothing_of_glyphs(bare):
    sync(bare, "glyphs")
    sync(bare, "robofont")
    assert stored(bare, "fontra-actions-actions.tools.hand-tool")["customShortCuts"] is None
    assert stored(bare, "fontra-actions-actions.tools.pointer-tool")["customShortCuts"] is None
    assert stored(bare, "fontra-actions-action.join-contours")["customShortCuts"] == []


def test_the_first_time_fontra_keeps_what_the_person_changed(bare):
    """Before Hive had sets, people changed shortcuts in Fontra: an account
    on Fontra's set only marks the browser."""
    seed(bare, FONTRA_WROTE)
    assert sync(bare, "fontra")["action"] == "mark"
    assert stored(bare, "fontra-actions-action.undo")["customShortCuts"] == [
        {"baseKey": "u", "commandKey": True}
    ]
    assert bare.evaluate("localStorage.getItem('hive-shortcut-set')") == "fontra@default"
    # "Reset this browser to this set": the defaults, on purpose.
    assert sync(bare, "fontra", force=True)["action"] == "set"
    assert stored(bare, "fontra-actions-action.undo")["customShortCuts"] is None


def test_force_applies_the_set_again_over_the_persons_changes(bare):
    sync(bare, "glyphs")
    bare.evaluate(
        "localStorage.setItem('fontra-actions-action.undo',"
        " JSON.stringify({customShortCuts: [{baseKey: 'y'}]}))"
    )
    assert sync(bare, "glyphs", force=True)["action"] == "set"
    assert stored(bare, "fontra-actions-action.undo")["customShortCuts"] is None


def test_unexpected_values_are_left_alone(bare):
    seed(
        bare,
        {
            "fontra-actions-action.broken": "{not json",
            "fontra-actions-action.list": "[1, 2]",
            "fontra-actions-actions.tools.pointer-tool": "null",
            "hive-shortcut-set": "nonsense@1",
            "hive-shortcut-set-actions": '{"a": 1}',
        },
    )
    result = sync(bare, "glyphs")
    assert result["action"] == "set"
    assert bare.evaluate("localStorage.getItem('fontra-actions-action.broken')") == "{not json"
    assert bare.evaluate("localStorage.getItem('fontra-actions-action.list')") == "[1, 2]"
    assert bare.evaluate(
        "localStorage.getItem('fontra-actions-actions.tools.pointer-tool')"
    ) == "null"
    # A set's file is cleaned too: only baseKey and true modifiers.
    assert bare.evaluate(
        """() => {
          const s = {length: 0, key: () => null, getItem: () => null, setItem() {}};
          return HiveShortcutSets.apply(s, 'glyphs', 'v', {
            'a': [{baseKey: 'v', shiftKey: 'yes', altKey: true, onclick: 'x'}, {baseKey: 3}, 'k'],
            'b': 'nope'}).action;
        }"""
    ) == "set"


def test_the_changes_are_announced_to_the_page(bare):
    """A Fontra page already running reads a key again on a "storage" event
    (ObservableController.synchronizeWithLocalStorage)."""
    bare.evaluate(
        "window.heard = []; addEventListener('storage', (e) => heard.push(e.key));"
    )
    result = sync(bare, "robofont")
    heard = bare.evaluate("heard")
    assert heard == result["changed"]
    assert "fontra-actions-actions.tools.metrics-tool" in heard
    assert sync(bare, "robofont")["changed"] == []
    assert bare.evaluate("heard.length") == len(heard)


# --- in Fontra's editor -------------------------------------------------------


# Fontra takes a key from the keyboard's layout (navigator.keyboard's
# getLayoutMap): headless Chromium gives the system's, so on a French Mac the
# key "2" is "é". The tests set the layout themselves.
LAYOUT_SCRIPT = """
(() => {
  const layouts = {
    us: {Digit1: "1", Digit2: "2", Digit3: "3", Digit4: "4", Digit5: "5",
         Digit6: "6", Digit7: "7", Digit8: "8", Digit9: "9", Digit0: "0", Minus: "-"},
    azerty: {Digit1: "&", Digit2: "é", Digit3: '"', Digit4: "'", Digit5: "(",
             Digit6: "§", Digit7: "è", Digit8: "!", Digit9: "ç", Digit0: "à", Minus: ")"},
  };
  const map = new Map(Object.entries(layouts[LAYOUT]));
  for (const c of "abcdefghijklmnopqrstuvwxyz") map.set("Key" + c.toUpperCase(), c);
  if (LAYOUT === "azerty") {
    for (const [code, c] of [["KeyQ", "a"], ["KeyA", "q"], ["KeyW", "z"], ["KeyZ", "w"]]) map.set(code, c);
  }
  const keyboard = {getLayoutMap: () => Promise.resolve(map), lock() {}, unlock() {}};
  Object.defineProperty(Navigator.prototype, "keyboard", {configurable: true, get: () => keyboard});
})();
"""


def new_context(browser, layout="us"):  # noqa: F811
    context = browser.new_context(viewport={"width": 1400, "height": 850})
    context.add_init_script(LAYOUT_SCRIPT.replace("LAYOUT", json.dumps(layout)))
    return context


def needsFontra():
    if Handler.fontraClient is None:
        pytest.skip("Fontra's built client is not installed")


def open_editor(context, server):  # noqa: F811
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{server}/editor.html?{TRY_PAGE_QUERY}")
    page.wait_for_function("window.editorController?.fontController?.glyphMap?.H", timeout=15000)
    page.wait_for_timeout(1500)
    page.errors = errors
    # Spies on what two of the actions call, to see that the key reached them.
    page.evaluate(
        """() => {
          window.performed = [];
          const panel = editorController.getSidebarPanel('selection-transformation');
          panel.doPathOperations = (f, key) => performed.push('path-operations.' + key);
          editorController.doSelectPreviousNextGlyph = (previous) =>
            performed.push(previous ? 'previous-glyph' : 'next-glyph');
        }"""
    )
    page.mouse.click(700, 650)  # the canvas has the keys
    return page


METRICS_TOOLS = ("metrics-tool", "sidebearing-tool", "kerning-tool")


def tool(page):
    return page.evaluate("editorController.sceneController.selectedTool?.identifier")


def press(page, key):
    page.keyboard.press(key)
    page.wait_for_timeout(150)


def test_every_action_of_the_sets_exists_in_the_editor(server, browser):  # noqa: F811
    """Fontra writes every action it registers into localStorage
    (fontra-actions-<id>): in a new browser, those are getActionIdentifiers()."""
    needsFontra()
    context = new_context(browser)
    page = open_editor(context, server)
    known = set(
        page.evaluate(
            "Object.keys(localStorage).filter(k => k.startsWith('fontra-actions-'))"
            ".map(k => k.slice('fontra-actions-'.length))"
        )
    )
    missing = sorted((set(GLYPHS) | set(ROBOFONT)) - known)
    assert missing == [], missing
    assert page.errors == []
    context.close()


def test_glyphs_while_the_editor_is_open(server, browser):  # noqa: F811
    needsFontra()
    context = new_context(browser)
    page = open_editor(context, server)
    page.add_script_tag(url="/hive/shortcuts/shortcut-sets.js")
    assert page.evaluate("HiveShortcutSets.sync('glyphs')")["action"] == "set"
    page.mouse.click(700, 650)
    press(page, "v")
    assert tool(page) == "pointer-tool"
    press(page, "p")
    assert tool(page) == "pen-tool-cubic"
    press(page, "v")
    assert tool(page) == "pointer-tool"
    press(page, "h")
    assert tool(page) == "hand-tool"
    press(page, "ControlOrMeta+Shift+KeyO")
    assert page.evaluate("performed") == ["path-operations.union"]
    # No action of the set on a key another of the editor's actions has.
    collisions = page.evaluate(
        """(ours) => {
          const seen = {}, twice = [];
          for (const key of Object.keys(localStorage)) {
            if (!key.startsWith('fontra-actions-')) continue;
            let info; try { info = JSON.parse(localStorage.getItem(key)); } catch (e) { continue; }
            if (!info || !info.topic) continue;  // not registered here
            for (const s of info.customShortCuts || info.defaultShortCuts || []) {
              const mods = ['commandKey','ctrlKey','altKey','shiftKey','metaKey'].filter(m => s[m]);
              const k = String(s.baseKey).toLowerCase() + '+' + mods.join('+');
              const id = key.slice('fontra-actions-'.length);
              for (const other of seen[k] || []) {
                if (other !== id && (ours.includes(id) || ours.includes(other))) {
                  twice.push(k + ': ' + other + ' / ' + id);
                }
              }
              (seen[k] = seen[k] || []).push(id);
            }
          }
          return twice;
        }""",
        list(GLYPHS),
    )
    assert collisions == [], collisions
    # Back to Fontra's: V is nothing any more, 2 is the pen again.
    page.evaluate("HiveShortcutSets.sync('fontra')")
    press(page, "Digit1")
    before = tool(page)
    press(page, "v")
    assert tool(page) == before
    press(page, "Digit2")
    assert tool(page).startswith("pen-tool")
    performed = page.evaluate("performed.length")
    press(page, "ControlOrMeta+Shift+KeyO")
    assert page.evaluate("performed.length") == performed
    assert page.errors == []
    context.close()


def test_robofont_applied_before_the_editor_opens(server, browser):  # noqa: F811
    needsFontra()
    context = new_context(browser)
    bare = context.new_page()
    bare.goto(f"{server}/bare.html")
    bare.add_script_tag(url="/hive/shortcuts/shortcut-sets.js")
    assert bare.evaluate("HiveShortcutSets.sync('robofont')")["action"] == "set"
    bare.close()
    page = open_editor(context, server)
    press(page, "ControlOrMeta+Alt+KeyS")
    assert tool(page) in METRICS_TOOLS
    press(page, "Digit1")  # Fontra's own
    assert tool(page) == "pointer-tool"
    # Cmd-( and Cmd-): Shift-9 and Shift-0 on a US keyboard.
    press(page, "ControlOrMeta+Shift+Digit9")
    press(page, "ControlOrMeta+Shift+Digit0")
    press(page, "ControlOrMeta+ArrowRight")  # Fontra's, kept
    assert page.evaluate("performed") == ["previous-glyph", "next-glyph", "next-glyph"]
    # The set is applied once: opening the editor again changes nothing.
    assert page.evaluate("localStorage.getItem('hive-shortcut-set')").startswith("robofont@")
    assert page.errors == []
    context.close()


# --- Hive's module in Fontra's pages (views/hive-views.js) --------------------


def test_hive_views_applies_the_set_and_names_it_in_fontras_settings(bare):
    bare.evaluate(
        """async () => {
          window.__hiveViewsNoAutoStart = true;
          window.views = await import('/hive/views/hive-views.js');
        }"""
    )
    result = bare.evaluate("views.applyShortcutSet('robofont')")
    assert result["action"] == "set"
    assert bare.evaluate("localStorage.getItem('hive-shortcut-set')").startswith("robofont@")
    assert bare.evaluate("views.applyShortcutSet('nonsense')") is None
    # Fontra's Shortcuts settings: a #shortcuts-panel it fills, and fills again.
    bare.evaluate(
        """async () => {
          const panel = document.createElement('div');
          panel.id = 'shortcuts-panel';
          document.body.append(panel);
          views.mountShortcutSetLine('glyphs');
          panel.innerHTML = '<div class="fontra-ui-shortcuts-panel-buttons"></div>';
          await new Promise((r) => setTimeout(r, 100));
          panel.innerHTML = '';
          panel.append(Object.assign(document.createElement('div'), {className: 'buttons'}));
          await new Promise((r) => setTimeout(r, 100));
        }"""
    )
    line = bare.locator("#shortcuts-panel .hive-shortcut-set-line")
    assert line.count() == 1
    assert line.inner_text().replace("\n", " ").split() == (
        "Shortcut set: Glyphs · change it in your Hive profile".split()
    )
    assert bare.evaluate(
        "document.querySelector('#shortcuts-panel').firstElementChild.className"
    ) == "hive-shortcut-set-line"
    assert line.locator("a").get_attribute("href") == "/#profile"


def test_robofont_on_a_french_keyboard(server, browser):  # noqa: F811
    """AZERTY: ( and ) are keys of their own."""
    needsFontra()
    context = new_context(browser, "azerty")
    bare = context.new_page()
    bare.goto(f"{server}/bare.html")
    bare.add_script_tag(url="/hive/shortcuts/shortcut-sets.js")
    bare.evaluate("HiveShortcutSets.sync('robofont')")
    bare.close()
    page = open_editor(context, server)
    press(page, "ControlOrMeta+Alt+KeyS")
    assert tool(page) in METRICS_TOOLS
    press(page, "ControlOrMeta+Digit5")  # (
    press(page, "ControlOrMeta+Minus")  # )
    assert page.evaluate("performed") == ["previous-glyph", "next-glyph"]
    assert page.errors == []
    context.close()
