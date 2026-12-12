"""The font level of a Glyphs 3 file and the settings of a ``.fontra``, both
ways: one translator for the import, for the export into a Glyphs source
(the template kept at import) and for the export of a font born in Hive
(a skeleton built here).

What Fontra already shows and edits stays in Fontra's fields; only what
Fontra has no field for goes into three keys of the font's ``customData``
(:data:`INSTANCES`, :data:`CUSTOM_PARAMETERS`, :data:`PROPERTIES`), and into
:data:`CUSTOM_PARAMETERS` of a source's ``customData`` for a master's own
parameters:

======================================  ======================================
``.fontra``                             Glyphs 3
======================================  ======================================
``unitsPerEm``, ``fontInfo``:           ``unitsPerEm``, ``familyName``,
familyName, versionMajor, versionMinor  ``versionMajor``, ``versionMinor``
``fontInfo``: copyright, designer and   ``properties`` (:data:`INFO_PROPERTIES`;
URL, manufacturer and URL, licence and  a localized property keeps its other
licence URL, trademark, vendorID,       languages in :data:`PROPERTIES`)
description, sample text
``FontInfo.customData``, UFO names of   the custom parameters (and the Glyphs 3
Fontra's font info (:data:`FAMILY_KEYS`) properties) glyphsLib translates to
                                        them
axes (continuous)                       ``axes``; *Axis Mappings* for every
                                        axis as soon as one has a mapping
sources that are not sparse             ``fontMaster``: id kept, name,
                                        ``axesValues``, metrics and zones,
                                        italic angle, guides, *Axis Location*
``FontSource.customData``, UFO names    the master's custom parameters
of Fontra's sources (:data:`SOURCE_KEYS`)
sparse sources                          brace layers of the glyphs (written
                                        by fontra-glyphs)
:data:`INSTANCES`                       ``instances``, as Glyphs writes them
:data:`CUSTOM_PARAMETERS` (font,        the custom parameters Fontra has no
source)                                 field for (*glyphOrder*, *Axis
                                        Mappings*, *Variable Font Origin*,
                                        *Axis Location* aside: the export
                                        makes them)
:data:`PROPERTIES`                      the properties Fontra has no field for
======================================  ======================================

Which custom parameter goes to which UFO name is glyphsLib's own table (its
parameter handlers), run on one parameter at a time; a parameter is taken
into Fontra's fields only when glyphsLib writes it back the same, else it
stays, as it is, in :data:`CUSTOM_PARAMETERS`. The three keys hold the
entries as fontra-glyphs reads the file (``{"name", "value"}``,
``{"key", "value"}`` or ``{"key", "values"}``, an instance's dict).

A ``.fontra`` imported before these keys existed (Hive's first Glyphs
release) has none of them: an absent key means "as the template has it"
(:func:`view_of_package`), so its export does not change.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import copy
import io
import logging
import types
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# The Glyphs 3 version a file born in Hive says it was saved with: the one
# Glyphs 3 opens without a version alert (checked by hand, Glyphs › About;
# changed by hand when a newer one is checked).
APP_VERSION = "3532"
FORMAT_VERSION = 3

# The font's customData (and a source's, for CUSTOM_PARAMETERS).
INSTANCES = "com.fontrahive.glyphs.instances"
CUSTOM_PARAMETERS = "com.fontrahive.glyphs.customParameters"
PROPERTIES = "com.fontrahive.glyphs.properties"
KEYS = (INSTANCES, CUSTOM_PARAMETERS, PROPERTIES)

# The parts of the settings, as the export report names them.
PARTS = ("fontInfo", "axes", "masters", "instances", "customParameters", "properties")
PART_LABELS = {
    "fontInfo": "font info",
    "axes": "axes",
    "masters": "masters",
    "instances": "instances",
    "customParameters": "custom parameters",
    "properties": "properties",
}

# Fontra's font info, family level and source level
# (fontra-core/src/font-info-data.js: openTypeSettingsFontFamilyLevel and
# openTypeSettingsFontSourcesLevel; a test checks they are the same).
FAMILY_KEYS = (
    "openTypeNameUniqueID",
    "openTypeHeadCreated",
    "openTypeNameVersion",
    "openTypeNamePreferredFamilyName",
    "openTypeNameWWSFamilyName",
    "openTypeOS2CodePageRanges",
    "openTypeOS2UnicodeRanges",
    "postscriptWindowsCharacterSet",
    "openTypeOS2Type",
    "openTypeOS2Selection",
    "openTypeOS2WeightClass",
    "openTypeOS2WidthClass",
    "openTypeOS2FamilyClass",
    "openTypeOS2Panose",
)
SOURCE_KEYS = (
    "openTypeHheaAscender",
    "openTypeHheaDescender",
    "openTypeHheaLineGap",
    "openTypeOS2TypoAscender",
    "openTypeOS2TypoDescender",
    "openTypeOS2TypoLineGap",
    "openTypeOS2WinAscent",
    "openTypeOS2WinDescent",
    "postscriptUnderlinePosition",
    "postscriptUnderlineThickness",
    "openTypeOS2StrikeoutPosition",
    "openTypeOS2StrikeoutSize",
    "openTypeOS2SubscriptXSize",
    "openTypeOS2SubscriptYSize",
    "openTypeOS2SubscriptXOffset",
    "openTypeOS2SubscriptYOffset",
    "openTypeOS2SuperscriptXSize",
    "openTypeOS2SuperscriptYSize",
    "openTypeOS2SuperscriptXOffset",
    "openTypeOS2SuperscriptYOffset",
    "openTypeVheaCaretOffset",
    "openTypeVheaCaretSlopeRise",
    "openTypeVheaCaretSlopeRun",
    "openTypeVheaVertTypoLineGap",
    "openTypeNameCompatibleFullName",
    "openTypeNamePreferredSubfamilyName",
    "openTypeNameWWSSubfamilyName",
    "openTypeHheaCaretSlopeRise",
    "openTypeHheaCaretSlopeRun",
    "openTypeHheaCaretOffset",
    "postscriptBlueFuzz",
    "postscriptBlueScale",
    "postscriptBlueShift",
    "postscriptBlueValues",
    "postscriptFamilyBlues",
    "postscriptFamilyOtherBlues",
    "postscriptForceBold",
    "postscriptIsFixedPitch",
    "postscriptOtherBlues",
    "postscriptSlantAngle",
    "postscriptStemSnapH",
    "postscriptStemSnapV",
)

# FontInfo's fields and the Glyphs 3 properties: those fontra-glyphs reads
# (its infoNamesMapping), then the three the import pass adds.
INFO_PROPERTIES = (
    ("copyright", "copyrights"),
    ("designer", "designers"),
    ("designerURL", "designerURL"),
    ("licenseDescription", "licenses"),
    ("manufacturer", "manufacturers"),
    ("manufacturerURL", "manufacturerURL"),
    ("trademark", "trademarks"),
    ("vendorID", "vendorID"),
    ("licenseInfoURL", "licenseURL"),
    ("description", "descriptions"),
    ("sampleText", "sampleTexts"),
)
HIVE_INFO = ("licenseInfoURL", "description", "sampleText")
# The Glyphs 3 properties that are localized (``values``, one per language).
LOCALIZED = frozenset(
    {
        "familyNames",
        "copyrights",
        "designers",
        "manufacturers",
        "licenses",
        "trademarks",
        "descriptions",
        "sampleTexts",
        "compatibleFullNames",
        "styleNames",
        "styleMapFamilyNames",
        "styleMapStyleNames",
        "preferredFamilyNames",
        "preferredSubfamilyNames",
        "variableStyleNames",
        "postscriptFullNames",
    }
)
# The language a localized property's single value is read from (glyphsLib's
# GSFontInfoValue.value): the first of these the property has, else its first.
MAIN_LANGUAGES = ("dflt", "default", "ENG")
# Custom parameters the export makes itself: not settings.
FONT_MADE = ("glyphOrder", "Axis Mappings", "Variable Font Origin")
MASTER_MADE = ("Axis Location",)

# Glyphs 3's metric types, for Fontra's line metrics.
METRICS = (
    ("ascender", "ascender"),
    ("capHeight", "cap height"),
    ("xHeight", "x-height"),
    ("baseline", "baseline"),
    ("descender", "descender"),
)
ITALIC_ANGLE = "italic angle"


class SettingsError(Exception):
    """What the settings cannot be written into (said for people)."""


# --- pure helpers ---------------------------------------------------------------------


def number(value):
    """A number of the file (int, float or a string of one) as a number,
    an int when it is one; anything else unchanged."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def canonical(value):
    """For comparing: numbers as numbers (strings of numbers too, booleans
    as 0 and 1), tuples as lists, dicts without their None values."""
    if isinstance(value, dict):
        return {k: canonical(v) for k, v in value.items() if v is not None}
    if isinstance(value, (list, tuple)):
        return [canonical(v) for v in value]
    return number(value)


