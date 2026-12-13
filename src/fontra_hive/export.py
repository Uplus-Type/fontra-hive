"""Downloading a project: its sources, or fonts built on the server.

Sources are always available: the ``.fontra`` package as stored in git, or a
``.designspace`` with its UFOs (converted by Fontra's ``copyFont``), each as a
``.zip``; a font without axes and with a single source is its UFO alone
(``<name>-ufo.zip``, else ``<name>-designspace.zip``). Every project can
also be downloaded as a ``.glyphs`` (:mod:`fontra_hive.glyphsexport`): a
project imported from Glyphs has its font written into the template kept at
import (a zipped ``.glyphspackage`` when it came as one); a font born in
Hive, into a skeleton built from its settings. Glyphs has no discrete axes:
a font that has some is given as one ``.glyphs`` per value (per combination
of values), zipped (:func:`discrete_combinations`). Fonts (``.otf``,
``.ttf``, ``.woff2``) are built only when fontra-compile and fontmake are
installed on the server: TrueType and WOFF2 by fontc when it is installed
(googlefonts/fontc at the revision of ``tools/build-fontc-wasm.sh``, which
reads the ``.fontra`` package itself), with fontmake (as Fontra Pak builds, the
``compile-fontmake`` workflow of fontra-compile) when fontc is missing or stops
on the font; OpenType (CFF) by fontmake, which fontc cannot write.

A build runs in its own process, the recipe runner's: a large font can take
minutes and a lot of memory, and must not stall the server. The Download
panel is the built-in recipe "download" (:func:`fontra_hive.runner.downloadRequest`),
and the ``hive-artifact`` action builds with :func:`build`.

What a failed build tells the browser is :func:`failure_message`; its log stays
on the server.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import importlib.util
import logging
import os
import pathlib
import plistlib
import re
import shutil
import string
import sys
import time
import zipfile
from contextlib import aclosing

logger = logging.getLogger(__name__)

SOURCE_FORMATS = {
    # format: (label, extension of what is built, zipped)
    "fontra": ("Fontra package (.fontra, zipped)", ".fontra", True),
    "designspace": ("Designspace + UFOs (zipped)", ".designspace", True),
}
# For every version of every project, when the server has fontra-glyphs: not
# in supported_formats(), which is the same for every server (and for Try).
GLYPHS_FORMATS = {
    "glyphs": ("Glyphs (.glyphs)", ".glyphs", False),
}
FONT_FORMATS = {
    "otf": ("OpenType (.otf)", ".otf", False),
    "ttf": ("TrueType (.ttf)", ".ttf", False),
    "woff2": ("Webfont (.woff2)", ".woff2", False),
}


# What fontc printed, kept at most: the end is where it says why it stopped.
FONTC_TAIL_CHARACTERS = 2000
# Where install.sh puts fontc ($HIVE/fontc/current, set by fontra-hive.service).
FONTC_VARIABLE = "HIVE_FONTC"
# Glyphs that a font says not to export (the UFO convention, in the font's
# custom data): fontc honours it in a designspace, not in a .fontra package.
SKIP_EXPORT_GLYPHS = "public.skipExportGlyphs"
# All fontc sees of the environment (it needs no network, no secret).
_FONTC_ENVIRONMENT = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE")

EXPORT_FAILED = "The export failed."
EXPORT_TOO_LONG = "The export took too long."
COMPILER_STOPPED = "The font compiler was stopped."
FEATURES_REFUSED = "Feature code can only include files from the project."
EXPORT_IN_PROGRESS = "You already have an export in progress."
# The longest report of an export to Glyphs the Download panel is told.
SUMMARY_CHARACTERS = 300
# A font with discrete axes is written as one Glyphs file per combination of
# their values: at most this many (security audit G2-1). Beyond, the
# Download, the glyphs-file route and the GlyphsApp panel say this sentence.
MAX_COMBINATIONS = 64
TOO_MANY_COMBINATIONS = (
    f"The discrete axes of this font make more than {MAX_COMBINATIONS} combinations "
    f"of values: Hive writes at most {MAX_COMBINATIONS} Glyphs files, one per combination."
)
# How much of a discrete axis' name enters the name of a file (the Glyphs
# files of the Download, what the glyphs-file route and the GlyphsApp panel
# say): its first characters, then a short hash of the whole name when it is
# longer (audit G2-F1: a name of millions of characters, once per file).
AXIS_NAME_IN_FILE = 40
# The longest name of a file of the export to Glyphs, without its extension:
# beyond, cut, and 8 hexadecimal digits of the whole name's hash (audit
# G2-V3: any number of discrete axes, the Download writes it on any disk).
FILE_STEM_CHARACTERS = 200

_INCLUDE = r"include(?:\s|#[^\r\n]*)*\(([^)]*)"
_ANY_INCLUDE = re.compile(_INCLUDE, re.IGNORECASE)
# Comments and strings, read as feaLib reads them, or an include.
_FEATURE_TOKEN = re.compile(r'#[^\r\n]*|"[^"]*"?|' + _INCLUDE, re.IGNORECASE)
_DRIVE = re.compile(r"[A-Za-z]:")


class FeaturesRefused(Exception):
    """Feature code that this server does not compile."""


class TooManyCombinations(Exception):
    """The discrete axes of a font make more than :data:`MAX_COMBINATIONS`
    combinations of values (its text: :data:`TOO_MANY_COMBINATIONS`)."""


class FontcFailed(Exception):
    """fontc did not make the font: it stopped (``returncode`` is its exit
    code, 101 for a Rust panic, negative when a signal ended it), made no
    file, or did not start (``returncode`` is None). ``stdout`` and ``stderr``
    are the last characters of what it printed (its errors go to stdout, a
    panic to stderr), without the server's paths."""

    def __init__(self, returncode: int | None, stdout: str = "", stderr: str = ""):
        super().__init__(f"fontc failed (exit code {returncode})")
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    @property
    def tail(self) -> str:
        """The end of both, together at most FONTC_TAIL_CHARACTERS long (half
        each when both have something to say)."""
        parts = [part for part in (self.stdout, self.stderr) if part]
        limit = FONTC_TAIL_CHARACTERS // max(len(parts), 1)
        return "\n".join(part[-limit:] for part in parts)


