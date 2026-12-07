"""The units a merge can take one by one, and how a file is rebuilt with
some of its units replaced.

:mod:`fontra_hive.merge` already merges a ``.fontra`` package by small parts;
a selective merge (*Merge only…*) names those parts, so that one can be
taken from a branch and the next one left out. A **unit** is a tuple:

- ``("glyph", name)``: a glyph's own keys (its name, local axes, custom
  data) and the layers no source uses;
- ``("source", name, key)``: one source of a glyph (``key``: its layer
  name, as :mod:`fontra_hive.merge` keys it) with its layer and that
  layer's own layers (``<layer>^background``…);
- ``("info", name)``: a glyph's row of ``glyph-info.csv`` (code points and
  info: the ``glyphMap`` entry is the row's code points);
- ``("pair", kernType, left, right)`` and ``("group", kernType, side,
  name)``: a kerning pair (its values in every source) and a kerning group
  of ``kerning.csv`` (``side``: ``"1"`` or ``"2"``);
- ``("fontData", key)`` and ``("fontData", "customData", key)``: a key of
  ``font-data.json`` (the font's custom data key by key);
- ``("file", path)``: ``features.txt``, a background image, any other
  file, whole.

A glyph whose sources cannot be keyed (two with the same layer name) is
one unit, ``("glyph", name)``, as :mod:`fontra_hive.merge` takes it whole.

:func:`units_of` reads a file's units (``{unit: value}``, values compared
with ``==``); :func:`apply` writes a file with some units replaced (or
removed: :data:`MISSING`), and gives the bytes back unchanged when nothing
changes, so that a file left alone keeps its blob. Pure functions over
bytes; the kerning is read and written with Fontra's functions, like
:mod:`fontra_hive.merge`.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import functools
import json
from typing import Iterable, Mapping

from .merge import (
    FONT_DATA_FILE,
    GLYPH_INFO_FILE,
    KERNING_FILE,
    MISSING,
    _dump_json,
    _kind_of,
    _read_glyph_info,
    _read_kerning,
    _sources_by_layer,
    _write_glyph_info,
    _write_kerning,
)
from .writedomains import PLUGINDATA, customDataDomain

FEATURES_FILE = "features.txt"
STATUS_DEFINITIONS_KEY = "fontra.sourceStatusFieldDefinitions"
SOURCE_STATUS_KEY = "fontra.development.status"
BACKGROUND_IMAGES = "background-images/"
# The .glyphs the font came from (fontra_hive.glyphsexport.TEMPLATE_FOLDER).
GLYPHS_SOURCE_FOLDER = "hive/glyphs/"

# The areas a unit belongs to: those of the restoration's parts
# (fontrestore.PARTS), the glyphs, and the files Hive does not know.
GLYPHS = "glyphs"
AREAS = (
    GLYPHS,
    "fontInfo",
    "axesAndSources",
    "features",
    "statusDefinitions",
    "kerning",
    "pluginData",
    "glyphInfo",
    "other",
)

_FONT_DATA_AREAS = {
    "fontInfo": "fontInfo",
    "unitsPerEm": "fontInfo",
    "axes": "axesAndSources",
    "sources": "axesAndSources",
    "features": "features",
    "conditionalSubstitutions": "features",
}

Unit = tuple


# --- names --------------------------------------------------------------------------


def glyph_name_of_path(path: str, *datas: bytes | None) -> str:
    """The glyph a ``glyphs/*.json`` file holds: its file name decoded as
    Fontra does; without Fontra, the name inside the file."""
    stem = path[len("glyphs/") : -len(".json")]
    try:
        from fontra.backends.filenames import fileNameToString
    except ImportError:  # the pure tests: the name in the file
        for data in datas:
            if data is not None:
                try:
                    name = json.loads(data).get("name")
                except (ValueError, AttributeError):
                    continue
                if isinstance(name, str):
                    return name
        return stem
    return fileNameToString(stem)


def unit_area(unit: Unit) -> str:
    """The area of a unit (:data:`AREAS`)."""
    kind = unit[0]
    if kind in ("glyph", "source"):
        return GLYPHS
    if kind == "info":
        return "glyphInfo"
    if kind in ("pair", "group"):
        return "kerning"
    if kind == "fontData":
        if len(unit) == 3:  # ("fontData", "customData", key)
            key = unit[2]
            if key == STATUS_DEFINITIONS_KEY:
                return "statusDefinitions"
            if customDataDomain(key) == PLUGINDATA:
                return "pluginData"
            return "fontInfo"
        return _FONT_DATA_AREAS.get(unit[1], "fontInfo")
    if kind == "file":
        path = unit[1]
        if path == FEATURES_FILE:
            return "features"
        if path.startswith(BACKGROUND_IMAGES):
            return GLYPHS
        if path.startswith(GLYPHS_SOURCE_FOLDER):
            return "fontInfo"  # the Glyphs source: a font setting
        return "other"
    raise ValueError(f"not a unit: {unit!r}")


def unit_glyph(unit: Unit) -> str | None:
    """The glyph a unit belongs to (its file or its glyph-info row)."""
    return unit[1] if unit[0] in ("glyph", "source", "info") else None


def unit_path(unit: Unit) -> str | None:
    """The file of a unit, when it is not a glyph's (a glyph's file name is
    Fontra's encoding of its name)."""
    kind = unit[0]
    if kind == "info":
        return GLYPH_INFO_FILE
    if kind in ("pair", "group"):
        return KERNING_FILE
    if kind == "fontData":
        return FONT_DATA_FILE
    if kind == "file":
        return unit[1]
    return None


def to_json(unit: Unit) -> list:
    return list(unit)


def from_json(value) -> Unit | None:
    """A unit from its JSON form (a list of strings), or None when it is
    not one."""
    if not isinstance(value, list) or not value:
        return None
    if not all(isinstance(v, str) for v in value):
        return None
    unit = tuple(value)
    size = {"glyph": 2, "source": 3, "info": 2, "pair": 4, "group": 4, "file": 2}
    kind = unit[0]
    if kind == "fontData":
        return unit if len(unit) == 2 or (len(unit) == 3 and unit[1] == "customData") else None
    return unit if size.get(kind) == len(unit) else None


# --- glyphs -------------------------------------------------------------------------


def _layer_owners(keyed: dict, layers: dict) -> dict[str, str]:
    """``{layer name: source key}`` for the layers a source uses: its layer,
    and the layers named after it (``<layer>^background``)."""
    owners: dict[str, str] = {}
    for key, source in keyed.items():
        own = source.get("layerName")
        if not isinstance(own, str):
            continue
        for name in layers:
            if name not in owners and (name == own or name.startswith(own + "^")):
                owners[name] = key
    return owners


def _glyph(data: bytes | None):
    if data is None:
        return None
    return _parsed_glyph(data)


@functools.lru_cache(maxsize=256)
def _parsed_glyph(data: bytes):
    """A glyph file read (the same bytes are read once: a merge reads each
    version of a file several times). Never changed by its readers."""
    try:
        glyph = json.loads(data)
    except ValueError:
        return MISSING  # unreadable: one unit, whole
    return glyph if isinstance(glyph, dict) else MISSING


def keyable(*datas: bytes | None) -> bool:
    """Whether the glyph files can be cut into sources (all of them)."""
    for data in datas:
        glyph = _glyph(data)
        if glyph is None:
            continue
        if glyph is MISSING or _sources_by_layer(glyph) is None:
            return False
        if not isinstance(glyph.get("layers", {}), dict):
            return False
    return True


def glyph_units(data: bytes | None, name: str, keyed: bool = True) -> dict:
    glyph = _glyph(data)
    if glyph is None:
        return {}
    if glyph is MISSING or not keyed:
        return {("glyph", name): data if glyph is MISSING else glyph}
    sources = _sources_by_layer(glyph)
    layers = glyph.get("layers", {})
    if sources is None or not isinstance(layers, dict):
        return {("glyph", name): glyph}
    owners = _layer_owners(sources, layers)
    rest = {k: v for k, v in glyph.items() if k != "sources"}
    if "layers" in rest:
        rest["layers"] = {n: layer for n, layer in layers.items() if n not in owners}
    units: dict = {("glyph", name): rest}
    for key, source in sources.items():
        units[("source", name, key)] = {
            "source": source,
            "layers": {n: layer for n, layer in layers.items() if owners.get(n) == key},
        }
    return units


def _compose_glyph(units: dict, name: str, order: tuple, keyed: bool) -> bytes | None:
    if not units:
        return None
    name = next(iter(units))[1]  # the units of one file are one glyph's
    rest = units.get(("glyph", name))
    if not keyed:  # one unit: the whole glyph
        return rest if isinstance(rest, bytes) else _dump_json(rest)
    if not isinstance(rest, dict):
        # Sources without the glyph's own keys (never chosen so: a glyph
        # made or deleted travels whole, mergeselect.dependencies).
        rest = {"name": name, "layers": {}}
    sourceKeys = [u[2] for u in units if u[0] == "source"]
    sourceOrder, layerOrder = order
    keys = [k for k in sourceOrder if k in sourceKeys]
    keys += [k for k in sourceKeys if k not in keys]
    sources = [units[("source", name, k)]["source"] for k in keys]
    layers = dict(rest.get("layers") or {})
    for k in keys:
        layers.update(units[("source", name, k)]["layers"])
    ordered = [n for n in layerOrder if n in layers]
    layers = {n: layers[n] for n in ordered + [n for n in layers if n not in ordered]}
    glyph: dict = {}
    for key, value in rest.items():
        if key == "layers":
            glyph["sources"] = sources
            glyph["layers"] = layers
        else:
            glyph[key] = value
    if "layers" not in rest:  # a glyph written without layers
        glyph["sources"] = sources
        if layers:
            glyph["layers"] = layers
    return _dump_json(glyph)


def _source_order(*datas: bytes | None) -> tuple[list[str], list[str]]:
    """The order of the sources (keys) and of the layers in the versions
    of a glyph, the first one first: where a source or a layer goes."""
    sources: list[str] = []
    layers: list[str] = []
    for data in datas:
        glyph = _glyph(data)
        if isinstance(glyph, dict):
            for key in _sources_by_layer(glyph) or {}:
                if key not in sources:
                    sources.append(key)
            if isinstance(glyph.get("layers"), dict):
                layers += [n for n in glyph["layers"] if n not in layers]
    return sources, layers


# --- glyph-info.csv, kerning.csv, font-data.json --------------------------------------


def info_units(data: bytes | None) -> dict:
    return {("info", name): row for name, row in _read_glyph_info(data).items()}


def kerning_units(data: bytes | None) -> dict:
    units: dict = {}
    for kernType, table in _read_kerning(data).items():
        for side, key in (("1", "groups1"), ("2", "groups2")):
            for name, members in table[key].items():
                units[("group", kernType, side, name)] = list(members)
        for left, rights in table["values"].items():
            for right, row in rights.items():
                units[("pair", kernType, left, right)] = row
    return units


def font_data_units(data: bytes | None) -> dict:
    if data is None:
        return {}
    font = json.loads(data)
    units: dict = {}
    for key, value in font.items():
        if key == "customData" and isinstance(value, dict):
            for k, v in value.items():
                units[("fontData", "customData", k)] = v
        else:
            units[("fontData", key)] = value
    return units


# --- reading and writing --------------------------------------------------------------


def units_of(path: str, data: bytes | None, *, name: str | None = None, keyed=True) -> dict:
    """``{unit: value}`` of a file (empty: absent). ``name``: the glyph of a
    glyph file; ``keyed``: whether its sources are units (:func:`keyable`
    over every version compared)."""
    kind = _kind_of(path)
    if kind == "glyph":
        return glyph_units(data, name or glyph_name_of_path(path, data), keyed)
    if data is None:
        return {}
    if kind == "glyph-info":
        return info_units(data)
    if kind == "kerning":
        return kerning_units(data)
    if kind == "font-data":
        try:
            return font_data_units(data)
        except ValueError:
            return {("file", path): data}
    return {("file", path): data}


def apply(
    path: str,
    host: bytes | None,
    values: Mapping[Unit, object],
    *,
    name: str | None = None,
    keyed: bool = True,
    order: Iterable[bytes | None] = (),
    reference: bytes | None = None,
) -> bytes | None:
    """``host`` with the units of ``values`` replaced (:data:`MISSING`:
    removed). The bytes of ``host`` when that changes nothing. ``order``:
    other versions of a glyph, for where its new sources go; ``reference``:
    the kerning whose source columns stay even when no value uses them."""
    kind = _kind_of(path)
    if kind == "glyph":
        name = name or glyph_name_of_path(path, host, *order)
    current = units_of(path, host, name=name, keyed=keyed)
    new = dict(current)
    for unit, value in values.items():
        if value is MISSING:
            new.pop(unit, None)
        else:
            new[unit] = value
    if new == current:
        return host
    if kind == "glyph":
        return _compose_glyph(new, name, _source_order(host, *order), keyed)
    if not new and kind in ("font-data", "file"):
        return None
    if kind == "glyph-info":
        return _write_glyph_info({u[1]: row for u, row in new.items()})
    if kind == "kerning":
        return _compose_kerning(host, new, reference)
    if kind == "font-data":
        font: dict = {}
        customData: dict = {}
        hostFont = json.loads(host) if host is not None else {}
        keys = [k for k in hostFont] + [u[1] for u in new if len(u) == 2]
        for unit, value in new.items():
            if len(unit) == 3:
                customData[unit[2]] = value
        for key in dict.fromkeys(keys):
            if key == "customData":
                if customData:
                    font["customData"] = customData
                continue
            if ("fontData", key) in new:
                font[key] = new[("fontData", key)]
        if customData and "customData" not in font:
            font["customData"] = customData
        return _dump_json(font)
    # A whole file.
    value = new.get(("file", path))
    return value if isinstance(value, bytes) or value is None else host


def _compose_kerning(host: bytes | None, units: dict, reference: bytes | None) -> bytes:
    tables: dict = {}
    hostTables = _read_kerning(host) if host is not None else {}
    referenceTables = _read_kerning(reference) if reference is not None else {}
    for kernType, table in hostTables.items():
        tables[kernType] = {
            "groups1": {},
            "groups2": {},
            "sources": list(table["sources"]),
            "values": {},
        }
    for unit, value in units.items():
        kernType = unit[1]
        table = tables.setdefault(
            kernType, {"groups1": {}, "groups2": {}, "sources": [], "values": {}}
        )
        if unit[0] == "group":
            table["groups1" if unit[2] == "1" else "groups2"][unit[3]] = value
        else:
            table["values"].setdefault(unit[2], {})[unit[3]] = value
    for kernType in list(tables):
        table = tables[kernType]
        used = {s for rights in table["values"].values() for row in rights.values() for s in row}
        kept = set(referenceTables.get(kernType, {}).get("sources", []))
        table["sources"] = [s for s in table["sources"] if s in used or s in kept]
        empty = not table["values"] and not table["groups1"] and not table["groups2"]
        if empty and kernType not in referenceTables:
            del tables[kernType]
    return _write_kerning(tables) or b""
