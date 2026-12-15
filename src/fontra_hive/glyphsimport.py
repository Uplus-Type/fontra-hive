"""Import from Glyphs: what a ``.glyphs`` says that Fontra's model does not
keep, put into the ``.fontra`` package after ``copyFont``.

fontra-glyphs converts the drawing, the kerning and the features. Four
notions of Glyphs are left out of Fontra's model, or kept where Hive cannot
use them; :func:`apply` reads the ``.glyphs`` again (its raw data, as
fontra-glyphs loads it) and writes them into the package:

========================  ===================================================
Glyphs                    In the ``.fontra``
========================  ===================================================
``export = 0``            the font's ``customData``, :data:`SKIP_EXPORT`
                          (``public.skipExportGlyphs``, the name of UFO,
                          which the Download already honours)
bracket layers            a glyph ``<base>.BRACKET.varAlt01`` (``varAlt02``…
                          for another range, the names fontc gives them),
                          one source per master that has a bracket layer
                          and one copied from the master layer for each
                          master that has none (an implicit bracket, marked,
                          not exported back); a rule in
                          ``conditionalSubstitutions``; :data:`BRACKET` in
                          the replacement glyph's ``customData``; the
                          bracket layers taken off the base glyph
colors                    Fontra's development statuses: one definition
                          (:data:`STATUS_DEFINITIONS`) per color the font
                          uses, the glyph's color as the status of each of
                          its sources, a layer's color as the status of
                          that source (:data:`STATUS`)
metrics keys              :data:`METRICS_KEYS` (``{left, right, width}``) in
                          the glyph's ``customData``, and in a source's for
                          the keys of a layer
``userData`` (font,       :data:`USER_DATA` in the ``customData`` of the
glyph, layer),            font, of the glyph, of the layer;
``annotations``,          :data:`ANNOTATIONS` in the layer's;
``DisplayStrings``        :data:`DISPLAY_STRINGS` in the font's (b, g3-s4)
========================  ===================================================

The color fontra-glyphs keeps in the glyph's ``customData``
(``com.glyphsapp.glyph-color``) is taken off: the statuses say it now.

The settings fontra-glyphs does not read (instances, custom parameters,
properties, the licence URL, the description and sample text) go into the
package too, by :func:`fontra_hive.glyphssettings.apply_to_package`: in
Fontra's own fields what Fontra has a field for, in the three keys
``com.fontrahive.glyphs.*`` of the font's ``customData`` the rest.

The export to Glyphs (:mod:`fontra_hive.glyphsexport`) translates back; a
font imported then exported is the file it came from.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import copy
import logging
import os
import pathlib
import re
from dataclasses import dataclass, field, replace

from . import glyphssettings

logger = logging.getLogger(__name__)

# --- the names, in the .fontra -------------------------------------------------------

# The font's customData: the glyphs not to export (UFO's name).
SKIP_EXPORT = "public.skipExportGlyphs"
# The replacement glyph's customData: where its bracket layers came from.
#   {"parent": "dollar",                      the base glyph
#    "axisRules": [{"min": 600}],             the layers' rule, as Glyphs wrote it
#    "layers": [{"layerName": <in this glyph>, "parentLayerName": <in the
#                parent, as fontra-glyphs names it>, "layerId": <Glyphs>,
#                "name": "[600]", "master": <master id>}, ...],
#    "implicit": [<layer names of the sources copied from a master>]}
BRACKET = "com.fontrahive.bracket"
# The glyph's (and a source's) customData: {"left": "=H", "right": "=|n",
# "width": "=240"}, the keys that are set.
METRICS_KEYS = "com.fontrahive.metricsKeys"
# Fontra's development statuses.
STATUS_DEFINITIONS = "fontra.sourceStatusFieldDefinitions"
STATUS = "fontra.development.status"
# What fontra-glyphs puts in a glyph's customData (taken off by the pass).
GLYPHS_COLOR = "com.glyphsapp.glyph-color"
GLYPHS_LAYER_ID = "com.glyphsapp.layer.layerId"

# What GlyphsApp keeps and Fontra's model has no place for (decisions b to f
# of Jérémie, 8 December 2026, brief G3 § 5.3), read by this pass and written
# back by the export, as the file has them:
# - b: the userData of the font, of a glyph (its customData) and of a layer
#   (the Fontra layer's customData), without the keys fontra-glyphs manages
#   (USER_DATA_OF_FONTRA_GLYPHS); the annotations of a layer; the font's
#   DisplayStrings. Only when there are some: an absent key is "none" (or, for
#   a project imported before, "as the template has it").
USER_DATA = "com.fontrahive.glyphs.userData"
ANNOTATIONS = "com.fontrahive.glyphs.annotations"
DISPLAY_STRINGS = "com.fontrahive.glyphs.displayStrings"
# - c: a glyph's properties of the file (:data:`GLYPH_PROPERTY_KEYS`, as the
#   file writes them), in the glyph's customData; a glyph locked in the file
#   is locked in Fontra (LOCKED), and its GLYPH key says the import knew it
#   ({} without any property). A property taken off in Hive is None: the
#   export takes it off the file.
GLYPH = "com.fontrahive.glyphs.glyph"
GLYPH_PROPERTY_KEYS = ("category", "subCategory", "script", "production", "case", "direction", "note", "tags")
LOCKED = "fontra.glyph.locked"
# - d: a layer's attributes of the file (color, SVG, sbix, icolor…: its
#   ``attr`` without the keys of a bracket or a brace layer, which Hive and
#   fontra-glyphs write) and its vertical metrics (``vertWidth``,
#   ``vertOrigin``), in the layer's customData: ``{"attr": {…}, "vertWidth":
#   …, "vertOrigin": …}``, the keys it has.
LAYER_ATTRIBUTES = "com.fontrahive.glyphs.layerAttributes"
MANAGED_ATTR = ("axisRules", "coordinates")
VERTICAL_KEYS = ("vertWidth", "vertOrigin")
# - f: an anchor's orientation in the file (``orientation``: "center" or
#   "right"; "left", GlyphsApp's default, is written by leaving it out), in
#   the anchor's customData. fontra-glyphs writes an anchor's customData
#   into its userData: the export takes the key out first.
ORIENTATION = "com.fontrahive.glyphs.orientation"
ORIENTATIONS = ("left", "center", "right")
# The keys of a layer's userData that fontra-glyphs reads and writes itself
# (the Fontra names of a source and of its layer), and the mark of a layer
# Hive interpolated for the file (INTERPOLATED): never kept by Hive.
USER_DATA_OF_FONTRA_GLYPHS = "xyz.fontra."
INTERPOLATED = "com.fontrahive.interpolated"
# The font's userData key fontra-glyphs writes (features it could not read).
INVALID_FEATURES = "xyz.fontra.invalid-features"

BRACKET_INFIX = ".BRACKET."
IMPLICIT_PREFIX = "implicit-"
# The longest file name (bytes) of the file systems Hive runs on: a
# replacement glyph whose file would be longer is not made (its bracket
# layers stay in their glyph).
MAX_FILE_NAME = 255

# Glyphs' twelve colors, by index: their names (the statuses' labels) and
# RGBA, as glyphsLib gives them.
GLYPHS_COLOR_NAMES = (
    "Red",
    "Orange",
    "Brown",
    "Yellow",
    "Light green",
    "Dark green",
    "Light blue",
    "Dark blue",
    "Purple",
    "Magenta",
    "Light gray",
    "Charcoal",
)
GLYPHS_COLORS = (
    (0.85, 0.26, 0.06, 1),
    (0.99, 0.62, 0.11, 1),
    (0.65, 0.48, 0.2, 1),
    (0.97, 1, 0, 1),
    (0.67, 0.95, 0.38, 1),
    (0.04, 0.57, 0.04, 1),
    (0, 0.67, 0.91, 1),
    (0.18, 0.16, 0.78, 1),
    (0.5, 0.09, 0.79, 1),
    (0.98, 0.36, 0.67, 1),
    (0.75, 0.75, 0.75, 1),
    (0.25, 0.25, 0.25, 1),
)
COLOR_EPSILON = 1 / 512

# The metrics keys of a glyph and of a layer, by format of the file.
METRICS_KEY_NAMES = {
    3: {"left": "metricLeft", "right": "metricRight", "width": "metricWidth"},
    2: {"left": "leftMetricsKey", "right": "rightMetricsKey", "width": "widthMetricsKey"},
}
# Glyphs 2: a bracket layer says its rule in its name ("Bold [600]", "]600]").
BRACKET_LAYER_RE = re.compile(r".*(?P<first_bracket>[\[\]])\s*(?P<value>\d+)\s*\].*")
# Glyphs 2: a brace layer says its place in its name ("{600, 0}").
BRACE_LAYER_RE = re.compile(r"\{([^{}]*)\}")


@dataclass
class ImportReport:
    """What the pass put into the package."""

    skipped: list[str] = field(default_factory=list)  # not exported
    brackets: dict = field(default_factory=dict)  # replacement -> parent
    implicit: list[str] = field(default_factory=list)  # "replacement/master"
    colors: list[str] = field(default_factory=list)  # the statuses' labels
    statuses: int = 0  # sources given a status
    metricsKeys: list[str] = field(default_factory=list)  # glyphs with keys
    # The settings put into the package (glyphssettings.GlyphsSettings.to_json).
    settings: dict = field(default_factory=dict)
    # Glyphs whose bracket layers (some of them) stayed in the glyph: the
    # replacement glyph's name too long for a file.
    keptInParent: list[str] = field(default_factory=list)
    # Brace layers whose place fontra-glyphs had lost ("glyph/layer").
    braces: list[str] = field(default_factory=list)
    # Layers Hive had interpolated for a master (INTERPOLATED, "glyph/master
    # name"): taken out (the glyph interpolated there again, as in Hive),
    # or kept as a source of the glyph: changed in GlyphsApp since.
    interpolatedOut: list[str] = field(default_factory=list)
    interpolatedKept: list[str] = field(default_factory=list)
    # Layers with the mark whose glyph has other traces of a source at that
    # master (G3R-2): the mark is not trusted, the layer is kept.
    interpolatedDoubtful: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "skipped": self.skipped,
            "brackets": self.brackets,
            "implicit": self.implicit,
            "colors": self.colors,
            "statuses": self.statuses,
            "metricsKeys": self.metricsKeys,
            "keptInParent": self.keptInParent,
            "braces": self.braces,
            "interpolatedOut": self.interpolatedOut,
            "interpolatedKept": self.interpolatedKept,
            "interpolatedDoubtful": self.interpolatedDoubtful,
            "settings": self.settings,
            "problems": self.problems,
        }


# --- pure helpers ---------------------------------------------------------------------


def number(value):
    """A number of the file (int, float or a string of one), as a number;
    an int when it is one."""
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def format_version(rawFont: dict) -> int:
    return 3 if number(rawFont.get(".formatVersion", 2)) == 3 else 2


def color_key(value):
    """A color of the file: an index (int), or a tuple of ints (RGBA, or
    gray and alpha); None for none."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        values = tuple(number(v) for v in value)
        return values if all(isinstance(v, (int, float)) for v in values) else None
    value = number(value)
    return value if isinstance(value, int) else None


