"""Export to Glyphs: a project's ``.fontra`` package written into the
``.glyphs`` (or ``.glyphspackage``) it was imported from.

When a ``.glyphs`` or ``.glyphspackage`` is imported, Hive keeps the file in
the project's tree, under :data:`TEMPLATE_FOLDER` (:func:`keep_template`): it
follows the branch, the history, the snapshots and the merges, and it belongs
to the font settings. The export copies that template and writes into it, with
fontra-glyphs, the glyphs, the kerning and the features of the version
exported. Everything Fontra does not represent (instances, custom parameters,
properties, vertical metrics, colors, metrics keys, export flags, bracket
layers, layers that are no source…) stays as the template had it.

fontra-glyphs writes into an existing file glyph by glyph, saving the whole
file each time. :func:`export` drives it differently, without changing its
files (they are read, never modified):

- one save at the end: the intermediate saves are switched off;
- each glyph is read from the template before it is written (written unread,
  fontra-glyphs takes it for a new glyph and adds it twice); a glyph that
  Fontra sees unchanged is not written at all (``force`` writes it anyway);
- in a glyph that is written, a layer Fontra sees unchanged keeps its
  original data, and so do the glyph's keys fontra-glyphs does not write,
  in their original order: what was not changed is written as Glyphs wrote it;
- ``deepcopy`` of a glyph no longer copies its font (``GSGlyph.parent``),
  which made the export quadratic in the number of glyphs;
- kerning and features are written only when they changed; of the font's own
  keys, only those are taken from glyphsLib; a feature, class or prefix whose
  code changed only by its surrounding white space keeps its original text,
  and the features' labels (``featureNames`` in Fontra's text) go back to
  ``labels``;
- kerning groups without pairs, which fontra-glyphs drops for glyphs without
  a writing direction (© ®), are put back;
- several code points are written on one line, as Glyphs does;
- new glyphs go after their base glyph (``A.alt`` after ``A`` and its other
  variants) in the glyph list and in the ``glyphOrder`` parameter; deleted
  ones leave both;
- a glyph fontra-glyphs refuses is left out (and reported), without
  breaking the glyphs after it;
- what Fontra's model leaves out and the import pass keeps in the
  ``.fontra`` (:mod:`fontra_hive.glyphsimport`) goes back to what Glyphs
  says: a replacement glyph ``<base>.BRACKET.varAltNN`` becomes the bracket
  layers of its base glyph again (same layer ids; not written as a glyph;
  the implicit ones left out), its rule their ``axisRules``; a replacement
  is believed only when its bracket info is the import's and its layers go
  to free places of its parent (:func:`accept_replacements`), else it is
  written as a glyph and the report says so (``problems``); the glyphs in
  ``public.skipExportGlyphs`` get ``export = 0``; the statuses become colors
  (the original color when the status did not change); the metrics keys
  become ``metricLeft``, ``metricRight``, ``metricWidth`` (of the glyph, of a
  layer) (:func:`to_glyphs_glyph`, :func:`write_properties`); the userData
  of the font, of a glyph and of a layer, the annotations of a layer and the
  font's DisplayStrings are written as Hive keeps them (:func:`write_font_extras`,
  :func:`write_layer_extras`);
- slanted components are written with Glyphs' ``slant`` (glyphsLib splits a
  matrix into position, scale, rotation and slant, in Glyphs' order); a
  matrix Glyphs cannot express is decomposed into contours;
- the settings changed in Hive (font info, axes, masters, instances, custom
  parameters, properties) are written, part by part
  (:mod:`fontra_hive.glyphssettings`): a part the package has as the
  import made it of the template keeps the template's text; a master added
  in Hive is added to the template before the glyphs are written (its
  layers and its kerning are then written as the others'), a master
  deleted leaves with its layers and its kerning.

A font without template (born in Hive, or a version without it) is written
into a skeleton built from its settings (:func:`glyphssettings.build_skeleton`,
Glyphs 3, :data:`glyphssettings.APP_VERSION`): every glyph is new, in the
order of the ``.fontra``; a component without alignment setting is given
``alignment = -1``, which keeps it where Fontra, UFO and fontc put it (Glyphs
would otherwise offer to realign it). Nothing is written into the project.

Each export says what it did (:class:`ExportReport`). The functions and
methods of fontra-glyphs replaced during an export are listed in
:data:`REPLACED_FUNCTIONS` and :data:`DRIVEN_METHODS`; :func:`check_fontra_glyphs`
checks them, so that an update of fontra-glyphs breaks a test, not an export.

One export at a time per process: the runner gives each build its own.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import copy
import inspect
import logging
import pathlib
import re
import shutil
import time
from dataclasses import dataclass, field, replace

from . import bracketsync, glyphscompat, glyphsfeatures, glyphsimport, glyphssettings

logger = logging.getLogger(__name__)

# Where the template lives in a project's tree (and in a .fontra package
# exported from it). A folder without a dot: git and the merges keep it.
TEMPLATE_FOLDER = "hive/glyphs"
TEMPLATE_SUFFIXES = (".glyphs", ".glyphspackage")
# A template larger than this is not kept at import (the font is imported,
# without the export to Glyphs). A .glyphs compresses about tenfold in git,
# and each pass through production adds one version.
MAX_TEMPLATE_BYTES = 200 * 1024 * 1024

KERN_KEYS = ("kerningLTR", "kerningRTL", "kerningVertical")
FEATURE_KEYS = ("featurePrefixes", "features", "classes")
# The keys of a glyph that fontra-glyphs writes itself; the others are taken
# from the template.
GLYPH_KEYS_FROM_FONTRA = {
    "layers",
    "unicode",
    "kernLeft",
    "kernRight",
    "kernTop",
    "kernBottom",
    "leftKerningGroup",
    "rightKerningGroup",
    "partsSettings",
    "glyphname",
}
EPSILON = 1e-9

# What the export replaces in fontra_glyphs.backend while it runs, with the
# parameters it expects them to take.
REPLACED_FUNCTIONS = {
    "deepcopy": None,  # copy.deepcopy, imported by the module
    "fontraComponentToGSComponent": ("component",),
}
# The methods of GlyphsBackend (and GlyphsPackageBackend) the export switches
# off or calls itself, with their parameters (``self`` left out).
DRIVEN_METHODS = {
    "GlyphsBackend": {
        "fromPath": ("path",),
        "_writeRawGlyph": ("glyphName", "isNewGlyph"),
        "_updateDeletedGlyph": ("glyphName",),
        "_writeFontData": ("changedGlyphs",),
        "_writeRawFontData": ("changedGlyphs",),
        "_getRawData": ("object",),
        "_putKerning": ("kerning", "ltrGlyph", "rtlGlyphs"),
        "_getGlyphClassifications": (),
        "_updateKerningGroups": (),
        "_updateGlyphNameToIndex": (),
        "getGlyph": ("glyphName",),
        "putGlyph": ("glyphName", "glyph", "codePoints"),
        "deleteGlyph": ("glyphName",),
    },
    "GlyphsPackageBackend": {
        "_writeRawGlyph": ("glyphName", "isNewGlyph"),
        "_updateGlyphOrder": (),
        "getGlyphFilePath": ("glyphName",),
    },
}
# The attributes of a backend the export reads or changes.
BACKEND_ATTRIBUTES = (
    "gsFont",
    "rawFontData",
    "rawGlyphsData",
    "glyphNameToIndex",
    "glyphMap",
    "kerningGroups",
    "axisNames",
    "locationByMasterID",
    "masterIDByLocationTuple",
    "defaultLocation",
)


class GlyphsExportError(Exception):
    """The export cannot be made (the message says why, for people)."""


@dataclass
class ExportReport:
    """What an export did. Glyph names, in the order of the ``.fontra``."""

    written: list[str] = field(default_factory=list)  # changed, written again
    unchanged: int = 0  # the same for Fontra, not written
    added: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)  # "name: reason"
    decomposed: list[str] = field(default_factory=list)  # components to contours
    kerningWritten: bool = False
    featuresWritten: bool = False
    groupsRestored: list[str] = field(default_factory=list)  # "left:name"
    layersKept: int = 0  # layers of written glyphs taken back as they were
    # Export flag, colors, metrics keys or bracket rule changed in Hive.
    propertiesWritten: list[str] = field(default_factory=list)
    # What was not written as Hive has it ("name: why"): a replacement glyph
    # written as a glyph, a layer written as fontra-glyphs writes it…
    problems: list[str] = field(default_factory=list)
    # What the Download says that is no problem (lot g3-s5c): the project is
    # not GlyphsApp-compatible, so its rules are written as rules. Said before
    # the problems; the export is made.
    notes: list[str] = field(default_factory=list)
    seconds: float = 0.0
    package: bool = False  # a .glyphspackage
    # The parts of the settings written as Hive has them (glyphssettings.PARTS).
    settingsWritten: list[str] = field(default_factory=list)
    mastersAdded: list[str] = field(default_factory=list)  # master names
    mastersDeleted: list[str] = field(default_factory=list)
    mastersChanged: list[str] = field(default_factory=list)
    # No template: a skeleton built from the settings (a font born in Hive).
    skeleton: bool = False
    componentsFrozen: int = 0  # given alignment = -1 (skeleton only)
    # In the layers of a master added in Hive: components given the alignment
    # of the same component in another master, else -1.
    componentsAligned: int = 0
    # Layers written for a master a glyph has no source at, interpolated by
    # Hive and marked (glyphsimport.INTERPOLATED): "glyph/master name".
    interpolated: list[str] = field(default_factory=list)

    def settings_phrase(self) -> list[str]:
        """The settings written, in the words of the Download panel."""

        def count(n, word):
            return f"{n} {word}" + ("" if n == 1 else "s")

        out = []
        for part in self.settingsWritten:
            if part == "masters":
                n = len(self.mastersAdded) + len(self.mastersDeleted) + len(self.mastersChanged)
                out.append(count(n, "master") if n else "masters")
            else:
                out.append(glyphssettings.PART_LABELS.get(part, part))
        return out

    def summary(self, limit: int = 3) -> str:
        """One sentence for the Download panel."""

        def names(items):
            shown = [n.split(":", 1)[0] for n in items[:limit]]
            more = len(items) - len(shown)
            return ", ".join(shown) + (f" and {more} more" if more > 0 else "")

        def count(n, word):
            return f"{n} {word}" + ("" if n == 1 else "s")

        parts = []
        if self.skeleton:
            parts.append("new file, " + count(len(self.added), "glyph"))
        if self.written:
            parts.append(count(len(self.written), "glyph") + " written")
        if self.added and not self.skeleton:
            parts.append(f"{len(self.added)} added")
        if self.deleted:
            parts.append(f"{len(self.deleted)} deleted")
        if self.kerningWritten:
            parts.append("kerning")
        if self.featuresWritten:
            parts.append("features")
        if self.propertiesWritten and not self.skeleton:
            parts.append(
                "properties of " + count(len(self.propertiesWritten), "glyph")
            )
        if not self.skeleton:
            parts += self.settings_phrase()
        if not parts:
            parts.append("nothing changed")
        text = "Glyphs: " + ", ".join(parts)
        # The layers Hive interpolates for the masters or the brackets are not
        # listed (lot g3-s5d): the list can be very long. ``interpolated`` stays
        # in ``to_json()``.
        if self.decomposed:
            text += f"; {len(self.decomposed)} decomposed: {names(self.decomposed)}"
        if self.refused:
            text += f"; {len(self.refused)} left out: {names(self.refused)}"
        if self.notes:
            text += ". " + " ".join(self.notes)
        if self.problems:
            text += (" " if self.notes else "; ") + f"{count(len(self.problems), 'problem')}: {names(self.problems)}"
        return text

    def to_json(self) -> dict:
        return {
            "interpolated": self.interpolated,
            "written": self.written,
            "unchanged": self.unchanged,
            "added": self.added,
            "deleted": self.deleted,
            "refused": self.refused,
            "decomposed": self.decomposed,
            "kerningWritten": self.kerningWritten,
            "featuresWritten": self.featuresWritten,
            "groupsRestored": self.groupsRestored,
            "layersKept": self.layersKept,
            "propertiesWritten": self.propertiesWritten,
            "problems": self.problems,
            "notes": self.notes,
            "seconds": self.seconds,
            "package": self.package,
            "settingsWritten": self.settingsWritten,
            "mastersAdded": self.mastersAdded,
            "mastersDeleted": self.mastersDeleted,
            "mastersChanged": self.mastersChanged,
            "skeleton": self.skeleton,
            "componentsFrozen": self.componentsFrozen,
            "componentsAligned": self.componentsAligned,
            "summary": self.summary(),
        }


# --- the template ------------------------------------------------------------------


def is_template_path(path: str) -> bool:
    """A path of a project's tree that belongs to the template."""
    return path.startswith(TEMPLATE_FOLDER + "/")


def is_template_name(name: str) -> bool:
    return not name.startswith(".") and name.lower().endswith(TEMPLATE_SUFFIXES)


def template_in(package: pathlib.Path) -> pathlib.Path | None:
    """The template of a ``.fontra`` package written from a project's tree
    (``hive/glyphs/<name>.glyphs`` or ``.glyphspackage``), or None."""
    folder = pathlib.Path(package) / TEMPLATE_FOLDER
    if not folder.is_dir():
        return None
    for path in sorted(folder.iterdir()):
        if not is_template_name(path.name):
            continue
        if path.suffix.lower() == ".glyphs" and path.is_file():
            return path
        if path.suffix.lower() == ".glyphspackage" and path.is_dir():
            return path
    return None


