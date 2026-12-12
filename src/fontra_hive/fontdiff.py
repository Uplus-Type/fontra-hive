"""What changed beyond the glyph between two versions of a ``.fontra``
package, in words.

The four files of a ``.fontra`` package that are not glyphs are compared:
``font-data.json`` (font info, units per em, axes and cross-axis mappings,
sources with their line metrics and guidelines, the font's custom data),
``features.txt``, ``kerning.csv`` and ``glyph-info.csv``. They are read with
Fontra's own functions (``fontra.core.classes.structure``,
``fontra.backends.fontra.readKerningFile``, ``readGlyphInfo``), never with a
parser of ours, so a file Fontra reads is read the same way here.

The result is a list of :class:`FontChange`, each in one *area* — what the
designer sets in one place: a panel of Font info, the kerning, the plug-ins'
data, the glyph info — with a short English sentence (``summary``) and, for
the detail view, the fields before and after (``fields``) or, for the
features, the lines (``lines``)::

    Font info: version 1.001 → 1.002
    Axes: wght 100–900 → 200–900
    Sources: Black added
    Line metrics (Regular): xHeight 500 → 510
    Features: 12 lines added, 3 removed
    Kerning: 34 pairs changed (Bold)

Each area belongs to the write domain of :mod:`fontra_hive.writedomains`
that guards it (``fontsettings``, ``kerning``, ``plugindata``; the glyph info
is ``edit``, like the glyphs).

Pure functions over bytes: :mod:`fontra_hive.backend_git` uses them to write
the commit messages, :mod:`fontra_hive.projectmanager` to describe the
commits of the font's history and to answer ``font-diff``.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import copy
import csv
import dataclasses
import difflib
import hashlib
from collections import Counter, OrderedDict
import io
import json
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from .writedomains import (
    EDIT,
    FONTSETTINGS,
    KERNING,
    PLUGINDATA,
    WRITE_DOMAINS,
    customDataDomain,
)

FONT_DATA = "font-data.json"
FEATURES = "features.txt"
KERNING_FILE = "kerning.csv"
GLYPH_INFO = "glyph-info.csv"
# The files of a .fontra package that are not glyphs (nor background images).
FONT_FILES = (FONT_DATA, FEATURES, KERNING_FILE, GLYPH_INFO)
# Those that hold only what goes beyond the glyph.
BEYOND_THE_GLYPH_FILES = (FONT_DATA, FEATURES, KERNING_FILE)

STATUS_DEFINITIONS_KEY = "fontra.sourceStatusFieldDefinitions"
SOURCE_STATUS_KEY = "fontra.development.status"

# area -> (domain, words for a commit title), in the order they are told.
# The domain of a line that writes nothing closed (storedAsFields): never
# counted, never a reason to refuse (G3R2-4).
NO_DOMAIN = ""

AREAS: dict[str, tuple[str, str]] = {
    "fontInfo": (FONTSETTINGS, "font info"),
    "axes": (FONTSETTINGS, "axes"),
    "mappings": (FONTSETTINGS, "cross-axis mapping"),
    "sources": (FONTSETTINGS, "sources"),
    "features": (FONTSETTINGS, "features"),
    "conditionalSubstitutions": (FONTSETTINGS, "conditional substitutions"),
    "statusDefinitions": (FONTSETTINGS, "development status"),
    "customData": (FONTSETTINGS, "custom data"),
    # A neutral line, in no domain (G3R2-4): fields of Fontra a project
    # imported before G2 left to its .glyphs, stored as fields now, the same
    # in the .glyphs; what the package compiles (the OTF, fontc's fallback,
    # Try) changes all the same.
    "storedAsFields": (NO_DOMAIN, "fields stored"),
    "kerning": (KERNING, "kerning"),
    "pluginData": (PLUGINDATA, "plug-in data"),
    "glyphInfo": (EDIT, "glyph info"),
}

# How many items a sentence names before "and N more".
MAX_ITEMS = 3
# A value longer than this is "changed", not shown in the sentence.
SHORT = 28
# The detail view's limits (a font with 40 000 kerning pairs changed).
MAX_FIELDS = 300
MAX_LINES = 2000
# The features' detail is a unified diff (difflib, quadratic in the worst
# case) only while the two versions' line counts multiplied stay under this:
# 2 000 × 2 000 lines, about a quarter of a second. Beyond, the counts only.
MAX_DIFF_CELLS = 4_000_000
TOO_MANY_LINES = "Too many lines to show the difference."

FONT_INFO_LABELS = {
    "familyName": "family name",
    "copyright": "copyright",
    "trademark": "trademark",
    "description": "description",
    "sampleText": "sample text",
    "designer": "designer",
    "designerURL": "designer URL",
    "manufacturer": "manufacturer",
    "manufacturerURL": "manufacturer URL",
    "licenseDescription": "license",
    "licenseInfoURL": "license URL",
    "vendorID": "vendor ID",
}

PLUGIN_LABELS = {"fontra.projectGlyphSets": "project glyph sets"}


@dataclass
class Field:
    """One value before and after, as text (None: absent)."""

    label: str
    before: str | None
    after: str | None

    def to_json(self) -> dict:
        return {"label": self.label, "before": self.before, "after": self.after}


@dataclass
class FontChange:
    area: str
    summary: str
    fields: list[Field] = field(default_factory=list)
    # Features: the lines of a unified diff, [(" " | "+" | "-" | "@", text)].
    lines: list[tuple[str, str]] | None = None
    truncated: bool = False
    # Words for a commit title, when not the area's ("line metrics").
    words: str | None = None
    # Said in the detail view instead of what it cannot show.
    note: str | None = None

    @property
    def domain(self) -> str:
        return AREAS[self.area][0]

    def to_json(self, detail: bool = True) -> dict:
        data: dict[str, Any] = {
            "area": self.area,
            "domain": self.domain,
            "summary": self.summary,
        }
        if detail:
            data["fields"] = [f.to_json() for f in self.fields[:MAX_FIELDS]]
            if self.lines is not None:
                data["lines"] = [list(line) for line in self.lines]
            data["truncated"] = self.truncated or len(self.fields) > MAX_FIELDS
            if self.note:
                data["note"] = self.note
        return data


# --- formatting --------------------------------------------------------------------


def _num(value) -> str:
    if isinstance(value, bool) or value is None:
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".")
    return str(value)


def _text(value) -> str | None:
    """A value as the detail view shows it."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return _num(value)
    if dataclasses.is_dataclass(value):
        value = _unstructure(value)
    # A list or a dict may hold Fontra objects too (an axis's value labels).
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=_unstructure)


def _short(value: str | None) -> bool:
    return value is not None and len(value) <= SHORT and "\n" not in value


def _item(label: str, before: str | None, after: str | None) -> str:
    """``version 1.001 → 1.002``, ``designer changed``, ``vendor ID set to UTYP``."""
    if before is None:
        return f"{label} set to {after}" if _short(after) else f"{label} set"
    if after is None:
        return f"{label} removed"
    if _short(before) and _short(after):
        return f"{label} {before} → {after}"
    return f"{label} changed"


def _sentence(prefix: str, items: list[str]) -> str:
    shown = items[:MAX_ITEMS]
    rest = len(items) - len(shown)
    return f"{prefix}: {', '.join(shown)}" + (f" and {rest} more" if rest else "")


def _names(names: list[str]) -> str:
    shown = ", ".join(names[:MAX_ITEMS])
    rest = len(names) - MAX_ITEMS
    return shown + (f" and {rest} more" if rest > 0 else "")


def _plural(n: int, word: str, plural: str | None = None) -> str:
    return f"{n} {word if n == 1 else plural or word + 's'}"


# --- reading, with Fontra's functions ------------------------------------------------


class Unreadable(ValueError):
    pass


def _unstructure(value):
    from fontra.core.classes import unstructure

    return unstructure(value)


def read_font_data(data: bytes | None):
    """``font-data.json`` as Fontra reads it (a ``fontra.core.classes.Font``);
    an absent file is an empty font."""
    from fontra.core.classes import Font, structure

    if data is None:
        return Font()
    try:
        return structure(json.loads(data.decode("utf-8")), Font)
    except Exception as error:  # Fontra could not read it either
        raise Unreadable(f"font-data.json: {error}") from error


