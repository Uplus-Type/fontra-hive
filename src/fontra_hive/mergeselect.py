"""What a selective merge (*Merge only…*, *Take from branch…*) takes: a
selection, resolved on the units a branch changed.

A **selection** is JSON, versioned, so that a preset can carry it as it is::

    {"version": 1,
     "include": [rule, ...],   # together ("and also")
     "exclude": [rule, ...],   # then taken out ("except")
     "add": [glyph name or unit, ...],     # then by hand
     "remove": [glyph name or unit, ...]}

A unit is a list (:mod:`fontra_hive.mergeunits`): ``["source", "A",
"Bold/foreground"]``, ``["pair", "kern", "A", "V"]``… A glyph name in
``add`` or ``remove`` stands for all of its units.

The rules (``type``):

- ``glyphSet``: ``{"name": "JIS 1", "glyphs": [names]}``. The project's
  glyph sets (``fontra.projectGlyphSets``) are addresses the browser reads;
  the server never fetches them: the browser sends the names, and the ones
  the font does not have are told (``unmatched``);
- ``unicode``: ``{"block": "CJK Unified Ideographs"}`` or ``{"ranges":
  "U+4E00..U+62FF, U+3400..U+4DBF"}``: the glyphs with a code point there;
- ``list``: ``{"text": "..."}``, a list pasted or read from a ``.txt``
  file (:func:`list_lines`, :func:`read_line`); a preset's file (R2d,
  session 3) adds ``"file": {"id", "name", "version", "sha256"}``. A
  glyph set of Fontra, read by the browser, comes with its ``"options"``
  (``dataFormat``, ``commentChars``, ``hasHeader``, ``glyphNameColumn``,
  ``codePointColumn``, ``codePointIsDecimal``): then the text is read as
  Fontra reads that glyph set (:func:`read_glyph_set`);
- ``pattern``: ``{"pattern": "uni4E*"}`` or ``{"pattern": "*.vert"}``: the
  names that begin or end so (one star, at the beginning or at the end;
  :data:`MAX_PATTERN_LENGTH` characters at most), compared by
  ``startswith`` / ``endswith``;
- ``status``: ``{"status": 4}``: the glyph sources with that status (not
  the whole glyph), one of the font's statuses;
- ``source``: ``{"source": "Bold"}``: the glyph sources of that source (a
  glyph source's name, its font source's name or identifier);
- ``author``: ``{"author": "ana"}``, ``period``: ``{"since": t, "until":
  t}`` (seconds): the glyphs someone changed on the branch, or changed
  last in that period;
- ``area``: ``{"area": "kerning"}`` (:data:`fontra_hive.mergeunits.AREAS`),
  with ``"of": "selectedGlyphs"`` for the kerning (the pairs whose two
  sides, glyphs or groups, are in the selection) and the glyph info (the
  rows of the glyphs in the selection);
- ``everything``.

The rules are resolved on a **catalog** of what the branch changed (built
by :mod:`fontra_hive.partialmerge`, sent by ``merge-preview``), never on
the trees: the browser resolves them the same way, with
``client/merge/mergeselect.js``, and a test checks the two agree. Pure
functions over JSON.

**What a selection may cost** (audit R2D-2, then its re-check): the rules
are simple on purpose, so that none can cost much. A name pattern is a
beginning or an end, compared as text (no regular expression); a status,
a source, an author rule names one; a selection has at most
:data:`MAX_RULES` rules (``include`` and ``exclude`` together). Any other
form is refused (:func:`rule_problem`, :class:`SelectionError`, 422). A
range of code points is resolved by looking up the font's code points that
fall in it (the cmap, sorted: a bisection), never by walking the range,
and the ranges of a list or a Unicode rule are merged before their glyphs
are named; so the cost follows the font, not the ranges. A selection is at
most :data:`MAX_ENTRIES` entries (lines' words, glyph names, ranges, units
by hand), :data:`MAX_RANGES` ranges, and a merge at most
:data:`MAX_GROUPS` groups of conflicts (``resolveGroups``), counted
together before anything is resolved (:func:`check_size`): beyond,
:class:`SelectionTooLarge`, a sentence (422).

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_left, bisect_right
from importlib import resources

SELECTION_VERSION = 1
CATALOG_VERSION = 1

# A list, pasted or a linked file.
MAX_LIST_BYTES = 1_000_000
MAX_LIST_LINES = 100_000
# How many lines that matched nothing are named (all are counted).
MAX_UNMATCHED_SAID = 50
# The budget of a selection (with a merge's groups of conflicts): beyond,
# SelectionTooLarge (422), before anything is resolved.
MAX_ENTRIES = 100_000
MAX_RANGES = 10_000
MAX_GROUPS = 100
# The rules of a selection, "include" and "exclude" together.
MAX_RULES = 20
# A name pattern: one star, at the beginning or at the end.
MAX_PATTERN_LENGTH = 64
# A source's or an author's name.
MAX_NAME_LENGTH = 256

GLYPH_RULES = ("glyphSet", "unicode", "list", "pattern", "author", "period")
UNIT_RULES = ("status", "source", "area", "everything")
RULES = GLYPH_RULES + UNIT_RULES
SELECTED_GLYPHS = "selectedGlyphs"
OF_SELECTED_GLYPHS_AREAS = ("kerning", "glyphInfo")


class SelectionError(ValueError):
    """A selection that cannot be read: said to the person (422)."""


class SelectionTooLarge(SelectionError):
    """A selection beyond the budget (:func:`check_size`)."""


# --- the Unicode blocks, shared with the browser -------------------------------------

_BLOCKS: list | None = None


def unicode_blocks() -> list:
    """``[[first, last, name], ...]``: ``client/merge/unicode-blocks.json``,
    the browser's table too."""
    global _BLOCKS
    if _BLOCKS is None:
        data = resources.files("fontra_hive").joinpath("client", "merge", "unicode-blocks.json")
        _BLOCKS = json.loads(data.read_text(encoding="utf-8"))
    return _BLOCKS


