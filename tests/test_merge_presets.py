"""Merge presets (R2d, session 3), without a server: the presets built into
Hive on the common catalog of the selections (tests/data), a preset made
ready to resolve (its files read, a glyph set the project does not have,
the status by its label), as listed, a list against a font's glyphs, and
hive-dev's file. Pure functions over JSON (fontra_hive.mergepresets)."""

import copy
import json

import pytest

from conftest import DATA_DIR
from fontra_hive import mergepresets, mergeselect
from fontra_hive.mergeselect import SelectionError, resolve

CATALOG = json.loads((DATA_DIR / "merge-select-catalog.json").read_text(encoding="utf-8"))
ALL = [u["key"] for u in CATALOG["units"]]


def areas(units):
    by = {tuple(u["key"]): u["area"] for u in CATALOG["units"]}
    return sorted({by[tuple(u)] for u in units})


def builtin(presetId, **kw):
    preset = mergepresets.builtin(presetId)
    return mergepresets.prepare(preset, **kw)["selection"]


# --- built into Hive -----------------------------------------------------------------------


def test_the_five_built_in():
    assert [p["name"] for p in mergepresets.BUILTIN] == [
        "Glyphs only",
        "Kerning only",
        "Font settings only",
        "Everything except font settings",
        "Approved sources only",
    ]
    for preset in mergepresets.BUILTIN:
        assert preset["id"].startswith("hive:")
        assert (preset["scope"], preset["version"], preset["files"]) == ("hive", 1, [])
    assert mergepresets.builtin("hive:nothing") is None
    # A copy: changing it changes nothing for the next one.
    mergepresets.builtin("hive:kerning-only")["selection"]["include"].clear()
    assert mergepresets.builtin("hive:kerning-only")["selection"]["include"]


def test_what_each_built_in_takes():
    taken = resolve(builtin("hive:glyphs-only"), CATALOG)["units"]
    assert areas(taken) == ["glyphInfo", "glyphs"]
    taken = resolve(builtin("hive:kerning-only"), CATALOG)["units"]
    assert taken == [u for u in ALL if u[0] in ("pair", "group")]
    taken = resolve(builtin("hive:font-settings-only"), CATALOG)["units"]
    assert areas(taken) == ["axesAndSources", "features", "fontInfo", "statusDefinitions"]
    taken = resolve(builtin("hive:everything-except-font-settings"), CATALOG)["units"]
    assert not set(areas(taken)) & set(mergepresets.FONT_SETTINGS_AREAS)
    assert ["file", "features.txt"] not in taken and ["pair", "kern", "A", "V"] in taken
    # The same as the session's own case, written by hand.
    cases = json.loads((DATA_DIR / "merge-select-cases.json").read_text(encoding="utf-8"))
    byHand = next(c for c in cases if c["name"] == "everything except font settings")
    assert taken == resolve(byHand["selection"], CATALOG)["units"]


def test_approved_sources_by_the_projects_labels():
    status4 = resolve({"include": [{"type": "status", "status": 4}]}, CATALOG)["units"]
    # No definitions in the font: Fontra's default, "Validated" (4).
    assert resolve(builtin("hive:approved-sources-only"), CATALOG)["units"] == status4
    # The project calls its own "Approved", with another value.
    definitions = [
        {"label": "In progress", "value": 0},
        {"label": "approved ", "value": 2},
        {"label": "Validated", "value": 4},
    ]
    selection = builtin("hive:approved-sources-only", statusDefinitions=definitions)
    assert selection["include"][0] == {"type": "status", "status": 2}
    taken = resolve(selection, CATALOG)["units"]
    assert taken and all(u[0] == "source" for u in taken) and taken != status4
    # Only "Validated": its value.
    selection = builtin(
        "hive:approved-sources-only", statusDefinitions=[{"label": "Validated", "value": 3}]
    )
    assert selection["include"][0] == {"type": "status", "status": 3}


def test_a_built_in_preset_named_in_the_trailer():
    selection = builtin("hive:kerning-only")
    assert selection["preset"] == {
        "id": "hive:kerning-only",
        "name": "Kerning only",
        "scope": "hive",
        "version": 1,
    }
    assert mergeselect.describe(selection) == "kerning"


# --- a preset of a project, of an organization ---------------------------------------------

LIST = "# generated\nA\nV\n永東國\nnothing-here\n"
PRESET = {
    "id": "6f1c0c3e-0000-4000-8000-000000000001",
    "name": "JIS 1 approved",
    "scope": "organization",
    "owner": "uplustype",
    "version": 7,
    "selection": {
        "version": 1,
        "include": [
            {"type": "glyphSet", "name": "JIS 1"},
            {"type": "list", "file": "f-1"},
            {"type": "area", "area": "kerning", "of": "selectedGlyphs"},
        ],
        "exclude": [{"type": "glyphSet", "name": "Kana"}],
    },
    "files": [
        {
            "id": "f-1",
            "name": "jis1.txt",
            "version": 3,
            "sha256": "ab" * 32,
            "size": len(LIST.encode()),
            "lines": 5,
            "text": LIST,
        }
    ],
}