def read_glyph_info(data: bytes | None) -> tuple[dict, dict]:
    """``glyph-info.csv`` as ``FontraBackend._readGlyphInfo`` reads it:
    ``(glyphMap, glyphInfos)``."""
    from fontra.backends.fontra import _parseCodePoints, readGlyphInfo

    glyphMap: dict[str, list[int]] = {}
    glyphInfos: dict[str, dict] = {}
    if data is None:
        return glyphMap, glyphInfos
    try:
        reader = csv.reader(io.StringIO(data.decode("utf-8"), newline=""), delimiter=";")
        header = next(reader, None)
        if header is None or header[:2] != ["glyph name", "code points"]:
            raise ValueError("unexpected header")
        infoKeys = header[2:]
        for row in reader:
            if not row:
                continue
            glyphName, *rest = row
            codePoints: list[int] = []
            if rest:
                codePoints = _parseCodePoints(rest[0])
                if infoKeys:
                    info = readGlyphInfo(infoKeys, rest[1:])
                    if info:
                        glyphInfos[glyphName] = info
            glyphMap[glyphName] = codePoints
    except Exception as error:
        raise Unreadable(f"glyph-info.csv: {error}") from error
    return glyphMap, glyphInfos


def read_kerning(data: bytes | None) -> dict:
    """``kerning.csv`` as Fontra reads it (``readKerningFile``), by pair:
    ``{kernType: {"groups1", "groups2", "values": {(left, right): {source: value}}}}``."""
    from .merge import _read_kerning

    try:
        kerning = _read_kerning(data)
    except Exception as error:
        raise Unreadable(f"kerning.csv: {error}") from error
    return {
        kernType: {
            "groups1": table["groups1"],
            "groups2": table["groups2"],
            "values": {
                (left, right): row
                for left, rights in table["values"].items()
                for right, row in rights.items()
            },
        }
        for kernType, table in kerning.items()
    }


def source_names(fontData: bytes | None) -> dict[str, str]:
    """``{source identifier: name}`` (to name the sources of the kerning)."""
    try:
        font = read_font_data(fontData)
    except Unreadable:
        return {}
    return {key: source.name for key, source in font.sources.items()}


# --- font-data.json ----------------------------------------------------------------


def _version(info) -> str | None:
    if info.versionMajor is None and info.versionMinor is None:
        return None
    if info.versionMinor is None:
        return str(info.versionMajor)
    return f"{info.versionMajor or 0}.{info.versionMinor:03d}"


def _font_info_changes(old, new) -> list[FontChange]:
    fields: list[Field] = []
    before, after = _version(old.fontInfo), _version(new.fontInfo)
    if before != after:
        fields.append(Field("version", before, after))
    for key, label in FONT_INFO_LABELS.items():
        a, b = getattr(old.fontInfo, key), getattr(new.fontInfo, key)
        if a != b:
            fields.append(Field(label, _text(a), _text(b)))
    for key in sorted(set(old.fontInfo.customData) | set(new.fontInfo.customData)):
        a, b = old.fontInfo.customData.get(key), new.fontInfo.customData.get(key)
        if a != b:
            fields.append(Field(key, _text(a), _text(b)))
    if old.unitsPerEm != new.unitsPerEm:
        fields.append(Field("units per em", _num(old.unitsPerEm), _num(new.unitsPerEm)))
    if not fields:
        return []
    items = [_item(f.label, f.before, f.after) for f in fields]
    return [FontChange("fontInfo", _sentence("Font info", items), fields)]


def _axis_name(axis) -> str:
    return axis.tag or axis.name


def _axis_range(axis) -> str:
    if hasattr(axis, "values"):
        return ", ".join(_num(v) for v in axis.values)
    return f"{_num(axis.minValue)}–{_num(axis.maxValue)}"


def _axes_changes(old, new) -> list[FontChange]:
    oldAxes = {axis.name: axis for axis in old.axes.axes}
    newAxes = {axis.name: axis for axis in new.axes.axes}
    items: list[str] = []
    fields: list[Field] = []
    for name, axis in newAxes.items():
        if name not in oldAxes:
            items.append(f"{_axis_name(axis)} added")
            fields.append(Field(_axis_name(axis), None, _axis_range(axis)))
    for name, axis in oldAxes.items():
        if name not in newAxes:
            items.append(f"{_axis_name(axis)} removed")
            fields.append(Field(_axis_name(axis), _axis_range(axis), None))
    for name, a in oldAxes.items():
        b = newAxes.get(name)
        if b is None or a == b:
            continue
        label = _axis_name(b)
        if _axis_range(a) != _axis_range(b):
            items.append(f"{label} {_axis_range(a)} → {_axis_range(b)}")
            fields.append(Field(f"{label} range", _axis_range(a), _axis_range(b)))
        for attr, words in (
            ("defaultValue", "default"),
            ("tag", "tag"),
            ("label", "label"),
            ("mapping", "mapping"),
            ("valueLabels", "labels"),
            ("hidden", "hidden"),
            ("customData", "custom data"),
        ):
            x, y = getattr(a, attr, None), getattr(b, attr, None)
            if x == y:
                continue
            fields.append(Field(f"{label} {words}", _text(x), _text(y)))
            if attr in ("defaultValue", "tag", "label"):
                items.append(_item(f"{label} {words}", _text(x), _text(y)))
            elif attr == "hidden":
                items.append(f"{label} {'hidden' if y else 'shown'}")
            else:
                items.append(f"{label} {words} changed")
        if type(a) is not type(b):
            items.append(f"{label} {'discrete' if hasattr(b, 'values') else 'continuous'}")
    if not items and [a.name for a in old.axes.axes] != [b.name for b in new.axes.axes]:
        items.append("order changed")
        fields.append(
            Field(
                "order",
                ", ".join(_axis_name(a) for a in old.axes.axes),
                ", ".join(_axis_name(b) for b in new.axes.axes),
            )
        )
    if old.axes.elidedFallBackname != new.axes.elidedFallBackname:
        before, after = old.axes.elidedFallBackname, new.axes.elidedFallBackname
        items.append(_item("elided fallback name", before, after))
        fields.append(Field("elided fallback name", before, after))
    if old.axes.customData != new.axes.customData:
        items.append("custom data changed")
        fields.append(
            Field("custom data", _text(old.axes.customData), _text(new.axes.customData))
        )
    changes = []
    if items:
        changes.append(FontChange("axes", _sentence("Axes", items), fields))
    changes += _mappings_changes(old.axes.mappings, new.axes.mappings)
    return changes


def _mapping_label(index: int, mapping) -> str:
    return mapping.description or f"mapping {index + 1}"


def _mappings_changes(old: list, new: list) -> list[FontChange]:
    if old == new:
        return []
    fields = []
    changed = 0
    for i in range(max(len(old), len(new))):
        a = old[i] if i < len(old) else None
        b = new[i] if i < len(new) else None
        if a == b:
            continue
        if a is not None and b is not None:
            changed += 1
        fields.append(Field(_mapping_label(i, b or a), _text(a), _text(b)))
    items = []
    if len(new) > len(old):
        items.append(f"{_plural(len(new) - len(old), 'mapping')} added")
    elif len(old) > len(new):
        items.append(f"{_plural(len(old) - len(new), 'mapping')} removed")
    if changed:
        items.append(f"{_plural(changed, 'mapping')} changed")
    return [FontChange("mappings", _sentence("Cross-axis mapping", items), fields)]


def _location_text(location: dict, tags: dict[str, str]) -> str:
    """``wdth 0, wght 150``, in the order of the font's axes."""
    order = {axis: i for i, axis in enumerate(tags)}
    return ", ".join(
        f"{tags.get(axis, axis)} {_num(value)}"
        for axis, value in sorted(
            location.items(), key=lambda item: (order.get(item[0], len(order)), item[0])
        )
    )


METRIC_LAYOUTS = (
    ("lineMetricsHorizontalLayout", "Line metrics"),
    ("lineMetricsVerticalLayout", "Vertical line metrics"),
)


