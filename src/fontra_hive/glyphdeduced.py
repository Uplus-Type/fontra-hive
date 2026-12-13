"""What GlyphsApp deduces of a glyph from its name and its Unicode, as
glyphsLib reads it (``glyphsLib.glyphdata``, GlyphsApp's GlyphData): the
grey placeholders of the GlyphsApp panel's *Glyph properties* (Jérémie's
decision of 13 December 2026, 9 h 23; lot g3-s5, point 4). Nothing is
written: a property is written only when someone types another value.

Category, sub-category, script and production name are glyphsLib's
``get_glyph`` (the script of a suffixed name, which it leaves out, read
as below). Case and writing direction are not in its answer: they are
read from the same GlyphData entry (``case``, ``direction``), by name, else
by Unicode, else by the name before its first suffix (``a.ss01`` → ``a``);
a small-caps suffix (``.sc``, ``.smcp``, ``.c2sc``) gives ``smallCaps``.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import functools
import re

FIELDS = ("category", "subCategory", "script", "production", "case", "direction")
SMALL_CAPS_SUFFIXES = frozenset({"sc", "smcp", "c2sc"})
MAX_NAME = 200
MAX_UNICODES = 8
_HEX = re.compile(r"[0-9A-Fa-f]{4,6}")


def unicodes_of(codePoints) -> list[str]:
    """Code points (numbers, or hexadecimal texts) as GlyphData writes
    them: ``0041``; anything else left out."""
    out = []
    for value in list(codePoints or [])[:MAX_UNICODES]:
        if isinstance(value, bool):
            continue
        if isinstance(value, int) and 0 <= value <= 0x10FFFF:
            out.append(f"{value:04X}")
        elif isinstance(value, str) and _HEX.fullmatch(value.strip().removeprefix("U+").removeprefix("u+")):
            out.append(value.strip().removeprefix("U+").removeprefix("u+").upper().rjust(4, "0"))
    return out


def _attributes(name: str, unicodes: list[str]) -> dict:
    from glyphsLib import glyphdata

    glyphdata.get_glyph("A")  # GlyphData read once
    data = glyphdata.GLYPHDATA
    found = glyphdata._lookup_attributes(name, data) if name else {}
    if not found:
        for unicode in unicodes:
            found = data.unicodes.get(unicode) or {}
            if found:
                break
    if not found and name and "." in name.lstrip("."):
        base = name.split(".", 1)[0] if not name.startswith(".") else ""
        if base:
            found = glyphdata._lookup_attributes(base, data)
    return dict(found or {})


@functools.lru_cache(maxsize=4096)
def _deduced(name: str, unicodes: tuple[str, ...]) -> tuple:
    from glyphsLib import glyphdata

    glyph = glyphdata.get_glyph(name, unicodes=list(unicodes) or None)
    attributes = _attributes(name, list(unicodes))
    found = {
        "category": glyph.category,
        "subCategory": glyph.subCategory,
        # glyphsLib leaves the script of a suffixed name out (a.sc): its
        # base's, as GlyphsApp shows it.
        "script": glyph.script or attributes.get("script"),
        "production": glyph.production_name,
        "case": attributes.get("case"),
        "direction": attributes.get("direction"),
    }
    suffixes = set(name.split(".")[1:]) if name else set()
    if suffixes & SMALL_CAPS_SUFFIXES:
        found["case"] = "smallCaps"
    return tuple((key, found[key]) for key in FIELDS if isinstance(found.get(key), str) and found[key])


def deduced(name, codePoints=()) -> dict:
    """``{field: value}`` of what GlyphsApp deduces of a glyph (the fields
    of :data:`FIELDS` it has a value for)."""
    if not isinstance(name, str) or len(name) > MAX_NAME:
        return {}
    try:
        return dict(_deduced(name, tuple(unicodes_of(codePoints))))
    except Exception:
        return {}