def _included_paths(features: str) -> list[str]:
    outside = _FEATURE_TOKEN.sub("", features)
    if "anon" in outside.lower():
        # An anonymous block is free text, so "#" and quotes around it mean
        # nothing certain: every include of the text counts.
        return _ANY_INCLUDE.findall(features)
    return [
        match[1]
        for match in _FEATURE_TOKEN.finditer(features)
        if match[1] is not None
    ]


def _stays_in_folder(path: str) -> bool:
    path = path.strip(string.whitespace + "\"'")
    return not (
        path.startswith(("/", "\\", "~")) or ".." in path or _DRIVE.match(path)
    )


def check_feature_includes(features: str) -> None:
    """Raise :class:`FeaturesRefused` unless every ``include`` of this feature
    code stays in the folder it is compiled in."""
    if not all(_stays_in_folder(path) for path in _included_paths(features)):
        raise FeaturesRefused(FEATURES_REFUSED)


def failure_message(result) -> str:
    """What the browser is told about a build that did not succeed, from its
    :class:`fontra_hive.runner.RunResult`: one of our sentences, never its log."""
    from . import runner

    if result.reason == runner.REFUSED_FEATURES:
        return FEATURES_REFUSED
    if result.reason == runner.REFUSED_COMBINATIONS:
        return TOO_MANY_COMBINATIONS
    if result.state == runner.TIMEOUT:
        return EXPORT_TOO_LONG
    if result.reason == runner.STOPPED:
        return COMPILER_STOPPED
    return EXPORT_FAILED


def can_build_fonts() -> bool:
    return all(
        importlib.util.find_spec(name) is not None
        for name in ("fontra_compile", "fontmake")
    )


def can_run_fontc() -> pathlib.Path | None:
    """The ``fontc`` program: ``$HIVE_FONTC`` (install.sh sets it), else
    ``fontc/current`` beside the Python environment (``$HIVE/fontc/current``
    for ``$HIVE/venv``), else one installed beside the interpreter (pip, before
    November 2026), else the one on the PATH; None when there is none."""
    candidates = []
    configured = os.environ.get(FONTC_VARIABLE, "").strip()
    if configured:
        candidates.append(pathlib.Path(configured))
    candidates.append(pathlib.Path(sys.prefix).parent / "fontc" / "current")
    candidates.append(pathlib.Path(sys.executable).with_name("fontc"))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which("fontc")
    return pathlib.Path(found) if found else None


def supported_formats() -> list[str]:
    formats = list(SOURCE_FORMATS)
    if can_build_fonts():
        formats += list(FONT_FORMATS)
    return formats


def all_formats() -> dict:
    """Every format a download may name: ``{format: (label, extension,
    zipped)}``."""
    return {**SOURCE_FORMATS, **GLYPHS_FORMATS, **FONT_FORMATS}


def can_export_glyphs() -> bool:
    from .glyphsexport import can_export

    return can_export()


def download_name(
    stem: str,
    format: str,
    *,
    ufo_only: bool = False,
    package: bool = False,
    several: bool = False,
) -> str:
    """The file's name. Sources as a designspace are ``<stem>-designspace.zip``
    (macOS unzips ``X.designspace.zip`` to a folder ``X.designspace``), or
    ``<stem>-ufo.zip`` when the font has no axis and a single source (``ufo_only``,
    known once the sources are written: :func:`build` names its result).
    Glyphs: ``<stem>.glyphs``, or ``<stem>.glyphspackage.zip`` for a font
    that came as a ``.glyphspackage`` (``package``), or ``<stem>-glyphs.zip``
    for one file per value of a discrete axis (``several``)."""
    if format == "designspace":
        return stem + ("-ufo.zip" if ufo_only else "-designspace.zip")
    if format == "glyphs" and several:
        return stem + "-glyphs.zip"
    if format == "glyphs" and package:
        return stem + ".glyphspackage.zip"
    label, extension, zipped = all_formats()[format]
    return stem + extension + (".zip" if zipped else "")