def same(a, b) -> bool:
    return canonical(a) == canonical(b)


def plain(value):
    """A value of glyphsLib or of the file, as JSON can keep it (tuples as
    lists, booleans as 0 and 1). Raises TypeError for what JSON cannot say
    (bytes)."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, (bytes, bytearray)):
        raise TypeError("binary data")
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def interpolate(mapping, value, *, user_to_source: bool = True):
    """Piecewise linear mapping of an axis (``[[user, source], ...]``)."""
    points = sorted((a, b) if user_to_source else (b, a) for a, b in mapping)
    if not points:
        return value
    if value <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= value <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (value - x0) / (x1 - x0)
    return points[-1][1]


def merge_entries(current: list, desired: list, ident: str) -> list:
    """``desired`` in the order of ``current``: an entry of ``current`` that
    has its like in ``desired`` (same ``ident``, first come first served)
    takes its place, kept as it is when the same; an entry of ``current``
    without one leaves; the others of ``desired`` go at the end, in their
    order."""
    pool = list(desired)
    out = []
    for entry in current or []:
        key = entry.get(ident) if isinstance(entry, dict) else None
        index = next(
            (i for i, d in enumerate(pool) if isinstance(d, dict) and d.get(ident) == key),
            None,
        )
        if index is None:
            continue
        wanted = pool.pop(index)
        out.append(entry if same(entry, wanted) else wanted)
    return out + pool


def main_value(entry: dict):
    """The single value of a property of the file, as glyphsLib reads it."""
    values = entry.get("values")
    if not isinstance(values, list) or not values:
        return entry.get("value")
    byLanguage = {v.get("language"): v.get("value") for v in values if isinstance(v, dict)}
    for language in MAIN_LANGUAGES:
        if language in byLanguage:
            return byLanguage[language]
    return next(iter(byLanguage.values()), None)


def main_language(entry: dict) -> str:
    values = entry.get("values") or []
    languages = [v.get("language") for v in values if isinstance(v, dict)]
    for language in MAIN_LANGUAGES:
        if language in languages:
            return language
    return languages[0] if languages else "dflt"


def property_entry(key: str, value, like: dict | None = None) -> dict:
    """A property of the file with ``value``: localized ones as ``values``
    (the other languages of ``like`` kept, its main language set)."""
    if key not in LOCALIZED:
        return {"key": key, "value": value}
    if like and isinstance(like.get("values"), list) and like["values"]:
        language = main_language(like)
        values = [dict(v) for v in like["values"] if isinstance(v, dict)]
        for v in values:
            if v.get("language") == language:
                v["value"] = value
        return {"key": key, "values": values}
    return {"key": key, "values": [{"language": "dflt", "value": value}]}


# --- glyphsLib's table, run on one parameter ----------------------------------------


class _UFO:
    """What glyphsLib's parameter handlers see of a UFO: an info with only
    Fontra's keys (anything else goes to the lib, so it is not Fontra's)."""

    def __init__(self, keys, values=None):
        self.info = types.SimpleNamespace(**{k: None for k in keys})
        for key, value in (values or {}).items():
            setattr(self.info, key, copy.deepcopy(value))
        self.lib = {}
        # Replace Prefix and Replace Feature read the UFO's features.
        self.features = types.SimpleNamespace(text="")

    def found(self) -> dict:
        return {k: v for k, v in vars(self.info).items() if v is not None}


def _owner(level: str):
    import glyphsLib.classes as gc

    return gc.GSFont() if level == "font" else gc.GSFontMaster()


def _keys(level: str):
    return FAMILY_KEYS if level == "font" else SOURCE_KEYS


def _property_table() -> dict:
    """``{Glyphs 3 property: UFO name}``, glyphsLib's table."""
    from glyphsLib.builder import custom_params

    return {
        prop: ufo
        for _glyphs, ufo, prop in custom_params.GLYPHS_UFO_CUSTOM_PARAMS_GLYPHS3_PROPERTIES
    }


_MISSING = object()
_BASELINES: dict = {}


def _to_ufo(owner, ufo) -> None:
    """glyphsLib's to_ufo_custom_params, each handler on its own: a handler
    that wants what this small UFO has not (or a builder) is left out, not
    the parameter's own."""
    from glyphsLib.builder import custom_params

    glyphsProxy = custom_params.GlyphsObjectProxy(owner, glyphs_module=None, ignore_disabled=True)
    ufoProxy = custom_params.UFOProxy(ufo)
    glyphsProxy.mark_handled(custom_params.UFO_FILENAME_CUSTOM_PARAM)
    for handler in custom_params.KNOWN_PARAM_HANDLERS:
        try:
            handler.to_ufo(None, glyphsProxy, ufoProxy)
        except Exception:
            logger.debug("glyphsLib handler %r left out", handler, exc_info=True)
    for parameter in glyphsProxy.unhandled_custom_parameters():
        name = custom_params._normalize_custom_param_name(parameter.name)
        ufo.lib[custom_params.CUSTOM_PARAM_PREFIX + glyphsProxy.sub_key + name] = parameter.value