def _sources_changes(old, new) -> list[FontChange]:
    tags = {axis.name: axis.tag for axis in [*new.axes.axes, *old.axes.axes]}
    items: list[str] = []
    fields: list[Field] = []
    perSource: list[FontChange] = []
    for key, source in new.sources.items():
        if key not in old.sources:
            items.append(f"{source.name} added")
            fields.append(Field(source.name, None, _location_text(source.location, tags)))
    for key, source in old.sources.items():
        if key not in new.sources:
            items.append(f"{source.name} removed")
            fields.append(Field(source.name, _location_text(source.location, tags), None))
    for key, a in old.sources.items():
        b = new.sources.get(key)
        if b is None or a == b:
            continue
        name = b.name
        if a.name != b.name:
            items.append(f"{a.name} renamed {b.name}")
            fields.append(Field(f"{b.name} name", a.name, b.name))
        if a.location != b.location:
            before = _location_text(a.location, tags)
            after = _location_text(b.location, tags)
            items.append(f"{name} moved ({before} → {after})")
            fields.append(Field(f"{name} location", before, after))
        if a.isSparse != b.isSparse:
            items.append(f"{name} {'sparse' if b.isSparse else 'not sparse'}")
            fields.append(Field(f"{name} sparse", _text(a.isSparse), _text(b.isSparse)))
        if a.italicAngle != b.italicAngle:
            before, after = _num(a.italicAngle), _num(b.italicAngle)
            items.append(f"{name} italic angle {before} → {after}")
            fields.append(Field(f"{name} italic angle", before, after))
        oldStatus = a.customData.get(SOURCE_STATUS_KEY)
        newStatus = b.customData.get(SOURCE_STATUS_KEY)
        if oldStatus != newStatus:
            labels = _status_labels(new)
            before = labels.get(oldStatus, _text(oldStatus))
            after = labels.get(newStatus, _text(newStatus))
            items.append(_item(f"{name} status", before, after))
            fields.append(Field(f"{name} status", before, after))
        otherA = {k: v for k, v in a.customData.items() if k != SOURCE_STATUS_KEY}
        otherB = {k: v for k, v in b.customData.items() if k != SOURCE_STATUS_KEY}
        if otherA != otherB:
            items.append(f"{name} custom data changed")
            fields.append(Field(f"{name} custom data", _text(otherA), _text(otherB)))
        for attr, prefix in METRIC_LAYOUTS:
            change = _metrics_change(name, prefix, getattr(a, attr), getattr(b, attr))
            if change is not None:
                perSource.append(change)
        if a.guidelines != b.guidelines:
            perSource.append(_guidelines_change(name, a.guidelines, b.guidelines))
    changes = []
    if items:
        changes.append(FontChange("sources", _sentence("Sources", items), fields))
    return changes + perSource


def _metrics_change(sourceName: str, prefix: str, old: dict, new: dict):
    items: list[str] = []
    fields: list[Field] = []
    for name in [*new, *(n for n in old if n not in new)]:
        a, b = old.get(name), new.get(name)
        if a == b:
            continue
        if a is None or b is None:
            value = _num((a or b).value)
            items.append(f"{name} {'added' if a is None else 'removed'}")
            fields.append(
                Field(name, None if a is None else value, value if a is None else None)
            )
            continue
        if a.value != b.value:
            items.append(f"{name} {_num(a.value)} → {_num(b.value)}")
            fields.append(Field(name, _num(a.value), _num(b.value)))
        if a.zone != b.zone:
            items.append(f"{name} zone {_num(a.zone)} → {_num(b.zone)}")
            fields.append(Field(f"{name} zone", _num(a.zone), _num(b.zone)))
        if a.customData != b.customData:
            items.append(f"{name} custom data changed")
            fields.append(Field(f"{name} custom data", _text(a.customData), _text(b.customData)))
    if not items:
        return None
    return FontChange(
        "sources", _sentence(f"{prefix} ({sourceName})", items), fields, words="line metrics"
    )


def _guidelines_change(sourceName: str, old: list, new: list) -> FontChange:
    fields = []
    changed = 0
    for i in range(max(len(old), len(new))):
        a = old[i] if i < len(old) else None
        b = new[i] if i < len(new) else None
        if a == b:
            continue
        if a is not None and b is not None:
            changed += 1
        guideline = b or a
        fields.append(Field(guideline.name or f"guideline {i + 1}", _text(a), _text(b)))
    items = []
    if len(new) > len(old):
        items.append(f"{len(new) - len(old)} added")
    elif len(old) > len(new):
        items.append(f"{len(old) - len(new)} removed")
    if changed:
        items.append(f"{changed} changed")
    return FontChange(
        "sources",
        _sentence(f"Font guidelines ({sourceName})", items),
        fields,
        words="font guidelines",
    )


def _status_labels(font) -> dict:
    definitions = font.customData.get(STATUS_DEFINITIONS_KEY)
    if not isinstance(definitions, list):
        return {}
    return {
        d.get("value"): str(d.get("label"))
        for d in definitions
        if isinstance(d, dict) and d.get("label") is not None
    }


def _status_text(definition: dict) -> str:
    """``Approved · value 4 · #00FF80`` (a status definition in words)."""
    parts = [str(definition.get("label", "?")), f"value {_text(definition.get('value'))}"]
    color = definition.get("color")
    if isinstance(color, list) and len(color) >= 3:
        try:
            parts.append("#" + "".join(f"{round(float(c) * 255):02X}" for c in color[:3]))
        except (TypeError, ValueError):
            pass
    if definition.get("isDefault"):
        parts.append("default")
    return " · ".join(parts)


def _status_definitions_change(old, new) -> FontChange | None:
    a = old if isinstance(old, list) else []
    b = new if isinstance(new, list) else []
    if a == b:
        return None
    byValueA = {d.get("value"): d for d in a if isinstance(d, dict)}
    byValueB = {d.get("value"): d for d in b if isinstance(d, dict)}
    items: list[str] = []
    fields: list[Field] = []
    for value, d in byValueB.items():
        label = str(d.get("label", value))
        if value not in byValueA:
            items.append(f"{label} added")
            fields.append(Field(label, None, _status_text(d)))
        elif byValueA[value] != d:
            before = str(byValueA[value].get("label", value))
            if before != label:
                items.append(f"{before} renamed {label}")
            else:
                items.append(f"{label} changed")
            fields.append(Field(label, _status_text(byValueA[value]), _status_text(d)))
    for value, d in byValueA.items():
        if value not in byValueB:
            label = str(d.get("label", value))
            items.append(f"{label} removed")
            fields.append(Field(label, _status_text(d), None))
    if not items:
        items.append("order changed")
        fields.append(Field("definitions", _text(a), _text(b)))
    return FontChange("statusDefinitions", _sentence("Development status", items), fields)


def _what_happened(f: Field) -> str:
    return "added" if f.before is None else "removed" if f.after is None else "changed"


def _custom_data_changes(old: dict, new: dict) -> list[FontChange]:
    changes: list[FontChange] = []
    status = _status_definitions_change(
        old.get(STATUS_DEFINITIONS_KEY), new.get(STATUS_DEFINITIONS_KEY)
    )
    if status is not None:
        changes.append(status)
    settings: list[Field] = []
    plugins: list[Field] = []
    for key in sorted(set(old) | set(new)):
        if key == STATUS_DEFINITIONS_KEY:
            continue
        a, b = old.get(key), new.get(key)
        if a == b:
            continue
        if customDataDomain(key) == PLUGINDATA:
            plugins.append(Field(PLUGIN_LABELS.get(key, key), _text(a), _text(b)))
        else:
            settings.append(Field(key, _text(a), _text(b)))
    if settings:
        items = [_item(f.label, f.before, f.after) for f in settings]
        changes.append(FontChange("customData", _sentence("Font custom data", items), settings))
    if plugins:
        items = [f"{f.label} {_what_happened(f)}" for f in plugins]
        changes.append(FontChange("pluginData", _sentence("Plug-in data", items), plugins))
    return changes


def _conditional_substitutions_changes(old, new) -> list[FontChange]:
    a, b = old.conditionalSubstitutions, new.conditionalSubstitutions
    if a == b:
        return []
    items: list[str] = []
    fields: list[Field] = []
    if a.featureTags != b.featureTags:
        before, after = " ".join(a.featureTags), " ".join(b.featureTags)
        items.append(_item("feature tags", before, after))
        fields.append(Field("feature tags", before, after))
    changed = 0
    for i in range(max(len(a.rules), len(b.rules))):
        x = a.rules[i] if i < len(a.rules) else None
        y = b.rules[i] if i < len(b.rules) else None
        if x == y:
            continue
        if x is not None and y is not None:
            changed += 1
        rule = y or x
        fields.append(Field(rule.name or f"rule {i + 1}", _text(x), _text(y)))
    if len(b.rules) > len(a.rules):
        items.append(f"{_plural(len(b.rules) - len(a.rules), 'rule')} added")
    elif len(a.rules) > len(b.rules):
        items.append(f"{_plural(len(a.rules) - len(b.rules), 'rule')} removed")
    if changed:
        items.append(f"{_plural(changed, 'rule')} changed")
    return [
        FontChange(
            "conditionalSubstitutions", _sentence("Conditional substitutions", items), fields
        )
    ]


