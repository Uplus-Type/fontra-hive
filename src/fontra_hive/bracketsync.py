"""The brackets of the GlyphsApp panel and the ``BRACKET.*`` rules of Font
info, kept together by the server (audit G3-1, Jérémie's decisions of
8 December 2026, 23 h 45 – 23 h 55, ``claude/brief-g3-creer-depuis-hive.md``
§ 3).

A bracket has two sides:

- **the glyph**: ``<parent>.BRACKET.varAltNN`` with its info
  (:data:`BRACKET` in its ``customData``: ``parent``, ``axisRules``, the
  ``axes`` they are written for, ``layers``, ``implicit``), which the panel
  makes, deletes and whose range it changes;
- **the rule**: the pair ``parent → replacement`` in a rule ``BRACKET.*`` of
  ``conditionalSubstitutions``, which Hive (the editor, the compiled font)
  uses, and which Font info shows.

After each change the server accepts (:mod:`fontra_hive.fonthandler`),
:func:`derive` says what the other side needs, and the server writes it in
the person's name, in the same commit:

- the glyph side changed (a bracket made, deleted, its range changed in its
  info): its pair joins the rule of its range (a rule ``BRACKET.*`` made at
  the end if none has that range), leaves the others; deleted, its pair
  leaves; a parent not exported has no rule (the bracket joins the list of
  glyphs not exported, as the import does);
- rules written in Font info (Jérémie's decisions of 9 December 2026,
  18 h 12 – 18 h 16): every pair ``glyph → glyph`` is a bracket, wherever
  it comes from. To a name the font does not have, the bracket is made as
  *Add bracket layer* makes it (a copy of each master, the info; the name
  given when it is one of the parent's replacements and free, else the
  first free one, written back into the rule); to a glyph of the font
  (``A.alt``), that glyph is left as it is (its name, its uses) and the
  bracket ``<parent>.BRACKET.varAltNN`` holds, at each master of the parent,
  a component of it (:func:`component_glyph`). The rule takes the name
  ``BRACKET.<axis>_<min>_<max>`` of its range, both ends written in design
  coordinates (Fontra's editor reads an empty end wrong on an axis with a
  mapping), and the pairs of one range are grouped, as the import does. A
  pair taken out deletes its bracket; a range changed moves the info.

A change of the rules is the designer's (``edit``); the rule processing
(``featureTags``) stays *Font settings*: :func:`substitutions_domains`. A
bracket goes with rvrn, as in GlyphsApp (Jérémie's decision of 11 December
2026, 13 h 19, g3-corr4): a bracket placed in a font whose rule processing
is another sets it to rvrn in the same commit for someone with *Font
settings*, and is refused for anyone else (:func:`placed_brackets`,
:func:`rule_processing_refusal`); the server never writes the rule
processing in the name of someone without it (audit G3R-5). A
rule GlyphsApp cannot write as one bracket, a pair to a glyph without a
source at one of the parent's masters, a range over another bracket of the
glyph are refused with a sentence, nothing changed: :func:`rules_refusal`.
The rules made by hand before are not turned into brackets of themselves:
only the rules a change writes are (:func:`touched_rules`), or one pair the
panel's *Make it a bracket* names.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import copy
import re
import uuid

BRACKET = "com.fontrahive.bracket"
LOCKED = "fontra.glyph.locked"
SKIP_EXPORT = "public.skipExportGlyphs"
STATUS = "fontra.development.status"
GLYPHS_LAYER_ID = "com.glyphsapp.layer.layerId"
COMPONENT_ALIGNMENT = "com.glyphsapp.component.alignment"
COMPONENT_ANCHOR = "com.glyphsapp.component.anchor"
CUSTOM_PARAMETERS = "com.fontrahive.glyphs.customParameters"
FEATURE_FOR_VARIATIONS = "Feature for Feature Variations"
RULE_PREFIX = "BRACKET."
BRACKET_INFIX = ".BRACKET."
REPLACEMENT_NAME = re.compile(r"(?P<parent>.+)\.BRACKET\.varAlt(?P<number>[0-9]{2,})", re.DOTALL)
EPSILON = 1e-9


# --- names, rules, ranges ---------------------------------------------------------------


def parent_of(name) -> str | None:
    """The parent a replacement's name says (``dollar`` for
    ``dollar.BRACKET.varAlt01``), or None."""
    match = REPLACEMENT_NAME.fullmatch(name) if isinstance(name, str) else None
    return match["parent"] if match else None


def replacement_name(parent: str, index: int) -> str:
    return f"{parent}{BRACKET_INFIX}varAlt{index:02d}"


def first_free_name(parent: str, taken) -> str:
    """The first name free (``varAlt01`` when it is), as the panel does."""
    index = 1
    while replacement_name(parent, index) in taken:
        index += 1
    return replacement_name(parent, index)


def is_bracket_rule(rule) -> bool:
    return isinstance(rule, dict) and str(rule.get("name") or "").startswith(RULE_PREFIX)


def substitutions_of(rule) -> dict:
    subs = rule.get("substitutions") if isinstance(rule, dict) else None
    return subs if isinstance(subs, dict) else {}


def _number(value):
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


class DesignAxes(list):
    """:func:`design_axes`' list, with ``defaults``: ``{name: value}``, the
    default of every axis of the font, the discrete ones too, in design
    coordinates (what a location that does not name an axis means)."""

    defaults: dict

    def __init__(self, items=(), defaults=None):
        super().__init__(items)
        self.defaults = dict(defaults or {})


def axis_defaults(axes) -> dict:
    """The defaults :func:`design_axes` read; {} for a plain list."""
    return getattr(axes, "defaults", None) or {}


def design_axes(axes) -> DesignAxes:
    """``[(name, min, max)]``: the font's continuous axes, in its order, in
    design (source) coordinates, as the rules and the panel use them; with
    the defaults of all the axes (:class:`DesignAxes`).
    ``axes``: Fontra's axes (objects or their JSON)."""
    from fontTools.varLib.models import piecewiseLinearMap

    found = DesignAxes()
    for axis in axes or []:
        get = axis.get if isinstance(axis, dict) else (lambda k, a=axis: getattr(a, k, None))
        default = get("defaultValue")
        if default is not None:
            table = {a: b for a, b in get("mapping") or []}
            found.defaults[get("name")] = _number(piecewiseLinearMap(default, table) if table else default)
        if get("values") is not None:
            continue  # a discrete axis
        lo, hi = get("minValue"), get("maxValue")
        if lo is None or hi is None:
            continue
        mapping = get("mapping") or []
        if mapping:
            table = {a: b for a, b in mapping}
            lo, hi = piecewiseLinearMap(lo, table), piecewiseLinearMap(hi, table)
        found.append((get("name"), _number(lo), _number(hi)))
    return found


def clean_box(pairs, axes) -> dict:
    """``{axis: (min, max)}`` of ``pairs`` (``[(axis, min, max)]``, None for
    an open end), the axes a range narrows only, open ends at the axis'
    extremes; an axis the font does not have is left out."""
    extremes = {name: (lo, hi) for name, lo, hi in axes}
    box = {}
    for name, lo, hi in pairs:
        if name not in extremes:
            continue
        axisLo, axisHi = extremes[name]
        value = (axisLo if lo is None else lo, axisHi if hi is None else hi)
        if abs(value[0] - axisLo) > EPSILON or abs(value[1] - axisHi) > EPSILON:
            box[name] = (_number(value[0]), _number(value[1]))
    return box


def same_box(a, b) -> bool:
    if a is None or b is None:
        return a is b
    return set(a) == set(b) and all(
        abs(x - y) <= EPSILON for k in a for x, y in zip(a[k], b[k])
    )


def rule_box(rule, axes) -> dict | None:
    """The range of a rule: its first condition set (None without one)."""
    sets = rule.get("conditionSets") if isinstance(rule, dict) else None
    if not sets:
        return None
    conditions = sets[0].get("conditions") if isinstance(sets[0], dict) else None
    return clean_box(
        [
            (c.get("name"), c.get("minValue"), c.get("maxValue"))
            for c in conditions or []
            if isinstance(c, dict)
        ],
        axes,
    )


def rule_name(box: dict) -> str:
    """glyphsLib's name of a bracket rule: ``BRACKET.Weight_600_900``."""
    return RULE_PREFIX + ".".join(
        f"{name}_{_number(lo)}_{_number(hi)}" for name, (lo, hi) in sorted(box.items())
    )