def safe_stem(name: str) -> str:
    """A file name without extension, whatever ``name`` is."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-")
    return stem or "font"


async def _copy(source: pathlib.Path, destination: pathlib.Path) -> None:
    from fontra.backends import getFileSystemBackend, newFileSystemBackend
    from fontra.backends.copy import copyFont

    sourceBackend = getFileSystemBackend(source)
    destBackend = newFileSystemBackend(destination)
    async with aclosing(sourceBackend), aclosing(destBackend):
        await copyFont(sourceBackend, destBackend)


async def _compile(source: pathlib.Path, destination: pathlib.Path) -> None:
    """As Fontra Pak does: discrete axes dropped (the default is built),
    variable composites decomposed, anchors propagated, then fontmake. The
    feature code is checked first; fontmake works in a folder of its own, where
    its includes are looked for."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import DiscreteFontAxis
    from fontra.workflow.workflow import Workflow

    source = source.resolve()
    destination = destination.resolve()
    sourceBackend = getFileSystemBackend(source)
    check_feature_includes((await sourceBackend.getFeatures()).text)
    folder = destination.parent / "compile"
    folder.mkdir(exist_ok=True)
    axes = await sourceBackend.getAxes()
    discrete = [a.name for a in axes.axes if isinstance(a, DiscreteFontAxis)]
    steps = [dict(filter="subset-axes", dropAxisNames=discrete)] if discrete else []
    steps += [
        dict(filter="decompose-composites", onlyVariableComposites=True),
        dict(filter="propagate-anchors"),
        dict(filter="drop-unreachable-glyphs"),
        dict(
            output="compile-fontmake",
            destination=destination.name,
            ufoTempDir=os.fspath(folder),
            options={"overlaps-backend": "pathops"},
        ),
    ]
    workflow = Workflow(config=dict(steps=steps), parentDir=source.parent)
    with contextlib.chdir(folder):
        async with workflow.endPoints(sourceBackend) as endPoints:
            for output in endPoints.outputs:
                await output.process(destination.parent, continueOnError=False)


def keep_rules_with_glyphs(doc, folder) -> None:
    """Rules (glyph substitutions) of a designspace whose glyphs are all in
    the font (the UFOs are in ``folder``): fontc stops on one that names a
    glyph the font does not have (an italic without I.narrow, say), where
    fontmake leaves it out."""
    names = set()
    for source in doc.sources:
        contents = folder / source.filename / "glyphs" / "contents.plist"
        if contents.is_file():
            names.update(plistlib.loads(contents.read_bytes()))
    if not names:
        return
    for rule in list(doc.rules):
        rule.subs = [(a, b) for a, b in rule.subs if a in names and b in names]
        if not rule.subs:
            doc.rules.remove(rule)


def has_one_source_without_axes(doc) -> bool:
    """A font without axes and with a single source: its UFO is all of it.
    (fontc 1.0.0 refused the designspace of such a font, a source without
    ``<location>``, and took the UFO alone.)"""
    return not doc.axes and len(doc.sources) == 1


def _package_features(package: pathlib.Path) -> str:
    """The feature code of a ``.fontra`` package, as fontc reads it."""
    features = package / "features.txt"
    return features.read_text("utf-8", "replace") if features.is_file() else ""


def _skipped_glyphs(package: pathlib.Path) -> list:
    """The glyphs a ``.fontra`` package says not to export
    (``public.skipExportGlyphs`` in its custom data), if any."""
    import json

    try:
        data = json.loads((package / "font-data.json").read_text("utf-8"))
    except (OSError, ValueError):
        return []
    custom = data.get("customData") if isinstance(data, dict) else None
    skipped = custom.get(SKIP_EXPORT_GLYPHS) if isinstance(custom, dict) else None
    return skipped if isinstance(skipped, list) else []


async def _fontc_input(source: pathlib.Path, out: pathlib.Path) -> pathlib.Path:
    """What fontc is given: the ``.fontra`` package itself (fontc reads it,
    pins discrete axes to their default, decomposes variable components and
    propagates anchors, as :func:`_compile` does before fontmake), its
    feature code checked first. A font that names glyphs not to export goes
    by a designspace (:func:`_prepare_sources`): fontc leaves them out there,
    not in a package."""
    check_feature_includes(_package_features(source))
    if _skipped_glyphs(source):
        logger.info("fontc reads a designspace: the font has glyphs not to export")
        return await _prepare_sources(source, out)
    return source


async def _glyphs_input(
    source: pathlib.Path,
    out: pathlib.Path,
    stem: str,
    compatibleFallback: bool | None = None,
) -> pathlib.Path | None:
    """What fontc is given for a version that has its Glyphs source (the
    template under ``hive/glyphs/``): the font written into it
    (:mod:`fontra_hive.glyphsexport`), as the *Glyphs (.glyphs)* download
    gives it. fontc then compiles it as it compiles the original: the
    instances, custom parameters and vertical metrics the ``.fontra`` does
    not have, the glyphs not exported, the bracket layers (their glyphs
    inheriting the kerning and the components of their parent). What the
    export does not write (font info, axes, sources changed in Hive) is not
    in the font either, as in the ``.glyphs``. None without a template or
    without fontra-glyphs. The feature code is checked first, then that of
    the file written, which is what fontc reads: read as data
    (:mod:`fontra_hive.glyphsfeatures`), every prefix, class and feature,
    disabled ones included (the export keeps the template's when the
    package's did not change)."""
    from . import glyphsexport, glyphsfeatures

    template = glyphsexport.template_in(source)
    if template is None or not glyphsexport.can_export():
        return None
    check_feature_includes(_package_features(source))
    out.mkdir(parents=True, exist_ok=True)
    suffix = ".glyphspackage" if template.suffix.lower() == ".glyphspackage" else ".glyphs"
    written = out / f"{safe_stem(stem)}{suffix}"
    report = await glyphsexport.export(
        source, template, written, compatibleFallback=compatibleFallback
    )
    glyphsfeatures.check_glyphs_file(written)
    logger.info("fontc reads the Glyphs source: %s", report.summary())
    return written