# --- what goes into the .glyphs (audit G3R-4) -----------------------------------------
#
# A key Hive keeps of a .glyphs (com.fontrahive.glyphs.*), and for a project
# imported before G2 a setting glyphsLib translates into a field of Fontra
# (fsType, Use Typo Metrics, the typo metrics…), may be absent: the export
# then writes what the Glyphs source (hive/glyphs/, the template) has
# (glyphssettings.view_of_package, glyphsexport.write_font_extras). Two
# versions are compared as they go into the .glyphs: a value absent on one
# side and present on the other takes, on the side that lacks it, the value
# today's import reads from that side's template
# (glyphssettings.read_glyphs, glyphsimport.font_extras). A re-import of an
# unchanged file is then no change, in Font history, in a merge's domains,
# in a selective merge's catalog. GlyphsApp's ``instanceInterpolations``
# (recomputed from the axesValues at each save) count for nothing, but in an
# instance with ``manualInterpolation``.

GLYPHS_SOURCE_FOLDER = "hive/glyphs"
GLYPHS_KEYS = (
    "com.fontrahive.glyphs.instances",
    "com.fontrahive.glyphs.customParameters",
    "com.fontrahive.glyphs.properties",
)
# b (g3-s4): absent means "as the template", whatever the import's age.
GLYPHS_EXTRA_KEYS = ("com.fontrahive.glyphs.userData", "com.fontrahive.glyphs.displayStrings")
INSTANCES_KEY = GLYPHS_KEYS[0]
SOURCE_PARAMETERS_KEY = GLYPHS_KEYS[1]
# The template of a version is not known (a tool, a test with bytes only):
# a value absent on one side is taken as the other side's.
UNKNOWN = "unknown"


@dataclass
class GlyphsTemplate:
    """What today's import reads of a template's font level."""

    info: dict
    fontCustom: dict
    sourceCustom: dict  # master id -> dict
    keys: dict  # GLYPHS_KEYS and GLYPHS_EXTRA_KEYS -> value


def template_of_raw(rawFont: dict, displayStrings=None) -> GlyphsTemplate:
    """The values the import reads from a template's font level
    (``rawFont``; ``displayStrings``: a ``.glyphspackage``'s UIState.plist)."""
    from . import glyphsimport, glyphssettings

    settings = glyphssettings.read_glyphs(rawFont)
    keys = {key: settings.keys.get(key) or [] for key in GLYPHS_KEYS}
    raw = dict(rawFont)
    if displayStrings is not None and raw.get("DisplayStrings") is None:
        raw["DisplayStrings"] = displayStrings
    keys.update(glyphsimport.font_extras(raw))
    return GlyphsTemplate(
        info=dict(settings.info),
        fontCustom=dict(settings.fontCustomData),
        sourceCustom={k: dict(v) for k, v in settings.sourceCustomData.items()},
        keys=keys,
    )


def template_files(folder: Mapping[str, str]) -> tuple:
    """Of a version's Glyphs source (``{path: blob id}``, paths from the
    tree's root), the files its font level is read from: ``(path, blob)``,
    sorted; empty when it has none."""
    prefix = GLYPHS_SOURCE_FOLDER + "/"
    found = []
    for path, blob in folder.items():
        rest = path[len(prefix):] if path.startswith(prefix) else None
        if not rest or rest.startswith("."):
            continue
        parts = rest.split("/")
        if len(parts) == 1 and parts[0].lower().endswith(".glyphs"):
            found.append((path, blob))
        elif len(parts) == 2 and parts[0].lower().endswith(".glyphspackage") and parts[1] in (
            "fontinfo.plist",
            "UIState.plist",
        ):
            found.append((path, blob))
    found.sort()
    single = [f for f in found if f[0].lower().endswith(".glyphs")]
    return tuple(single[:1]) if single else tuple(found)




def template_of_files(files: tuple, read) -> GlyphsTemplate | None:
    """The template of :func:`template_files` (``read(blob)`` gives its
    bytes), read once per version of its files; None when there is none or
    it cannot be read."""
    if not files:
        return None
    cached = _templateValues.get(files)
    if cached is not None:
        return cached or None
    import openstep_plist

    value: GlyphsTemplate | bool = False
    try:
        if files[0][0].lower().endswith(".glyphs"):
            raw = openstep_plist.loads(read(files[0][1]).decode("utf-8"), use_numbers=True)
            value = template_of_raw(raw)
        else:
            byName = {path.rsplit("/", 1)[1]: blob for path, blob in files}
            if "fontinfo.plist" in byName:
                raw = openstep_plist.loads(read(byName["fontinfo.plist"]).decode("utf-8"), use_numbers=True)
                strings = None
                if "UIState.plist" in byName:
                    state = openstep_plist.loads(read(byName["UIState.plist"]).decode("utf-8"))
                    strings = state.get("DisplayStrings", state.get("displayStrings"))
                value = template_of_raw(raw, strings if isinstance(strings, list) and strings else None)
    except Exception:  # an unreadable template: no completion (strict)
        value = False
    _templateValues.put(files, value)
    return value or None


def store_template(store, folder: Mapping[str, str]):
    """A loader (no argument) of the template of a version of a store, given
    its Glyphs source (``store.folder_files(sha, "hive/glyphs")``, or the
    files a merge would give): read only when asked."""
    files = template_files(folder)
    return lambda: template_of_files(files, store.read_blob)


def package_template(package):
    """A loader of the template of a ``.fontra`` package on disk."""
    import pathlib

    def load():
        root = pathlib.Path(package)
        folder = {}
        base = root / GLYPHS_SOURCE_FOLDER
        if not base.is_dir():
            return None
        data = {}
        for path in base.rglob("*"):
            if path.is_file():
                rel = path.relative_to(root).as_posix()
                content = path.read_bytes()
                blob = blob_id(content)
                folder[rel] = blob
                data[blob] = content
        return template_of_files(template_files(folder), data.__getitem__)

    return load


def backend_template(backend):
    """A loader of the template of the version a backend holds: the Glyphs
    source of its branch's head (Hive's git backend), or of its package on
    disk (a ``.fontra`` backend: tools, tests). Read only when asked."""
    store, tree = getattr(backend, "store", None), getattr(backend, "tree", None)
    if store is not None and tree is not None and hasattr(store, "folder_files"):

        def load():
            files = template_files(store.folder_files(tree.commit_sha, GLYPHS_SOURCE_FOLDER))
            return template_of_files(files, store.read_blob)

        return load
    path = getattr(backend, "path", None)
    if path is not None:
        return package_template(path)
    return lambda: None


def template_parameters(template):
    """A loader of the font's custom parameters as its template has them
    (``template``: a loader of :class:`GlyphsTemplate`): None without a
    template (G3R2-3, ``bracketsync.bracket_feature_tags``)."""

    def load():
        found = _loaded(template)
        if found is None or found is UNKNOWN:
            return None
        return found.keys.get(SOURCE_PARAMETERS_KEY)

    return load


def without_interpolations(instances):
    """Instances as compared: GlyphsApp's ``instanceInterpolations`` out of
    each instance without ``manualInterpolation`` (recomputed from its
    axesValues at each save)."""
    from . import glyphssettings

    return glyphssettings.without_interpolations(instances)


def _loaded(template):
    if template is UNKNOWN or template is None:
        return template
    return template() if callable(template) else template


def _fill(mine: dict, theirs: dict, keys, values) -> None:
    """Each of ``keys`` that ``theirs`` has and ``mine`` lacks, from
    ``values()`` (a dict, or None: left absent)."""
    lacking = [k for k in keys if k not in mine and k in theirs]
    if not lacking:
        return
    found = values()
    if found is None:
        return
    for key in lacking:
        if key in found:
            mine[key] = copy.deepcopy(found[key])


def _has_settings(font: dict) -> bool:
    custom = font.get("customData")
    return isinstance(custom, dict) and INSTANCES_KEY in custom