def _baseline(level: str):
    """What glyphsLib's handlers write for an owner without any parameter
    (its attributes: disablesAutomaticAlignment, customValue…), to be told
    apart from what a parameter gives."""
    if level not in _BASELINES:
        ufo = _UFO(_keys(level))
        _to_ufo(_owner(level), ufo)
        _BASELINES[level] = (copy.deepcopy(ufo.lib), copy.deepcopy(vars(ufo.info)))
    return _BASELINES[level]


def to_fontra(parameter: dict, level: str) -> dict | None:
    """The Fontra keys (UFO names, of :data:`FAMILY_KEYS` for ``level``
    "font", :data:`SOURCE_KEYS` for "master") one custom parameter of the
    file gives, by glyphsLib; None when it gives anything else, nothing, or
    does not come back the same (:func:`to_glyphs`)."""
    import glyphsLib.classes as gc

    if not isinstance(parameter, dict) or parameter.get("disabled"):
        return None
    name, value = parameter.get("name"), parameter.get("value")
    if not isinstance(name, str):
        return None
    owner = _owner(level)
    owner.customParameters = [gc.GSCustomParameter(name=name, value=copy.deepcopy(value))]
    ufo = _UFO(_keys(level))
    _to_ufo(owner, ufo)
    baseLib, baseInfo = _baseline(level)
    lib = {k: v for k, v in ufo.lib.items() if baseLib.get(k, _MISSING) != v}
    found = {
        k: v
        for k, v in vars(ufo.info).items()
        if v is not None and baseInfo.get(k, _MISSING) != v
    }
    if lib or not found or set(found) - set(_keys(level)):
        return None
    if set(found) & set(_property_table().values()):
        return None  # a Glyphs 3 property, written as one (to_properties)
    if not same(to_glyphs(found, level), [{"name": name, "value": value}]):
        return None
    return found


def to_glyphs(values: dict, level: str) -> list[dict]:
    """The custom parameters glyphsLib writes for these Fontra keys, as
    entries of the file (``{"name", "value"}``), in its handlers' order. An
    empty list of unsupported bits (which glyphsLib always adds) is left
    out; so are the keys written as Glyphs 3 properties."""
    import glyphsLib.classes as gc
    from glyphsLib.builder import custom_params

    properties = set(_property_table().values())
    values = {k: v for k, v in values.items() if k in _keys(level) and k not in properties}
    if not values:
        return []
    owner = _owner(level)
    glyphsProxy = custom_params.GlyphsObjectProxy(owner, glyphs_module=gc)
    ufoProxy = custom_params.UFOProxy(_UFO(_keys(level), values))
    for handler in custom_params.KNOWN_PARAM_HANDLERS:
        try:
            handler.to_glyphs(glyphsProxy, ufoProxy)
        except Exception:  # a handler that wants what this UFO has not
            continue
    out = []
    for parameter in owner.customParameters:
        if parameter.name.endswith("UnsupportedBits") and not parameter.value:
            continue
        out.append({"name": parameter.name, "value": plain(parameter.value)})
    return out


def _add_found(target: dict, found: dict) -> None:
    """Fontra keys from several parameters: two lists for one key (Use Typo
    Metrics and Has WWS Names, code pages and their unsupported bits) are
    one list."""
    for key, value in found.items():
        if key in target and isinstance(target[key], list) and isinstance(value, list):
            target[key] = sorted(set(target[key]) | set(value))
        else:
            target[key] = plain(value)


# --- reading the file -------------------------------------------------------------


@dataclass
class GlyphsSettings:
    """What the import pass puts into the ``.fontra`` beyond what
    fontra-glyphs reads: FontInfo's three fields (:data:`HIVE_INFO`), the
    font's and each source's Fontra keys, the three keys."""

    info: dict = field(default_factory=dict)
    fontCustomData: dict = field(default_factory=dict)
    sourceCustomData: dict = field(default_factory=dict)  # master id -> dict
    keys: dict = field(default_factory=dict)  # INSTANCES… -> list
    problems: list = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "info": sorted(self.info),
            "fontCustomData": sorted(self.fontCustomData),
            "sources": {k: sorted(v) for k, v in self.sourceCustomData.items()},
            "instances": len(self.keys.get(INSTANCES) or []),
            "customParameters": [p.get("name") for p in self.keys.get(CUSTOM_PARAMETERS) or []],
            "properties": [p.get("key") for p in self.keys.get(PROPERTIES) or []],
            "problems": self.problems,
        }


def _kept(entry, where: str, problems: list):
    try:
        return plain(entry)
    except TypeError:
        name = entry.get("name") or entry.get("key") if isinstance(entry, dict) else "?"
        problems.append(f"{where} {name}: binary data, not kept")
        return None


INSTANCE_INTERPOLATIONS = "instanceInterpolations"


def without_interpolations(instances):
    """The instances without GlyphsApp's ``instanceInterpolations``, but in
    an instance with ``manualInterpolation`` (audit G3R-4): GlyphsApp
    recomputes them from the instance's axesValues at each save (and the
    panel takes them out when the axesValues change), so they are not a
    setting. The export puts the file's back for an instance that did not
    change (:func:`write_font_level`)."""
    if not isinstance(instances, list):
        return instances
    out = []
    for instance in instances:
        if (
            isinstance(instance, dict)
            and INSTANCE_INTERPOLATIONS in instance
            and not number(instance.get("manualInterpolation") or 0)
        ):
            instance = {k: v for k, v in instance.items() if k != INSTANCE_INTERPOLATIONS}
        out.append(instance)
    return out


def read_glyphs(rawFont: dict) -> GlyphsSettings:
    """The settings of a Glyphs file (its font level, as fontra-glyphs loads
    it) that fontra-glyphs does not read, in Fontra's terms."""
    found = GlyphsSettings()
    problems = found.problems
    propertyTable = _property_table()
    infoOf = {glyphs: fontra for fontra, glyphs in INFO_PROPERTIES}

    # Properties: FontInfo's fields, Fontra keys, the rest kept.
    kept = []
    for entry in rawFont.get("properties") or []:
        if not isinstance(entry, dict):
            continue
        key = entry.get("key")
        value = main_value(entry)
        several = isinstance(entry.get("values"), list) and len(entry["values"]) > 1
        if key in infoOf and value is not None:
            if infoOf[key] in HIVE_INFO:
                found.info[infoOf[key]] = value
            if several:
                kept.append(entry)
        elif propertyTable.get(key) in FAMILY_KEYS and value is not None:
            found.fontCustomData[propertyTable[key]] = plain(value)
            if several:
                kept.append(entry)
        else:
            kept.append(entry)
    found.keys[PROPERTIES] = [e for e in (_kept(x, "property", problems) for x in kept) if e]

    # The font's custom parameters.
    other = []
    for parameter in rawFont.get("customParameters") or []:
        if not isinstance(parameter, dict) or parameter.get("name") in FONT_MADE:
            continue
        values = to_fontra(parameter, "font")
        if values is None:
            other.append(parameter)
        else:
            _add_found(found.fontCustomData, values)
    found.keys[CUSTOM_PARAMETERS] = [
        e for e in (_kept(x, "custom parameter", problems) for x in other) if e
    ]

    # Each master's.
    for master in rawFont.get("fontMaster") or []:
        masterId = master.get("id")
        data: dict = {}
        rest = []
        for parameter in master.get("customParameters") or []:
            if not isinstance(parameter, dict) or parameter.get("name") in MASTER_MADE:
                continue
            values = to_fontra(parameter, "master")
            if values is None:
                rest.append(parameter)
            else:
                _add_found(data, values)
        if rest:
            data[CUSTOM_PARAMETERS] = [
                e for e in (_kept(x, f"master {masterId}:", problems) for x in rest) if e
            ]
        if data:
            found.sourceCustomData[masterId] = data

    found.keys[INSTANCES] = without_interpolations(
        [e for e in (_kept(x, "instance", problems) for x in rawFont.get("instances") or []) if e]
    )
    return found


