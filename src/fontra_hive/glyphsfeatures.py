"""The feature code of a Glyphs file, read as data, before any program reads
it as feature code.

Fontra (fontra-glyphs, glyphsLib) and fontc follow the ``include`` of a
``.glyphs`` or ``.glyphspackage``: at an import, and when the Download
compiles the font through its Glyphs source. This module reads the file as
an OpenStep plist (openstep_plist, without fontra-glyphs or glyphsLib) and
gives every text that can become feature code (:func:`feature_texts`), and
every file name an ``include`` of those texts may open
(:func:`include_names`): read conservatively, as any of these programs could.

The texts: every string of the font's ``featurePrefixes``, ``classes`` and
``features`` (disabled ones included: their code, names, labels, notes),
the text fontra-glyphs takes instead of them
(``userData["xyz.fontra.invalid-features"]``), the strings of the custom
parameters (of the font, its masters, its instances: some carry feature
code), and, when the code uses Glyphs' tokens (``$[...]``, which expand to
glyph names), the glyph names.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import importlib.util
import os
import pathlib
import re
import sys

from .export import FEATURES_REFUSED, FeaturesRefused, _ANY_INCLUDE, _stays_in_folder

# The text fontra-glyphs reads instead of the font's feature code, when the
# key is there (fontra-glyphs' invalidFeaturesUserDataKey).
INVALID_FEATURES_KEY = "xyz.fontra.invalid-features"
FEATURE_LISTS = ("featurePrefixes", "classes", "features")
GLYPHS_SUFFIXES = (".glyphs", ".glyphspackage")
# An include whose name would follow in the next text: Glyphs' code is
# joined into one feature file, one text after the other.
_OPEN_INCLUDE = re.compile(r"include(?:\s|#[^\r\n]*)*\Z", re.IGNORECASE)


class GlyphsUnreadable(ValueError):
    """The file is not a Glyphs file that can be read."""


def is_glyphs(path: pathlib.Path) -> bool:
    return pathlib.Path(path).suffix.lower() in GLYPHS_SUFFIXES


def _openstep():
    """openstep_plist: the real one (glyphsLib needs it), else the
    pure-Python port that "Try Fontra" runs (client/try/py)."""
    try:
        import openstep_plist

        return openstep_plist
    except ImportError:
        pass
    name = "_hive_openstep_plist"
    if name in sys.modules:
        return sys.modules[name]
    folder = pathlib.Path(__file__).parent / "client" / "try" / "py" / "openstep_plist"
    spec = importlib.util.spec_from_file_location(
        name, folder / "__init__.py", submodule_search_locations=[str(folder)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load(path: pathlib.Path):
    plist = _openstep()
    try:
        with open(path, "r", encoding="utf-8") as f:
            return plist.load(f, use_numbers=True)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise GlyphsUnreadable(str(error)) from error
    except Exception as error:  # openstep_plist.ParseError, and its port's
        raise GlyphsUnreadable(str(error)) from error


def read_font(path: pathlib.Path) -> tuple[dict, object]:
    """``(font, names)``: the font's data without its glyphs (a ``.glyphs``,
    or the ``fontinfo.plist`` of a ``.glyphspackage``), and a function that
    gives its glyph names."""
    path = pathlib.Path(path)
    if path.suffix.lower() == ".glyphspackage":
        info = path / "fontinfo.plist"
        if not info.is_file():
            raise GlyphsUnreadable("no fontinfo.plist")
        font = _load(info)
        if not isinstance(font, dict):
            raise GlyphsUnreadable("not a Glyphs file")

        def names():
            found = []
            folder = path / "glyphs"
            if folder.is_dir():
                for glyph in sorted(folder.glob("*.glyph")):
                    data = _load(glyph)
                    if isinstance(data, dict):
                        found.append(data.get("glyphname"))
            return found

        return font, names
    data = _load(path)
    if not isinstance(data, dict):
        raise GlyphsUnreadable("not a Glyphs file")
    glyphs = data.get("glyphs")
    font = {k: v for k, v in data.items() if k != "glyphs"}

    def names():
        return [g.get("glyphname") for g in glyphs or [] if isinstance(g, dict)]

    return font, names


def _strings(value):
    """Every string of ``value`` (dicts, lists, strings, numbers), keys
    left out, in order."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _parameters(font: dict):
    yield font.get("customParameters")
    for key in ("fontMaster", "instances"):
        for entry in font.get(key) or []:
            if isinstance(entry, dict):
                yield entry.get("customParameters")