def as_written(font: dict, other: dict, template=UNKNOWN) -> dict:
    """``font`` (``font-data.json`` as JSON) as it goes into the .glyphs, to
    compare with ``other``: each value it lacks and ``other`` has takes its
    template's (``template``: a loader of :class:`GlyphsTemplate`, a
    template, None for a version without one, or :data:`UNKNOWN`: the other
    side's value). The font settings of a package imported before G2 (no
    :data:`INSTANCES_KEY`) are completed as the export completes them
    (``glyphssettings.view_of_package``); the keys of b at any age."""
    from . import glyphssettings

    if not isinstance(font, dict) or not isinstance(other, dict):
        return font
    font = copy.deepcopy(font)
    given = template
    cache: dict = {}

    def loaded():
        if "t" not in cache:
            cache["t"] = _loaded(given)
        return cache["t"]

    def source(kind, key=None):
        def values():
            t = loaded()
            if t is None:
                return None
            if t is UNKNOWN:
                if kind == "info":
                    return other.get("fontInfo") or {}
                if kind == "fontCustom":
                    return ((other.get("fontInfo") or {}).get("customData")) or {}
                if kind == "source":
                    s = (other.get("sources") or {}).get(key) or {}
                    return s.get("customData") or {}
                return other.get("customData") or {}
            if kind == "info":
                return t.info
            if kind == "fontCustom":
                return t.fontCustom
            if kind == "source":
                return t.sourceCustom.get(key) or {}
            return t.keys

        return values

    if "customData" in font and not isinstance(font["customData"], dict):
        return font
    custom = font.setdefault("customData", {})
    otherCustom = other.get("customData") if isinstance(other.get("customData"), dict) else {}
    if not _has_settings(font):
        info = font.setdefault("fontInfo", {})
        otherInfo = other.get("fontInfo") if isinstance(other.get("fontInfo"), dict) else {}
        if isinstance(info, dict):
            _fill(info, otherInfo, glyphssettings.HIVE_INFO, source("info"))
            infoCustom = info.setdefault("customData", {})
            if isinstance(infoCustom, dict):
                _fill(infoCustom, otherInfo.get("customData") or {}, glyphssettings.FAMILY_KEYS, source("fontCustom"))
                if not infoCustom:
                    info.pop("customData")
            if not info:
                font.pop("fontInfo")
        sources = font.get("sources") if isinstance(font.get("sources"), dict) else {}
        otherSources = other.get("sources") if isinstance(other.get("sources"), dict) else {}
        for sourceId, data in sources.items():
            theirs = otherSources.get(sourceId)
            if not isinstance(data, dict) or not isinstance(theirs, dict) or data.get("isSparse"):
                continue
            mine = data.setdefault("customData", {})
            if isinstance(mine, dict):
                _fill(
                    mine,
                    theirs.get("customData") or {},
                    (*glyphssettings.SOURCE_KEYS, SOURCE_PARAMETERS_KEY),
                    source("source", sourceId),
                )
                if not mine:
                    data.pop("customData")
        _fill(custom, otherCustom, GLYPHS_KEYS, source("keys"))
    _fill(custom, otherCustom, GLYPHS_EXTRA_KEYS, source("keys"))
    if INSTANCES_KEY in custom:
        custom[INSTANCES_KEY] = without_interpolations(custom[INSTANCES_KEY])
    if not custom:
        font.pop("customData")
    return font


def _json_of(data: bytes | None):
    if data is None:
        return {}
    try:
        value = json.loads(data.decode("utf-8"))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def font_data_as_written(old: bytes | None, new: bytes | None, templates=(UNKNOWN, UNKNOWN)):
    """``(old, new)`` as JSON, each :func:`as_written` against the other
    (``templates``: theirs, in that order); None for a side that is not a
    JSON object."""
    a, b = _json_of(old), _json_of(new)
    if a is None or b is None:
        return a, b
    oldTemplate, newTemplate = templates
    return as_written(a, b, oldTemplate), as_written(b, a, newTemplate)


def _font_of_json(value):
    from fontra.core.classes import Font, structure

    try:
        return structure(value, Font)
    except Exception as error:  # Fontra could not read it either
        raise Unreadable(f"font-data.json: {error}") from error


def font_data_changes(
    old: bytes | None, new: bytes | None, templates=(UNKNOWN, UNKNOWN)
) -> list[FontChange]:
    """What changed in ``font-data.json``, as it goes into the .glyphs
    (:func:`as_written`; ``templates``: the loaders of the two versions'
    templates, :data:`UNKNOWN` when not known)."""
    try:
        a, b = read_font_data(old), read_font_data(new)
        rawOld, rawNew = _json_of(old), _json_of(new)  # read once (as_written copies)
        oldJSON, newJSON = rawOld, rawNew
        if rawOld is not None and rawNew is not None:
            oldJSON, newJSON = as_written(rawOld, rawNew, templates[0]), as_written(rawNew, rawOld, templates[1])
        if oldJSON is not None and newJSON is not None:
            a, b = _font_of_json(oldJSON), _font_of_json(newJSON)
    except Unreadable as error:
        return [
            FontChange(
                "customData",
                "Font settings: changed (the file could not be read)",
                [Field("font-data.json", None, str(error))],
            )
        ]
    changes = _font_info_changes(a, b)
    changes += _axes_changes(a, b)
    changes += _sources_changes(a, b)
    # The features' text is in features.txt; their language and custom data
    # in font-data.json.
    if (a.features.language, a.features.customData) != (
        b.features.language,
        b.features.customData,
    ):
        changes.append(
            FontChange(
                "features",
                "Features: settings changed",
                [
                    Field("language", a.features.language, b.features.language),
                    Field(
                        "custom data",
                        _text(a.features.customData),
                        _text(b.features.customData),
                    ),
                ],
            )
        )
    changes += _conditional_substitutions_changes(a, b)
    changes += _custom_data_changes(a.customData, b.customData)
    if oldJSON is not None and newJSON is not None:
        changes += stored_as_fields(rawOld, rawNew, oldJSON, newJSON, templates)
    return changes


# The fields of Fontra a project imported before G2 left to its .glyphs
# (as_written completes them from the template), with words for them.
FIELD_WORDS = {
    "openTypeOS2Type": "fsType",
    "openTypeOS2Selection": "Use Typo Metrics",
    "openTypeOS2TypoAscender": "typo ascender",
    "openTypeOS2TypoDescender": "typo descender",
    "openTypeOS2TypoLineGap": "typo line gap",
    "openTypeHheaAscender": "hhea ascender",
    "openTypeHheaDescender": "hhea descender",
    "openTypeHheaLineGap": "hhea line gap",
    "openTypeOS2WinAscent": "win ascent",
    "openTypeOS2WinDescent": "win descent",
}
_MISSING = object()


def _at(font, path):
    value = font
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return _MISSING
        value = value[key]
    return value


def stored_as_fields(rawOld, rawNew, writtenOld, writtenNew, templates=(UNKNOWN, UNKNOWN)) -> list[FontChange]:
    """The neutral lines of G3R2-4 (audit g3-reverif2): a field of Fontra
    (``fontInfo`` beyond the glyph, its ``customData``'s family keys, a
    source's metrics) absent on one side and present on the other, the same
    once :func:`as_written` completed it from that side's template. The
    .glyphs does not change, but the OTF (fontmake), fontc's fallback and
    Try compile the package itself: said, in no domain
    (:data:`NO_DOMAIN`), « fsType, Use Typo Metrics: stored as fields now,
    same in the .glyphs »."""
    from . import glyphssettings

    if not all(isinstance(f, dict) for f in (rawOld, rawNew, writtenOld, writtenNew)):
        return []
    paths = [(("fontInfo", key), key) for key in glyphssettings.HIVE_INFO]
    paths += [(("fontInfo", "customData", key), key) for key in glyphssettings.FAMILY_KEYS]
    sources = {}
    for font in (rawOld, rawNew):
        for sourceId, source in (font.get("sources") or {}).items() if isinstance(font.get("sources"), dict) else ():
            if isinstance(source, dict):
                sources.setdefault(sourceId, source.get("name") or sourceId)
    for sourceId in sources:
        paths += [(("sources", sourceId, "customData", key), key) for key in glyphssettings.SOURCE_KEYS]
    stored, left = {}, {}  # words -> fields
    for path, key in paths:
        before, after = _at(rawOld, path), _at(rawNew, path)
        if (before is _MISSING) == (after is _MISSING):
            continue
        a, b = _at(writtenOld, path), _at(writtenNew, path)
        if a is _MISSING or b is _MISSING or a != b:
            continue  # a change of the .glyphs too: said by its area
        word = FONT_INFO_LABELS.get(key) or FIELD_WORDS.get(key) or key
        label = f"{sources[path[1]]}: {word}" if path[0] == "sources" else word
        known = templates[0 if before is _MISSING else 1] is not UNKNOWN
        group = stored if before is _MISSING else left
        group.setdefault((word, known), []).append(
            Field(label, None if before is _MISSING else _text(before), None if after is _MISSING else _text(after))
        )
    changes = []
    for group, how in ((stored, "stored as fields now"), (left, "left to the .glyphs now")):
        if not group:
            continue
        words = list(dict.fromkeys(word for word, _ in group))
        known = all(k for _, k in group)
        fields = [f for fs in group.values() for f in fs]
        changes.append(
            FontChange(
                "storedAsFields",
                f"{_names(words)}: {how}" + (", same in the .glyphs" if known else ""),
                fields,
                words="fields stored",
            )
        )
    return changes


