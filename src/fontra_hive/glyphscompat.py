"""The project's option *GlyphsApp-compatible* (Jérémie's decisions of
13 December 2026, 9 h 23 – 9 h 57, ``claude/brief-g3-creer-depuis-hive.md``
§ 3, lot g3-s5).

Hive does not impose GlyphsApp's model on a font that does not come from
GlyphsApp, and an export never changes nor loses a setting of the font. So
the model of G3 (a pair of a rule is a bracket, a bracket goes with rvrn, a
rule GlyphsApp cannot write as a bracket is refused, *Add bracket layer* and
*Make it a bracket* in the GlyphsApp panel) is the projects' that have this
option. Without it, the behaviour before G3: a rule stays a rule (the rules
are *Font settings*, Jérémie's answer of 13 December 2026, 11 h 18), the
rule processing is free, and the export writes as G2 did.

The option is kept **in the font** (:data:`KEY` in the font's
``customData``), so that it follows the branches, the Git repository, the
export and a deployment without hive-api:

- off by default; on when a project is made by the import of a ``.glyphs``
  (or ``.glyphspackage``); an import into an existing project (a branch, the
  default branch) keeps the project's;
- a font that keeps none (a project from before the option, a branch
  only the pull writes, ``upstream/…``) is read by the rule of the
  fallback: on when the **first commit** of the project's default branch
  (the import that made the project) has the Glyphs source of an import
  (``hive/glyphs/``), off otherwise (:func:`on_at`, :func:`project_template`;
  lot g3-corr7: no longer its head, which a merge or a *Restore* moves).
  Nothing is written for it,
  ever: not at its first loading, nor anywhere else (Jérémie's decision of
  13 December 2026, lot g3-s5b). The option is written only by an admin's
  ``PUT`` and by the import that makes a project;
- only the project's admins change it, in *Project settings*, by a route of
  the server that checks it (``/api/hive/projects/<name>/glyphsapp-compatible``),
  written into every branch but those that follow the remote repository
  (Jérémie's answer of 13 December 2026, 11 h 18). A change of the font
  that writes it is refused for everyone (:func:`written`); wherever Hive
  writes ``font-data.json`` outside the editor (a *Restore* of the whole
  font, a recipe's ``hive-write``, a merge whole or of a part, the pull of
  the remote repository), the file written keeps it as the target has it,
  presence included (:func:`kept_as_head`, :func:`as_target`; audit G3R4-1).

Turning it on or off changes nothing else in the font: the rules stay as
they are, the brackets already made stay glyphs and rules.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import copy
import json
import pathlib
from typing import Callable

KEY = "com.fontrahive.glyphsappCompatible"
FONT_DATA = "font-data.json"

# Said when a change of the font writes the option.
REFUSED = (
    "GlyphsApp-compatible is changed in Project settings, by the project's admins: nothing changed."
)
# Said when the GlyphsApp model is asked of a project without the option.
OFF = (
    "This project is not GlyphsApp-compatible: its rules stay rules. "
    "An admin of the project can turn GlyphsApp-compatible on in Project settings."
)


def kept(customData) -> bool | None:
    """The option as the font keeps it (None: not set yet)."""
    if not isinstance(customData, dict):
        return None
    value = customData.get(KEY)
    return value if isinstance(value, bool) else None


def is_on(customData, hasTemplate: bool | Callable[[], bool]) -> bool:
    """The option of a font: as it keeps it, else whether its version has
    the Glyphs source of an import (``hasTemplate``: a value, or a function
    asked only when the font keeps nothing)."""
    value = kept(customData)
    if value is not None:
        return value
    return bool(hasTemplate() if callable(hasTemplate) else hasTemplate)


def words(on: bool) -> str:
    return "on" if on else "off"


# --- font-data.json ----------------------------------------------------------------


def _serialize(data) -> bytes:
    # The same serialisation as Fontra's .fontra backend (_writeFontData).
    return (json.dumps(data, indent=0, ensure_ascii=False) + "\n").encode("utf-8")


def font_data_with(data: bytes | None, value: bool | None) -> bytes:
    """``font-data.json`` with the option set to ``value`` (None: taken
    out); nothing else changed."""
    font = json.loads(data) if data else {}
    if not isinstance(font, dict):
        raise ValueError("font-data.json is not an object")
    customData = font.get("customData")
    customData = dict(customData) if isinstance(customData, dict) else {}
    if value is None:
        customData.pop(KEY, None)
    else:
        customData[KEY] = bool(value)
    if customData:
        font["customData"] = customData
    else:
        font.pop("customData", None)
    return _serialize(font)


def custom_data_of(data: bytes | None) -> dict:
    try:
        font = json.loads(data) if data else {}
    except ValueError:
        return {}
    customData = font.get("customData") if isinstance(font, dict) else None
    return customData if isinstance(customData, dict) else {}


# --- a version of a project (a git store) ------------------------------------------


def kept_at(store, commit: str) -> bool | None:
    try:
        data = store.read_file(commit, FONT_DATA)
    except KeyError:
        return None
    return kept(custom_data_of(data))


# The rule of the fallback, once per project (lot g3-corr7): ``{(repository,
# default branch): (first commit, whether it has the Glyphs source)}``.
_ORIGINS: dict[tuple[str, str], tuple[str, bool]] = {}
_ORIGINS_ENTRIES = 4096


def _first_commit(store, sha: str) -> str:
    first = getattr(store, "first_commit", None)
    return first(sha) if first is not None else sha


def _known(store, sha: str) -> bool:
    """Whether the repository still holds the commit ``sha`` (a project
    removed and made again under the same name does not)."""
    repo = getattr(store, "repo", None)
    if repo is None:
        return False
    try:
        return sha.encode("utf-8") in repo.object_store
    except Exception:
        return False


def project_template(store, default: str | None, commit: str | None = None) -> bool:
    """The rule of the fallback: whether the **first commit** of the
    project's default branch ``default`` (the import that made the project)
    has the Glyphs source of an import (``hive/glyphs/``).

    A fact that no longer moves (audit G3R4-2, piste (a), Jérémie's decision
    of 13 December 2026): a merge, a *Restore* of the whole font or an import
    into the default branch change its head, never its first commit; only
    an admin's ``PUT`` changes the option of a project that keeps none. Read
    once per project and kept (the server reads it at each change of the
    font, ``editIncremental`` included). Nothing is written.

    Without that branch (none given, or not there), the first commit of the
    version ``commit`` itself is read (False without one either)."""
    key = None
    path = getattr(store, "path", None)
    if default and path is not None:
        key = (str(path), default)
        found = _ORIGINS.get(key)
        if found is not None and _known(store, found[0]):
            return found[1]
    head = store.head(default) if default else None
    if head is None:
        key = None  # not the default branch's: not kept
        head = commit
    if head is None:
        return False
    first = _first_commit(store, head)
    value = store.glyphs_template(first) is not None
    if key is not None:
        if len(_ORIGINS) >= _ORIGINS_ENTRIES:
            _ORIGINS.pop(next(iter(_ORIGINS)))
        _ORIGINS[key] = (first, value)
    return value


def on_at(store, commit: str, default: str | None = None) -> bool:
    """The option of the font at ``commit``: as it keeps it, else the rule
    of the fallback, read on the project's default branch ``default``."""
    try:
        data = store.read_file(commit, FONT_DATA)
    except KeyError:
        data = None
    return is_on(custom_data_of(data), lambda: project_template(store, default, commit))


