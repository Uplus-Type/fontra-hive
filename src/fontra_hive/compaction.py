"""Keeping a project's repository small: its loose objects packed.

Every commit writes its objects one file each, compressed alone ("loose").
On a CJK font, the tree of ``glyphs/`` alone is 1.5 MB per commit (63,000
entries), and two of them that differ by one entry share nothing until git
packs them: packed, the second is a delta of a few dozen bytes. Hence:

- :func:`compact_soon`: after some commits (``backend_git.COMPACTION_CHECK``)
  the backend asks; in a thread of this module, when the repository holds
  :data:`LOOSE_LIMIT` loose objects or more, they are packed. One compaction
  at a time per repository.
- :func:`compact`: the work itself, with the system's ``git`` when there is
  one (``git repack -d``: the loose objects that a reference reaches go
  into a new pack, with deltas, and only those that are now in a pack are
  removed). Every :data:`PACKS_LIMIT` packs, the small packs are rolled up
  into a bigger one (``--geometric=2``), only where dulwich reads on when a
  pack it knew is gone (dulwich ≥ 1.1). Without git: dulwich packs the
  loose objects, without deltas (fewer files; not much smaller).
- :func:`gc`: by hand (``fontra-hive gc``): everything into one pack, the
  unreachable objects kept loose and removed after two weeks only, as git
  does (``git repack -A -d``, then ``git prune --expire=2.weeks.ago``).

Nothing here touches a reference, and no object a reference reaches is
ever removed: an object written while git packs (a commit in progress)
stays loose, or is in a pack, and is packed next time.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import asyncio
import logging
import os
import pathlib
import shutil
import subprocess
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Loose objects from which the repository is packed (about 4 per commit).
LOOSE_LIMIT = 100
# Packs from which the small ones are rolled up (git repack --geometric).
PACKS_LIMIT = 12
# The longest a git command may run, in seconds (a first compaction of a
# repository that grew for weeks takes minutes).
GIT_TIMEOUT = 3600
# How long an unreachable object is kept (git's own default).
PRUNE_EXPIRE = "2.weeks.ago"

_executor = ThreadPoolExecutor(1, thread_name_prefix="hive-compaction")
_lock = threading.Lock()
_running: dict[str, Future] = {}  # repository -> its compaction in progress
_warned_without_git = False


@dataclass
class Objects:
    """What a repository's ``objects/`` holds."""

    loose: int = 0
    packs: int = 0
    bytes: int = 0

    def __str__(self) -> str:
        return f"{self.bytes / 1e6:.1f} MB ({self.loose} loose objects, {self.packs} packs)"


@dataclass
class Result:
    before: Objects
    after: Objects
    commands: list[str] = field(default_factory=list)
    seconds: float = 0.0


def count_objects(repo: os.PathLike | str) -> Objects:
    objects = pathlib.Path(repo) / "objects"
    found = Objects()
    try:
        folders = list(os.scandir(objects))
    except FileNotFoundError:
        return found
    for folder in folders:
        if len(folder.name) == 2 and folder.is_dir():
            for entry in os.scandir(folder.path):
                found.loose += 1
                found.bytes += _size(entry)
        elif folder.name == "pack" and folder.is_dir():
            for entry in os.scandir(folder.path):
                found.bytes += _size(entry)
                found.packs += entry.name.endswith(".pack")
    return found


def _size(entry: os.DirEntry) -> int:
    try:
        return entry.stat().st_size
    except FileNotFoundError:  # packed and removed meanwhile
        return 0


def _git() -> str | None:
    return shutil.which("git")


def _run_git(repo, *arguments: str) -> str:
    command = [_git(), "--git-dir", os.fspath(repo), *arguments]
    subprocess.run(
        command,
        check=True,
        capture_output=True,
        timeout=GIT_TIMEOUT,
        # The repository is the server's: no prompt, no user hooks.
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return " ".join(arguments)


def _dulwich_reads_on_vanished_packs() -> bool:
    """Whether dulwich goes on reading when git removed a pack it had
    opened (dulwich ≥ 1.1): only then are packs ever removed while the
    server runs."""
    try:
        from dulwich.pack import PackFileDisappeared  # noqa: F401
    except ImportError:
        return False
    return True


def compact(repo: os.PathLike | str, *, roll_up: bool | None = None) -> Result:
    """Pack the repository's loose objects (see the module's docstring).
    ``roll_up``: also roll the small packs into a bigger one (None: when
    there are :data:`PACKS_LIMIT` packs or more and it is safe)."""
    global _warned_without_git
    started = time.perf_counter()
    before = count_objects(repo)
    result = Result(before=before, after=before)
    if _git() is not None:
        if roll_up is None:
            roll_up = before.packs >= PACKS_LIMIT and _dulwich_reads_on_vanished_packs()
        if roll_up:
            try:
                result.commands.append(
                    _run_git(repo, "repack", "-d", "-q", "--geometric=2")
                )
            except subprocess.CalledProcessError:  # git < 2.32
                result.commands.append(_run_git(repo, "repack", "-d", "-q"))
        elif before.loose:
            result.commands.append(_run_git(repo, "repack", "-d", "-q"))
    elif before.loose:
        if not _warned_without_git:
            logger.warning(
                "git is not installed: loose objects are packed without deltas "
                "(install git to keep the repositories small)"
            )
            _warned_without_git = True
        from dulwich.repo import Repo

        with Repo(os.fspath(repo)) as r:
            r.object_store.pack_loose_objects()
        result.commands.append("dulwich pack_loose_objects")
    result.after = count_objects(repo)
    result.seconds = time.perf_counter() - started
    return result


def gc(repo: os.PathLike | str) -> Result:
    """By hand: everything reachable into one pack; the objects no
    reference reaches stay (loose) and are removed after two weeks."""
    started = time.perf_counter()
    before = count_objects(repo)
    result = Result(before=before, after=before)
    if _git() is None:
        result = compact(repo)
        result.commands.insert(0, "(git not installed)")
        return result
    result.commands.append(_run_git(repo, "repack", "-A", "-d", "-q"))
    result.commands.append(_run_git(repo, "prune", f"--expire={PRUNE_EXPIRE}"))
    result.after = count_objects(repo)
    result.seconds = time.perf_counter() - started
    return result


def _key(repo) -> str:
    return os.path.realpath(os.fspath(repo))


def compact_soon(repo: os.PathLike | str) -> Future | None:
    """In this module's thread: compact the repository if it holds
    :data:`LOOSE_LIMIT` loose objects or more. Nothing when its
    compaction is already running."""
    key = _key(repo)
    with _lock:
        running = _running.get(key)
        if running is not None and not running.done():
            return running
        future = _executor.submit(_maybe_compact, key)
        _running[key] = future

    def done(f: Future, key=key):
        with _lock:
            if _running.get(key) is f:
                del _running[key]

    future.add_done_callback(done)
    return future


def _maybe_compact(repo: str) -> Result | None:
    objects = count_objects(repo)
    if objects.loose < LOOSE_LIMIT and objects.packs < PACKS_LIMIT:
        return None
    try:
        result = compact(repo)
    except Exception:
        logger.exception("could not compact %s", repo)
        return None
    logger.info(
        "compacted %s in %.1f s: %s -> %s",
        repo,
        result.seconds,
        result.before,
        result.after,
    )
    return result


async def wait(repo: os.PathLike | str) -> None:
    """Until the repository's compaction in progress, if any, ends."""
    with _lock:
        running = _running.get(_key(repo))
    if running is not None:
        await asyncio.wrap_future(running)
