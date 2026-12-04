"""Comments one can hide (session « grosses fontes », § 3.5).

- Fontra's preview (space bar held) hides the post-it and a draft, which
  come back as they were, text typed included;
- the comments layer switched off closes the post-it (a draft with text is
  kept, hidden, and comes back with the layer);
- the panel's "Show comments on the canvas" button and the View menu say
  and do the same; "Toggle comments" can be given a key in Fontra's
  shortcuts.

The fake editor of test_comments_js.py, in a headless browser.
"""

import json

from test_comments_js import ANA, ALL, browser_page, page, topic  # noqa: F401

# What Fontra does when the space bar is held, and released
# (editor.js, enterCleanViewAndHandTool / leaveCleanViewAndHandTool).
ENTER_PREVIEW = """() => {
  for (const o of document.querySelectorAll(".cleanable-overlay")) {
    o.classList.add("overlay-layer-hidden");
  }
}"""
LEAVE_PREVIEW = """() => {
  for (const o of document.querySelectorAll(".cleanable-overlay")) {
    o.classList.remove("overlay-layer-hidden");
  }
}"""
CARD_SHOWN = """() => {
  const card = comments.overlayRoot.querySelector(".card");
  return !!card && card.getClientRects().length > 0;
}"""


def button_state(p):
    return p.evaluate("""() => {
          const b = panel.shadowRoot.querySelector(".layer-toggle");
          return { pressed: b.getAttribute("aria-pressed"), icon: b.dataset.icon,
                   title: b.title };
        }""")


def test_the_preview_hides_the_post_it_and_brings_it_back(page):
    p = page(issues=[topic(1)])
    p.evaluate("comments.open(1)")
    p.evaluate("frame()")
    assert p.evaluate(CARD_SHOWN)
    p.evaluate(ENTER_PREVIEW)
    assert not p.evaluate(CARD_SHOWN)
    p.evaluate(LEAVE_PREVIEW)
    p.evaluate("frame()")
    assert p.evaluate(CARD_SHOWN)
    assert p.evaluate("comments.openNumber") == 1


def test_the_preview_keeps_a_draft_and_what_was_typed(page):
    p = page(issues=[])
    p.evaluate("useTool(120, 450)")
    p.evaluate("frame()")
    p.evaluate("textarea('draft').focus()")
    p.keyboard.type("Not finished")
    p.evaluate(ENTER_PREVIEW)
    assert not p.evaluate(CARD_SHOWN)
    p.evaluate("frame()")
    p.evaluate(LEAVE_PREVIEW)
    p.evaluate("frame()")
    assert p.evaluate(CARD_SHOWN)
    assert p.evaluate("textarea('draft').value") == "Not finished"
    assert p.evaluate("comments.draft.text") == "Not finished"


def test_switching_the_layer_off_closes_the_post_it(page):
    p = page(issues=[topic(1)])
    p.evaluate("comments.open(1)")
    p.evaluate("frame()")
    p.evaluate("editor.visualizationLayers.toggle('hive.comments', false)")  # View menu
    p.evaluate("frame()")
    assert p.evaluate("comments.openNumber") is None
    assert not p.evaluate(CARD_SHOWN)
    p.evaluate("editor.visualizationLayers.toggle('hive.comments', true)")
    p.evaluate("frame()")
    assert not p.evaluate(CARD_SHOWN)  # closed, not hidden


def test_switching_the_layer_off_keeps_a_draft_with_text(page):
    p = page(issues=[])
    p.evaluate("useTool(120, 450)")
    p.evaluate("frame()")
    p.evaluate("textarea('draft').focus()")
    p.keyboard.type("Keep me")
    p.evaluate("editor.visualizationLayers.toggle('hive.comments', false)")
    p.evaluate("frame()")
    assert not p.evaluate(CARD_SHOWN)
    assert p.evaluate("comments.draft.text") == "Keep me"
    p.evaluate("editor.visualizationLayers.toggle('hive.comments', true)")
    p.evaluate("frame()")
    assert p.evaluate(CARD_SHOWN)
    assert p.evaluate("textarea('draft').value") == "Keep me"