def color_rgba(key) -> tuple:
    """Fontra's RGBA (0 to 1) of a color of the file."""
    if isinstance(key, int):
        if 0 <= key < len(GLYPHS_COLORS):
            return GLYPHS_COLORS[key]
        return (0, 0, 0, 1)
    values = [v / 255 for v in key]
    if len(values) == 1:
        values = values * 3 + [1]
    elif len(values) == 2:  # gray, alpha
        values = [values[0]] * 3 + [values[1]]
    elif len(values) == 3:
        values = values + [1]
    return tuple(round(v, 4) for v in values[:4])


def color_label(key) -> str:
    if isinstance(key, int) and 0 <= key < len(GLYPHS_COLOR_NAMES):
        return GLYPHS_COLOR_NAMES[key]
    if isinstance(key, int):
        return f"Color {key}"
    return ",".join(str(v) for v in key)


def same_rgba(a, b) -> bool:
    return len(a) == len(b) and all(abs(x - y) <= COLOR_EPSILON for x, y in zip(a, b))


def glyphs_color(rgba):
    """The color of the file for a status' RGBA: one of the twelve, by
    index, when it is one; else RGBA in 0–255."""
    rgba = tuple(rgba)
    if len(rgba) == 3:
        rgba = rgba + (1,)
    for index, known in enumerate(GLYPHS_COLORS):
        if same_rgba(known, rgba):
            return index
    return tuple(int(round(max(0, min(1, v)) * 255)) for v in rgba)


