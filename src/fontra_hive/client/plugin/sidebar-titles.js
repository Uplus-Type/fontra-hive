// The name a tab of the sidebar shows as its tooltip.
//
// Fontra builds that tooltip as translate("sidebar." + panel.identifier)
// (views-editor/src/sidebar.js, Sidebar.addPanel) and looks the text up in
// the language file it loads itself (/lang/<language>.js). The table is
// private to Fontra and a plug-in has no way to add to it: for a panel Fontra
// does not know, the tooltip is the key, "sidebar.hive-glyphsapp". So the
// plug-in sets the title of its own tab, once the panel is added.
//
// The tab is found as Fontra's own editor.addSidebarPanel() finds it. If Fontra
// changes that structure the tab is not found: a warning says so, and
// tests/test_retouche_g2_2_sidebar_titles.py (which reads Fontra's sources and
// renders a tab built as Fontra builds it) fails before it does.

// The panels Hive adds to the editor, by identifier. A panel added to
// client/plugin/ gets its name here: the test refuses one that is missing.
export const TAB_NAMES = {
  "hive-history": "Font history",
  "hive-comments": "Comments",
  "hive-glyphsapp": "GlyphsApp",
};

export function nameSidebarTab(identifier, name = TAB_NAMES[identifier]) {
  const tab = document.querySelector(`.sidebar-tab[data-sidebar-name="${identifier}"]`);
  if (!tab || !name) {
    console.warn(`Fontra Hive: the sidebar tab of "${identifier}" could not be named`);
    return false;
  }
  // Only a tooltip that is still the bare key: a name Fontra (or the
  // language file) gives later stays.
  if (!tab.title || tab.title === `sidebar.${identifier}`) tab.title = name;
  return true;
}
