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
- a rule ``BRACKET.*`` changed in Font info: a pair taken out deletes its
  bracket (the glyph and its sources); a pair added makes the bracket in the
  parent, as *Add bracket layer* does (a copy of each master; the name
  given when it is one of the parent's replacements and free, else the first
  free one, written back into the rule); a range changed moves the info.

A change in Font info that writes only rules ``BRACKET.*`` (their pairs,
their ranges) is the designer's (``edit``): :func:`bracket_rules_only`. The
rule processing (``featureTags``), the other rules, a change that mixes both
stay *Font settings*. Rules made by hand are never turned into brackets
(§ 3: no conversion guessed).

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import copy
import re
import uuid

BRACKET = "com.fontrahive.bracket"
SKIP_EXPORT = "public.skipExportGlyphs"
STATUS = "fontra.development.status"
GLYPHS_LAYER_ID = "com.glyphsapp.layer.layerId"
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


def design_axes(axes) -> list:
    """``[(name, min, max)]``: the font's continuous axes, in its order, in
    design (source) coordinates, as the rules and the panel use them.
    ``axes``: Fontra's axes (objects or their JSON)."""
    from fontTools.varLib.models import piecewiseLinearMap

    found = []
    for axis in axes or []:
        get = axis.get if isinstance(axis, dict) else (lambda k, a=axis: getattr(a, k, None))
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
    """``{(parent, replacement): range}`` of the rules ``BRACKET.*`` (a pair
    with an empty replacement, one being typed, left out)."""
    found = {}
    for rule in rules or []:
        if not is_bracket_rule(rule):
            continue
        box = rule_box(rule, axes)
        for parent, replacement in substitutions_of(rule).items():
            if isinstance(parent, str) and isinstance(replacement, str) and parent and replacement:
                found.setdefault((parent, replacement), box)
    return found


# --- the domain of a change in Font info -------------------------------------------------


def _effective(rule) -> bool:
    """A rule that substitutes something (an empty pair, one being typed,
    substitutes nothing)."""
    return any(isinstance(v, str) and v for v in substitutions_of(rule).values())


def bracket_rules_only(before: dict | None, after: dict | None) -> bool:
    """True when going from ``before`` to ``after`` (conditional
    substitutions, as JSON) writes nothing but the rules ``BRACKET.*`` of
    Hive: their pairs and their ranges. Then the change is the designer's
    (``edit``), whatever the page that sent it shows.

    - the rule processing (``featureTags``) and every other key: unchanged;
    - the rules that substitute something and are not ``BRACKET.*``: the
      same, in the same order (a rule that substitutes nothing, a new one
      being made, counts for neither);
    - every pair of a ``BRACKET.*`` rule: ``parent → <parent>.BRACKET.varAltNN``,
      or one that was there already, or one being typed (no replacement);
    - no ``BRACKET.*`` rule put ahead of a rule that is not one (their order
      decides which applies first)."""
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    for key in set(before) | set(after):
        if key == "rules":
            continue
        if (before.get(key) or None) != (after.get(key) or None):
            return False
    rulesBefore = [r for r in before.get("rules") or []]
    rulesAfter = [r for r in after.get("rules") or []]
    if not all(isinstance(r, dict) for r in rulesBefore + rulesAfter):
        return False

    def hand(rules):
        return [r for r in rules if not is_bracket_rule(r) and _effective(r)]

    if hand(rulesBefore) != hand(rulesAfter):
        return False
    known = {
        (p, v)
        for r in rulesBefore
        if is_bracket_rule(r)
        for p, v in substitutions_of(r).items()
    }
    for rule in rulesAfter:
        if not is_bracket_rule(rule):
            continue
        for parent, replacement in substitutions_of(rule).items():
            if (parent, replacement) in known or replacement == "":
                continue
            if not isinstance(replacement, str) or parent_of(replacement) != parent:
                return False

    def ahead(rules):
        counts, seen = [], 0
        for rule in rules:
            if is_bracket_rule(rule) and _effective(rule):
                seen += 1
            elif not is_bracket_rule(rule) and _effective(rule):
                counts.append(seen)
        return counts

    return all(a <= b for a, b in zip(ahead(rulesAfter), ahead(rulesBefore)))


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


# --- what the other side needs -------------------------------------------------------------


class Font:
    """What :func:`derive` reads, as JSON: ``glyphMap`` (names), ``rules``,
    ``featureTags``, ``customData`` (the font's), ``sources`` (by id, in
    order), ``axes`` (:func:`design_axes`) and ``glyph(name)`` (async, the
    glyph as JSON or None)."""

    def __init__(self, *, glyphMap, rules, featureTags, customData, sources, axes, glyph):
        self.glyphMap = dict(glyphMap)
        self.rules = copy.deepcopy(list(rules or []))
        self.featureTags = list(featureTags or [])
        self.customData = dict(customData or {})
        self.sources = sources or {}
        self.axes = axes
        self.glyph = glyph


