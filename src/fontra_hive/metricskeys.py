"""The metrics keys of a font that comes from, or goes to, Glyphs, and *Update
metrics* (G2, session 5).

A glyph, or one of its sources, can say that a side bearing or its width
follows another glyph's: ``=H``, ``=H+10``, ``=|n``, ``=240``… as Glyphs
writes them. The import keeps them (``glyphsimport.METRICS_KEYS``, a dict
``{"left", "right", "width"}`` in the ``customData`` of the glyph, and in
that of a glyph source: the key of a layer), the export writes them back.
Fontra does not read them: this module does, and it is the only place where
they are calculated (the editor asks the server, :mod:`fontra_hive.projectmanager`).

**Syntax** (what Glyphs writes; anything else is kept as it is, not applied,
and said): ``=E`` the same side of ``E``; ``=E+10``, ``=E-10``, ``=E*1.5``,
``=E/2`` ``E`` changed by one operation with a number; ``=|E`` the opposite
side of ``E`` (``left`` takes the right side bearing of ``E``, ``right`` the
left one; not for a width); ``=40`` a number; ``==E`` (and ``==40``): a
*local* key, that of one layer only, so one that is read on a glyph source and
never on a glyph. The sides are the left side bearing (``left``), the right
side bearing (``right``) and the advance width (``width``). A glyph may be
called ``a-cy``: when ``E-10`` is a glyph of the font it is that glyph, not
``E`` minus 10.

**What is measured**: the left side bearing of a drawing is the left edge of
its outline (the true bounds of the curves) and the right side bearing the
distance from there to the advance, components included. A glyph without
outline has only a width.

**By source**: each source of a glyph is looked at at its own place on the
axes, the references too: ``E`` is measured where the source is, by Fontra's
instancer when ``E`` has no source there. The key of a source goes before the
key of its glyph. The references are followed (``Eogonek`` → ``E`` → ``H``)
and each glyph is calculated after what it follows; a cycle, a glyph that is
not in the font, a glyph without outline for a side bearing, are refused, and
named.

**What Update does** (as Glyphs' *Update Metrics*): a left key moves the
whole drawing by the difference (so the width follows, the right side
bearing stays); a right key changes the width so that the right side bearing
is the one wanted; a width key sets the width and leaves the drawing where
it is. In that order, so a width key is the last word. The results are
rounded to whole units (half up). A glyph is "out of sync" when a side is more
than half a unit from what its key says.

Not done: sources with an italic angle (Glyphs measures the side bearings
along the slant: :data:`ITALIC_NOTE`), and the sources of a glyph without a
source of the font (intermediate layers) in a font where one has an angle, keys with several operations or
parentheses (``=(H+O)/2``), the metrics of a glyph without a source of its
own at a place (it is not changed: only the sources a glyph has are updated).

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, NamedTuple

# glyphsimport.METRICS_KEYS (a test checks it).
METRICS_KEYS = "com.fontrahive.metricsKeys"
SIDES = ("left", "right", "width")
# More than this from what the key says: out of sync (Glyphs: half a unit).
TOLERANCE = 0.5
# How many glyphs one answer names at most (the rest is counted).
MAX_LISTED = 500
# How many glyphs a request may name.
MAX_ASKED = 300
ITALIC_NOTE = (
    "This source has an italic angle: its side bearings are not calculated here "
    "(Glyphs measures them along the slant)."
)
# What a key may say, and what it may give, in units either way: beyond (or
# not a finite number), the key is refused and named (audit G2-5).
MAX_UNITS = 1_000_000
# A drawing measured beyond this, or not finite, is not calculated.
MAX_MEASURED = 1e9
# The most glyphs that follow one another (X → Y → Z …) through their keys:
# beyond, refused and named, never followed to the end of the stack.
MAX_CHAIN = 100
CHAIN_TOO_LONG = "Chain too long"
# How much of a key, or of the glyph it names, the answer and the sentences
# quote (audit G2-R2: never the whole text, once per source and per side).
QUOTED_CHARACTERS = 40
# The longest key Hive applies (Jérémie, 8 Dec 2026): beyond, it is refused
# and quoted, like any key Hive does not understand (audit G2-R2).
MAX_KEY_CHARACTERS = 256
# The most glyphs one glyph is drawn from (itself and its components, at any
# depth) that *Update metrics* notes as read (audit G2-V1).
MAX_DRAWN_FROM = 10_000
# The file of the axes and the sources (fontra_hive.versionglyph.FONT_DATA).
FONT_DATA = "font-data.json"
# How much of another sentence one sentence carries ("X cannot be
# calculated (…)"): a chain of glyphs that cannot be calculated never nests
# its sentences without end.
MAX_INNER_SENTENCE = 200
# The most one answer of GET …/metrics weighs, in bytes of JSON, whatever
# the number of sources and the names in the font (audit G2-R2): the glyphs
# beyond are counted, not listed. Shared between the lists of the answer.
MAX_ANSWER_BYTES = 4_000_000


class KeyNotUnderstood(ValueError):
    pass


def _cut(text: str, characters: int = QUOTED_CHARACTERS) -> str:
    """``text`` cut at ``characters`` (an ellipsis says it was): how the
    answer gives a key."""
    if len(text) > characters:
        text = text[: characters - 1] + "…"
    return text


def _quoted(text: str) -> str:
    """A key, or the glyph it names, as the sentences quote it: at most
    :data:`QUOTED_CHARACTERS`."""
    return repr(_cut(text))


def _in_range(text: str, value: float) -> float:
    """``value``, a number a key says or gives; :class:`KeyNotUnderstood`
    when it is not finite or beyond :data:`MAX_UNITS`."""
    if not math.isfinite(value) or abs(value) > MAX_UNITS:
        raise KeyNotUnderstood(f"{_quoted(text)} goes beyond {MAX_UNITS:,} units")
    return value


# --- the syntax ------------------------------------------------------------------------

_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
# A glyph name, then, maybe, one operation with a number. The name is the
# shortest that lets the rest match: "a-cy" is a name, "E-10" is E minus 10.
_REFERENCE = re.compile(
    r"^(?P<name>[^\s=|()+*/,;]+?)\s*(?:(?P<op>[+\-*/])\s*(?P<operand>\d+(?:\.\d+)?|\.\d+))?$"
)
_WHOLE = re.compile(r"^[^\s=|()+*/,;]+$")


@dataclass(frozen=True)
class Key:
    """A metrics key, understood."""

    text: str
    local: bool  # "==": the key of one layer
    kind: str  # "number", "glyph" or "opposite"
    number: float | None = None  # kind "number"
    glyph: str | None = None  # the glyph it names
    whole: str | None = None  # the name with the operation left in: a glyph "E-10"
    op: str | None = None  # "+", "-", "*" or "/"
    operand: float | None = None

    def references(self, known) -> str | None:
        """The glyph the key names: ``whole`` when that is a glyph of the font
        (a glyph may be called ``a-cy`` or ``E-10``), else ``glyph``."""
        if self.glyph is None:
            return None
        if self.whole and self.whole != self.glyph and self.whole in known:
            return self.whole
        return self.glyph

    def operation(self, known) -> tuple[str | None, float | None]:
        if self.glyph is not None and self.references(known) == self.whole and self.whole != self.glyph:
            return None, None
        return self.op, self.operand


def parse_key(text: Any) -> Key:
    """The key of ``text``; :class:`KeyNotUnderstood` for what Glyphs'
    syntax, as far as Hive knows it, does not say, and for a key longer
    than :data:`MAX_KEY_CHARACTERS` (spaces included: ``=H`` followed by
    spaces is no shorter for the answer that quotes it). Whatever the key,
    the sentence quotes it on :data:`QUOTED_CHARACTERS` at most."""
    key = _parse_key(text)
    if len(text) > MAX_KEY_CHARACTERS:
        raise KeyNotUnderstood(
            f"{_quoted(text)} is too long: a key has at most {MAX_KEY_CHARACTERS} characters"
        )
    return key


def _parse_key(text: Any) -> Key:
    if not isinstance(text, str):
        raise KeyNotUnderstood("A key is a text")
    raw = text.strip()
    if not raw.startswith("="):
        raise KeyNotUnderstood(f"{_quoted(text)} does not start with =")
    local = raw.startswith("==")
    body = raw[2:] if local else raw[1:]
    body = body.strip()
    if not body:
        raise KeyNotUnderstood(f"{_quoted(text)} names nothing")
    if _NUMBER.match(body):
        return Key(raw, local, "number", number=_in_range(raw, float(body)))
    kind = "glyph"
    if body.startswith("|"):
        kind = "opposite"
        body = body[1:].strip()
    match = _REFERENCE.match(body)
    if not match:
        raise KeyNotUnderstood(f"{_quoted(text)} is not a form Hive knows")
    name, op, operand = match["name"], match["op"], match["operand"]
    if name[0].isdigit():  # a glyph's name never starts with a digit: "=40+10" is no key
        raise KeyNotUnderstood(f"{_quoted(text)} is not a form Hive knows")
    if op == "/" and operand is not None and float(operand) == 0:
        raise KeyNotUnderstood(f"{_quoted(text)} divides by zero")
    whole = body if _WHOLE.match(body) else None
    return Key(
        raw,
        local,
        kind,
        glyph=name,
        whole=whole,
        op=op,
        operand=_in_range(raw, float(operand)) if operand is not None else None,
    )


def key_problem(text: Any) -> str | None:
    """Why a key cannot be applied by Hive (None: it can). For the panel."""
    try:
        parse_key(text)
    except KeyNotUnderstood as error:
        return str(error)
    return None


def round_half_up(value: float) -> float:
    return float(math.floor(value + 0.5))


def _operate(value: float, op: str | None, operand: float | None) -> float:
    if op is None:
        return value
    if op == "+":
        return value + operand
    if op == "-":
        return value - operand
    if op == "*":
        return value * operand
    return value / operand


# --- what is measured, what a key says -----------------------------------------------


class Measured(NamedTuple):
    """The side bearings and the advance of one drawing; ``left`` and ``right``
    are None for a drawing without outline."""

    left: float | None
    right: float | None
    width: float

    @property
    def empty(self) -> bool:
        return self.left is None

    def side(self, name: str) -> float | None:
        return self.width if name == "width" else getattr(self, name)


@dataclass
class SourceInfo:
    """One glyph source: where it is, its layer, the key of that layer."""

    layer: str
    name: str | None
    location: tuple  # sorted ((axis, value), …), the font axes
    keys: dict[str, str] = field(default_factory=dict)
    italic: bool = False


@dataclass
class Side:
    key: str
    now: float | None  # what the drawing has
    target: float | None = None  # what the key says (None: not calculated)
    problem: str | None = None

    @property
    def inSync(self) -> bool:
        return self.target is None or self.now is None or abs(self.now - self.target) <= TOLERANCE


@dataclass
class Settled:
    """One glyph at one place, with its keys applied."""

    glyph: str
    missing: bool = False
    measured: Measured | None = None
    after: Measured | None = None
    sides: dict[str, Side] = field(default_factory=dict)
    note: str | None = None  # why nothing was calculated (an italic source…)
    # The glyphs whose files this result was calculated from: the glyph, its
    # components, and what its keys follow, at any depth (audit G2-V1).
    reads: set[str] = field(default_factory=set)

    @property
    def problems(self) -> list[tuple[str, Side]]:
        return [(name, side) for name, side in self.sides.items() if side.problem]

    @property
    def failed(self) -> bool:
        return self.missing or any(side.problem for side in self.sides.values())

    @property
    def outOfSync(self) -> bool:
        return any(not side.inSync for side in self.sides.values())


def _measurable(measured: Measured) -> bool:
    """Every value finite, and within :data:`MAX_MEASURED`."""
    return all(
        value is None or (math.isfinite(value) and abs(value) <= MAX_MEASURED)
        for value in measured
    )


def apply_targets(measured: Measured, targets: dict[str, float]) -> Measured:
    """The drawing after the keys, in Glyphs' order: left (the drawing moves,
    the width with it), right (the width), width (the last word)."""
    left, right, width = measured
    if left is None:
        return Measured(None, None, targets.get("width", width))
    ink = width - left - right
    newLeft, newWidth = left, width
    if "left" in targets:
        newWidth += targets["left"] - left
        newLeft = targets["left"]
    if "right" in targets:
        newWidth = newLeft + ink + targets["right"]
    if "width" in targets:
        newWidth = targets["width"]
    return Measured(newLeft, newWidth - newLeft - ink, newWidth)


# --- the provider ----------------------------------------------------------------------


class Provider:
    """What :class:`Calculator` asks of a font. :class:`StoreProvider`
    answers from the files of a commit; the tests answer from a table."""

    def known(self, name: str) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    async def sources(self, name: str) -> list[SourceInfo] | None:  # pragma: no cover
        raise NotImplementedError

    async def glyph_keys(self, name: str) -> dict[str, str]:  # pragma: no cover
        raise NotImplementedError

    async def measure(self, name: str, location: tuple) -> Measured | None:  # pragma: no cover
        raise NotImplementedError

    async def drawn_from(self, name: str) -> set[str]:
        """The glyphs whose files the measure of ``name`` reads: itself and
        its components, at any depth (audit G2-V1). A table answers
        ``{name}``."""
        return {name}


def _location_key(location: dict | tuple) -> tuple:
    return tuple(sorted(dict(location).items())) if not isinstance(location, tuple) else location


class Calculator:
    """The keys of a font, applied. One calculator for one state of the font:
    what it measured it keeps."""

    def __init__(self, provider: Provider):
        self.provider = provider
        self._settled: dict[tuple, Settled] = {}
        self._sources: dict[str, list[SourceInfo] | None] = {}

    async def _sources_of(self, name: str) -> list[SourceInfo] | None:
        if name not in self._sources:
            self._sources[name] = await self.provider.sources(name)
        return self._sources[name]

    async def keys_at(self, name: str, location: tuple) -> dict[str, tuple[str, bool]]:
        """``{side: (key, from a source)}`` of a glyph at a place: the key of
        a source of the glyph that is there (the first one that has keys),
        else the key of the glyph; a source's key goes first."""
        keys: dict[str, tuple[str, bool]] = {
            side: (text, False) for side, text in (await self.provider.glyph_keys(name)).items() if text
        }
        for source in await self._sources_of(name) or []:
            if source.location == location and source.keys:
                for side, text in source.keys.items():
                    if text:
                        keys[side] = (text, True)
                break
        return keys

    async def settle(
        self, name: str, location: tuple, stack: tuple = (), source: SourceInfo | None = None
    ) -> Settled:
        """``name`` at ``location`` with its keys applied. ``source``: the
        source being looked at (its own keys), else the one at that place."""
        cacheKey = (name, location, source.layer if source is not None else None)
        done = self._settled.get(cacheKey)
        if done is not None:
            return done
        measured = await self.provider.measure(name, location)
        if measured is None:
            result = Settled(name, missing=True)
            self._settled[cacheKey] = result
            return result
        if source is not None:
            keys = {
                side: (text, False)
                for side, text in (await self.provider.glyph_keys(name)).items()
                if text
            }
            keys.update({side: (text, True) for side, text in source.keys.items() if text})
        else:
            keys = await self.keys_at(name, location)
        result = Settled(name, measured=measured)
        result.reads |= await self.provider.drawn_from(name)
        self._settled[cacheKey] = result  # a cycle meets this one, not a loop
        if not _measurable(measured):
            # A drawing or a width beyond any font (or not a number): not
            # calculated, and its keys say why (audit G2-5).
            for side in SIDES:
                if side in keys:
                    result.sides[side] = Side(
                        keys[side][0], None, problem=f"{name} is drawn too far to be measured"
                    )
            result.after = measured
            return result
        targets: dict[str, float] = {}
        for side in SIDES:
            if side not in keys:
                continue
            text, fromSource = keys[side]
            now = measured.side(side)
            entry = Side(text, now)
            result.sides[side] = entry
            try:
                entry.target = await self._target(
                    name, side, text, fromSource, location, stack, measured, result.reads
                )
            except KeyNotUnderstood as error:
                entry.problem = str(error)
            except (ArithmeticError, ValueError):
                entry.problem = f"{_quoted(text)} gives no number Hive can use"
            if entry.target is not None:
                targets[side] = entry.target
        result.after = apply_targets(measured, targets)
        return result

    async def _target(
        self, name, side, text, fromSource, location, stack, measured, reads=None
    ) -> float:
        key = parse_key(text)
        if key.local and not fromSource:
            raise KeyNotUnderstood(
                f"{_quoted(text)} is the key of one layer: it belongs on a source, not on the glyph"
            )
        if side != "width" and measured.empty:
            raise KeyNotUnderstood(f"{name} has no outline: only its width can follow a key")
        if key.kind == "number":
            return round_half_up(key.number)
        if key.kind == "opposite" and side == "width":
            raise KeyNotUnderstood(f"{_quoted(text)}: a width has no opposite side")
        known = self._known()
        reference = key.references(known)
        if reference == name:
            raise KeyNotUnderstood(f"Cycle: {_quoted(name)} → {_quoted(name)}")
        if reference in stack or any(reference == s for s in stack):
            path = list(stack[stack.index(reference) :]) + [name, reference]
            raise KeyNotUnderstood("Cycle: " + " → ".join(_quoted(n) for n in path))
        if not self.provider.known(reference):
            raise KeyNotUnderstood(f"{_quoted(reference)} is not in the font")
        if len(stack) + 1 >= MAX_CHAIN:
            # Followed by a stack of calls: bounded, never to its end.
            raise KeyNotUnderstood(
                f"{CHAIN_TOO_LONG}: more than {MAX_CHAIN} glyphs follow one another"
                f" from {(stack or (name,))[0]}"
            )
        other = await self.settle(reference, location, stack + (name,))
        if other.missing:
            raise KeyNotUnderstood(f"{_quoted(reference)} is not in the font")
        if other.failed:
            first = next((s.problem for s in other.sides.values() if s.problem), "")
            if first.startswith(("Cycle", CHAIN_TOO_LONG)):
                raise KeyNotUnderstood(first)
            raise KeyNotUnderstood(
                f"{_quoted(reference)} cannot be calculated ({_cut(first, MAX_INNER_SENTENCE)})"
            )
        if reads is not None:
            # What this side was calculated from (audit G2-V1).
            reads.add(reference)
            reads |= other.reads
        takes = side if key.kind == "glyph" else {"left": "right", "right": "left"}[side]
        value = other.after.side(takes)
        if value is None:
            raise KeyNotUnderstood(f"{_quoted(reference)} has no outline: it has no side bearing")
        op, operand = key.operation(known)
        return round_half_up(_in_range(text, _operate(value, op, operand)))

    def _known(self):
        provider = self.provider
        return _Known(provider)