def test_switching_the_layer_off_drops_an_empty_draft(page):
    p = page(issues=[])
    p.evaluate("useTool(120, 450)")
    p.evaluate("frame()")
    p.evaluate("editor.visualizationLayers.toggle('hive.comments', false)")
    assert p.evaluate("comments.draft") is None


def test_the_panel_button_and_the_view_menu_agree(page):
    p = page(issues=[topic(1)])
    assert button_state(p) == {
        "pressed": "true",
        "icon": "eye",
        "title": "Show comments on the canvas",
    }
    p.evaluate("panel.shadowRoot.querySelector('.layer-toggle').click()")
    assert not p.evaluate(
        "editor.visualizationLayers.visibleLayerIds.has('hive.comments')"
    )
    assert button_state(p)["pressed"] == "false"
    assert button_state(p)["icon"] == "eye-off"
    # The View menu (Fontra switches the layer): the button follows.
    p.evaluate("editor.visualizationLayers.toggle('hive.comments', true)")
    assert button_state(p)["pressed"] == "true"
    p.evaluate("editor.visualizationLayers.toggle('hive.comments', false)")
    assert button_state(p)["pressed"] == "false"


def test_the_button_goes_through_fontras_setting(page):
    """With Fontra's setting (kept in localStorage), the button changes the
    setting, and Fontra switches the layer, as for the View menu."""
    p = page(issues=[])
    p.evaluate("""() => {
          const layers = editor.visualizationLayers;
          editor.visualizationLayersSettings = {
            model: new Proxy({ "hive.comments": true }, {
              set(target, key, value) {
                target[key] = value;
                layers.toggle(key, value);  // Fontra's listener
                return true;
              },
            }),
          };
        }""")
    p.evaluate("panel.shadowRoot.querySelector('.layer-toggle').click()")
    assert (
        p.evaluate("editor.visualizationLayersSettings.model['hive.comments']") is False
    )
    assert not p.evaluate(
        "editor.visualizationLayers.visibleLayerIds.has('hive.comments')"
    )
    assert button_state(p)["pressed"] == "false"


def test_toggle_comments_is_in_fontras_shortcuts(page):
    p = page(issues=[])
    info = json.loads(
        p.evaluate(
            "localStorage.getItem('fontra-actions-actions.hive.toggle-comments')"
        )
    )
    assert info["titleKey"] == "Toggle comments"
    assert info["topic"] == "0060-action-topics.glyph-editor-appearance"
    assert info["customShortCuts"] is None  # no key unless one is given
    p.keyboard.press("F8")
    assert p.evaluate("editor.visualizationLayers.visibleLayerIds.has('hive.comments')")
    # A key given in Fontra's Shortcuts settings (they write it there).
    p.evaluate("""localStorage.setItem('fontra-actions-actions.hive.toggle-comments',
             JSON.stringify({ topic: '0060-action-topics.glyph-editor-appearance',
                              titleKey: 'Toggle comments',
                              customShortCuts: [{ baseKey: 'F8' }] }))""")
    p.evaluate("document.activeElement?.blur?.()")
    p.keyboard.press("F8")
    assert not p.evaluate(
        "editor.visualizationLayers.visibleLayerIds.has('hive.comments')"
    )
    assert button_state(p)["pressed"] == "false"
    p.keyboard.press("F8")
    assert p.evaluate("editor.visualizationLayers.visibleLayerIds.has('hive.comments')")
    p.keyboard.press("Shift+F8")  # not the same shortcut
    assert p.evaluate("editor.visualizationLayers.visibleLayerIds.has('hive.comments')")
    p.evaluate("localStorage.removeItem('fontra-actions-actions.hive.toggle-comments')")


def test_a_key_given_before_is_kept(page):
    p = page(issues=[])
    p.evaluate("""localStorage.setItem('fontra-actions-actions.hive.toggle-comments',
             JSON.stringify({ customShortCuts: [{ baseKey: 'k', altKey: true }] }))""")
    p = page(issues=[])  # the editor opens again
    info = json.loads(
        p.evaluate(
            "localStorage.getItem('fontra-actions-actions.hive.toggle-comments')"
        )
    )
    assert info["customShortCuts"] == [{"baseKey": "k", "altKey": True}]
    assert info["titleKey"] == "Toggle comments"
    p.evaluate("localStorage.removeItem('fontra-actions-actions.hive.toggle-comments')")