# --- text: the same in the browser ----------------------------------------------------

# Spaces and separators, spelled out (Python's \s and JavaScript's differ).
_SPACE = " \t\r 　﻿"
_SEPARATORS = re.compile("[ \t 　,;]+")
_INLINE_COMMENT = re.compile("[ \t 　]#.*$")
_CODE_POINT = re.compile(r"^[Uu]\+([0-9A-Fa-f]{1,6})(?:\.\.[Uu]\+([0-9A-Fa-f]{1,6}))?$")
_MAX_CODE_POINT = 0x10FFFF
# Fontra's glyph sets (fontra-core/src/parse-glyphset.js): a table's cells
# are separated by tabs, commas or semicolons; its code point column is hex,
# with or without "U+" or "0x".
_ROW = re.compile("[\t,;]")
_HEX = re.compile(r"^0[xX]([0-9A-Fa-f]{1,6})$")
_BARE_HEX = re.compile(r"^[0-9A-Fa-f]{4,6}$")
# The code point Fontra reads in a name (glyph-data.js,
# getCodePointFromGlyphName), its glyph data aside.
_UNI_NAME = re.compile(r"^uni([0-9A-F]{4,5})$")
_U_NAME = re.compile(r"^u([0-9A-F]{5,6})$")
_ASCII = re.compile(r"^[\x00-\x7f]*$")
_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?")


def _strip(text: str) -> str:
    return text.strip(_SPACE)


def parse_code_points(token: str) -> tuple[int, int] | None:
    """``U+4E00`` -> ``(0x4E00, 0x4E00)``, ``U+4E00..U+62FF`` -> the range;
    None for anything else."""
    match = _CODE_POINT.match(token)
    if match is None:
        return None
    first = int(match.group(1), 16)
    last = int(match.group(2), 16) if match.group(2) else first
    if first > last or last > _MAX_CODE_POINT:
        return None
    return first, last


def parse_ranges(text: str) -> list[tuple[int, int]]:
    """``"U+4E00..U+62FF, U+3400"`` -> ranges; :class:`SelectionError` for a
    part that is not one."""
    ranges = []
    for token in _SEPARATORS.split(_strip(text or "")):
        if not token:
            continue
        found = parse_code_points(token)
        if found is None:
            raise SelectionError(f"Not a code point or a range: {token}")
        ranges.append(found)
    return ranges


def count_lines(text: str) -> int:
    """The lines of a text as an editor counts them: a last line break
    does not open one more (hive-api counts a preset's file the same way)."""
    if not text:
        return 0
    return text.count("\n") + (0 if text.endswith("\n") else 1)


def _list_limits(text) -> None:
    if not isinstance(text, str):
        raise SelectionError("A list is text.")
    if len(text.encode("utf-8")) > MAX_LIST_BYTES:
        raise SelectionError("A list is 1 MB at most.")
    if count_lines(text) > MAX_LIST_LINES:
        raise SelectionError("A list is 100,000 lines at most.")


def list_lines(text: str) -> list[tuple[int, str]]:
    """The entries of a list: ``(line number, text)``, without comments
    and blank lines. :class:`SelectionError` beyond the limits."""
    _list_limits(text)
    lines = text.split("\n")
    entries = []
    for number, line in enumerate(lines, 1):
        line = _strip(line)
        if not line or line.startswith("#"):
            continue
        line = _strip(_INLINE_COMMENT.sub("", line))
        if line:
            entries.append((number, line))
    return entries


# --- the catalog ------------------------------------------------------------------------


class _Font:
    """What the rules read from a catalog, indexed once."""

    def __init__(self, catalog: dict):
        if not isinstance(catalog, dict) or catalog.get("version") != CATALOG_VERSION:
            raise SelectionError("This preview is from another version of Hive: look again.")
        self.glyphMap: dict[str, list[int]] = catalog.get("glyphMap") or {}
        self.glyphs: dict[str, dict] = catalog.get("glyphs") or {}
        self.units = [(tuple(u["key"]), u) for u in catalog.get("units") or []]
        self.groups: dict = catalog.get("groups") or {}
        self.fontSources: dict = catalog.get("fontSources") or {}
        self.featureGlyphs: list[str] = catalog.get("featureGlyphs") or []
        # Every glyph name the rules may meet: the branch's, those it deleted.
        self.names = sorted(set(self.glyphMap) | set(self.glyphs))
        self.byGlyph: dict[str, list[tuple]] = {}
        for key, record in self.units:
            glyph = record.get("glyph")
            if glyph is not None:
                self.byGlyph.setdefault(glyph, []).append(key)
        self._cmap: dict[int, str] | None = None
        self._codes: list[int] | None = None

    @property
    def cmap(self) -> dict[int, str]:
        """``{code point: glyph}``, the first glyph by name (code point
        order, as everywhere here and in the browser) when two share."""
        if self._cmap is None:
            cmap: dict[int, str] = {}
            for name in sorted(self.glyphMap):
                for cp in self.glyphMap[name] or []:
                    cmap.setdefault(cp, name)
            self._cmap = cmap
        return self._cmap

    @property
    def codes(self) -> list[int]:
        """The cmap's code points, sorted: a range is looked up in it."""
        if self._codes is None:
            self._codes = sorted(self.cmap)
        return self._codes

    def in_range(self, lo: int, hi: int) -> list[str]:
        """The glyphs of the code points from ``lo`` to ``hi``, in code point
        order (as walking the range would give them)."""
        codes = self.codes
        cmap = self.cmap
        return [cmap[cp] for cp in codes[bisect_left(codes, lo) : bisect_right(codes, hi)]]

    def has_range(self, lo: int, hi: int) -> bool:
        codes = self.codes
        i = bisect_left(codes, lo)
        return i < len(codes) and codes[i] <= hi

    def code_points(self, name: str) -> list[int]:
        if name in self.glyphMap:
            return self.glyphMap[name] or []
        return (self.glyphs.get(name) or {}).get("codePoints") or []


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and _NUMBER.fullmatch(value):
        return float(value) if "." in value else int(value)
    return None


