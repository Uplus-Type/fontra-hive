# Notes for Just (Fontra upstream)

What Fontra Hive met in Fontra itself, with the measure, and what it does
about it meanwhile. Nothing here is a bug report yet: notes to discuss.

## 1. Opening a big font holds the server for about 0.3 s (December 2026)

Measured with `scripts/measure-big-font.py` on a CJK `.fontra` of 63,675
glyphs (a 2-core Linux container, Chromium headless): while an editor opens,
a request to the same server every 25 ms waits up to **315 ms** with
`fontra filesystem` (and 308 ms with `fontra hive-dev`, which now builds its
backend in a thread). The glyph list of the sidebar is there after 1.65 s
(filesystem) and 2.07 s (hive-dev).

What remains is Fontra's: the glyph map of 63,675 entries answered and sent
in one message on the event loop (and, for `fontra filesystem`, reading
`glyph-info.csv` there). Every other editor of the same server waits that
long. Not urgent; worth knowing for servers shared by a team on a CJK font.

## 2. A plug-in cannot register an action

Fontra registers the "Glyph editor appearance" actions of the switchable
layers when the editor starts (`initActions`), before the plug-ins load: a
layer a plug-in adds gets no action, and the View menu shows the action's
identifier, greyed (Hive gives its item a title and a switch itself).

For "Toggle comments", Hive writes the action's info in localStorage
(`fontra-actions-actions.hive.toggle-comments`), so that Fontra's Shortcuts
settings list it and keep the key the person gives it, and matches that key
itself on `keydown` (Fontra's `getActionIdentifierFromKeyEvent` skips an
action without a callback). Proposal: `registerAction` reachable from a
plug-in (`editor.registerAction(identifier, info, callback)`), or the
appearance actions made again when a switchable layer is added.

## 3. Knowing that the preview (space bar) is on

Hive hides its post-it during the preview by giving its overlay the class
`cleanable-overlay`, which `enterCleanViewAndHandTool` hides and
`leaveCleanViewAndHandTool` shows again (with `overlay-layer-hidden`). It
works and costs nothing, but the class is not documented as something a
plug-in may rely on. U+Rekha draws in the preview through a definition put
into `editor.cleanGlyphsLayers` (its own notes). Proposal: say that
`cleanable-overlay` is public, or a scene setting `cleanView` that one can
listen to.

## 4. Glyphs using a glyph, on a big font

`findGlyphsThatUseGlyph` the first time: 1.8 s with `fontra filesystem` (the
components read in a subprocess at the opening). Hive does the same since
December 2026 (6.7 s there: the glyphs are read from git objects); before,
it read them on the event loop, and the server answered nobody for 6 to 8 s.
Nothing to change in Fontra.