# --- views: the settings as one comparable dict -----------------------------------------


def view_of(unitsPerEm, fontInfo, axes, sources, customData) -> dict:
    """The settings of a font (Fontra's objects), part by part, as plain
    data: what the export compares and writes."""
    from fontra.core.classes import DiscreteFontAxis, unstructure

    info = dict(unstructure(fontInfo) or {})
    infoCustom = {k: v for k, v in (info.pop("customData", None) or {}).items() if k in FAMILY_KEYS}
    axisList = []
    discrete = []
    for axis in axes.axes:
        data = unstructure(axis)
        if isinstance(axis, DiscreteFontAxis):
            discrete.append(data)
            continue
        axisList.append(
            {
                k: data[k]
                for k in ("name", "tag", "minValue", "defaultValue", "maxValue", "mapping", "hidden")
                if k in data
            }
        )
    masters = []
    for sourceId, source in sources.items():
        if source.isSparse:
            continue
        data = dict(unstructure(source))
        data.pop("isSparse", None)
        data.pop("lineMetricsVerticalLayout", None)
        custom = data.pop("customData", None) or {}
        data["customData"] = {
            k: v for k, v in custom.items() if k in SOURCE_KEYS or k == CUSTOM_PARAMETERS
        }
        masters.append([sourceId, data])
    # The values as they are (compared by same(), canonical): written back.
    return copy.deepcopy(
        {
            "fontInfo": {"unitsPerEm": unitsPerEm, "info": info, "customData": infoCustom},
            "axes": axisList,
            "discreteAxes": discrete,
            "masters": masters,
            "instances": without_interpolations(customData.get(INSTANCES)),
            "customParameters": customData.get(CUSTOM_PARAMETERS),
            "properties": customData.get(PROPERTIES),
        }
    )


async def view_of_backend(backend) -> dict:
    return view_of(
        await backend.getUnitsPerEm(),
        await backend.getFontInfo(),
        await backend.getAxes(),
        await backend.getSources(),
        await backend.getCustomData(),
    )


def has_settings(customData: dict) -> bool:
    """The package was imported with these keys (else: before them)."""
    return INSTANCES in (customData or {})


def view_of_package(packageView: dict, templateView: dict, imported: bool) -> dict:
    """The package's view as the export compares it with its template: for
    a package imported before the keys existed (not ``imported``), what the
    template has and the package does not say is the template's."""
    if imported:
        return packageView
    view = copy.deepcopy(packageView)
    tInfo, pInfo = templateView["fontInfo"], view["fontInfo"]
    for key in HIVE_INFO:
        if key not in pInfo["info"] and key in tInfo["info"]:
            pInfo["info"][key] = tInfo["info"][key]
    pInfo["customData"] = {**tInfo["customData"], **pInfo["customData"]}
    templateMasters = dict((k, v) for k, v in templateView["masters"])
    for sourceId, data in view["masters"]:
        if sourceId in templateMasters:
            data["customData"] = {**templateMasters[sourceId]["customData"], **data["customData"]}
    for part in ("instances", "customParameters", "properties"):
        if view[part] is None:
            view[part] = templateView[part]
    return view


async def view_of_template(target) -> tuple[dict, GlyphsSettings]:
    """What the import makes of a Glyphs file open in fontra-glyphs
    (``target``), as a view."""
    from dataclasses import replace

    settings = read_glyphs(target.rawFontData)
    info = await target.getFontInfo()
    info = replace(info, **settings.info, customData=dict(settings.fontCustomData))
    sources = {
        sourceId: replace(source, customData=dict(settings.sourceCustomData.get(sourceId, {})))
        for sourceId, source in (await target.getSources()).items()
    }
    view = view_of(
        await target.getUnitsPerEm(), info, await target.getAxes(), sources, settings.keys
    )
    return view, settings


def changed_parts(packageView: dict, templateView: dict) -> list[str]:
    """The parts of the settings that differ, in :data:`PARTS`' order."""
    return [p for p in PARTS if not same(packageView.get(p), templateView.get(p))]


# --- writing: the masters and the axes (glyphsLib's objects) ------------------------------


def raw_of(gsObject, formatVersion: int = FORMAT_VERSION):
    """A glyphsLib object as the file says it (fontra-glyphs' way)."""
    import glyphsLib.writer
    import openstep_plist

    out = io.StringIO()
    writer = glyphsLib.writer.Writer(out)
    writer.format_version = formatVersion
    writer.write(gsObject)
    return openstep_plist.loads(out.getvalue(), use_numbers=True)


def _without_glyphs(gsFont):
    glyphs = list(gsFont.glyphs.values()) if hasattr(gsFont.glyphs, "values") else list(gsFont.glyphs)
    gsFont.glyphs = []
    return glyphs


def _font_raw(gsFont, formatVersion):
    glyphs = _without_glyphs(gsFont)
    try:
        return raw_of(gsFont, formatVersion)
    finally:
        gsFont.glyphs = glyphs


def default_location(axes: list) -> list:
    """The default, axis by axis, in source (design) coordinates."""
    return [
        number(interpolate(a.get("mapping") or [], a["defaultValue"]))
        if a.get("mapping")
        else number(a["defaultValue"])
        for a in axes
    ]


def master_location(source: dict, axes: list) -> list:
    defaults = default_location(axes)
    location = source.get("location") or {}
    return [number(location.get(a["name"], d)) for a, d in zip(axes, defaults)]


def hive_order(masters: list, axes: list) -> list:
    """The masters (``[[id, source], …]``) in Hive's order: the order of
    Fontra's Sources panel (``getSortedSourceIdentifiers``: by place, axis by
    axis, in design coordinates), which is the order of the font's sources
    Hive shows. Fontra writes a package's sources in the order of their ids
    (``_unstructureDictSorted``): that order says nothing of Hive's (a master
    added in Hive with an id that sorts first came first in the file)."""
    indexed = list(enumerate(masters))
    indexed.sort(key=lambda item: ([float(v) for v in master_location(item[1][1], axes)], item[0]))
    return [m for _, m in indexed]


