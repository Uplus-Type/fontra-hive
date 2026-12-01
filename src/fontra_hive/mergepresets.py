"""Merge presets (R2d, B.3): a selection kept under a name, for a project, for
an organization (hive-api keeps both, with their ``.txt`` lists), or built
into Hive (here, read-only).

A preset carries a selection of :mod:`fontra_hive.mergeselect` as it is.
Before it is resolved, :func:`prepare` makes it one the rules read on this
project's font:

- a list rule naming one of the preset's files (``{"type": "list", "file":
  <id>}``) gets the file's text, and ``file`` becomes ``{"id", "name",
  "version", "sha256"}`` (``partial-merges/`` keeps it with the list's
  fingerprint);
- a glyph set rule names a project glyph set (``fontra.projectGlyphSets``):
  its glyphs are those the browser read (the server never fetches a glyph
  set); one the project does not have is said **inapplicable** and left
  out, the other rules apply (an organization's preset, used in a project
  without that glyph set);
- a status rule with ``labels`` takes the value of the first of these
  labels among the project's status definitions (the built-in *Approved
  sources only*: "Approved", else Fontra's "Validated"), else keeps its
  ``status``; the labels go;
- a rule in a form Hive no longer reads (a pattern with stars inside, lists
  of statuses, sources or authors, a source by axis: before R2d's re-check,
  :func:`fontra_hive.mergeselect.rule_problem`) is said **inapplicable**
  and left out, as a glyph set the project does not have; the same rule
  sent by the browser is refused (422);
- ``selection["preset"]`` says which preset, so that the commit's
  ``Hive-Selection`` trailer names it.

A preset gives no right: its selection goes through the same guards as any
other (``merge`` or ``edit``, the domains of R2c, the branch's access).

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import copy
import json

from . import mergeselect

BUILTIN_PREFIX = "hive:"
HIVE = "hive"
PROJECT_GLYPH_SETS_KEY = "fontra.projectGlyphSets"
STATUS_DEFINITIONS_KEY = "fontra.sourceStatusFieldDefinitions"
FONT_SETTINGS_AREAS = ("fontInfo", "axesAndSources", "features", "statusDefinitions")


class PresetChanged(Exception):
    """The preset changed (or went) since the browser read it: 409."""


def _areas(*areas):
    return [{"type": "area", "area": a} for a in areas]


# Built into Hive (§3 B.3): read-only, listed with the project's and the
# organization's, the same everywhere.
BUILTIN = [
    {
        "id": "hive:glyphs-only",
        "name": "Glyphs only",
        "selection": {"version": 1, "include": _areas("glyphs", "glyphInfo")},
    },
    {
        "id": "hive:kerning-only",
        "name": "Kerning only",
        "selection": {"version": 1, "include": _areas("kerning")},
    },
    {
        "id": "hive:font-settings-only",
        "name": "Font settings only",
        "selection": {"version": 1, "include": _areas(*FONT_SETTINGS_AREAS)},
    },
    {
        "id": "hive:everything-except-font-settings",
        "name": "Everything except font settings",
        "selection": {
            "version": 1,
            "include": [{"type": "everything"}],
            "exclude": _areas(*FONT_SETTINGS_AREAS),
        },
    },
    {
        "id": "hive:approved-sources-only",
        "name": "Approved sources only",
        "selection": {
            "version": 1,
            # Fontra's default definitions call the last status "Validated" (4).
            "include": [{"type": "status", "labels": ["Approved", "Validated"], "status": 4}],
        },
    },
]
for _preset in BUILTIN:
    _preset.update(scope=HIVE, owner="Hive", version=1, files=[])


def builtin(presetId: str) -> dict | None:
    for preset in BUILTIN:
        if preset["id"] == presetId:
            return copy.deepcopy(preset)
    return None


def is_builtin(presetId) -> bool:
    return isinstance(presetId, str) and presetId.startswith(BUILTIN_PREFIX)


# --- what the project's font says ------------------------------------------------------


def font_custom_data(data: bytes | None) -> dict:
    """``customData`` of a ``font-data.json`` (empty when unreadable)."""
    if not data:
        return {}
    try:
        fontData = json.loads(data)
    except ValueError:
        return {}
    custom = fontData.get("customData") if isinstance(fontData, dict) else None
    return custom if isinstance(custom, dict) else {}


def glyph_set_names(*customs: dict) -> set[str]:
    """The names of the project glyph sets of these fonts (the branches of a
    merge: either may have one)."""
    names = set()
    for custom in customs:
        for entry in custom.get(PROJECT_GLYPH_SETS_KEY) or []:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                names.add(entry["name"])
    return names


# What the browser needs to read a project glyph set as Fontra reads it
# (fontra-core/src/glyphsets-controller.js, fetchGlyphSet): its address and
# its options. Nothing else of the entry is sent.
GLYPH_SET_FIELDS = {
    "url": (str,),
    "dataFormat": (str,),
    "commentChars": (str,),
    "hasHeader": (bool,),
    "glyphNameColumn": (str, int, float),
    "codePointColumn": (str, int, float),
    "codePointIsDecimal": (bool,),
}


def glyph_set_infos(*customs: dict) -> dict[str, dict]:
    """``{name: {"name", "url", options…}}`` of the project glyph sets of
    these fonts, the first font's entry first (the target of a merge, then
    the branch). Only the address and the options, as stored: **the server
    never fetches the address**, the browser does, as Fontra's overview."""
    infos: dict[str, dict] = {}
    for custom in customs:
        for entry in custom.get(PROJECT_GLYPH_SETS_KEY) or []:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            if not isinstance(name, str) or name in infos:
                continue
            info = {"name": name}
            for key, kinds in GLYPH_SET_FIELDS.items():
                value = entry.get(key)
                if isinstance(value, kinds) and (bool in kinds or not isinstance(value, bool)):
                    info[key] = value
            infos[name] = info
    return infos