def new_rule(box: dict, axes, substitutions: dict) -> dict:
    return {
        "name": rule_name(box),
        "conditionSets": [
            {
                "conditions": [
                    {"name": name, "minValue": box[name][0], "maxValue": box[name][1]}
                    for name, _, _ in axes
                    if name in box
                ]
            }
        ],
        "substitutions": dict(substitutions),
    }


def info_box(info, axes) -> dict | None:
    """The range a bracket's info keeps, or None. ``axisRules`` is one entry
    per axis (Glyphs 3): of the axes ``info["axes"]`` names, else of the
    font's axes in their order (``axes``, ``[(name, min, max)]``)."""
    if not isinstance(info, dict):
        return None
    rules = info.get("axisRules")
    if not isinstance(rules, list):
        return None
    names = info.get("axes")
    if not (isinstance(names, list) and all(isinstance(n, str) for n in names)):
        names = [name for name, _, _ in axes]
    pairs = []
    for name, rule in zip(names, rules):
        if isinstance(rule, dict):
            pairs.append((name, _number(rule.get("min")), _number(rule.get("max"))))
    return clean_box(pairs, axes)


def axis_rules(box: dict, axes) -> list:
    """Glyphs 3's ``axisRules`` of a range: one entry per axis of ``axes``,
    in order; the empty ones at the end left out (glyphsexport._axis_rules)."""
    rules = []
    for name, lo, hi in axes:
        rule = {}
        if name in box:
            rmin, rmax = box[name]
            if abs(rmin - lo) > EPSILON:
                rule["min"] = _number(rmin)
            if abs(rmax - hi) > EPSILON:
                rule["max"] = _number(rmax)
        rules.append(rule)
    while rules and not rules[-1]:
        rules.pop()
    return rules


def info_with_box(info: dict, box: dict, axes) -> dict:
    """The info with the range ``box``, written for the font's axes (named,
    so that a reader never takes one axis for another)."""
    new = dict(info)
    new["axisRules"] = axis_rules(box, axes)
    new["axes"] = [name for name, _, _ in axes]
    return new


def bracket_pairs(rules, axes) -> dict:
    """``{(parent, replacement): range}`` of the rules (every rule: each pair
    is a bracket, g3-corr2; a pair with an empty replacement, one being
    typed, left out)."""
    found = {}
    for rule in rules or []:
        if not isinstance(rule, dict):
            continue
        box = rule_box(rule, axes)
        for parent, replacement in substitutions_of(rule).items():
            if isinstance(parent, str) and isinstance(replacement, str) and parent and replacement:
                found.setdefault((parent, replacement), box)
    return found


# --- the shape of the rules (audit G3R-11) -----------------------------------------------


