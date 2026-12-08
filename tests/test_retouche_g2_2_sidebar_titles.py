"""The tooltips of the sidebar tabs of Hive's panels (G2, retouche before the
release): Fontra shows translate("sidebar." + identifier), and a plug-in
cannot add to its table, so the tab showed "sidebar.hive-glyphsapp".
``client/plugin/sidebar-titles.js`` sets the title of the tab after
addSidebarPanel().

Three kinds of test:
- the sources of Hive: every panel of client/plugin/ has a name, and calls
  nameSidebarTab() after addSidebarPanel() (no browser);
- Fontra's sources (read only, $FONTRA_SRC or ~/GitHub/fontra, skipped when
  absent): the tab is still built the way sidebar-titles.js relies on. If
  Fontra changes that structure, this test fails, and says what changed;
- a headless browser: each tab, built as Fontra builds it, carries its name
  once the panel is added by the real init functions. Skipped without
  Playwright or Chromium."""

import os
import pathlib
import re
import sys

import pytest

HERE = pathlib.Path(__file__).parent
PLUGIN = HERE.parent / "src" / "fontra_hive" / "client" / "plugin"
FONTRA = pathlib.Path(os.environ.get("FONTRA_SRC") or pathlib.Path.home() / "GitHub" / "fontra")

NAMES = {
    "hive-history": "Font history",
    "hive-comments": "Comments",
    "hive-glyphsapp": "GlyphsApp",
}


def names_in_the_module():
    source = (PLUGIN / "sidebar-titles.js").read_text(encoding="utf-8")
    block = re.search(r"export const TAB_NAMES = \{(.*?)\};", source, re.S).group(1)
    return dict(re.findall(r'"([^"]+)":\s*"([^"]+)"', block))


# --- Hive's sources ---------------------------------------------------------------


def test_every_panel_of_the_plugin_has_its_name():
    identifiers = set()
    for path in PLUGIN.glob("*.js"):
        identifiers |= set(re.findall(r'^\s*identifier = "([^"]+)";', path.read_text(encoding="utf-8"), re.M))
    assert identifiers == set(NAMES), "a panel was added or removed: name it in sidebar-titles.js"
    assert names_in_the_module() == NAMES


def test_every_addsidebarpanel_is_followed_by_the_naming():
    adds = named = 0
    for path in PLUGIN.glob("*.js"):
        if path.name == "sidebar-titles.js":
            continue
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r"addSidebarPanel\??\.?\(panel, \"right\"\);\n\s*nameSidebarTab\(panel\.identifier\);", source):
            named += 1
        adds += len(re.findall(r"\.addSidebarPanel\??\.?\(", source))
    assert adds == named == len(NAMES)


# --- Fontra's sources ---------------------------------------------------------------


def test_fontra_still_builds_its_tabs_the_way_the_plugin_relies_on():
    sidebar = FONTRA / "src-js" / "views-editor" / "src" / "sidebar.js"
    editor = FONTRA / "src-js" / "views-editor" / "src" / "editor.js"
    if not (sidebar.is_file() and editor.is_file()):
        pytest.skip(f"no Fontra sources at {FONTRA}")
    sidebar_source = sidebar.read_text(encoding="utf-8")
    editor_source = editor.read_text(encoding="utf-8")
    # the tab: its class, its name key (found by the selector of addSidebarPanel), its tooltip
    assert '"class": "sidebar-tab"' in sidebar_source
    assert '"data-sidebarName": panelElement.identifier' in sidebar_source
    assert '"title": translate("sidebar." + panelElement.identifier)' in sidebar_source
    assert '.sidebar-tab[data-sidebar-name="${panelElement.identifier}"]' in editor_source
    # and Fontra's table is still not reachable from a plug-in
    localization = (FONTRA / "src-js" / "fontra-core" / "src" / "localization.js").read_text(encoding="utf-8")
    assert re.search(r"^let localizationData = \{\};", localization, re.M)
    assert not re.search(r"^export (function|const|let) (add|register|set)\w*(Translation|Localization|Strings)", localization, re.M)


# --- the tabs, in a browser -----------------------------------------------------------