# --- features.txt ----------------------------------------------------------------


def _lines(data: bytes | None) -> list[str]:
    return data.decode("utf-8", errors="replace").splitlines() if data else []


def features_changes(
    old: bytes | None, new: bytes | None, detail: bool = False
) -> list[FontChange]:
    """What changed in ``features.txt``: lines added and removed, counted as
    multisets (linear, whatever the size: the only way a commit and the
    history describe it), and with ``detail`` the lines themselves (a
    unified diff) for the detail view, while :data:`MAX_DIFF_CELLS` allows
    it; beyond, the counts and :data:`TOO_MANY_LINES`."""
    a, b = _lines(old), _lines(new)
    if a == b:
        return []
    before, after = Counter(a), Counter(b)
    added = sum((after - before).values())
    removed = sum((before - after).values())
    lines: list[tuple[str, str]] | None = None
    note = None
    if detail and len(a) * len(b) > MAX_DIFF_CELLS:
        note = TOO_MANY_LINES
    elif detail:
        lines = []
        for line in difflib.unified_diff(a, b, lineterm="", n=3):
            if line.startswith(("---", "+++")):
                continue
            if line.startswith("@@"):
                lines.append(("@", line))
                continue
            lines.append((line[:1], line[1:]))
    if added and removed:
        summary = f"Features: {_plural(added, 'line')} added, {removed} removed"
    elif added:
        summary = f"Features: {_plural(added, 'line')} added"
    elif removed:
        summary = f"Features: {_plural(removed, 'line')} removed"
    else:
        summary = "Features: lines moved"
    if lines is None:
        return [FontChange("features", summary, note=note)]
    truncated = len(lines) > MAX_LINES
    return [FontChange("features", summary, lines=lines[:MAX_LINES], truncated=truncated)]


# --- kerning.csv ------------------------------------------------------------------


def _kern_value(value) -> str | None:
    return None if value is None else _num(value)


def kerning_changes(
    old: bytes | None, new: bytes | None, sourceNames: Mapping[str, str] | None = None
) -> list[FontChange]:
    """What changed in ``kerning.csv``: pairs and groups, by source.
    ``sourceNames``: ``{source identifier: name}`` (:func:`source_names`)."""
    sourceNames = sourceNames or {}
    try:
        a, b = read_kerning(old), read_kerning(new)
    except Unreadable as error:
        return [
            FontChange(
                "kerning",
                "Kerning: changed (the file could not be read)",
                [Field("kerning.csv", None, str(error))],
            )
        ]
    changes: list[FontChange] = []
    for kernType in [*b, *(k for k in a if k not in b)]:
        prefix = "Vertical kerning" if kernType == "vkern" else "Kerning"
        x = a.get(kernType) or {"groups1": {}, "groups2": {}, "values": {}}
        y = b.get(kernType) or {"groups1": {}, "groups2": {}, "values": {}}
        items: list[str] = []
        fields: list[Field] = []
        pairs = 0
        sources: list[str] = []
        for pair in sorted(set(x["values"]) | set(y["values"])):
            before, after = x["values"].get(pair, {}), y["values"].get(pair, {})
            if before == after:
                continue
            pairs += 1
            for source in [*after, *(s for s in before if s not in after)]:
                if before.get(source) == after.get(source):
                    continue
                name = sourceNames.get(source, source)
                if name not in sources:
                    sources.append(name)
                fields.append(
                    Field(
                        f"{pair[0]} {pair[1]} ({name})",
                        _kern_value(before.get(source)),
                        _kern_value(after.get(source)),
                    )
                )
        if pairs:
            where = (
                f" ({', '.join(sorted(sources))})"
                if 0 < len(sources) <= MAX_ITEMS
                else f" ({len(sources)} sources)"
                if sources
                else ""
            )
            items.append(f"{_plural(pairs, 'pair')} changed{where}")
        groups = 0
        for side in ("groups1", "groups2"):
            for name in sorted(set(x[side]) | set(y[side])):
                g1, g2 = x[side].get(name), y[side].get(name)
                if g1 == g2:
                    continue
                groups += 1
                fields.append(
                    Field(
                        f"{'left' if side == 'groups1' else 'right'} group {name}",
                        " ".join(g1) if g1 is not None else None,
                        " ".join(g2) if g2 is not None else None,
                    )
                )
        if groups:
            items.append(f"{_plural(groups, 'group')} changed")
        if items:
            changes.append(FontChange("kerning", f"{prefix}: {', '.join(items)}", fields))
    return changes


# --- glyph-info.csv ---------------------------------------------------------------


def _code_points(codePoints: list[int] | None) -> str | None:
    if codePoints is None:
        return None
    return " ".join(f"U+{cp:04X}" for cp in codePoints) or "none"


def glyph_info_changes(old: bytes | None, new: bytes | None) -> list[FontChange]:
    """What changed in ``glyph-info.csv``: glyphs added and removed, code
    points, and the glyphs' other info."""
    try:
        mapA, infoA = read_glyph_info(old)
        mapB, infoB = read_glyph_info(new)
    except Unreadable as error:
        return [
            FontChange(
                "glyphInfo",
                "Glyph info: changed (the file could not be read)",
                [Field("glyph-info.csv", None, str(error))],
            )
        ]
    added = [g for g in mapB if g not in mapA]
    removed = [g for g in mapA if g not in mapB]
    codePoints = [g for g in mapB if g in mapA and mapA[g] != mapB[g]]
    info = [
        g
        for g in sorted(set(infoA) | set(infoB))
        if g in mapA and g in mapB and infoA.get(g) != infoB.get(g)
    ]
    fields: list[Field] = []
    for g in added:
        fields.append(Field(g, None, _code_points(mapB[g])))
    for g in removed:
        fields.append(Field(g, _code_points(mapA[g]), None))
    for g in codePoints:
        fields.append(Field(f"{g} code points", _code_points(mapA[g]), _code_points(mapB[g])))
    for g in info:
        fields.append(Field(f"{g} info", _text(infoA.get(g)), _text(infoB.get(g))))
    items = []
    if added:
        items.append(f"{_names(added)} added")
    if removed:
        items.append(f"{_names(removed)} removed")
    if codePoints:
        if len(codePoints) == 1:
            g = codePoints[0]
            items.append(f"{g} {_code_points(mapA[g])} → {_code_points(mapB[g])}")
        else:
            items.append(f"code points of {_names(codePoints)} changed")
    if info:
        items.append(f"info of {_names(info)} changed")
    if not items:
        return []
    return [FontChange("glyphInfo", f"Glyph info: {'; '.join(items)}", fields)]


# --- all of it ----------------------------------------------------------------------


def file_changes(
    path: str,
    old: bytes | None,
    new: bytes | None,
    sourceNames: Mapping[str, str] | None = None,
    detail: bool = False,
    templates=(UNKNOWN, UNKNOWN),
) -> list[FontChange]:
    """What changed in one of :data:`FONT_FILES` (``detail``: with the
    features' lines, for the detail view; ``templates``: those of the two
    versions, for ``font-data.json``, :func:`font_data_changes`)."""
    if old == new:
        return []
    if path == FONT_DATA:
        return font_data_changes(old, new, templates)
    if path == FEATURES:
        return features_changes(old, new, detail)
    if path == KERNING_FILE:
        return kerning_changes(old, new, sourceNames)
    if path == GLYPH_INFO:
        return glyph_info_changes(old, new)
    raise ValueError(f"not a font file: {path}")