async def _prepare_sources(source: pathlib.Path, out: pathlib.Path) -> pathlib.Path:
    """The font as a designspace for fontc, written in ``out``: the filters
    of :func:`_compile` (same steps) and a designspace with its UFOs, rules
    that name a missing glyph left out. Returns what fontc is given: the
    designspace, or the UFO alone for a font without axes and a single source.
    Discrete axes are dropped (the default is built), as in :func:`_compile`.
    The feature code is checked first. Only for a font with glyphs not to
    export (:func:`_fontc_input`); the others go to fontc as they are."""
    from fontTools.designspaceLib import DesignSpaceDocument

    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import DiscreteFontAxis
    from fontra.workflow.workflow import Workflow

    source = source.resolve()
    out.mkdir(parents=True, exist_ok=True)
    out = out.resolve()
    sourceBackend = getFileSystemBackend(source)
    check_feature_includes((await sourceBackend.getFeatures()).text)
    axes = await sourceBackend.getAxes()
    discrete = [a.name for a in axes.axes if isinstance(a, DiscreteFontAxis)]
    steps = [dict(filter="subset-axes", dropAxisNames=discrete)] if discrete else []
    steps += [
        dict(filter="decompose-composites", onlyVariableComposites=True),
        dict(filter="propagate-anchors"),
        dict(filter="drop-unreachable-glyphs"),
        dict(output="fontra-write", destination=f"{source.stem}.designspace"),
    ]
    workflow = Workflow(config=dict(steps=steps), parentDir=source.parent)
    async with workflow.endPoints(sourceBackend) as endPoints:
        for output in endPoints.outputs:
            await output.process(out, continueOnError=False)
    designspace = out / f"{source.stem}.designspace"
    doc = DesignSpaceDocument.fromfile(designspace)
    if has_one_source_without_axes(doc):
        return out / doc.sources[0].filename
    keep_rules_with_glyphs(doc, out)
    doc.write(designspace)
    return designspace


def _without_paths(text: str, *folders: pathlib.Path) -> str:
    """No path of the server in what is logged or shown."""
    paths = set()
    for folder in folders:
        paths.update((os.fspath(folder), os.fspath(folder.resolve())))
    for path in sorted(paths, key=len, reverse=True):
        text = text.replace(path + os.sep, "").replace(path, "")
    return text


def _tail(data: bytes, *folders: pathlib.Path) -> str:
    text = _without_paths(data.decode("utf-8", "replace"), *folders)
    return text.strip()[-FONTC_TAIL_CHARACTERS:]


