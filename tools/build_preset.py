"""Build Hive's shortcut sets for Fontra ("Glyphs", "RoboFont") and check them.

    python3 tools/build_preset.py           # write the files
    python3 tools/build_preset.py --check   # only check (collisions, files up to date)

Writes, in src/fontra_hive/client/shortcuts/:

- fontra-shortcuts-glyphs.json, fontra-shortcuts-robofont.json: the sets, in
  the format of Fontra's "Export shortcuts" (actionIdentifier -> list of
  shortcuts), importable as they are by "Import shortcuts". An empty list
  takes a default shortcut away. The profile page and the editor apply them
  (client/shortcuts/shortcut-sets.js); the version of a set is a print of
  its file, so changing a set here reaches every browser at its next page.
- shortcut-labels.json: for the profile's full list, each action's English
  title in Fontra and the command of the other application it stands for.

Never edit the JSON files by hand: change this script and run it again. It
stops on a collision (two actions with one shortcut, the set's or Fontra's
default ones that the set keeps).

Fontra's defaults below are those of fontra/fontra main d1c96f349 (27 Nov.
2026). Notes: claude/preset-raccourcis-glyphs.md (Fontra Hive project).
"""

import json
import pathlib
import sys

OUT = pathlib.Path(__file__).resolve().parent.parent / "src" / "fontra_hive" / "client" / "shortcuts"


def sc(baseKey, **mods):
    d = {"baseKey": baseKey}
    d.update({k: True for k, v in mods.items() if v})
    return d


def cmd(baseKey, **mods):
    return sc(baseKey, commandKey=True, **mods)


# Fontra defaults (fontra/fontra main d1c96f349, 27 Nov 2026), for the collision check.
DEFAULTS = {
    "action.undo": [cmd("z")],
    "action.redo": [cmd("z", shiftKey=True)],
    "action.cut": [cmd("x")],
    "action.copy": [cmd("c")],
    "action.copy-glyphname": [cmd("c", shiftKey=True)],
    "action.copy-character": [cmd("c", shiftKey=True, altKey=True)],
    "action.paste": [cmd("v")],
    "action.delete": [sc("Delete"), sc("Delete", altKey=True), sc("Backspace"), sc("Backspace", altKey=True)],
    "action.select-all": [cmd("a")],
    "action.select-none": [cmd("a", shiftKey=True)],
    "action.zoom-in": [cmd("+"), cmd("=")],
    "action.zoom-out": [cmd("-")],
    "action.zoom-fit-selection": [cmd("0")],
    "action.select-previous-source": [cmd("ArrowUp")],
    "action.select-next-source": [cmd("ArrowDown")],
    "action.select-previous-source-layer": [cmd("ArrowUp", altKey=True)],
    "action.select-next-source-layer": [cmd("ArrowDown", altKey=True)],
    "action.select-previous-glyph": [cmd("ArrowLeft")],
    "action.select-next-glyph": [cmd("ArrowRight")],
    "action.join-contours": [cmd("j")],
    "action.decompose-component": [cmd("d", shiftKey=True)],
    "designspace-navigation.edit-all-compatible-sources": [cmd("e")],
    "action.sidebars.toggle.glyph-search": [cmd("f")],
    "action.sidebars.toggle.selection-info": [cmd("i")],
    "actions.tools.pointer-tools": [sc("1")],
    "actions.tools.pen-tool": [sc("2")],
    "actions.tools.knife-tool": [sc("3")],
    "actions.tools.shape-tool": [sc("4")],
    "actions.tools.metrics-tool": [sc("5")],
    "actions.tools.power-ruler-tool": [sc("6")],
    "actions.tools.hand-tool": [sc("7")],
}

# The English titles Fontra shows for the actions of the sets (its en.js at
# d1c96f349; the metrics tool has no string there).
TITLES = {
    "actions.tools.pointer-tool": "Pointer Tool",
    "actions.tools.pointer-tool-scale": "Pointer Tool (scaling)",
    "actions.tools.pen-tool-cubic": "Pen Tool (cubic)",
    "actions.tools.shape-tool-rectangle": "Rectangle Tool",
    "actions.tools.shape-tool-ellipse": "Ellipse Tool",
    "actions.tools.knife-tool": "Knife Tool",
    "actions.tools.metrics-tool": "Metrics Tool",
    "actions.tools.power-ruler-tool": "Power Ruler Tool",
    "actions.tools.hand-tool": "Hand Tool",
    "designspace-navigation.edit-all-compatible-sources": "Edit all compatible sources",
    "action.select-none": "Select None",
    "action.add-component": "Add Component",
    "action.copy-glyphname": "Copy Glyph Name",
    "action.reverse-contour": "Reverse Contour Direction",
    "action.break-contour": "Break Contour",
    "action.join-contours": "Join Contours",
    "action.selection-transformation.path-operations.union": "Remove overlaps",
    "action.select-previous-glyph": "Select previous glyph",
    "action.select-next-glyph": "Select next glyph",
    "action.sidebars.toggle.selection-info": "Selection Info panel",
    "action.sidebars.toggle.selection-transformation": "Selection Transformation panel",
    "action.sidebars.toggle.glyph-search": "Glyph Search panel",
    "actions.glyph-editor-appearance.fontra.lineMetrics": "Line metrics",
    "actions.glyph-editor-appearance.fontra.guidelines": "Guidelines",
}