sys.path.insert(0, str(HERE))

# A tab built as Fontra's Sidebar.addPanel builds it (the title is the key).
BUILD_TAB = """
() => {
  window.buildFontraTab = (panel) => {
    const tab = document.createElement("div");
    tab.className = "sidebar-tab";
    tab.dataset.sidebarName = panel.identifier;
    tab.title = "sidebar." + panel.identifier;
    document.body.append(tab);
  };
  window.tabTitles = () => Object.fromEntries(
    [...document.querySelectorAll(".sidebar-tab")].map((t) => [t.dataset.sidebarName, t.title]));
}
"""


@pytest.fixture(scope="module")
def page():
    playwright_sync = pytest.importorskip("playwright.sync_api")
    from glyphsapp_bench import browser_page

    with playwright_sync.sync_playwright() as p:
        browser, page = browser_page(p)
        yield page
        browser.close()


def fresh(page):
    page.goto(page.url)
    page.evaluate(BUILD_TAB)


def hooked(setup, old, new):
    assert setup.count(old) == 1, f"the fake editor of the tests changed: {old!r}"
    return setup.replace(old, new)


def test_the_glyphsapp_tab_is_named(page):
    import glyphsapp_bench

    fresh(page)
    glyphsapp_bench_setup = hooked(
        glyphsapp_bench.SETUP,
        "addSidebarPanel: (panel) => document.body.append(panel),",
        "addSidebarPanel: (panel) => { window.buildFontraTab(panel); document.body.append(panel); },",
    )
    glyphsapp_bench.SETUP, original = glyphsapp_bench_setup, glyphsapp_bench.SETUP
    try:
        glyphsapp_bench.open_panel(page)
    finally:
        glyphsapp_bench.SETUP = original
    assert page.evaluate("() => window.tabTitles()") == {"hive-glyphsapp": "GlyphsApp"}


def test_the_comments_tab_is_named(page):
    import test_comments_js

    fresh(page)
    setup = hooked(
        test_comments_js.SETUP,
        "addSidebarPanel: (panel) => { document.body.append(panel);",
        "addSidebarPanel: (panel) => { window.buildFontraTab(panel); document.body.append(panel);",
    )
    page.evaluate(setup, {"you": test_comments_js.ANA, "can": test_comments_js.ALL, "issues": []})
    assert page.evaluate("() => window.tabTitles()") == {"hive-comments": "Comments"}


def test_the_history_tab_and_the_two_others_by_the_real_init(page):
    import test_plugin_js

    fresh(page)
    setup = hooked(
        test_plugin_js.SETUP,
        "addSidebarPanel: (panel) => {\n      document.body.append(panel);",
        "addSidebarPanel: (panel) => {\n      window.buildFontraTab(panel);\n      document.body.append(panel);",
    )
    page.evaluate(setup)
    titles = page.evaluate("() => window.tabTitles()")
    assert titles["hive-history"] == "Font history"
    # init() starts the comments and the GlyphsApp panels too: no tab keeps its key
    assert all(not title.startswith("sidebar.") for title in titles.values()), titles
    assert titles.get("hive-comments", "Comments") == "Comments"
    assert titles.get("hive-glyphsapp", "GlyphsApp") == "GlyphsApp"


def test_a_name_fontra_gives_later_is_kept_and_a_missing_tab_is_said(page):
    fresh(page)
    result = page.evaluate(
        """async () => {
          const { nameSidebarTab } = await import("/sidebar-titles.js");
          const warnings = [];
          const warn = console.warn;
          console.warn = (...a) => warnings.push(a.join(" "));
          window.buildFontraTab({ identifier: "hive-history" });
          document.querySelector(".sidebar-tab").title = "Historique";  // a real translation
          const kept = nameSidebarTab("hive-history");
          const missing = nameSidebarTab("hive-glyphsapp");
          console.warn = warn;
          return { kept, missing, title: document.querySelector(".sidebar-tab").title, warnings };
        }"""
    )
    assert result["kept"] is True and result["title"] == "Historique"
    assert result["missing"] is False
    assert len(result["warnings"]) == 1 and "hive-glyphsapp" in result["warnings"][0]