async def _compile_fontc(
    source: pathlib.Path,
    destination: pathlib.Path,
    timeout: float | None = None,
) -> None:
    """Run fontc on ``source`` (a ``.fontra`` package, a designspace or a
    UFO) and write ``destination``, in the folder of ``destination`` (the
    export's own). Anything but a font made raises :class:`FontcFailed`:
    an exit code other than 0 (a Rust panic ends with 101, and is no
    different), no file or an empty one, a program that does not start.
    ``timeout``: seconds; the runner's clock stops a build before that
    anyway, and kills what the build started."""
    fontc = can_run_fontc()
    if fontc is None:
        raise FontcFailed(None, stderr="fontc is not installed")
    source = source.resolve()
    destination = destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    folders = (source, source.parent, destination.parent, destination.parent.parent)
    environment = {k: os.environ[k] for k in _FONTC_ENVIRONMENT if k in os.environ}
    try:
        process = await asyncio.create_subprocess_exec(
            os.fspath(fontc),
            os.fspath(source),
            "--output-file",
            os.fspath(destination),
            cwd=destination.parent,
            env=environment,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        raise FontcFailed(None, stderr=_without_paths(str(error), *folders)) from error
    try:
        async with asyncio.timeout(timeout):
            stdout, stderr = await process.communicate()
    except TimeoutError as error:
        raise FontcFailed(None, stderr="fontc took too long") from error
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    failure = FontcFailed(
        process.returncode, _tail(stdout, *folders), _tail(stderr, *folders)
    )
    if process.returncode != 0:
        raise failure
    if not destination.is_file() or destination.stat().st_size == 0:
        raise failure


def _announce(progress, **event) -> None:
    """Tell the runner (and so the Download panel) what the build is doing:
    ``stage`` ``build`` when an engine starts, ``built`` when the font is
    made. Never a reason to stop the build."""
    if progress is None:
        return
    try:
        progress(event)
    except Exception:  # a channel that closed: the build goes on
        logger.debug("build event not sent", exc_info=True)


async def _build_font(
    source: pathlib.Path,
    out: pathlib.Path,
    stem: str,
    format: str,
    progress=None,
    compatibleFallback: bool | None = None,
) -> pathlib.Path:
    """``otf`` or ``ttf`` in ``out`` (``woff2`` starts from the ``ttf``). A
    TrueType font is made by fontc, then by fontmake if fontc cannot; an
    OpenType font by fontmake. One line of the log says which, how long."""
    target = out / f"{stem}.{'otf' if format == 'otf' else 'ttf'}"
    started = time.monotonic()
    engine, fallback, via = "fontmake", False, "fontra"
    if format != "otf" and can_run_fontc() is not None:
        _announce(progress, stage="build", engine="fontc")
        # A version with its Glyphs source: fontc compiles the .glyphs the
        # font is written into, as Glyphs would (instances, custom
        # parameters, bracket layers…); then the package itself.
        for way in ("glyphs", "fontra"):
            try:
                if way == "glyphs":
                    given = await _glyphs_input(
                        source, out / "glyphs", stem, compatibleFallback
                    )
                    if given is None:
                        continue
                else:
                    given = await _fontc_input(source, out / "fontc")
                await _compile_fontc(given, target)
                engine, via = "fontc", way
                break
            except (FeaturesRefused, MemoryError):
                raise
            except Exception as error:
                if isinstance(error, FontcFailed):
                    detail = f"exit code {error.returncode}\n{error.tail}"
                else:
                    detail = f"{type(error).__name__} before fontc ran"
                target.unlink(missing_ok=True)
                if way == "glyphs":
                    logger.warning(
                        "fontc could not build %s from the Glyphs source, the package "
                        "takes over: %s",
                        format,
                        detail,
                    )
                    continue
                fallback = True
                logger.warning(
                    "fontc could not build %s, fontmake takes over: %s", format, detail
                )
    if engine == "fontmake":
        _announce(progress, stage="build", engine="fontmake", fallback=fallback)
        await _compile(source, target)
    seconds = time.monotonic() - started
    logger.info(
        "engine=%s format=%s seconds=%.1f fallback=%s%s",
        engine,
        format,
        seconds,
        "yes" if fallback else "no",
        " via=glyphs" if engine == "fontc" and via == "glyphs" else "",
    )
    _announce(
        progress,
        stage="built",
        engine=engine,
        seconds=round(seconds, 1),
        fallback=fallback,
    )
    return target


def _zip(folder: pathlib.Path, destination: pathlib.Path, *extra: pathlib.Path) -> None:
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for root in (folder, *extra):
            if root.is_file():
                archive.write(root, root.name)
                continue
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(root.parent).as_posix())


async def build(
    source: pathlib.Path,
    work: pathlib.Path,
    stem: str,
    format: str,
    progress=None,
    *,
    compatibleFallback: bool | None = None,
) -> pathlib.Path:
    """``source``: a ``.fontra`` folder. Returns the file to download, in
    ``work``. ``progress``: called with one dict per build event (see
    :func:`_announce`) while a font is built. ``compatibleFallback``: the
    project's option GlyphsApp-compatible when the font keeps none (lot
    g3-s5b, :func:`fontra_hive.glyphsexport.export`). The sources as ``designspace``
    of a font without axes and with a single source are its UFO alone, in
    ``<stem>-ufo.zip``."""
    out = work / "out"
    out.mkdir(parents=True, exist_ok=True)
    if format == "fontra":
        result = work / download_name(stem, format)
        package = out / f"{stem}.fontra"
        shutil.copytree(source, package)
        _zip(package, result)
    elif format == "designspace":
        from fontTools.designspaceLib import DesignSpaceDocument

        designspace = out / f"{stem}.designspace"
        await _copy(source, designspace)
        ufos = sorted(out.glob("*.ufo"))
        doc = DesignSpaceDocument.fromfile(designspace)
        if has_one_source_without_axes(doc) and len(ufos) == 1:
            result = work / download_name(stem, format, ufo_only=True)
            _zip(ufos[0], result)
        else:
            result = work / download_name(stem, format)
            _zip(designspace, result, *ufos)
    elif format == "glyphs":
        result = await _build_glyphs(source, work, out, stem, progress, compatibleFallback)
    elif format in ("otf", "ttf"):
        result = work / download_name(stem, format)
        built = await _build_font(source, out, stem, format, progress, compatibleFallback)
        shutil.move(built, result)
    elif format == "woff2":
        from fontTools.ttLib import woff2

        result = work / download_name(stem, format)
        ttf = await _build_font(source, out, stem, format, progress, compatibleFallback)
        woff2.compress(str(ttf), str(result))
    else:
        raise ValueError(f"unknown format {format!r}")
    return result


def _value_key(value):
    """Two values of a discrete axis that are one (1 and 1.0): one key."""
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return repr(value)


def discrete_values(default, values, limit: int = MAX_COMBINATIONS + 1) -> list:
    """The values of a discrete axis as the export takes them: its default
    first, then the others in their order, each once (a value given twice
    would make two files of the same name). At most ``limit`` (beyond
    :data:`MAX_COMBINATIONS`, the count is all that matters)."""
    found, seen = [], set()
    for value in [default, *(values if isinstance(values, (list, tuple)) else ())]:
        key = _value_key(value)
        if key in seen:
            continue
        seen.add(key)
        found.append(value)
        if len(found) >= limit:
            break
    return found