def order_like_template(masters: list, templateMasters: list, axes: list) -> list:
    """The package's masters in the order of the file's (``templateMasters``,
    those the file has, in its order: a file imported keeps the order
    GlyphsApp had), a master added in Hive at its place in Hive's order
    (:func:`hive_order`): after the master that comes before it there,
    first when none does."""
    byId = dict((k, v) for k, v in masters)
    inFile = [k for k, _ in templateMasters if k in byId]
    if not inFile:
        return hive_order(masters, axes)
    hive = [k for k, _ in hive_order(masters, axes)]
    order = list(inFile)
    for k in hive:
        if k in order:
            continue
        before = [h for h in hive[: hive.index(k)] if h in order]
        order.insert(order.index(before[-1]) + 1 if before else 0, k)
    return [[k, byId[k]] for k in order]


def _metric_index(gsFont, metricType: str) -> int:
    import glyphsLib.classes as gc

    types_ = [m.type for m in gsFont.metrics]
    if metricType not in types_:
        gsFont.metrics.append(gc.GSMetric(type=metricType))
        types_.append(metricType)
    return types_.index(metricType)


def _set_metric(master, gsFont, metricType: str, position, overshoot) -> None:
    import glyphsLib.classes as gc

    index = _metric_index(gsFont, metricType)
    while len(master.metrics) <= index:
        master.metrics.append(gc.GSMetricValue(position=0))
    master.metrics[index] = gc.GSMetricValue(position=number(position), overshoot=number(overshoot))


def apply_axes_and_masters(gsFont, view: dict, *, axes: bool, masters: bool) -> None:
    """Fontra's axes and masters (``view``), into glyphsLib's font: an axis
    or a master that exists (by name, by id) is changed, not replaced."""
    import glyphsLib.classes as gc
    from fontra.core.classes import Guideline, structure
    from fontra_glyphs.backend import fontraGuidelineToGSGuide

    axisList = view["axes"]
    if axes:
        byName = {a.name: a for a in gsFont.axes}
        newAxes = []
        for a in axisList:
            gsAxis = byName.get(a["name"]) or gc.GSAxis(name=a["name"], tag=a.get("tag", ""))
            gsAxis.name = a["name"]
            gsAxis.axisTag = a.get("tag", "")
            gsAxis.hidden = bool(a.get("hidden"))
            newAxes.append(gsAxis)
        gsFont.axes = newAxes
    if not masters and not axes:
        return
    byId = {m.id: m for m in gsFont.masters}
    newMasters = []
    for sourceId, source in view["masters"]:
        master = byId.get(sourceId)
        if master is None:
            master = gc.GSFontMaster()
            master.id = sourceId
        master.font = gsFont
        master.name = source.get("name") or sourceId
        master.axes = master_location(source, axisList)
        if masters:
            lineMetrics = source.get("lineMetricsHorizontalLayout") or {}
            for fontraName, metricType in METRICS:
                metric = lineMetrics.get(fontraName)
                if metric is None:
                    continue
                value = 0 if fontraName == "baseline" else metric.get("value", 0)
                _set_metric(master, gsFont, metricType, value, metric.get("zone", 0))
            angle = number(source.get("italicAngle", 0))
            if angle or ITALIC_ANGLE in [m.type for m in gsFont.metrics]:
                _set_metric(master, gsFont, ITALIC_ANGLE, angle, 0)
            master.guides = [
                fontraGuidelineToGSGuide(structure(g, Guideline))
                for g in source.get("guidelines") or []
            ]
        newMasters.append(master)
    gsFont.masters = newMasters


def _keep_same(original, base, new):
    """``new``, unless the serialization did not change (``base`` is the
    same as ``new``): then ``original``, as the file had it."""
    return original if same(base, new) else new


def _merge_master(original: dict | None, base: dict | None, new: dict) -> dict:
    """A master of the file: each key that the change did not touch, as the
    file had it; the others as glyphsLib writes them; keys in alphabetical
    order, as Glyphs writes them."""
    if original is None or base is None:
        return dict(new)
    out = {}
    for key in sorted(set(original) | set(new)):
        if key == "customParameters":
            if key in original:
                out[key] = original[key]
            continue
        if same(base.get(key), new.get(key)):
            if key in original:
                out[key] = original[key]
        elif key in new:
            out[key] = _keep_same_items(original.get(key), base.get(key), new[key])
    return out


def _keep_same_items(original, base, new):
    """A list of the file (``metricValues``…): each item the change did not
    touch, as the file had it (glyphsLib writes ``over = 0`` where Glyphs
    writes nothing)."""
    if not (
        isinstance(original, list)
        and isinstance(base, list)
        and isinstance(new, list)
        and len(original) == len(base)
    ):
        return new
    return [
        original[i] if i < len(base) and same(base[i], item) else item
        for i, item in enumerate(new)
    ]


def axis_mappings(axes: list) -> dict | None:
    """*Axis Mappings*: every axis, as soon as one has a mapping (glyphsLib
    and fontc leave out an axis that is not in it); None without mapping."""
    if not any(a.get("mapping") for a in axes):
        return None
    mappings = {}
    for a in axes:
        points = a.get("mapping") or [
            [v, v] for v in sorted({a["minValue"], a["defaultValue"], a["maxValue"]})
        ]
        mappings[a.get("tag", a["name"])] = {
            str(number(user)): number(source) for user, source in points
        }
    return mappings


def axis_location(location: list, axes: list) -> list:
    """*Axis Location* of a master: its user location, axis by axis."""
    return [
        {
            "Axis": a["name"],
            "Location": number(
                interpolate(a["mapping"], v, user_to_source=False) if a.get("mapping") else v
            ),
        }
        for a, v in zip(axes, location)
    ]


def default_master(view: dict) -> str | None:
    defaults = default_location(view["axes"])
    for sourceId, source in view["masters"]:
        if same(master_location(source, view["axes"]), defaults):
            return sourceId
    return None