def on_at_branch(store, branch: str, default: str | None = None) -> bool | None:
    """The option at the head of ``branch`` (None: no such branch), the
    rule of the fallback read on ``default`` (the project's default
    branch; ``branch`` itself when not given)."""
    head = store.head(branch)
    return None if head is None else on_at(store, head, default or branch)


def as_target(data: bytes | None, targetData: bytes | None) -> bytes | None:
    """``font-data.json`` ``data`` with the option as ``targetData`` (the
    target's ``font-data.json``) has it, presence included (audit G3R4-1):
    the same bytes when it already has, or when ``data`` is not a font's
    ``font-data.json`` (None stays None)."""
    if data is None:
        return None
    want = kept(custom_data_of(targetData))
    if kept(custom_data_of(data)) == want:
        return data
    try:
        return font_data_with(data, want)
    except ValueError:
        return data


def kept_as_head(changes: dict, headData: bytes | None) -> dict:
    """``changes`` (``{path: bytes or None}``) with ``font-data.json`` keeping
    the option as the head has it, presence included: an older version of
    it (a *Restore* of the whole font), a recipe's font (``hive-write``), the
    remote repository's (a pull) does not turn it on or off; only the
    admins do, in Project settings (audit G3R4-1). Without a change of
    ``font-data.json``, or once it is the head's own, nothing else moves:
    a ``font-data.json`` that becomes the head's is left out."""
    data = changes.get(FONT_DATA)
    if data is None:
        return changes
    new = as_target(data, headData)
    if new is data:
        return changes
    out = dict(changes)
    if headData is not None and new == headData:
        del out[FONT_DATA]
    else:
        out[FONT_DATA] = new
    return out