def status_of_color(key, definitions) -> int | None:
    """The status (a definition's value) whose color is this one."""
    if key is None or not definitions:
        return None
    rgba = color_rgba(key)
    for definition in definitions:
        if same_rgba(tuple(definition.get("color", ())), rgba):
            return definition.get("value")
    return None


def is_bracket_layer(rawLayer: dict, version: int) -> bool:
    if version == 3:
        attr = rawLayer.get("attr")
        return isinstance(attr, dict) and "axisRules" in attr
    return bool(BRACKET_LAYER_RE.match(str(rawLayer.get("name", ""))))


def axis_rules(rawLayer: dict, version: int) -> list:
    """A bracket layer's rule, one ``(min, max)`` per axis of the font
    (None: open), as glyphsLib reads it."""
    if version == 3:
        rules = []
        for rule in rawLayer.get("attr", {}).get("axisRules", []) or []:
            rule = rule if isinstance(rule, dict) else {}
            rules.append((number(rule.get("min")), number(rule.get("max"))))
        return rules
    match = BRACKET_LAYER_RE.match(str(rawLayer.get("name", "")))
    value = int(match.group("value"))
    return [(None, value)] if match.group("first_bracket") == "]" else [(value, None)]


def box_of(rules: list, axes: list) -> tuple:
    """The region of a rule, as glyphsLib makes it: ``((axis, min, max),
    ...)`` for the axes the rule narrows, the open ends filled with the
    axis' extremes. ``axes``: ``[(name, minimum, maximum)]``, the font's
    axes in order (design coordinates)."""
    box = []
    for (name, lo, hi), (rmin, rmax) in zip(axes, rules):
        rmin = lo if rmin is None else rmin
        rmax = hi if rmax is None else rmax
        if (rmin, rmax) != (lo, hi):
            box.append((name, rmin, rmax))
    return tuple(box)


def rule_name(box: tuple) -> str:
    """glyphsLib's name for a bracket rule: ``BRACKET.Weight_600_900``."""
    return "BRACKET." + ".".join(
        f"{name}_{number(lo)}_{number(hi)}" for name, lo, hi in sorted(box)
    )


def replacement_name(parent: str, index: int) -> str:
    """The name fontc and glyphsLib give a bracket glyph (1 for the first
    range met)."""
    return f"{parent}{BRACKET_INFIX}varAlt{index:02d}"


def feature_tags(rawFont: dict) -> list[str]:
    """The feature the bracket rules go to: rvrn, unless the font's custom
    parameter *Feature for Feature Variations* says otherwise."""
    for parameter in rawFont.get("customParameters", []) or []:
        if parameter.get("name") == "Feature for Feature Variations":
            value = str(parameter.get("value") or "").strip()
            if value and value != "rvrn":
                return [value]
    return ["rvrn"]


def metrics_keys(raw: dict, version: int) -> dict:
    """The metrics keys of a glyph or a layer of the file: ``{left, right,
    width}``, the ones that are set."""
    names = METRICS_KEY_NAMES[version]
    found = {}
    for side, key in names.items():
        value = raw.get(key)
        if value is not None and str(value) != "":
            found[side] = str(value)
    return found


def layer_id(layerName: str, layer) -> str:
    """The Glyphs layer id of a Fontra layer read by fontra-glyphs: kept in
    its customData, else its name (a master layer is named by its id)."""
    return (getattr(layer, "customData", None) or {}).get(GLYPHS_LAYER_ID) or layerName


def is_background(layerName: str) -> bool:
    """A Fontra layer that is the background of another (fontra-glyphs:
    ``<layer>^background``, or ``<layer>/background`` after a layer of the
    same place)."""
    return layerName.endswith("^background") or layerName.endswith("/background")


def kept_user_data(userData, drop=()) -> dict:
    """A userData of the file without what fontra-glyphs manages
    (``xyz.fontra.*``) and the keys ``drop``."""
    if not isinstance(userData, dict):
        return {}
    return {
        k: copy.deepcopy(v)
        for k, v in userData.items()
        if not str(k).startswith(USER_DATA_OF_FONTRA_GLYPHS) and k not in drop
    }


def layer_extras(rawLayer: dict, version: int) -> dict:
    """What a layer of the file has that Fontra's layer has no place for, as
    the layer's ``customData`` keeps it: its userData (b), its annotations
    (b), its attributes and vertical metrics (d). Only the keys that have
    something."""
    extras = {}
    userData = kept_user_data(rawLayer.get("userData"), drop=(INTERPOLATED,))
    if userData:
        extras[USER_DATA] = userData
    annotations = rawLayer.get("annotations")
    if isinstance(annotations, list) and annotations:
        extras[ANNOTATIONS] = copy.deepcopy(annotations)
    attributes = layer_attributes(rawLayer)
    if attributes:
        extras[LAYER_ATTRIBUTES] = attributes
    return extras