def exported_files(fontData: dict, stem: str) -> list[dict]:
    """The Glyphs files the export of a font without template writes
    (``fontData``: its ``font-data.json``, axes and sources in the order the
    package keeps them), as the GlyphsApp panel names them: ``[{file,
    masters, default}]``, one per combination of the values of the discrete
    axes (one file without them; :func:`fontra_hive.export.instantiated`),
    ``masters`` the names of its masters in the file's order (the sources
    that are not sparse, in Hive's order, :func:`hive_order`),
    ``default`` the name of the default
    master (None: none at the default). Pure: no Fontra needed.
    :class:`fontra_hive.export.TooManyCombinations` beyond
    :data:`fontra_hive.export.MAX_COMBINATIONS` files, before any is
    named (audit G2-1); each value of an axis counts once."""
    from .export import check_combinations, combination_stem, discrete_values, single_value_axes

    allAxes = [a for a in (fontData.get("axes") or {}).get("axes") or [] if isinstance(a, dict)]
    continuous = [a for a in allAxes if "values" not in a]
    discrete = [a for a in allAxes if "values" in a]

    def to_source(axis, value):
        return number(interpolate(axis.get("mapping") or [], value)) if axis.get("mapping") else number(value)

    valueLists = [discrete_values(axis.get("defaultValue"), axis.get("values")) for axis in discrete]
    check_combinations(valueLists)
    # The axes of one value name no file (audit G2-V3), and are pinned once,
    # not copied in each step of the combinations.
    single = single_value_axes((axis.get("name"), values) for axis, values in zip(discrete, valueLists))
    combinations = [{}]
    for axis, values in zip(discrete, valueLists):
        if len(values) == 1:
            continue
        combinations = [{**c, axis["name"]: v} for c in combinations for v in values]
    pinnedOnce = {
        axis["name"]: values[0] for axis, values in zip(discrete, valueLists) if len(values) == 1
    }
    sources = [
        (sourceId, source)
        for sourceId, source in (fontData.get("sources") or {}).items()
        if isinstance(source, dict) and not source.get("isSparse")
    ]
    # The skeleton writes the masters in Hive's order (build_skeleton).
    sources = hive_order([[k, v] for k, v in sources], continuous)
    defaults = default_location(continuous)
    files = []
    discreteDefaults = {a["name"]: to_source(a, a.get("defaultValue")) for a in discrete}
    pinnedSingle = {a["name"]: to_source(a, pinnedOnce[a["name"]]) for a in discrete if a["name"] in pinnedOnce}
    for combination in combinations:
        pinned = {
            **pinnedSingle,
            **{a["name"]: to_source(a, combination[a["name"]]) for a in discrete if a["name"] in combination},
        }
        masters = [
            source
            for _, source in sources
            if all(
                same((source.get("location") or {}).get(name, discreteDefaults[name]), value)
                for name, value in pinned.items()
            )
        ]
        default = next(
            (m.get("name") for m in masters if same(master_location(m, continuous), defaults)),
            None,
        )
        name = combination_stem(stem, combination, single) if discrete else stem
        files.append(
            {"file": f"{name}.glyphs", "masters": [m.get("name") for m in masters], "default": default}
        )
    return files


def font_parameters(rawFont: dict, view: dict, *, axes: bool, masters: bool) -> list:
    """The font's custom parameters the export makes (*Axis Mappings*,
    *Variable Font Origin*), as ``view`` says, those of the file kept when
    the same; *glyphOrder* as it is."""
    current = {p.get("name"): p for p in rawFont.get("customParameters") or [] if isinstance(p, dict)}
    made = []
    if "glyphOrder" in current:
        made.append(current["glyphOrder"])
    mappings = axis_mappings(view["axes"]) if axes else None
    if axes:
        if mappings is not None:
            made.append({"name": "Axis Mappings", "value": mappings})
    elif "Axis Mappings" in current:
        made.append(current["Axis Mappings"])
    if masters:
        origin = default_master(view)
        if origin is not None and view["masters"] and view["masters"][0][0] != origin:
            made.append({"name": "Variable Font Origin", "value": origin})
    elif "Variable Font Origin" in current:
        made.append(current["Variable Font Origin"])
    return made


def master_parameters(
    original: dict | None, source: dict, location: list, view: dict, uses_location: bool
) -> list:
    """A master's custom parameters: *Axis Location* (when the font's axes
    have mappings or its masters say it), its Fontra keys as glyphsLib
    writes them, the others it keeps."""
    custom = source.get("customData") or {}
    desired = []
    if uses_location:
        desired.append({"name": "Axis Location", "value": axis_location(location, view["axes"])})
    desired += to_glyphs({k: v for k, v in custom.items() if k in SOURCE_KEYS}, "master")
    # What the export makes (Axis Location) never comes from the kept ones
    # too (audit G3-7): two would be written. made_by_the_export says it.
    desired += [
        copy.deepcopy(p)
        for p in custom.get(CUSTOM_PARAMETERS) or []
        if not (isinstance(p, dict) and p.get("name") in MASTER_MADE)
    ]
    return merge_entries((original or {}).get("customParameters") or [], desired, "name")


def made_by_the_export(fontCustomData: dict, sources: dict) -> list[str]:
    """The kept custom parameters the export writes itself (font:
    :data:`FONT_MADE`, master: :data:`MASTER_MADE`), left out, in words: the
    panel refuses them, the server does not (audit G3-7)."""
    said = []
    for p in (fontCustomData or {}).get(CUSTOM_PARAMETERS) or []:
        if isinstance(p, dict) and p.get("name") in FONT_MADE:
            said.append(f"font: the parameter {p['name']} is made by the export: the one kept is left out")
    for sourceId, source in (sources or {}).items():
        custom = (source.get("customData") if isinstance(source, dict) else getattr(source, "customData", None)) or {}
        name = (source.get("name") if isinstance(source, dict) else getattr(source, "name", "")) or sourceId
        for p in custom.get(CUSTOM_PARAMETERS) or []:
            if isinstance(p, dict) and p.get("name") in MASTER_MADE:
                said.append(f"master {name}: the parameter {p['name']} is made by the export: the one kept is left out")
    return said


def write_masters(rawFont, rawGlyphs, gsFont, view, templateView, *, axes, masters) -> dict:
    """The masters (and the axes) of ``view`` into the file's raw data and
    its glyphs: masters added, changed, removed with their layers and their
    kerning. Returns ``{"added", "removed", "changed"}`` (master names)."""
    formatVersion = number(rawFont.get(".formatVersion", 2))
    if formatVersion != 3:
        raise SettingsError("Masters and axes are only written into a Glyphs 3 file.")
    base = _font_raw(gsFont, formatVersion)
    apply_axes_and_masters(gsFont, view, axes=axes, masters=masters)
    new = _font_raw(gsFont, formatVersion)

    if axes:
        rawFont["axes"] = _keep_same(rawFont.get("axes"), base.get("axes"), new.get("axes"))
    if "metrics" in new or "metrics" in rawFont:
        rawFont["metrics"] = _keep_same(rawFont.get("metrics"), base.get("metrics"), new.get("metrics"))

    originals = {m.get("id"): m for m in rawFont.get("fontMaster") or []}
    bases = {m.get("id"): m for m in base.get("fontMaster") or []}
    news = {m.get("id"): m for m in new.get("fontMaster") or []}
    templateMasters = dict((k, v) for k, v in templateView["masters"])
    uses_location = axis_mappings(view["axes"]) is not None or any(
        any(p.get("name") == "Axis Location" for p in m.get("customParameters") or [])
        for m in originals.values()
    )
    result = {"added": [], "removed": [], "changed": []}
    out = []
    for sourceId, source in view["masters"]:
        original = originals.get(sourceId)
        merged = _merge_master(original, bases.get(sourceId), news[sourceId])
        location = master_location(source, view["axes"])
        parameters = master_parameters(original, source, location, view, uses_location)
        # An unchanged master keeps its Axis Location as the file has it.
        if original is not None and not axes and same(
            templateMasters.get(sourceId, {}).get("location"), source.get("location")
        ):
            kept = [p for p in original.get("customParameters") or [] if p.get("name") == "Axis Location"]
            parameters = merge_entries(
                original.get("customParameters") or [],
                kept + [p for p in parameters if p.get("name") != "Axis Location"],
                "name",
            )
        if parameters:
            merged["customParameters"] = parameters
        else:
            merged.pop("customParameters", None)
        merged = {k: merged[k] for k in sorted(merged)}
        if original is None:
            result["added"].append(source.get("name") or sourceId)
        elif not same(original, merged):
            result["changed"].append(source.get("name") or sourceId)
        out.append(merged if original is None or not same(original, merged) else original)
    keep = {sourceId for sourceId, _ in view["masters"]}
    removed = [m for m in originals if m not in keep]
    result["removed"] = [originals[m].get("name") or m for m in removed]
    rawFont["fontMaster"] = out

    parameters = font_parameters(rawFont, view, axes=axes, masters=True)
    rawFont["customParameters"] = merge_entries(
        rawFont.get("customParameters") or [],
        parameters
        + [
            p
            for p in rawFont.get("customParameters") or []
            if isinstance(p, dict) and p.get("name") not in FONT_MADE
        ],
        "name",
    )
    if not rawFont["customParameters"]:
        rawFont.pop("customParameters")

    if removed:
        for key in ("kerningLTR", "kerningRTL", "kerningVertical"):
            for masterId in removed:
                (rawFont.get(key) or {}).pop(masterId, None)
        for raw in rawGlyphs:
            layers = raw.get("layers")
            if not layers:
                continue
            kept = [
                L
                for L in layers
                if L.get("associatedMasterId", L.get("layerId")) not in removed
                and L.get("layerId") not in removed
            ]
            if len(kept) != len(layers):
                raw["layers"] = kept
    return result


