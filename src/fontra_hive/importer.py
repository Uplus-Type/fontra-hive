"""Import an uploaded font into a project: any format Fontra reads, converted
to a ``.fontra`` package, then committed.

A font that is a folder (``.ufo``, ``.fontra``, a ``.designspace`` with its
UFOs, ``.glyphspackage``…) comes as a ``.zip``; a single-file font (``.ttf``,
``.otf``, ``.woff2``, ``.glyphs``…) comes as is. Zips are unpacked with
limits (size, file count, no path outside the folder, no links).

The feature code of the UFOs, and of a ``.glyphs`` or ``.glyphspackage``
(read as data, :mod:`fontra_hive.glyphsfeatures`), is checked before Fontra
reads it (:func:`check_features`): an ``include`` can only name a file of
the upload, of bounded size.

A ``.glyphs`` or ``.glyphspackage`` is also kept as it came, in the package
under ``hive/glyphs/`` (:func:`fontra_hive.glyphsexport.keep_template`): the
template the font is exported to Glyphs into. Then a pass
(:mod:`fontra_hive.glyphsimport`) puts into the package what Fontra's model
leaves out of a ``.glyphs``: export flags, bracket layers, colors, metrics
keys.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import pathlib
import re
import shutil
import stat
import string
import zipfile
from contextlib import aclosing
from importlib.metadata import entry_points

from . import glyphsfeatures
from .export import (
    FEATURES_REFUSED,
    FeaturesRefused,
    _included_paths,
    _stays_in_folder,
    check_feature_includes,
)
from .fontracompat import guard_feature_reading

# Fontra reading OpenType features with an outside program (sr-aef): best
# effort, in Try (no program in the browser) and on the server.
guard_feature_reading()

logger = logging.getLogger(__name__)

MAX_UPLOAD = 300 * 1024 * 1024  # bytes, as sent
MAX_UNZIPPED = 1024 * 1024 * 1024  # bytes, once unpacked
MAX_FILES = 500_000  # a pan-CJK family: several UFOs of 50 000 glyphs
# Folder formats, most complete first: a designspace brings its UFOs along.
FOLDER_PREFERENCE = ["fontra", "designspace", "glyphspackage", "ufo"]
# Feature files that a UFO's feature code includes: bytes read, all files
# together, per UFO; and how deep includes may nest (feaLib stops at 5).
MAX_INCLUDED = 5 * 1024 * 1024
MAX_INCLUDE_DEPTH = 5
MIN_INCLUDED_COST = 256  # bytes taken off for each file read, even empty
DESIGNSPACE_REFUSED = "A .designspace can only use the UFOs that come with it."
# What the person is told when the pass of a Glyphs import
# (:func:`glyphs_pass`) did not go through, or left some bracket layers out.
PASS_FAILED = (
    "Hive could not keep what Fontra leaves out of this Glyphs file (export "
    "flags, bracket layers, colors, metrics keys): the font was imported without it."
)
TEMPLATE_LEFT_OUT = (
    "The Glyphs source in this .fontra package was left out: export to Glyphs "
    "comes back once its .glyphs is imported."
)
BRACKETS_LEFT_IN_GLYPH = (
    "Some bracket layers stayed in their glyph: the name of their glyph is too "
    "long to be a file."
)


# A layer Hive interpolated for a master the glyph has no source at (the
# export to Glyphs marks it), changed in GlyphsApp since (g3-s4).
INTERPOLATED_KEPT = (
    "{count} Hive had interpolated for the .glyphs {verb} changed in GlyphsApp: "
    "{layers}. {kept} kept as {sources} of {their} glyph."
)


# A layer with that mark whose glyph has other traces of a source at that
# master (G3R-2): the mark is not trusted.
INTERPOLATED_DOUBTFUL = (
    "{count} marked as interpolated by Hive {verb} kept as {sources}: {layers}. "
    "{their} glyph has other traces of a source at that master, so the mark is not trusted."
)


class ImportError_(ValueError):
    """The upload cannot be imported (the message says why, for people)."""


def readableExtensions() -> set[str]:
    return {ep.name.lower() for ep in entry_points(group="fontra.filesystem.backends")}


def _skipped(name: str) -> bool:
    """What the Finder adds to a .zip and an import leaves out, uncounted."""
    return name.startswith("__MACOSX/") or pathlib.PurePosixPath(name).name == ".DS_Store"


def unzip(archive: pathlib.Path, destination: pathlib.Path) -> None:
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile:
        raise ImportError_("This .zip file is damaged.")
    with zf:
        infos = [i for i in zf.infolist() if not _skipped(i.filename)]
        if len(infos) > MAX_FILES:
            raise ImportError_("Too many files in the .zip.")
        if sum(i.file_size for i in infos) > MAX_UNZIPPED:
            raise ImportError_("The .zip is too large once unpacked.")
        root = destination.resolve()
        for info in infos:
            name = info.filename
            if stat.S_ISLNK(info.external_attr >> 16):
                continue  # no symbolic links
            target = (destination / name).resolve()
            if root != target and root not in target.parents:
                raise ImportError_("The .zip contains a path outside of it.")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out)


def findFont(folder: pathlib.Path, extensions: set[str]) -> pathlib.Path:
    """The font to import in an unpacked upload: the shallowest one, in the
    order of FOLDER_PREFERENCE, else a single-file font."""
    candidates = []
    for path in folder.rglob("*"):
        suffix = path.suffix.lstrip(".").lower()
        if suffix not in extensions or path.name.startswith("."):
            continue
        # Nothing inside another font package (a UFO inside a .fontra…).
        if any(
            p.suffix.lstrip(".").lower() in extensions
            for p in path.relative_to(folder).parents
            if p.name
        ):
            continue
        rank = (
            FOLDER_PREFERENCE.index(suffix)
            if suffix in FOLDER_PREFERENCE
            else len(FOLDER_PREFERENCE)
        )
        candidates.append((rank, len(path.relative_to(folder).parts), str(path), path))
    if not candidates:
        raise ImportError_(
            "No font found. Upload a .zip of a .designspace (with its UFOs), .ufo or "
            ".fontra, or a single font file (" + ", ".join(sorted(extensions)) + ")."
        )
    candidates.sort()
    return candidates[0][3]


# How Fontra lists included feature files: each line that matches, parsed
# on its own.
_LINE_INCLUDE = re.compile(r"include\s*\(([^)]+)\)")


def _fontra_include_names(features: str) -> set[str]:
    from fontTools.feaLib.ast import IncludeStatement
    from fontTools.feaLib.parser import Parser

    names = set()
    for match in _LINE_INCLUDE.finditer(features):
        start = features.rfind("\n", 0, match.start()) + 1
        end = features.find("\n", match.end())
        line = features[start : end if end != -1 else len(features)]
        try:
            statements = Parser(io.StringIO(line), followIncludes=False).parse()
        except Exception:
            names.add(match[1])  # not parsed: taken as a file name
            continue
        names.update(
            st.filename
            for st in statements.statements
            if isinstance(st, IncludeStatement)
        )
    return names


def _include_names(features: str) -> set[str]:
    """Every file name that an ``include`` of ``features`` may open, read as
    feaLib reads it and as Fontra lists included files. Raises
    :class:`FeaturesRefused` for a name that leaves the folder."""
    check_feature_includes(features)
    names = set(_included_paths(features)) | _fontra_include_names(features)
    if not all(_stays_in_folder(name) for name in names):
        raise FeaturesRefused(FEATURES_REFUSED)
    return names


def _inside(path: pathlib.Path, root: pathlib.Path) -> pathlib.Path:
    """The real path of ``path`` (links followed), if it is in ``root``."""
    try:
        real = pathlib.Path(os.path.realpath(path))
    except (OSError, ValueError):
        raise FeaturesRefused(FEATURES_REFUSED)
    if real != root and root not in real.parents:
        raise FeaturesRefused(FEATURES_REFUSED)
    return real


def _read_feature_file(
    path: pathlib.Path, root: pathlib.Path, budget: list[int] | None
) -> str:
    """The text of a feature file of the upload, at most ``budget[0]`` bytes
    (taken off the budget), or the whole file if ``budget`` is None."""
    real = _inside(path, root)
    try:
        info = os.stat(real)
        if not stat.S_ISREG(info.st_mode):
            raise FeaturesRefused(FEATURES_REFUSED)
        if budget is None:
            data = real.read_bytes()
        else:
            if info.st_size > budget[0]:
                raise FeaturesRefused(FEATURES_REFUSED)
            with open(real, "rb") as f:
                data = f.read(budget[0] + 1)
            if len(data) > budget[0]:
                raise FeaturesRefused(FEATURES_REFUSED)
            budget[0] -= max(len(data), MIN_INCLUDED_COST)
    except OSError:
        raise FeaturesRefused(FEATURES_REFUSED)
    return data.decode("utf-8", "replace")


def _check_included(
    features: str,
    folders: list[pathlib.Path],
    parent: pathlib.Path | None,
    root: pathlib.Path,
    budget: list[int],
    depth: int,
    chain: frozenset[pathlib.Path] = frozenset(),
) -> None:
    """Check the files that ``features`` includes, and theirs in turn. A name
    is looked for in ``folders`` (where feaLib and Fontra start from) and in
    ``parent``, the folder of the including file (where Fontra also looks).
    ``chain``: the real paths of the files being read, from the UFO's own
    ``features.fea`` down to ``features``: a file already on it is not read
    again. A family keeps one ``features.fea`` next to its UFOs, and each
    UFO's ``features.fea`` says ``include(features.fea);``: looked for in
    the UFO too, that name is the including file itself, not a loop."""
    _check_names(_include_names(features), folders, parent, root, budget, depth, chain)


def _check_names(
    names: set[str],
    folders: list[pathlib.Path],
    parent: pathlib.Path | None,
    root: pathlib.Path,
    budget: list[int],
    depth: int,
    chain: frozenset[pathlib.Path] = frozenset(),
    *,
    required: bool = False,
) -> None:
    """The files that ``names`` (included names) mean, checked as
    :func:`_check_included` checks them, and the files they include in
    turn. ``required``: each name must be a file of the upload, and so must
    the names of the files it includes (a Glyphs file: a name fontra-glyphs
    does not find beside the file, it looks for in the server's working
    folder)."""
    if not names:
        return
    if depth >= MAX_INCLUDE_DEPTH:
        raise FeaturesRefused(FEATURES_REFUSED)
    lookIn = [*folders, parent] if parent is not None else folders
    for name in sorted(names):
        found = []
        for spelling in {name, name.strip(string.whitespace + "\"'")}:
            for folder in lookIn:
                path = folder / spelling
                if os.path.lexists(path):
                    found.append(_inside(path, root))
        if required and not found:
            raise FeaturesRefused(FEATURES_REFUSED)
        if found and all(included in chain for included in found):
            # Every file this name can mean is already open on the chain: a
            # loop, which Fontra would follow again and again.
            raise FeaturesRefused(FEATURES_REFUSED)
        for included in found:
            if included in chain:
                continue  # the including file itself (a family's shared name)
            text = _read_feature_file(included, root, budget)
            _check_names(
                _include_names(text),
                folders,
                included.parent,
                root,
                budget,
                depth + 1,
                chain | {included},
                required=required,
            )


def _designspace_ufos(
    designspace: pathlib.Path, root: pathlib.Path
) -> list[pathlib.Path]:
    from fontTools.designspaceLib import DesignSpaceDocument

    try:
        document = DesignSpaceDocument.fromfile(designspace)
    except Exception:
        raise ImportError_(f"Could not read {designspace.name}.")
    ufos = []
    for source in document.sources:
        if source.path is None:
            continue
        try:
            ufos.append(_inside(pathlib.Path(source.path), root))
        except FeaturesRefused:
            raise ImportError_(DESIGNSPACE_REFUSED)
    return ufos


def check_glyphs_features(unpacked: pathlib.Path, source: pathlib.Path) -> None:
    """Raise :class:`ImportError_` unless the feature code of the Glyphs file
    ``source`` (a ``.glyphs`` or a ``.glyphspackage`` of the upload
    ``unpacked``) only includes files of the upload, of bounded size, and
    files that are there. Read as data (:mod:`fontra_hive.glyphsfeatures`):
    every prefix, class and feature, disabled ones included, the text
    fontra-glyphs reads instead of them (``xyz.fontra.invalid-features``),
    the custom parameters. Then the included files, as for a UFO: found
    beside the file (or in the package), their real path in the upload,
    regular files, :data:`MAX_INCLUDED` bytes together,
    :data:`MAX_INCLUDE_DEPTH` deep."""
    root = pathlib.Path(os.path.realpath(unpacked))
    real = pathlib.Path(os.path.realpath(source))
    try:
        texts = glyphsfeatures.feature_texts(source)
    except glyphsfeatures.GlyphsUnreadable:
        raise ImportError_(f"Could not read {source.name}.")
    folders = [real.parent] + ([real] if real.is_dir() else [])
    try:
        _inside(real, root)
        names = glyphsfeatures.include_names(texts)
        _check_names(names, folders, None, root, [MAX_INCLUDED], 0, required=True)
    except FeaturesRefused:
        logger.warning("import refused: feature code of %s", source.name)
        raise ImportError_(FEATURES_REFUSED)


def check_features(unpacked: pathlib.Path, source: pathlib.Path) -> None:
    """Raise :class:`ImportError_` unless the feature code of every UFO of the
    upload (and of the designspace being imported), and of the Glyphs file
    being imported (:func:`check_glyphs_features`), only includes files of
    the upload, of bounded size. Nothing is converted before this."""
    if glyphsfeatures.is_glyphs(source):
        check_glyphs_features(unpacked, source)
    root = pathlib.Path(os.path.realpath(unpacked))
    ufos = {
        pathlib.Path(os.path.realpath(path))
        for path in root.rglob("*")
        if path.suffix.lower() == ".ufo" and path.is_dir()
    }
    folders = []
    if source.suffix.lower() == ".designspace":
        ufos.update(_designspace_ufos(source, root))
        folders.append(pathlib.Path(os.path.realpath(source)).parent)
    for ufo in sorted(ufos):
        features = ufo / "features.fea"
        if not os.path.lexists(features):
            continue
        try:
            budget = [MAX_INCLUDED]  # the UFO's own features.fea counts too
            text = _read_feature_file(features, root, budget)
            _check_included(
                text,
                [ufo.parent, ufo, *folders],
                None,
                root,
                budget,
                0,
                frozenset({_inside(features, root)}),
            )
        except FeaturesRefused:
            logger.warning("import refused: feature code of %s", ufo.name)
            raise ImportError_(FEATURES_REFUSED)


async def _convert(source: pathlib.Path, destination: pathlib.Path) -> None:
    from fontra.backends import getFileSystemBackend, newFileSystemBackend
    from fontra.backends.copy import copyFont

    sourceBackend = getFileSystemBackend(source)
    destBackend = newFileSystemBackend(destination)
    async with aclosing(sourceBackend), aclosing(destBackend):
        await copyFont(sourceBackend, destBackend, continueOnError=True)


def convertToFontra(
    upload: pathlib.Path,
    filename: str,
    work: pathlib.Path,
    warnings: list[str] | None = None,
    *,
    statusDefinitions: list | None = None,
) -> pathlib.Path:
    """The upload as a .fontra package in ``work`` (blocking: run in a thread).
    ``warnings``: a list that gets what the person is told besides (the
    font is imported, but not all of it). ``statusDefinitions``: those the
    project already has, kept by the pass of a Glyphs import
    (:func:`glyphs_pass`)."""
    told = [] if warnings is None else warnings
    extensions = readableExtensions()
    suffix = pathlib.PurePath(filename).suffix.lstrip(".").lower()
    unpacked = work / "unpacked"
    unpacked.mkdir()
    if suffix == "designspace":
        raise ImportError_(
            "A .designspace needs its UFOs: upload a .zip of the folder that holds "
            "the .designspace and its UFOs."
        )
    if suffix == "zip":
        unzip(upload, unpacked)
    elif suffix in extensions:
        shutil.copyfile(upload, unpacked / pathlib.PurePath(filename).name)
    else:
        raise ImportError_(f"Hive cannot read .{suffix} files.")
    source = findFont(unpacked, extensions)
    if source.suffix.lower() == ".fontra":
        told.extend(uploaded_template(work, source))
        return source  # already the right format
    check_features(unpacked, source)
    destination = work / "converted.fontra"
    try:
        asyncio.run(_convert(source, destination))
    except ImportError_:
        raise
    except Exception as error:
        logger.exception("could not convert %s", source.name)
        raise ImportError_(f"Could not read {source.name}: {error}")
    from .glyphsexport import keep_template

    keep_template(source, destination)
    if glyphsfeatures.is_glyphs(source):
        extra = {"statusDefinitions": statusDefinitions} if statusDefinitions else {}
        told.extend(glyphs_pass(source, destination, **extra) or [])
    return destination


def uploaded_template(work: pathlib.Path, package: pathlib.Path) -> list[str]:
    """What an uploaded ``.fontra`` package has under ``hive/`` (the Glyphs
    source of a project exported from Hive), kept only as an import from
    Glyphs keeps it (:func:`fontra_hive.glyphsexport.keep_template`): one
    template, at most :data:`~fontra_hive.glyphsexport.MAX_TEMPLATE_BYTES`,
    its feature code checked (:func:`check_glyphs_features`: an include can
    only name a file beside it, and nothing else of the upload is kept
    there), without ``xyz.fontra.invalid-features``. Nothing else of
    ``hive/``. What the person is told: :data:`TEMPLATE_LEFT_OUT` when a
    template was left out."""
    from .glyphsexport import keep_template, template_in

    hive = package / "hive"
    if not os.path.lexists(hive):
        return []
    template = template_in(package)
    aside = None
    if template is not None:
        aside = work / "glyphs-source" / template.name
        aside.parent.mkdir()
        template.rename(aside)
    if hive.is_dir() and not hive.is_symlink():
        shutil.rmtree(hive)
    else:
        hive.unlink()
    if aside is None:
        return []
    try:
        check_glyphs_features(aside.parent, aside)
        kept = keep_template(aside, package)
    except ImportError_:
        kept = False
    finally:
        shutil.rmtree(aside.parent, ignore_errors=True)
    if not kept:
        logger.warning("Glyphs source of %s left out", package.name)
        return [TEMPLATE_LEFT_OUT]
    return []


def glyphs_pass(
    source: pathlib.Path, destination: pathlib.Path, statusDefinitions: list | None = None
) -> list[str]:
    """What the ``.glyphs`` says that the conversion left out (export flags,
    bracket layers, colors, metrics keys), put into the package
    (:mod:`fontra_hive.glyphsimport`). The pass works on a copy of the
    package (:func:`_linked_copy`), which takes its place only when the
    whole pass went through: a pass that fails, wherever it stops, leaves
    the font exactly as converted (the export to Glyphs still gives the
    file back). What the person is told: :data:`PASS_FAILED`, or
    :data:`BRACKETS_LEFT_IN_GLYPH` and :data:`INTERPOLATED_KEPT`
    (:func:`glyphs_told`), or nothing. ``statusDefinitions``: the
    project's, kept in their order with their values
    (:func:`fontra_hive.glyphsimport.apply`)."""
    from . import glyphsimport

    copy = destination.with_name(destination.stem + "-pass.fontra")
    try:
        _linked_copy(destination, copy)
        report = asyncio.run(
            glyphsimport.apply(source, copy, statusDefinitions=statusDefinitions)
        )
    except Exception:
        logger.exception("Glyphs import pass failed on %s", source.name)
        shutil.rmtree(copy, ignore_errors=True)
        return [PASS_FAILED]
    old = destination.with_name(destination.stem + "-before-pass.fontra")
    destination.rename(old)
    copy.rename(destination)
    shutil.rmtree(old, ignore_errors=True)
    logger.info(
        "Glyphs import pass: %d not exported, %d brackets, %d colors, %d glyphs with metrics keys, "
        "%d interpolated layers taken out, %d kept",
        len(report.skipped),
        len(report.brackets),
        len(report.colors),
        len(report.metricsKeys),
        len(report.interpolatedOut),
        len(report.interpolatedKept),
    )
    return glyphs_told(report)


def glyphs_told(report) -> list[str]:
    """What the person is told of the pass (:func:`glyphs_pass`): bracket
    layers left in their glyph; the layers Hive had interpolated for a
    master and GlyphsApp changed since, kept as sources of their glyph
    (g3-s4)."""
    told = [BRACKETS_LEFT_IN_GLYPH] if report.keptInParent else []
    kept = list(getattr(report, "interpolatedKept", None) or [])
    if kept:
        shown = [_glyph_at_master(k) for k in kept[:8]]
        more = len(kept) - len(shown)
        told.append(
            INTERPOLATED_KEPT.format(
                layers=", ".join(shown) + (f" and {more} more" if more > 0 else ""),
                count="A layer" if len(kept) == 1 else "Layers",
                verb="was" if len(kept) == 1 else "were",
                kept="It is" if len(kept) == 1 else "They are",
                sources="a source" if len(kept) == 1 else "sources",
                their="its" if len(kept) == 1 else "their",
            )
        )
    doubtful = list(getattr(report, "interpolatedDoubtful", None) or [])
    if doubtful:
        shown = [_glyph_at_master(k) for k in doubtful[:8]]
        more = len(doubtful) - len(shown)
        told.append(
            INTERPOLATED_DOUBTFUL.format(
                layers=", ".join(shown) + (f" and {more} more" if more > 0 else ""),
                count="A layer" if len(doubtful) == 1 else "Layers",
                verb="was" if len(doubtful) == 1 else "were",
                sources="a source" if len(doubtful) == 1 else "sources",
                their="Its" if len(doubtful) == 1 else "Their",
            )
        )
    return told


def _glyph_at_master(where: str) -> str:
    """"I/SemiBold" as "I (SemiBold)"."""
    glyph, _, master = where.partition("/")
    return f"{glyph} ({master})" if master else glyph


def _linked_copy(package: pathlib.Path, copy: pathlib.Path) -> None:
    """``package`` again at ``copy``, for the pass: the files at its top
    (``font-data.json``, ``glyph-info.csv``…, which Fontra writes in place)
    copied, the files of its folders (one per glyph) as hard links to the
    same files, copied where a link cannot be made. The pass writes a glyph
    as a new file, the link taken away first
    (:func:`fontra_hive.glyphsimport.apply`): never into a file both share."""
    copy.mkdir()
    for path in sorted(package.rglob("*")):
        relative = path.relative_to(package)
        target = copy / relative
        if path.is_dir() and not path.is_symlink():
            target.mkdir(parents=True, exist_ok=True)
        elif len(relative.parts) == 1:
            shutil.copy2(path, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(path, target)
            except OSError:
                shutil.copy2(path, target)


def newFont(path: pathlib.Path) -> None:
    """A new font to start from, as Fontra Pak makes one: a "Regular" source
    with usual line metrics, and the Google Fonts "Latin Kernel" glyph set
    as the project's glyph set, so that the font overview shows the glyphs
    to draw (each one made by a double-click) instead of an empty page.
    Blocking; safe to call from a running event loop."""
    try:
        from fontra.backends.populate import createNewFontAndPopulate
    except ImportError:  # an older Fontra: an empty font
        from fontra.backends.fontra import FontraBackend

        FontraBackend.createFromPath(path)
        return
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        pool.submit(asyncio.run, createNewFontAndPopulate(path)).result()