def layer_attributes(rawLayer: dict) -> dict:
    """A layer's attributes of the file (d): ``attr`` without what Hive and
    fontra-glyphs write (:data:`MANAGED_ATTR`), and its vertical metrics."""
    out = {}
    attr = rawLayer.get("attr")
    if isinstance(attr, dict):
        kept = {k: copy.deepcopy(v) for k, v in attr.items() if k not in MANAGED_ATTR}
        if kept:
            out["attr"] = kept
    for key in VERTICAL_KEYS:
        if rawLayer.get(key) is not None:
            out[key] = rawLayer[key]
    return out


def glyph_properties(raw: dict) -> dict:
    """A glyph's properties of the file (c), as the file writes them."""
    return {k: copy.deepcopy(raw[k]) for k in GLYPH_PROPERTY_KEYS if k in raw and raw[k] is not None}


def _print_number(value) -> float:
    value = number(value)
    if not isinstance(value, (int, float)):
        return 0.0
    value = round(float(value), 3)
    return 0.0 if value == 0 else value


def _point(value, default=(0, 0)) -> list:
    if isinstance(value, str):  # Glyphs 2: "{x, y}"
        value = [v for v in value.strip("{} ").split(",")]
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        value = default
    return [_print_number(value[0]), _print_number(value[1])]