def feature_texts(path: pathlib.Path) -> list[str]:
    """The texts of a Glyphs file that can become feature code (see the
    module's doc): first the code, in the order Glyphs joins it, then the
    rest. Raises :class:`GlyphsUnreadable`."""
    font, names = read_font(path)
    texts = []
    for key in FEATURE_LISTS:
        texts.extend(_strings(font.get(key)))
    userData = font.get("userData")
    if isinstance(userData, dict):
        texts.extend(_strings(userData.get(INVALID_FEATURES_KEY)))
    for parameters in _parameters(font):
        texts.extend(_strings(parameters))
    if any("$" in text for text in texts):
        texts.extend(name for name in names() if isinstance(name, str))
    return texts


def include_names(texts: list[str]) -> set[str]:
    """Every file name that an ``include`` of ``texts`` may open, read
    without regard to comments, strings or blocks (as Fontra lists the
    included files: the widest reading), in each text and in all of them
    joined. Raises :class:`FeaturesRefused` for a name that leaves the
    folder, or for a text that ends in an ``include`` (its name in the next
    text)."""
    for text in texts:
        if _OPEN_INCLUDE.search(text):
            raise FeaturesRefused(FEATURES_REFUSED)
    names = set(_ANY_INCLUDE.findall("\n".join(texts)))
    for text in texts:
        names.update(_ANY_INCLUDE.findall(text))
    if not all(_stays_in_folder(name) for name in names):
        raise FeaturesRefused(FEATURES_REFUSED)
    return names


def check_glyphs_file(path: pathlib.Path) -> set[str]:
    """Raise :class:`FeaturesRefused` unless every ``include`` of the Glyphs
    file at ``path`` stays in the folder it is compiled in (what fontc and
    fontra-glyphs read of the file, read first as data); the names, else.
    An unreadable file is refused too: what cannot be read here is not
    given to them."""
    try:
        texts = feature_texts(path)
    except GlyphsUnreadable:
        raise FeaturesRefused(FEATURES_REFUSED)
    return include_names(texts)


def _mentions(path: pathlib.Path, text: bytes) -> bool:
    import mmap

    with open(path, "rb") as f:
        if os.fstat(f.fileno()).st_size == 0:
            return False
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            return m.find(text) != -1


def drop_invalid_features(path: pathlib.Path) -> bool:
    """Take :data:`INVALID_FEATURES_KEY` out of the Glyphs file at ``path``
    (a ``.glyphs`` or a ``.glyphspackage``), written again as fontra-glyphs
    writes it; the file is not touched without the key. True when it was
    there. Needs fontra-glyphs then."""
    path = pathlib.Path(path)
    target = path / "fontinfo.plist" if path.suffix.lower() == ".glyphspackage" else path
    if not _mentions(target, INVALID_FEATURES_KEY.encode("utf-8")):
        return False  # not read: most files, and the largest
    data = _load(target)
    userData = data.get("userData") if isinstance(data, dict) else None
    if not isinstance(userData, dict) or INVALID_FEATURES_KEY not in userData:
        return False
    from fontra_glyphs.utils import (
        convertMatchesToTuples,
        matchTreeFont,
        openstepPlistDumps,
    )

    del userData[INVALID_FEATURES_KEY]
    if not userData:
        del data["userData"]
    target.write_text(
        openstepPlistDumps(convertMatchesToTuples(data, matchTreeFont)), encoding="utf-8"
    )
    return True