def status_definitions(*customs: dict) -> list[dict]:
    found = []
    for custom in customs:
        for entry in custom.get(STATUS_DEFINITIONS_KEY) or []:
            if isinstance(entry, dict) and isinstance(entry.get("label"), str):
                found.append(entry)
    return found


# --- a preset, ready to resolve -------------------------------------------------------------


def identity(preset: dict) -> dict:
    """What ``selection["preset"]`` keeps: the trailer names it."""
    return {
        "id": preset.get("id"),
        "name": preset.get("name"),
        "scope": preset.get("scope"),
        "version": preset.get("version"),
    }


def _file_of(preset: dict, fileId) -> dict | None:
    for file in preset.get("files") or []:
        if isinstance(file, dict) and file.get("id") == fileId:
            return file
    return None


def _fill_list(rule: dict, preset: dict) -> dict | None:
    """A list rule with its file's text; None: the file is not the preset's."""
    fileId = rule.get("file")
    if isinstance(fileId, dict):
        fileId = fileId.get("id")
    if fileId is None:
        return rule
    file = _file_of(preset, fileId)
    if file is None or not isinstance(file.get("text"), str):
        return None
    return dict(
        rule,
        text=file["text"],
        file={
            "id": file["id"],
            "name": file.get("name"),
            "version": file.get("version"),
            "sha256": file.get("sha256"),
        },
    )


def _status_value(rule: dict, definitions: list[dict]):
    for label in rule.get("labels") or []:
        for definition in definitions:
            if (
                isinstance(label, str)
                and definition.get("label", "").strip().lower() == label.strip().lower()
            ):
                return definition.get("value")
    return None


def _without_labels(rule):
    """A status rule as it is read once its labels are looked up."""
    if isinstance(rule, dict) and rule.get("type") == "status" and "labels" in rule:
        return {k: v for k, v in rule.items() if k != "labels"}
    return rule


def form_problem(rule) -> str | None:
    """What makes a preset's rule one Hive does not read (its labels
    aside), in a sentence; None: it reads it."""
    return mergeselect.rule_problem(_without_labels(rule))


def prepare(
    preset: dict,
    *,
    selection: dict | None = None,
    glyphSets: dict | None = None,
    projectGlyphSets: set[str] = frozenset(),
    statusDefinitions: list[dict] = (),
    strict: bool = False,
) -> dict:
    """The selection of ``preset`` (or ``selection``, the browser's, made
    from it: its lists' files are read from the preset all the same) ready
    for :func:`fontra_hive.mergeselect.resolve`.

    ``glyphSets``: ``{name: [glyph names]}`` the browser read. ``strict``
    (a merge): a glyph set the project has but whose glyphs were not sent
    is refused (:class:`fontra_hive.mergeselect.SelectionError`); otherwise
    (a preview) it is listed in ``glyphSetsToRead``.

    Returns ``{"selection", "inapplicable": [{"part", "index", "type",
    "name", "reason"}], "glyphSetsToRead": [names]}``."""
    source = selection if selection is not None else preset.get("selection") or {}
    if not isinstance(source, dict):
        raise mergeselect.SelectionError("A selection is an object.")
    chosen = copy.deepcopy(source)
    glyphSets = glyphSets if isinstance(glyphSets, dict) else {}
    inapplicable: list[dict] = []
    toRead: list[str] = []
    for part in ("include", "exclude"):
        rules = chosen.get(part, [])
        if not isinstance(rules, list):
            continue  # mergeselect says what is wrong
        kept = []
        for index, rule in enumerate(rules):
            if not isinstance(rule, dict):
                kept.append(rule)
                continue
            kind = rule.get("type")
            if kind == "list":
                filled = _fill_list(rule, preset)
                if filled is None:
                    raise mergeselect.SelectionError("This list's file is not the preset's.")
                rule = filled
            elif kind == "glyphSet" and rule.get("glyphs") is None:
                name = rule.get("name")
                given = glyphSets.get(name) if isinstance(name, str) else None
                if isinstance(given, list) and all(isinstance(n, str) for n in given):
                    rule = dict(rule, glyphs=given)
                elif name not in projectGlyphSets:
                    inapplicable.append(
                        {
                            "part": part,
                            "index": index,
                            "type": kind,
                            "name": name,
                            "reason": f"This project has no glyph set called {name}.",
                        }
                    )
                    continue
                elif strict:
                    raise mergeselect.SelectionError(
                        f"The glyph set {name} comes with its glyph names: look again."
                    )
                else:
                    if name not in toRead:
                        toRead.append(name)
                    continue
            elif kind == "status" and "labels" in rule:
                value = _status_value(rule, list(statusDefinitions))
                rule = _without_labels(rule)
                if value is not None:
                    rule = dict(rule, status=value)
            problem = mergeselect.rule_problem(rule)
            if problem is not None:
                if selection is not None:
                    # The browser's: it reads the same forms.
                    raise mergeselect.SelectionError(problem)
                inapplicable.append(
                    {
                        "part": part,
                        "index": index,
                        "type": kind,
                        "name": rule.get("name") if kind == "glyphSet" else None,
                        "reason": problem,
                    }
                )
                continue
            kept.append(rule)
        chosen[part] = kept
    if preset.get("id") is not None:
        chosen["preset"] = identity(preset)
    return {"selection": chosen, "inapplicable": inapplicable, "glyphSetsToRead": toRead}