def _is_number(value) -> bool:
    import math

    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def shape_refusal(substitutions) -> str | None:
    """Why ``substitutions`` (the conditional substitutions as a change
    leaves them, JSON) do not have the shape of Fontra's rules, or None:
    ``rules`` a list of objects; a rule's ``name`` a string;
    ``conditionSets`` a list of ``{"conditions": [{"name": string,
    "minValue"/"maxValue": number or null}]}``; ``substitutions`` from a
    name to a name; ``featureTags`` a list of strings. The rules are
    drawing now (a designer writes them): what is not their shape is refused
    with a sentence before the guards, nothing changed, instead of an error
    of Fontra's reader or a target Fontra turns into a string after them."""
    if not isinstance(substitutions, dict):
        return "The rules are not of their form: nothing changed."
    tags = substitutions.get("featureTags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        return "The rule processing is not a list of feature tags: nothing changed."
    rules = substitutions.get("rules", [])
    if not isinstance(rules, list):
        return "The rules are not a list: nothing changed."
    for index, rule in enumerate(rules, start=1):
        where = f"Rule {index}"
        if not isinstance(rule, dict):
            return f"{where} is not a rule: nothing changed."
        unknown = set(rule) - {"name", "conditionSets", "substitutions"}
        if unknown:
            return f"{where} has {', '.join(sorted(map(str, unknown)))}, which a rule has not: nothing changed."
        if rule.get("name") is not None and not isinstance(rule["name"], str):
            return f"{where}: its name is not a text: nothing changed."
        sets = rule.get("conditionSets", [])
        if not isinstance(sets, list):
            return f"{where}: its conditions are not a list: nothing changed."
        for conditionSet in sets:
            if not isinstance(conditionSet, dict) or set(conditionSet) - {"conditions"}:
                return f"{where}: a set of conditions is not of its form: nothing changed."
            conditions = conditionSet.get("conditions", [])
            if not isinstance(conditions, list):
                return f"{where}: its conditions are not a list: nothing changed."
            for condition in conditions:
                if not isinstance(condition, dict) or set(condition) - {"name", "minValue", "maxValue"}:
                    return f"{where}: a condition is not of its form: nothing changed."
                if not isinstance(condition.get("name"), str):
                    return f"{where}: a condition names no axis: nothing changed."
                for end in ("minValue", "maxValue"):
                    value = condition.get(end)
                    if value is not None and not _is_number(value):
                        return f"{where}: {condition['name']} {end} {value!r} is not a number: nothing changed."
        subs = rule.get("substitutions", {})
        if not isinstance(subs, dict):
            return f"{where}: its substitutions are not pairs of glyph names: nothing changed."
        for parent, target in subs.items():
            if not isinstance(parent, str) or not isinstance(target, str):
                return f"{where}: {parent!r} → {target!r} is not a pair of glyph names: nothing changed."
    return None


# --- the domain of a change in Font info -------------------------------------------------


def _effective(rule) -> bool:
    """A rule that substitutes something (an empty pair, one being typed,
    substitutes nothing)."""
    return any(isinstance(v, str) and v for v in substitutions_of(rule).values())


def substitutions_domains(before: dict | None, after: dict | None) -> set:
    """The domains of going from ``before`` to ``after`` (conditional
    substitutions, as JSON), read on what is written (Jérémie's decision of
    9 December 2026, 18 h 12): the rules, their pairs, their ranges, their
    order are drawing (``edit``): every pair is a bracket; the rule
    processing (``featureTags``) and any other key stay *Font settings*."""
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    domains = set()
    for key in set(before) | set(after):
        if (before.get(key) or None) == (after.get(key) or None):
            continue
        domains.add("edit" if key == "rules" else "fontsettings")
    return domains


def bracket_rules_only(before: dict | None, after: dict | None) -> bool:
    """True when going from ``before`` to ``after`` writes nothing but rules
    (kept for the readers of g3-corr: every rule is drawing now)."""
    return substitutions_domains(before, after) <= {"edit"}


def _content(rule) -> str:
    import json

    return json.dumps(rule, sort_keys=True, default=str)


def touched_rules(before, after) -> list:
    """The indices of the rules of ``after`` that ``before`` does not have
    as they are (a rule added, its name, range or pairs changed); a rule
    only moved is not touched."""
    left: dict = {}
    for rule in before or []:
        key = _content(rule)
        left[key] = left.get(key, 0) + 1
    found = []
    for index, rule in enumerate(after or []):
        key = _content(rule)
        if left.get(key):
            left[key] -= 1
        else:
            found.append(index)
    return found


def effective_pairs(rule) -> list:
    """``[(parent, replacement)]`` of a rule, the pairs being typed (no
    replacement yet) left out."""
    return [
        (p, v)
        for p, v in substitutions_of(rule).items()
        if isinstance(p, str) and p and isinstance(v, str) and v
    ]


def boxes_overlap(a: dict, b: dict, axes) -> bool:
    """Two ranges that share more than a border (an axis a range does not
    narrow is the whole axis)."""
    for name, lo, hi in axes:
        a0, a1 = a.get(name, (lo, hi))
        b0, b1 = b.get(name, (lo, hi))
        if min(a1, b1) - max(a0, b0) <= EPSILON:
            return False
    return True


def range_words(box: dict, axes) -> str:
    return "; ".join(
        f"{name} {_number(box[name][0])}–{_number(box[name][1])}" for name, _, _ in axes if name in box
    )


# --- what a change touched -----------------------------------------------------------------

_KEYED = ("=", "d")


def touched_brackets(change) -> set:
    """The glyphs a change made, deleted, or whose own ``customData`` (the
    bracket info) it wrote: the only changes of a glyph the rules follow
    (drawing in a replacement leaves its rule alone)."""
    found: set = set()

    def walk(c, prefix):
        if not isinstance(c, dict):
            return
        path = prefix + tuple(c.get("p") or [])
        function = c.get("f")
        args = c.get("a") or []
        if function is not None:
            full = path + ((args[0],) if function in _KEYED and args else ())
            if len(full) >= 2 and full[0] in ("glyphs", "glyphMap"):
                if full[0] == "glyphMap" or len(full) == 2:
                    found.add(full[1])
                elif len(full) >= 3 and full[2] == "customData":
                    found.add(full[1])
            elif full == ("glyphMap",) or full == ("glyphs",) or not full:
                found.add(None)  # the whole map: look at every replacement
        for child in c.get("c") or []:
            walk(child, path)

    walk(change, ())
    return found


def made_brackets(change) -> set:
    """The bracket glyphs (``<parent>.BRACKET.varAltNN``) a change makes:
    the whole glyph set (``glyphs``) and its entry of the glyph map, as
    *Add bracket layer*, its Redo, or the Undo of a *Delete* send them."""
    glyphs, mapped = set(), set()

    def walk(c, prefix):
        if not isinstance(c, dict):
            return
        path = prefix + tuple(c.get("p") or [])
        args = c.get("a") or []
        if c.get("f") == "=" and args and isinstance(args[0], str) and parent_of(args[0]):
            if path == ("glyphs",):
                glyphs.add(args[0])
            elif path == ("glyphMap",):
                mapped.add(args[0])
        for child in c.get("c") or []:
            walk(child, path)

    walk(change, ())
    return glyphs & mapped


def deleted_glyphs(change) -> set:
    """The glyphs a change deletes (``glyphMap`` or ``glyphs``, ``d``)."""
    found = set()

    def walk(c, prefix):
        if not isinstance(c, dict):
            return
        path = prefix + tuple(c.get("p") or [])
        args = c.get("a") or []
        if c.get("f") == "d" and path in (("glyphMap",), ("glyphs",)) and args and isinstance(args[0], str):
            found.add(args[0])
        for child in c.get("c") or []:
            walk(child, path)

    walk(change, ())
    return found


def written_infos(change) -> dict:
    """``{bracket glyph: info}``: the infos a change writes (a bracket glyph
    made whole, or its ``customData`` key :data:`BRACKET`)."""
    found = {}

    def walk(c, prefix):
        if not isinstance(c, dict):
            return
        path = prefix + tuple(c.get("p") or [])
        args = c.get("a") or []
        if c.get("f") == "=" and len(args) >= 2:
            if path == ("glyphs",) and isinstance(args[0], str) and parent_of(args[0]):
                glyph = args[1] if isinstance(args[1], dict) else {}
                info = (glyph.get("customData") or {}).get(BRACKET) if isinstance(glyph.get("customData"), dict) else None
                if info is not None:
                    found[args[0]] = info
            elif (
                len(path) == 3
                and path[0] == "glyphs"
                and path[2] == "customData"
                and args[0] == BRACKET
                and parent_of(path[1])
            ):
                found[path[1]] = args[1]
            elif len(path) == 2 and path[0] == "glyphs" and args[0] == "customData" and parent_of(path[1]):
                data = args[1] if isinstance(args[1], dict) else {}
                if BRACKET in data:
                    found[path[1]] = data[BRACKET]
        for child in c.get("c") or []:
            walk(child, path)

    walk(change, ())
    return found


def info_refusal(change, rules, axes) -> str | None:
    """A range written into a bracket's info (*Change the range*, a page
    forced) that overlaps another bracket of the glyph (audit G3R-9): the
    same guard and sentence as a range written in a rule (:func:`rules_refusal`)."""
    infos = written_infos(change)
    if not infos:
        return None
    pairs = bracket_pairs(rules, axes)
    for name, info in sorted(infos.items()):
        parent = parent_of(name)
        if not isinstance(info, dict) or info.get("parent") != parent:
            continue
        box = info_box(info, axes)
        if not box:
            continue
        for (otherParent, other), otherBox in pairs.items():
            if otherParent != parent or other == name or not otherBox:
                continue
            if boxes_overlap(box, otherBox, axes):
                return (
                    f"{name}: {parent} has a bracket over that range already "
                    f"({other}, {range_words(otherBox, axes)}). The brackets of a glyph do not overlap."
                )
    return None


def made_again_refusal(change, glyphMap) -> str | None:
    """A change that makes a bracket glyph under a name the font has now
    (audit G3R-6): the Redo of a bracket undone, after someone made another
    bracket under that name (the first free name), would replace it, its
    drawing and its range. Refused with a sentence, nothing changed."""
    again = sorted(n for n in made_brackets(change) if n in glyphMap)
    if not again:
        return None
    return (
        f"{', '.join(again)} {'was' if len(again) == 1 else 'were'} made again since, "
        "by another edit: nothing replaced. Reload the page to see it."
    )


# --- what the other side needs -------------------------------------------------------------


class Font:
    """What :func:`derive` reads, as JSON: ``glyphMap`` (names), ``rules``,
    ``featureTags``, ``customData`` (the font's), ``sources`` (by id, in
    order), ``axes`` (:func:`design_axes`) and ``glyph(name)`` (async, the
    glyph as JSON or None)."""

    def __init__(self, *, glyphMap, rules, featureTags, customData, sources, axes, glyph, interpolate=None):
        # ``interpolate(name, sourceId, fontSource)``: async, the glyph's drawing
        # (JSON) as Hive interpolates it at a master, or None (lot g3-s5c).
        self.interpolate = interpolate
        self.glyphMap = dict(glyphMap)
        self.rules = copy.deepcopy(list(rules or []))
        self.featureTags = list(featureTags or [])
        self.customData = dict(customData or {})
        self.sources = sources or {}
        self.axes = axes
        self.glyph = glyph


def ffv_value(parameters) -> str | None:
    """The value of the first *Feature for Feature Variations* of a list of
    custom parameters that is not off and says something; None without."""
    for parameter in parameters or []:
        if (
            isinstance(parameter, dict)
            and parameter.get("name") == FEATURE_FOR_VARIATIONS
            and not parameter.get("disabled")
        ):
            value = str(parameter.get("value") or "").strip()
            if value:
                return value
    return None


def bracket_feature_tags(customData, template=None) -> list:
    """The feature of a font's brackets, one function for the server, its
    warning and the export (G3R2-3, audit g3-reverif2): rvrn, or what the
    parameter *Feature for Feature Variations* says (glyphsimport.feature_tags):
    the one Hive keeps (``com.fontrahive.glyphs.customParameters`` of the
    font's ``customData``), else the one of the ``.glyphs`` the font was
    imported from (``template``: its custom parameters, or a loader of
    them), which its export keeps (g3-corr4, point 3). A project imported
    before G2 has no kept parameters: its file's choice counts all the same.
    Hive's panel neither adds nor takes out that parameter: it is Font
    info's Rule processing."""
    value = ffv_value((customData or {}).get(CUSTOM_PARAMETERS))
    if value is None and template is not None:
        parameters = template() if callable(template) else template
        value = ffv_value(parameters)
    return [value or "rvrn"]


first_feature_tags = bracket_feature_tags

# The rule processing of brackets (Jérémie's decision of 11 December 2026,
# 13 h 19, g3-corr4): a bracket goes with rvrn, as in GlyphsApp.
RULE_PROCESSING_SET = "Rule processing set to {tags}, as GlyphsApp does for bracket layers"
CONFIRM_PREFIX = "Rule processing to confirm"


def tags_words(tags) -> str:
    """``rvrn``, ``calt rclt``, or ``none`` for a rule processing without feature."""
    tags = [t for t in tags or [] if isinstance(t, str)]
    return " ".join(tags) if tags else "none"


def rule_processing_set(tags) -> str:
    """The information said to the person whose bracket set the rule
    processing: « Rule processing set to rvrn, as GlyphsApp does for bracket
    layers »."""
    return RULE_PROCESSING_SET.format(tags=tags_words(tags)) + "."


def rule_processing_refusal(what, tags, want) -> str:
    """Why a bracket is not made for someone without *Font settings*: the
    font's rule processing is not the brackets' one (G3R-5: the server never
    writes it in their name)."""
    return (
        f"{what}: the font's Rule processing is {tags_words(tags)}, and a bracket goes with "
        f"{tags_words(want)}, as in GlyphsApp: nothing changed. Ask an admin or a manager to set "
        f"the font's Rule processing to {tags_words(want)} (Font info › Rules)."
    )


def placed_brackets(change, rulesBefore, rulesAfter, axes, skip=()) -> list:
    """The brackets ``change`` places in the rules, as ``"parent → name"``:
    a bracket glyph made whole with its info and a range (*Add bracket
    layer*, its Redo, the Undo of a *Delete*), a pair written in a rule that
    no rule had before (Font info). A pair moved to another range, a range
    changed, a pair taken out place none; a parent not exported has no
    rule (the bracket joins the glyphs not exported)."""
    skip = set(skip or ())
    found = []
    glyphs = {}

    def walk(c, prefix):
        if not isinstance(c, dict):
            return
        path = prefix + tuple(c.get("p") or [])
        args = c.get("a") or []
        if c.get("f") == "=" and path == ("glyphs",) and len(args) >= 2 and isinstance(args[0], str):
            glyphs[args[0]] = args[1]
        for child in c.get("c") or []:
            walk(child, path)

    walk(change, ())
    for name in sorted(made_brackets(change)):
        parent = parent_of(name)
        glyph = glyphs.get(name)
        info = ((glyph or {}).get("customData") or {}).get(BRACKET) if isinstance(glyph, dict) else None
        if not isinstance(info, dict) or info.get("parent") != parent or parent in skip:
            continue
        if info_box(info, axes):
            found.append(f"{parent} → {name}")
    if rulesBefore is not None and rulesAfter is not None:
        had = {pair for rule in rulesBefore or [] for pair in effective_pairs(rule)}
        for index in touched_rules(rulesBefore, rulesAfter):
            rule = rulesAfter[index]
            if not rule_box(rule, axes):
                continue
            for parent, target in effective_pairs(rule):
                if (parent, target) in had or parent in skip or BRACKET_INFIX in str(parent):
                    continue
                found.append(f"{parent} → {target}")
    return found


def named_bracket_pairs(rules) -> set:
    """The pairs ``parent → parent.BRACKET.varAltNN`` of the rules (every
    rule), as ``(parent, name)``."""
    found = set()
    for rule in rules or []:
        if not isinstance(rule, dict):
            continue
        for parent, target in substitutions_of(rule).items():
            if isinstance(parent, str) and isinstance(target, str) and parent_of(target) == parent:
                found.add((parent, target))
    return found


def rules_of_change(change, rules):
    """The rules a change of :func:`derive` writes, or ``rules`` when it
    writes none."""
    for c in (change or {}).get("c") or []:
        if c.get("p") == ["conditionalSubstitutions"] and (c.get("a") or [None])[0] == "rules":
            return c["a"][1]
    return rules


def appeared_brackets(derived, rulesBefore, rulesAfter) -> list:
    """What is placed, read on what :func:`derive` does (G3R2-2, audit
    g3-reverif2): the pairs of brackets in the rules once ``derived`` is
    applied (``rulesAfter``: the rules the change leaves, when ``derived``
    writes none) that the rules before the change did not have, as
    ``(parent, name)``, sorted. Every way counts: a bracket glyph made whole
    or whose info comes later, a pair to a new name or to a glyph of the
    font, a pair of a rule made by hand once the rule is touched, *Make it
    a bracket*, a Redo, the Undo of a *Delete*. A pair moved to another
    range, a range changed, rules reordered, a pair taken out, or a parent
    not exported (it has no rule) place none."""
    had = named_bracket_pairs(rulesBefore)
    now = named_bracket_pairs(rules_of_change(derived, rulesAfter))
    return sorted(now - had)


def placed_words(said, appeared) -> list:
    """The brackets placed, as ``"parent → name"``: those the change says
    itself (:func:`placed_brackets`, in the person's words), then those
    :func:`appeared_brackets` finds whose parent is not named yet."""
    words = list(said or [])
    named = {w.split(" → ", 1)[0] for w in words}
    for parent, name in appeared or []:
        if parent not in named:
            words.append(f"{parent} → {name}")
            named.add(parent)
    return words


def rule_processing_effect(tags) -> str:
    """What a rule processing does to the brackets in Hive's fonts."""
    tags = [t for t in tags or [] if isinstance(t, str)]
    if not tags:
        return "Hive's fonts will not apply them (no feature)"
    if tags == ["rclt"]:
        return "in Hive's fonts, they will apply after the other features (rvrn applies them first)"
    if tags == ["rvrn"]:
        return "in Hive's fonts, they will apply before the other features"
    return f"in Hive's fonts, they will apply in {tags_words(tags)}, not first as with rvrn"


def rule_processing_question(tags, want, brackets) -> str:
    """The warning a change of the rule processing of a font with brackets
    asks to confirm (g3-corr4, point 2): how many brackets, what changes.
    It begins with :data:`CONFIRM_PREFIX` and the tags in brackets, which
    Hive's page reads (``ruleProcessingQuestion`` of ``hive-views.js``)."""
    count = len(brackets)
    names = sorted({parent for parent, _ in brackets})
    shown = ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
    return (
        f"{CONFIRM_PREFIX} [{tags_words(tags)}]: the font has {count} bracket{'s' if count != 1 else ''} "
        f"({shown}). With {tags_words(tags)}, {rule_processing_effect(tags)}; the .glyphs keeps "
        f"{tags_words(want)}, as GlyphsApp does for bracket layers. Change the Rule processing anyway?"
    )


def brackets_in_rules(rules) -> list:
    """The pairs of the rules ``BRACKET.*`` that are brackets (``parent →
    parent.BRACKET.varAltNN``): those the rule processing applies."""
    return [
        (parent, target)
        for rule in rules or []
        if is_bracket_rule(rule)
        for parent, target in substitutions_of(rule).items()
        if isinstance(target, str) and parent_of(target) == parent
    ]


def new_layer_id() -> str:
    return str(uuid.uuid4()).upper()


def all_masters(sources: dict) -> list:
    """``[(sourceId, font source)]``: the masters (the sparse ones are none),
    in the font's order."""
    return [
        (sourceId, fontSource)
        for sourceId, fontSource in (sources or {}).items()
        if not (fontSource.get("isSparse") if isinstance(fontSource, dict) else getattr(fontSource, "isSparse", False))
    ]


def filled_component_data(baseComponents, index: int) -> dict:
    """The ``customData`` of the component ``index`` of a layer Hive
    interpolates, which Fontra's interpolation does not give: the anchor it
    is attached to, as the base source (``baseComponents``) says it, and the
    automatic alignment off (GlyphsApp would move the component). One
    function for a bracket's layers (:func:`filled_layers`, JSON) and the
    file's (``glyphsexport.fill_masters``, Fontra's objects), audit G3R5-4."""
    components = baseComponents or []
    data = (_get(components[index], "customData") or {}) if index < len(components) else {}
    kept = {COMPONENT_ANCHOR: data[COMPONENT_ANCHOR]} if COMPONENT_ANCHOR in data else {}
    return {**kept, COMPONENT_ALIGNMENT: -1}


def _with_base_data(drawn: dict, base: dict) -> dict:
    """``drawn`` (an interpolated drawing, JSON) with what its components
    keep of the drawing ``base``."""
    out = copy.deepcopy(drawn)
    for index, component in enumerate(out.get("components") or []):
        component["customData"] = filled_component_data(base.get("components"), index)
    return out


def default_master(sources, axes) -> str | None:
    """The master at the default of every axis, or None."""
    defaults = axis_defaults(axes)
    for sourceId, fontSource in all_masters(sources):
        if defaults and _same_location(_whole_location(_get(fontSource, "location"), defaults), defaults):
            return sourceId
    return None


def _rounded_glyph(drawn: dict) -> dict:
    """A drawing interpolated by Hive, to whole units (as the export does for
    the layers it fills: GlyphsApp's *Re-interpolate* works on its grid), a
    half up as the export and Fontra's panels round it, not to the even
    unit as Python does (audit G3R5-5)."""
    from fontTools.misc.roundTools import otRound

    out = copy.deepcopy(drawn)

    def whole(value):
        return otRound(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value

    path = out.get("path")
    if isinstance(path, dict) and isinstance(path.get("coordinates"), list):
        path["coordinates"] = [whole(c) for c in path["coordinates"]]
    for component in out.get("components") or []:
        transformation = component.get("transformation")
        if isinstance(transformation, dict):
            for key in ("translateX", "translateY"):
                if key in transformation:
                    transformation[key] = whole(transformation[key])
    for anchor in out.get("anchors") or []:
        for key in ("x", "y"):
            if key in anchor:
                anchor[key] = whole(anchor[key])
    for key in ("xAdvance", "yAdvance", "verticalOrigin"):
        if key in out:
            out[key] = whole(out[key])
    return out


def drawn_sources(glyph: dict | None) -> list:
    """The sources of ``glyph`` (JSON) that draw it: with a layer, active."""
    layers = (glyph or {}).get("layers") or {}
    return [s for s in (glyph or {}).get("sources") or [] if s.get("layerName") in layers and not s.get("inactive")]


def masters_drawn(glyph: dict | None, sources: dict, axes) -> dict:
    """``{sourceId: source}``: the masters (not sparse) where ``glyph`` has a
    source with a layer, in the font's order."""
    layers = (glyph or {}).get("layers") or {}
    found = {}
    for sourceId, _ in all_masters(sources):
        source = master_source(glyph, sourceId, sources, axis_defaults(axes))
        if source is not None and source.get("layerName") in layers:
            found[sourceId] = source
    return found


def bracket_masters(parentGlyph: dict | None, sources: dict, axes) -> list:
    """The masters a bracket of ``parentGlyph`` has a source at (Jérémie's
    decision of 15 December 2026, G3R5-6, b): those where the parent has one.
    The export interpolates the others for the file (``fill_masters``), and a
    file not touched comes back as the font it was. Two cases need more:

    - the parent has several sources, one of them between the masters, which a
      bracket cannot have (GlyphsApp has bracket layers at masters only): all
      the masters, so that what that source draws at a master is in the
      bracket (:func:`filled_layers`);
    - its only source is between the masters: the default master, for its copy."""
    have = list(masters_drawn(parentGlyph, sources, axes))
    drawing = drawn_sources(parentGlyph)
    masters = [sourceId for sourceId, _ in all_masters(sources)]
    if len(drawing) == 1 and not have:
        default = default_master(sources, axes)
        return [default] if default is not None else masters[:1]
    defaults = axis_defaults(axes)
    places = [_whole_location(_get(sources[m], "location"), defaults) for m in masters]
    own = {axis.get("name") for axis in (parentGlyph or {}).get("axes") or []}
    for source in drawing if len(drawing) > 1 else []:
        # Its place in the font: a pole of the glyph's own axis is no other place.
        location = {k: v for k, v in (source.get("location") or {}).items() if k not in own}
        place = source_location(None, {**source, "location": location}, sources, defaults)
        if place is not None and not any(_same_location(place, p) for p in places):
            return masters
    return have


async def filled_layers(font: "Font", name: str, glyph: dict | None, at=None) -> dict:
    """``{sourceId: (drawing, source)}`` for each of the masters ``at`` where
    ``glyph`` has no source (default: :func:`bracket_masters`, those its own
    bracket has): the drawing Hive interpolates there, as the export's
    ``fill_masters`` does for the layers a master lacks, else a copy of its
    source (the default master's, else its first; its only one is always
    copied). ``source``: the one the status comes from. Empty when the glyph
    has no drawing at all: that does not calculate."""
    layers = (glyph or {}).get("layers") or {}
    have = masters_drawn(glyph, font.sources, font.axes)
    if have:
        base = have.get(default_master(font.sources, font.axes)) or next(iter(have.values()))
    else:
        base = next((s for s in (glyph or {}).get("sources") or [] if s.get("layerName") in layers), None)
        if base is None:
            return {}
    only = len(drawn_sources(glyph)) <= 1
    filled = {}
    for sourceId in bracket_masters(glyph, font.sources, font.axes) if at is None else at:
        if sourceId in have:
            continue
        drawn = None
        if font.interpolate is not None and not only:
            try:
                drawn = await font.interpolate(name, sourceId, font.sources[sourceId])
            except Exception:
                drawn = None
        baseDrawing = layers[base["layerName"]].get("glyph") or {}
        drawn = _rounded_glyph(_with_base_data(drawn, baseDrawing)) if drawn else copy.deepcopy(baseDrawing)
        filled[sourceId] = (drawn, base)
    return filled


def has_drawing(glyph: dict | None) -> bool:
    """The glyph has a source with a layer: something to copy or interpolate."""
    layers = (glyph or {}).get("layers") or {}
    return any(s.get("layerName") in layers for s in (glyph or {}).get("sources") or [])


def bracket_glyph(name: str, parent: str, parentGlyph: dict, sources: dict, box: dict, axes, newId=new_layer_id, filled=None):
    """The bracket glyph *Add bracket layer* makes (``bracketGlyph`` of the
    panel): a copy of the parent's layer at each master where it has a
    source, explicit, named by a new Glyphs layer id; at another master,
    ``filled`` (:func:`filled_layers`, where :func:`bracket_masters` wants
    it); None when the parent has no layer to copy."""
    newSources, layers = [], {}
    parentLayers = parentGlyph.get("layers") or {}
    for sourceId, fontSource in all_masters(sources):
        master = master_source(parentGlyph, sourceId, sources, axis_defaults(axes))
        layer = parentLayers.get(master.get("layerName")) if master else None
        if layer is not None:
            drawn = layer.get("glyph") or {}
        elif filled and sourceId in filled:
            drawn, master = filled[sourceId]
        else:
            continue
        layerId = newId()
        customData = {}
        status = (master.get("customData") or {}).get(STATUS)
        if status is not None:
            customData[STATUS] = status
        newSources.append(
            {"name": "", "layerName": layerId, "location": {}, "locationBase": sourceId, "inactive": False, "customData": customData}
        )
        layers[layerId] = {"glyph": copy.deepcopy(drawn), "customData": {GLYPHS_LAYER_ID: layerId}}
    if not newSources:
        return None
    info = info_with_box({"parent": parent, "layers": [], "implicit": []}, box, axes)
    return {
        "name": name,
        "axes": copy.deepcopy(parentGlyph.get("axes") or []),
        "sources": newSources,
        "layers": layers,
        "customData": {BRACKET: info},
    }


def _get(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def source_location(glyph, source, sources, defaults) -> dict | None:
    """Where ``source`` of ``glyph`` is on the font's axes, whole: its font
    source's location, its own over it, and the default of each axis neither
    names (Fontra writes a location without the axes at their default:
    ``{Weight: 850}`` is at the default width, not at any width; audit
    G3R5-2). None when it is not a place of the font: a value on an axis of
    the glyph itself, a font source that is gone."""
    own = _get(source, "location") or {}
    if any(_get(axis, "name") in own for axis in _get(glyph, "axes") or []):
        return None
    base = _get(source, "locationBase")
    if base and base not in (sources or {}):
        return None
    under = (_get(sources[base], "location") or {}) if base else {}
    return _whole_location({**under, **own}, defaults)


def _whole_location(location, defaults) -> dict:
    if not defaults:
        return dict(location or {})
    # An axis the font does not have (any more) places nothing.
    return {name: (location or {}).get(name, value) for name, value in defaults.items()}


def _same_location(a, b) -> bool:
    return set(a) == set(b) and all(abs(a[k] - b[k]) <= EPSILON for k in a)


def master_source(glyph, sourceId: str, sources, defaults):
    """The source of ``glyph`` at the master ``sourceId``: the one based on it
    with no location of its own (as Fontra and the import make them), else
    the one placed there. ``sources``: the font's, by id; ``defaults``:
    :func:`axis_defaults`. A glyph and sources as JSON or as Fontra's objects
    (the server, the export)."""
    glyphSources = _get(glyph, "sources") or [] if glyph is not None else []
    for source in glyphSources:
        if _get(source, "locationBase") == sourceId and not _get(source, "location"):
            return source
    if sourceId not in (sources or {}):
        return None
    where = _whole_location(_get(sources[sourceId], "location"), defaults)
    if not where:
        return None
    for source in glyphSources:
        place = source_location(glyph, source, sources, defaults)
        if place is not None and _same_location(place, where):
            return source
    return None


def missing_masters(parentGlyph: dict | None, targetGlyph: dict | None, sources: dict) -> list:
    """The masters' names the bracket of ``parent → target`` cannot be drawn at:
    none while ``targetGlyph`` has a drawing (lot g3-s5c: a master it has no
    source at takes the drawing Hive interpolates there, or a copy of its
    source, as the export fills the layers a master lacks); all of them when
    it has none, which does not calculate."""
    if has_drawing(targetGlyph):
        return []
    return [_get(fontSource, "name") or sourceId for sourceId, fontSource in all_masters(sources)]


def component_glyph(name, parent, parentGlyph, target, targetGlyph, sources, box, axes, newId=new_layer_id, filled=None):
    """The bracket made for a pair ``parent → target`` whose target is a
    glyph of the font (Jérémie's decision of 9 December 2026): the target is
    left as it is (its name, its uses); the bracket ``name`` has, at each
    master of :func:`bracket_masters` (the parent's), a source whose layer
    holds only a component of the target (the target's advance at that
    master: its source's, else ``filled``, :func:`filled_layers` of the
    target at those masters, lot g3-s5c). None when the parent or the target
    has no drawing at all."""
    from fontra.core.classes import Component, StaticGlyph, unstructure

    newSources, layers = [], {}
    targetLayers = (targetGlyph or {}).get("layers") or {}
    parentStatus = masters_drawn(parentGlyph, sources, axes)
    default = next(iter(parentStatus.values()), None) or next(iter((parentGlyph or {}).get("sources") or []), None)
    for sourceId in bracket_masters(parentGlyph, sources, axes):
        found = master_source(targetGlyph, sourceId, sources, axis_defaults(axes))
        layer = targetLayers.get(found.get("layerName")) if found else None
        if layer is not None:
            drawn = layer.get("glyph") or {}
        elif filled and sourceId in filled:
            drawn = filled[sourceId][0]
        else:
            return None
        master = parentStatus.get(sourceId) or default or {}
        static = StaticGlyph(xAdvance=drawn.get("xAdvance"), components=[Component(name=target)])
        if drawn.get("yAdvance") is not None:
            static.yAdvance = drawn["yAdvance"]
        if drawn.get("verticalOrigin") is not None:
            static.verticalOrigin = drawn["verticalOrigin"]
        layerId = newId()
        customData = {}
        status = (master.get("customData") or {}).get(STATUS)
        if status is not None:
            customData[STATUS] = status
        newSources.append(
            {"name": "", "layerName": layerId, "location": {}, "locationBase": sourceId, "inactive": False, "customData": customData}
        )
        layers[layerId] = {"glyph": unstructure(static), "customData": {GLYPHS_LAYER_ID: layerId}}
    if not newSources:
        return None
    info = info_with_box({"parent": parent, "layers": [], "implicit": []}, box, axes)
    return {
        "name": name,
        "axes": copy.deepcopy((parentGlyph or {}).get("axes") or []),
        "sources": newSources,
        "layers": layers,
        "customData": {BRACKET: info},
    }


def components_in(glyph: dict | None) -> set:
    """The names of the components of every layer of ``glyph`` (JSON)."""
    found = set()
    for layer in ((glyph or {}).get("layers") or {}).values():
        drawn = layer.get("glyph") if isinstance(layer, dict) else None
        for component in (drawn or {}).get("components") or []:
            name = component.get("name") if isinstance(component, dict) else None
            if isinstance(name, str):
                found.add(name)
    return found


# How many glyphs a closure of components reads at most.
MAX_CLOSURE = 10_000


async def uses_any(font: "Font", start: str, glyphJSON, names) -> str | None:
    """The first of ``names`` that ``start`` (its JSON ``glyphJSON``) uses as
    a component, at any depth, or None."""
    seen, todo = {start}, [glyphJSON]
    while todo and len(seen) < MAX_CLOSURE:
        glyph = todo.pop()
        for name in sorted(components_in(glyph)):
            if names(name):
                return name
            if name in seen or name not in font.glyphMap:
                continue
            seen.add(name)
            todo.append(await font.glyph(name))
    return None


def is_locked(glyph: dict | None) -> bool:
    """Fontra's lock of a glyph (JSON), which the panel respects."""
    return bool(((glyph or {}).get("customData") or {}).get(LOCKED))


def is_bracket_of(name, parent, info) -> bool:
    return isinstance(info, dict) and info.get("parent") == parent and parent_of(name) == parent


async def rules_refusal(font: "Font", rules, touched) -> str | None:
    """Why the rules ``rules`` (JSON, as they would be) cannot be written,
    or None (Jérémie's decision of 9 December 2026, 18 h 16: guards, with a
    clear sentence, nothing changed). ``touched``: ``[(index, parent or
    None)]``, the rules (or the one pair) the change writes; the others,
    made by hand before, are left as they are.

    - a rule of several sets of conditions, or one GlyphsApp cannot write as
      one bracket (no range, a condition on what is not an axis of the font
      with a range, an empty range);
    - a pair from a glyph the font does not have, from a bracket glyph, to
      itself;
    - a pair from a glyph without any drawing, or to a glyph of the font
      without any;
    - a range that overlaps another bracket of the same glyph."""
    axes = font.axes
    extremes = {n: (lo, hi) for n, lo, hi in axes}
    glyphMap = font.glyphMap
    allPairs = bracket_pairs(rules, axes)
    for index, only in touched:
        if not (isinstance(index, int) and 0 <= index < len(rules or [])):
            continue
        rule = rules[index]
        pairs = [(p, v) for p, v in effective_pairs(rule) if only is None or p == only]
        if not pairs:
            continue  # a rule that substitutes nothing yet: its pairs come later
        label = f"The rule {rule.get('name')!r}" if rule.get("name") else "This rule"
        sets = rule.get("conditionSets") or []
        if len(sets) > 1:
            return (
                f"{label} has {len(sets)} sets of conditions: GlyphsApp writes a bracket for one range. "
                "Make one rule per range."
            )
        conditions = (sets[0].get("conditions") if sets and isinstance(sets[0], dict) else None) or []
        seen = set()
        for c in conditions:
            axis = c.get("name") if isinstance(c, dict) else None
            if axis not in extremes:
                return (
                    f"{label}: {axis} is not an axis of the font with a range. "
                    "GlyphsApp writes a bracket as a range on the font's axes."
                )
            if axis in seen:
                return f"{label} has {axis} twice: GlyphsApp writes one range per axis."
            seen.add(axis)
            lo, hi = extremes[axis]
            cmin = lo if c.get("minValue") is None else c["minValue"]
            cmax = hi if c.get("maxValue") is None else c["maxValue"]
            if cmin > cmax - EPSILON or cmax < lo + EPSILON or cmin > hi - EPSILON:
                return f"{label}: the range on {axis} is empty ({_number(cmin)} to {_number(cmax)})."
        box = rule_box(rule, axes) if sets else {}
        if not box:
            return (
                f"{label} has no range: give it a range narrower than the whole axis first, "
                "then its pairs (GlyphsApp writes a bracket for a range)."
            )
        for parent, target in pairs:
            if parent not in glyphMap:
                return f"{label}: the font has no glyph {parent}."
            if BRACKET_INFIX in parent:
                return f"{label}: {parent} is a bracket glyph: the brackets are its parent's."
            if target == parent:
                return f"{label}: {parent} → {parent} replaces a glyph with itself."
            parentGlyph = await font.glyph(parent)
            if is_locked(parentGlyph):
                # The panel's refusal of Add bracket layer (audit G3R-10).
                return f"{label}: {parent} is locked (Fontra's lock): no bracket made. Unlock it first."

            def ownBracket(name, parent=parent):
                return name == parent or parent_of(name) == parent

            targetGlyph = await font.glyph(target) if target in glyphMap else None
            info = ((targetGlyph or {}).get("customData") or {}).get(BRACKET)
            # A bracket to make, of a glyph without a drawing: wherever the
            # pair goes (audit G3R5-3). The parent's own bracket is made
            # already: its range may change.
            if not is_bracket_of(target, parent, info) and not has_drawing(parentGlyph):
                return (
                    f"{label}: {parent} has no drawing (no source with a layer) to copy: no bracket can be made. "
                    f"Draw {parent} first. Nothing changed."
                )
            if target in glyphMap:
                if is_bracket_of(target, parent, info) and is_locked(targetGlyph):
                    return f"{label}: {target} is locked (Fontra's lock): its range stays. Unlock it first."
                if not is_bracket_of(target, parent, info):
                    # Audit G3R-7: the bracket holds a component of the target;
                    # in GlyphsApp a bracket is a layer of its parent.
                    used = await uses_any(font, target, targetGlyph, ownBracket)
                    if used is not None:
                        return (
                            f"{label}: {target} uses {used} as a component: a bracket of {parent} made "
                            f"of {target} would hold {parent} itself (a cycle of components)."
                        )
                    if missing_masters(parentGlyph, targetGlyph, font.sources):
                        return (
                            f"{label}: {target} has no drawing (no source with a layer): the bracket of {parent} "
                            f"would hold nothing. Draw {target} first, or write the pair to a new name "
                            f"({parent} → {parent}.alt): Hive then makes the bracket from {parent}'s drawing."
                        )
            else:
                # A copy of the parent's masters: one that uses a bracket of
                # its own to be made would hold itself.
                used = await uses_any(font, parent, parentGlyph, lambda n, p=parent: parent_of(n) == p and n not in glyphMap)
                if used is not None:
                    return (
                        f"{label}: {parent} uses {used} as a component: its bracket, a copy of "
                        f"{parent}, would hold itself (a cycle of components)."
                    )
            for (otherParent, other), otherBox in allPairs.items():
                if otherParent != parent or other == target or otherBox is None or not otherBox:
                    continue
                if boxes_overlap(box, otherBox, axes):
                    return (
                        f"{label}: {parent} has a bracket over that range already "
                        f"({other}, {range_words(otherBox, axes)}). The brackets of a glyph do not overlap."
                    )
    return None


class Plan:
    """The edits :func:`derive` decides, turned into one change of Fontra's
    shape by :meth:`change`."""

    def __init__(self, font: Font):
        self.font = font
        self.rules = copy.deepcopy(font.rules)
        self.featureTags = list(font.featureTags)
        self.skip = list(font.customData.get(SKIP_EXPORT) or [])
        self.hadSkip = SKIP_EXPORT in font.customData
        self.created: dict = {}  # name -> glyph
        self.deleted: list = []
        self.infos: dict = {}  # name -> new info
        self.said: list = []

    def names(self):
        return (set(self.font.glyphMap) | set(self.created)) - set(self.deleted)

    def remove_pair(self, parent, replacement, keepBox=None):
        """Take ``parent → replacement`` out of every rule ``BRACKET.*`` (but
        the one of ``keepBox``); a rule left with nothing goes."""
        rules = []
        for rule in self.rules:
            subs = substitutions_of(rule)
            if is_bracket_rule(rule) and subs.get(parent) == replacement and not (
                keepBox is not None and same_box(rule_box(rule, self.font.axes), keepBox)
            ):
                rule = dict(rule, substitutions={k: v for k, v in subs.items() if k != parent})
                if not rule["substitutions"]:
                    continue
            rules.append(rule)
        self.rules = rules

    def place_pair(self, parent, replacement, box):
        """``parent → replacement`` in the rule ``BRACKET.*`` of ``box`` (a new
        one at the end if none has that range free for the parent)."""
        self.remove_pair(parent, replacement, keepBox=box)
        for rule in self.rules:
            if is_bracket_rule(rule) and same_box(rule_box(rule, self.font.axes), box):
                subs = substitutions_of(rule)
                if subs.get(parent) == replacement:
                    return
                if parent not in subs:
                    rule["substitutions"] = dict(subs, **{parent: replacement})
                    return
        # The rule processing is not this plan's to write: derive is told it
        # (g3-corr4: by the server, for someone with Font settings; G3R-5).
        self.rules.append(new_rule(box, self.font.axes, {parent: replacement}))

    def to_skip(self, name, skipped):
        if skipped and name not in self.skip:
            self.skip.append(name)
        elif not skipped and name in self.skip:
            self.skip.remove(name)

    def change(self) -> dict | None:
        changes = []
        for name in self.deleted:
            changes.append({"p": ["glyphs"], "f": "d", "a": [name]})
            changes.append({"p": ["glyphMap"], "f": "d", "a": [name]})
        for name, glyph in self.created.items():
            changes.append({"p": ["glyphs"], "f": "=", "a": [name, glyph]})
            changes.append({"p": ["glyphMap"], "f": "=", "a": [name, []]})
        for name, info in self.infos.items():
            if name in self.created or name in self.deleted:
                continue
            changes.append({"p": ["glyphs", name, "customData"], "f": "=", "a": [BRACKET, info]})
        if self.rules != self.font.rules:
            changes.append({"p": ["conditionalSubstitutions"], "f": "=", "a": ["rules", self.rules]})
        if self.featureTags != self.font.featureTags:
            changes.append({"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", self.featureTags]})
        if self.skip != list(self.font.customData.get(SKIP_EXPORT) or []) and (self.skip or self.hadSkip):
            changes.append({"p": ["customData"], "f": "=", "a": [SKIP_EXPORT, self.skip]})
        return {"c": changes} if changes else None


async def derive(
    font: Font, touched, rulesBefore=None, rulesAfter=None, touchedRules=None, ruleProcessing=None, said=None
) -> dict | None:
    """The change that brings the other side of the brackets in line, after
    a change accepted: ``touched`` (:func:`touched_brackets`, the glyphs
    made, deleted or whose info changed; None in it: all of them), and,
    when the rules changed, ``rulesBefore`` and ``rulesAfter`` (JSON). The
    font is read after the change. ``touchedRules``: ``[(index, parent or
    None)]``, the rules whose pairs become brackets (default: the rules the
    change wrote, :func:`touched_rules`; *Make it a bracket*: one pair).
    ``ruleProcessing``: the rule processing to write with it (g3-corr4: a
    bracket goes with rvrn; the server passes it for someone with *Font
    settings* only). None: nothing to do."""
    plan = Plan(font)
    if ruleProcessing is not None:
        plan.featureTags = list(ruleProcessing)
    axes = font.axes
    glyphMap = font.glyphMap

    async def info_of(name):
        glyph = await font.glyph(name) if name in glyphMap else None
        info = (glyph or {}).get("customData", {}).get(BRACKET) if glyph else None
        return glyph, info if isinstance(info, dict) else None

    def can_parent(parent):
        return isinstance(parent, str) and parent in glyphMap and BRACKET_INFIX not in parent

    async def bracket_for(parent, target, box):
        """The bracket of ``parent → target`` over ``box`` (Jérémie's
        decision of 9 December 2026, 18 h 14): its name, made or found."""
        names = plan.names()
        if target in names and target not in plan.created:
            glyph, info = await info_of(target)
            if is_bracket_of(target, parent, info):
                if not same_box(info_box(info, axes), box):
                    plan.infos[target] = info_with_box(info, box, axes)
                return target
            if parent_of(target) == parent and info is None:
                # A glyph named as the parent's bracket, without its info: it
                # is the bracket (it has a source at each master: the guard).
                plan.infos[target] = info_with_box({"parent": parent, "layers": [], "implicit": []}, box, axes)
                return target
            # A glyph of the font (A.alt): left as it is; the bracket holds
            # a component of it, at each master of the parent.
            name = first_free_name(parent, names)
            parentGlyph = await font.glyph(parent)
            filledTarget = await filled_layers(font, target, glyph, at=bracket_masters(parentGlyph, font.sources, axes))
            made = component_glyph(
                name, parent, parentGlyph, target, glyph, font.sources, box, axes, filled=filledTarget
            )
            if made is None:
                empty = target if has_drawing(parentGlyph) else parent
                plan.said.append(f"{empty} has no drawing (no source with a layer): no bracket made")
                return None
        else:
            name = target if parent_of(target) == parent and target not in names else first_free_name(parent, names)
            parentGlyph = await font.glyph(parent) or {}
            filledParent = await filled_layers(font, parent, parentGlyph)
            made = bracket_glyph(name, parent, parentGlyph, font.sources, box, axes, filled=filledParent)
            if made is None:
                plan.said.append(f"{parent} has no drawing (no source with a layer) to copy: no bracket made")
                return None
        plan.created[name] = made
        return name

    # The rules side: rules written in Font info, or one pair to make a
    # bracket of (the panel's Make it a bracket).
    if rulesBefore is not None and rulesAfter is not None:
        if touchedRules is None:
            touchedRules = [(index, None) for index in touched_rules(rulesBefore, rulesAfter)]
        # A pair taken out deletes its bracket (first: its name is free again).
        before, after = bracket_pairs(rulesBefore, axes), bracket_pairs(rulesAfter, axes)
        for (parent, replacement) in before:
            if (parent, replacement) in after:
                continue
            if any(v == replacement for (_, v) in after):
                continue  # still in a rule, for another parent: not this bracket's pair
            if replacement not in glyphMap:
                continue
            glyph, info = await info_of(replacement)
            if not is_bracket_of(replacement, parent, info):
                continue
            plan.deleted.append(replacement)
            plan.to_skip(replacement, False)

        whole, moved, emptied = [], [], set()
        for index, only in touchedRules:
            if not (isinstance(index, int) and 0 <= index < len(plan.rules)):
                continue
            rule = plan.rules[index]
            pairs = [(p, v) for p, v in effective_pairs(rule) if only is None or p == only]
            box = rule_box(rule, axes)
            if not pairs or not box:
                continue
            subs = dict(substitutions_of(rule))
            for parent, target in pairs:
                if not can_parent(parent):
                    continue
                name = await bracket_for(parent, target, box)
                if name is None:
                    continue
                if parent in plan.skip:
                    # A parent not exported has no rule (as the import does).
                    plan.to_skip(name, True)
                    subs.pop(parent, None)
                elif only is None:
                    subs[parent] = name
                else:
                    subs.pop(parent, None)
                    moved.append((parent, name, box))
            if only is None:
                # The rule of a range: its name, both ends written (in design
                # coordinates: Fontra reads an empty end wrong, g3-corr2).
                made = new_rule(box, axes, subs)
                rule.clear()
                rule.update(made)
                whole.append(index)
            else:
                rule["substitutions"] = subs
            if not subs:
                emptied.add(index)
        # The pairs of one range in one rule, as the import makes them.
        for index in whole:
            rule = plan.rules[index]
            if index in emptied:
                continue
            box = rule_box(rule, axes)
            for other, into in enumerate(plan.rules):
                if other == index or other in emptied or not is_bracket_rule(into):
                    continue
                if not same_box(rule_box(into, axes), box):
                    continue
                subs, intoSubs = substitutions_of(rule), substitutions_of(into)
                if set(subs) & set(intoSubs):
                    continue
                first, second = (into, rule) if other < index else (rule, into)
                first["substitutions"] = dict(substitutions_of(first), **substitutions_of(second))
                second["substitutions"] = {}
                emptied.add(other if first is rule else index)
                break
        plan.rules = [r for i, r in enumerate(plan.rules) if i not in emptied]
        for parent, name, box in moved:
            plan.place_pair(parent, name, box)


    # The glyphs side: a bracket made, deleted, or its info changed.
    names = set(touched or ())
    if None in names:
        names.discard(None)
        names |= {n for n in glyphMap if parent_of(n)}
        names |= {v for r in plan.rules for v in substitutions_of(r).values() if parent_of(v)}
    for name in sorted(n for n in names if isinstance(n, str)):
        parent = parent_of(name)
        if parent is None or name in plan.created or name in plan.deleted:
            continue
        if name not in glyphMap:
            plan.remove_pair(parent, name)
            plan.to_skip(name, False)
            continue
        glyph, info = await info_of(name)
        if info is None or info.get("parent") != parent or not can_parent(parent):
            continue
        box = info_box(info, axes)
        if not box:
            continue  # no range on the font's axes: left as it is (the export says it)
        if parent in plan.skip:
            plan.to_skip(name, True)
            plan.remove_pair(parent, name)
        else:
            plan.place_pair(parent, name, box)
    if said is not None:
        said.extend(plan.said)
    return plan.change()


# --- readers --------------------------------------------------------------------------------


async def font_of_handler(handler) -> Font:
    """What :func:`derive` reads, from a FontHandler (after the change)."""
    from fontra.core.classes import unstructure

    substitutions = unstructure(await handler.getData("conditionalSubstitutions")) or {}
    axes = await handler.getData("axes")

    async def glyph(name):
        found = await handler.getGlyph(name)
        return unstructure(found) if found is not None else None

    sources = await handler.getData("sources")
    instancer = None

    async def interpolate(name, sourceId, fontSource):
        """The glyph's drawing as Hive interpolates it at a master (lot
        g3-s5c), JSON; None when it cannot be (the caller copies a source)."""
        nonlocal instancer
        from fontra.core.instancer import FontInstancer

        if instancer is None:
            instancer = FontInstancer(_HandlerBackend(handler, axes, sources))
        glyphInstancer = await instancer.getGlyphInstancer(name)
        where = getattr(fontSource, "location", None) or (fontSource or {}).get("location") or {}
        instance = glyphInstancer.instantiate(dict(where))
        return unstructure(instance.glyph)

    return Font(
        glyphMap=await handler.getData("glyphMap"),
        rules=substitutions.get("rules") or [],
        featureTags=substitutions.get("featureTags") or [],
        customData=dict(await handler.getData("customData") or {}),
        sources={k: unstructure(v) for k, v in sources.items()},
        axes=design_axes(getattr(axes, "axes", axes)),
        glyph=glyph,
        interpolate=interpolate,
    )


class _HandlerBackend:
    """What Fontra's ``FontInstancer`` reads from a font: its axes, sources and
    glyphs, from the handler (the server's own data, edits not yet written
    comprised)."""

    def __init__(self, handler, axes, sources):
        self.handler, self.axes, self.sources = handler, axes, sources

    async def getAxes(self):
        return self.axes

    async def getSources(self):
        return self.sources

    async def getGlyph(self, name):
        return await self.handler.getGlyph(name)


async def font_of_backend(backend) -> Font:
    """The same, from a backend (tests, tools)."""
    from fontra.core.classes import unstructure

    substitutions = unstructure(await backend.getConditionalSubstitutions()) or {}

    async def glyph(name):
        found = await backend.getGlyph(name)
        return unstructure(found) if found is not None else None

    return Font(
        glyphMap=await backend.getGlyphMap(),
        rules=substitutions.get("rules") or [],
        featureTags=substitutions.get("featureTags") or [],
        customData=dict(await backend.getCustomData()),
        sources={k: unstructure(v) for k, v in (await backend.getSources()).items()},
        axes=design_axes((await backend.getAxes()).axes),
        glyph=glyph,
    )


async def apply_to_backend(backend, change) -> None:
    """Write a change of :func:`derive` into a backend (tests, tools: the
    server applies it as it applies an edit)."""
    from fontra.core.classes import (
        ConditionalSubstitutions,
        VariableGlyph,
        structure,
        unstructure,
    )

    if not change:
        return
    glyphMap = dict(await backend.getGlyphMap())
    substitutions = unstructure(await backend.getConditionalSubstitutions()) or {}
    customData = dict(await backend.getCustomData())
    putRules = putCustom = False
    for c in change.get("c") or []:
        path, function, args = c["p"], c["f"], c["a"]
        if path == ["glyphs"] and function == "d":
            await backend.deleteGlyph(args[0])
            glyphMap.pop(args[0], None)
        elif path == ["glyphs"] and function == "=":
            await backend.putGlyph(args[0], structure(args[1], VariableGlyph), [])
            glyphMap[args[0]] = []
        elif path[:1] == ["glyphs"] and len(path) == 3 and path[2] == "customData":
            glyph = unstructure(await backend.getGlyph(path[1]))
            glyph.setdefault("customData", {})[args[0]] = args[1]
            await backend.putGlyph(path[1], structure(glyph, VariableGlyph), glyphMap.get(path[1], []))
        elif path == ["conditionalSubstitutions"]:
            substitutions[args[0]] = args[1]
            putRules = True
        elif path == ["customData"]:
            customData[args[0]] = args[1]
            putCustom = True
    if putRules:
        await backend.putConditionalSubstitutions(structure(substitutions, ConditionalSubstitutions))
    if putCustom:
        await backend.putCustomData(customData)


async def sync_backend(backend, touched, rulesBefore=None, rulesAfter=None) -> dict | None:
    """:func:`derive` and :func:`apply_to_backend` on a backend: what the
    server does after an edit, for a package written without it."""
    from . import fontdiff

    font = await font_of_backend(backend)
    change = await derive(font, touched, rulesBefore, rulesAfter)
    want = bracket_feature_tags(font.customData, fontdiff.template_parameters(fontdiff.backend_template(backend)))
    rules = next(
        (
            c["a"][1]
            for c in (change or {}).get("c") or []
            if c.get("p") == ["conditionalSubstitutions"] and c["a"][0] == "rules"
        ),
        None,
    )
    if rules is not None and brackets_in_rules(rules) and font.featureTags != want:
        # A tool has every right: its brackets go with rvrn, as the
        # server's for someone with Font settings (g3-corr4).
        change = await derive(font, touched, rulesBefore, rulesAfter, ruleProcessing=want)
    await apply_to_backend(backend, change)
    return change