def _size(path: pathlib.Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def keep_template(source: pathlib.Path, package: pathlib.Path) -> bool:
    """Keep the imported ``source`` (a ``.glyphs`` file or a
    ``.glyphspackage`` folder) as the template of ``package`` (the
    ``.fontra`` package to commit), under its own name. False when it is not
    kept: not a Glyphs source, or larger than :data:`MAX_TEMPLATE_BYTES`.

    The text fontra-glyphs reads instead of the font's feature code
    (``userData["xyz.fontra.invalid-features"]``) is taken out of the
    template: the package has that text as its features, the template
    keeps only the feature code Glyphs and fontc read, and the export
    writes the package's features into it when they differ. The template
    is kept as it came otherwise. Its feature code is checked before, with
    the upload (:func:`fontra_hive.importer.check_glyphs_features`)."""
    source = pathlib.Path(source)
    if source.suffix.lower() not in TEMPLATE_SUFFIXES:
        return False
    if _size(source) > MAX_TEMPLATE_BYTES:
        logger.warning("Glyphs source not kept: %s is too large", source.name)
        return False
    folder = pathlib.Path(package) / TEMPLATE_FOLDER
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    target = folder / source.name
    if source.is_dir():
        shutil.copytree(
            source,
            target,
            symlinks=False,
            ignore=lambda _dir, names: [n for n in names if n.startswith(".")],
        )
    else:
        shutil.copyfile(source, target)
    try:
        if glyphsfeatures.drop_invalid_features(target):
            logger.info("Glyphs source kept without %s", glyphsfeatures.INVALID_FEATURES_KEY)
    except Exception:
        logger.warning("Glyphs source not kept: %s", source.name, exc_info=True)
        shutil.rmtree(folder, ignore_errors=True)
        return False
    return True


def template_of_tree(paths) -> str | None:
    """The template's path (``hive/glyphs/<name>``) among the paths of a
    tree, or None."""
    names = sorted(
        {
            p[len(TEMPLATE_FOLDER) + 1 :].split("/", 1)[0]
            for p in paths
            if is_template_path(p)
        }
    )
    for name in names:
        if is_template_name(name):
            return f"{TEMPLATE_FOLDER}/{name}"
    return None


def can_export() -> bool:
    """fontra-glyphs is installed (it is what writes the file)."""
    import importlib.util

    return importlib.util.find_spec("fontra_glyphs") is not None


def check_fontra_glyphs() -> list[str]:
    """What the export expects of fontra-glyphs and does not find: functions
    and methods missing or taking other parameters. Empty when all is well."""
    import fontra_glyphs.backend as fgb

    problems = []

    def params(function):
        names = list(inspect.signature(function).parameters)
        # A method read on its class takes self first; a classmethod is bound.
        return tuple(names if inspect.ismethod(function) else names[1:])

    for name, expected in REPLACED_FUNCTIONS.items():
        function = getattr(fgb, name, None)
        if function is None:
            problems.append(f"fontra_glyphs.backend.{name} is missing")
        elif name == "deepcopy":
            if function is not copy.deepcopy:
                problems.append("fontra_glyphs.backend.deepcopy is not copy.deepcopy")
        else:
            found = tuple(inspect.signature(function).parameters)
            if found != expected:
                problems.append(f"fontra_glyphs.backend.{name}{found}")
    for className, methods in DRIVEN_METHODS.items():
        cls = getattr(fgb, className, None)
        if cls is None:
            problems.append(f"fontra_glyphs.backend.{className} is missing")
            continue
        for name, expected in methods.items():
            function = getattr(cls, name, None)
            if function is None:
                problems.append(f"{className}.{name} is missing")
            elif params(function) != expected:
                problems.append(f"{className}.{name}{params(function)}")
    for name in ("deepcopy", "fontraComponentToGSComponent"):
        if name not in fgb.__dict__:
            problems.append(f"fontra_glyphs.backend.{name} is not a global of the module")
    return problems


def check_backend(backend) -> list[str]:
    """The attributes of an open backend the export reads, when missing."""
    return [f"backend.{a} is missing" for a in BACKEND_ATTRIBUTES if not hasattr(backend, a)]


# --- small helpers (pure) ------------------------------------------------------------


def _norm_kerning(kerning):
    if kerning is None:
        return None
    return (
        sorted((n, sorted(m)) for n, m in kerning.groupsSide1.items()),
        sorted((n, sorted(m)) for n, m in kerning.groupsSide2.items()),
        list(kerning.sourceIdentifiers),
        {a: dict(b) for a, b in kerning.values.items()},
    )


LABELS_RE = re.compile(r'^featureNames \{\n((?:  name "(?:[^"\\]|\\.)*";\n)+)\};\n')


def split_labels(entry: dict) -> dict:
    """glyphsLib puts a feature's labels in a ``featureNames`` block at the
    start of its code; Glyphs writes them as ``labels``."""
    code = str(entry.get("code", ""))
    match = LABELS_RE.match(code)
    if not match or "labels" in entry:
        return entry
    names = [
        re.sub(r"\\(.)", r"\1", n)
        for n in re.findall(r'  name "((?:[^"\\]|\\.)*)";', match.group(1))
    ]
    new = dict(
        entry,
        code=code[match.end() :],
        labels=[{"language": "dflt", "value": n} for n in names],
    )
    return {k: new[k] for k in sorted(new)}


def keep_text(original, new, ident):
    """``(entries, kept)``: the new features, classes or prefixes, each one
    whose code changed only by its surrounding white space taken back as it
    was. None when there are none."""
    if new is None:
        return None
    if ident == "tag":
        new = [split_labels(e) for e in new]
    pool: dict = {}
    for entry in original or []:
        pool.setdefault(entry.get(ident), []).append(entry)
    out, kept = [], 0
    for entry in new:
        candidates = pool.get(entry.get(ident), [])
        hit = next(
            (
                o
                for o in candidates
                if str(o.get("code", "")).strip() == str(entry.get("code", "")).strip()
                and o.get("labels") == entry.get("labels", o.get("labels"))
            ),
            None,
        )
        if hit is not None:
            candidates.remove(hit)
            out.append(hit)
            kept += 1
        else:
            out.append(entry)
    return out, kept


def _base_name(name: str) -> str:
    return name.split(".", 1)[0]


def place_new(raw_glyphs: list, new_names: list, source_order: list) -> dict:
    """Put each new glyph after its base glyph and its variants, else after
    the glyph before it in the ``.fontra``'s order, else at the end.
    Returns ``{new glyph: the glyph it follows}``."""
    after = {}
    names = [g["glyphname"] for g in raw_glyphs]
    for name in new_names:
        names.remove(name)
    position = {n: i for i, n in enumerate(source_order)}
    for name in new_names:
        base = _base_name(name)
        family = [m for m in names if m == base or m.startswith(base + ".")]
        if family:
            previous = family[-1]
        else:
            before = [m for m in names if position.get(m, 1e9) < position.get(name, 0)]
            previous = (
                max(before, key=lambda m: position[m])
                if before
                else (names[-1] if names else None)
            )
        names.insert(names.index(previous) + 1 if previous else len(names), name)
        after[name] = previous
    byName = {g["glyphname"]: g for g in raw_glyphs}
    raw_glyphs[:] = [byName[n] for n in names]
    return after


def order_like(new, original, depth):
    """The same contents, keys in the original's order (kerning: master,
    left, right)."""
    if not isinstance(new, dict) or not isinstance(original, dict):
        return new
    keys = [k for k in original if k in new] + [k for k in new if k not in original]
    return {
        k: (order_like(new[k], original.get(k), depth - 1) if depth > 1 else new[k])
        for k in keys
    }


def unicode_on_one_line(raw_glyph: dict) -> dict:
    """Several code points: Glyphs writes them on one line, ``unicode =
    (126,8764);``."""
    value = raw_glyph.get("unicode")
    if isinstance(value, list):
        raw_glyph["unicode"] = tuple(value)
    return raw_glyph


def glyph_order_parameter(raw_font: dict):
    for parameter in raw_font.get("customParameters", []):
        if parameter.get("name") == "glyphOrder":
            return parameter
    return None


# --- the order of the glyphs of a font without template ------------------------------
#
# Fontra has no glyph order; Glyphs keeps the order of the file. A skeleton
# (a font born in Hive) gets the order of public.glyphOrder when the font
# has one (a UFO's, kept by the import), the others after, and the
# glyphOrder parameter, as glyphsLib writes it; else Glyphs' standard order:
# category, subcategory, script, Unicode (glyphsLib's data). A font with
# template keeps the template's order. The binaries do not change (D16).

GLYPH_ORDER = "public.glyphOrder"
# As Glyphs 3 shows them in Font view.
CATEGORY_ORDER = ("Letter", "Number", "Separator", "Punctuation", "Symbol", "Mark", "Other")
SUBCATEGORY_ORDER = (
    "Uppercase",
    "Lowercase",
    "Smallcaps",
    "Superscript",
    "Ligature",
    "Modifier",
    "Decimal Digit",
    "Fraction",
    "Small",
    "Space",
    "Nonspacing",
    "Spacing",
)
SCRIPT_ORDER = ("latin", "greek", "cyrillic")


def _rank(order, value):
    return (order.index(value), "") if value in order else (len(order), value or "")


# Glyphs' data says a letter's case apart from its subcategory.
CASE_SUBCATEGORY = {"upper": "Uppercase", "lower": "Lowercase", "smallCaps": "Smallcaps", "minor": "Superscript"}


def standard_order_key(glyphMap: dict):
    """The sort key of Glyphs' standard order, for the glyphs of
    ``glyphMap`` (name -> code points). A glyph without code point follows
    its base glyph (``a.alt`` after ``a``)."""
    from glyphsLib import glyphdata

    def attributes(name, codes):
        data = glyphdata.GLYPHDATA
        found = glyphdata._lookup_attributes(name, data)
        for code in codes:
            if found:
                break
            found = glyphdata._lookup_attributes_by_unicode(f"{code:04X}", data)
        return found or {}

    def key(name):
        codes = list(glyphMap.get(name) or [])
        info = glyphdata.get_glyph(name, unicodes=[f"{c:04X}" for c in codes])  # loads the data
        base = name.split(".", 1)[0]
        if not codes and base and base != name:
            codes = list(glyphMap.get(base) or [])
        attrs = attributes(name, codes) or attributes(base, codes)
        subCategory = info.subCategory or CASE_SUBCATEGORY.get(attrs.get("case"))
        code = min(codes) if codes else float("inf")
        return (
            _rank(CATEGORY_ORDER, info.category),
            _rank(SUBCATEGORY_ORDER, subCategory),
            _rank(SCRIPT_ORDER, info.script or attrs.get("script")),
            code,
            0 if name == base else 1,
            name,
        )

    return key


def glyphs_order(glyphMap: dict, customData: dict) -> tuple[list[str], list | None]:
    """The order of the glyphs of a skeleton, and the glyphOrder parameter's
    value (None: no parameter)."""
    names = list(glyphMap)
    order = customData.get(GLYPH_ORDER) if isinstance(customData, dict) else None
    if isinstance(order, list) and order and all(isinstance(n, str) for n in order):
        listed = list(dict.fromkeys(n for n in order if n in glyphMap))
        known = set(listed)
        return listed + [n for n in names if n not in known], list(order)
    return sorted(names, key=standard_order_key(glyphMap)), None


def put_in_order(rawFont: dict, rawGlyphs: list, glyphMap: dict, customData: dict) -> None:
    """A skeleton's glyphs in :func:`glyphs_order`, and its glyphOrder
    parameter when the font has public.glyphOrder (first, as glyphsLib)."""
    order, parameter = glyphs_order(glyphMap, customData)
    rank = {name: i for i, name in enumerate(order)}
    rawGlyphs.sort(key=lambda g: rank.get(g.get("glyphname"), len(rank)))
    if parameter is not None:
        others = [p for p in rawFont.get("customParameters") or [] if p.get("name") != "glyphOrder"]
        rawFont["customParameters"] = [{"name": "glyphOrder", "value": parameter}] + others


def in_original_order(raw: dict, original: dict) -> dict:
    """A glyph's keys in the original's order, new keys after, sorted."""
    return {
        **{k: raw[k] for k in original if k in raw},
        **{k: raw[k] for k in sorted(raw) if k not in original},
    }


# --- fontra-glyphs, driven -------------------------------------------------------------


def _parse_glyph(raw, formatVersion, font):
    import glyphsLib

    glyph = glyphsLib.classes.GSGlyph()
    parser = glyphsLib.parser.Parser(current_type=glyph.__class__, format_version=formatVersion)
    parser.parse_into_object(glyph, copy.deepcopy(raw))
    glyph.parent = font
    return glyph


def _layer_print(layer, axisNames):
    from fontra_glyphs.backend import gsLayerToFontraLayer

    return (
        layer.name,
        layer.associatedMasterId,
        gsLayerToFontraLayer(layer, axisNames, layer.width, None),
        (
            gsLayerToFontraLayer(layer.background, axisNames, layer.width, None)
            if layer.hasBackground
            else None
        ),
    )


def _restore_unchanged(backend, name, original, report, problems) -> None:
    """In a glyph that was written, take back the layers and the keys Fontra
    did not change."""
    index = backend.glyphNameToIndex[name]
    new = backend.rawGlyphsData[index]
    formatVersion = backend.gsFont.format_version
    try:
        before = _parse_glyph(original, formatVersion, backend.gsFont)
        after = _parse_glyph(new, formatVersion, backend.gsFont)
        printsBefore = {L.layerId: _layer_print(L, backend.axisNames) for L in before.layers}
        printsAfter = {L.layerId: _layer_print(L, backend.axisNames) for L in after.layers}
    except Exception as error:  # fontra-glyphs' writing, as it is
        problems.append(f"{name}: {type(error).__name__}: {error}")
        return
    originalLayers = {L.get("layerId"): L for L in original.get("layers", [])}
    layers = []
    for layer in new.get("layers", []):
        layerId = layer.get("layerId")
        if (
            layerId in originalLayers
            and layerId in printsBefore
            and printsBefore[layerId] == printsAfter.get(layerId)
        ):
            layers.append(originalLayers[layerId])
            report.layersKept += 1
        else:
            layers.append(layer)
    out = {}
    for key in original:  # the original's order
        if key == "layers":
            out[key] = layers
        elif key in GLYPH_KEYS_FROM_FONTRA:
            if key in new:
                out[key] = new[key]
        else:
            out[key] = original[key]
    for key in sorted(new):
        if key not in out and key in GLYPH_KEYS_FROM_FONTRA:
            out[key] = layers if key == "layers" else new[key]
    backend.rawGlyphsData[index] = out


def matrix_expressible(matrix) -> bool:
    """Glyphs can say this matrix with position, scale, rotation and slant
    (glyphsLib knows how to split it)."""
    import glyphsLib.classes

    decompose = getattr(glyphsLib.classes, "decomposeGlyphs3Transform", None)
    return decompose is not None and decompose(tuple(matrix)) is not None


def _slanted(transformation) -> bool:
    return abs(transformation.skewX) > EPSILON or abs(transformation.skewY) > EPSILON


def _component_writer(original):
    """fontraComponentToGSComponent, with slanted components: the matrix is
    given whole to glyphsLib, which writes it as Glyphs does (``slant``)."""
    from glyphsLib.types import Transform as GSTransform

    def fontraComponentToGSComponent(component):
        transformation = component.transformation
        if not _slanted(transformation):
            return original(component)
        straight = replace(
            component, transformation=replace(transformation, skewX=0, skewY=0)
        )
        gsComponent = original(straight)
        gsComponent.transform = GSTransform(*transformation.toTransform())
        return gsComponent

    return fontraComponentToGSComponent


async def _decompose_inexpressible(glyph, instancer, sourceLocations):
    """The glyph with each component Glyphs cannot place (a slanted matrix it
    cannot express) decomposed into contours, at the location of its layer.
    Returns ``(glyph, decomposed?)``."""
    from fontra.core.path import joinPaths

    layerLocations = {}
    for source in glyph.sources:
        base = sourceLocations.get(source.locationBase, {}) if source.locationBase else {}
        layerLocations[source.layerName] = {**base, **source.location}
    changed = False
    layers = dict(glyph.layers)
    for layerName, layer in glyph.layers.items():
        components = layer.glyph.components
        if not any(
            _slanted(c.transformation)
            and not matrix_expressible(c.transformation.toTransform())
            for c in components
        ):
            continue
        location = layerLocations.get(layerName.split("^", 1)[0], {})
        paths = [layer.glyph.path]
        kept = []
        for component in components:
            matrix = component.transformation.toTransform()
            if not _slanted(component.transformation) or matrix_expressible(matrix):
                kept.append(component)
                continue
            glyphInstancer = await instancer.getGlyphInstancer(component.name, True)
            instance = glyphInstancer.instantiate({**location, **component.location})
            static = await instance.decomposed(matrix)
            paths.append(static.path)
        staticGlyph = replace(layer.glyph, path=joinPaths(paths), components=kept)
        layers[layerName] = replace(layer, glyph=staticGlyph)
        changed = True
    if not changed:
        return glyph, False
    return replace(glyph, layers=layers), True


# --- what Fontra's model leaves out, back to Glyphs -------------------------------------


@dataclass
class GlyphsModel:
    """What the import pass (:mod:`fontra_hive.glyphsimport`) put into the
    ``.fontra``, read once for an export."""

    definitions: list = field(default_factory=list)  # the statuses
    skipped: set = field(default_factory=set)  # public.skipExportGlyphs
    rules: list = field(default_factory=list)  # conditionalSubstitutions
    axes: list = field(default_factory=list)  # [(name, min, max)], design
    tags: dict = field(default_factory=dict)  # axis name -> tag (a bracket layer's name)
    version: int = 3  # of the template
    defaultMaster: str | None = None
    # The file's masters, {id: {"location": …}}, and the defaults of its
    # axes, for bracketsync.master_source
    masters: dict = field(default_factory=dict)
    defaults: dict = field(default_factory=dict)
    # parent -> [(replacement name, replacement glyph)]
    replacements: dict = field(default_factory=dict)
    replacementNames: set = field(default_factory=set)
    # glyph -> what write_properties needs (see to_glyphs_glyph)
    glyphs: dict = field(default_factory=dict)
    # glyph -> the master ids it is given an interpolated layer for
    interpolated: dict = field(default_factory=dict)


# A replacement glyph's name: its parent's, then BRACKET.varAlt01, 02…
REPLACEMENT_NAME = re.compile(r"(?P<parent>.+)\.BRACKET\.varAlt(?P<number>[0-9]{2,})", re.DOTALL)


def replacement_parent(name: str, info, glyphNames) -> str | None:
    """The parent of the replacement glyph ``name`` (its bracket info
    ``info``), or None when the glyph is no replacement the export can
    believe: its name is ``<parent>.BRACKET.varAltNN`` for the parent its
    info names, and that parent is a glyph of the font (not a replacement)."""
    if not isinstance(info, dict):
        return None
    parent = info.get("parent")
    match = REPLACEMENT_NAME.fullmatch(name)
    if not isinstance(parent, str) or match is None or match["parent"] != parent:
        return None
    if parent not in glyphNames or glyphsimport.BRACKET_INFIX in parent:
        return None
    return parent


def _bracket_targets(replacement, masterIds, sourceLayers, gone=()) -> list | None:
    """``[(layer name in the parent, Glyphs layer id)]`` where the bracket
    info of ``replacement`` sends its layers back, or None when that info is
    not what the import pass writes: a list of dicts, each with the layer's
    name in the replacement and in the parent; the latter a bracket layer of
    a master of the template (``<master id>^<name>``, no background), never
    one of the parent's sources."""
    from . import glyphsimport as gi

    info = replacement.customData.get(gi.BRACKET)
    layers, implicit = info.get("layers", []), info.get("implicit", [])
    if not isinstance(layers, list) or not isinstance(implicit, list):
        return None
    if not all(isinstance(name, str) for name in implicit):
        return None
    if info.get("axisRules") is not None and not isinstance(info.get("axisRules"), list):
        return None
    targets, seen = [], set()
    for entry in layers:
        if not isinstance(entry, dict):
            return None
        layerName, parentLayerName = entry.get("layerName"), entry.get("parentLayerName")
        if (
            isinstance(layerName, str)
            and isinstance(parentLayerName, str)
            and parentLayerName.partition("^")[0] in gone
            and layerName not in replacement.layers
        ):
            continue  # its master deleted in Hive, the layer with it: nothing to write
        layerId, label = entry.get("layerId"), entry.get("name")
        if not isinstance(layerName, str) or not isinstance(parentLayerName, str):
            return None
        if not all(v is None or isinstance(v, str) for v in (layerId, label)):
            return None
        if layerName in seen:
            return None
        seen.add(layerName)
        master, separator, rest = parentLayerName.partition("^")
        if not separator or not rest or master not in masterIds:
            return None
        if rest == "background" or rest.endswith("/background"):
            return None
        if parentLayerName in sourceLayers:
            return None
        targets.append((parentLayerName, layerId or layerName))
    return targets


def accept_replacements(glyph, found, masterIds, problems: list, gone=()) -> list:
    """Of the replacement glyphs ``found`` (``[(name, glyph)]``) of
    ``glyph``, those the export writes back as its bracket layers: their
    info as the import pass writes it (:func:`_bracket_targets`), and each
    layer going to a place of the parent that is free (no layer of the
    parent, no layer id of its sources, nothing another replacement takes:
    the first by name keeps it). The others are written as glyphs of their
    own, and said in ``problems``. ``gone``: the masters deleted in Hive
    (their bracket layers are no longer there, nor written)."""
    from . import glyphsimport as gi

    sourceLayers = {s.layerName for s in glyph.sources}
    taken = set(glyph.layers)
    takenIds = {gi.layer_id(s.layerName, glyph.layers.get(s.layerName)) for s in glyph.sources}
    accepted = []
    for name, replacement in sorted(found, key=lambda item: item[0]):
        targets = _bracket_targets(replacement, masterIds, sourceLayers, gone)
        if targets is None:
            problems.append(f"{name}: its bracket info is not the import's: written as a glyph")
            continue
        names = {n for n, _ in targets}
        ids = {i for _, i in targets}
        if (
            len(names) != len(targets)
            or len(ids) != len(targets)
            or names & taken
            or ids & takenIds
        ):
            problems.append(
                f"{name}: its bracket layers take the place of other layers of "
                f"{glyph.name}: written as a glyph"
            )
            continue
        taken |= names | {n + "/background" for n in names}
        takenIds |= ids
        accepted.append((name, replacement))
    return accepted


def _without(data: dict, *keys) -> dict:
    return {k: v for k, v in data.items() if k not in keys}


def _format(value) -> str:
    from . import glyphsimport as gi

    return str(gi.number(value))


def bracket_label(box: dict, axes, tags=None) -> str:
    """The name of a bracket layer, as the GlyphsApp panel labels it
    (``bracketLabel`` of ``client/plugin/glyphsapp.js``): ``[600]`` in a font
    of one axis with a lower bound only (HiveTest's); else Glyphs 3's
    ``[600‹wg]``, ``[wg‹300]``, ``[400‹wg‹600]``, axes in the font's order,
    separated by ``, `` (``wg`` for wght, ``wd`` for wdth, the tag else).
    ``box``: ``{axis: (min, max)}`` (:func:`_box`); ``axes``: ``[(name,
    min, max)]``."""
    tags = tags or {}
    names = [name for name, _, _ in axes if name in box]
    if not names:
        return "[]"
    if len(axes) == 1 and len(names) == 1:
        name, _, hi = axes[0]
        lo, top = box[name]
        if abs(top - hi) <= EPSILON:
            return f"[{_format(lo)}]"
    parts = []
    for name, axisLo, axisHi in axes:
        if name not in box:
            continue
        lo, hi = box[name]
        tag = tags.get(name)
        short = {"wght": "wg", "wdth": "wd"}.get(tag, tag or name)
        part = (f"{_format(lo)}‹" if abs(lo - axisLo) > EPSILON else "") + short
        part += f"‹{_format(hi)}" if abs(hi - axisHi) > EPSILON else ""
        parts.append(part)
    return "[" + ", ".join(parts) + "]"


def bracket_box(parentName: str, replacementName: str, info: dict, model) -> dict | None:
    """The range of a bracket: its rule's (the first condition set), else
    the one its info keeps (a parent not exported has no rule)."""
    from . import glyphsimport as gi

    rule = next(
        (r for r in model.rules if (r.substitutions or {}).get(parentName) == replacementName),
        None,
    )
    if rule is not None and rule.conditionSets:
        return _box(
            [(c.name, c.minValue, c.maxValue) for c in rule.conditionSets[0].conditions],
            model.axes,
        )
    return bracketsync.info_box(info, model.axes)


def to_glyphs_glyph(glyph, replacements, model: GlyphsModel, problems: list):
    """``(glyph as fontra-glyphs reads it from the template, properties)``.

    The glyph: its sources without the statuses and metrics keys the pass
    added, its customData empty (fontra-glyphs writes none of it), the
    bracket layers of its replacement glyphs back where fontra-glyphs reads
    them (``<master layer>^<name>``, the same layer ids); the implicit
    brackets left out. A source added to a replacement in Hive becomes a new
    bracket layer of its master.

    The properties, for :func:`write_properties`: the glyph's metrics keys,
    and for each layer (sources and bracket layers) its Glyphs layer id,
    status and metrics keys; the bracket layers of each replacement."""
    from . import glyphsimport as gi

    keyNames = (gi.STATUS, gi.METRICS_KEYS, INTERPOLATED_SOURCE)
    sources = [replace(s, customData=_without(s.customData, *keyNames)) for s in glyph.sources]
    layers = dict(glyph.layers)
    entries = []
    for source in glyph.sources:
        if source.customData.get(INTERPOLATED_SOURCE):
            continue  # a layer for the file only (fill_masters): no status, no key
        entries.append(
            {
                "layerId": gi.layer_id(source.layerName, glyph.layers.get(source.layerName)),
                "status": source.customData.get(gi.STATUS),
                "keys": dict(source.customData.get(gi.METRICS_KEYS) or {}),
                "default": source.locationBase == model.defaultMaster and not source.location,
            }
        )
    brackets = []
    interpolatedBrackets = []  # bracket layers made by fill_masters
    # The Glyphs layer ids taken (audit G3-2): the parent's layers, and the
    # bracket layers the import named. A layer id a source of a bracket made
    # in Hive keeps is written only when it is none of these, nor one given
    # already: else it would land on that layer (a master's) and replace it.
    usedIds = {gi.layer_id(n, L) for n, L in glyph.layers.items()}
    for _, replacement in replacements:
        for entry in (replacement.customData.get(gi.BRACKET) or {}).get("layers") or []:
            if isinstance(entry, dict):
                usedIds.add(entry.get("layerId") or entry.get("layerName"))
    for replacementName, replacement in replacements:
        info = replacement.customData.get(gi.BRACKET) or {}
        implicit = set(info.get("implicit") or [])
        known = {e.get("layerName"): e for e in info.get("layers") or []}
        layerName = next((e.get("name") for e in known.values() if e.get("name")), None)
        if layerName is None:
            # No layer of a .glyphs (a bracket made in Hive): named by its range.
            box = bracket_box(glyph.name, replacementName, info, model)
            layerName = bracket_label(box, model.axes, model.tags) if box else None
        ids = []
        for source in replacement.sources:
            if source.layerName in implicit or source.layerName not in replacement.layers:
                continue
            interpolated = bool(source.customData.get(INTERPOLATED_SOURCE))
            entry = known.get(source.layerName)
            if entry is not None:
                parentLayerName = entry["parentLayerName"]
                layerId = entry.get("layerId") or source.layerName
                new = False
            else:
                # The master the bracket's source is at, and the parent's source
                # there, based on it or placed there (audit G3R5-1), as the
                # bracket was made (bracketsync.master_source).
                masterId = next(
                    (
                        m
                        for m in model.masters
                        if bracketsync.master_source(
                            replace(replacement, sources=[source]), m, model.masters, model.defaults
                        )
                    ),
                    None,
                )
                master = (
                    bracketsync.master_source(glyph, masterId, model.masters, model.defaults)
                    if masterId is not None
                    else None
                )
                if master is None:
                    problems.append(
                        f"{replacementName}: source {source.name or source.layerName} "
                        "is not at a master: left out"
                    )
                    continue
                name = layerName or "[]"
                parentLayerName = f"{master.layerName}^{name}"
                if parentLayerName in layers:
                    problems.append(f"{replacementName}: two bracket layers {name}: one left out")
                    continue
                # The id fontra-glyphs gives the layer: the one it keeps
                # (a bracket made in Hive has one), else its own.
                kept = (replacement.layers[source.layerName].customData or {}).get(gi.GLYPHS_LAYER_ID)
                if isinstance(kept, str) and kept and kept not in usedIds:
                    layerId = kept
                else:
                    layerId = _new_layer_id(glyph.name, parentLayerName)
                    if isinstance(kept, str) and kept:
                        problems.append(
                            f"{replacementName}: the layer id {kept} its source keeps is taken by "
                            f"another layer of {glyph.name}: a new one is written"
                        )
                    if layerId in usedIds:
                        problems.append(f"{replacementName}: two bracket layers {name}: one left out")
                        continue
                    # fontra-glyphs reads the id from the layer: the new one.
                    layer = replacement.layers[source.layerName]
                    replacement = replace(
                        replacement,
                        layers={
                            **replacement.layers,
                            source.layerName: replace(
                                layer, customData={**(layer.customData or {}), gi.GLYPHS_LAYER_ID: layerId}
                            ),
                        },
                    )
                usedIds.add(layerId)
                new = True
            layers[parentLayerName] = replacement.layers[source.layerName]
            background = replacement.layers.get(source.layerName + "^background")
            if background is not None:
                layers[parentLayerName + "/background"] = background
            ids.append((layerId, new))
            if interpolated:
                interpolatedBrackets.append(layerId)
                continue  # for the file only: no status, no key
            entries.append(
                {
                    "layerId": layerId,
                    "status": source.customData.get(gi.STATUS),
                    "keys": dict(source.customData.get(gi.METRICS_KEYS) or {}),
                    "default": False,
                }
            )
        brackets.append({"name": replacementName, "info": info, "ids": ids})
    # What a layer of the file has that Fontra's has no place for (b, d, f):
    # out of the layers fontra-glyphs reads, by Glyphs layer id, for
    # write_properties.
    said: list = []
    layers, layerExtras = layer_extras_out(layers, said)
    if said:
        problems.append(
            f"{glyph.name}: not written, not of the type GlyphsApp reads: {', '.join(sorted(set(said)))}"
        )
    # e: the components whose alignment Hive sets (automatic too): the
    # export does not freeze them (freeze_components, align_like_masters).
    alignmentSet = alignment_set(layers)
    properties = {
        "keys": dict(glyph.customData.get(gi.METRICS_KEYS) or {}),
        "layers": entries,
        "brackets": brackets,
        # c: the glyph's properties (None: as the file has them), and its
        # lock: Fontra's, when Hive knows the file's (the import's GLYPH key,
        # or a lock set in Hive), else as the file has it.
        "glyph": copy.deepcopy(glyph.customData.get(gi.GLYPH)),
        "locked": bool(glyph.customData.get(gi.LOCKED)),
        "lockKnown": gi.GLYPH in glyph.customData or bool(glyph.customData.get(gi.LOCKED)),
        # b: the glyph's userData (None: as the file has it).
        "userData": copy.deepcopy(glyph.customData.get(gi.USER_DATA)),
        "layerExtras": layerExtras,
        "alignmentSet": alignmentSet,
        "interpolatedBrackets": interpolatedBrackets,
    }
    return replace(glyph, sources=sources, layers=layers, customData={}), properties


# The keys of a layer's customData that go to the file by write_properties,
# never through fontra-glyphs.
LAYER_EXTRA_KEYS = (
    "com.fontrahive.glyphs.userData",
    "com.fontrahive.glyphs.annotations",
    "com.fontrahive.glyphs.layerAttributes",
)


COMPONENT_ALIGNMENT = "com.glyphsapp.component.alignment"


def alignment_set(layers: dict) -> dict:
    """``{(Glyphs layer id, "" or "background"): {index, …}}``: the
    components (their rank among the layer's components) whose alignment
    is set in Hive (fontra-glyphs' key, automatic ``0`` too), which the
    export leaves as they are (e, g3-s4)."""
    from . import glyphsimport as gi

    out = {}
    for layerName, layer in layers.items():
        indices = {
            i for i, c in enumerate(layer.glyph.components) if COMPONENT_ALIGNMENT in (c.customData or {})
        }
        if not indices:
            continue
        if gi.is_background(layerName):
            base = layerName[: -len("background") - 1]
            key = (gi.layer_id(base, layers.get(base)), "background")
        else:
            key = (gi.layer_id(layerName, layer), "")
        out[key] = indices
    return out


COMPONENT_ANCHOR = "com.glyphsapp.component.anchor"
# GlyphsApp 3's alignment of a component: -1 off, 0 automatic, 1 forced.
COMPONENT_ALIGNMENTS = (-1, 0, 1)


def components_checked(layer, said: list | None = None):
    """The layer with each component's alignment and anchor (e) as
    GlyphsApp reads them (audit G3R-12): an alignment that is not -1, 0 or
    1, an anchor that is not a text, left out (fontra-glyphs would write
    them as they are) and said."""
    components, changed = [], False
    for component in layer.glyph.components:
        data = component.customData or {}
        bad = []
        alignment = data.get(COMPONENT_ALIGNMENT)
        if COMPONENT_ALIGNMENT in data and (
            isinstance(alignment, bool) or alignment not in COMPONENT_ALIGNMENTS
        ):
            bad.append(COMPONENT_ALIGNMENT)
        if COMPONENT_ANCHOR in data and not isinstance(data[COMPONENT_ANCHOR], str):
            bad.append(COMPONENT_ANCHOR)
        if bad:
            if said is not None:
                said.extend(f"{component.name}: {'alignment' if k == COMPONENT_ALIGNMENT else 'anchor'}" for k in bad)
            component = replace(component, customData={k: v for k, v in data.items() if k not in bad})
            changed = True
        components.append(component)
    if not changed:
        return layer
    return replace(layer, glyph=replace(layer.glyph, components=components))


def layer_extras_out(layers: dict, said: list | None = None) -> tuple[dict, dict]:
    """``(layers without the extra keys, {Glyphs layer id: extras})``: what
    Hive keeps of a layer of the file that fontra-glyphs does not write
    (:data:`LAYER_EXTRA_KEYS`), taken out of the layers so that fontra-glyphs
    sees the layers as before, and given by layer id to
    :func:`write_properties`."""
    from . import glyphsimport as gi

    out, extras = {}, {}
    for layerName, layer in layers.items():
        layer = components_checked(layer, said)
        custom = layer.customData or {}
        mine = {k: copy.deepcopy(v) for k, v in custom.items() if k in LAYER_EXTRA_KEYS}
        if mine:
            layer = replace(layer, customData={k: v for k, v in custom.items() if k not in LAYER_EXTRA_KEYS})
        # f: the anchors' orientations, out of their customData (which
        # fontra-glyphs writes into the anchor's userData).
        orientations = []
        if any(gi.ORIENTATION in (a.customData or {}) for a in layer.glyph.anchors):
            anchors = []
            for anchor in layer.glyph.anchors:
                data = anchor.customData or {}
                orientations.append((anchor.name, data.get(gi.ORIENTATION)))
                if gi.ORIENTATION in data:
                    anchor = replace(anchor, customData={k: v for k, v in data.items() if k != gi.ORIENTATION})
                anchors.append(anchor)
            layer = replace(layer, glyph=replace(layer.glyph, anchors=anchors))
        if orientations and not gi.is_background(layerName):
            mine[ORIENTATIONS] = orientations
        if mine and not gi.is_background(layerName):
            extras[gi.layer_id(layerName, layer)] = mine
        out[layerName] = layer
    return out, extras


# The orientations of a layer's anchors in its extras: [(name, value or None)].
ORIENTATIONS = "orientations"


def write_orientations(rawLayer: dict, orientations, original: dict | None) -> None:
    """The orientation of each anchor of the file's layer (f): Hive's when
    it has one ("left" taken off: GlyphsApp's default), else what the file
    had for an anchor of that name (glyphsLib leaves it out of a layer that
    fontra-glyphs writes)."""
    from . import glyphsimport as gi

    given = {}
    for name, value in orientations or []:
        given.setdefault(name, []).append(value)
    before = {}
    for rawAnchor in (original or {}).get("anchors") or []:
        if isinstance(rawAnchor, dict):
            before.setdefault(rawAnchor.get("name"), []).append(rawAnchor.get("orientation"))
    seen = {}
    for rawAnchor in rawLayer.get("anchors") or []:
        if not isinstance(rawAnchor, dict):
            continue
        name = rawAnchor.get("name")
        rank = seen.get(name, 0)
        seen[name] = rank + 1
        values = given.get(name) or []
        value = values[rank] if rank < len(values) else None
        if value is None:
            kept = before.get(name) or []
            value = kept[rank] if rank < len(kept) else None
            if value is None or "orientation" in rawAnchor:
                continue
        if value in gi.ORIENTATIONS and value != "left":
            if rawAnchor.get("orientation") != value:
                _put(rawAnchor, "orientation", value)
        else:
            rawAnchor.pop("orientation", None)


def kept_user_data(want, said: list | None = None) -> dict:
    """What Hive keeps of a userData (b), as it may be written: never the
    mark of a layer Hive interpolated (:data:`fontra_hive.glyphsimport.
    INTERPOLATED`, only :func:`mark_interpolated` writes it) nor a key of
    fontra-glyphs (``xyz.fontra.*``: the Fontra names of a source and of
    its layer, read again at the import). Audit G3R-2: a forged mark took a
    master layer away at the next import. A userData that is not a dict, a
    key that is not a name: left out. ``said``: what was left out."""
    from . import glyphsimport as gi

    if not isinstance(want, dict):
        if want is not None and said is not None:
            said.append("userData not of its form")
        return {}
    out = {}
    for key, value in want.items():
        if not isinstance(key, str) or key == gi.INTERPOLATED or key.startswith(gi.USER_DATA_OF_FONTRA_GLYPHS):
            if said is not None:
                said.append(f"userData.{key}")
            continue
        out[key] = value
    return out


def _write_user_data(raw: dict, want, said: list | None = None) -> bool:
    """The userData of the file's object ``raw`` (font, glyph or layer) as
    Hive keeps it (``want``, through :func:`kept_user_data`), the keys
    fontra-glyphs manages and the mark of an interpolated layer as the file
    has them. Nothing when the same."""
    from . import glyphsimport as gi

    want = kept_user_data(want, said)
    current = raw.get("userData") if isinstance(raw.get("userData"), dict) else {}
    if gi.kept_user_data(current, drop=(gi.INTERPOLATED,)) == (want or {}):
        return False
    managed = {
        k: v
        for k, v in current.items()
        if str(k).startswith(gi.USER_DATA_OF_FONTRA_GLYPHS) or k == gi.INTERPOLATED
    }
    value = {**copy.deepcopy(want or {}), **managed}
    if value:
        _put(raw, "userData", {k: value[k] for k in sorted(value)})
    else:
        raw.pop("userData", None)
    return True


# The values GlyphsApp 3 writes for a glyph's case and direction
# (GlyphsFileFormatv3.md; the panel's choices).
GLYPH_CASES = ("noCase", "upper", "lower", "smallCaps", "minor", "other")
GLYPH_DIRECTIONS = ("LTR", "RTL", "BIDI", "VTR", "VTL")
GLYPH_TEXT_KEYS = ("category", "subCategory", "script", "production", "note")


def glyph_property_ok(key: str, value) -> bool:
    """A glyph's property (c) of the type GlyphsApp reads (audit G3R-12):
    a text for the category, sub-category, script, production name and
    note; a list of texts for the tags; one of GlyphsApp 3's values for the
    case and the direction."""
    if key in GLYPH_TEXT_KEYS:
        return isinstance(value, str)
    if key == "tags":
        return isinstance(value, list) and all(isinstance(t, str) for t in value)
    if key == "case":
        return value in GLYPH_CASES
    if key == "direction":
        return value in GLYPH_DIRECTIONS
    return False


def write_glyph_properties(raw: dict, properties: dict, said: list | None = None) -> None:
    """A glyph's properties (c) into the file's glyph: each one Hive has is
    written, each one Hive took off (None) taken off, the others as the
    file has them; ``locked = 1`` from Fontra's lock when Hive knows the
    file's (:func:`to_glyphs_glyph`). A value not of the type GlyphsApp
    reads is not written (the file's stays) and is said (``said``)."""
    from . import glyphsimport as gi

    want = properties.get("glyph")
    if isinstance(want, dict):
        for key in gi.GLYPH_PROPERTY_KEYS:
            if key not in want:
                continue
            value = want[key]
            if value is None or value == "" or value == []:
                raw.pop(key, None)
            elif not glyph_property_ok(key, value):
                if said is not None:
                    said.append(key)
            elif raw.get(key) != value:
                _put(raw, key, copy.deepcopy(value))
    if properties.get("locked"):
        if gi.number(raw.get("locked", 0)) != 1:
            _put(raw, "locked", 1)
    elif properties.get("lockKnown"):
        raw.pop("locked", None)


def write_layer_extras(rawLayer: dict, extras: dict, said: list | None = None) -> None:
    """The extras of a layer (b, d, f) into the file's layer. ``said``: the
    keys Hive keeps that are never written from there (a bracket's or a
    brace's ``attr``, G3R-1), for the export's problems."""
    from . import glyphsimport as gi

    if gi.USER_DATA in extras:
        _write_user_data(rawLayer, extras[gi.USER_DATA], said)
    if gi.ANNOTATIONS in extras:
        if rawLayer.get("annotations") != extras[gi.ANNOTATIONS]:
            _put(rawLayer, "annotations", copy.deepcopy(extras[gi.ANNOTATIONS]))
    if gi.LAYER_ATTRIBUTES in extras:
        write_layer_attributes(rawLayer, extras[gi.LAYER_ATTRIBUTES] or {}, said)


def kept_attributes(want, said: list | None = None) -> dict:
    """What Hive keeps of a layer's attributes (d), as it may be written:
    never ``axisRules`` nor ``coordinates`` (:data:`fontra_hive.glyphsimport.
    MANAGED_ATTR`, which make a bracket or a brace layer: the export and
    fontra-glyphs write them, from the bracket's info and the source's
    place). A key that is not a name, an ``attr`` that is not a dict: left
    out. Audit G3R-1: a forged ``attr`` made a master a bracket layer."""
    from . import glyphsimport as gi

    if not isinstance(want, dict):
        if want is not None and said is not None:
            said.append("layer attributes not of their form")
        return {}
    out = {k: v for k, v in want.items() if k in ("attr", *gi.VERTICAL_KEYS)}
    attr = want.get("attr")
    if attr is not None:
        if not isinstance(attr, dict):
            out.pop("attr")
            if said is not None:
                said.append("attr not of its form")
        else:
            dropped = sorted(str(k) for k in attr if k in gi.MANAGED_ATTR or not isinstance(k, str))
            if dropped and said is not None:
                said.extend(f"attr.{k}" for k in dropped)
            kept = {k: v for k, v in attr.items() if isinstance(k, str) and k not in gi.MANAGED_ATTR}
            if kept:
                out["attr"] = kept
            else:
                out.pop("attr")
    return out


def write_layer_attributes(rawLayer: dict, want: dict, said: list | None = None) -> None:
    """A layer's attributes and vertical metrics (d), as Hive keeps them;
    what a bracket or a brace layer has in ``attr`` (written by Hive and
    fontra-glyphs) stays, and is never written from what Hive keeps
    (:func:`kept_attributes`)."""
    from . import glyphsimport as gi

    want = kept_attributes(want, said)
    if gi.layer_attributes(rawLayer) == want:
        return
    attr = rawLayer.get("attr") if isinstance(rawLayer.get("attr"), dict) else {}
    managed = {k: v for k, v in attr.items() if k in gi.MANAGED_ATTR}
    value = {**copy.deepcopy(want.get("attr") or {}), **managed}
    if value:
        _put(rawLayer, "attr", {k: value[k] for k in sorted(value)})
    else:
        rawLayer.pop("attr", None)
    for key in gi.VERTICAL_KEYS:
        if want.get(key) is not None:
            _put(rawLayer, key, want[key])
        else:
            rawLayer.pop(key, None)


def write_font_extras(
    rawFont: dict, fontCustom: dict, *, package: bool, original: dict, said: list | None = None
) -> bool:
    """The font's userData and DisplayStrings (b) into the file's font
    level, when Hive has them (an absent key: as the file has it). A
    ``.glyphspackage`` keeps its DisplayStrings in ``UIState.plist``, which
    the export does not write: only when its ``fontinfo.plist`` had them."""
    from . import glyphsimport as gi

    changed = False
    if gi.USER_DATA in fontCustom:
        changed |= _write_user_data(rawFont, fontCustom[gi.USER_DATA], said)
    strings = fontCustom.get(gi.DISPLAY_STRINGS)
    if strings is not None and (not package or "DisplayStrings" in original):
        if rawFont.get("DisplayStrings") != strings:
            _put(rawFont, "DisplayStrings", list(strings))
            changed = True
    return changed


# A glyph source the export adds for a master the glyph has no source at
# (fill_masters): its customData says so to to_glyphs_glyph, never written.
INTERPOLATED_SOURCE = "com.fontrahive.export.interpolated"


def masters_present(glyph, target) -> set:
    """The ids of the file's masters where ``glyph`` has a source."""
    from fontra.core.varutils import locationToTuple, makeDenseLocation

    present = set()
    for source in glyph.sources:
        try:
            location = target._getSourceLocation(source)
        except KeyError:
            continue
        location = {k: v for k, v in location.items() if k in target.axisNames}
        masterId = target.masterIDByLocationTuple.get(
            locationToTuple(makeDenseLocation(location, target.defaultLocation))
        )
        if masterId is not None and not (set(source.location) - set(target.axisNames)):
            present.add(masterId)
    return present


async def fill_masters(glyph, target, interpolator, model: GlyphsModel, problems: list, parentMasters=None):
    """``(glyph, [master id…])``: the glyph with a source and a layer for each
    master of the file it has no source at, its drawing interpolated there
    by Hive (constat of Jérémie, 11 December 2026: a master of Hive that only
    a few glyphs have was written as a master GlyphsApp found empty, so
    incompatible, in all the others). GlyphsApp wants a layer per master in
    every glyph. Coordinates, positions and the width are rounded to whole
    units (as GlyphsApp's *Re-interpolate* does on its grid); the components'
    automatic alignment is off (GlyphsApp would move them); the anchors and
    components keep the default source's customData. The layer is marked in
    the file (:data:`fontra_hive.glyphsimport.INTERPOLATED`, with a print of
    its drawing): an import takes it out again unless it was changed in
    GlyphsApp. A Glyphs 2 file, a smart glyph or a glyph without source:
    nothing (said for a smart glyph).

    ``parentMasters``: ``glyph`` is a bracket's, and these are the masters its
    parent has a layer at in the file: the bracket is given one at each of
    them, no more (lot g3-corr9: a master its parent was given after the
    bracket was made). A bracket layer missing there would be read as the
    parent's own drawing, by GlyphsApp and by an import. So a drawing that
    does not interpolate is copied, as :func:`bracketsync.filled_layers`
    does: the only source of the bracket; or, said, its default source."""
    from fontra.core.classes import GlyphSource, Layer
    from fontTools.misc.roundTools import otRound

    from . import glyphsimport as gi

    if model.version != 3 or not glyph.sources:
        return glyph, []
    present = masters_present(glyph, target)
    missing = [
        m for m in target.locationByMasterID
        if m not in present and (parentMasters is None or m in parentMasters)
    ]
    if not missing:
        return glyph, []
    names = {m.id: m.name for m in target.gsFont.masters}
    if glyph.axes:
        problems.append(
            f"{glyph.name}: a smart glyph without a layer at {', '.join(names.get(m, m) for m in missing)}: "
            "not interpolated, GlyphsApp finds its masters incompatible"
        )
        return glyph, []
    default = next(
        (s for s in glyph.sources if s.locationBase == model.defaultMaster and not s.location),
        glyph.sources[0],
    )
    defaultGlyph = glyph.layers[default.layerName].glyph
    sources, layers, made = list(glyph.sources), dict(glyph.layers), []
    isBracket = parentMasters is not None
    instancer, failed = None, None
    try:
        if not (isBracket and len(glyph.sources) == 1):
            instancer = await interpolator.getGlyphInstancer(glyph.name)
    except Exception as error:
        failed = error
    if failed is not None and not isBracket:
        error = failed
        problems.append(f"{glyph.name}: no layer at {', '.join(names.get(m, m) for m in missing)}: {error}")
        return glyph, []
    for masterId in missing:
        if masterId in layers:
            problems.append(f"{glyph.name}: a layer named {masterId} is in the way: master {names.get(masterId)} left empty")
            continue
        static, error = defaultGlyph, failed
        if instancer is not None:
            try:
                static = instancer.instantiate(dict(target.locationByMasterID[masterId])).glyph
            except Exception as e:
                error = e
        if error is not None:
            where = names.get(masterId, masterId)
            if not isBracket:
                problems.append(
                    f"{glyph.name}: no layer at {where}, and it cannot be interpolated "
                    f"({error}): GlyphsApp finds its masters incompatible"
                )
                continue
            problems.append(
                f"{glyph.name}: no source at {where}, and it cannot be interpolated there "
                f"({error}): a copy of its drawing at "
                f"{names.get(default.locationBase) or default.name or default.layerName} is written"
            )
        components = []
        for i, component in enumerate(static.components):
            t = component.transformation
            components.append(
                replace(
                    component,
                    transformation=replace(t, translateX=otRound(t.translateX), translateY=otRound(t.translateY)),
                    customData=bracketsync.filled_component_data(defaultGlyph.components, i),
                )
            )
        byName = {}
        for anchor in defaultGlyph.anchors:
            byName.setdefault(anchor.name, []).append(anchor)
        anchors, seen = [], {}
        for anchor in static.anchors:
            rank = seen.get(anchor.name, 0)
            seen[anchor.name] = rank + 1
            same = byName.get(anchor.name) or []
            data = dict(same[rank].customData) if rank < len(same) else {}
            anchors.append(replace(anchor, x=otRound(anchor.x), y=otRound(anchor.y), customData=data))
        static = replace(
            static,
            path=static.path.rounded(),
            components=components,
            anchors=anchors,
            guidelines=[],
            xAdvance=otRound(static.xAdvance or 0),
        )
        sources.append(
            GlyphSource(name="", layerName=masterId, locationBase=masterId, customData={INTERPOLATED_SOURCE: True})
        )
        layers[masterId] = Layer(glyph=static)
        made.append(masterId)
    if not made:
        return glyph, []
    return replace(glyph, sources=sources, layers=layers), made


def mark_interpolated(rawGlyphs: list, model: GlyphsModel, names: dict) -> list[str]:
    """The mark of each layer :func:`fill_masters` made, in its userData:
    the print of its drawing as written (:func:`fontra_hive.glyphsimport.
    drawing_print`). Returns ``glyph/master name`` for the report."""
    from . import glyphsimport as gi

    said = []
    for raw in rawGlyphs:
        masters = model.interpolated.get(raw.get("glyphname")) or []
        brackets = set((model.glyphs.get(raw.get("glyphname")) or {}).get("interpolatedBrackets") or [])
        if not masters and not brackets:
            continue
        for layer in raw.get("layers") or []:
            if (layer.get("layerId") in masters and not layer.get("associatedMasterId")) or layer.get("layerId") in brackets:
                userData = dict(layer.get("userData") or {})
                userData[gi.INTERPOLATED] = gi.drawing_print(layer)
                _put(layer, "userData", {k: userData[k] for k in sorted(userData)})
                said.append(f"{raw['glyphname']}/{names.get(layer['layerId'], layer['layerId'])}")
    return said


def _new_layer_id(glyphName: str, layerName: str) -> str:
    """The id fontra-glyphs gives a new layer (``getLayerId``)."""
    import hashlib
    import uuid

    h = hashlib.sha1(f"{glyphName}/{layerName}".encode("utf-8")).digest()
    return str(uuid.UUID(bytes=h[:16])).upper()


def same_for_glyphs(current, glyph) -> bool:
    """The same glyph for the file, the glyph's customData aside (the color
    fontra-glyphs reads there is written by :func:`write_properties`)."""
    return replace(current, customData={}) == replace(glyph, customData={})


def _put(data: dict, key: str, value) -> None:
    """Set ``key``; a new key goes where Glyphs writes it (its keys are in
    alphabetical order)."""
    if key in data:
        data[key] = value
        return
    items = list(data.items())
    index = next((i for i, (k, _) in enumerate(items) if k > key), len(items))
    items.insert(index, (key, value))
    data.clear()
    data.update(items)


def _status_color(value, definitions):
    """The Glyphs color of a status, or None."""
    from . import glyphsimport as gi

    if value is None:
        return None
    definition = next((d for d in definitions if d.get("value") == value), None)
    if definition is None or not definition.get("color"):
        return None
    color = gi.glyphs_color(definition["color"])
    return color if isinstance(color, int) else tuple(color)


def _set_color(raw: dict, color) -> None:
    if color is None:
        raw.pop("color", None)
    else:
        _put(raw, "color", color)


def _set_keys(raw: dict, keys: dict, version: int) -> bool:
    from . import glyphsimport as gi

    if gi.metrics_keys(raw, version) == keys:
        return False
    for side, key in gi.METRICS_KEY_NAMES[version].items():
        if side in keys:
            _put(raw, key, keys[side])
        else:
            raw.pop(key, None)
    return True


def _box(conditions, axes) -> dict:
    """``{axis: (min, max)}`` for the axes a rule narrows, open ends at the
    axis' extremes. ``conditions``: ``[(axis, min, max)]``."""
    extremes = {name: (lo, hi) for name, lo, hi in axes}
    box = {}
    for name, lo, hi in conditions:
        if name not in extremes:
            continue
        axisLo, axisHi = extremes[name]
        value = (axisLo if lo is None else lo, axisHi if hi is None else hi)
        if any(abs(a - b) > EPSILON for a, b in zip(value, (axisLo, axisHi))):
            box[name] = value
    return box


def _same_box(a: dict, b: dict) -> bool:
    return set(a) == set(b) and all(
        abs(x - y) <= EPSILON for k in a for x, y in zip(a[k], b[k])
    )


def _axis_rules(box: dict, axes) -> list:
    """Glyphs 3's ``axisRules``: one entry per axis of the font."""
    from . import glyphsimport as gi

    rules = []
    for name, lo, hi in axes:
        rule = {}
        if name in box:
            rmin, rmax = box[name]
            if abs(rmin - lo) > EPSILON:
                rule["min"] = gi.number(rmin)
            if abs(rmax - hi) > EPSILON:
                rule["max"] = gi.number(rmax)
        rules.append(rule)
    while rules and not rules[-1]:
        rules.pop()
    return rules


def braces_back(glyph, original: dict, model: GlyphsModel, problems: list):
    """A brace layer of a project imported before 44081ae (audit G3-11):
    fontra-glyphs had dropped its place (a glyph's only brace layer, in a
    font of two axes or more), its source sits at no place at all. The
    template still has the layer, its id and its coordinates: the source
    takes the place of the file back, and the export says it."""
    from . import glyphsimport as gi

    rawLayers = {L.get("layerId"): L for L in original.get("layers") or [] if isinstance(L, dict)}
    names = [n for n, _, _ in model.axes]
    ranged = {n for n, lo, hi in model.axes if abs(hi - lo) > EPSILON}
    sources, changed = [], False
    for source in glyph.sources:
        if source.locationBase is None and not source.location:
            rawLayer = rawLayers.get(gi.layer_id(source.layerName, glyph.layers.get(source.layerName)))
            place = gi.brace_location(rawLayer, model.version, names) if rawLayer is not None else None
            place = {k: v for k, v in (place or {}).items() if k in ranged}
            if place:
                source = replace(source, location=place)
                changed = True
                problems.append(
                    f"{glyph.name}: its brace layer {rawLayer.get('name') or source.layerName} had lost "
                    "its place at an import before 8 December 2026: written at its place in the .glyphs"
                )
        sources.append(source)
    return replace(glyph, sources=sources) if changed else glyph


FEATURE_FOR_VARIATIONS = "Feature for Feature Variations"


# What the .glyphs export says of a project without the option (lot g3-s5c):
# a note, no error: the export is made.
NOT_COMPATIBLE_NOTE = (
    "This project is not GlyphsApp-compatible: its conditional substitution rules are written as rules, "
    "not as bracket layers (bracket layers that came from GlyphsApp are kept). "
    "An admin can turn GlyphsApp-compatible on in Project settings."
)


def hand_rules_said(rules, glyphNames, compatible: bool = True) -> list[str]:
    """The pairs of rules made by hand (before every pair was a bracket,
    Jérémie's decision of 9 December 2026, point 4): a pair whose
    replacement is not one of its parent's bracket glyphs is no bracket
    layer, and GlyphsApp has nothing else for it: not written into the
    ``.glyphs``. One sentence per rule, with what to do. ``compatible``:
    the project is GlyphsApp-compatible (lot g3-s5); without the option, a
    rule stays a rule, as in G2: the sentence says so, with no *Make it a
    bracket*."""
    said = []
    for rule in rules or []:
        pairs = [
            f"{parent} → {target}"
            for parent, target in (getattr(rule, "substitutions", None) or {}).items()
            if isinstance(target, str)
            and target
            and not (
                (match := REPLACEMENT_NAME.fullmatch(target)) is not None
                and match["parent"] == parent
                and target in glyphNames
            )
        ]
        if pairs:
            name = getattr(rule, "name", None) or "a rule without name"
            said.append(
                f"rule {name} ({', '.join(pairs)}): made by hand, not written into the .glyphs; "
                "Make it a bracket in the GlyphsApp panel of its glyph"
                if compatible
                else f"rule {name} ({', '.join(pairs)}): not written into the .glyphs as bracket layers "
                "(only the bracket layers that came from GlyphsApp go back as such; "
                "the project is not GlyphsApp-compatible)"
            )
    return said


def write_feature_tags(
    rawFont: dict, substitutions, template: dict | None = None, kept: list | None = None
) -> list[str]:
    """*Feature for Feature Variations* of the file (Jérémie's decision of
    11 December 2026, g3-corr4, point 3): a bracket goes with rvrn, as in
    GlyphsApp, so the file says rvrn, GlyphsApp's default: no parameter,
    whatever the rules' ``featureTags`` (Font info's *Rule processing*)
    say; when they say another, it is said. Unless the font's brackets go
    with another feature, read as the server reads it
    (``bracketsync.bracket_feature_tags``, G3R2-3): the parameter Hive keeps
    (``kept``: ``com.fontrahive.glyphs.customParameters``), else the one of
    the original ``.glyphs`` (``template``, the file as it was imported).
    The original's parameter is written as it has it, at its place, when it
    says the same (or Hive keeps none): the round trip stays the same file;
    Hive's otherwise. A rule processing other than the brackets' feature is
    said. Returns what is said."""
    rules = getattr(substitutions, "rules", None)
    tags = [t for t in getattr(substitutions, "featureTags", None) or [] if isinstance(t, str)]
    words = " ".join(tags) if tags else "none"
    parameters = [p for p in rawFont.get("customParameters") or []]

    def ffv(items):
        return [p for p in items or [] if isinstance(p, dict) and p.get("name") == FEATURE_FOR_VARIATIONS]

    found = ffv(parameters)
    chosen = ffv((template or {}).get("customParameters"))
    keptValue = bracketsync.ffv_value(kept)
    value = bracketsync.bracket_feature_tags(
        {bracketsync.CUSTOM_PARAMETERS: kept or []}, (template or {}).get("customParameters")
    )[0]
    if chosen and (keptValue is None or keptValue == bracketsync.ffv_value(chosen)):
        entries, whose = chosen, "kept as the original .glyphs has it"
    elif keptValue is not None:
        entries, whose = ffv(kept), "written as Hive keeps it"
    else:
        entries, whose = [], None
    said = []
    if entries:
        if found != entries:
            first = parameters.index(found[0]) if found else len(parameters)
            parameters = [p for p in parameters if p not in found]
            parameters[first:first] = copy.deepcopy(entries)
            _put(rawFont, "customParameters", parameters)
        if rules and tags != [value]:
            said.append(f"rules: Feature for Feature Variations {whose} ({value}); Hive's Rule processing is {words}")
        return said
    if found:
        parameters = [p for p in parameters if p not in found]
        if parameters:
            _put(rawFont, "customParameters", parameters)
        else:
            rawFont.pop("customParameters", None)
    if rules and tags != ["rvrn"]:
        said.append(
            f"rules: written with rvrn (no Feature for Feature Variations), as GlyphsApp does for "
            f"bracket layers; Hive's Rule processing is {words}"
        )
    return said


def _full_coordinates(raw: dict, axes) -> None:
    """A brace layer fontra-glyphs wrote has one coordinate per axis of the
    font, which leaves out the file's axes without range: Glyphs reads one
    per axis of the file (audit G3-3). Their value goes back in its place."""
    flat = [i for i, (_, lo, hi) in enumerate(axes) if abs(hi - lo) <= EPSILON]
    if not flat:
        return
    for layer in raw.get("layers") or []:
        attr = layer.get("attr")
        values = attr.get("coordinates") if isinstance(attr, dict) else None
        if not isinstance(values, list) or len(values) != len(axes) - len(flat):
            continue
        rest = iter(values)
        attr["coordinates"] = [
            _glyphs_number(axes[i][1]) if i in flat else next(rest) for i in range(len(axes))
        ]


def _glyphs_number(value):
    from . import glyphsimport as gi

    return gi.number(value)


def write_properties(raw: dict, model: GlyphsModel, problems: list) -> bool:
    """Write into a glyph of the file (its raw data) what the ``.fontra``
    says that fontra-glyphs does not write: the export flag, the colors, the
    metrics keys, the rule of its bracket layers. What did not change in
    Hive stays as the template wrote it (the color it had, for a status not
    changed). True when the glyph changed."""
    from . import glyphsimport as gi

    name = raw.get("glyphname")
    properties = model.glyphs.get(name)
    if properties is None:
        return False
    version = model.version
    before = copy.deepcopy(raw)
    _full_coordinates(raw, model.axes)
    rawLayers = {L.get("layerId"): L for L in raw.get("layers", []) or []}

    if name in model.skipped:
        if gi.number(raw.get("export", 1)) != 0:
            _put(raw, "export", 0)
    elif gi.number(raw.get("export", 1)) == 0:
        raw.pop("export", None)

    _set_keys(raw, properties["keys"], version)
    # c: the glyph's properties and its lock.
    said: list = []
    write_glyph_properties(raw, properties, said)
    if said:
        problems.append(
            f"{name}: not written, not of the type GlyphsApp reads: {', '.join(said)} (the file's kept)"
        )
    # b: the glyph's userData; a layer's extras (b, d, f).
    if properties.get("userData") is not None:
        said: list = []
        _write_user_data(raw, properties["userData"], said)
        if said:
            problems.append(
                f"{name}: not written from what Hive keeps of the glyph's userData: "
                f"{', '.join(sorted(set(said)))} (Hive and fontra-glyphs write these themselves)"
            )
    for layerId, extras in (properties.get("layerExtras") or {}).items():
        if layerId in rawLayers:
            said: list = []
            write_layer_extras(rawLayers[layerId], extras, said)
            if said:
                problems.append(
                    f"{name}: layer {layerId}: not written from what Hive keeps of the file's layer: "
                    f"{', '.join(sorted(set(said)))} (Hive and GlyphsApp write these themselves)"
                )
    # f: the orientations of the anchors, Hive's or the file's.
    originals = properties.get("originalLayers") or {}
    for layerId, rawLayer in rawLayers.items():
        extras = (properties.get("layerExtras") or {}).get(layerId) or {}
        if extras.get(ORIENTATIONS) or originals.get(layerId):
            write_orientations(rawLayer, extras.get(ORIENTATIONS), originals.get(layerId))
    entries = [e for e in properties["layers"] if e["layerId"] in rawLayers]
    for entry in entries:
        _set_keys(rawLayers[entry["layerId"]], entry["keys"], version)

    # Colors: only when a status changed in Hive.
    glyphColor = gi.color_key(raw.get("color"))
    now = {e["layerId"]: e["status"] for e in entries}
    was = {}
    for entry in entries:
        key = gi.color_key(rawLayers[entry["layerId"]].get("color"))
        was[entry["layerId"]] = gi.status_of_color(
            glyphColor if key is None else key, model.definitions
        )
    if now != was and entries:
        values = list(now.values())
        if all(v == values[0] for v in values):
            _set_color(raw, _status_color(values[0], model.definitions))
            for layerId in now:
                rawLayers[layerId].pop("color", None)
        else:
            default = next((e for e in entries if e["default"]), entries[0])
            main = default["status"]
            _set_color(raw, _status_color(main, model.definitions))
            for layerId, value in now.items():
                if value != main and value is not None:
                    _set_color(rawLayers[layerId], _status_color(value, model.definitions))
                else:
                    rawLayers[layerId].pop("color", None)

    # Bracket layers: the rule, when it changed in Hive (and on new ones).
    for bracket in properties["brackets"]:
        replacementName, info = bracket["name"], bracket["info"]
        rule = next(
            (r for r in model.rules if (r.substitutions or {}).get(name) == replacementName),
            None,
        )
        originalBox = bracketsync.info_box(info, model.axes)
        if rule is not None and rule.conditionSets:
            if len(rule.conditionSets) > 1:
                problems.append(f"{replacementName}: only the rule's first condition set is written")
            box = _box(
                [(c.name, c.minValue, c.maxValue) for c in rule.conditionSets[0].conditions],
                model.axes,
            )
        else:
            box = originalBox  # no rule (a glyph not exported): as imported
        if box is None:
            continue
        said = False
        for layerId, new in bracket["ids"]:
            rawLayer = rawLayers.get(layerId)
            if rawLayer is None:
                continue
            # The range the file's layer has: as it is when the rule says the
            # same. A layer fontra-glyphs wrote new (a skeleton) has none yet.
            layerBox = _layer_box(rawLayer, version, model.axes)
            if not new and layerBox is not None and _same_box(box, layerBox):
                continue
            # A project imported before 8 December 2026 (audit G3-6): its rule
            # may have been made with the axes in another order. The layer
            # still has its info's range (nothing changed in the file), and
            # the rule is that range read with the axes in another order:
            # the layer is kept, and the export says it.
            if (
                not new
                and layerBox is not None
                and originalBox is not None
                and _same_box(layerBox, originalBox)
                and _misread(rawLayer, version, model.axes, box)
            ):
                if not said:
                    problems.append(
                        f"{replacementName}: its rule reads the axes of its bracket layers in another "
                        "order (a project imported before 8 December 2026): its layers are kept as "
                        "the file has them; import the .glyphs again into a branch to make the rule right"
                    )
                    said = True
                continue
            if version != 3:
                problems.append(f"{name}: a bracket rule is not written into a Glyphs 2 file")
                continue
            if (
                not said
                and isinstance(info, dict)
                and "axes" in info
                and originalBox is not None
                and not _same_box(box, originalBox)
            ):
                problems.append(
                    f"{replacementName}: its range in the GlyphsApp panel is not its rule's: "
                    "the rule's is written"
                )
                said = True
            attr = dict(rawLayer.get("attr") or {})
            attr["axisRules"] = _axis_rules(box, model.axes)
            _put(rawLayer, "attr", attr)
    _brackets_in_name_order(raw, properties["brackets"])
    return raw != before


def _name_rank(name: str):
    match = REPLACEMENT_NAME.fullmatch(name)
    return (int(match["number"]) if match and match.groupdict().get("number") else 0, name)


def _layer_box(rawLayer: dict, version: int, axes) -> dict | None:
    """The range a bracket layer of the file has (None: none written yet)."""
    from . import glyphsimport as gi

    if version == 3 and not isinstance((rawLayer.get("attr") or {}).get("axisRules"), list):
        return None
    if version != 3 and not gi.is_bracket_layer(rawLayer, version):
        return None
    return {n: (lo, hi) for n, lo, hi in gi.box_of(gi.axis_rules(rawLayer, version), axes)}


def _misread(rawLayer: dict, version: int, axes, box: dict) -> bool:
    """Whether ``box`` is the range of the layer read with the font's axes
    (those with a range, as the import before 44081ae had them, a set) in
    another order than the file's."""
    import itertools

    from . import glyphsimport as gi

    ranged = [a for a in axes if abs(a[2] - a[1]) > EPSILON]
    if not 1 < len(ranged) <= 6:
        return False
    rules = gi.axis_rules(rawLayer, version)
    for order in itertools.permutations(ranged):
        if list(order) == ranged:
            continue
        read = {n: (lo, hi) for n, lo, hi in gi.box_of(rules, list(order))}
        if _same_box(read, box):
            return True
    return False


def _brackets_in_name_order(raw: dict, brackets: list) -> None:
    """The bracket layers of a glyph in the order of their replacements'
    names (audit G3-4). The import numbers the brackets of a glyph in the
    order it meets their layers in the file: ``varAlt01`` for the first.
    The template keeps its layers where they were and fontra-glyphs adds new
    ones at the end, so after a *Delete* and a new bracket under the freed
    name, the names came back swapped. Only when the order differs are the
    bracket layers moved, among the places they hold (the others stay)."""
    owner = {}
    for bracket in brackets:
        for layerId, _ in bracket["ids"]:
            owner[layerId] = bracket["name"]
    layers = raw.get("layers") or []
    places = [i for i, L in enumerate(layers) if L.get("layerId") in owner]
    met = []
    for i in places:
        name = owner[layers[i]["layerId"]]
        if name not in met:
            met.append(name)
    if met == sorted(met, key=_name_rank):
        return
    moved = sorted((layers[i] for i in places), key=lambda L: _name_rank(owner[L["layerId"]]))
    for i, layer in zip(places, moved):
        layers[i] = layer


_RUNNING = False


def _set_in_hive(explicit, glyphName, layerId, part) -> set:
    """The ranks of the components whose alignment Hive sets (e)."""
    return ((explicit or {}).get(glyphName) or {}).get((layerId, part)) or set()


def freeze_components(rawGlyphs: list, names, explicit=None) -> int:
    """``alignment = -1`` on each component without alignment setting of the
    glyphs ``names`` (layers and their backgrounds): Glyphs would otherwise
    take it for one left by an old version and offer to realign it (which
    moves accents and changes widths). A component whose alignment Hive
    sets (``explicit``: ``{glyph: {(layer id, part): {rank}}}``, e) stays as
    Hive has it, automatic too. Returns how many."""
    names = set(names)
    frozen = 0
    for raw in rawGlyphs:
        name = raw.get("glyphname")
        if name not in names:
            continue
        for layer in raw.get("layers") or []:
            for part, owner in (("", layer), ("background", layer.get("background") or {})):
                shapes = owner.get("shapes")
                if not shapes:
                    continue
                keep = _set_in_hive(explicit, name, layer.get("layerId"), part)
                rank = -1
                for i, shape in enumerate(shapes):
                    if not (isinstance(shape, dict) and "ref" in shape):
                        continue
                    rank += 1
                    if "alignment" not in shape and rank not in keep:
                        shapes[i] = {"alignment": -1, **shape}
                        frozen += 1
    return frozen


def align_like_masters(rawGlyphs: list, layerIds, explicit=None) -> int:
    """In the layers of the masters ``layerIds`` (added in Hive), each
    component without alignment setting is given that of the same component
    (same glyph, same rank among the components naming it) in another layer
    of the glyph that has one, else ``alignment = -1``: Glyphs would
    otherwise offer to realign it. Backgrounds likewise. Returns how many."""
    layerIds = set(layerIds)
    changed = 0

    def components(owner):
        return [s for s in owner.get("shapes") or [] if isinstance(s, dict) and "ref" in s]

    def rank(shapes):
        seen, out = {}, []
        for shape in shapes:
            out.append((shape["ref"], seen.get(shape["ref"], 0)))
            seen[shape["ref"]] = seen.get(shape["ref"], 0) + 1
        return out

    for raw in rawGlyphs:
        layers = raw.get("layers") or []
        for layer in layers:
            if layer.get("layerId") not in layerIds:
                continue
            for part in (None, "background"):
                owner = layer if part is None else layer.get("background") or {}
                shapes = owner.get("shapes") or []
                mine = components(owner)
                keep = _set_in_hive(explicit, raw.get("glyphname"), layer.get("layerId"), part or "")
                for nth, (shape, key) in enumerate(zip(mine, rank(mine))):
                    if "alignment" in shape or nth in keep:
                        continue
                    found = None
                    for other in layers:
                        if other is layer or other.get("layerId") in layerIds:
                            continue
                        otherOwner = other if part is None else other.get("background") or {}
                        theirs = components(otherOwner)
                        for candidate, otherKey in zip(theirs, rank(theirs)):
                            if otherKey == key and "alignment" in candidate:
                                found = candidate["alignment"]
                                break
                        if found is not None:
                            break
                    index = shapes.index(shape)
                    shapes[index] = {"alignment": -1 if found is None else found, **shape}
                    changed += 1
    return changed


async def _write_settings_first(target, backendClass, out, settingsPlan, report, problems):
    """The masters and axes changed in Hive, written into the copy of the
    template before the glyphs (fontra-glyphs reads the masters once, when
    it opens the file): then the file is opened again."""
    import fontra_glyphs.backend as fgb

    parts = set(settingsPlan.parts)
    before = {
        g.get("glyphname"): len(g.get("layers") or []) for g in target.rawGlyphsData
    }
    try:
        result = glyphssettings.write_masters(
            target.rawFontData,
            target.rawGlyphsData,
            target.gsFont,
            settingsPlan.package,
            settingsPlan.template,
            axes="axes" in parts,
            masters="masters" in parts,
        )
    except glyphssettings.SettingsError as error:
        problems.append(f"settings: {error}")
        return target, False
    report.mastersAdded = result["added"]
    report.mastersDeleted = result["removed"]
    report.mastersChanged = result["changed"]
    changed = [
        g["glyphname"]
        for g in target.rawGlyphsData
        if before.get(g.get("glyphname")) != len(g.get("layers") or [])
    ]
    if backendClass is fgb.GlyphsPackageBackend:
        fgb.GlyphsPackageBackend._writeRawFontData(target, changed)
    else:
        fgb.GlyphsBackend._writeRawFontData(target)
    await target.aclose()
    return backendClass.fromPath(out), True


async def export(
    package: pathlib.Path,
    template: pathlib.Path | None,
    out: pathlib.Path,
    *,
    force: bool = False,
    compatibleFallback: bool | None = None,
) -> ExportReport:
    """Write the font of ``package`` (a ``.fontra`` folder) into a copy of
    ``template`` (a ``.glyphs`` file or a ``.glyphspackage`` folder) at
    ``out`` (same kind). ``force``: write every glyph, the kerning and the
    features, even unchanged (for the tests: the result must be the same).
    ``template`` None: into a skeleton built from the package's settings
    (``out`` is then a ``.glyphs``). ``compatibleFallback``: the project's
    option GlyphsApp-compatible when the font keeps none, by the rule of
    the fallback (lot g3-s5b: whether the project's default branch has its
    Glyphs source); None: whether this font has one (a font alone).

    The template's feature code is checked first, read as data
    (:func:`fontra_hive.glyphsfeatures.check_glyphs_file`): fontra-glyphs
    reads it, and follows its includes, to compare it with the package's.
    Raises :class:`fontra_hive.export.FeaturesRefused`."""
    global _RUNNING

    import fontra_glyphs.backend as fgb
    from fontra.backends import getFileSystemBackend
    from fontra.core.instancer import FontInstancer
    from fontra.core.varutils import locationToTuple, makeDenseLocation

    if _RUNNING:
        raise GlyphsExportError("Another export to Glyphs is running in this process.")
    started = time.monotonic()
    package, out = pathlib.Path(package), pathlib.Path(out)
    skeleton = template is None
    problems: list[str] = []
    if skeleton:
        if out.suffix.lower() != ".glyphs":
            raise GlyphsExportError("A font without Glyphs source is written as a .glyphs file.")
        skeletonSource = getFileSystemBackend(package)
        try:
            view = await glyphssettings.view_of_backend(skeletonSource)
        finally:
            await skeletonSource.aclose()
        raw, skipped = glyphssettings.build_skeleton(view)
        problems += skipped
        out.parent.mkdir(parents=True, exist_ok=True)
        glyphssettings.write_raw(raw, out)
        template = out
    template = pathlib.Path(template)
    if not skeleton:
        glyphsfeatures.check_glyphs_file(template)
    isPackage = template.suffix.lower() == ".glyphspackage"
    if (out.suffix.lower() == ".glyphspackage") != isPackage:
        raise GlyphsExportError("The export keeps the template's format.")
    if isPackage:
        if out.exists():
            shutil.rmtree(out)
        shutil.copytree(template, out)
        backendClass = fgb.GlyphsPackageBackend
    else:
        if template.resolve() != out.resolve():
            shutil.copyfile(template, out)
        backendClass = fgb.GlyphsBackend

    report = ExportReport(package=isPackage, skeleton=skeleton)
    _RUNNING = True
    originalDeepcopy = fgb.deepcopy
    originalComponentWriter = fgb.fontraComponentToGSComponent
    source = getFileSystemBackend(package)
    target = None
    settingsPlan = None
    try:
        target = backendClass.fromPath(out)
        missing = check_backend(target)
        if missing:
            raise GlyphsExportError("fontra-glyphs changed: " + "; ".join(missing))
        # The template's masters, before Hive's are written: its instances'
        # interpolations are rendered only while they stay (G3R2-6).
        templateMasters = None if skeleton else glyphssettings.masters_print(target.rawFontData)
        # The settings: what differs from what the import made of the
        # template. Masters and axes go in before the glyphs.
        if not skeleton:
            settingsPlan = await glyphssettings.plan(source, target)
            if settingsPlan.structural:
                target, written = await _write_settings_first(
                    target, backendClass, out, settingsPlan, report, problems
                )
                if written:
                    report.settingsWritten += [
                        p for p in ("axes", "masters") if p in settingsPlan.parts
                    ]
                missing = check_backend(target)
                if missing:
                    raise GlyphsExportError("fontra-glyphs changed: " + "; ".join(missing))
        # One save, at the end: the intermediate ones are switched off.
        target._writeRawGlyph = lambda *args, **kwargs: None
        target._updateDeletedGlyph = lambda *args, **kwargs: None
        target._writeFontData = lambda *args, **kwargs: None

        # deepcopy of a GSGlyph copied its font too (GSGlyph.parent), with all
        # the glyphs read so far: the memo keeps the font as it is.
        def deepcopy(obj, memo=None):
            memo = {} if memo is None else memo
            memo.setdefault(id(target.gsFont), target.gsFont)
            return copy.deepcopy(obj, memo)

        fgb.deepcopy = deepcopy
        fgb.fontraComponentToGSComponent = _component_writer(originalComponentWriter)

        originalGlyphs = {g["glyphname"]: copy.deepcopy(g) for g in target.rawGlyphsData}
        originalNames = [g["glyphname"] for g in target.rawGlyphsData]
        originalFont = copy.deepcopy(target.rawFontData)
        sourceMap = await source.getGlyphMap()
        templateMap = await target.getGlyphMap()

        # The .fontra's sources -> the template's masters.
        sourceSources = await source.getSources()
        sourceAxes = (await source.getAxes()).axes
        axisDefaults = {a.name: a.defaultValue for a in sourceAxes}
        idMap, remapped = {}, {}
        for sourceId, fontSource in sourceSources.items():
            if sourceId in target.locationByMasterID:
                idMap[sourceId] = sourceId
                continue
            if any(
                k not in target.axisNames and v != axisDefaults.get(k, v)
                for k, v in fontSource.location.items()
            ):
                idMap[sourceId] = remapped[sourceId] = None  # beyond the template's axes
                continue
            location = makeDenseLocation(
                {k: v for k, v in fontSource.location.items() if k in target.axisNames},
                target.defaultLocation,
            )
            idMap[sourceId] = remapped[sourceId] = target.masterIDByLocationTuple.get(
                locationToTuple(location)
            )

        def remap(glyph):
            # A glyph source whose font source is gone (a master deleted in
            # Hive) leaves, with its layers.
            orphans = {
                s.layerName
                for s in glyph.sources
                if s.locationBase is not None
                and s.locationBase not in sourceSources
                and s.locationBase not in target.locationByMasterID
            }
            if orphans:
                glyph = replace(
                    glyph,
                    sources=[s for s in glyph.sources if s.layerName not in orphans],
                    layers={
                        n: L
                        for n, L in glyph.layers.items()
                        if n not in orphans and n.split("^", 1)[0] not in orphans
                    },
                )
            if not remapped:
                return glyph
            sources = []
            for glyphSource in glyph.sources:
                base = glyphSource.locationBase
                fontSource = sourceSources.get(base) if base is not None else None
                if fontSource is not None and idMap.get(base) is None and fontSource.isSparse is False:
                    continue  # a master the template does not have
                if base is not None and base not in target.locationByMasterID:
                    if idMap.get(base):
                        glyphSource = replace(glyphSource, locationBase=idMap[base])
                    elif base in sourceSources:
                        glyphAxes = {a.name for a in glyph.axes}
                        location = {**sourceSources[base].location, **glyphSource.location}
                        glyphSource = replace(
                            glyphSource,
                            locationBase=None,
                            location={
                                k: v
                                for k, v in location.items()
                                if k in target.axisNames or k in glyphAxes
                            },
                        )
                sources.append(glyphSource)
            keep = {s.layerName for s in sources}
            layers = {
                n: L
                for n, L in glyph.layers.items()
                if n in keep or any(n.startswith(k + "^") for k in keep)
            }
            return replace(glyph, sources=sources, layers=layers)

        instancer = FontInstancer(source)
        # For the layers of a master a glyph has no source at (fill_masters):
        # an interpolation that fails is said, not replaced by the default.
        interpolator = FontInstancer(source, failOnInterpolationError=True)
        sourceLocations = {k: dict(v.location) for k, v in sourceSources.items()}

        # What the import pass put into the .fontra (glyphsimport): the
        # replacement glyphs of bracket layers, by parent; the glyphs not to
        # export; the statuses' definitions; the rules.
        fontCustom = await source.getCustomData()
        model = GlyphsModel(
            definitions=list(fontCustom.get(glyphsimport.STATUS_DEFINITIONS) or []),
            skipped=set(fontCustom.get(glyphsimport.SKIP_EXPORT) or []),
            rules=(await source.getConditionalSubstitutions()).rules,
            axes=glyphsimport.file_axes(target),
            tags={getattr(a, "name", None): getattr(a, "axisTag", None) for a in getattr(target.gsFont, "axes", None) or []},
            version=glyphsimport.format_version(target.rawFontData),
            defaultMaster=target.masterIDByLocationTuple.get(
                locationToTuple(target.defaultLocation)
            ),
            masters={m: {"location": location} for m, location in target.locationByMasterID.items()},
            defaults=dict(target.defaultLocation),
        )
        problems += glyphssettings.made_by_the_export(fontCustom, sourceSources)
        # The project's option GlyphsApp-compatible (lot g3-s5): as the font
        # keeps it, else the rule of the fallback (lot g3-s5b: the default
        # branch's Glyphs source, as the caller read it; else this font's).
        compatible = glyphscompat.is_on(
            fontCustom, (not skeleton) if compatibleFallback is None else compatibleFallback
        )
        if not compatible:
            report.notes.append(NOT_COMPATIBLE_NOTE)
        problems += hand_rules_said(model.rules, sourceMap, compatible)
        # A replacement is believed only when it is what the pass made and
        # sends its layers to free places of its parent (accept_replacements):
        # a glyph made or duplicated in Hive never writes over another.
        candidates: dict[str, list] = {}
        for name in sourceMap:
            if glyphsimport.BRACKET_INFIX not in name:
                continue
            replacement = await source.getGlyph(name)
            info = replacement.customData.get(glyphsimport.BRACKET) if replacement else None
            if info is None:
                continue  # a glyph of that name, without bracket info
            parent = replacement_parent(name, info, sourceMap)
            if parent is None:
                problems.append(f"{name}: not a bracket glyph of its parent: written as a glyph")
                continue
            # What makes a bracket active in Hive is its rule (audit G3-1):
            # without one, it replaces nothing there, so it is no bracket layer
            # here either (a parent not exported has none, as the import does).
            if parent not in model.skipped and not any(
                (r.substitutions or {}).get(parent) == name for r in model.rules
            ):
                problems.append(
                    f"{name}: no rule uses it (it replaces nothing in Hive): written as a glyph"
                )
                continue
            # A range on no axis of the font (an axis deleted since, a rule
            # written so): a bracket layer without range, which GlyphsApp and
            # the import cannot place (audit G3-5).
            box = bracket_box(parent, name, info, model)
            if box is not None and not box:
                problems.append(
                    f"{name}: its range is on no axis of the font: written as a glyph"
                )
                continue
            candidates.setdefault(parent, []).append((name, remap(replacement)))
        masterIds = set(target.locationByMasterID)
        gone = (
            {m for m, _ in settingsPlan.template["masters"]}
            - {m for m, _ in settingsPlan.package["masters"]}
            if settingsPlan is not None
            else set()
        )
        for parent, found in candidates.items():
            accepted = accept_replacements(
                remap(await source.getGlyph(parent)), found, masterIds, problems, gone
            )
            if accepted:
                model.replacements[parent] = accepted
                model.replacementNames.update(name for name, _ in accepted)

        deleted = [n for n in templateMap if n not in sourceMap]
        for name in deleted:
            await target.deleteGlyph(name)
        report.deleted = deleted

        newNames = []
        for name, codePoints in sourceMap.items():
            if name in model.replacementNames:
                continue  # written as bracket layers of its parent
            fontraGlyph = remap(await source.getGlyph(name))
            if name in originalGlyphs and not fontraGlyph.axes:
                fontraGlyph = braces_back(fontraGlyph, originalGlyphs[name], model, problems)
            # A master the glyph has no source at: a layer interpolated there.
            fontraGlyph, filled = await fill_masters(fontraGlyph, target, interpolator, model, problems)
            if filled:
                model.interpolated[name] = filled
            if model.replacements.get(name):
                # Its brackets too: GlyphsApp wants a bracket layer at each
                # master (written as new bracket layers, marked likewise), also
                # at a master the parent has a source at and the bracket not (a
                # source the parent was given since, lot g3-corr9).
                parentMasters = masters_present(fontraGlyph, target)
                replacements = []
                for replacementName, replacement in model.replacements[name]:
                    replacement, _ = await fill_masters(
                        replacement, target, interpolator, model, problems, parentMasters
                    )
                    replacements.append((replacementName, replacement))
                model.replacements[name] = replacements
            glyph, model.glyphs[name] = to_glyphs_glyph(
                fontraGlyph, model.replacements.get(name, []), model, problems
            )
            # A component of a glyph the font does not have (audit G3R-8):
            # GlyphsApp shows it empty; said.
            absent = sorted(
                {c.name for L in glyph.layers.values() for c in L.glyph.components if c.name not in sourceMap}
            )
            if absent:
                problems.append(
                    f"{name}: a component of a glyph the font does not have: {', '.join(absent)} "
                    "(GlyphsApp shows it empty)"
                )
            # f: the file's orientations, for the layers fontra-glyphs writes.
            model.glyphs[name]["originalLayers"] = {
                L.get("layerId"): L
                for L in (originalGlyphs.get(name) or {}).get("layers") or []
                if isinstance(L, dict) and any("orientation" in a for a in L.get("anchors") or [] if isinstance(a, dict))
            }
            exists = name in target.glyphNameToIndex
            if exists:
                current = await target.getGlyph(name)  # read before writing
                if (
                    not force
                    and same_for_glyphs(current, glyph)
                    and templateMap.get(name) == codePoints
                ):
                    report.unchanged += 1
                    continue
            glyph, decomposed = await _decompose_inexpressible(
                glyph, instancer, sourceLocations
            )
            countGlyphs, countRaw = len(target.gsFont.glyphs), len(target.rawGlyphsData)
            try:
                await target.putGlyph(name, glyph, list(codePoints))
            except Exception as error:
                # A new glyph refused stays in gsFont.glyphs but not in the raw
                # data: without this, every new glyph after it fails too.
                while len(target.gsFont.glyphs) > countGlyphs:
                    del target.gsFont.glyphs[len(target.gsFont.glyphs) - 1]
                del target.rawGlyphsData[countRaw:]
                target._updateGlyphNameToIndex()
                if not exists:
                    target.glyphMap.pop(name, None)
                report.refused.append(f"{name}: {error}")
                logger.info("glyph %s not exported to Glyphs", name, exc_info=True)
                continue
            if decomposed:
                report.decomposed.append(name)
            if exists:
                report.written.append(name)
                _restore_unchanged(target, name, originalGlyphs[name], report, problems)
            else:
                report.added.append(name)
                newNames.append(name)

        touched = set()
        sourceFeatures, templateFeatures = await source.getFeatures(), await target.getFeatures()
        if force or sourceFeatures.text != templateFeatures.text:
            await target.putFeatures(sourceFeatures)
            touched.update(FEATURE_KEYS)
            report.featuresWritten = True
        sourceKerning, templateKerning = await source.getKerning(), await target.getKerning()
        kern = sourceKerning.get("kern")
        if kern is not None and remapped:
            keep = [j for j, i in enumerate(kern.sourceIdentifiers) if idMap.get(i, i) is not None]
            kern = replace(
                kern,
                sourceIdentifiers=[
                    idMap.get(kern.sourceIdentifiers[j]) or kern.sourceIdentifiers[j]
                    for j in keep
                ],
                values={
                    left: {right: [v[j] for j in keep] for right, v in rights.items()}
                    for left, rights in kern.values.items()
                },
            )
            sourceKerning = {**sourceKerning, "kern": kern}
        if force or {k: _norm_kerning(v) for k, v in sourceKerning.items()} != {
            k: _norm_kerning(v) for k, v in templateKerning.items()
        }:
            ltr, rtl = await target._getGlyphClassifications()
            target._putKerning(sourceKerning, ltr, rtl)
            # The groups without pairs that splitKerningByDirection left out.
            if kern is not None:
                for side, groups in (("left", kern.groupsSide1), ("right", kern.groupsSide2)):
                    for groupName, members in groups.items():
                        if groupName not in target.kerningGroups[side]:
                            target.kerningGroups[side][groupName] = list(members)
                            report.groupsRestored.append(f"{side}:{groupName}")
                target._updateKerningGroups()
            touched.update(KERN_KEYS)
            report.kerningWritten = True

        # The font's own keys: the original's, and only those written.
        rawFont = copy.deepcopy(originalFont)
        if touched:
            glyphs = list(target.gsFont.glyphs.values())
            target.gsFont.glyphs = []
            try:
                newFont = target._getRawData(target.gsFont)
            finally:
                target.gsFont.glyphs = glyphs
            for key in KERN_KEYS:
                if key in touched:
                    if key in newFont:
                        rawFont[key] = order_like(newFont[key], originalFont.get(key), 3)
                    else:
                        rawFont.pop(key, None)
            if "features" in touched:
                for key, ident in (("featurePrefixes", "name"), ("features", "tag"), ("classes", "name")):
                    kept = keep_text(originalFont.get(key), newFont.get(key), ident)
                    if kept is None:
                        rawFont.pop(key, None)
                    else:
                        rawFont[key] = kept[0]
                userData = dict(rawFont.get("userData") or {})
                newUserData = newFont.get("userData") or {}
                if fgb.invalidFeaturesUserDataKey in newUserData:
                    userData[fgb.invalidFeaturesUserDataKey] = newUserData[fgb.invalidFeaturesUserDataKey]
                else:
                    userData.pop(fgb.invalidFeaturesUserDataKey, None)
                if userData:
                    rawFont["userData"] = userData
                else:
                    rawFont.pop("userData", None)
        # The settings of the font level changed in Hive (font info, custom
        # parameters, properties, instances); the others as the file has them.
        if settingsPlan is not None:
            fontParts = [p for p in settingsPlan.parts if p not in ("axes", "masters")]
            if fontParts:
                glyphssettings.write_font_level(rawFont, settingsPlan.package, fontParts)
            report.settingsWritten = [
                p for p in glyphssettings.PARTS if p in report.settingsWritten or p in fontParts
            ]

        # The template's instanceInterpolations name its masters: with
        # masters added, taken out or moved in Hive, GlyphsApp computes them
        # again (G3R2-6).
        glyphssettings.without_stale_interpolations(rawFont, templateMasters)

        # b: the font's userData and DisplayStrings, as Hive keeps them.
        said: list = []
        write_font_extras(rawFont, fontCustom, package=isPackage, original=originalFont, said=said)
        if said:
            problems.append(
                "not written from what Hive keeps of the font's userData: "
                f"{', '.join(sorted(set(said)))} (fontra-glyphs writes these itself)"
            )
        # The rule processing of the file (g3-corr4, point 3): rvrn, as
        # GlyphsApp writes bracket layers, unless the font's brackets go with
        # another feature, read as the server reads it (G3R2-3: the parameter
        # Hive keeps, else the original's, kept as it has it).
        # Without the option GlyphsApp-compatible (lot g3-s5), as in G2: the
        # custom parameters as Hive keeps them (written with the font's
        # level), the rule processing not touched.
        if compatible:
            problems += write_feature_tags(
                rawFont,
                await source.getConditionalSubstitutions(),
                None if skeleton else originalFont,
                fontCustom.get(bracketsync.CUSTOM_PARAMETERS) if isinstance(fontCustom, dict) else None,
            )
        # New glyphs in place, and the glyphOrder parameter.
        placed = {}
        if newNames and originalGlyphs:
            placed = place_new(target.rawGlyphsData, newNames, list(sourceMap))
        order = glyph_order_parameter(rawFont)
        if order is not None and (deleted or newNames):
            names = [n for n in order["value"] if n not in deleted]
            for name in newNames:
                previous = placed.get(name)
                names.insert(names.index(previous) + 1 if previous in names else len(names), name)
            order["value"] = names
        if skeleton:
            put_in_order(rawFont, target.rawGlyphsData, sourceMap, fontCustom)
        target._updateGlyphNameToIndex()
        # Each glyph's keys in the original's order (the kerning groups are
        # taken off and put back, which would move them to the end).
        for i, raw in enumerate(target.rawGlyphsData):
            original = originalGlyphs.get(raw["glyphname"])
            if original is not None and list(raw) != list(original):
                target.rawGlyphsData[i] = in_original_order(raw, original)
        # What Fontra's model leaves out, from the .fontra: export flags,
        # colors, metrics keys, the rules of bracket layers.
        for raw in target.rawGlyphsData:
            if write_properties(raw, model, problems):
                report.propertiesWritten.append(raw["glyphname"])
        # A font born elsewhere than in Glyphs: its components stay where
        # Fontra, UFO and fontc put them (Glyphs would offer to realign them).
        explicit = {name: p.get("alignmentSet") or {} for name, p in model.glyphs.items() if p.get("alignmentSet")}
        if skeleton:
            report.componentsFrozen = freeze_components(target.rawGlyphsData, report.added, explicit)
        elif settingsPlan is not None:
            addedIds = {m for m, _ in settingsPlan.package["masters"]} - {
                m for m, _ in settingsPlan.template["masters"]
            }
            if addedIds:
                report.componentsAligned = align_like_masters(target.rawGlyphsData, addedIds, explicit)
        # The layers Hive interpolated for the file, marked last (what they
        # have is what the file has).
        report.interpolated = mark_interpolated(
            target.rawGlyphsData, model, {m.id: m.name for m in target.gsFont.masters}
        )
        for raw in target.rawGlyphsData:
            unicode_on_one_line(raw)

        target.rawFontData = rawFont
        changedGlyphs = [
            raw["glyphname"]
            for raw in target.rawGlyphsData
            if originalGlyphs.get(raw["glyphname"]) != raw
        ]
        names = [raw["glyphname"] for raw in target.rawGlyphsData]
        if isPackage:
            # Only the files that change: fontinfo.plist, the glyphs written,
            # the glyphs deleted, order.plist.
            if rawFont != originalFont:
                fontInfo = dict(rawFont)
                fontInfo.pop("glyphs", None)
                target.rawFontData = fontInfo
                fgb.GlyphsPackageBackend._writeRawFontData(target)
            for name in changedGlyphs:
                fgb.GlyphsPackageBackend._writeRawGlyph(target, name, False)
            for name in deleted:
                path = fgb.GlyphsPackageBackend.getGlyphFilePath(target, name)
                if path.exists():
                    path.unlink()
            if names != originalNames:
                fgb.GlyphsPackageBackend._updateGlyphOrder(target)
        elif changedGlyphs or deleted or names != originalNames or rawFont != originalFont:
            fgb.GlyphsBackend._writeRawFontData(target)
    finally:
        fgb.deepcopy = originalDeepcopy
        fgb.fontraComponentToGSComponent = originalComponentWriter
        _RUNNING = False
        await source.aclose()
        if target is not None:
            await target.aclose()
    if problems:
        logger.warning("export to Glyphs: %s", "; ".join(problems[:10]))
    report.problems = problems
    report.seconds = round(time.monotonic() - started, 2)
    return report