def check_combinations(valueLists) -> int:
    """How many combinations the values of the discrete axes make
    (``valueLists``: one list per axis, :func:`discrete_values`); raises
    :class:`TooManyCombinations` beyond :data:`MAX_COMBINATIONS`, before any
    is built."""
    count = 1
    for values in valueLists:
        count *= max(len(values), 1)
        if count > MAX_COMBINATIONS:
            raise TooManyCombinations(TOO_MANY_COMBINATIONS)
    return count


def combinations_refusal(fontData: dict) -> str | None:
    """:data:`TOO_MANY_COMBINATIONS` when the discrete axes of a font
    (``fontData``: its ``font-data.json``) make too many combinations for
    the export to Glyphs, else None. Pure: no Fontra needed."""
    axes = (fontData.get("axes") or {}).get("axes") if isinstance(fontData, dict) else None
    discrete = [a for a in axes or [] if isinstance(a, dict) and "values" in a]
    try:
        check_combinations(discrete_values(a.get("defaultValue"), a.get("values")) for a in discrete)
    except TooManyCombinations as error:
        return str(error)
    return None


def discrete_combinations(axes) -> list[dict]:
    """Every combination of the values of the discrete axes (``axes``:
    Fontra's), as user locations, the defaults first: ``[{axis: value}]``;
    ``[]`` without discrete axis. :class:`TooManyCombinations` beyond
    :data:`MAX_COMBINATIONS`."""
    from fontra.core.classes import DiscreteFontAxis

    discrete = [
        (axis.name, discrete_values(axis.defaultValue, axis.values))
        for axis in axes
        if isinstance(axis, DiscreteFontAxis)
    ]
    check_combinations(values for _, values in discrete)
    combinations = [{}]
    for name, values in discrete:
        if len(values) == 1:
            # One value: added once to each combination, not rebuilt (audit
            # G2-V3: thousands of such axes).
            continue
        combinations = [{**c, name: v} for c in combinations for v in values]
    if not discrete:
        return []
    pinned = {name: values[0] for name, values in discrete if len(values) == 1}
    return [{**pinned, **c} for c in combinations] if pinned else combinations


def discrete_single_axes(axes) -> set:
    """The names of the discrete axes of ``axes`` (Fontra's) that have one
    value: not in the names of the files (:func:`combination_stem`)."""
    from fontra.core.classes import DiscreteFontAxis

    return single_value_axes(
        (axis.name, discrete_values(axis.defaultValue, axis.values))
        for axis in axes
        if isinstance(axis, DiscreteFontAxis)
    )


def _value_name(value) -> str:
    value = float(value)
    return str(int(value)) if value.is_integer() else str(value)


def axis_in_file(name) -> str:
    """A discrete axis' name as it enters a file name or a sentence: whole
    up to :data:`AXIS_NAME_IN_FILE` characters; beyond, its first
    :data:`AXIS_NAME_IN_FILE` characters and 8 hexadecimal digits of the
    whole name's hash, so that two long names that start alike stay apart
    (audit G2-F1)."""
    name = str(name)
    if len(name) <= AXIS_NAME_IN_FILE:
        return name
    digest = hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    return f"{name[:AXIS_NAME_IN_FILE]}-{digest}"


def combination_stem(stem: str, combination: dict, single=()) -> str:
    """``<stem>-<axis>-<value>…``, one pair per discrete axis, each name cut
    (:func:`axis_in_file`). ``single``: the axes of one value, left out of
    the name (they tell no file from another: audit G2-V3). The whole name
    is cut too, beyond :data:`FILE_STEM_CHARACTERS`, with a hash of the
    whole name: two combinations never share a file."""
    single = set(single)
    whole = safe_stem(
        stem
        + "".join(
            f"-{axis_in_file(name)}-{_value_name(v)}"
            for name, v in combination.items()
            if name not in single
        )
    )
    if len(whole) <= FILE_STEM_CHARACTERS:
        return whole
    digest = hashlib.sha256(whole.encode("utf-8")).hexdigest()[:8]
    return f"{whole[: FILE_STEM_CHARACTERS - 9].rstrip('.-')}-{digest}"


def single_value_axes(discrete) -> set:
    """The names of the discrete axes of one value (``discrete``: pairs of a
    name and its values, :func:`discrete_values`)."""
    return {name for name, values in discrete if len(values) == 1}


