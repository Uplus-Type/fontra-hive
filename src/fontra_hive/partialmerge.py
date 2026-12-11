"""Merging a part of a branch (*Merge only…*, *Take from branch…*): what was
taken, the base of each unit taken, the catalog the selection is resolved
on, what would not hold together, and the commit.

**Never two parents.** A merge of a part of a branch is a commit with one
parent, as a cherry-pick: two parents would tell git that the whole branch
is in the target, the merge base would move, and what was left out would
be lost at the next merge without a word.

**What was taken** is kept on ``refs/hive/meta``, beside ``branches.json``:
``partial-merges/<sha of the commit>.json`` holds every unit taken (by
file), the selection, the fingerprints of its lists; the branch's
information lists its partial merges (``partialMerges``: commit, target,
the branch's head then, when, by whom).

**The base per unit.** At the next merge between the same two branches,
either way (the rest of the branch, *Update from main*), a unit taken is
compared with the version taken (the branch's, at its head then), not with
the old merge base (:class:`fontra_hive.merge.UnitMerge`). A partial merge
stops counting once the merge base holds it (the target merged into the
branch, the branch merged whole).

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict

from . import fontdiff, mergeselect, mergeunits
from .fontdiff import FONT_DATA, FONT_FILES, KERNING_FILE
from .merge import GLYPH_INFO_FILE
from .gitstore import _b, glyphs_trailer, hive_glyphs, one_line
from .merge import MISSING, UnitMerge, _read_glyph_info
from .yielding import pause

PARTIAL_MERGES_DIR = "partial-merges"
RECORD_VERSION = 1
# The Hive-Glyphs trailer lists the glyphs of a partial merge up to this
# many (more: no trailer, the glyph history reads the trees: always right).
MAX_TRAILER_GLYPHS = 200
MAX_BODY_LINES = 12
SOURCE_STATUS_KEY = mergeunits.SOURCE_STATUS_KEY


def record_path(sha: str) -> str:
    return f"{PARTIAL_MERGES_DIR}/{sha}.json"


# --- small caches, for the threads of HistoryWork ------------------------------------------


class _Memo:
    """At most ``size`` entries, the oldest forgotten first; safe for
    threads. Keys name what never changes (object ids)."""

    def __init__(self, size: int):
        self.size = size
        self._data: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key, default=None):
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                return self._data[key]
        return default

    def put(self, key, value):
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.size:
                self._data.popitem(last=False)
        return value


_ANCESTRY = _Memo(20_000)
_RECORDS = _Memo(2_000)
_COMPONENTS = _Memo(400_000)  # glyph blob -> the components it uses
_TREES = _Memo(8)  # (repository, commit) -> its tree, for the base per unit


def is_ancestor(store, ancestor: str, descendant: str) -> bool:
    """Whether ``ancestor`` is ``descendant`` or one of its ancestors: the
    commits of ``ancestor`` that ``descendant`` lacks (none, then)."""
    if ancestor == descendant:
        return True
    key = (ancestor, descendant)
    known = _ANCESTRY.get(key)
    if known is None:
        try:
            walker = store.repo.get_walker(include=[_b(ancestor)], exclude=[_b(descendant)])
            known = next(iter(walker), None) is None
        except KeyError:
            known = False
        _ANCESTRY.put(key, known)
    return known


# --- what was taken -------------------------------------------------------------------------


def records(store, source: str, target: str, info: dict | None = None) -> list[dict]:
    """The partial merges between two branches, either way, oldest first:
    ``{"commit", "into", "head", "at", "by", "from"}``."""
    info = store.branch_info() if info is None else info
    found = []
    for branch, other in ((source, target), (target, source)):
        meta = info.get(branch)
        if not isinstance(meta, dict):
            continue
        for record in meta.get("partialMerges") or []:
            if isinstance(record, dict) and record.get("into") == other:
                found.append(dict(record, **{"from": branch}))
    return sorted(found, key=lambda r: (r.get("at") or 0, r.get("commit") or ""))


def applicable(store, found: list[dict], heads: dict[str, str], base: str | None) -> list[dict]:
    """The partial merges that still count for a merge whose merge base is
    ``base`` (``heads``: branch -> head): their commit is in the history of
    the branch they went into, and the merge base holds neither it nor the
    branch's head then (a merge of the whole branch, the target merged into
    the branch: the merge base says it all from then on)."""
    if base is None:
        return []
    kept = []
    for record in found:
        commit, head = record.get("commit"), record.get("head")
        into = heads.get(record.get("into"))
        if not (isinstance(commit, str) and isinstance(head, str) and into):
            continue
        if not is_ancestor(store, commit, into):
            continue
        if is_ancestor(store, commit, base) or is_ancestor(store, head, base):
            continue
        kept.append(record)
    return kept


def load_record(store, commit: str) -> dict | None:
    cached = _RECORDS.get((str(store.path), commit))
    if cached is not None:
        return cached
    data = store.meta_file(record_path(commit))
    if data is None:
        return None
    try:
        record = json.loads(data)
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    return _RECORDS.put((str(store.path), commit), record)


def _units_of_path(path: str, data: bytes | None, units: list[tuple]) -> dict:
    name = units[0][1] if units and units[0][0] in ("glyph", "source") else None
    return mergeunits.units_of(path, data, name=name, keyed=mergeunits.keyable(data))


def base_values(store, kept: list[dict]) -> dict[str, dict]:
    """``{path: {unit: value}}``: the version taken of each unit the partial
    merges took, the latest one when a unit was taken twice."""
    values: dict[str, dict] = {}
    for record in kept:
        data = load_record(store, record["commit"])
        if data is None:
            continue
        # The branch's tree then, listed once (a lookup per file would read
        # a CJK font's glyphs/ folder, tens of thousands of entries, each time).
        tree = tree_at(store, record["head"])
        for path, units in (data.get("paths") or {}).items():
            pause()
            units = [u for u in (mergeunits.from_json(x) for x in units) if u is not None]
            if not units:
                continue
            blob = tree.get(path)
            at = _units_of_path(path, store.read_blob(blob) if blob else None, units)
            mine = values.setdefault(path, {})
            for unit in units:
                mine[unit] = at.get(unit, MISSING)
    return values


def tree_at(store, sha: str) -> dict[str, str]:
    """``path -> blob`` of a commit, kept (a commit never changes)."""
    key = (str(store.path), sha)
    tree = _TREES.get(key)
    if tree is None:
        tree = _TREES.put(key, store.list_tree(sha))
    return tree


def records_key(kept: list[dict]) -> tuple:
    return tuple(r["commit"] for r in kept)


def unit_merge(
    store, source: str, target: str, theirs: str, ours: str, base: str | None, info=None
):
    """``(UnitMerge, partial merges that count)`` for merging ``theirs``
    (head of ``source``) into ``ours`` (head of ``target``)."""
    kept = applicable(
        store, records(store, source, target, info), {source: theirs, target: ours}, base
    )
    um = UnitMerge(
        store.list_tree(base) if base else {},
        store.list_tree(ours),
        store.list_tree(theirs),
        store.read_blob,
        base_values(store, kept),
    )
    return um, kept


# --- the catalog ----------------------------------------------------------------------------


def _code_points(text: str | None) -> list[int]:
    result = []
    for part in (text or "").split(","):
        part = part.strip()
        if part[:2].upper() == "U+":
            try:
                result.append(int(part[2:], 16))
            except ValueError:
                pass
    return result


def glyph_map(data: bytes | None) -> dict[str, list[int]]:
    return {
        name: _code_points(row.get("code points")) for name, row in _read_glyph_info(data).items()
    }


def _components(glyph: dict) -> list[str]:
    names: list[str] = []
    for layer in (glyph.get("layers") or {}).values():
        inner = layer.get("glyph") if isinstance(layer, dict) else None
        for component in (inner or {}).get("components") or []:
            name = component.get("name") if isinstance(component, dict) else None
            if isinstance(name, str) and name not in names:
                names.append(name)
    return names


def _images(glyph: dict) -> set[str]:
    found = set()
    for layer in (glyph.get("layers") or {}).values():
        inner = layer.get("glyph") if isinstance(layer, dict) else None
        image = (inner or {}).get("backgroundImage")
        if isinstance(image, dict) and isinstance(image.get("identifier"), str):
            found.add(image["identifier"])
    return found


def _load(data: bytes | None) -> dict | None:
    if data is None:
        return None
    try:
        value = json.loads(data)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


# A glyph file's lists of components, as Fontra writes them: a list of
# objects whose "name" is the component's (and nothing in them is a list,
# but a component's custom data might hold one: then the file is read).
_COMPONENT_LISTS = re.compile(rb'"components":\s*\[([^\[\]]*)\]')
_COMPONENT_NAME = re.compile(rb'"name":\s*"((?:[^"\\]|\\.)*)"')


def components_in(data: bytes) -> tuple[str, ...]:
    """The components a glyph file uses, read without reading the whole
    file: a CJK font has tens of thousands, read at every first preview."""
    if b'"components"' not in data:
        return ()
    lists = _COMPONENT_LISTS.findall(data)
    if len(lists) != data.count(b'"components"'):
        return tuple(_components(_load(data) or {}))  # unusual: read it all
    names: list[str] = []
    for found in lists:
        for raw in _COMPONENT_NAME.findall(found):
            name = json.loads(b'"' + raw + b'"') if b"\\" in raw else raw.decode("utf-8")
            if name not in names:
                names.append(name)
    return tuple(names)


def components_of_blob(store, blob: str, read=None) -> tuple[str, ...]:
    """The components a glyph file uses (its blob: kept, never read twice)."""
    found = _COMPONENTS.get(blob)
    if found is None:
        data = read(_b(blob)) if read is not None else store.read_blob(blob)
        found = _COMPONENTS.put(blob, components_in(data))
    return found


def used_by(store, tree: dict[str, str], names: set[str]) -> dict[str, int]:
    """How many glyphs of a tree use each of ``names`` as a component."""
    counts: dict[str, int] = {}
    if not names:
        return counts
    read = store._raw_reader()  # loose objects straight from their files
    for path, blob in tree.items():
        if not (path.startswith("glyphs/") and path.endswith(".json")):
            continue
        pause()
        for name in components_of_blob(store, blob, read):
            if name in names:
                counts[name] = counts.get(name, 0) + 1
    return counts


def authorship(store, theirs: str, ours: str, paths: dict[str, str]) -> dict[str, dict]:
    """``{glyph: {"authors": [...], "time": t}}``: who changed each glyph
    (``paths``: glyph file -> name) in the commits of the branch the target
    lacks (merges left out: they bring the other branch's work), and when
    last."""
    names = set(paths.values())
    found: dict[str, dict] = {}
    try:
        walker = store.repo.get_walker(include=[_b(theirs)], exclude=[_b(ours)])
    except KeyError:
        return found
    for entry in walker:
        pause()
        commit = entry.commit
        if len(commit.parents) > 1:
            continue
        info = store.commit_info(commit.id.decode("ascii"))
        listed = hive_glyphs(info.message)
        if listed is None:
            parent = info.parents[0] if info.parents else None
            listed = {paths[c.path] for c in store.diff(parent, info.sha) if c.path in paths}
        for name in listed & names:
            mine = found.setdefault(name, {"authors": [], "time": None})
            if info.author not in mine["authors"]:
                mine["authors"].append(info.author)
            if mine["time"] is None or info.time > mine["time"]:
                mine["time"] = info.time
    return found


_FEATURE_TOKEN = re.compile(r"[^\s;,\[\]{}()<>'\"=]+")


def feature_glyphs(data: bytes | None, theirs: dict, ours: dict) -> list[str]:
    """Names in ``features.txt`` that are glyphs of the branch and not of
    the target."""
    if data is None:
        return []
    text = data.decode("utf-8", errors="replace")
    names = set()
    for token in _FEATURE_TOKEN.findall(text):
        token = token.lstrip("\\")
        if token in theirs and token not in ours:
            names.add(token)
    return sorted(names)


def _tree_template(um: UnitMerge, tree: dict):
    folder = {p: b for p, b in tree.items() if p.startswith(fontdiff.GLYPHS_SOURCE_FOLDER + "/")}
    files = fontdiff.template_files(folder)
    return lambda: fontdiff.template_of_files(files, um.read)


def same_as_written(um: UnitMerge, changed) -> list:
    """``changed`` without the units of ``font-data.json`` whose value the
    branch has goes into the .glyphs as the base's or the target's does
    (audit G3R-4, fontdiff.as_written): a key Hive keeps of a .glyphs that a
    re-import writes where the older import left it to the template, GlyphsApp's
    instanceInterpolations. They are not offered: nothing to merge."""
    if not any(path == FONT_DATA for _, path, _ in changed):
        return changed
    theirsData = um.read_path(um.theirs, FONT_DATA)
    sides = []
    theirsTemplate = _tree_template(um, um.theirs)
    for tree in (um.base, um.ours):
        a, b = fontdiff.font_data_as_written(
            um.read_path(tree, FONT_DATA), theirsData, (_tree_template(um, tree), theirsTemplate)
        )
        if a is None or b is None:
            continue
        sides.append(
            (
                mergeunits.font_data_units(json.dumps(a).encode("utf-8")),
                mergeunits.font_data_units(json.dumps(b).encode("utf-8")),
            )
        )
    kept = []
    for unit, path, conflict in changed:
        if path == FONT_DATA and any(
            mine.get(unit, MISSING) == theirs.get(unit, MISSING) for mine, theirs in sides
        ):
            continue
        kept.append((unit, path, conflict))
    return kept


def build_catalog(store, um: UnitMerge, theirs: str, ours: str, changed=None) -> dict:
    """What the branch would bring, unit by unit, with what the rules read
    (:mod:`fontra_hive.mergeselect`): the catalog ``merge-preview`` sends.
    A unit of ``font-data.json`` that goes into the .glyphs as the base or
    the target has it is left out (:func:`same_as_written`)."""
    changed = um.changed() if changed is None else changed
    changed = same_as_written(um, changed)
    theirsInfo = um.read_path(um.theirs, mergeunits.GLYPH_INFO_FILE)
    baseInfo = um.read_path(um.base, mergeunits.GLYPH_INFO_FILE)
    oursInfo = um.read_path(um.ours, mergeunits.GLYPH_INFO_FILE)
    theirsMap = glyph_map(theirsInfo)
    baseMap = glyph_map(baseInfo)
    oursMap = glyph_map(oursInfo)
    glyphMap = dict(theirsMap)
    for name, cps in baseMap.items():
        glyphMap.setdefault(name, cps)

    units = []
    glyphPaths: dict[str, str] = {}  # glyph -> its file
    for unit, path, conflict in changed:
        record = {"key": list(unit), "area": mergeunits.unit_area(unit)}
        glyph = mergeunits.unit_glyph(unit)
        if glyph is not None:
            record["glyph"] = glyph
            if unit[0] != "info":
                glyphPaths[glyph] = path
        if conflict:
            record["conflict"] = True
        units.append(record)

    glyphs: dict[str, dict] = {}
    changedImages = {
        u[1]
        for u, _, _ in changed
        if u[0] == "file" and u[1].startswith(mergeunits.BACKGROUND_IMAGES)
    }
    for unit, path, _ in changed:
        pause()
        name = mergeunits.unit_glyph(unit)
        if name is None or name in glyphs:
            continue
        record: dict = {"codePoints": glyphMap.get(name, [])}
        filePath = glyphPaths.get(name)
        if filePath is not None:
            inBase, inTheirs = filePath in um.base, filePath in um.theirs
            record["change"] = (
                "created"
                if inTheirs and not inBase
                else "deleted" if inBase and not inTheirs else "changed"
            )
            glyph = _load(um.read_path(um.theirs if inTheirs else um.base, filePath)) or {}
            sources = {}
            for key, source in (mergeunits._sources_by_layer(glyph) or {}).items():
                sources[key] = {
                    "name": source.get("name"),
                    "status": (source.get("customData") or {}).get(SOURCE_STATUS_KEY),
                    "locationBase": source.get("locationBase"),
                    "location": source.get("location") or {},
                }
            record["sources"] = sources
            record["components"] = _components(glyph)
            images = [
                p
                for p in sorted(changedImages)
                if any(p[len(mergeunits.BACKGROUND_IMAGES) :].startswith(i) for i in _images(glyph))
            ]
            if images:
                record["images"] = images
        else:
            # Only its row of glyph-info.csv changed (code points, info).
            record["change"] = (
                "created"
                if name in theirsMap and name not in baseMap
                else "deleted" if name in baseMap and name not in theirsMap else "changed"
            )
        glyphs[name] = record

    # A glyph renamed: deleted under one name, made under another, with
    # the same code points (or the same drawing).
    created = sorted(n for n, g in glyphs.items() if g["change"] == "created")
    deleted = sorted(n for n, g in glyphs.items() if g["change"] == "deleted")
    taken = set()
    for new in created:
        for old in deleted:
            if old in taken:
                continue
            samePoints = theirsMap.get(new) and theirsMap.get(new) == baseMap.get(old)
            sameDrawing = False
            if not samePoints and new in glyphPaths and old in glyphPaths:
                a = _load(um.read_path(um.theirs, glyphPaths[new])) or {}
                b = _load(um.read_path(um.base, glyphPaths[old])) or {}
                sameDrawing = bool(a.get("layers")) and a.get("layers") == b.get("layers")
            if samePoints or sameDrawing:
                glyphs[new]["renamed"] = old
                glyphs[old]["renamed"] = new
                taken.add(old)
                break

    # Authors and dates, and the glyphs of the target that use them.
    for name, info in authorship(
        store, theirs, ours, {p: n for n, p in glyphPaths.items()}
    ).items():
        glyphs[name].update(info)
    for name, count in used_by(store, um.ours, set(glyphs)).items():
        glyphs[name]["usedBy"] = count

    groups: dict = {}
    fontSources: dict = {}
    featureNames: list[str] = []
    if any(u[0] in ("pair", "group") for u, _, _ in changed):
        for tree in (um.theirs, um.base):
            data = um.read_path(tree, KERNING_FILE)
            try:
                kerning = mergeunits._read_kerning(data) if data is not None else {}
            except Exception:  # unreadable: the groups are not known
                kerning = {}
            for kernType, table in kerning.items():
                mine = groups.setdefault(kernType, {"1": {}, "2": {}})
                for side, key in (("1", "groups1"), ("2", "groups2")):
                    for group, members in table[key].items():
                        mine[side].setdefault(group, list(members))
    fontData = _load(um.read_path(um.theirs, FONT_DATA)) or {}
    for key, source in (fontData.get("sources") or {}).items():
        if isinstance(source, dict):
            fontSources[key] = {
                "name": source.get("name"),
                "location": source.get("location") or {},
            }
    if any(u == ("file", mergeunits.FEATURES_FILE) for u, _, _ in changed):
        featureNames = feature_glyphs(
            um.read_path(um.theirs, mergeunits.FEATURES_FILE), theirsMap, oursMap
        )
    return {
        "version": mergeselect.CATALOG_VERSION,
        "glyphMap": glyphMap,
        "glyphs": glyphs,
        "units": units,
        "groups": groups,
        "fontSources": fontSources,
        "featureGlyphs": featureNames,
    }


# --- what would not hold together -------------------------------------------------------------


class _Files:
    """A tree for :func:`fontrestore.coherence_problem`: the files it looks
    at, read on demand."""

    def __init__(self, um: UnitMerge, tree: dict, paths, sha: str):
        self.files = {p: tree[p] for p in paths if p in tree}
        self._um = um
        self.sha = sha

    def read(self, path: str) -> bytes | None:
        blob = self.files.get(path)
        return self._um.read(blob) if blob else None


def _axes_and_sources(data: bytes | None) -> tuple:
    font = _load(data) or {}
    return font.get("axes"), font.get("sources")


def blocking(um: UnitMerge, changes: dict, target: str, ours: str, theirs: str) -> str | None:
    """Why the target after the merge would not hold together (None: it
    does): glyph sources for a font source or an axis it would not have,
    the kerning with values for a source it would not have (the guards of
    the restoration, fontrestore.coherence_problem). The glyphs the merge
    changes are checked, and all of them when the axes or the font's
    sources change."""
    from . import fontrestore

    paths = set(changes) | set(FONT_FILES)
    if FONT_DATA in changes and _axes_and_sources(changes[FONT_DATA]) != _axes_and_sources(
        um.read_path(um.ours, FONT_DATA)
    ):
        paths |= set(um.ours)
    head = _Files(um, um.ours, paths, ours)
    # The branch's font data names the sources it made.
    branch = _Files(um, um.theirs, {FONT_DATA}, theirs)
    try:
        problem = fontrestore.coherence_problem(
            head, branch, changes, wholeFont=True, parts={"axesAndSources", "kerning"}
        )
    except Exception as error:  # never merge what cannot be checked
        return f"The result of this merge cannot be checked: {one_line(error)}"
    if problem is None:
        return kerning_orphans(um, changes, target)
    after = f"{target} after this merge"
    problem = (
        problem.replace("The kerning of this version has", "The kerning would have")
        .replace("which this version doesn't have", f"which {after} would not have")
        .replace("axis of this version", f"axis of {after}")
    )
    return problem + " Take Axes and sources too, or leave these changes out."


def _quoted(names: list[str], most: int = 5) -> str:
    shown = ", ".join(names[:most])
    return shown if len(names) <= most else f"{shown} and {len(names) - most} more"


def _is_glyph_file(path: str) -> bool:
    return path.startswith("glyphs/") and path.endswith(".json")


def _glyph_file(name: str) -> str:
    from fontra.backends.filenames import stringToFileName

    return f"glyphs/{stringToFileName(name)}.json"


def kerning_orphans(um: UnitMerge, changes: dict, target: str) -> str | None:
    """Why the kerning after the merge would name glyphs or groups the
    target will not have (None: it would not): the pairs and groups the
    merge adds or changes, and those that name a glyph or a group the merge
    removes (§3 B.5 of the brief, audit R2D-6). A pair taken by a rule, by
    hand (``add``) or with an area alike. What the target already had wrong
    is not the merge's doing: not looked at."""
    before = um.read_path(um.ours, KERNING_FILE)
    after = changes[KERNING_FILE] if KERNING_FILE in changes else before
    removedFiles = [p for p, data in changes.items() if data is None and _is_glyph_file(p)]
    if after is None or (KERNING_FILE not in changes and not removedFiles):
        return None
    info = changes[GLYPH_INFO_FILE] if GLYPH_INFO_FILE in changes else um.read_path(
        um.ours, GLYPH_INFO_FILE
    )
    inInfo = set(_read_glyph_info(info))
    gone = set(removedFiles)

    def has(name: str) -> bool:
        """The target has the glyph after the merge: its row of glyph
        info, or its file (a name is looked up, not every file decoded)."""
        if name in inInfo:
            return True
        path = _glyph_file(name)
        if path in changes:
            return changes[path] is not None
        return path in um.ours and path not in gone

    removed = {
        name
        for name in (mergeunits.glyph_name_of_path(p) for p in removedFiles)
        if not has(name)
    }
    old = mergeunits.kerning_units(before) if before is not None else {}
    new = mergeunits.kerning_units(after)
    groups = {(k[1], k[2], k[3]) for k in new if k[0] == "group"}
    removedGroups = {(k[1], k[2], k[3]) for k in old if k[0] == "group"} - groups
    missingGlyphs: set[str] = set()
    missingGroups: set[str] = set()

    def absent(kernType, side, name) -> bool:
        if name.startswith("@") and (kernType, side, name[1:]) in groups:
            return False
        return not has(name)

    for key, value in new.items():
        changed = old.get(key) != value
        if key[0] == "pair":
            kernType, left, right = key[1], key[2], key[3]
            sides = (("1", left), ("2", right))
            touched = changed or any(
                name in removed
                or (name.startswith("@") and (kernType, side, name[1:]) in removedGroups)
                for side, name in sides
            )
            if not touched:
                continue
            for side, name in sides:
                if absent(kernType, side, name):
                    (missingGroups if name.startswith("@") else missingGlyphs).add(name)
        elif key[0] == "group":
            members = value if isinstance(value, list) else []
            if not changed and not any(m in removed for m in members):
                continue
            missingGlyphs.update(m for m in members if not has(m))
    if not missingGlyphs and not missingGroups:
        return None
    missing = sorted(missingGlyphs) + sorted(missingGroups)
    what = (
        "glyphs and groups"
        if missingGlyphs and missingGroups
        else ("groups" if missingGroups else "glyphs")
    )
    if len(missing) == 1:
        what = "a group" if missingGroups else "a glyph"
    them = "it" if len(missing) == 1 else "them"
    return (
        f"The kerning would name {what} {target} will not have after this merge:"
        f" {_quoted(missing)}. Take {them} too, or leave these pairs out."
    )


# --- the commit ---------------------------------------------------------------------------


def glyphs_of_units(units) -> list[str]:
    names: list[str] = []
    seen = set()
    for unit in units:
        if unit[0] in ("glyph", "source") and unit[1] not in seen:
            seen.add(unit[1])
            names.append(unit[1])
    return names


def commit_message(
    *,
    source: str,
    target: str,
    theirs: str,
    base: str | None,
    selection: dict,
    units,
    before: dict,
    after: dict,
    changedGlyphs: list[str],
    resolved: list,
    templates=(fontdiff.UNKNOWN, fontdiff.UNKNOWN),
) -> tuple[str, list]:
    """The message of a partial merge, and its changes beyond the glyph
    (``templates``: the Glyphs sources before and after, fontdiff.as_written)."""
    try:
        summary = fontdiff.font_changes(before, after, templates=templates)
    except Exception:  # never lose a merge over its description
        summary = []
    taken = glyphs_of_units(units)
    words = fontdiff.title_words([c for c in summary if c.area != "glyphInfo"])
    n = len(taken)
    what = f"{n} glyph{'' if n == 1 else 's'}" if n else ""
    if what and words:
        what += f" and {words}"
    elif words:
        what = words
    elif not what:
        what = "a part"
    title = f"Merge {what} from {one_line(source)} into {one_line(target)} (partial)"
    body = [one_line(c.summary) for c in summary[:MAX_BODY_LINES]]
    if len(summary) > MAX_BODY_LINES:
        body.append(f"… and {len(summary) - MAX_BODY_LINES} more")
    if changedGlyphs:
        body.append(f"Glyphs: {len(changedGlyphs)} changed in {one_line(target)}")
    body.append("Selection: " + one_line(mergeselect.describe(selection)))
    if resolved:
        body.append(
            "Conflicts resolved: "
            + ", ".join(one_line(f"{c.glyph or c.path} ({c.side})") for c in resolved)
        )
    preset = selection.get("preset")
    presetName = preset.get("name") if isinstance(preset, dict) else preset
    trailers = [
        f"Hive-Partial-Merge: {one_line(source)}",
        f"Hive-Merge-Head: {theirs}",
        f"Hive-Merge-Base: {base or ''}",
        f"Hive-Selection: {one_line(presetName) if presetName else 'custom'}",
    ]
    domains = fontdiff.domains_of(summary)
    if domains:
        trailers.append(f"Hive-Font: {' '.join(domains)}")
    if len(changedGlyphs) <= MAX_TRAILER_GLYPHS:
        line = glyphs_trailer(changedGlyphs)
        if line is not None:
            trailers.append(line)
    message = title + "\n\n" + "\n".join(body) + "\n\n" + "\n".join(trailers) + "\n"
    return message, summary


def record(
    *,
    commit: str,
    source: str,
    target: str,
    theirs: str,
    base: str | None,
    at: int,
    by: str | None,
    selection: dict,
    units,
    added,
    paths: dict[str, list],
) -> bytes:
    """``partial-merges/<commit>.json``: everything taken, file by file."""
    data = {
        "version": RECORD_VERSION,
        "commit": commit,
        "from": source,
        "into": target,
        "head": theirs,
        "base": base,
        "at": at,
        "by": by,
        "selection": selection,
        "lists": mergeselect.list_fingerprints(selection),
        "units": len(units),
        "added": [list(u) for u in added],
        "glyphs": glyphs_of_units(units),
        "paths": {path: [list(u) for u in us] for path, us in sorted(paths.items())},
    }
    return (json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")


def unit_path(unit) -> str:
    """The file of a unit (a glyph's: Fontra's file name for its name)."""
    path = mergeunits.unit_path(unit)
    if path is None:
        from fontra.backends.filenames import stringToFileName

        path = f"glyphs/{stringToFileName(unit[1])}.json"
    return path