def font_changes(
    old: Mapping[str, bytes | None],
    new: Mapping[str, bytes | None],
    detail: bool = False,
    fontData: bytes | None = None,
    templates=(UNKNOWN, UNKNOWN),
) -> list[FontChange]:
    """What changed beyond the glyphs between two versions of a package,
    given ``{file name: contents}`` for :data:`FONT_FILES` (a missing key or
    None: the file is absent), in the order of :data:`AREAS`. ``detail``:
    with the features' lines (never for a commit message). ``fontData``:
    the ``font-data.json`` that names the kerning's sources when neither
    side holds it (a change of the kerning alone)."""
    sourceNames = source_names(new.get(FONT_DATA) or old.get(FONT_DATA) or fontData)
    changes: list[FontChange] = []
    for path in FONT_FILES:
        changes += file_changes(
            path, old.get(path), new.get(path), sourceNames, detail, templates
        )
    return sort_changes(changes)


def _file_domains(
    path: str, old: bytes | None, new: bytes | None, described, templates=(None, None)
) -> set:
    """The write domains a change of a file beyond the glyph touches. What
    Hive cannot describe counts in the file's domain: nothing closed goes
    through unseen. ``font-data.json`` is compared as it goes into the
    .glyphs (``templates``, :func:`as_written`)."""
    if old == new:
        return set()
    if path == KERNING_FILE:
        return {KERNING}
    if path == FEATURES:
        return {FONTSETTINGS}
    domains = {c.domain for c in described} - {EDIT, NO_DOMAIN}
    if not domains:
        try:
            a, b = font_data_as_written(old, new, templates) if path == FONT_DATA else (None, None)
            if a is None or b is None:
                a, b = json.loads(old or b"{}"), json.loads(new or b"{}")
            same = a == b
        except ValueError:
            same = False
        if not same:
            domains.add(FONTSETTINGS)
    return domains


def domains_written(
    before: Mapping[str, bytes | None],
    after: Mapping[str, bytes | None],
    reference: Mapping[str, bytes | None] | None = None,
    origins: Iterable[Mapping[str, bytes | None]] | None = None,
    templates: Mapping[str, Any] | None = None,
) -> tuple[list[FontChange], list[str]]:
    """What a write (a recipe's hive-write, a merge) changes beyond the
    glyph, from ``before`` to ``after`` (``{file name: contents}`` for
    :data:`BEYOND_THE_GLYPH_FILES`, None: absent), and the write domains it
    touches, in :data:`WRITE_DOMAINS` order: ``kerning.csv`` kerning,
    ``features.txt`` font settings, ``font-data.json`` the domains of its
    areas.

    ``reference``: the same files on the project's default branch, and
    ``origins``: the states the branch may hold without having diverged from
    the default branch (:func:`default_branch_origins`: the merge base, then
    the default branch's states since). A domain is not counted when its
    state after the write is the reference's **and** its state before the
    write is one of ``origins``: a write may bring what the default branch
    already holds to a branch that never changed that domain itself (a
    branch brought up to date, a recurring recipe), never undo work done on
    the branch, nor write what nobody allowed. Without ``origins``, the
    reference alone lets nothing through.

    ``templates``: ``{"before", "after", "reference"}``, the loaders of the
    Glyphs source (hive/glyphs/) of each (:func:`store_template`):
    ``font-data.json`` is compared as it goes into the .glyphs (audit G3R-4,
    :func:`as_written`). Without, no value is completed: an absent value
    counts as absent (nothing closed goes through unseen)."""
    sourceNames = source_names(after.get(FONT_DATA) or before.get(FONT_DATA))
    templates = templates or {}

    def describe(old_files, new_files, oldKey, newKey):
        pair = (templates.get(oldKey), templates.get(newKey))
        changes: list[FontChange] = []
        domains: set[str] = set()
        for path in BEYOND_THE_GLYPH_FILES:
            old, new = old_files.get(path), new_files.get(path)
            if old == new:
                continue
            try:
                described = file_changes(path, old, new, sourceNames, templates=pair)
            except Exception:  # undescribable: still in its file's domain
                described = []
            changes += [c for c in described if c.domain not in (EDIT, NO_DOMAIN)]
            domains |= _file_domains(path, old, new, described, pair)
        return sort_changes(changes), domains

    changes, domains = describe(before, after, "before", "after")
    if reference is not None and domains and origins is not None:
        _, fromReference = describe(reference, after, "reference", "after")
        asReference = domains - fromReference
        if asReference:
            domains -= domains_held(before, origins, asReference)
    return changes, [d for d in WRITE_DOMAINS if d in domains]


# --- the states a branch may hold -----------------------------------------------
#
# A domain's state beyond the glyph is compared by its fingerprint, never by
# a description: ``features.txt`` and ``kerning.csv`` by their git blob id,
# ``font-data.json`` by its JSON, normalized (keys sorted) and hashed apart
# for the plug-ins' custom data and for the rest. Reading a branch's origins
# then costs one hash per state, not one description per state (VF-1). Two
# states whose JSON differ only in form (a default value written out) count
# as different: that can only close more, never open.


class _Memo:
    """A small cache, bounded in entries, safe for threads. Its keys are git
    object ids: what they name never changes."""

    def __init__(self, maxEntries: int):
        self.maxEntries = maxEntries
        self._data: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            value = self._data.get(key)
            if value is not None:
                self._data.move_to_end(key)
            return value

    def put(self, key, value) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.maxEntries:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


# font-data.json blob id -> (font settings, plug-in data) fingerprints.
_fontDataPrints = _Memo(4096)
# A template's files ((path, blob)…) -> GlyphsTemplate (False: unreadable).
_templateValues = _Memo(64)
# commit -> (first parent, blob ids of BEYOND_THE_GLYPH_FILES): about 0.7 kB
# each, 20 MB at most; a walk of ORIGIN_COMMITS fits six times.
_commitSteps = _Memo(30_000)
# (commit, commit) -> merge base.
_SHA = re.compile("[0-9a-f]{40}")
_mergeBases = _Memo(4096)


def blob_id(data: bytes | None) -> str | None:
    """The git blob id of ``data`` (None: absent)."""
    if data is None:
        return None
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class FileState(Mapping):
    """The files beyond the glyph of a commit, ``{file name: contents}``,
    read only when asked; :attr:`blobs` gives their blob ids without
    reading them."""

    def __init__(self, store, blobs: Mapping[str, str | None]):
        self._store = store
        self.blobs = dict(blobs)
        self._read: dict[str, bytes | None] = {}

    def __getitem__(self, path):
        if path not in self.blobs:
            raise KeyError(path)
        if path not in self._read:
            blob = self.blobs[path]
            self._read[path] = self._store.read_blob(blob) if blob else None
        return self._read[path]

    def __iter__(self):
        return iter(self.blobs)

    def __len__(self):
        return len(self.blobs)


def _blob_of(files: Mapping[str, bytes | None], path: str) -> str | None:
    blobs = getattr(files, "blobs", None)
    if blobs is not None:
        return blobs.get(path)
    return blob_id(files.get(path))


def _json_print(value) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _font_data_prints(data: bytes | None) -> tuple[str, str]:
    """``(font settings, plug-in data)`` of a ``font-data.json``: its JSON
    normalized and hashed, the plug-ins' custom data apart. A file that is
    not a JSON object: its bytes, in both (it counts in both)."""
    try:
        font = json.loads(data.decode("utf-8")) if data is not None else {}
    except ValueError:
        font = None
    if not isinstance(font, dict):
        raw = "raw:" + (blob_id(data) or "")
        return raw, raw
    settings = dict(font)
    custom = settings.pop("customData", None)
    plugins = {}
    if isinstance(custom, dict):
        rest = {}
        for key, value in custom.items():
            if customDataDomain(key) == PLUGINDATA:
                plugins[key] = value
            else:
                rest[key] = value
        if rest:
            settings["customData"] = rest
    elif custom is not None:
        settings["customData"] = custom
    return _json_print(settings), _json_print(plugins)