class _Known:
    def __init__(self, provider):
        self.provider = provider

    def __contains__(self, name):
        return self.provider.known(name)


# --- the report ------------------------------------------------------------------------


@dataclass
class LayerChange:
    """What *Update metrics* does to one layer of a glyph."""

    glyph: str
    layer: str
    source: str | None
    dx: float  # the drawing moves by this
    xAdvance: float  # the advance becomes this
    sides: dict[str, Side]

    def as_json(self) -> dict:
        return {
            "layer": self.layer,
            "source": self.source,
            "dx": _num(self.dx),
            "xAdvance": _num(self.xAdvance),
            "sides": {
                side: {"key": _cut(s.key), "now": _num(s.now), "target": _num(s.target)}
                for side, s in self.sides.items()
                if not s.inSync
            },
            # What every key of the layer says, the sides that follow
            # included: the panel applies them to what the layer has when
            # the button is clicked (hotfix g2-metrics), as dx and xAdvance
            # apply them to what was measured here.
            "targets": {
                side: _num(s.target) for side, s in self.sides.items() if s.target is not None
            },
        }


@dataclass
class Report:
    checked: int = 0  # glyphs with keys looked at
    changes: dict[str, list[LayerChange]] = field(default_factory=dict)
    problems: list[dict] = field(default_factory=list)
    notes: list[dict] = field(default_factory=list)
    # The glyphs whose files the calculated sources were calculated from
    # (those written, those that follow their keys already): what *Update
    # metrics* read. A glyph whose keys cannot be applied is not in it (it
    # is left as it is, and said): audit G2-V1.
    reads: set[str] = field(default_factory=set)

    @property
    def glyphs(self) -> list[str]:
        return list(self.changes)

    def as_json(self, limit: int = MAX_LISTED, budget: int = MAX_ANSWER_BYTES) -> dict:
        """The answer: at most ``limit`` entries of each list, and at most
        ``budget`` bytes of JSON in all (5/8 for the glyphs out of sync,
        2/8 for the problems, 1/8 for the notes). A glyph is listed with
        all its layers or not at all; what is not listed is counted."""
        names = self.glyphs
        outOfSync = _within(
            (
                {"glyph": name, "layers": [c.as_json() for c in self.changes[name]]}
                for name in names[:limit]
            ),
            budget * 5 // 8,
        )
        problems = _within((_shown(p) for p in self.problems[:limit]), budget * 2 // 8)
        notes = _within((dict(n) for n in self.notes[:limit]), budget // 8)
        return {
            "checked": self.checked,
            "outOfSync": outOfSync,
            "outOfSyncCount": len(names),
            "problems": problems,
            "problemsCount": len(self.problems),
            "notes": notes,
        }


def _within(entries, budget: int) -> list:
    """The ``entries`` whose JSON fits in ``budget`` bytes together, in
    their order: one that does not fit is left out (counted, not listed),
    and the next ones are still listed while they fit (a first glyph
    heavier than the budget no longer hides the others: the final
    verification's note)."""
    listed = []
    for entry in entries:
        size = len(json.dumps(entry)) + 2
        if size > budget:
            continue
        budget -= size
        listed.append(entry)
    return listed


def _shown(problem: dict) -> dict:
    """A problem as the answer gives it: its key cut (the sentence quotes
    it already)."""
    key = problem.get("key")
    return {**problem, "key": _cut(key) if isinstance(key, str) else key}


def _num(value):
    if value is None:
        return None
    rounded = round(float(value), 3)
    return int(rounded) if rounded == int(rounded) else rounded


def _glyph_problem(name, source, side, key, text, error=None) -> dict:
    """An entry of :attr:`Report.problems`; ``error``: what stopped the
    calculation of that glyph (audit G2-5: said, never raised)."""
    if error is not None:
        text = f"{name} cannot be calculated ({type(error).__name__})"
    return {
        "glyph": name,
        "layer": source.layer if source is not None else None,
        "source": source.name if source is not None else None,
        "side": side,
        "key": key,
        "text": text,
    }


async def build_report(provider: Provider, names, calculator: Calculator | None = None) -> Report:
    """Every source of ``names`` (the glyphs that have keys; the others are
    skipped), what it says and what it has. Whatever stops the calculation
    of one glyph is one of its problems: the others are calculated."""
    calculator = calculator or Calculator(provider)
    report = Report()
    for name in names:
        try:
            sources = await calculator._sources_of(name)
            if sources is None:
                continue
            glyphKeys = await provider.glyph_keys(name)
        except Exception as error:  # noqa: BLE001 - one glyph never fails the font (G2-5)
            report.problems.append(_glyph_problem(name, None, None, None, None, error))
            continue
        if not glyphKeys and not any(s.keys for s in sources):
            continue
        report.checked += 1
        for source in sources:
            if not glyphKeys and not source.keys:
                continue
            if source.italic:
                report.notes.append({"glyph": name, "layer": source.layer, "text": ITALIC_NOTE})
                continue
            try:
                settled = await calculator.settle(name, source.location, (), source)
            except Exception as error:  # noqa: BLE001 - one glyph never fails the font (G2-5)
                keys = {**glyphKeys, **{s: t for s, t in source.keys.items() if t}}
                for side in [s for s in SIDES if s in keys] or [None]:
                    report.problems.append(
                        _glyph_problem(name, source, side, keys.get(side), None, error)
                    )
                continue
            if settled.missing:
                continue
            if any(entry.target is not None for entry in settled.sides.values()):
                # A side calculated: what it was calculated from was read.
                report.reads |= settled.reads
            for side, entry in settled.sides.items():
                if entry.problem:
                    report.problems.append(
                        {
                            "glyph": name,
                            "layer": source.layer,
                            "source": source.name,
                            "side": side,
                            "key": entry.key,
                            "text": entry.problem,
                        }
                    )
            if settled.outOfSync:
                before, after = settled.measured, settled.after
                dx = 0.0 if before.empty else after.left - before.left
                report.changes.setdefault(name, []).append(
                    LayerChange(name, source.layer, source.name, dx, after.width, settled.sides)
                )
    return report


# --- the drawing, from the files of a commit ------------------------------------------


class StoreProvider(Provider):
    """A font as it is at one commit of a store: Fontra's own instancer over
    the files (:class:`fontra_hive.versionglyph.VersionReader`), the drawing
    decomposed within the budget of :mod:`fontra_hive.versionglyph`."""

    def __init__(self, store, sha: str):
        from fontra.core.instancer import FontInstancer

        from . import versionglyph
        from .fontrestore import glyph_name, is_glyph_path

        self.store = store
        self.sha = sha
        self.versionglyph = versionglyph
        self.reader = versionglyph.VersionReader(store, sha)
        self.fontInstancer = FontInstancer(self.reader)
        self.fontInstancer.glyphError = lambda message: None
        self.paths = {glyph_name(p): p for p in store.list_tree(sha) if is_glyph_path(p)}
        self._measured: dict[tuple, Measured | None] = {}
        self._drawnFrom: dict[str, set[str]] = {}

    def known(self, name: str) -> bool:
        return name in self.paths

    def names_with_keys(self) -> list[str]:
        """The glyphs whose file mentions a metrics key (read, not parsed)."""
        marker = METRICS_KEYS.encode()
        found = []
        for name, path in self.paths.items():
            try:
                if marker in self.store.read_file(self.sha, path):
                    found.append(name)
            except KeyError:
                continue
        return sorted(found)

    async def _instancer(self, name: str):
        from fontra.core.instancer import GlyphNotFoundError

        try:
            return await self.fontInstancer.getGlyphInstancer(name, True)
        except GlyphNotFoundError:
            return None

    async def sources(self, name: str) -> list[SourceInfo] | None:
        glyphInstancer = await self._instancer(name)
        if glyphInstancer is None:
            return None
        fontInstancer = self.fontInstancer
        axes = fontInstancer.fontAxisNames
        defaults = fontInstancer.defaultSourceLocation
        # A source of the glyph without a source of the font (an intermediate
        # layer of Glyphs) in a font where a source has an angle: italic too
        # (Glyphs measures it along the slant of its master), and said, never
        # measured upright (the rest of hotfix g2-metrics).
        slanted = any(
            getattr(fontSource, "italicAngle", 0) for fontSource in fontInstancer.fontSources.values()
        )
        found = []
        for source in glyphInstancer.glyph.sources:
            if getattr(source, "inactive", False) or source.layerName not in glyphInstancer.glyph.layers:
                continue
            place = fontInstancer.getGlyphSourceLocation(source)
            location = _location_key({a: place.get(a, defaults.get(a, 0)) for a in axes})
            fontSource = fontInstancer.fontSources.get(source.locationBase) if source.locationBase else None
            keys = dict((source.customData or {}).get(METRICS_KEYS) or {})
            if fontSource is not None:
                angle = getattr(fontSource, "italicAngle", 0)
            else:
                angle = slanted
            found.append(
                SourceInfo(
                    source.layerName,
                    fontInstancer.getGlyphSourceName(source),
                    location,
                    {s: v for s, v in keys.items() if s in SIDES and isinstance(v, str)},
                    italic=bool(angle),
                )
            )
        return found

    async def glyph_keys(self, name: str) -> dict[str, str]:
        glyphInstancer = await self._instancer(name)
        if glyphInstancer is None:
            return {}
        keys = (glyphInstancer.glyph.customData or {}).get(METRICS_KEYS) or {}
        return {s: v for s, v in keys.items() if s in SIDES and isinstance(v, str) and v}

    async def measure(self, name: str, location: tuple) -> Measured | None:
        key = (name, location)
        if key in self._measured:
            return self._measured[key]
        glyphInstancer = await self._instancer(name)
        if glyphInstancer is None:
            self._measured[key] = None
            return None
        measured = await self._draw(glyphInstancer, dict(location))
        self._measured[key] = measured
        return measured

    async def drawn_from(self, name: str) -> set[str]:
        """``name`` and its components at any depth, as the files of the
        commit say (a component the commit does not have is named too: a
        glyph added under that name changes the drawing)."""
        found = self._drawnFrom.get(name)
        if found is not None:
            return found
        found, todo = set(), [name]
        while todo and len(found) < MAX_DRAWN_FROM:
            current = todo.pop()
            if current in found:
                continue
            found.add(current)
            glyphInstancer = await self._instancer(current)
            if glyphInstancer is None:
                continue
            for layer in glyphInstancer.glyph.layers.values():
                for component in layer.glyph.components:
                    if component.name not in found:
                        todo.append(component.name)
        self._drawnFrom[name] = found
        return found

    def read_paths(self, report: "Report") -> "ReadFiles":
        """The files *Update metrics* read to write ``report``: the glyphs
        of :attr:`Report.reads`, and ``font-data.json`` (the sources, their
        places): audit G2-V1."""
        paths = {FONT_DATA}
        for name in report.reads:
            paths.add(self.paths.get(name) or self.versionglyph.glyph_path(name))
        return ReadFiles(paths)

    def _master_instance(self, glyphInstancer, location: dict):
        """The drawing of the layer of a source that sits exactly at
        ``location``, as it is: a master is read, not interpolated (so a
        place that is not the master's, in the other coordinates of an axis
        with an avar, cannot give another drawing). None: no source there."""
        fontInstancer = self.fontInstancer
        axes = fontInstancer.fontAxisNames
        defaults = fontInstancer.defaultSourceLocation
        wanted = _location_key(location)
        glyph = glyphInstancer.glyph
        for source in glyph.sources:
            if getattr(source, "inactive", False) or source.layerName not in glyph.layers:
                continue
            place = fontInstancer.getGlyphSourceLocation(source)
            if _location_key({a: place.get(a, defaults.get(a, 0)) for a in axes}) != wanted:
                continue
            from fontra.core.instancer import GlyphInstance

            return GlyphInstance(
                glyph.name,
                glyph.layers[source.layerName].glyph,
                None,
                {a: v for a, v in dict(wanted).items() if a in glyphInstancer.fontAxisNames},
                fontInstancer,
            )
        return None

    async def _draw(self, glyphInstancer, location: dict) -> Measured:
        from fontTools.pens.boundsPen import BoundsPen
        from fontTools.pens.pointPen import PointToSegmentPen
        from fontra.core.instancer import LocationCoordinateSystem
        from fontra.core.path import joinPaths

        vg = self.versionglyph
        instance = self._master_instance(glyphInstancer, location)
        if instance is None:
            # Between masters: Fontra's interpolation, the place in source
            # (design) coordinates, which is what a source's location is.
            instance = glyphInstancer.instantiate(location, coordSystem=LocationCoordinateSystem.SOURCE)
        budget = vg.Budget()
        budget.pointsLeft = max(0, budget.pointsLeft - vg._pathPoints(instance.glyph.path))
        paths = await vg._decomposed(self.fontInstancer, instance, None, [], 0, budget)
        pen = BoundsPen(None)
        joinPaths(paths).drawPoints(PointToSegmentPen(pen))
        width = float(instance.glyph.xAdvance or 0)
        if pen.bounds is None:
            return Measured(None, None, width)
        xMin, _, xMax, _ = pen.bounds
        return Measured(xMin, width - xMax, width)


class ReadFiles(frozenset):
    """The paths of the files *Update metrics* read (audit G2-V1), and
    :meth:`alike`: whether a change of one of them leaves what was read from
    it as it was (:func:`fontra_hive.backend_git.untouched` asks)."""

    @staticmethod
    def alike(path: str, before: bytes | None, after: bytes | None) -> bool:
        return for_metrics(path, before) == for_metrics(path, after)


def for_metrics(path: str, data: bytes | None):
    """What *Update metrics* reads of a file: of ``font-data.json``, the
    axes and the sources; of a glyph, everything but its custom data, the
    custom data of its layers, and that of its sources (their metrics keys
    kept). Someone who changes another key of a reference's custom data (a
    status, a comment) changes nothing *Update metrics* read. None: absent,
    or not JSON (then compared as it is)."""
    if data is None:
        return None
    try:
        value = json.loads(data)
    except ValueError:
        return data
    if not isinstance(value, dict):
        return value
    if path == FONT_DATA:
        return {"axes": value.get("axes"), "sources": value.get("sources")}
    value = dict(value)
    value["customData"] = _keys_only(value.get("customData"))
    sources = value.get("sources")
    if isinstance(sources, list):
        value["sources"] = [
            {**source, "customData": _keys_only(source.get("customData"))}
            if isinstance(source, dict)
            else source
            for source in sources
        ]
    layers = value.get("layers")
    if isinstance(layers, dict):
        value["layers"] = {
            name: (layer.get("glyph") if isinstance(layer, dict) else layer)
            for name, layer in layers.items()
        }
    return value


def _keys_only(customData):
    if not isinstance(customData, dict):
        return None
    return customData.get(METRICS_KEYS)


# --- what is said of it -----------------------------------------------------------------

# How many glyph names the commit's trailer lists at most (as a restoration).
MAX_TRAILER_GLYPHS = 200


def _glyphs(n: int) -> str:
    return f"{n} glyph" + ("" if n == 1 else "s")


def result_sentence(n: int, report: Report) -> str:
    """What *Update metrics* did, in a sentence for the person."""
    if n:
        said = f"{_glyphs(n)} now {'follows its' if n == 1 else 'follow their'} metrics keys."
    else:
        said = "Every glyph already follows its metrics keys."
    refused = len({p["glyph"] for p in report.problems})
    if refused:
        said += (
            f" {_glyphs(refused)} {'has a key' if refused == 1 else 'have keys'} Hive cannot apply:"
            " they are left as they are."
        )
    return said


def commit_message(names: list[str], report: Report) -> str:
    """The commit of *Update metrics* for the whole font: its title, a line,
    and the ``Hive-Glyphs:`` trailer that the glyph history reads (not for a
    very long list: it then compares the trees)."""
    from .gitstore import glyphs_trailer

    lines = [f"Update metrics: {_glyphs(len(names))}", ""]
    lines.append("Side bearings and widths set from the metrics keys.")
    refused = len({p["glyph"] for p in report.problems})
    if refused:
        lines.append(f"{_glyphs(refused)} with keys Hive cannot apply: left as they were.")
    if len(names) <= MAX_TRAILER_GLYPHS:
        trailer = glyphs_trailer(names)
        if trailer:
            lines += ["", trailer]
    return "\n".join(lines) + "\n"


# --- writing the result -----------------------------------------------------------------


def rewrite_glyph(data: bytes, glyphName: str, layers: dict[str, tuple[float, float]]) -> bytes:
    """The file of a glyph with each layer of ``layers`` (``{layer: (dx,
    xAdvance)}``) moved by ``dx`` (the paths, the offsets of the components,
    the anchors) and given its advance: as Fontra writes it."""
    from fontra.backends.fontra import deserializeGlyph, serializeGlyph

    glyph = deserializeGlyph(data.decode("utf-8"), glyphName)
    for layerName, (dx, xAdvance) in layers.items():
        layer = glyph.layers.get(layerName)
        if layer is None:
            continue
        static = layer.glyph
        if dx:
            coordinates = static.path.coordinates
            for i in range(0, len(coordinates), 2):
                coordinates[i] += dx
            for component in static.components:
                component.transformation.translateX += dx
            for anchor in static.anchors:
                anchor.x += dx
        static.xAdvance = xAdvance
    return serializeGlyph(glyph, glyphName).encode("utf-8")


def glyph_changes(provider: StoreProvider, report: Report) -> dict[str, bytes]:
    """``{path: file}`` of the glyphs of ``report``, updated."""
    changes = {}
    for name, layers in report.changes.items():
        path = provider.paths[name]
        data = provider.store.read_file(provider.sha, path)
        new = rewrite_glyph(data, name, {c.layer: (c.dx, c.xAdvance) for c in layers})
        if new != data:
            changes[path] = new
    return changes


def compute(store, sha: str, names: list[str] | None = None) -> tuple[Report, "StoreProvider"]:
    """The report of a commit, for ``names`` or for every glyph that has a
    key. Synchronous: for a thread."""

    async def work():
        provider = StoreProvider(store, sha)
        asked = names if names is not None else provider.names_with_keys()
        report = await build_report(provider, [n for n in asked if provider.known(n)])
        return report, provider

    return asyncio.run(work())