async def instantiated(source: pathlib.Path, location: dict, destination: pathlib.Path) -> pathlib.Path:
    """The font of ``source`` at ``location`` (user values of discrete
    axes), without those axes: a ``.fontra`` package at ``destination``, a
    copy of ``source`` (its template too, if any: each file has all that
    the font has in common) where only the font sources at these values
    stay, and the glyph sources at them, their kerning columns and the
    rules that hold there. Sources keep their ids, names and sparseness
    (Fontra's *instantiate* filter would make a sparse source a master).
    A glyph without a source at these values keeps those at the defaults."""
    from dataclasses import replace
    from functools import partial

    from fontra.backends import getFileSystemBackend
    from fontra.workflow.actions.axes import (
        filterConditionalSubstitutions,
        filterSubstitutionCondition,
    )

    from .glyphssettings import interpolate, same

    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination)
    backend = getFileSystemBackend(destination)
    try:
        axes = await backend.getAxes()
        byName = {a.name: a for a in axes.axes}

        def to_source(axis, value):
            return interpolate(axis.mapping, value) if axis.mapping else value

        pinned = {name: to_source(byName[name], v) for name, v in location.items()}
        defaults = {a.name: to_source(a, a.defaultValue) for a in axes.axes}

        def at(loc, where):
            return all(same(loc.get(n, defaults[n]), v) for n, v in where.items())

        def strip(loc):
            return {k: v for k, v in loc.items() if k not in pinned}

        sources = await backend.getSources()
        kept = {
            sid: replace(s, location=strip(s.location))
            for sid, s in sources.items()
            if at(s.location, pinned)
        }
        await backend.putAxes(
            replace(
                axes,
                axes=[a for a in axes.axes if a.name not in pinned],
                mappings=[
                    m
                    for m in axes.mappings
                    if not (set(m.inputLocation) | set(m.outputLocation)) & set(pinned)
                ],
            )
        )
        await backend.putSources(kept)
        kerning = await backend.getKerning()
        if kerning:
            newKerning = {}
            for kind, table in kerning.items():
                keep = [i for i, sid in enumerate(table.sourceIdentifiers) if sid in kept]
                newKerning[kind] = replace(
                    table,
                    sourceIdentifiers=[table.sourceIdentifiers[i] for i in keep],
                    values={
                        left: {right: [v[i] for i in keep] for right, v in rights.items()}
                        for left, rights in table.values.items()
                    },
                )
            await backend.putKerning(newKerning)
        substitutions = await backend.getConditionalSubstitutions()
        if substitutions.rules:
            await backend.putConditionalSubstitutions(
                filterConditionalSubstitutions(
                    substitutions, partial(filterSubstitutionCondition, pinned)
                )
            )
        glyphMap = await backend.getGlyphMap()
        defaultPins = {n: defaults[n] for n in pinned}
        for name, codePoints in glyphMap.items():
            glyph = await backend.getGlyph(name)
            if glyph is None:
                continue

            def full(s):
                base = sources[s.locationBase].location if s.locationBase in sources else {}
                return {**base, **s.location}

            chosen = [s for s in glyph.sources if at(full(s), pinned)]
            if not chosen:
                chosen = [s for s in glyph.sources if at(full(s), defaultPins)]
            keepNames = {s.layerName for s in chosen}
            dropped = {s.layerName for s in glyph.sources} - keepNames
            newSources = [replace(s, location=strip(s.location)) for s in chosen]
            for s in newSources:
                if s.locationBase is not None and s.locationBase not in kept:
                    # its font source is off these values: at its place, explicitly
                    base = sources.get(s.locationBase)
                    newSources[newSources.index(s)] = replace(
                        s,
                        locationBase=None,
                        location={**strip(base.location if base else {}), **s.location},
                    )
            layers = {
                n: L
                for n, L in glyph.layers.items()
                if n not in dropped and n.split("^", 1)[0] not in dropped
            }
            if newSources != glyph.sources or layers != glyph.layers:
                await backend.putGlyph(
                    name, replace(glyph, sources=newSources, layers=layers), list(codePoints)
                )
    finally:
        await backend.aclose()
    return destination


async def _write_glyphs(
    package: pathlib.Path,
    folder: pathlib.Path,
    stem: str,
    compatibleFallback: bool | None = None,
):
    """The font of ``package`` as a Glyphs source in ``folder``: written
    into its template (``<stem>.glyphs`` or ``<stem>.glyphspackage``), or
    into a skeleton (``<stem>.glyphs``). Returns ``(path, report)``."""
    from . import glyphsexport

    folder.mkdir(parents=True, exist_ok=True)
    template = glyphsexport.template_in(package)
    if template is not None and template.suffix.lower() == ".glyphspackage":
        written = folder / f"{stem}.glyphspackage"
    else:
        written = folder / f"{stem}.glyphs"
    report = await glyphsexport.export(
        package, template, written, compatibleFallback=compatibleFallback
    )
    return written, report