# --- a .fontra package (an import, a backend on disk) -------------------------------


def package_template(package) -> bool:
    from .glyphsexport import template_in

    return template_in(pathlib.Path(package)) is not None


def package_on(package) -> bool:
    """The option a package brings: as it keeps it (a ``.fontra`` exported
    from Hive), else whether it has the Glyphs source of an import (a
    ``.glyphs`` imported: on; a UFO, a TTF…: off)."""
    path = pathlib.Path(package) / FONT_DATA
    data = path.read_bytes() if path.is_file() else None
    return is_on(custom_data_of(data), lambda: package_template(package))


def stamp_package(package, value: bool | None) -> None:
    """Set the option in a package's ``font-data.json`` (blocking); None:
    taken out (an import into a project that keeps none: nothing is
    written for it, lot g3-s5b)."""
    path = pathlib.Path(package) / FONT_DATA
    data = path.read_bytes() if path.is_file() else None
    want = None if value is None else bool(value)
    if kept(custom_data_of(data)) == want and (data is not None or want is None):
        return
    path.write_bytes(font_data_with(data, want))


def backend_has_template(backend) -> bool:
    """Whether the version a backend holds has the Glyphs source of an
    import: Hive's git backend (its branch's head), or a ``.fontra`` package
    on disk (tools, tests). The server reads the project's default branch
    instead (:func:`project_template`); this is for a font alone."""
    store, tree = getattr(backend, "store", None), getattr(backend, "tree", None)
    if store is not None and tree is not None and hasattr(store, "glyphs_template"):
        return store.glyphs_template(tree.commit_sha) is not None
    path = getattr(backend, "path", None)
    if path is not None:
        try:
            return package_template(path)
        except OSError:
            return False
    return False


# --- a change of the font -------------------------------------------------------------


def written(change, customDataBefore) -> bool:
    """Whether ``change`` (a change of Fontra, from the font) writes the
    option: set, changed or taken out, alone or with the whole custom data."""
    from fontra.core.changes import applyChange, filterChangePattern

    if not change:
        return False
    part = filterChangePattern(change, {"customData": None})
    if not part or ("f" not in part and not part.get("c")):
        return False
    before = dict(customDataBefore) if isinstance(customDataBefore, dict) else {}
    root = {"customData": copy.deepcopy(before)}
    try:
        applyChange(root, part)
    except Exception:
        # Not a change this reads: the option might be in it.
        return True
    after = root.get("customData")
    after = after if isinstance(after, dict) else {}
    return (KEY in before, before.get(KEY)) != (KEY in after, after.get(KEY))