def summary(preset: dict, projectGlyphSets: set[str] | None = None) -> dict:
    """A preset as listed (no file's text); with ``projectGlyphSets``, the
    rules this project cannot apply: a glyph set it does not have, a rule in
    a form Hive no longer reads (the preview says why)."""
    data = {
        key: copy.deepcopy(preset.get(key))
        for key in ("id", "name", "scope", "owner", "version", "selection")
    }
    data["files"] = [
        {k: v for k, v in file.items() if k != "text"}
        for file in preset.get("files") or []
        if isinstance(file, dict)
    ]
    if projectGlyphSets is not None:
        data["inapplicable"] = [
            {"part": part, "index": index, "name": rule.get("name")}
            for part in ("include", "exclude")
            for index, rule in enumerate((preset.get("selection") or {}).get(part) or [])
            if _inapplicable_reason(rule, projectGlyphSets) is not None
        ]
    return data


def _inapplicable_reason(rule, projectGlyphSets) -> str | None:
    """Why a preset's rule is left out in this project (None: it applies)."""
    if not isinstance(rule, dict):
        return None
    if (
        rule.get("type") == "glyphSet"
        and rule.get("glyphs") is None
        and rule.get("name") not in projectGlyphSets
    ):
        return f"This project has no glyph set called {rule.get('name')}."
    return form_problem(rule)


def list_match(text: str, glyphMap: dict) -> dict:
    """A list against a font's glyphs (the page, after an upload): its
    lines, the glyphs it gives, what matched nothing."""
    catalog = {"version": mergeselect.CATALOG_VERSION, "glyphMap": glyphMap}
    try:
        resolved = mergeselect.resolve({"include": [{"type": "list", "text": text}]}, catalog)
    except mergeselect.SelectionTooLarge as error:
        # Beyond a selection's budget: said, nothing counted.
        return {
            "lines": mergeselect.count_lines(text),
            "entries": len(mergeselect.list_lines(text)),
            "glyphs": 0,
            "unmatched": {"count": 0, "entries": []},
            "error": str(error),
        }
    unmatched = resolved["unmatched"][0] if resolved["unmatched"] else {"count": 0, "entries": []}
    return {
        "lines": mergeselect.count_lines(text),
        "entries": len(mergeselect.list_lines(text)),
        "glyphs": len(resolved["glyphs"]),
        "unmatched": {"count": unmatched["count"], "entries": unmatched["entries"]},
    }


# --- hive-dev: the development file -----------------------------------------------------------


def dev_presets(data: dict, project: str) -> list[dict]:
    """hive-dev (no hive-api): the presets of the development file,
    ``projects.<name>.mergePresets`` and ``organizations.<owner>.mergePresets``,
    in hive-api's shape (files with their ``text``)."""
    import hashlib

    info = (data.get("projects") or {}).get(project) or {}
    found: list[dict] = []

    def add(entries, scope, owner):
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                continue
            files = []
            for file in entry.get("files") or []:
                if not isinstance(file, dict) or not isinstance(file.get("id"), str):
                    continue
                text = file.get("text") if isinstance(file.get("text"), str) else ""
                data = text.encode("utf-8")
                files.append(
                    {
                        "id": file["id"],
                        "name": file.get("name") or "list.txt",
                        "version": file.get("version", 1),
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "size": len(data),
                        "lines": mergeselect.count_lines(text),
                        "text": text,
                    }
                )
            found.append(
                {
                    "id": entry["id"],
                    "name": entry.get("name") or entry["id"],
                    "scope": scope,
                    "owner": owner,
                    "version": entry.get("version", 1),
                    "selection": entry.get("selection") or {},
                    "files": files,
                }
            )

    add(info.get("mergePresets"), "project", project)
    owner = info.get("owner")
    org = (data.get("organizations") or {}).get(owner or "")
    if isinstance(org, dict):
        add(org.get("mergePresets"), "organization", owner)
    return found