# --- one rule -------------------------------------------------------------------------


def name_code_point(name: str) -> int | None:
    """The code point Fontra reads in a glyph name: ``uni4E00``, ``u1F600``
    (getCodePointFromGlyphName, without its table of glyph data)."""
    match = _UNI_NAME.match(name) or _U_NAME.match(name)
    if match is None:
        return None
    cp = int(match.group(1), 16)
    return cp if cp <= _MAX_CODE_POINT else None


def _cell_code_points(token: str, *, bare: bool) -> tuple[int, int] | None:
    """``U+4E00`` or a range, ``0x4E00``, and with ``bare`` four to six hex
    digits (a code point column of Fontra's tables): ``(first, last)``.
    None: not a code point."""
    found = parse_code_points(token)
    if found is not None:
        return found
    match = _HEX.match(token)
    if match is None and bare:
        match = _BARE_HEX.match(token)
        value = int(token, 16) if match else None
    else:
        value = int(match.group(1), 16) if match else None
    if value is None or value > _MAX_CODE_POINT:
        return None
    return value, value


def _mapped(cps, font: _Font) -> list[str]:
    cmap = font.cmap
    return [cmap[cp] for cp in cps if cp in cmap]


def _merged(spans) -> list[tuple[int, int]]:
    """Ranges of code points, sorted and merged where they overlap or touch."""
    merged: list[list[int]] = []
    for lo, hi in sorted(spans):
        if merged and lo <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return [(lo, hi) for lo, hi in merged]


def _word(token: str, font: _Font, *, alone: bool) -> list[str]:
    """A glyph name of the font; else the code point Fontra reads in a name
    (nothing more, even if no glyph has it); else characters, each giving
    its glyph by the cmap: a line of one word (§3 B.2: « 永東國 »), one
    character, or a word that is not ASCII (a glyph name is)."""
    if token in font.glyphMap:
        return [token]
    cp = name_code_point(token)
    if cp is not None:
        return _mapped((cp,), font)
    if alone or len(token) == 1 or not _ASCII.match(token):
        return _mapped((ord(ch) for ch in token), font)
    return []


def _entries(line: str, font: _Font) -> list[tuple[str, list[str], list[tuple[int, int]]]]:
    """One entry of a list, as :func:`read_line` says, its glyphs given as
    names, or as ranges of code points (``spans``) whose glyphs are named
    once all the list's ranges are merged."""
    if line in font.glyphMap:
        return [(line, [line], [])]
    tokens = [t for t in _SEPARATORS.split(line) if t]
    if len(tokens) == 1:
        cps = _cell_code_points(tokens[0], bare=True)
        if cps is not None:
            return [(line, [], [cps])]
        return [(line, _word(tokens[0], font, alone=True), [])]
    if _ROW.search(line) or any(_cell_code_points(t, bare=False) is not None for t in tokens):
        cells = [
            (t, None if t in font.glyphMap else _cell_code_points(t, bare=True)) for t in tokens
        ]
        spans = [cps for _t, cps in cells if cps is not None]
        if any(font.has_range(lo, hi) for lo, hi in spans):
            return [(line, [], spans)]
        found = [n for t, cps in cells if cps is None for n in _word(t, font, alone=False)]
        return [(line, found, [])]
    return [(t, _word(t, font, alone=False), []) for t in tokens]


def read_line(line: str, font: _Font) -> list[tuple[str, list[str]]]:
    """One entry of a list (:func:`list_lines`): ``[(what is said when it
    matches nothing, its glyphs)]``. The same in mergeselect.js.

    - the line is a glyph name of the font: that glyph;
    - one word: a code point (``U+4E00``, ``U+4E00..U+62FF``, ``0x4E00``,
      or four to six hex digits: a column of code points), else as
      :func:`_word` says;
    - a row of Fontra's tables (cells separated by tabs, commas or
      semicolons, or a cell that is ``U+…`` or ``0x…``): one glyph, by its
      code point first, as Fontra does, else by its name;
    - else names separated by spaces (Fontra's "glyph names" format): each
      an entry of its own."""
    return [
        (entry, names + [n for lo, hi in spans for n in font.in_range(lo, hi)])
        for entry, names, spans in _entries(line, font)
    ]


# --- a glyph set of Fontra, with its options ------------------------------------------