def first_feature_tags(customData) -> list:
    """The feature of a font's first rule: rvrn, or what the kept parameter
    *Feature for Feature Variations* says (glyphsimport.feature_tags)."""
    for parameter in customData.get(CUSTOM_PARAMETERS) or []:
        if (
            isinstance(parameter, dict)
            and parameter.get("name") == FEATURE_FOR_VARIATIONS
            and not parameter.get("disabled")
        ):
            value = str(parameter.get("value") or "").strip()
            if value:
                return [value]
    return ["rvrn"]


def new_layer_id() -> str:
    return str(uuid.uuid4()).upper()


def bracket_glyph(name: str, parent: str, parentGlyph: dict, sources: dict, box: dict, axes, newId=new_layer_id):
    """The bracket glyph *Add bracket layer* makes (``bracketGlyph`` of the
    panel): a copy of the parent's layer at each master, explicit, named by
    a new Glyphs layer id; None when the parent has no layer at a master."""
    newSources, layers = [], {}
    parentSources = parentGlyph.get("sources") or []
    parentLayers = parentGlyph.get("layers") or {}
    for sourceId, fontSource in sources.items():
        sparse = fontSource.get("isSparse") if isinstance(fontSource, dict) else getattr(fontSource, "isSparse", False)
        if sparse:
            continue
        master = next(
            (s for s in parentSources if s.get("locationBase") == sourceId and not s.get("location")),
            None,
        )
        layer = parentLayers.get(master.get("layerName")) if master else None
        if layer is None:
            continue
        layerId = newId()
        customData = {}
        status = (master.get("customData") or {}).get(STATUS)
        if status is not None:
            customData[STATUS] = status
        newSources.append(
            {"name": "", "layerName": layerId, "location": {}, "locationBase": sourceId, "inactive": False, "customData": customData}
        )
        layers[layerId] = {"glyph": copy.deepcopy(layer.get("glyph") or {}), "customData": {GLYPHS_LAYER_ID: layerId}}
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
        if not self.rules:
            self.featureTags = first_feature_tags(self.font.customData)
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


async def derive(font: Font, touched, rulesBefore=None, rulesAfter=None) -> dict | None:
    """The change that brings the other side of the brackets in line, after
    a change accepted: ``touched`` (:func:`touched_brackets`, the glyphs
    made, deleted or whose info changed; None in it: all of them), and,
    when the rules changed, ``rulesBefore`` and ``rulesAfter`` (JSON). The
    font is read after the change. None: nothing to do."""
    plan = Plan(font)
    axes = font.axes
    glyphMap = font.glyphMap

    async def info_of(name):
        glyph = await font.glyph(name) if name in glyphMap else None
        info = (glyph or {}).get("customData", {}).get(BRACKET) if glyph else None
        return glyph, info if isinstance(info, dict) else None

    def can_parent(parent):
        return isinstance(parent, str) and parent in glyphMap and BRACKET_INFIX not in parent

    # The rules side: a rule BRACKET.* changed in Font info.
    if rulesBefore is not None and rulesAfter is not None:
        before, after = bracket_pairs(rulesBefore, axes), bracket_pairs(rulesAfter, axes)
        for (parent, replacement), box in after.items():
            if (parent, replacement) in before and same_box(before[(parent, replacement)], box):
                continue
            if box is None or not box:
                continue
            if replacement in plan.names():
                glyph, info = await info_of(replacement)
                if info is not None and info.get("parent") == parent and parent_of(replacement) == parent:
                    if not same_box(info_box(info, axes), box):
                        plan.infos[replacement] = info_with_box(info, box, axes)
                continue  # an existing glyph that is not its bracket: a rule made by hand
            if (parent, replacement) in before or not can_parent(parent):
                continue
            name = replacement
            if parent_of(replacement) != parent:
                name = first_free_name(parent, plan.names())
            parentGlyph = await font.glyph(parent)
            made = bracket_glyph(name, parent, parentGlyph or {}, font.sources, box, axes)
            if made is None:
                plan.said.append(f"{parent} has no layer at a master to copy: no bracket made")
                continue
            plan.created[name] = made
            if name != replacement:
                for rule in plan.rules:
                    if is_bracket_rule(rule) and substitutions_of(rule).get(parent) == replacement:
                        rule["substitutions"] = dict(substitutions_of(rule), **{parent: name})
            if parent in plan.skip:
                plan.to_skip(name, True)
                plan.remove_pair(parent, name)
        for (parent, replacement) in before:
            if (parent, replacement) in after:
                continue
            if any(v == replacement for (_, v) in after):
                continue  # still in a rule, for another parent: not this bracket's pair
            if replacement not in glyphMap:
                continue
            glyph, info = await info_of(replacement)
            if info is None or info.get("parent") != parent or parent_of(replacement) != parent:
                continue
            plan.deleted.append(replacement)
            plan.to_skip(replacement, False)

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

    return Font(
        glyphMap=await handler.getData("glyphMap"),
        rules=substitutions.get("rules") or [],
        featureTags=substitutions.get("featureTags") or [],
        customData=dict(await handler.getData("customData") or {}),
        sources={k: unstructure(v) for k, v in (await handler.getData("sources")).items()},
        axes=design_axes(getattr(axes, "axes", axes)),
        glyph=glyph,
    )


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
    change = await derive(await font_of_backend(backend), touched, rulesBefore, rulesAfter)
    await apply_to_backend(backend, change)
    return change