def drawing_print(rawLayer: dict) -> str:
    """A short hash of the drawing of a layer of the file, as GlyphsApp
    writes it: its contours (closed or not, each node's position and type),
    its components (glyph, position, scale, angle, slant, smart values), its
    anchors (name, position) and its width. Not what GlyphsApp changes by
    itself when it saves (the date, userData, the keys' order, a
    component's alignment), numbers to three decimals. The mark of a layer
    the export interpolated (:data:`INTERPOLATED`)."""
    import hashlib
    import json

    shapes = []
    for shape in rawLayer.get("shapes") or []:
        if not isinstance(shape, dict):
            continue
        if "ref" in shape:
            piece = shape.get("piece") if isinstance(shape.get("piece"), dict) else {}
            shapes.append(
                [
                    "component",
                    str(shape["ref"]),
                    _point(shape.get("pos")),
                    _point(shape.get("scale"), (1, 1)),
                    _print_number(shape.get("angle", 0)),
                    _point(shape.get("slant")),
                    sorted([str(k), _print_number(v)] for k, v in piece.items()),
                ]
            )
        else:
            nodes = []
            for node in shape.get("nodes") or []:
                if isinstance(node, (list, tuple)) and len(node) >= 3:
                    nodes.append([_print_number(node[0]), _print_number(node[1]), str(node[2])])
            shapes.append(["path", int(number(shape.get("closed", 0)) or 0), nodes])
    anchors = [
        [str(a.get("name", "")), _point(a.get("pos"))]
        for a in rawLayer.get("anchors") or []
        if isinstance(a, dict)
    ]
    data = {"shapes": shapes, "anchors": anchors, "width": _print_number(rawLayer.get("width", 0))}
    text = json.dumps(data, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _marked(rawLayer) -> bool:
    data = rawLayer.get("userData") if isinstance(rawLayer, dict) else None
    return isinstance(data, dict) and isinstance(data.get(INTERPOLATED), str)


def _drawn(rawLayer) -> bool:
    """A layer (or a background) with something drawn in it."""
    return isinstance(rawLayer, dict) and bool(rawLayer.get("shapes") or rawLayer.get("anchors"))


def interpolated_doubt(raw: dict, rawLayer: dict, masterIds) -> str | None:
    """Why the mark of the master layer ``rawLayer`` of the glyph ``raw`` is
    not trusted, or None (audit G3R-2: the mark could be forged in the
    userData Hive keeps; the export no longer writes it from there, and the
    import is careful too). The export interpolates a master layer, and the
    bracket layers of that master (marked too), nothing else: another layer
    of the glyph at that master that is not marked (a bracket, a colour
    layer, a backup: not a brace, which has its own place), or a background
    drawn, is a trace of a source there; a glyph whose master layers all
    carry the mark would be left with none."""
    master = rawLayer.get("layerId")
    for other in raw.get("layers") or []:
        if not isinstance(other, dict) or other is rawLayer:
            continue
        if other.get("associatedMasterId") != master or _marked(other):
            continue
        attr = other.get("attr") if isinstance(other.get("attr"), dict) else {}
        if "coordinates" in attr or str(other.get("name", "")).startswith("{"):
            continue  # a brace layer: its own place, not this master's
        return "other layers of the glyph at that master"
    if _drawn(rawLayer.get("background")):
        return "a background drawn"
    masters = [
        L for L in raw.get("layers") or []
        if isinstance(L, dict) and L.get("layerId") in masterIds and not L.get("associatedMasterId")
    ]
    if masters and all(_marked(L) for L in masters):
        return "every master layer of the glyph carries the mark"
    return None


def interpolated_added(raw: dict, rawLayer: dict, version: int) -> list[str]:
    """What a layer Hive interpolated for the file has that the export did
    not write, beyond its drawing (audit G3R-13: the print counts the
    drawing only): guides, metrics keys, annotations, hints, attributes or
    vertical metrics, a userData of its own, an anchor's orientation other
    than the one its anchor has in the glyph's other master layers (the
    export takes the anchors' settings from the default source). Words, for
    the report; empty when nothing was added."""
    added = []
    if rawLayer.get("guides") or rawLayer.get("guideLines"):
        added.append("guides")
    if metrics_keys(rawLayer, version):
        added.append("metrics keys")
    if rawLayer.get("annotations"):
        added.append("annotations")
    if rawLayer.get("hints"):
        added.append("hints")
    if layer_attributes(rawLayer):
        added.append("attributes")
    if kept_user_data(rawLayer.get("userData"), drop=(INTERPOLATED,)):
        added.append("userData")
    others: dict = {}
    for other in raw.get("layers") or []:
        if not isinstance(other, dict) or other is rawLayer or other.get("associatedMasterId") or _marked(other):
            continue
        seen: dict = {}
        for anchor in other.get("anchors") or []:
            if isinstance(anchor, dict):
                rank = seen.get(anchor.get("name"), 0)
                seen[anchor.get("name")] = rank + 1
                others.setdefault((anchor.get("name"), rank), set()).add(orientation_of(anchor))
    seen = {}
    for anchor in rawLayer.get("anchors") or []:
        if not isinstance(anchor, dict):
            continue
        rank = seen.get(anchor.get("name"), 0)
        seen[anchor.get("name")] = rank + 1
        value = orientation_of(anchor)
        if value is not None and value not in others.get((anchor.get("name"), rank), set()):
            added.append("an anchor's orientation")
            break
    return added


def orientation_of(rawAnchor) -> str | None:
    """An anchor's orientation in the file: "center", "right", or None for
    "left" (GlyphsApp's default, left out of the file)."""
    if not isinstance(rawAnchor, dict):
        return None
    value = rawAnchor.get("orientation")
    value = {1: "right", 2: "center"}.get(number(value), value) if not isinstance(value, str) else value
    return value if value in ("center", "right") else None


def anchors_with_orientations(layer, rawLayer: dict):
    """The Fontra layer with the orientation of each of its anchors of the
    file (f) in the anchor's customData; None when none has one. Anchors
    are matched by name, in their order (fontra-glyphs keeps it)."""
    rawAnchors = [a for a in rawLayer.get("anchors") or [] if isinstance(a, dict)]
    found = {}
    for rawAnchor in rawAnchors:
        found.setdefault(rawAnchor.get("name"), []).append(orientation_of(rawAnchor))
    seen, anchors, changed = {}, [], False
    for anchor in layer.glyph.anchors:
        rank = seen.get(anchor.name, 0)
        seen[anchor.name] = rank + 1
        values = found.get(anchor.name) or []
        value = values[rank] if rank < len(values) else None
        if value is not None:
            anchor = replace(anchor, customData={**(anchor.customData or {}), ORIENTATION: value})
            changed = True
        anchors.append(anchor)
    if not changed:
        return None
    return replace(layer, glyph=replace(layer.glyph, anchors=anchors))


def font_extras(rawFont: dict, source: pathlib.Path | None = None) -> dict:
    """What the font level of the file has that Fontra has no place for, as
    the font's ``customData`` keeps it: its userData and its DisplayStrings
    (b). A ``.glyphspackage`` keeps its DisplayStrings in ``UIState.plist``."""
    extras = {}
    userData = kept_user_data(rawFont.get("userData"))
    if userData:
        extras[USER_DATA] = userData
    strings = rawFont.get("DisplayStrings")
    if strings is None and source is not None and pathlib.Path(source).is_dir():
        uiState = pathlib.Path(source) / "UIState.plist"
        if uiState.is_file():
            import openstep_plist

            data = openstep_plist.loads(uiState.read_text("utf-8"))
            strings = data.get("DisplayStrings", data.get("displayStrings"))
    if isinstance(strings, list) and strings:
        extras[DISPLAY_STRINGS] = [str(s) for s in strings]
    return extras


# --- the pass -------------------------------------------------------------------------


def _new_file(path: pathlib.Path) -> None:
    """The file at ``path`` taken away, so that writing makes a new one."""
    if os.path.lexists(path):
        os.unlink(path)


def _open_glyphs(source: pathlib.Path):
    import fontra_glyphs.backend as fgb

    cls = (
        fgb.GlyphsPackageBackend
        if source.suffix.lower() == ".glyphspackage"
        else fgb.GlyphsBackend
    )
    return cls.fromPath(source)


def axis_order(glyphs) -> list[str]:
    """The names of the font's axes in the file's order. fontra-glyphs keeps
    ``axisNames`` as a set (no order); its ``axes`` list is in the file's
    order, the order of a bracket layer's ``axisRules`` and of a brace
    layer's ``coordinates``."""
    names = [a.name for a in getattr(glyphs, "axes", None) or [] if a.name in glyphs.axisNames]
    return names + sorted(n for n in glyphs.axisNames if n not in names)


def brace_location(rawLayer: dict, version: int, axisNames: list) -> dict | None:
    """The place of a brace layer of the file, ``{axis: value}`` in design
    coordinates (``attr.coordinates`` in Glyphs 3, ``{600, 0}`` in a layer's
    name in Glyphs 2), or None for another layer."""
    if version == 3:
        values = (rawLayer.get("attr") or {}).get("coordinates")
    else:
        name = str(rawLayer.get("name", ""))
        match = BRACE_LAYER_RE.search(name) if ".background" not in name else None
        values = match.group(1).split(",") if match else None
    if not isinstance(values, list) or not values:
        return None
    numbers = [number(v) for v in values]
    if any(not isinstance(v, (int, float)) for v in numbers):
        return None
    return dict(zip(axisNames, numbers))


def file_axes(glyphs) -> list:
    """``[(name, minimum, maximum)]``: every axis of the file, in its order,
    in design coordinates from its masters, the axes without range too
    (all masters at one value: ``minimum == maximum``), which fontra-glyphs
    leaves out of the font. A bracket layer's ``axisRules`` and a brace
    layer's ``coordinates`` have one entry per axis of the file (audit
    G3-3): read with the font's axes alone, they are read shifted."""
    gsFont = getattr(glyphs, "gsFont", None)
    if gsFont is None:
        return _axes(glyphs)
    from glyphsLib.builder.axes import get_axis_definitions

    axes = []
    masters = list(gsFont.masters)
    for definition in get_axis_definitions(gsFont):
        values = [definition.get_design_loc(m) for m in masters]
        values = [number(v) for v in values if v is not None]
        axes.append((definition.name, min(values), max(values)) if values else (definition.name, 0, 0))
    return axes


def _axes(glyphs) -> list:
    """``[(name, minimum, maximum)]``: the font's axes in design coordinates,
    from its masters (what glyphsLib's designspace has), in the file's order
    (:func:`axis_order`)."""
    axes = []
    locations = list(glyphs.locationByMasterID.values())
    for name in axis_order(glyphs):
        values = [loc[name] for loc in locations if name in loc]
        if values:
            axes.append((name, min(values), max(values)))
        else:
            axes.append((name, 0, 0))
    return axes


def base_definitions(definitions) -> list | None:
    """The status definitions a project already has (its default branch),
    kept as they are: only well-formed ones (a dict with an integer
    ``value``), in their order; None when there are none."""
    if not isinstance(definitions, list):
        return None
    kept = [
        dict(d)
        for d in definitions
        if isinstance(d, dict) and isinstance(d.get("value"), int) and not isinstance(d.get("value"), bool)
    ]
    return kept or None


def next_status_value(definitions) -> int:
    """The value of a definition added at the end: its place in the list
    (Fontra reads ``definitions[status]``), never one already taken."""
    taken = [d.get("value") for d in definitions if isinstance(d.get("value"), int)]
    return max([len(definitions)] + [v + 1 for v in taken])


async def apply(
    source: pathlib.Path, package: pathlib.Path, *, statusDefinitions: list | None = None
) -> ImportReport:
    """Put into ``package`` (the ``.fontra`` that ``copyFont`` made of
    ``source``, a ``.glyphs`` file or a ``.glyphspackage``) what the
    ``.glyphs`` says that the conversion left out.

    Nothing is written before everything is read and decided; a glyph is
    written as a new file (the file it replaces taken away first: ``package``
    may share its glyphs' files with another package, see
    :func:`fontra_hive.importer.glyphs_pass`). A replacement glyph whose
    file name would be too long is not made: its bracket layers stay in
    their glyph, which is reported (``keptInParent``).

    ``statusDefinitions``: those the project already has (its default
    branch, which a new branch starts from). They stay as they are, in
    their order with their values; a color of the file is the definition
    of the same RGBA, and a color none has is added at the end. So the
    statuses of the project's glyphs keep their meaning when the import
    comes back by a merge (*Font settings only*)."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import (
        ConditionalSubstitutions,
        GlyphSource,
        Layer,
        SubstitutionCondition,
        SubstitutionConditionSet,
        SubstitutionRule,
        VariableGlyph,
    )

    report = ImportReport()
    source, package = pathlib.Path(source), pathlib.Path(package)
    glyphs = _open_glyphs(source)
    font = getFileSystemBackend(package)
    try:
        glyphFile = font.getGlyphFilePath  # where each glyph is written
        version = format_version(glyphs.rawFontData)
        rawGlyphs = {g.get("glyphname"): g for g in glyphs.rawGlyphsData}
        glyphMap = await font.getGlyphMap()
        customData = dict(await font.getCustomData())
        axes = file_axes(glyphs)
        axisOrder = [name for name, _, _ in axes]
        ranged = set(glyphs.axisNames)
        masterIds = list(glyphs.locationByMasterID)
        masterNames = {m.id: m.name for m in glyphs.gsFont.masters}

        # The colors the font uses: the twelve by index first, then the
        # others in the order met.
        used = []
        for raw in glyphs.rawGlyphsData:
            for key in [color_key(raw.get("color"))] + [
                color_key(L.get("color")) for L in raw.get("layers", []) or []
            ]:
                if key is not None and key not in used:
                    used.append(key)
        used.sort(key=lambda k: (0, k, ()) if isinstance(k, int) else (1, 0, ()))
        base = base_definitions(statusDefinitions)
        definitions = base if base is not None else list(customData.get(STATUS_DEFINITIONS) or [])
        valueOf = {}
        for key in used:
            rgba = color_rgba(key)
            found = next(
                (d for d in definitions if same_rgba(tuple(d.get("color", ())), rgba)), None
            )
            if found is None:
                found = {
                    "color": list(rgba),
                    "label": color_label(key),
                    "value": next_status_value(definitions),
                }
                definitions.append(found)
                report.colors.append(found["label"])
            valueOf[key] = found["value"]

        skipped = [
            name
            for name, raw in rawGlyphs.items()
            if name in glyphMap and number(raw.get("export", 1)) == 0
        ]

        rules: dict[tuple, dict] = {}  # box -> {"name", "substitutions"}
        changedGlyphs = {}
        newGlyphs = {}
        for name in glyphMap:
            raw = rawGlyphs.get(name)
            if raw is None:
                continue
            glyph = await font.getGlyph(name)
            if glyph is None:
                continue
            rawLayers = {L.get("layerId"): L for L in raw.get("layers", []) or []}
            glyphColor = color_key(raw.get("color"))
            changed = False

            # Metrics keys of the glyph.
            customGlyph = dict(glyph.customData)
            if GLYPHS_COLOR in customGlyph:
                del customGlyph[GLYPHS_COLOR]
                changed = True
            keys = metrics_keys(raw, version)
            if keys:
                customGlyph[METRICS_KEYS] = keys
                report.metricsKeys.append(name)
                changed = True
            # c: the glyph's properties, and its lock.
            properties = glyph_properties(raw)
            locked = number(raw.get("locked", 0)) == 1
            if properties or locked:
                customGlyph[GLYPH] = properties
                changed = True
            if locked:
                customGlyph[LOCKED] = True
            # b: the glyph's userData.
            glyphUserData = kept_user_data(raw.get("userData"))
            if glyphUserData:
                customGlyph[USER_DATA] = glyphUserData
                changed = True

            def status_for(rawLayer):
                key = color_key(rawLayer.get("color")) if rawLayer else None
                key = glyphColor if key is None else key
                return valueOf.get(key) if key is not None else None

            def source_data(glyphSource, rawLayer):
                data = dict(glyphSource.customData)
                status = status_for(rawLayer)
                if status is not None:
                    data[STATUS] = status
                    report.statuses += 1
                layerKeys = metrics_keys(rawLayer, version) if rawLayer else {}
                if layerKeys:
                    data[METRICS_KEYS] = layerKeys
                return data

            # A layer Hive interpolated for a master the glyph had no source
            # at (glyphsexport.fill_masters): unchanged since (its print is
            # its mark), taken out: the glyph is interpolated there again, as
            # it was in Hive. Changed in GlyphsApp: kept, a source of the glyph.
            dropped = set()
            for glyphSource in glyph.sources:
                if glyphSource.location:
                    continue
                rawLayer = rawLayers.get(layer_id(glyphSource.layerName, glyph.layers.get(glyphSource.layerName)))
                mark = ((rawLayer or {}).get("userData") or {}).get(INTERPOLATED)
                if not isinstance(mark, str) or rawLayer.get("associatedMasterId"):
                    continue
                where = f"{name}/{masterNames.get(rawLayer.get('layerId'), rawLayer.get('layerId'))}"
                if drawing_print(rawLayer) != mark or interpolated_added(raw, rawLayer, version):
                    # Changed in GlyphsApp: its drawing, or what Hive keeps
                    # of a layer beside it (G3R-13). Kept, and said.
                    report.interpolatedKept.append(where)
                elif interpolated_doubt(raw, rawLayer, masterIds):
                    report.interpolatedDoubtful.append(where)
                else:
                    dropped.add(glyphSource.layerName)
                    report.interpolatedOut.append(where)
            if dropped:
                changed = True
                glyph = replace(
                    glyph,
                    sources=[s for s in glyph.sources if s.layerName not in dropped],
                    layers={
                        n: L
                        for n, L in glyph.layers.items()
                        if n not in dropped and not any(n.startswith(d + "^") or n.startswith(d + "/") for d in dropped)
                    },
                )

            sources = []
            for glyphSource in glyph.sources:
                layer = glyph.layers.get(glyphSource.layerName)
                rawLayer = rawLayers.get(layer_id(glyphSource.layerName, layer))
                data = source_data(glyphSource, rawLayer)
                if data != glyphSource.customData:
                    changed = True
                glyphSource = replace(glyphSource, customData=data)
                # A brace layer: its place as the file says it. fontra-glyphs
                # (fixSmartComponentSourceLocationsFromGlyphs) drops the place
                # of a glyph's only brace layer in a font of two axes or more
                # (each of its values used by that source alone), which then
                # sits at the default.
                place = (
                    brace_location(rawLayer, version, axisOrder)
                    if rawLayer is not None and not glyph.axes
                    else None
                )
                if place:
                    place = {k: v for k, v in place.items() if k in ranged}
                if place and (glyphSource.location != place or glyphSource.locationBase is not None):
                    glyphSource = replace(glyphSource, location=place, locationBase=None)
                    report.braces.append(f"{name}/{glyphSource.layerName}")
                    changed = True
                sources.append(glyphSource)
            layers = dict(glyph.layers)

            # What a layer of the file has that Fontra's has no place for
            # (b, d, f), in the layer's customData: it goes with the layer,
            # into a bracket glyph too.
            for layerName, layer in list(layers.items()):
                if is_background(layerName):
                    continue
                rawLayer = rawLayers.get(layer_id(layerName, layer))
                if rawLayer is None:
                    continue
                extras = layer_extras(rawLayer, version)
                if extras:
                    layer = replace(layer, customData={**layer.customData, **extras})
                    layers[layerName] = layer
                    changed = True
                oriented = anchors_with_orientations(layer, rawLayer)
                if oriented is not None:
                    layers[layerName] = oriented
                    changed = True

            # Bracket layers: a replacement glyph per range.
            byLayerId = {layer_id(n, L): n for n, L in glyph.layers.items() if "^" in n}
            boxes: dict[tuple, list] = {}
            rulesOf: dict[tuple, list] = {}
            rawBrackets = [
                (rawLayer, box_of(axis_rules(rawLayer, version), axes))
                for rawLayer in raw.get("layers", []) or []
                if is_bracket_layer(rawLayer, version)
            ]
            # The ranges with a bracket layer that is not marked. A marked one
            # alone in its range is no longer what Hive wrote (its range
            # changed, or the bracket's own layers deleted): kept, else its
            # bracket would be lost.
            drawnBoxes = {box for rawLayer, box in rawBrackets if not _marked(rawLayer)}
            takenOut: dict[tuple, set] = {}  # box -> the masters whose layer is taken out
            for rawLayer, box in rawBrackets:
                # A bracket layer Hive interpolated for a master (as its
                # master layer above): taken out when unchanged.
                mark = (rawLayer.get("userData") or {}).get(INTERPOLATED)
                if isinstance(mark, str):
                    where = f"{name}/{masterNames.get(rawLayer.get('associatedMasterId'), '')} {rawLayer.get('name', '')}".rstrip()
                    if (
                        box in drawnBoxes
                        and drawing_print(rawLayer) == mark
                        and not interpolated_added(raw, rawLayer, version)
                    ):
                        takenOut.setdefault(box, set()).add(rawLayer.get("associatedMasterId"))
                        parentLayerName = byLayerId.get(rawLayer.get("layerId"))
                        if parentLayerName is not None:
                            layers.pop(parentLayerName, None)
                            layers.pop(parentLayerName + "/background", None)
                        report.interpolatedOut.append(where)
                        continue
                    report.interpolatedKept.append(where)
                if not box:
                    report.problems.append(f"{name}: a bracket layer without a range")
                    continue
                boxes.setdefault(box, []).append(rawLayer)
                rulesOf.setdefault(box, rawLayer.get("attr", {}).get("axisRules"))
            for index, (box, bracketLayers) in enumerate(boxes.items(), start=1):
                newName = replacement_name(name, index)
                if newName in glyphMap:
                    report.problems.append(f"{name}: {newName} is already a glyph")
                    continue
                if len(glyphFile(newName).name.encode("utf-8")) > MAX_FILE_NAME:
                    report.problems.append(
                        f"{name}: {newName} is too long a name for a file: "
                        "its bracket layers stay in the glyph"
                    )
                    if name not in report.keptInParent:
                        report.keptInParent.append(name)
                    continue
                newSources, newLayers, entries, implicit = [], {}, [], []
                masters = []
                for rawLayer in bracketLayers:
                    layerId = rawLayer.get("layerId")
                    master = rawLayer.get("associatedMasterId")
                    parentLayerName = byLayerId.get(layerId)
                    if parentLayerName is None or master not in glyphs.locationByMasterID:
                        report.problems.append(f"{name}: bracket layer {layerId} not found")
                        continue
                    masters.append(master)
                    newSources.append(
                        GlyphSource(
                            name="",
                            layerName=layerId,
                            locationBase=master,
                            customData=source_data(GlyphSource(name="", layerName=layerId), rawLayer),
                        )
                    )
                    newLayers[layerId] = layers.pop(parentLayerName)
                    background = parentLayerName + "/background"
                    if background in layers:
                        newLayers[layerId + "^background"] = layers.pop(background)
                    entries.append(
                        {
                            "layerName": layerId,
                            "parentLayerName": parentLayerName,
                            "layerId": layerId,
                            "name": rawLayer.get("name", ""),
                            "master": master,
                        }
                    )
                if not entries:
                    continue
                # A master without a bracket layer: its own layer (glyphsLib's
                # implicit bracket), copied, not exported back. Not where the
                # file had one Hive interpolated, taken out above: the bracket
                # is interpolated there, as it was (lot g3-corr9).
                for master in masterIds:
                    if master in masters or master in takenOut.get(box, ()):
                        continue
                    parentSource = next(
                        (
                            s
                            for s in sources
                            if s.locationBase == master and not s.location
                        ),
                        None,
                    )
                    if parentSource is None:
                        continue
                    layerName = IMPLICIT_PREFIX + master
                    newSources.append(
                        GlyphSource(
                            name="",
                            layerName=layerName,
                            locationBase=master,
                            customData={
                                k: v
                                for k, v in parentSource.customData.items()
                                if k == STATUS
                            },
                        )
                    )
                    parentLayer = layers[parentSource.layerName]
                    newLayers[layerName] = Layer(
                        glyph=copy.deepcopy(parentLayer.glyph),
                        customData={
                            k: v for k, v in parentLayer.customData.items() if k != GLYPHS_LAYER_ID
                        },
                    )
                    implicit.append(layerName)
                    report.implicit.append(f"{newName}/{master}")
                # Sources in the order of the masters.
                order = {m: i for i, m in enumerate(masterIds)}
                newSources.sort(key=lambda s: order.get(s.locationBase, len(order)))
                info = {
                    "parent": name,
                    "axisRules": copy.deepcopy(rulesOf[box]) if version == 3 else None,
                    # The axes its axisRules are written for: the file's.
                    "axes": axisOrder,
                    "layers": entries,
                    "implicit": implicit,
                }
                if version != 3:
                    info.pop("axisRules")
                    info.pop("axes")
                newGlyphs[newName] = VariableGlyph(
                    name=newName,
                    axes=copy.deepcopy(glyph.axes),
                    sources=newSources,
                    layers=newLayers,
                    customData={BRACKET: info},
                )
                report.brackets[newName] = name
                changed = True
                if name in skipped:
                    skipped.append(newName)  # as glyphsLib: no rule
                    continue
                rule = rules.setdefault(box, {"name": rule_name(box), "substitutions": {}})
                rule["substitutions"][name] = newName

            if changed:
                changedGlyphs[name] = replace(
                    glyph, sources=sources, layers=layers, customData=customGlyph
                )

        for name, glyph in changedGlyphs.items():
            _new_file(glyphFile(name))
            await font.putGlyph(name, glyph, list(glyphMap[name]))
        for name, glyph in newGlyphs.items():
            _new_file(glyphFile(name))
            await font.putGlyph(name, glyph, [])

        if rules:
            substitutions = await font.getConditionalSubstitutions()
            tags = substitutions.featureTags if substitutions.rules else feature_tags(glyphs.rawFontData)
            newRules = list(substitutions.rules)
            for box, rule in rules.items():
                newRules.append(
                    SubstitutionRule(
                        name=rule["name"],
                        conditionSets=[
                            SubstitutionConditionSet(
                                conditions=[
                                    SubstitutionCondition(name=axis, minValue=lo, maxValue=hi)
                                    for axis, lo, hi in box
                                ]
                            )
                        ],
                        substitutions=dict(rule["substitutions"]),
                    )
                )
            await font.putConditionalSubstitutions(
                ConditionalSubstitutions(featureTags=list(tags), rules=newRules)
            )

        newCustom = dict(customData)
        if skipped:
            known = list(newCustom.get(SKIP_EXPORT) or [])
            newCustom[SKIP_EXPORT] = known + [n for n in skipped if n not in known]
            report.skipped = skipped
        if used or base is not None:
            newCustom[STATUS_DEFINITIONS] = definitions
        # b: the font's userData and DisplayStrings.
        newCustom.update(font_extras(glyphs.rawFontData, source))
        if newCustom != customData:
            await font.putCustomData(newCustom)

        # The settings fontra-glyphs does not read.
        settings = await glyphssettings.apply_to_package(glyphs.rawFontData, font)
        report.settings = settings.to_json()
        report.problems += settings.problems
    finally:
        await font.aclose()
        await glyphs.aclose()
    if report.problems:
        logger.warning("Glyphs import: %s", "; ".join(report.problems[:10]))
    return report