# The sets. Each entry: (action, shortcuts, the command it reproduces).
GLYPHS = [
    # Tools (Glyphs: V, S, P, F / Shift-F, E / Shift-E, T, L, H)
    ("actions.tools.pointer-tool", [sc("v")], "Select tool (V)"),
    ("actions.tools.pointer-tool-scale", [sc("s")], "Scale tool (S)"),
    ("actions.tools.pen-tool-cubic", [sc("p")], "Draw tool (P)"),
    ("actions.tools.shape-tool-rectangle", [sc("f")], "Primitives, rectangle (F)"),
    ("actions.tools.shape-tool-ellipse", [sc("f", shiftKey=True)], "Primitives, other shape (Shift-F)"),
    ("actions.tools.knife-tool", [sc("e"), sc("e", shiftKey=True), sc("3")], "Knife tool (E, Shift-E)"),
    ("actions.tools.metrics-tool", [sc("t"), sc("5")], "Text tool: spacing and kerning (T)"),
    ("actions.tools.power-ruler-tool", [sc("l"), sc("6")], "Measurement tool (L)"),
    ("actions.tools.hand-tool", [sc("h"), sc("7")], "Hand tool (H)"),
    ("designspace-navigation.edit-all-compatible-sources", [sc("v", shiftKey=True)], "Select All Layers tool (Shift-V)"),
    # Edit / Glyph / Path
    ("action.select-none", [cmd("a", altKey=True)], "Deselect All (Cmd-Opt-A)"),
    ("action.add-component", [cmd("c", shiftKey=True)], "Add Component (Cmd-Shift-C)"),
    ("action.copy-glyphname", [], "frees Cmd-Shift-C"),
    ("action.reverse-contour", [cmd("r", altKey=True, ctrlKey=True)], "Reverse Contours (Cmd-Opt-Ctrl-R)"),
    ("action.break-contour", [sc("Backspace", shiftKey=True), sc("Delete", shiftKey=True)], "Break path at node (Shift-Delete)"),
    # Join Contours keeps Fontra's Cmd-J (Jérémie, 2 Dec. 2026): Fontra has no
    # Selection to Background, Glyphs' Cmd-J.
    ("action.selection-transformation.path-operations.union", [cmd("o", shiftKey=True)], "Remove Overlap (Cmd-Shift-O)"),
    # View
    ("action.select-previous-glyph", [sc("Home")], "Previous glyph (Home, Fn-Left)"),
    ("action.select-next-glyph", [sc("End")], "Next glyph (End, Fn-Right)"),
    ("action.sidebars.toggle.selection-info", [cmd("i", shiftKey=True)], "Show Info (Cmd-Shift-I); frees Cmd-I (Font Info)"),
    ("action.sidebars.toggle.selection-transformation", [cmd("p", altKey=True)], "Palette (Cmd-Opt-P)"),
    ("actions.glyph-editor-appearance.fontra.lineMetrics", [cmd("m", shiftKey=True)], "Show Metrics (Cmd-Shift-M)"),
    ("actions.glyph-editor-appearance.fontra.guidelines", [cmd("l", shiftKey=True)], "Show Guides (Cmd-Shift-L)"),
]
# Cmd-E is Export in Glyphs: edit-all-compatible-sources moves to Shift-V (above), so Cmd-E is freed.

ROBOFONT = [
    # Glyph menu: Cmd-1..4 tools (digits kept), Cmd-( / Cmd-) glyphs, Cmd-J / J jump to glyph,
    # Cmd-I Inspector, Opt-Cmd-S Space Center, Opt-Cmd-Up/Down layers (same as Fontra).
    # Fontra reads the key of the layout (navigator.keyboard): on AZERTY the
    # keys 1 to 4 are & é " ', so each is written for both layouts.
    ("actions.tools.pointer-tool", [cmd("1"), cmd("&")], "Editing Tool (Cmd-1)"),
    ("actions.tools.pen-tool-cubic", [cmd("2"), cmd("é")], "Bezier Tool (Cmd-2)"),
    ("actions.tools.knife-tool", [cmd("3"), cmd('"'), sc("3")], "Slice Tool (Cmd-3)"),
    ("actions.tools.power-ruler-tool", [cmd("4"), cmd("'"), sc("6")], "Measurement Tool (Cmd-4)"),
    ("actions.tools.metrics-tool", [cmd("s", altKey=True), sc("5")], "Space Center (Opt-Cmd-S)"),
    # ( and ) : US layout = Shift-9 / Shift-0 ; AZERTY = keys of their own.
    ("action.select-previous-glyph", [cmd("("), cmd("9", shiftKey=True), cmd("ArrowLeft")], "Previous Glyph (Cmd-()"),
    ("action.select-next-glyph", [cmd(")"), cmd("0", shiftKey=True), cmd("ArrowRight")], "Next Glyph (Cmd-))"),
    ("action.sidebars.toggle.glyph-search", [cmd("j"), sc("j"), cmd("f")], "Jump to Glyph (Cmd-J, J)"),
    ("action.join-contours", [], "frees Cmd-J"),
]

