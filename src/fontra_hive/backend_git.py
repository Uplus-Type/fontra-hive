"""``GitFontraBackend``: a Fontra backend whose storage is a git branch.

It subclasses Fontra's own ``FontraBackend`` and only swaps the file system
for a virtual one over a git commit (:mod:`fontra_hive.vfs`). Everything about
the ``.fontra`` format (glyph JSON, ``glyph-info.csv``, ``kerning.csv``,
``features.txt``, ``font-data.json``, background images) is therefore the
upstream code, unchanged, and the files committed are byte-for-byte what
Fontra writes on disk.

What this class adds:

* a commit scheduler: writes are collected and committed together after a
  short delay (``commit_delay``), or immediately on ``flush()`` / ``aclose()``;
* attribution: each commit is authored by the user the edit came from
  (``set_author`` / the ``current_author`` context variable);
* external change detection: the branch head is polled and, when someone else
  moved it (a merge, a restore, another server), the affected glyphs are
  reloaded and the FontHandler is notified exactly as the file-system backend
  notifies it for external file changes; when it moved under a commit of
  ours (made again on the new head), what the others committed is reloaded
  the same way once ours is done (audit G2-2).
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Awaitable, Callable

from fontra.backends.filewatcher import Change
from fontra.backends.fontra import FontraBackend, componentNamesFromGlyphData
from fontra.core.glyphdependencies import GlyphDependencies
from fontra.core.protocols import WritableFontBackend
from fontra.core.subprocess import runInSubProcess

from .fontdiff import (
    FONT_DATA,
    FONT_FILES,
    KERNING_FILE,
    domains_of,
    font_changes,
    title_words,
)
from .gitstore import (
    DEFAULT_BRANCH,
    GitRepoStore,
    RefMovedError,
    Signature,
    glyphs_trailer,
    one_line,
)
from . import compaction
from .vfs import GitPath, GitTree

logger = logging.getLogger(__name__)

# The author of the edits currently being written. The Hive project manager
# sets it per connection before the FontHandler writes to the backend.
current_author: contextvars.ContextVar[Signature | None] = contextvars.ContextVar(
    "fontra_hive_current_author", default=None
)

ANONYMOUS = Signature("Unknown user", "unknown@fontrahive.com")


class GitFontraBackend(FontraBackend):
    """Fontra backend reading and writing a branch of a bare git repository."""

    def __init__(
        self,
        store: GitRepoStore,
        branch: str = DEFAULT_BRANCH,
        *,
        author: Signature | None = None,
        commit_delay: float = 2.0,
        commit_max_interval: float = 0.0,
        poll_interval: float = 2.0,
        read_only: bool = False,
        commit: str | None = None,
    ):
        """``commit``: read that commit instead of the branch head; the
        backend is then read-only and never follows the branch.
        ``commit_delay``: seconds without an edit before a commit;
        ``commit_max_interval``: at most one commit by one person in that
        many seconds (their edits in between go into the next one)."""
        self.store = store
        self.branch = branch
        self.default_author = author
        self.commit_delay = commit_delay
        self.commit_max_interval = commit_max_interval
        self.poll_interval = poll_interval
        self.fixed_commit = commit
        self.read_only = read_only or commit is not None

        if commit is not None:
            head, label = commit, f"{store.path.name}@{commit[:10]}"
        else:
            head, label = store.head(branch), f"{store.path.name}@{branch}"
        if head is None:
            raise FileNotFoundError(f"branch {branch!r} does not exist in {store.path}")
        self.tree = GitTree(store, head, label=label)
        self.tree.read_only = self.read_only
        self._commit_handle: asyncio.TimerHandle | None = None
        self._pending_authors: dict[str, Signature] = {}
        self._poll_task: asyncio.Task | None = None
        self._last_commit_by_us: str | None = None
        # One commit at a time, in a thread (_commit_job) or, for a forced
        # flush, on the event loop; the thread's own repository object.
        self._commit_lock = threading.Lock()
        self._job: _CommitJob | None = None
        self._commit_store: GitRepoStore | None = None
        self._last_commit_at: dict[str, float] = {}  # email -> time.monotonic()
        self._commits_since_compaction_check = 0
        self._dependencies_task: asyncio.Future | None = None
        self._dependencyEdits: set[str] = set()  # glyph files written meanwhile
        # Reloads of what others committed while a commit of ours was in
        # flight (_CommitJob.external), running on the event loop.
        self._reloads: set[asyncio.Task] = set()

        super().__init__(path=GitPath(self.tree))

    # --- construction helpers -------------------------------------------------

    @classmethod
    def fromPath(cls, path) -> WritableFontBackend:  # type: ignore[override]
        """``path`` is ``<repo dir>`` or ``<repo dir>@<branch>``."""
        path = str(path)
        repo, _, branch = (
            path.rpartition("@") if "@" in path else (path, "", DEFAULT_BRANCH)
        )
        return cls(GitRepoStore.open(repo), branch or DEFAULT_BRANCH)

    @classmethod
    def createFromPath(cls, path) -> WritableFontBackend:  # type: ignore[override]
        raise NotImplementedError(
            "create a project with GitRepoStore.create() and import_directory()"
        )

    @property
    def head(self) -> str | None:
        return self.tree.commit_sha

    # --- attribution ----------------------------------------------------------

    def set_author(self, author: Signature | None) -> None:
        self.default_author = author

    def _author(self) -> Signature:
        return current_author.get() or self.default_author or ANONYMOUS

    # --- commit scheduling ----------------------------------------------------

    def fileWatcherIgnoreNextChange(self, path) -> None:
        # FontraBackend calls this after every file it writes: the natural
        # place to notice that the tree changed and to schedule a commit.
        super().fileWatcherIgnoreNextChange(path)
        self._noteGlyphWrite(path)
        if isinstance(path, GitPath):
            self._pending_authors[path.relative] = self._author()
            self._schedule_commit()

    def _schedule_commit(self, delay: float | None = None) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop: flush() will commit
        if self._commit_handle is not None:
            self._commit_handle.cancel()
        self._commit_handle = loop.call_later(
            self.commit_delay if delay is None else delay, self._commit_soon
        )

    def flush(self) -> None:
        """Write scheduled files (FontraBackend's own scheduler) and commit
        now, on the event loop (a snapshot, a merge, a restoration, closing:
        what follows reads the branch)."""
        super().flush()
        if self._commit_handle is not None:
            self._commit_handle.cancel()
            self._commit_handle = None
        self.commit_pending()

    # --- commits in a thread ----------------------------------------------------

    def _commit_soon(self) -> None:
        """The timer: commit, in a thread, the edits of the people whose last
        commit is old enough (commit_max_interval); the others wait for
        their turn."""
        self._commit_handle = None
        super().flush()  # Fontra's own scheduler: glyph info, font data…
        if self._job is not None:
            return  # one in flight: _finish_job schedules what is left
        due, wait = self._due_paths()
        if due:
            self._start_job(due)
        if wait is not None:
            self._schedule_commit(max(wait, self.commit_delay))

    def _due_paths(self) -> tuple[list[str], float | None]:
        """The pending paths whose author may commit now, and in how many
        seconds the next of the others may (None: nobody waits)."""
        now = time.monotonic()
        due, wait = [], None
        for path in self.tree.pending:
            author = self._pending_authors.get(path) or self._author()
            last = self._last_commit_at.get(author.email)
            if last is None or now - last >= self.commit_max_interval:
                due.append(path)
            else:
                left = last + self.commit_max_interval - now
                wait = left if wait is None else min(wait, left)
        return due, wait

    def _start_job(self, paths: list[str] | None = None) -> asyncio.Future:
        changes = self.tree.take_pending(paths)
        authors = {path: self._pending_authors.pop(path, None) for path in changes}
        job = _CommitJob(changes, authors, self.tree.commit_sha)
        self._job = job
        loop = asyncio.get_running_loop()
        future = loop.run_in_executor(_COMMIT_THREADS, self._run_job, job)
        future.add_done_callback(lambda _: self._finish_job(job))
        return future

    async def commit_in_background(self) -> str | None:
        """Commit what is pending now as the timer does it (in a thread),
        after the commit in flight; returns the new head (None: nothing to
        commit). What *Update metrics* commits first, off the event loop
        (audit G2-4); for tests and measures."""
        super().flush()
        if self._commit_handle is not None:
            self._commit_handle.cancel()
            self._commit_handle = None
        while self._job is not None:
            await self._job.finished
        if not self.tree.has_pending():
            return None
        self._start_job()
        job = self._job
        await job.finished
        if job.error is not None:
            raise job.error
        return job.head

    def _run_job(self, job: "_CommitJob") -> None:
        """In a thread: commit the job's changes, unless a forced flush took
        them over first."""
        with self._commit_lock:
            if job.taken_over:
                return
            try:
                self._commit_changes(job, self._thread_store())
            except Exception as error:
                job.error = error
            job.ran = True

    def _finish_job(self, job: "_CommitJob") -> None:
        """Back on the event loop. ``job.finished`` is done once what others
        committed meanwhile is reloaded too (``job.reload``)."""
        self._apply_job(job)
        if self._job is job:
            self._job = None
        if job.finished is not None and not job.finished.done():
            if job.reload is not None and not job.reload.done():
                job.reload.add_done_callback(lambda _task, job=job: _settle(job.finished))
            else:
                job.finished.set_result(None)
        if self.tree.has_pending() and self._commit_handle is None:
            self._schedule_commit()
        self._check_compaction(len(job.done))

    def _apply_job(self, job: "_CommitJob") -> None:
        """What the job committed goes into the tree's listing (once); what
        it could not commit is pending again."""
        if job.applied or not job.ran:
            return
        job.applied = True
        now = time.monotonic()
        if job.done:
            committed = {}
            for author, subset in job.done:
                committed.update(subset)
                self._last_commit_at[author.email] = now
            self.tree.apply_committed(job.head, committed, entries=job.entries)
            self._last_commit_by_us = job.head
            if job.external:
                # The branch had moved under this commit: the head is ours
                # now, so the poll would never see what moved it (audit G2-2).
                external, job.external = job.external, {}
                job.reload = self._reload_soon(external)
        if job.error is not None:
            failed = self.tree.inflight
            self.tree.restore_inflight()
            for path in failed:
                if job.authors.get(path) is not None:
                    self._pending_authors.setdefault(path, job.authors[path])
            logger.error(
                "could not commit to %s: %r", self.branch, job.error,
                exc_info=job.error,
            )

    def commit_pending(self) -> str | None:
        """Commit pending changes now, on the event loop (after the commit
        in flight, if any). Returns the new commit sha, or None."""
        job = self._job
        with self._commit_lock:
            if job is not None:
                if job.ran:
                    self._apply_job(job)  # done: its callback will find it so
                else:
                    # Still waiting for a thread: committed here, with the rest.
                    job.taken_over = True
                    job.applied = True
                    self.tree.restore_inflight()
                    for path, author in job.authors.items():
                        if author is not None:
                            self._pending_authors.setdefault(path, author)
                    if job.finished is not None and not job.finished.done():
                        job.finished.set_result(None)
                    self._job = None
            if not self.tree.has_pending():
                return None
            changes = self.tree.take_pending()
            authors = {path: self._pending_authors.pop(path, None) for path in changes}
            job = _CommitJob(changes, authors, self.tree.commit_sha, loop=False)
            try:
                self._commit_changes(job, self._thread_store())
            except Exception as error:
                job.error = error
            job.ran = True
            self._apply_job(job)
        self._check_compaction(len(job.done))
        if job.error is not None:
            raise job.error
        return job.head

    def _thread_store(self) -> GitRepoStore:
        """The repository as the commits see it: an object of its own, used
        under the commit lock only (dulwich's objects are not shared
        between threads)."""
        if self._commit_store is None:
            self._commit_store = GitRepoStore.open(self.store.path)
        return self._commit_store

    def _commit_changes(self, job: "_CommitJob", store: GitRepoStore) -> None:
        """Commit ``job.changes`` on ``job.base``, one commit per author, so
        that attribution stays exact even when two people's edits fell into
        the same window. Fills ``job.done``, ``job.head`` and, when the
        branch had moved, ``job.entries``."""
        by_author: dict[str, tuple[Signature, dict[str, bytes | None]]] = {}
        for path, data in job.changes.items():
            author = job.authors.get(path) or self._author()
            by_author.setdefault(author.email, (author, {}))[1][path] = data

        head, moved = job.base, False
        foreign: list[tuple[str | None, str]] = []  # (ours, theirs): moves of the branch
        for author, subset in by_author.values():
            for attempt in range(3):
                # Said in words against the parent it is committed on.
                message = _commit_message(
                    subset,
                    _before(store, head, subset),
                    _sourcesFontData(store, head, subset),
                )
                try:
                    head = store.commit(
                        subset,
                        branch=self.branch,
                        message=message,
                        author=author,
                        expected_head=head,
                    )
                    break
                except RefMovedError as e:
                    # Someone else moved the branch: our pending files go on
                    # the new head (file-level: our files win).
                    logger.info(
                        "branch %s moved (%s), re-applying pending changes",
                        self.branch,
                        e,
                    )
                    foreign.append((head, e.actual))
                    head, moved = e.actual, True
            else:
                raise RuntimeError(
                    f"could not commit to {self.branch!r} after 3 attempts"
                )
            job.done.append((author, subset))
            job.head = head
        if moved:
            job.entries = store.list_tree(head)
            # What the others committed meanwhile (Update metrics, Restore,
            # another server…): the open font must reload it, as
            # check_external_changes would have, had the branch not been
            # taken by this commit (audit G2-2). Our own files win: those
            # stay as the font has them.
            ours = set(job.changes)
            external: dict[str, str] = {}
            for before, after in foreign:
                for change in store.diff(before, after):
                    if change.path not in ours:
                        external[change.path] = change.kind
            job.external = external

    def _check_compaction(self, commits: int) -> None:
        """Every COMPACTION_CHECK commits, see whether the repository needs
        packing (in a thread of its own: compaction.maybe_compact)."""
        self._commits_since_compaction_check += commits
        if self._commits_since_compaction_check < COMPACTION_CHECK:
            return
        self._commits_since_compaction_check = 0
        compaction.compact_soon(self.store.path)

    async def wait_for_compaction(self) -> None:
        """Until the repository's compaction, if one runs, ends."""
        await compaction.wait(self.store.path)

    async def aclose(self) -> None:
        if self._dependencies_task is not None and not self._dependencies_task.done():
            self._dependencies_task.cancel()
        if self._poll_task is not None:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
        await super().aclose()  # flush(): what is pending is committed
        for task in list(self._reloads):
            task.cancel()  # nobody is left to tell
        if self._reloads:
            await asyncio.gather(*self._reloads, return_exceptions=True)
        if self._commit_store is not None:
            self._commit_store.close()
            self._commit_store = None

    # --- glyph dependencies: read in a process, as Fontra's backend does ------------

    def _startGlyphDependencies(self) -> asyncio.Future:
        """Read every glyph's components in a subprocess (a CJK font: tens of
        thousands of files, seconds of work that would otherwise hold the
        event loop). The edits made meanwhile are read again at the end."""
        files = [
            (path, value)
            for path, value in self.tree.snapshot().items()
            if value is not None and _isGlyphFile(path)
        ]
        self._dependencyEdits = set()
        task = asyncio.ensure_future(
            runInSubProcess(_componentsOfGlyphs, str(self.store.path), files)
        )
        task.add_done_callback(self._glyphDependenciesRead)
        self._dependencies_task = task
        return task

    def _glyphDependenciesRead(self, task: asyncio.Future) -> None:
        if task.cancelled():
            return
        if task.exception() is not None:
            logger.error("could not read the glyphs' components: %r", task.exception())
            self._dependencies_task = None  # asked again: tried again
            return
        from fontra.backends.filenames import fileNameToString

        dependencies = GlyphDependencies()
        for path, componentNames in task.result().items():
            name = fileNameToString(path[len("glyphs/") : -len(".json")])
            dependencies.update(name, componentNames)
        self._glyphDependencies = dependencies
        # Glyphs written while the subprocess read them: read again here.
        edits, self._dependencyEdits = self._dependencyEdits, set()
        self._updateGlyphDependencies(
            (None, str(self.path / path)) for path in sorted(edits)
        )

    @property
    def glyphDependencies(self):  # type: ignore[override]
        async def get():
            if self._glyphDependencies is None:
                task = self._dependencies_task or self._startGlyphDependencies()
                await asyncio.shield(task)
                if self._glyphDependencies is None:  # it failed: once more
                    await asyncio.shield(self._startGlyphDependencies())
                if self._glyphDependencies is None:
                    raise RuntimeError("could not read the glyphs' components")
            return self._glyphDependencies

        return get()

    def _noteGlyphWrite(self, path) -> None:
        """A glyph file written while the components are being read: read
        again when they are."""
        if (
            self._glyphDependencies is None
            and self._dependencies_task is not None
            and isinstance(path, GitPath)
            and _isGlyphFile(path.relative)
        ):
            self._dependencyEdits.add(path.relative)

    def _updateGlyphDependencies(self, changes) -> None:
        """Keep "glyphs using this glyph" true after a change made elsewhere
        (a Restore, an import, another server): FontraBackend only updates it
        for edits made through putGlyph()/deleteGlyph(). Only the glyph files
        that changed are read again; not built yet = nothing to do (being
        built: read again when it is)."""
        import json

        from fontra.backends.filenames import fileNameToString

        glyphsDir = str(self.glyphsDir)
        prefix = str(self.path) + "/"
        if self._glyphDependencies is None:
            if self._dependencies_task is not None:
                for _, path in changes:
                    if path.startswith(glyphsDir + "/") and path.endswith(".json"):
                        self._dependencyEdits.add(path[len(prefix) :])
            return
        for _, path in changes:
            if not (path.startswith(glyphsDir + "/") and path.endswith(".json")):
                continue
            glyphPath = GitPath(self.tree, path[len(prefix) :])
            glyphName = fileNameToString(glyphPath.stem)
            try:
                glyphData = json.loads(glyphPath.read_text())
            except FileNotFoundError:
                componentNames = ()  # deleted
            except json.JSONDecodeError as e:
                logger.error("error while reading components of %s: %r", path, e)
                continue
            else:
                componentNames = componentNamesFromGlyphData(glyphData)
            self._glyphDependencies.update(glyphName, componentNames)

    async def findGlyphsThatUseGlyph(self, glyphName):
        return sorted((await self.glyphDependencies).usedBy.get(glyphName, []))

    def startOptionalBackgroundTasks(self) -> None:
        """As Fontra's backend: the glyphs' components are read at the
        opening, in a subprocess."""
        if self._glyphDependencies is None and self._dependencies_task is None:
            self._startGlyphDependencies()

    # --- external changes: poll the branch head ------------------------------------

    async def watchExternalChanges(
        self, callback: Callable[[Any], Awaitable[None]]
    ) -> None:
        self.fileWatcherCallbacks.append(callback)
        if self._poll_task is None:
            self._poll_task = asyncio.create_task(self._poll_loop())

    async def fileWatcherClose(self) -> None:
        pass

    async def _poll_loop(self) -> None:
        while True:
            await asyncio.sleep(self.poll_interval)
            try:
                await self.check_external_changes()
            except Exception:  # pragma: no cover - keep polling whatever happens
                logger.exception("error while checking the branch head")

    async def check_external_changes(self) -> dict[str, Any] | None:
        """Compare the branch head with what we hold; reload what changed and
        notify the FontHandler. Returns the reload pattern (None = reload all)
        or an empty dict when nothing changed."""
        if self.fixed_commit is not None:
            return {}  # a fixed commit never changes
        if self._job is not None:
            return {}  # our own commit is moving the head: look after it
        head = self.store.head(self.branch)
        if head == self.tree.commit_sha or head is None:
            return {}
        old = self.tree.commit_sha
        changes = {
            (
                Change.deleted if c.kind == "delete" else Change.modified,
                str(self.path / c.path),
            )
            for c in self.store.diff(old, head)
        }
        # Pending (uncommitted) edits of ours are kept on top of the new head.
        pending = self.tree.pending
        self.tree.reset(head)
        self.tree.pending = pending
        return await self._reload(changes)

    async def _reload(self, changes) -> dict[str, Any] | None:
        """What changed (``{(Change, path)}``, the tree already holding it)
        read again, and the FontHandler notified: the reload pattern."""
        self._updateGlyphDependencies(changes)
        # FontraBackend reads kerning.csv and features.txt again only when
        # they exist: one deleted (a restoration to a version without
        # kerning, without features) would stay in memory.
        for kind, path in changes:
            if kind == Change.deleted and path == str(self.kerningPath):
                self.fontData.kerning = {}
            elif kind == Change.deleted and path == str(self.featureTextPath):
                self.fontData.features.text = ""
        reloadPattern = await self.fileWatcherProcessChanges(changes)
        if reloadPattern or reloadPattern is None:
            await self.fileWatcherNotifyCallbacks(reloadPattern)
        return reloadPattern

    def _reload_soon(self, external: dict[str, str]) -> asyncio.Task | None:
        """Reload, on the event loop, the files others committed while a
        commit of ours was in flight (``{path: kind}``, :class:`_CommitJob`
        ``external``). None without a running loop (nobody to tell)."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
        changes = {
            (
                Change.deleted if kind == "delete" else Change.modified,
                str(self.path / path),
            )
            for path, kind in external.items()
        }
        task = loop.create_task(self._reload_external(changes))
        self._reloads.add(task)
        task.add_done_callback(self._reloads.discard)
        return task

    async def _reload_external(self, changes) -> None:
        try:
            await self._reload(changes)
        except Exception:  # pragma: no cover - the poll goes on whatever happens
            logger.exception("error while reloading what moved %s", self.branch)


# The commits' threads: a commit of a CJK font is pure Python work (the
# glyphs/ folder's tree, the message) that would hold the event loop, and so
# every editor of the server, for most of a second. One commit at a time per
# branch (GitFontraBackend._commit_lock); several branches at once.
COMMIT_THREADS = 4
_COMMIT_THREADS = ThreadPoolExecutor(COMMIT_THREADS, thread_name_prefix="hive-commit")

# How many commits of a branch between two looks at its repository's loose
# objects (compaction.compact_soon).
COMPACTION_CHECK = 20


class _CommitJob:
    """The changes taken for one commit (one per author) and what came of
    it: ``done`` (author, changes) committed, ``head``, ``entries`` (the new
    head's listing, when the branch had moved), ``error``."""

    def __init__(self, changes, authors, base, *, loop: bool = True):
        self.changes: dict[str, bytes | None] = changes
        self.authors: dict[str, Signature | None] = authors
        self.base: str | None = base
        self.done: list[tuple[Signature, dict[str, bytes | None]]] = []
        self.head: str | None = None
        self.entries: dict[str, str] | None = None
        # What others committed while the branch moved under this commit
        # ({path: "add" | "modify" | "delete"}, our own files left out), and
        # the reload of it (GitFontraBackend._reload_soon).
        self.external: dict[str, str] = {}
        self.reload: asyncio.Task | None = None
        self.error: Exception | None = None
        self.ran = False  # the thread (or the forced flush) went through it
        self.applied = False  # its result is in the tree
        self.taken_over = False  # a forced flush committed its changes itself
        self.finished: asyncio.Future | None = (
            asyncio.get_running_loop().create_future() if loop else None
        )


def _settle(future: asyncio.Future | None) -> None:
    if future is not None and not future.done():
        future.set_result(None)


def _before(
    store: GitRepoStore, head: str | None, changes: dict[str, bytes | None]
) -> dict[str, bytes | None]:
    """The font files among ``changes`` as they are in the commit the
    changes go on (None: absent)."""
    before: dict[str, bytes | None] = {}
    for path in changes:
        if path in FONT_FILES:
            try:
                before[path] = store.read_file(head, path) if head else None
            except KeyError:
                before[path] = None
    return before


def _sourcesFontData(
    store: GitRepoStore, head: str | None, changes: dict[str, bytes | None]
) -> bytes | None:
    """The ``font-data.json`` of the commit the changes go on, when they
    change the kerning without it: the kerning names its sources by their
    names, not their identifiers."""
    if KERNING_FILE not in changes or FONT_DATA in changes or not head:
        return None
    try:
        return store.read_file(head, FONT_DATA)
    except KeyError:
        return None


def _isGlyphFile(path: str) -> bool:
    return path.startswith("glyphs/") and path.endswith(".json") and path.count("/") == 1


def _componentsOfGlyphs(
    repoPath: str, files: list[tuple[str, str | bytes]]
) -> dict[str, set[str]]:
    """In a subprocess: path -> the names of the components of each glyph
    file (``files``: path -> blob id, or its bytes when not committed)."""
    import json

    store = GitRepoStore.open(repoPath)
    read = store._raw_reader()
    found: dict[str, set[str]] = {}
    try:
        for path, value in files:
            data = value if isinstance(value, bytes) else read(value.encode("ascii"))
            try:
                found[path] = componentNamesFromGlyphData(json.loads(data))
            except (ValueError, TypeError, AttributeError) as e:
                logger.error("error while extracting component info from %s: %r", path, e)
    finally:
        store.close()
    return found


# How many sentences of the summary the commit message carries in its body.
MAX_SUMMARY_LINES = 12


def _commit_message(
    changes: dict[str, bytes | None],
    before: dict[str, bytes | None] | None = None,
    fontData: bytes | None = None,
) -> str:
    """The message of a commit: a title in words ("Edit axes, features; Edit
    A, B"), what changed beyond the glyph (one sentence per line,
    :mod:`fontra_hive.fontdiff`), and the trailers ``Hive-Glyphs`` (the
    glyphs changed) and ``Hive-Font`` (the domains beyond the glyph touched:
    fontsettings, kerning, plugindata). ``before``: the font files as they
    are in the parent (absent: compared with nothing, said by file name).
    ``fontData``: the head's ``font-data.json``, which names the kerning's
    sources when the changes do not hold it."""
    from fontra.backends.filenames import fileNameToString

    # Every text from the font goes through one_line before it enters the
    # message: a name never starts a line, so never forges a trailer.
    glyphs = sorted(
        one_line(fileNameToString(p[len("glyphs/") : -len(".json")]))
        for p in changes
        if p.startswith("glyphs/") and p.endswith(".json")
    )
    fontFiles = [p for p in changes if p in FONT_FILES]
    summary = []
    if before is not None and fontFiles:
        try:
            summary = font_changes(
                before, {p: changes[p] for p in fontFiles}, fontData=fontData
            )
        except Exception:  # never lose an edit over its description
            logger.exception("could not describe the change of %s", fontFiles)
            summary = []
    # A glyph made or deleted changes the glyph info too: the glyphs' names
    # say it already.
    words = title_words(
        c for c in summary if not (glyphs and c.area == "glyphInfo")
    )
    described = set(fontFiles) if before is not None and summary else set()
    others = sorted(
        one_line(p) for p in changes if not p.startswith("glyphs/") and p not in described
    )
    parts = []
    if words:
        parts.append(f"Edit {words}")
    if glyphs:
        shown = ", ".join(glyphs[:8]) + (
            f" (+{len(glyphs) - 8})" if len(glyphs) > 8 else ""
        )
        parts.append(f"Edit {shown}")
    if others:
        parts.append("Update " + ", ".join(others))
    title = one_line("; ".join(parts) or "Update")
    body = [one_line(c.summary) for c in summary[:MAX_SUMMARY_LINES]]
    if len(summary) > MAX_SUMMARY_LINES:
        body.append(f"… and {len(summary) - MAX_SUMMARY_LINES} more")
    trailers = []
    if glyphs and (line := glyphs_trailer(glyphs)) is not None:
        trailers.append(line)
    domains = domains_of(summary)
    if domains:
        trailers.append(f"Hive-Font: {' '.join(domains)}")
    message = title
    if body:
        message += "\n\n" + "\n".join(body)
    if trailers:
        message += "\n\n" + "\n".join(trailers)
    return message + "\n"