GLYPH_SET_FORMATS = ("glyph-names", "tsv/csv")
# JavaScript's whitespace (\s, String.trim, parseInt), the same here and in
# mergeselect.js.
_JS_SPACE = (
    "\t\n\x0b\x0c\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006"
    "\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)
_JS_SPACES = re.compile(f"[{_JS_SPACE}]+")
_LINE_BREAK = re.compile(r"\r?\n")
_LEADING_INT = re.compile(f"[{_JS_SPACE}]*([+-]?)(0[xX])?([0-9A-Fa-f]*)")


def _js_trim(text: str) -> str:
    return text.strip(_JS_SPACE)


def js_parse_int(value, radix: int | None = None) -> int | None:
    """JavaScript's ``parseInt`` (None for NaN), for a string or a number
    (a number: truncated): Fontra reads a glyph set's columns and code
    points with it."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if value == value and abs(value) != float("inf") else None
    if not isinstance(value, str):
        return None
    match = _LEADING_INT.match(value)
    sign, prefix, digits = match.groups()
    if prefix and radix in (None, 16):
        base = 16
    else:
        base = radix or 10
        if prefix:  # "0x" read in base 10: the "0" alone
            digits = "0"
    allowed = "0123456789abcdef"[:base]
    end = 0
    while end < len(digits) and digits[end].lower() in allowed:
        end += 1
    if end == 0:
        return None
    number = int(digits[:end], base)
    return -number if sign == "-" else number


def _column(value) -> int | None:
    """A column: its index (a number, or a string that starts with one),
    else None (a name, read in the header)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    return js_parse_int(value)


def glyph_set_options(rule: dict) -> dict | None:
    """The options of a list read as a glyph set of Fontra, checked; None:
    a list."""
    options = rule.get("options")
    if options is None:
        return None
    if not isinstance(options, dict):
        raise SelectionError("A glyph set's options are an object.")
    dataFormat = options.get("dataFormat") or "glyph-names"
    if dataFormat not in GLYPH_SET_FORMATS:
        raise SelectionError("Unknown glyph set format.")
    comments = options.get("commentChars")
    return {
        "dataFormat": dataFormat,
        "commentChars": comments if isinstance(comments, str) else "",
        "hasHeader": options.get("hasHeader") is True,
        "glyphNameColumn": options.get("glyphNameColumn"),
        "codePointColumn": options.get("codePointColumn"),
        "codePointIsDecimal": options.get("codePointIsDecimal") is True,
    }


def _strip_comments(line: str, chars: str) -> str:
    for ch in chars:
        index = line.find(ch)
        if index >= 0:
            line = line[:index]
    return line


def _row_separator(lines: list[str]) -> str:
    tabs = commas = semicolons = 0
    for line in lines[:200]:
        tabs += line.count("\t")
        commas += line.count(",")
        semicolons += line.count(";")
    if tabs > commas and tabs > semicolons:
        return "\t"
    return "," if commas > semicolons else ";"


def _cell(row: list[str], index: int | None) -> str:
    return row[index] if index is not None and 0 <= index < len(row) else ""


def _hex_code_point(cell: str) -> int | None:
    if cell.startswith("U+") or cell.startswith("0x"):
        cell = cell[2:]
    return js_parse_int(cell, 16)


def read_glyph_set(text: str, options: dict) -> list[tuple[str, str, int | None]]:
    """A glyph set as Fontra reads it (fontra-core/src/parse-glyphset.js),
    with its options (:func:`glyph_set_options`): ``[(what is said when it
    matches nothing, glyph name, code point)]``. A header is not an entry.
    The same in mergeselect.js."""
    _list_limits(text)
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = _LINE_BREAK.split(text)
    comments = options["commentChars"]
    entries: list[tuple[str, str, int | None]] = []
    if options["dataFormat"] == "glyph-names":
        for line in lines:
            line = _js_trim(_strip_comments(line, comments))
            if line:
                entries.extend((name, name, None) for name in _JS_SPACES.split(line) if name)
        return entries
    separator = _row_separator(lines)
    nameColumn = _column(options["glyphNameColumn"])
    codePointColumn = _column(options["codePointColumn"])
    header = None
    if not options["hasHeader"] and nameColumn is None and codePointColumn is None:
        raise SelectionError(
            "Without a header, a glyph set's name and code point columns are numbers, from 0."
        )
    for line in lines:
        line = _strip_comments(line, comments)
        row = [_js_trim(cell) for cell in line.split(separator)]
        if header is None and options["hasHeader"]:
            header = row
            for key in ("glyphNameColumn", "codePointColumn"):
                wanted = options[key]
                if not isinstance(wanted, str) or not wanted:
                    continue
                if (nameColumn if key == "glyphNameColumn" else codePointColumn) is not None:
                    continue
                if wanted not in header:
                    raise SelectionError(f"The glyph set's header has no column {wanted}.")
                if key == "glyphNameColumn":
                    nameColumn = header.index(wanted)
                else:
                    codePointColumn = header.index(wanted)
            continue
        name = _cell(row, nameColumn)
        cell = _cell(row, codePointColumn)
        codePoint = None
        if cell:
            if options["codePointIsDecimal"]:
                codePoint = js_parse_int(cell)
            else:
                codePoint = _hex_code_point(cell)
        if not name and not codePoint:
            continue
        entries.append((_js_trim(line), name, codePoint or None))
    return entries


def glyph_set_glyph(name: str, codePoint: int | None, font: "_Font") -> str | None:
    """The font's glyph for an entry of a glyph set, as Fontra's overview
    finds it: by its code point (given, else read in the name), the font's
    glyph for that character, else none (Fontra shows a glyph of its own);
    without one, by its name."""
    if not codePoint and name:
        codePoint = name_code_point(name)
    if codePoint:
        return font.cmap.get(codePoint)
    return name if name in font.glyphMap else None


def _match_list(rule: dict, font: _Font):
    names: set[str] = set()
    unmatched: list[str] = []
    count = 0
    text = rule.get("text")
    options = glyph_set_options(rule)
    if options is not None:
        for entry, name, codePoint in read_glyph_set("" if text is None else text, options):
            found = glyph_set_glyph(name, codePoint, font)
            if found is not None:
                names.add(found)
            else:
                count += 1
                if len(unmatched) < MAX_UNMATCHED_SAID:
                    unmatched.append(entry)
        return names, {"count": count, "entries": unmatched}
    spans: list[tuple[int, int]] = []
    for _line, line in list_lines("" if text is None else text):
        for entry, found, ranges in _entries(line, font):
            if found:
                names.update(found)
            elif ranges and any(font.has_range(lo, hi) for lo, hi in ranges):
                spans.extend(ranges)
            else:
                count += 1
                if len(unmatched) < MAX_UNMATCHED_SAID:
                    unmatched.append(entry)
    # The ranges merged first: each code point of the font looked at once.
    for lo, hi in _merged(spans):
        names.update(font.in_range(lo, hi))
    return names, {"count": count, "entries": unmatched}


def _glyph_rule(rule: dict, font: _Font):
    """``(glyph names, unmatched or None)`` of a glyph rule."""
    kind = rule.get("type")
    if kind == "glyphSet":
        listed = rule.get("glyphs")
        if not isinstance(listed, list) or not all(isinstance(n, str) for n in listed):
            raise SelectionError("A glyph set comes with its glyph names.")
        names = {n for n in listed if n in font.glyphMap or n in font.glyphs}
        missing = [n for n in listed if n not in names]
        return names, {"count": len(missing), "entries": missing[:MAX_UNMATCHED_SAID]}
    if kind == "unicode":
        if rule.get("block") is not None:
            ranges = [(b[0], b[1]) for b in unicode_blocks() if b[2] == rule.get("block")]
            if not ranges:
                raise SelectionError(f"No Unicode block called {rule.get('block')}.")
        else:
            ranges = parse_ranges(rule.get("ranges") or "")
        # Merged and sorted: each code point of each glyph found by bisection.
        merged = _merged(ranges)
        starts = [lo for lo, _hi in merged]

        def inside(cp):
            i = bisect_right(starts, cp) - 1
            return i >= 0 and cp <= merged[i][1]

        names = {name for name in font.names if any(inside(cp) for cp in font.code_points(name))}
        return names, None
    if kind == "list":
        return _match_list(rule, font)
    if kind == "pattern":
        pattern = rule["pattern"]
        if pattern.endswith("*"):
            prefix = pattern[:-1]
            return {n for n in font.names if n.startswith(prefix)}, None
        suffix = pattern[1:]
        return {n for n in font.names if n.endswith(suffix)}, None
    if kind == "author":
        wanted = rule["author"].lower()
        return {
            name
            for name, glyph in font.glyphs.items()
            if any(isinstance(a, str) and a.lower() == wanted for a in glyph.get("authors") or [])
        }, None
    if kind == "period":
        since, until = _number(rule.get("since")), _number(rule.get("until"))
        names = set()
        for name, glyph in font.glyphs.items():
            time = glyph.get("time")
            if time is None:
                continue
            if since is not None and time < since:
                continue
            if until is not None and time > until:
                continue
            names.add(name)
        return names, None
    raise SelectionError(f"No rule called {kind!r}.")


def _source_matches(rule: dict, glyph: dict, key: str, font: _Font) -> bool:
    source = (glyph.get("sources") or {}).get(key) or {}
    if rule.get("type") == "status":
        status = _number(source.get("status"))
        return status is not None and status == rule["status"]
    base = source.get("locationBase")
    fontSource = font.fontSources.get(base) or {} if base else {}
    return rule["source"] in (source.get("name"), base, fontSource.get("name"))


def _unit_rule(rule: dict, key: tuple, record: dict, font: _Font) -> bool:
    kind = rule.get("type")
    if kind == "everything":
        return True
    if kind == "area":
        return record.get("area") == rule.get("area")
    if kind in ("status", "source"):
        if key[0] != "source":
            return False
        glyph = font.glyphs.get(key[1]) or {}
        return _source_matches(rule, glyph, key[2], font)
    return False


def _side_in(font: _Font, kernType: str, side: str, name: str, glyphs: set) -> bool:
    """A side of a pair: a group is ``@name`` (Fontra's notation:
    core/kernutils.py, backends/fontra.py), anything else a glyph, even a
    name that is also a group's."""
    if name.startswith("@"):
        group = ((font.groups.get(kernType) or {}).get(side) or {}).get(name[1:])
        if group is not None:
            return bool(group) and all(m in glyphs for m in group)
    return name in glyphs


def _of_selected(rule: dict, key: tuple, record: dict, font: _Font, glyphs: set) -> bool:
    area = rule.get("area")
    if record.get("area") != area:
        return False
    if area == "glyphInfo":
        return key[0] == "info" and key[1] in glyphs
    if key[0] == "pair":
        return _side_in(font, key[1], "1", key[2], glyphs) and _side_in(
            font, key[1], "2", key[3], glyphs
        )
    if key[0] == "group":
        members = ((font.groups.get(key[1]) or {}).get(key[2]) or {}).get(key[3]) or []
        return bool(members) and all(m in glyphs for m in members)
    return False


PATTERN_FORM = (
    "A name pattern is a beginning or an end, with one star: uni4E* or *.vert"
    f" ({MAX_PATTERN_LENGTH} characters at most)."
)
STATUS_FORM = "A status rule takes one status of the font."
SOURCE_FORM = "A source rule takes one source of the font."
AUTHOR_FORM = "An author rule takes one person who changed the branch."


def _is_integer(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value == value
        and abs(value) != float("inf")
        and float(value).is_integer()
    )


def _one_name(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= MAX_NAME_LENGTH


def rule_problem(rule) -> str | None:
    """What is wrong with the form of one rule, in a sentence (None: a rule
    Hive reads). The same in mergeselect.js. A pattern, a status, a source,
    an author take one value, in one form: nothing else is read."""
    if not isinstance(rule, dict) or rule.get("type") not in RULES:
        return f"No rule called {rule.get('type') if isinstance(rule, dict) else rule!r}."
    kind = rule["type"]
    if kind == "area" and rule.get("of") not in (None, SELECTED_GLYPHS):
        return "An area is taken whole, or for the selected glyphs."
    if rule.get("of") == SELECTED_GLYPHS and rule.get("area") not in OF_SELECTED_GLYPHS_AREAS:
        return "Only the kerning and the glyph info go with the selected glyphs."
    forms = {
        "pattern": PATTERN_FORM,
        "status": STATUS_FORM,
        "source": SOURCE_FORM,
        "author": AUTHOR_FORM,
    }
    if kind not in forms:
        return None
    # One key beside the type, named as the rule: {"type": "status", "status": 4}.
    if set(rule) != {"type", kind}:
        return forms[kind]
    value = rule[kind]
    if kind == "pattern":
        ok = (
            isinstance(value, str)
            and 2 <= len(value) <= MAX_PATTERN_LENGTH
            and value.count("*") == 1
            and (value.startswith("*") or value.endswith("*"))
        )
    elif kind == "status":
        ok = _is_integer(value) and 0 <= value <= 1000
    else:
        ok = _one_name(value)
    return None if ok else forms[kind]


def _check(selection) -> dict:
    if not isinstance(selection, dict):
        raise SelectionError("A selection is an object.")
    if selection.get("version", SELECTION_VERSION) != SELECTION_VERSION:
        raise SelectionError("This selection is from another version of Hive.")
    for part in ("include", "exclude", "add", "remove"):
        if not isinstance(selection.get(part, []), list):
            raise SelectionError(f"{part}: a list.")
    _check_rules(selection)
    for part in ("include", "exclude"):
        for rule in selection.get(part, []):
            problem = rule_problem(rule)
            if problem:
                raise SelectionError(problem)
    return selection


def _check_rules(selection) -> None:
    """:class:`SelectionTooLarge` beyond :data:`MAX_RULES` rules."""
    if not isinstance(selection, dict):
        return
    n = sum(
        len(selection.get(part)) if isinstance(selection.get(part), list) else 0
        for part in ("include", "exclude")
    )
    if n > MAX_RULES:
        raise SelectionTooLarge(
            f"This selection has too many rules: {n:,} ({MAX_RULES} at most)."
            " Use a list or a glyph set for many names."
        )


def _rule_size(rule) -> tuple[int, int]:
    """``(entries, ranges)`` of one rule, read without the font."""
    if not isinstance(rule, dict):
        return 0, 0
    kind = rule.get("type")
    if kind == "list":
        text = rule.get("text")
        if not isinstance(text, str):
            return 0, 0  # resolve() says why
        if glyph_set_options(rule) is not None:
            _list_limits(text)
            return count_lines(text), 0
        entries = ranges = 0
        for _number, line in list_lines(text):
            for token in _SEPARATORS.split(line):
                if token:
                    entries += 1
                    if ".." in token:
                        ranges += 1
        return entries, ranges
    if kind == "unicode":
        if rule.get("block") is not None:
            return 1, 1
        text = rule.get("ranges")
        n = len([t for t in _SEPARATORS.split(_strip(text)) if t]) if isinstance(text, str) else 0
        return n, n
    if kind == "glyphSet":
        listed = rule.get("glyphs")
        return (len(listed) if isinstance(listed, list) else 0), 0
    return 1, 0


def check_size(selection, groups=()) -> None:
    """:class:`SelectionTooLarge` when a selection (with ``groups``, the
    rules of a merge's ``resolveGroups``) is beyond the budget: its rules,
    its entries, its ranges of code points, its groups, counted on the text
    alone, before anything is resolved."""
    _check_rules(selection)
    rules = []
    byHand = 0
    if isinstance(selection, dict):
        for part in ("include", "exclude"):
            listed = selection.get(part)
            if isinstance(listed, list):
                rules.extend(listed)
        for part in ("add", "remove"):
            listed = selection.get(part)
            if isinstance(listed, list):
                byHand += len(listed)
    groups = list(groups or [])
    if len(groups) > MAX_GROUPS:
        raise SelectionTooLarge(
            f"This selection is too large: {len(groups):,} groups of conflicts"
            f" ({MAX_GROUPS:,} at most). Choose a side for fewer groups, or everywhere."
        )
    rules.extend(groups)
    entries, ranges = byHand, 0
    for rule in rules:
        e, r = _rule_size(rule)
        entries, ranges = entries + e, ranges + r
    if ranges > MAX_RANGES:
        raise SelectionTooLarge(
            f"This selection is too large: {ranges:,} ranges of code points"
            f" ({MAX_RANGES:,} at most). Use a Unicode block, or fewer and wider ranges."
        )
    if entries > MAX_ENTRIES:
        raise SelectionTooLarge(
            f"This selection is too large: {entries:,} entries"
            f" ({MAX_ENTRIES:,} at most). Split it, or use a Unicode block or a glyph set."
        )


def _by_hand(entries, font: _Font):
    """``(glyph names, units)`` of ``add`` or ``remove``."""
    names: set[str] = set()
    units: set[tuple] = set()
    for entry in entries:
        if isinstance(entry, str):
            names.add(entry)
        elif isinstance(entry, list):
            units.add(tuple(entry))
        else:
            raise SelectionError("By hand: glyph names or units.")
    return names, units


# --- the selection ----------------------------------------------------------------------


def font_of(catalog: dict) -> _Font:
    """A catalog indexed once, for several :func:`resolve` on it (the groups
    of conflicts of one merge)."""
    return _Font(catalog)


def resolve(selection, catalog) -> dict:
    """The units a selection takes among those the branch changed (in the
    catalog's order), the glyphs it names (``glyphs``: the selection's
    glyphs, changed or not, sorted), and what matched nothing
    (``unmatched``: per rule, ``{"part", "index", "count", "entries"}``)."""
    selection = _check(selection)
    check_size(selection)
    font = catalog if isinstance(catalog, _Font) else _Font(catalog)
    unmatched = []

    def sides(part: str):
        glyphNames: set[str] = set()
        unitRules, ofSelected = [], []
        for index, rule in enumerate(selection.get(part, [])):
            kind = rule.get("type")
            if kind in GLYPH_RULES:
                names, missing = _glyph_rule(rule, font)
                glyphNames |= names
                if missing is not None and missing["count"]:
                    unmatched.append(dict(missing, part=part, index=index))
            elif rule.get("of") == SELECTED_GLYPHS:
                ofSelected.append(rule)
            else:
                unitRules.append(rule)
        return glyphNames, unitRules, ofSelected

    incGlyphs, incRules, incOf = sides("include")
    excGlyphs, excRules, excOf = sides("exclude")
    addGlyphs, addUnits = _by_hand(selection.get("add", []), font)
    removeGlyphs, removeUnits = _by_hand(selection.get("remove", []), font)

    def first_pass(key, record) -> tuple[bool, bool]:
        glyph = record.get("glyph")
        inc = (glyph is not None and glyph in incGlyphs and key[0] != "info") or any(
            _unit_rule(r, key, record, font) for r in incRules
        )
        exc = (glyph is not None and glyph in excGlyphs and key[0] != "info") or any(
            _unit_rule(r, key, record, font) for r in excRules
        )
        return inc, exc

    def by_hand(key, record, names, units) -> bool:
        glyph = record.get("glyph")
        return key in units or (glyph is not None and glyph in names and key[0] != "info")

    def chosen(inc, exc, key, record) -> bool:
        if by_hand(key, record, removeGlyphs, removeUnits):
            return False
        return (inc and not exc) or by_hand(key, record, addGlyphs, addUnits)

    passes = [(key, record, *first_pass(key, record)) for key, record in font.units]
    # The selection's glyphs: named by its glyph rules, or with a glyph
    # unit taken (a source by its status).
    glyphs = ((incGlyphs - excGlyphs) | addGlyphs) - removeGlyphs
    for key, record, inc, exc in passes:
        if key[0] in ("glyph", "source") and chosen(inc, exc, key, record):
            glyphs.add(key[1])

    taken = []
    for key, record, inc, exc in passes:
        if incOf and not inc:
            inc = any(_of_selected(r, key, record, font, glyphs) for r in incOf)
        if excOf and not exc:
            exc = any(_of_selected(r, key, record, font, glyphs) for r in excOf)
        if chosen(inc, exc, key, record):
            taken.append(list(key))
    return {"units": taken, "glyphs": sorted(glyphs), "unmatched": unmatched}


# --- what travels together -----------------------------------------------------------------


def dependencies(units, catalog: dict) -> dict:
    """What a choice of units brings along, and what it should look at.

    ``added``: units added because the font would be wrong without them: a
    glyph made or deleted on the branch travels whole (its file, its row of
    ``glyph-info.csv``, so its ``glyphMap`` entry), a renamed one with its
    old name, a glyph with the background images it uses.

    ``signalled``: ``components`` (selected glyphs that use components the
    branch changed and that are not selected), ``usedOnTarget`` (selected
    glyphs that glyphs of the branch merged into use as components, with
    their number), ``features`` (``features.txt`` taken, naming glyphs the
    target will not have).

    What would not hold together (the sources, the kerning's columns) is
    checked on the result by the server (``partialmerge.blocking``)."""
    font = _Font(catalog)
    chosen = {tuple(u) for u in units}
    known = {key for key, _ in font.units}
    added: list[tuple] = []

    def add(key):
        if key in known and key not in chosen:
            chosen.add(key)
            added.append(key)

    def glyph_units(name):
        return font.byGlyph.get(name, [])

    # A glyph made, deleted or renamed: whole, with its row (and the other
    # name). Repeated until nothing more comes: a renamed glyph's other
    # name may itself be part of a rename.
    changed = True
    while changed:
        changed = False
        for name, glyph in font.glyphs.items():
            whole = glyph.get("change") in ("created", "deleted")
            mine = glyph_units(name)
            if not any(k in chosen for k in mine):
                continue
            before = len(chosen)
            if whole:
                for key in mine:
                    add(key)
            renamed = glyph.get("renamed")
            if renamed:
                for key in glyph_units(renamed):
                    add(key)
            for path in glyph.get("images") or []:
                add(("file", path))
            changed = changed or len(chosen) != before

    selectedGlyphs = {k[1] for k in chosen if k[0] in ("glyph", "source")}
    changedGlyphs = {
        name for name in font.glyphs if any(k[0] in ("glyph", "source") for k in glyph_units(name))
    }
    usingComponents = []
    components: set[str] = set()
    for name in sorted(selectedGlyphs):
        left = [
            c
            for c in (font.glyphs.get(name) or {}).get("components") or []
            if c in changedGlyphs and c not in selectedGlyphs
        ]
        if left:
            usingComponents.append(name)
            components.update(left)
    usedOnTarget = sorted(
        (
            {"glyph": name, "count": (font.glyphs.get(name) or {}).get("usedBy") or 0}
            for name in selectedGlyphs
            if (font.glyphs.get(name) or {}).get("usedBy")
        ),
        key=lambda item: (-item["count"], item["glyph"]),
    )
    features: list[str] = []
    if ("file", "features.txt") in chosen:
        created = {
            k[1]
            for k in chosen
            if k[0] == "glyph" and (font.glyphs.get(k[1]) or {}).get("change") == "created"
        }
        features = sorted(n for n in font.featureGlyphs if n not in created)
    return {
        "added": [list(k) for k in added],
        "signalled": {
            "components": {"glyphs": usingComponents, "components": sorted(components)},
            "usedOnTarget": usedOnTarget,
            "features": features,
        },
    }


def counts(units, catalog: dict) -> dict:
    """``{"glyphs": n, "changedGlyphs": n, "areas": {area: n}}``: what a
    choice of units holds, for its sentence."""
    font = _Font(catalog)
    chosen = {tuple(u) for u in units}
    areas: dict[str, int] = {}
    glyphs: set[str] = set()
    for key, record in font.units:
        if key in chosen:
            areas[record["area"]] = areas.get(record["area"], 0) + 1
            if key[0] in ("glyph", "source"):
                glyphs.add(key[1])
    changedGlyphs = {k[1] for k, _ in font.units if k[0] in ("glyph", "source")}
    return {"glyphs": len(glyphs), "changedGlyphs": len(changedGlyphs), "areas": areas}


# --- in words ------------------------------------------------------------------------------

AREA_WORDS = {
    "glyphs": "glyphs",
    "fontInfo": "font info",
    "axesAndSources": "axes and sources",
    "features": "features",
    "statusDefinitions": "development status",
    "kerning": "kerning",
    "pluginData": "plug-in data",
    "glyphInfo": "glyph info",
    "other": "other files",
}


def _rule_words(rule: dict) -> str:
    kind = rule.get("type")
    if kind == "glyphSet":
        return f"glyph set {rule.get('name') or 'without a name'}"
    if kind == "unicode":
        return rule.get("block") or (rule.get("ranges") or "").strip()
    if kind == "list":
        lines = len(list_lines(rule.get("text", "")))
        file = rule.get("file")
        if isinstance(file, dict) and isinstance(file.get("name"), str):
            return f"the list {file['name']} ({lines} lines)"
        return f"a list of {lines} lines"
    if kind == "pattern":
        pattern = rule.get("pattern") or ""
        if pattern.endswith("*"):
            return f"names beginning with {pattern[:-1]}"
        return f"names ending with {pattern[1:]}"
    if kind == "status":
        status = rule.get("status")
        return f"sources with status {int(status) if _is_integer(status) else status}"
    if kind == "source":
        return f"sources {rule.get('source')}"
    if kind == "author":
        return f"changed by {rule.get('author')}"
    if kind == "period":
        return "changed in a period"
    if kind == "area":
        words = AREA_WORDS.get(rule.get("area"), str(rule.get("area")))
        return f"{words} of these glyphs" if rule.get("of") == SELECTED_GLYPHS else words
    if kind == "everything":
        return "everything"
    return str(kind)


def describe(selection) -> str:
    """The selection in words, for the commit's body: ``JIS 1, kerning of
    these glyphs; except *.vert; 3 added, 1 removed by hand``."""
    selection = _check(selection)
    parts = [", ".join(_rule_words(r) for r in selection.get("include", [])) or "nothing"]
    if selection.get("exclude"):
        parts.append("except " + ", ".join(_rule_words(r) for r in selection["exclude"]))
    byHand = []
    if selection.get("add"):
        byHand.append(f"{len(selection['add'])} added")
    if selection.get("remove"):
        byHand.append(f"{len(selection['remove'])} removed")
    if byHand:
        parts.append(" and ".join(byHand) + " by hand")
    return "; ".join(parts)


def list_fingerprints(selection) -> list[dict]:
    """The lists of a selection, each by its SHA-256 and its number of
    entries (what ``partial-merges/`` keeps of them)."""
    import hashlib

    result = []
    for part in ("include", "exclude"):
        for index, rule in enumerate(selection.get(part, [])):
            if isinstance(rule, dict) and rule.get("type") == "list":
                text = rule.get("text", "")
                result.append(
                    {
                        "part": part,
                        "index": index,
                        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                        "entries": len(list_lines(text)),
                        "file": rule.get("file"),
                    }
                )
    return result