def fingerprints(files: Mapping[str, bytes | None]) -> dict[str, tuple]:
    """``{domain: fingerprint}`` of the files beyond the glyph: equal
    fingerprints, same state of that domain."""
    fontData = _blob_of(files, FONT_DATA)
    prints = _fontDataPrints.get(fontData) if fontData else None
    if prints is None:
        prints = _font_data_prints(files.get(FONT_DATA))
        if fontData:
            _fontDataPrints.put(fontData, prints)
    settings, plugins = prints
    return {
        FONTSETTINGS: (_blob_of(files, FEATURES), settings),
        KERNING: (_blob_of(files, KERNING_FILE),),
        PLUGINDATA: (plugins,),
    }


def domains_held(
    files: Mapping[str, bytes | None],
    candidates: Iterable[Mapping[str, bytes | None]],
    domains: set[str] | frozenset[str],
) -> set[str]:
    """Of ``domains``, those whose state in ``files`` is their state in one
    of ``candidates`` (read lazily, only as far as needed), compared by
    :func:`fingerprints`: no candidate is described."""
    held: set[str] = set()
    wanted = set(domains)
    if not wanted:
        return held
    mine = fingerprints(files)
    for candidate in candidates:
        theirs = fingerprints(candidate)
        held |= {d for d in wanted if mine.get(d) == theirs.get(d)}
        if held == wanted:
            break
    return held


# How far back the default branch is read for the states a branch may hold
# without having diverged (default_branch_origins): beyond, a domain counts.
ORIGIN_COMMITS = 5000
ORIGIN_STATES = 200


def _step(store, sha: str) -> tuple[str | None, tuple]:
    """``(first parent, blob ids of BEYOND_THE_GLYPH_FILES)`` of a commit:
    one commit and one tree read, kept."""
    if not _SHA.fullmatch(sha):
        sha = store.resolve(sha)
    found = _commitSteps.get(sha)
    if found is None:
        found = store.first_parent_and_files(sha, BEYOND_THE_GLYPH_FILES)
        _commitSteps.put(sha, found)
    return found


def files_at(store, sha: str) -> FileState:
    """The files beyond the glyph of a commit (None: absent), read when asked."""
    _, blobs = _step(store, sha)
    return FileState(store, dict(zip(BEYOND_THE_GLYPH_FILES, blobs)))


def merge_base(store, a: str, b: str) -> str | None:
    """``store.merge_base`` of two commits, kept (a name is not kept: what
    it names moves)."""
    if not (_SHA.fullmatch(a) and _SHA.fullmatch(b)):
        return store.merge_base(a, b)
    key = (a, b)
    found = _mergeBases.get(key)
    if found is None:
        found = (store.merge_base(a, b),)
        _mergeBases.put(key, found)
    return found[0]


def _walk_states(store, default_head, base, include_head, origins=None):
    seen: set[tuple] = set()
    commit = default_head
    walked = 0
    while commit is not None and commit != base:
        if walked >= ORIGIN_COMMITS:
            break
        walked += 1
        parent, key = _step(store, commit)
        if key not in seen and (include_head or commit != default_head):
            seen.add(key)
            yield FileState(store, dict(zip(BEYOND_THE_GLYPH_FILES, key)))
            if len(seen) >= ORIGIN_STATES:
                commit = parent
                break
        commit = parent
    if origins is not None and commit is not None and commit != base:
        origins.cut = True  # stopped at a bound, not at the base


def default_branch_states(
    store, default_head: str, base: str | None, *, include_head: bool = True
):
    """The distinct states of the files beyond the glyph on the first-parent
    line of the default branch, newest first, after ``base`` (excluded) and
    up to ``default_head`` (``include_head``: that one too). Read lazily;
    at most :data:`ORIGIN_COMMITS` commits and :data:`ORIGIN_STATES` states."""
    return _walk_states(store, default_head, base, include_head)


class Origins:
    """The states a branch at ``head`` may hold beyond the glyph without
    having diverged from the default branch: the files at their merge base
    (the branch never changed them), then the default branch's states since
    (a copy of the default branch, as a recurring recipe makes). Read
    lazily, once. :attr:`cut`: the reading stopped at its bounds
    (:data:`ORIGIN_STATES`, :data:`ORIGIN_COMMITS`) before the merge base,
    so an older copy of the default branch was not looked for (VF-4)."""

    def __init__(self, store, head: str, default_head: str | None):
        self._store = store
        self._head = head
        self._default = default_head
        self.cut = False

    def __iter__(self):
        if self._default is None:
            return
        base = merge_base(self._store, self._head, self._default)
        if base is not None:
            yield files_at(self._store, base)
        yield from _walk_states(self._store, self._default, base, True, self)


def default_branch_origins(store, head: str, default_head: str | None) -> Origins:
    """:class:`Origins` of a branch at ``head``."""
    return Origins(store, head, default_head)


def copies_reference(
    after: Mapping[str, bytes | None], reference: Mapping[str, bytes | None] | None
) -> set[str]:
    """The write domains whose state in ``after`` is the reference's (a
    write that copies the default branch there)."""
    if reference is None:
        return set()
    mine, theirs = fingerprints(after), fingerprints(reference)
    return {d for d in WRITE_DOMAINS if mine[d] == theirs[d]}


# --- the Glyphs source (hive/glyphs/) -------------------------------------------------
#
# The .glyphs a font came from, kept at import (fontra_hive.glyphsexport):
# one of the font's settings, told as a change of the font info.

GLYPHS_SOURCE_WORDS = "Glyphs source"


def glyphs_source_changes(before: str | None, after: str | None) -> list[FontChange]:
    """What changed in the Glyphs source, given the ids of its folder
    (``hive/glyphs``) in two versions (None: absent)."""
    if before == after:
        return []
    if before is None:
        summary = "Glyphs source added"
    elif after is None:
        summary = "Glyphs source removed"
    else:
        summary = "Glyphs source updated"
    return [FontChange("fontInfo", summary, words=GLYPHS_SOURCE_WORDS)]


def glyphs_source_after(
    base: Mapping[str, str], ours: Mapping[str, str], theirs: Mapping[str, str]
) -> dict[str, str]:
    """The files of the Glyphs source (``{path: blob id}``) once ``theirs``
    is merged into ``ours``, file by file; where both changed a file,
    theirs (a conflict, which changes the source anyway)."""
    after = {}
    for path in sorted(set(base) | set(ours) | set(theirs)):
        b, o, t = base.get(path), ours.get(path), theirs.get(path)
        value = o if t == b else t
        if value is not None:
            after[path] = value
    return after


def glyphs_source_domains(
    ours: Mapping[str, str],
    after: Mapping[str, str],
    default: Mapping[str, str] | None,
    origin: Mapping[str, str] | None,
) -> tuple[list[FontChange], set[str]]:
    """A write (a merge) that changes the Glyphs source from ``ours`` to
    ``after`` touches the font settings, unless it brings the default
    branch's source (``default``) to a branch whose source is still the one
    it started from (``origin``: the source at the merge base with the
    default branch), as :func:`domains_written` lets the font's other
    settings come along."""
    if dict(ours) == dict(after):
        return [], set()
    changes = glyphs_source_changes(
        "ours" if ours else None, "after" if after else None
    )
    if default is not None and origin is not None:
        if dict(after) == dict(default) and dict(ours) == dict(origin):
            return changes, set()
    return changes, {FONTSETTINGS}


def sort_changes(changes: Iterable[FontChange]) -> list[FontChange]:
    order = {area: i for i, area in enumerate(AREAS)}
    return sorted(changes, key=lambda c: order[c.area])


def domains_of(changes: Iterable[FontChange]) -> list[str]:
    """The write domains beyond the glyph the changes touch, in
    :data:`WRITE_DOMAINS` order."""
    touched = {c.domain for c in changes}
    return [d for d in WRITE_DOMAINS if d in touched]


def title_words(changes: Iterable[FontChange]) -> str:
    """``axes, features``: what changed, for a commit's title."""
    words: list[str] = []
    for change in sort_changes(changes):
        word = change.words or AREAS[change.area][1]
        if change.area == "sources" and change.words is None:
            word = "sources"
        if word not in words:
            words.append(word)
    # "sources" says it all when a source changed too.
    if "sources" in words:
        words = [w for w in words if w not in ("line metrics", "font guidelines")]
    return ", ".join(words)