async def _build_glyphs(
    source: pathlib.Path,
    work: pathlib.Path,
    out: pathlib.Path,
    stem: str,
    progress=None,
    compatibleFallback: bool | None = None,
) -> pathlib.Path:
    """The font as a Glyphs source: written into the template the package
    holds (``<stem>.glyphs``, or ``<stem>.glyphspackage.zip``), or into a
    skeleton for a font without one (``<stem>.glyphs``); a font with
    discrete axes as one file per combination of their values, zipped
    (``<stem>-glyphs.zip``, each file ``<stem>-<axis>-<value>.glyphs``).
    What the export did goes to the Download panel (``summary``) and to the
    log."""
    from fontra.backends import getFileSystemBackend

    _announce(progress, stage="build", engine="glyphs")
    # Given only when the caller read one (lot g3-s5b).
    fallback = {} if compatibleFallback is None else {"compatibleFallback": compatibleFallback}
    backend = getFileSystemBackend(source)
    try:
        axes = (await backend.getAxes()).axes
    finally:
        await backend.aclose()
    combinations = discrete_combinations(axes)
    single = discrete_single_axes(axes)
    seconds = 0.0
    if combinations:
        files, reports = [], []
        for combination in combinations:
            name = combination_stem(stem, combination, single)
            package = await instantiated(source, combination, out / "discrete" / f"{name}.fontra")
            try:
                written, report = await _write_glyphs(package, out / "glyphs", name, **fallback)
            finally:
                # Each copy is a whole package, template included: gone
                # once its file is written, not at the end (audit G2-1).
                shutil.rmtree(package, ignore_errors=True)
            files.append(written)
            reports.append(report)
            seconds += report.seconds
        result = work / download_name(stem, "glyphs", several=True)
        _zip(files[0], result, *files[1:])
        names = ", ".join(sorted({axis_in_file(n) for c in combinations for n in c}))
        summary = (
            f"Glyphs: {len(files)} files, one per value of {names}; "
            + reports[0].summary()[len("Glyphs: ") :]
        )
    else:
        written, report = await _write_glyphs(source, out / "glyphs", stem, **fallback)
        if written.suffix.lower() == ".glyphspackage":
            result = work / download_name(stem, "glyphs", package=True)
            _zip(written, result)
        else:
            result = work / download_name(stem, "glyphs")
            shutil.move(written, result)
        summary = report.summary()
        seconds = report.seconds
        reports = [report]
    logger.info("glyphs export: %s (%.2f s)", summary, seconds)
    for report in reports:
        if report.refused:
            logger.info("glyphs left out: %s", "; ".join(report.refused[:20]))
    _announce(
        progress,
        stage="built",
        engine="glyphs",
        seconds=round(seconds, 2),
        summary=summary[:SUMMARY_CHARACTERS],
    )
    return result


# --- where the builds of the Download panel are ------------------------------------

RUN_ID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)


class BuildTracker:
    """The last thing each Download build said, in the server's memory: the
    browser chooses an identifier (a version 4 uuid), gives it with the export,
    and asks for it every few seconds. An entry stays ``keep`` seconds after
    its build ended, long enough for the last question; nothing is stored."""

    LIMIT = 256

    def __init__(self, keep: float = 120.0, clock=time.monotonic):
        self.keep = keep
        self.clock = clock
        self.entries: dict[str, dict] = {}

    def start(self, run: str, project: str) -> None:
        """Raises ValueError for an identifier of the wrong form or already
        known."""
        if not RUN_ID.fullmatch(run):
            raise ValueError("not an identifier")
        self._forget()
        if run in self.entries or len(self.entries) >= self.LIMIT:
            raise ValueError("known identifier")
        self.entries[run] = {
            "project": project,
            "state": "running",
            "stage": "",
            "engine": "",
            "fallback": False,
            "seconds": None,
            "summary": "",
            "started": self.clock(),
            "ended": None,
        }

    def update(self, run: str, event: dict) -> None:
        """An event of the runner; the ones without a ``stage`` (the steps of
        the recipe) say nothing of the build."""
        entry = self.entries.get(run)
        if entry is None or entry["ended"] is not None:
            return
        stage = event.get("stage")
        if not isinstance(stage, str):
            return
        entry["stage"] = stage
        engine = event.get("engine")
        if engine in ("fontc", "fontmake", "glyphs"):
            entry["engine"] = engine
        summary = event.get("summary")
        if isinstance(summary, str):
            entry["summary"] = " ".join(summary.split())[:SUMMARY_CHARACTERS]
        if "fallback" in event:
            entry["fallback"] = bool(event["fallback"])
        seconds = event.get("seconds")
        if isinstance(seconds, (int, float)) and not isinstance(seconds, bool):
            entry["seconds"] = round(float(seconds), 1)

    def finish(self, run: str, succeeded: bool) -> None:
        entry = self.entries.get(run)
        if entry is not None and entry["ended"] is None:
            entry["state"] = "done" if succeeded else "failed"
            entry["ended"] = self.clock()

    def project(self, run: str) -> str | None:
        self._forget()
        entry = self.entries.get(run)
        return None if entry is None else entry["project"]

    def snapshot(self, run: str) -> dict | None:
        """``{state, stage, engine, fallback, seconds, summary}``; ``seconds``
        is how long the font took once made, else how long the build has run;
        ``summary``, once an export to Glyphs is done: what it did."""
        self._forget()
        entry = self.entries.get(run)
        if entry is None:
            return None
        seconds = entry["seconds"]
        if seconds is None:
            seconds = round((entry["ended"] or self.clock()) - entry["started"], 1)
        found = {
            "state": entry["state"],
            "stage": entry["stage"],
            "engine": entry["engine"],
            "fallback": entry["fallback"],
            "seconds": seconds,
        }
        if entry["summary"]:
            found["summary"] = entry["summary"]
        return found

    def _forget(self) -> None:
        now = self.clock()
        for run, entry in list(self.entries.items()):
            if entry["ended"] is not None and now - entry["ended"] > self.keep:
                del self.entries[run]