PRESETS = {"glyphs": GLYPHS, "robofont": ROBOFONT}

# Shortcuts a browser keeps for itself (it never hands them to the page):
# taken out of the sets, with the browser that keeps them. Filled in from the
# checks by hand in Chrome, Safari and Firefox (claude/preset-raccourcis-glyphs.md,
# "Journal — session raccourcis"). Each entry: (set, action, shortcut, browsers).
BROWSER_KEPT = [
    # Cmd-1 to Cmd-4 switch tabs (Safari, 2 Dec. 2026; Chrome and Firefox do
    # the same): RoboFont's tool keys are out, on both layouts.
    *(
        ("robofont", action, cmd(key), "Safari, Chrome, Firefox: switches tabs")
        for action, keys in (
            ("actions.tools.pointer-tool", ("1", "&")),
            ("actions.tools.pen-tool-cubic", ("2", "é")),
            ("actions.tools.knife-tool", ("3", '"')),
            ("actions.tools.power-ruler-tool", ("4", "'")),
        )
        for key in keys
    ),
    # Cmd-Shift-M does nothing in Safari nor in Chrome (Chrome: switch
    # profile), checked by Jérémie, 2 Dec. 2026: Show Metrics is out; Line
    # metrics stays in View › Glyph editor appearance.
    (
        "glyphs",
        "actions.glyph-editor-appearance.fontra.lineMetrics",
        cmd("m", shiftKey=True),
        "Safari, Chrome: kept by the browser",
    ),
]


def key(s):
    mods = tuple(sorted(k for k in ("commandKey", "ctrlKey", "altKey", "shiftKey", "metaKey") if s.get(k)))
    return (s["baseKey"].lower(), mods)


def presetOf(entries):
    preset = {a: list(s) for a, s, _ in entries}
    if len(preset) != len(entries):
        raise SystemExit("an action is listed twice")
    return preset


def withoutBrowserKept(name, preset):
    for setName, action, shortcut, _ in BROWSER_KEPT:
        if setName == name and action in preset:
            preset[action] = [s for s in preset[action] if key(s) != key(shortcut)]
            left = preset[action]
            same = sorted(map(key, left)) == sorted(map(key, DEFAULTS.get(action, [])))
            if not left or same:  # nothing of the set left: Fontra's own again
                del preset[action]
    return preset


def collisions(preset):
    """Two actions with one shortcut, once the set replaces the defaults."""
    effective = dict(DEFAULTS)
    effective.update(preset)
    seen = {}
    problems = []
    for action, shortcuts in effective.items():
        for s in shortcuts:
            k = key(s)
            if k in seen and seen[k] != action:
                problems.append(f"{k}: {seen[k]} / {action}")
            seen[k] = action
    return problems


def build():
    """{file name: text} for every file this script writes."""
    files = {}
    labels = {"titles": {}, "commands": {}}
    for name, entries in PRESETS.items():
        preset = withoutBrowserKept(name, presetOf(entries))
        problems = collisions(preset)
        if problems:
            raise SystemExit(name + " collisions:\n" + "\n".join(problems))
        files[f"fontra-shortcuts-{name}.json"] = json.dumps(preset, indent=2) + "\n"
        labels["commands"][name] = {a: what for a, _, what in entries if a in preset}
        for action in preset:
            if action not in TITLES:
                raise SystemExit(f"{name}: no title for {action}")
            labels["titles"][action] = TITLES[action]
    files["shortcut-labels.json"] = json.dumps(labels, indent=2, ensure_ascii=False) + "\n"
    return files


def main(argv):
    check = "--check" in argv
    files = build()
    stale = []
    for name, text in files.items():
        path = OUT / name
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == text:
            continue
        if check:
            stale.append(name)
        else:
            OUT.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path.relative_to(OUT.parent.parent.parent.parent)}")
    if stale:
        raise SystemExit("out of date (run python3 tools/build_preset.py): " + ", ".join(stale))
    for name, entries in PRESETS.items():
        print(f"{name}: {len(withoutBrowserKept(name, presetOf(entries)))} actions, no collision")


if __name__ == "__main__":
    main(sys.argv[1:])