# --- writing: the font level (the file's raw data) ----------------------------------------


def write_font_level(rawFont: dict, view: dict, parts) -> None:
    """Font info, the font's custom parameters, its properties and its
    instances, from ``view``, into the file's raw data: what did not change
    stays as the file has it."""
    parts = set(parts)
    info = view["fontInfo"]["info"]
    familyCustom = view["fontInfo"]["customData"]
    if "fontInfo" in parts:
        for key in ("familyName", "versionMajor", "versionMinor"):
            if info.get(key) is not None:
                _put(rawFont, key, info[key])
        _put(rawFont, "unitsPerEm", view["fontInfo"]["unitsPerEm"])

    if parts & {"fontInfo", "properties"}:
        current = [p for p in rawFont.get("properties") or [] if isinstance(p, dict)]
        kept = {p.get("key"): p for p in view.get("properties") or [] if isinstance(p, dict)}
        currentByKey = {p.get("key"): p for p in current}
        desired = []
        for fontraName, key in INFO_PROPERTIES:
            if info.get(fontraName) is not None:
                desired.append(
                    property_entry(key, info[fontraName], kept.pop(key, None) or currentByKey.get(key))
                )
        for key, ufoName in _property_table().items():
            if ufoName in FAMILY_KEYS and familyCustom.get(ufoName) is not None:
                desired.append(
                    property_entry(key, familyCustom[ufoName], kept.pop(key, None) or currentByKey.get(key))
                )
        desired += [copy.deepcopy(p) for p in kept.values()]
        properties = merge_entries(current, desired, "key")
        if properties:
            _put(rawFont, "properties", properties)
        else:
            rawFont.pop("properties", None)

    if parts & {"fontInfo", "customParameters"}:
        current = [p for p in rawFont.get("customParameters") or [] if isinstance(p, dict)]
        made = [p for p in current if p.get("name") in FONT_MADE]
        desired = (
            made
            + to_glyphs({k: v for k, v in familyCustom.items() if k in FAMILY_KEYS}, "font")
            + [
                copy.deepcopy(p)
                for p in view.get("customParameters") or []
                if not (isinstance(p, dict) and p.get("name") in FONT_MADE)
            ]
        )
        parameters = merge_entries(current, desired, "name")
        if parameters:
            _put(rawFont, "customParameters", parameters)
        else:
            rawFont.pop("customParameters", None)

    if "instances" in parts:
        instances = view.get("instances")
        if instances:
            _put(rawFont, "instances", with_file_interpolations(instances, rawFont.get("instances")))
        else:
            rawFont.pop("instances", None)


def with_file_interpolations(instances: list, current) -> list:
    """The instances to write: an instance whose ``axesValues`` are those of
    an instance of the file (the same name first, then the same rank, then
    the first one free) gets that instance's ``instanceInterpolations``
    back, as the re-check's track says (audit G3R-4): GlyphsApp computes
    them from the axesValues alone, so a renamed instance keeps them and the
    file stays as GlyphsApp would write it. An instance moved is written
    without (GlyphsApp computes them again); one with
    ``manualInterpolation`` keeps its own, and never lends them to another
    (G3R2-5, audit g3-reverif2). Rendered only while the file's masters are
    the template's: :func:`without_stale_interpolations` (G3R2-6)."""
    kept = []
    for rank, raw in enumerate(current if isinstance(current, list) else []):
        # Only weights GlyphsApp computed are candidates: an instance with
        # manualInterpolation has weights made by hand, for it (G3R2-5).
        if (
            isinstance(raw, dict)
            and INSTANCE_INTERPOLATIONS in raw
            and not number(raw.get("manualInterpolation") or 0)
        ):
            kept.append((rank, raw.get("name"), canonical(raw.get("axesValues")), raw[INSTANCE_INTERPOLATIONS]))
    out = []
    for rank, instance in enumerate(instances):
        instance = copy.deepcopy(instance)
        if (
            isinstance(instance, dict)
            and INSTANCE_INTERPOLATIONS not in instance
            and not number(instance.get("manualInterpolation") or 0)
        ):
            where = canonical(instance.get("axesValues"))
            same = [k for k in kept if k[2] == where]
            found = (
                next((k for k in same if k[1] == instance.get("name")), None)
                or next((k for k in same if k[0] == rank), None)
                or (same[0] if same else None)
            )
            if found is not None:
                kept.remove(found)
                instance = dict(instance)
                # Where GlyphsApp writes it: in the keys' order.
                _put(instance, INSTANCE_INTERPOLATIONS, copy.deepcopy(found[3]))
        out.append(instance)
    return out

# A master's place in a Glyphs 2 file (Glyphs 3: axesValues).
G2_MASTER_PLACE = ("weightValue", "widthValue", "customValue", "customValue1", "customValue2", "customValue3")


def masters_print(rawFont: dict) -> list:
    """The masters of a file as ``instanceInterpolations`` name them: their
    identifiers and places, sorted (their order does not change a weight)."""
    found = []
    for master in rawFont.get("fontMaster") or []:
        if not isinstance(master, dict):
            continue
        place = master.get("axesValues")
        if place is None:
            place = [master.get(key) for key in G2_MASTER_PLACE]
        found.append(repr((master.get("id"), canonical(place))))
    return sorted(found)