def test_a_preset_made_ready_its_file_read():
    prepared = mergepresets.prepare(
        PRESET,
        glyphSets={"JIS 1": ["uni4E00", "uni9999"]},
        projectGlyphSets={"JIS 1", "Kana"},
        strict=False,
    )
    selection = prepared["selection"]
    rule = selection["include"][1]
    assert rule["text"] == LIST
    assert rule["file"] == {"id": "f-1", "name": "jis1.txt", "version": 3, "sha256": "ab" * 32}
    assert selection["include"][0]["glyphs"] == ["uni4E00", "uni9999"]
    # Kana exists here, but the browser did not read it: to read.
    assert prepared["glyphSetsToRead"] == ["Kana"]
    assert selection["exclude"] == []
    assert selection["preset"]["name"] == "JIS 1 approved"
    assert prepared["inapplicable"] == []
    # The preset itself is untouched.
    assert "text" not in PRESET["selection"]["include"][1]
    resolved = resolve(selection, CATALOG)
    assert {"A", "V", "uni4E00", "uni6771", "uni570B", "uni6C38"} <= set(resolved["glyphs"])
    assert ["pair", "kern", "A", "V"] in resolved["units"]
    # The list's fingerprint names its file (partial-merges/ keeps it).
    [listed] = mergeselect.list_fingerprints(selection)
    assert listed["file"]["id"] == "f-1" and listed["entries"] == 4
    words = mergeselect.describe(selection)
    assert words.startswith("glyph set JIS 1, the list jis1.txt (4 lines)")


def test_a_glyph_set_the_project_does_not_have_is_inapplicable():
    prepared = mergepresets.prepare(PRESET, projectGlyphSets={"Kana"}, glyphSets={"Kana": ["kana"]})
    assert prepared["inapplicable"] == [
        {
            "part": "include",
            "index": 0,
            "type": "glyphSet",
            "name": "JIS 1",
            "reason": "This project has no glyph set called JIS 1.",
        }
    ]
    selection = prepared["selection"]
    # The other rules apply.
    assert [r["type"] for r in selection["include"]] == ["list", "area"]
    assert selection["exclude"] == [{"type": "glyphSet", "name": "Kana", "glyphs": ["kana"]}]
    assert "kana" not in resolve(selection, CATALOG)["glyphs"]


def test_a_merge_needs_the_glyphs_of_a_glyph_set_the_project_has():
    with pytest.raises(SelectionError, match="JIS 1 comes with its glyph names"):
        mergepresets.prepare(PRESET, projectGlyphSets={"JIS 1"}, strict=True)


def test_the_browsers_selection_made_from_a_preset():
    """With the browser's selection (the preset, changed in the dialog), the
    lists' texts still come from the preset, never from the browser."""
    browsers = copy.deepcopy(PRESET["selection"])
    browsers["include"][0]["glyphs"] = ["A"]
    browsers["include"][1] = {"type": "list", "file": {"id": "f-1"}, "text": "B\n"}
    browsers["exclude"] = []
    selection = mergepresets.prepare(PRESET, selection=browsers)["selection"]
    assert selection["include"][1]["text"] == LIST
    browsers["include"][1] = {"type": "list", "file": "f-other"}
    with pytest.raises(SelectionError, match="not the preset's"):
        mergepresets.prepare(PRESET, selection=browsers)


def test_as_listed_without_the_texts():
    listed = mergepresets.summary(PRESET, projectGlyphSets={"Kana"})
    assert "text" not in listed["files"][0]
    assert listed["files"][0]["lines"] == 5
    assert listed["inapplicable"] == [{"part": "include", "index": 0, "name": "JIS 1"}]
    assert mergepresets.summary(PRESET, {"JIS 1", "Kana"})["inapplicable"] == []
    assert "inapplicable" not in mergepresets.summary(PRESET)


def test_what_the_font_says():
    data = json.dumps(
        {
            "customData": {
                "fontra.projectGlyphSets": [
                    {"name": "JIS 1", "url": "https://example.com/jis1.txt"},
                    {"url": "no name"},
                ],
                "fontra.sourceStatusFieldDefinitions": [{"label": "Approved", "value": 4}],
            }
        }
    ).encode()
    custom = mergepresets.font_custom_data(data)
    assert mergepresets.glyph_set_names(custom, {}) == {"JIS 1"}
    assert mergepresets.status_definitions(custom) == [{"label": "Approved", "value": 4}]
    assert mergepresets.font_custom_data(None) == {}
    assert mergepresets.font_custom_data(b"not json") == {}


# --- a list against a font ------------------------------------------------------------------


def test_a_list_against_the_glyphs_of_a_branch():
    glyphMap = {f"uni{0x4E00 + i:04X}": [0x4E00 + i] for i in range(3000)}
    text = "".join(chr(0x4E00 + i) + "\n" for i in range(3000))
    text += "".join(f"U+{0x9F00 + i:04X}\n" for i in range(12))
    found = mergepresets.list_match(text, glyphMap)
    assert found == {
        "lines": 3012,
        "entries": 3012,
        "glyphs": 3000,
        "unmatched": {"count": 12, "entries": [f"U+{0x9F00 + i:04X}" for i in range(12)]},
    }


# --- hive-dev ----------------------------------------------------------------------------------


def test_the_development_files_presets():
    data = {
        "projects": {
            "Mutator": {
                "owner": "org",
                "mergePresets": [
                    {
                        "id": "p-1",
                        "name": "List",
                        "selection": {"include": [{"type": "list", "file": "f"}]},
                        "files": [{"id": "f", "name": "l.txt", "text": "A\nB\n"}],
                    },
                    {"name": "no id: left out"},
                ],
            },
            "Other": {"owner": "elsewhere"},
        },
        "organizations": {
            "org": {"mergePresets": [{"id": "o-1", "name": "Org", "version": 4}]},
            "elsewhere": {"mergePresets": [{"id": "x", "name": "Not ours"}]},
        },
    }
    found = mergepresets.dev_presets(data, "Mutator")
    assert [(p["id"], p["scope"], p["owner"], p["version"]) for p in found] == [
        ("p-1", "project", "Mutator", 1),
        ("o-1", "organization", "org", 4),
    ]
    assert found[0]["files"][0]["lines"] == 2
    assert len(found[0]["files"][0]["sha256"]) == 64
    assert mergepresets.dev_presets(data, "Nothing") == []