def without_stale_interpolations(rawFont: dict, templateMasters) -> int:
    """The ``instanceInterpolations`` of the template are rendered only while
    the masters of the file written are the template's, identifiers and
    places (G3R2-6, audit g3-reverif2; ``templateMasters``:
    :func:`masters_print` of the template, None for a font without one). A
    master added, taken out or moved in Hive: an instance without
    ``manualInterpolation`` is written without them, GlyphsApp computes
    them again; one with keeps its weights made by hand, but for a master
    the file no longer has. Returns how many instances changed."""
    if templateMasters is None or masters_print(rawFont) == list(templateMasters):
        return 0
    ids = {m.get("id") for m in rawFont.get("fontMaster") or [] if isinstance(m, dict)}
    changed = 0
    for instance in rawFont.get("instances") or []:
        if not isinstance(instance, dict) or INSTANCE_INTERPOLATIONS not in instance:
            continue
        weights = instance[INSTANCE_INTERPOLATIONS]
        if number(instance.get("manualInterpolation") or 0) and isinstance(weights, dict):
            kept = {k: v for k, v in weights.items() if k in ids}
            if kept == weights:
                continue
            if kept:
                instance[INSTANCE_INTERPOLATIONS] = kept
            else:
                del instance[INSTANCE_INTERPOLATIONS]
        elif number(instance.get("manualInterpolation") or 0):
            continue
        else:
            del instance[INSTANCE_INTERPOLATIONS]
        changed += 1
    return changed


def _put(data: dict, key: str, value) -> None:
    """Set ``key``; a new key goes where Glyphs writes it (alphabetical,
    the dotted keys first)."""
    if key in data:
        data[key] = value
        return
    items = list(data.items())
    index = next((i for i, (k, _) in enumerate(items) if k > key), len(items))
    items.insert(index, (key, value))
    data.clear()
    data.update(items)


# --- the export's plan ------------------------------------------------------------------


@dataclass
class Plan:
    """What the export writes of the settings, decided before the glyphs."""

    package: dict  # the package's view, as compared
    template: dict  # the template's
    parts: list  # changed_parts
    imported: bool  # the package has the keys

    @property
    def structural(self) -> bool:
        return bool({"axes", "masters"} & set(self.parts))


async def plan(source, target) -> Plan:
    """Compare the package (``source``, a Fontra backend) with what the
    import makes of the template open in fontra-glyphs (``target``)."""
    templateView, _ = await view_of_template(target)
    customData = await source.getCustomData()
    imported = has_settings(customData)
    packageView = view_of_package(await view_of_backend(source), templateView, imported)
    # The masters in the file's order, one added in Hive at its place in
    # Hive's (constat of Jérémie, 11 December 2026: a master added in Hive
    # came first, before Light).
    packageView["masters"] = order_like_template(
        packageView["masters"], templateView["masters"], packageView["axes"]
    )
    return Plan(packageView, templateView, changed_parts(packageView, templateView), imported)


# --- the skeleton (a font born in Hive) --------------------------------------------------


def build_skeleton(view: dict) -> tuple[dict, list[str]]:
    """The font level of a Glyphs 3 file for a font without template, from
    its settings (``view``, :func:`view_of`): no glyph yet. Returns
    ``(raw data, what could not be written)``. A source off a discrete
    axis' default is no master (Glyphs has no discrete axes: the Download
    gives one file per value, :func:`fontra_hive.export.discrete_combinations`)."""
    import glyphsLib.classes as gc

    skipped = []
    info = view["fontInfo"]["info"]
    discreteDefaults = {a["name"]: a.get("defaultValue") for a in view.get("discreteAxes") or []}
    masters = []
    for sourceId, source in view["masters"]:
        off = {
            k: v
            for k, v in (source.get("location") or {}).items()
            if k in discreteDefaults and not same(v, discreteDefaults[k])
        }
        if off:
            skipped.append(f"source {source.get('name') or sourceId}: off the discrete axis {sorted(off)}")
            continue
        masters.append([sourceId, source])
    for name in discreteDefaults:
        skipped.append(f"discrete axis {name}: its default only")
    # In Hive's order (Fontra's Sources panel), not the order of their ids.
    view = dict(view, masters=hive_order(masters, view["axes"]))
    masters = view["masters"]

    font = gc.GSFont()
    font.format_version = FORMAT_VERSION
    font.appVersion = APP_VERSION
    font.upm = view["fontInfo"]["unitsPerEm"]
    font.familyName = info.get("familyName") or "Untitled"
    font.versionMajor = info.get("versionMajor") or 1
    font.versionMinor = info.get("versionMinor") or 0
    apply_axes_and_masters(font, view, axes=True, masters=True)
    if view.get("instances") is None:
        instances = []
        for master in font.masters:
            instance = gc.GSInstance()
            instance.name = master.name
            instance.axes = list(master.axes)
            instances.append(instance)
        font.instances = instances
    raw = _font_raw(font, FORMAT_VERSION)
    _put(raw, ".appVersion", APP_VERSION)
    _put(raw, ".formatVersion", FORMAT_VERSION)

    uses_location = axis_mappings(view["axes"]) is not None
    byId = {m.get("id"): m for m in raw.get("fontMaster") or []}
    for sourceId, source in masters:
        master = byId[sourceId]
        parameters = master_parameters(
            None, source, master_location(source, view["axes"]), view, uses_location
        )
        if parameters:
            master["customParameters"] = parameters
        byId[sourceId] = {k: master[k] for k in sorted(master)}
    raw["fontMaster"] = [byId[sourceId] for sourceId, _ in masters]
    made = font_parameters({}, view, axes=True, masters=True)
    if made:
        raw["customParameters"] = made
    parts = ["fontInfo", "customParameters", "properties"]
    if view.get("instances") is not None:
        parts.append("instances")
    write_font_level(raw, view, parts)
    raw["glyphs"] = []
    return raw, skipped


def write_raw(raw: dict, path) -> None:
    """A whole ``.glyphs`` file, as fontra-glyphs writes one."""
    from fontra_glyphs.utils import convertMatchesToTuples, matchTreeFont, openstepPlistDumps

    data = convertMatchesToTuples(raw, matchTreeFont)
    with open(path, "w", encoding="utf-8") as file:
        file.write(openstepPlistDumps(data))


# --- the import ----------------------------------------------------------------------


async def apply_to_package(rawFont: dict, font) -> GlyphsSettings:
    """Put into the package (``font``, a Fontra backend) what the Glyphs
    file says of its settings that fontra-glyphs does not read
    (:func:`read_glyphs`). The three keys are always written (empty lists
    too): they say the package was imported with them (:func:`has_settings`)."""
    from dataclasses import replace

    settings = read_glyphs(rawFont)
    info = await font.getFontInfo()
    custom = dict(info.customData or {})
    custom.update(settings.fontCustomData)
    await font.putFontInfo(replace(info, **settings.info, customData=custom))
    if settings.sourceCustomData:
        sources = dict(await font.getSources())
        for sourceId, data in settings.sourceCustomData.items():
            if sourceId in sources:
                source = sources[sourceId]
                sources[sourceId] = replace(source, customData={**(source.customData or {}), **data})
        await font.putSources(sources)
    customData = dict(await font.getCustomData())
    for key in KEYS:
        customData[key] = settings.keys.get(key) or []
    await font.putCustomData(customData)
    return settings
