"""Git storage for Fontra Hive projects.

One *bare* git repository per project. The tree of every commit is a complete
``.fontra`` package (``font-data.json``, ``glyph-info.csv``, ``kerning.csv``,
``features.txt``, ``glyphs/*.json``, ``background-images/*``), so a plain
``git clone`` of a project gives a folder Fontra can open as is.

This module talks to git objects directly (blobs, trees, commits, refs) and
never uses a working tree nor shells out to the ``git`` command. It is written
against dulwich (pure Python); the API is deliberately small so that a pygit2
implementation can replace it without touching the backend.

Concurrency model: a commit is built from a known parent and the branch
reference is updated with compare-and-swap. If the reference moved in the
meantime, :class:`RefMovedError` is raised and the caller re-applies its
changes on top of the new head.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import stat
import threading
import time
import unicodedata
import zlib
from dataclasses import dataclass, replace
from typing import Callable, Iterable, Iterator, Mapping

from dulwich import diff_tree
from dulwich.index import commit_tree
from dulwich.object_store import iter_tree_contents
from dulwich.file import FileLocked
from dulwich.objects import Blob, Commit, Tag, Tree
from dulwich.repo import Repo

from .sizedcache import SizedCache
from .yielding import pause

DEFAULT_BRANCH = "main"
FILE_MODE = 0o100644
DIR_MODE = stat.S_IFDIR


class RefMovedError(Exception):
    """The branch moved while a commit was being prepared (compare-and-swap failed)."""

    def __init__(self, branch: str, expected: str | None, actual: str | None):
        super().__init__(
            f"branch {branch!r} moved: expected {expected}, found {actual}"
        )
        self.branch = branch
        self.expected = expected
        self.actual = actual


class Signature:
    """A git author or committer."""

    __slots__ = ("name", "email")

    def __init__(self, name: str, email: str):
        self.name = name
        self.email = email

    def encode(self) -> bytes:
        # A name never ends the line of the commit header it is in, nor
        # holds an address of its own (person_name).
        return f"{person_name(self.name)} <{person_name(self.email)}>".encode("utf-8")

    def __repr__(self) -> str:
        return f"Signature({self.name!r}, {self.email!r})"


SERVER_SIGNATURE = Signature("Fontra Hive", "hive@fontrahive.com")


@dataclass(frozen=True)
class CommitInfo:
    sha: str
    author: str
    email: str
    time: int
    message: str
    parents: tuple[str, ...]
    # Name of the snapshot this commit belongs to (the first snapshot made
    # after it on the branch), or None for changes since the last snapshot.
    # Only filled in by ``log(..., snapshots=...)``.
    snapshot: str | None = None
    # The same for the glyph snapshots of the glyph asked for (the first one
    # made after it), with ``log(..., glyph_snapshots=...)``.
    glyph_snapshot: str | None = None


@dataclass(frozen=True)
class SnapshotInfo:
    """A named point of a branch: an empty commit (same tree as its parent)
    whose message carries a ``Hive-Snapshot:`` trailer, plus an annotated tag
    ``snapshot/<name>`` pointing at it. The tag is what makes it a snapshot:
    a commit with the trailer but no tag is an ordinary commit. Nothing is
    rewritten: the commits since the previous snapshot stay in the history,
    the snapshot groups them.
    """

    name: str  # tag-safe slug, unique in the repository
    title: str  # as typed by the user
    sha: str
    author: str
    time: int
    base: str | None  # sha of the previous snapshot on the branch, if any
    changes: int  # commits grouped by this snapshot (since ``base``)
    glyphs: tuple[str, ...]  # glyphs changed by those commits, sorted


@dataclass(frozen=True)
class GlyphSnapshotInfo:
    """A named version of one or more glyphs (not of the whole font): an
    annotated tag ``glyph-snapshot/<name>`` on the commit that was the
    branch head, whose message lists the glyphs. No commit is added. In a
    glyph's history, it groups that glyph's versions made since its previous
    glyph snapshot."""

    name: str  # tag-safe slug, unique in the repository
    title: str
    sha: str  # the commit it names
    author: str
    time: int
    glyphs: tuple[str, ...]


@dataclass(frozen=True)
class ArchivedBranch:
    """A branch deleted before all its changes were in the default branch:
    an annotated tag ``archive/<name>`` on its last commit, whose message
    says which branch it was, who made it and who deleted it."""

    tag: str  # "archive/bold", "archive/bold-2"…
    branch: str  # the branch's name
    sha: str  # its last commit
    time: int  # when it was deleted
    deletedBy: str  # display name
    deletedByUsername: str | None
    info: dict  # what was known about the branch (maker, start…)
    deletedByUid: str | None = None  # the account (RV-R2D-4); None: an older archive


@dataclass(frozen=True)
class TreeChange:
    kind: str  # "add" | "modify" | "delete"
    path: str


def _b(s: str) -> bytes:
    return s.encode("utf-8")


def _s(b: bytes) -> str:
    return b.decode("utf-8")


def _is_safe_ref_name(name: str) -> bool:
    """A name that stays inside ``refs/heads/`` or ``refs/tags/``: dulwich
    reads loose references as files, so ``../../x`` would read any file."""
    if not isinstance(name, str) or not name or len(name) > 255:
        return False
    if any(c in name for c in "\\\x00\n\r") or name.startswith("/"):
        return False
    return all(part not in ("", ".", "..") for part in name.split("/"))


def _branch_ref(branch: str) -> bytes:
    if not _is_safe_ref_name(branch):
        raise KeyError(f"invalid branch name {branch!r}")
    return _b(f"refs/heads/{branch}")


def _tag_ref(tag: str) -> bytes:
    if not _is_safe_ref_name(tag):
        raise KeyError(f"invalid tag name {tag!r}")
    return _b(f"refs/tags/{tag}")


def swap_ref(refs, ref: bytes, old: bytes | None, new: bytes) -> bool:
    """Compare-and-swap a reference. ``old`` None means the reference must not
    exist yet (dulwich's ``set_if_equals`` would then set it unconditionally).
    False when it moved, or when someone else is moving it right now (its
    lock file is there): the caller reads it again."""
    try:
        if old is None:
            return refs.add_if_new(ref, new)
        return refs.set_if_equals(ref, old, new)
    except FileLocked:
        return False


SNAPSHOT_TAG_PREFIX = "snapshot/"
GLYPH_SNAPSHOT_TAG_PREFIX = "glyph-snapshot/"
ARCHIVE_TAG_PREFIX = "archive/"
UPSTREAM_BRANCH_PREFIX = "upstream/"  # mirrors of remote branches (remote.py)
HIVE_META_REF = b"refs/hive/meta"
BRANCH_INFO_FILE = "branches.json"

# One lock per repository, in the process, around the writes of
# refs/hive/meta (RV-R2D-5): its writers (the event loop, the merges'
# threads) wait their turn instead of racing; the compare-and-swap stays,
# for a writer in another process.
_META_LOCKS: dict[str, threading.RLock] = {}
_META_LOCKS_LOCK = threading.Lock()


def _meta_lock(path) -> threading.RLock:
    key = os.path.realpath(os.fspath(path))
    with _META_LOCKS_LOCK:
        lock = _META_LOCKS.get(key)
        if lock is None:
            lock = _META_LOCKS[key] = threading.RLock()
        return lock

# The same characters as hive-api's ``validate_branch_name``.
_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
_RESERVED_BRANCH_PREFIXES = (
    SNAPSHOT_TAG_PREFIX,
    GLYPH_SNAPSHOT_TAG_PREFIX,
    ARCHIVE_TAG_PREFIX,
    UPSTREAM_BRANCH_PREFIX,
)


# The branches that mirror a remote repository's (upstream/<branch>): only
# the pull writes them.
FOLLOWS_REMOTE = "This branch follows the remote repository: pull to update it."


def follows_remote(branch: str | None) -> bool:
    """Whether ``branch`` mirrors a remote branch (``upstream/…``), which no
    route writes but the pull. Whatever its case: on a disk that ignores
    case, ``Upstream/main`` is the file of ``upstream/main``."""
    return isinstance(branch, str) and branch.casefold().startswith(
        UPSTREAM_BRANCH_PREFIX
    )


def branch_name_error(name: str) -> str | None:
    """Why ``name`` is not an acceptable branch name, or None. Letters,
    digits, ``.``, ``_``, ``-`` and ``/``, within git's rules
    (``git check-ref-format``); not a commit sha, not one of the prefixes
    Hive uses for its tags (a ``ref=`` would become ambiguous)."""
    if not name or not _BRANCH_RE.match(name):
        return "Use letters, digits, “.”, “_”, “-” and “/” (100 at most)."
    parts = name.split("/")
    if (
        any(
            not part or part.startswith(".") or part.endswith(".lock") for part in parts
        )
        or ".." in name
        or name.endswith(".")
        or name.startswith("-")
        or name == "HEAD"
    ):
        return f"{name!r} is not a valid branch name."
    if re.fullmatch(r"[0-9a-f]{40}", name):
        return "A branch name cannot look like a commit id."
    if name.startswith(_RESERVED_BRANCH_PREFIXES):
        return f"Branch names cannot start with {name.split('/')[0]}/."
    return None


def snapshot_slug(title: str) -> str:
    """A tag-safe name for a snapshot title: ASCII letters, digits, ``.``,
    ``_`` and ``-`` (``"Relecture client n°1"`` -> ``"relecture-client-n1"``)."""
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", text.strip().lower())
    text = re.sub(r"-{2,}", "-", text).strip("-.")
    text = re.sub(r"\.{2,}", ".", text)
    if text.endswith(".lock"):
        text = text[: -len(".lock")]
    return text[:64].strip("-.")


# The folders whose list is kept per tree (:meth:`GitRepoStore.file_sha`):
# a CJK font's glyphs/ holds tens of thousands of files, and finding one
# path in it by dulwich parses the whole folder each time (about 60 ms on
# 63,000 glyphs, so a grid of glyphs came at 16 a second).
LISTED_FOLDERS = ("glyphs",)
# Kept per (repository, tree sha): a tree never changes. Bounded in bytes
# (about 13 MB for 63,000 glyphs) and in entries.
FOLDER_LIST_BYTES = 96 * 1024 * 1024
FOLDER_LIST_ENTRIES = 64
FOLDER_LISTS = SizedCache(FOLDER_LIST_BYTES, FOLDER_LIST_ENTRIES)


class GitRepoStore:
    """A bare git repository holding one Fontra Hive project."""

    def __init__(self, repo: Repo):
        self.repo = repo

    # --- lifecycle ---------------------------------------------------------

    @classmethod
    def open(cls, path: os.PathLike | str) -> "GitRepoStore":
        return cls(Repo(os.fspath(path)))

    @classmethod
    def create(cls, path: os.PathLike | str) -> "GitRepoStore":
        path = pathlib.Path(path)
        path.mkdir(parents=True, exist_ok=False)
        repo = Repo.init_bare(os.fspath(path))
        repo.refs.set_symbolic_ref(b"HEAD", _branch_ref(DEFAULT_BRANCH))
        return cls(repo)

    @property
    def path(self) -> pathlib.Path:
        return pathlib.Path(self.repo.path)

    def close(self) -> None:
        self.repo.close()

    # --- references --------------------------------------------------------

    def head(self, branch: str = DEFAULT_BRANCH) -> str | None:
        try:
            ref = _branch_ref(branch)
        except KeyError:  # not a name a branch can have: no such branch
            return None
        sha = self.repo.refs.read_ref(ref)
        if not sha:
            return None
        # Only a branch of that exact name: on a disk that ignores case,
        # "Upstream/main" would read (and write) the file of "upstream/main".
        if branch not in self.branches():
            return None
        return _s(sha)

    def branches(self) -> list[str]:
        """The branches, by their exact names (as git lists them)."""
        return sorted(_s(ref) for ref in self.repo.refs.keys(base=b"refs/heads"))

    def create_branch(self, name: str, from_ref: str = DEFAULT_BRANCH) -> str:
        sha = self.resolve(from_ref)
        ok = self.repo.refs.add_if_new(_branch_ref(name), _b(sha))
        if not ok:
            raise ValueError(f"branch {name!r} already exists")
        return sha

    def delete_branch(self, name: str, default: str = DEFAULT_BRANCH) -> None:
        if name == default:
            raise ValueError("the default branch cannot be deleted")
        del self.repo.refs[_branch_ref(name)]

    def branch_name_error(self, name: str) -> str | None:
        """Why ``name`` cannot be a new branch of this repository (None: it
        can): a safe subset of git's rules, plus Hive's reserved prefixes,
        plus git's own constraint that ``a`` and ``a/b`` cannot coexist."""
        error = branch_name_error(name)
        if error:
            return error
        # Compared whatever the case: on a disk that ignores case, two names
        # that differ only by case are one file.
        folded = name.casefold()
        for existing in self.branches():
            other = existing.casefold()
            if other == folded:
                return f"There is already a branch {existing!r}."
            if folded.startswith(other + "/") or other.startswith(folded + "/"):
                return f"{name!r} clashes with the branch {existing!r}."
        return None

    def ahead_behind(self, ref: str, base: str) -> tuple[int, int]:
        """How many commits ``ref`` has that ``base`` has not (ahead), and the
        other way round (behind)."""
        a, b = _b(self.resolve(ref)), _b(self.resolve(base))
        if a == b:
            return 0, 0
        ahead = sum(1 for _ in self.repo.get_walker(include=[a], exclude=[b]))
        behind = sum(1 for _ in self.repo.get_walker(include=[b], exclude=[a]))
        return ahead, behind

    # --- branch information (who made a branch, when, from what) -----------
    #
    # Kept in git, outside the font's history: a commit chain on
    # ``refs/hive/meta`` whose tree holds ``branches.json``. It travels with
    # the repository (backups are bundles of all refs) but a plain clone,
    # which fetches branches and tags only, does not see it.

    def branch_info(self) -> dict[str, dict]:
        return self._branch_info_at(self.repo.refs.read_ref(HIVE_META_REF))

    def _branch_info_at(self, sha: bytes | None) -> dict[str, dict]:
        """``branches.json`` of one commit of ``refs/hive/meta``."""
        if not sha:
            return {}
        try:
            data = self.read_file(_s(sha), BRANCH_INFO_FILE)
        except KeyError:
            return {}
        try:
            info = json.loads(data)
        except ValueError:
            return {}
        return info if isinstance(info, dict) else {}

    def set_branch_info(
        self,
        name: str,
        info: dict | None,
        author: Signature = SERVER_SIGNATURE,
        _attempts: int = 5,
    ) -> None:
        """Record (or forget, with None) what is known about a branch."""
        self.update_meta(
            {name: info},
            message=f"{'Forget' if info is None else 'Describe'} branch {name}",
            author=author,
            _attempts=_attempts,
        )

    def update_branch_info(
        self,
        name: str,
        mutate: Callable[[dict | None], dict | None],
        author: Signature = SERVER_SIGNATURE,
        message: str | None = None,
    ) -> dict | None:
        """Change some keys of what is known about a branch: ``mutate(info)``
        receives a copy of its information as it is at the moment of writing
        (None: nothing known) and returns it changed (None: forget it). Run
        again if someone wrote meanwhile, so that a change made by someone
        else to the other keys is never undone (audit R2D-4). Returns the
        information written."""
        written: list = []

        def apply(info):
            result = mutate(info)
            written[:] = [result]
            return result

        self.update_meta(
            {name: apply},
            message=message or f"Describe branch {name}",
            author=author,
        )
        return written[0] if written else self.branch_info().get(name)

    def meta_file(self, path: str) -> bytes | None:
        """A file kept on ``refs/hive/meta`` beside ``branches.json`` (the
        partial merges: ``partial-merges/<sha>.json``), None when absent."""
        sha = self.repo.refs.read_ref(HIVE_META_REF)
        if not sha:
            return None
        try:
            return self.read_file(_s(sha), path)
        except KeyError:
            return None

    def meta_head(self) -> str | None:
        sha = self.repo.refs.read_ref(HIVE_META_REF)
        return _s(sha) if sha else None

    def update_meta(
        self,
        branches: Mapping[str, dict | None] | None = None,
        files: Mapping[str, bytes | None] | None = None,
        *,
        message: str,
        author: Signature = SERVER_SIGNATURE,
        _attempts: int = 5,
    ) -> None:
        """One commit on ``refs/hive/meta``: the information of some
        branches (None: forget it) and some files beside it (None:
        removed), everything else kept. The writers of one repository in
        this process wait their turn (RV-R2D-5); the compare-and-swap on the
        reference retries when another process wrote meanwhile.

        A branch's information may be a function, ``mutate(info) -> info``:
        it receives a copy of that branch's information as it is in the
        commit being replaced, so that it changes only its own keys, and runs
        again at each attempt (audit R2D-4). A whole dict replaces the
        entry: for a branch made or restored, never for a branch in use."""
        with _meta_lock(self.repo.path):
            self._update_meta(branches, files, message, author, _attempts)

    def _update_meta(self, branches, files, message, author, _attempts) -> None:
        branches = dict(branches or {})
        files = dict(files or {})
        for attempt in range(_attempts):
            old = self.repo.refs.read_ref(HIVE_META_REF)
            entries = self.list_tree(_s(old)) if old else {}
            if branches:
                everything = self._branch_info_at(old)
                changed = False
                for name, info in branches.items():
                    if callable(info):
                        before = everything.get(name)
                        current = json.loads(json.dumps(before)) if before is not None else None
                        info = info(current)
                        if info == before:
                            continue
                    if info is None:
                        changed = everything.pop(name, None) is not None or changed
                    else:
                        everything[name] = info
                        changed = True
                if not changed and not files:
                    return
                data = _b(json.dumps(everything, indent=1, sort_keys=True) + "\n")
                files[BRANCH_INFO_FILE] = data
            store = self.repo.object_store
            for path, data in files.items():
                path = _normalize_path(path)
                if data is None:
                    entries.pop(path, None)
                else:
                    blob = Blob.from_string(data)
                    store.add_object(blob)
                    entries[path] = _s(blob.id)
            tree_id = commit_tree(
                store, [(_b(p), _b(sha), FILE_MODE) for p, sha in sorted(entries.items())]
            )
            now = int(time.time())
            c = Commit()
            c.tree = tree_id
            c.parents = [old] if old else []
            c.author = c.committer = author.encode()
            c.author_time = c.commit_time = now
            c.author_timezone = c.commit_timezone = 0
            c.encoding = b"UTF-8"
            c.message = _b(one_line(message) + "\n")
            store.add_object(c)
            if swap_ref(self.repo.refs, HIVE_META_REF, old, c.id):
                return
            files.pop(BRANCH_INFO_FILE, None)
            time.sleep(0.01 * (attempt + 1))  # someone else writes: a moment
        raise RefMovedError("refs/hive/meta", None, None)

    def tags(self) -> list[str]:
        prefix = b"refs/tags/"
        return sorted(
            _s(ref[len(prefix) :])
            for ref in self.repo.refs.keys()
            if ref.startswith(prefix)
        )

    def create_tag(
        self,
        name: str,
        ref: str = DEFAULT_BRANCH,
        message: str = "",
        tagger: Signature = SERVER_SIGNATURE,
    ) -> str:
        sha = self.resolve(ref)
        tag = Tag()
        tag.name = _b(name)
        tag.object = (Commit, _b(sha))
        tag.tagger = tagger.encode()
        tag.tag_time = int(time.time())
        tag.tag_timezone = 0
        tag.message = _b(message or name)
        self.repo.object_store.add_object(tag)
        ok = self.repo.refs.add_if_new(_tag_ref(name), tag.id)
        if not ok:
            raise ValueError(f"tag {name!r} already exists")
        return _s(tag.id)

    def delete_tag(self, name: str) -> None:
        del self.repo.refs[_tag_ref(name)]

    # --- deleted branches ------------------------------------------------

    def archive_branch(
        self,
        branch: str,
        *,
        tagger: Signature = SERVER_SIGNATURE,
        deleted_by: str | None = None,
        deleted_by_uid: str | None = None,
    ) -> str:
        """Keep the last commit of ``branch`` as a tag ``archive/<branch>``
        (``-2``, ``-3``… when taken), with what is known about the branch;
        returns the tag's name. The branch itself is not deleted here."""
        head = self.head(branch)
        if head is None:
            raise KeyError(branch)
        info = self.branch_info().get(branch) or {}
        message = (
            f"Branch {one_line(branch)}, deleted before being merged\n\n"
            f"Hive-Archived-Branch: {one_line(branch)}\n"
            f"Hive-Deleted-By: {one_line(deleted_by or '')}\n"
            + (f"Hive-Deleted-By-Uid: {one_line(deleted_by_uid)}\n" if deleted_by_uid else "")
            + f"Hive-Branch-Info: {json.dumps(info, sort_keys=True)}\n"
        )
        existing = set(self.tags())
        n = 1
        while True:
            tag = ARCHIVE_TAG_PREFIX + branch + ("" if n == 1 else f"-{n}")
            n += 1
            if tag in existing:
                continue
            try:
                self.create_tag(tag, head, message=message, tagger=tagger)
            except ValueError:  # made meanwhile
                continue
            return tag

    def archived_branches(self) -> list[ArchivedBranch]:
        """The deleted branches kept as ``archive/*`` tags, newest first."""
        prefix = _b("refs/tags/" + ARCHIVE_TAG_PREFIX)
        result = []
        for ref in self.repo.refs.keys():
            if not ref.startswith(prefix):
                continue
            tag = self.repo[self.repo.refs[ref]]
            if not isinstance(tag, Tag):
                continue
            name = _s(ref[len(b"refs/tags/") :])
            tagger = _s(tag.tagger)
            display, _, email = tagger.partition(" <")
            email = email.rstrip(">")
            try:
                info = json.loads(_trailer(tag.message, b"Hive-Branch-Info:") or "{}")
            except ValueError:
                info = {}
            result.append(
                ArchivedBranch(
                    tag=name,
                    branch=_trailer(tag.message, b"Hive-Archived-Branch:")
                    or name[len(ARCHIVE_TAG_PREFIX) :],
                    sha=_s(tag.object[1]),
                    time=tag.tag_time,
                    deletedBy=display,
                    deletedByUsername=(
                        _trailer(tag.message, b"Hive-Deleted-By:")
                        or (email[: -len("@hive")] if email.endswith("@hive") else None)
                    ),
                    info=info if isinstance(info, dict) else {},
                    deletedByUid=_trailer(tag.message, b"Hive-Deleted-By-Uid:") or None,
                )
            )
        result.sort(key=lambda a: (-a.time, a.tag))
        return result

    def resolve(self, ref: str) -> str:
        """Resolve a branch name, tag name or commit sha to a commit sha."""
        if len(ref) == 40 and all(c in "0123456789abcdef" for c in ref):
            return ref
        for candidate in (_branch_ref(ref), _tag_ref(ref)):
            sha = self.repo.refs.read_ref(candidate)
            if sha:
                obj = self.repo[sha]
                if isinstance(obj, Tag):
                    obj = self.repo[obj.object[1]]
                return _s(obj.id)
        raise KeyError(f"unknown ref {ref!r}")

    def resolve_commit(self, ref: str) -> str:
        """:meth:`resolve`, for a ref that must name a commit: a full id of
        a tree, a blob or nothing raises KeyError (a 404 for the routes),
        never an AttributeError further on."""
        sha = self.resolve(ref)
        try:
            obj = self.repo[_b(sha)]
        except (KeyError, ValueError):
            raise KeyError(f"unknown ref {ref!r}")
        if not isinstance(obj, Commit):
            raise KeyError(f"{ref!r} is not a commit")
        return sha

    def first_commit(self, sha: str) -> str:
        """The first commit (the import) of the first-parent line of
        ``sha``: commit objects only."""
        store = self.repo.object_store
        commit_id = _b(sha)
        while True:
            parents = store[commit_id].parents
            if not parents:
                return _s(commit_id)
            commit_id = parents[0]

    # --- reading -----------------------------------------------------------

    def tree_sha(self, commit_sha: str) -> str:
        return _s(self.repo[_b(commit_sha)].tree)

    def list_tree(self, commit_sha: str) -> dict[str, str]:
        """Return a flat mapping ``path -> blob sha`` for the whole tree of a commit."""
        result: dict[str, str] = {}
        store = self.repo.object_store
        tree = self.repo[self.repo[_b(commit_sha)].tree]
        for entry in iter_tree_contents(store, tree.id):
            pause()  # a CJK font: tens of thousands (yielding)
            result[_s(entry.path)] = _s(entry.sha)
        return result

    def list_tree_modes(self, commit_sha: str) -> dict[str, tuple[int, str]]:
        """Like :meth:`list_tree`, with each entry's mode: ``path -> (mode,
        sha)``, for callers that must tell links from files."""
        store = self.repo.object_store
        tree = self.repo[self.repo[_b(commit_sha)].tree]
        return {
            _s(entry.path): (entry.mode, _s(entry.sha))
            for entry in iter_tree_contents(store, tree.id)
        }

    def read_blob(self, blob_sha: str) -> bytes:
        return self.repo[_b(blob_sha)].data

    def file_sha(self, commit_sha: str, path: str) -> str | None:
        """The blob sha of ``path`` in a commit, or None when it is absent.
        A file of a large folder (``glyphs/``) is found in the folder's
        list, read once per tree and kept (:data:`FOLDER_LISTS`)."""
        sha = self._sha_of_path(commit_sha, path)
        return None if sha is None else _s(sha)

    def _sha_of_path(self, commit_sha: str, path: str) -> bytes | None:
        tree = self.repo[self.repo[_b(commit_sha)].tree]
        folder, slash, name = path.partition("/")
        if slash and folder in LISTED_FOLDERS and name and "/" not in name:
            try:
                mode, folder_sha = tree[_b(folder)]
            except KeyError:
                return None
            if not stat.S_ISDIR(mode):
                return None
            return self.folder_list(folder_sha).get(_b(name))
        try:
            _mode, sha = tree.lookup_path(self.repo.object_store.__getitem__, _b(path))
        except KeyError:
            return None
        return sha

    def glyphs_template(self, commit_sha: str) -> str | None:
        """The path of the Glyphs source kept at import in a commit's tree
        (``hive/glyphs/<name>.glyphs`` or ``.glyphspackage``), or None: two
        trees read, whatever the size of the font."""
        from .glyphsexport import TEMPLATE_FOLDER, is_template_name

        sha = self._sha_of_path(commit_sha, TEMPLATE_FOLDER)
        if sha is None:
            return None
        folder = self.repo.object_store[sha]
        if not isinstance(folder, Tree):
            return None
        for entry in sorted(folder.iteritems(), key=lambda e: e.path):
            name = _s(entry.path)
            if not is_template_name(name):
                continue
            isFolder = stat.S_ISDIR(entry.mode)
            if isFolder == name.lower().endswith(".glyphspackage"):
                return f"{TEMPLATE_FOLDER}/{name}"
        return None

    def folder_files(self, commit_sha: str | None, folder: str) -> dict[str, str]:
        """``path -> blob sha`` of the files under ``folder`` in a commit
        (paths from the tree's root); empty when it is absent."""
        if commit_sha is None:
            return {}
        sha = self._sha_of_path(commit_sha, folder)
        if sha is None or not isinstance(self.repo.object_store[sha], Tree):
            return {}
        return {
            f"{folder}/{_s(entry.path)}": _s(entry.sha)
            for entry in iter_tree_contents(self.repo.object_store, sha)
        }

    def folder_list(self, tree_sha: str | bytes) -> dict[bytes, bytes]:
        """``name -> blob sha`` of the files of a folder (a tree), read once
        and kept per tree sha: a commit's ``glyphs/``. Subfolders are not
        listed."""
        if isinstance(tree_sha, str):
            tree_sha = _b(tree_sha)
        key = (os.fspath(self.repo.path), tree_sha)
        found = FOLDER_LISTS.get(key)
        if found is None:
            found = self._read_folder(tree_sha)
            # About 150 bytes an entry (a dict's slot, two bytes objects).
            FOLDER_LISTS.set(key, found, size=256 + 150 * len(found))
        return found

    def _read_folder(self, tree_sha: bytes) -> dict[bytes, bytes]:
        tree = self.repo.object_store[tree_sha]
        return {
            entry.path: entry.sha
            for entry in tree.iteritems()
            if not stat.S_ISDIR(entry.mode)
        }

    def _raw_reader(self) -> Callable[[bytes], bytes]:
        """``read(hex id) -> raw contents`` of an object: a loose object read
        straight from its file (dulwich would build the object first), a
        packed one through dulwich."""
        store = self.repo.object_store
        root = getattr(store, "path", None)

        def read(sha: bytes) -> bytes:
            if root is not None:
                name = sha.decode("ascii")
                try:
                    with open(os.path.join(root, name[:2], name[2:]), "rb") as f:
                        data = zlib.decompress(f.read())
                except FileNotFoundError:
                    pass
                else:
                    return data[data.index(b"\0") + 1 :]
            return store.get_raw(sha)[1]

        return read

    def first_parent_and_files(
        self, commit_sha: str, paths: Iterable[str]
    ) -> tuple[str | None, tuple[str | None, ...]]:
        """``(first parent, blob shas)`` of a commit, for ``paths`` at the
        top of its tree (None: absent): one commit and one tree read, raw
        (no object built), to walk a long history cheaply."""
        get_raw = self._raw_reader()
        raw = get_raw(_b(commit_sha))
        # "tree <id>", then "parent <id>" lines (the first parent first).
        first, second = (raw.split(b"\n", 2) + [b"", b""])[:2]
        tree = first[5:] if first.startswith(b"tree ") else None
        parent = second[7:] if second.startswith(b"parent ") else None
        if tree is None:
            raise KeyError(f"not a commit: {commit_sha}")
        entries = get_raw(tree)
        found: dict[bytes, str] = {}
        position, end = 0, len(entries)
        while position < end:
            space = entries.index(b" ", position)
            nul = entries.index(b"\0", space)
            found[entries[space + 1 : nul]] = entries[nul + 1 : nul + 21].hex()
            position = nul + 21
        blobs = tuple(found.get(_b(path)) for path in paths)
        return (_s(parent) if parent else None), blobs

    def read_file(self, commit_sha: str, path: str) -> bytes:
        """The contents of ``path`` in a commit (KeyError: absent). A file
        of ``glyphs/`` is found as :meth:`file_sha` finds it."""
        sha = self._sha_of_path(commit_sha, path)
        if sha is None:
            raise KeyError(path)
        return self.repo[sha].data

    def commit_info(self, commit_sha: str) -> CommitInfo:
        c = self.repo[_b(commit_sha)]
        author = _s(c.author)
        name, _, email = author.partition(" <")
        return CommitInfo(
            sha=_s(c.id),
            author=name,
            email=email.rstrip(">"),
            time=c.author_time,
            message=_s(c.message).rstrip("\n"),
            parents=tuple(_s(p) for p in c.parents),
        )

    # --- writing -----------------------------------------------------------

    def commit(
        self,
        changes: Mapping[str, bytes | None],
        *,
        branch: str = DEFAULT_BRANCH,
        message: str,
        author: Signature,
        committer: Signature = SERVER_SIGNATURE,
        expected_head: str | None | object = ...,
        timestamp: int | None = None,
        merge_parents: Iterable[str] = (),
    ) -> str:
        """Apply ``changes`` (``path -> bytes`` to write, ``path -> None`` to
        delete) on top of the branch head and move the branch to the new commit.
        ``merge_parents``: more parents after the head (a merge commit).

        ``expected_head`` is the parent the caller built its changes against
        (``None`` for a new, empty branch). When given and the branch has moved,
        nothing is written to the reference and :class:`RefMovedError` is raised;
        also when another writer holds the lock of one of its objects.
        """
        ref = _branch_ref(branch)
        current = self.head(branch)
        if expected_head is not ... and expected_head != current:
            raise RefMovedError(branch, expected_head, current)

        try:
            sha = self.make_commit(
                changes,
                parent=current,
                message=message,
                author=author,
                committer=committer,
                timestamp=timestamp,
                merge_parents=merge_parents,
            )
        except FileLocked:
            # Someone writes one of the same objects right now (dulwich
            # writes a loose object under a lock file): two gestures that
            # computed the same changes, as two *Update metrics* at once
            # (hotfix g2-metrics). As a reference that moved: the caller
            # reads the branch again and computes again, never a 500.
            raise RefMovedError(branch, current, self.head(branch))
        old = _b(current) if current else None
        if not swap_ref(self.repo.refs, ref, old, _b(sha)):
            raise RefMovedError(branch, current, self.head(branch))
        return sha

    def make_commit(
        self,
        changes: Mapping[str, bytes | None],
        *,
        parent: str | None,
        message: str,
        author: Signature,
        committer: Signature = SERVER_SIGNATURE,
        timestamp: int | None = None,
        merge_parents: Iterable[str] = (),
    ) -> str:
        """The commit of ``changes`` on ``parent`` (None: an empty tree),
        written in the repository, no branch moved: :meth:`commit` moves its
        branch to it; a recipe's ``hive-write`` asks the server to move the
        branch (through the open font's backend, audit G2-F2)."""
        current = parent
        store = self.repo.object_store
        blobs: dict[str, bytes | None] = {}
        for path, data in changes.items():
            path = _normalize_path(path)
            if data is None:
                blobs[path] = None
            else:
                blob = Blob.from_string(data)
                store.add_object(blob)
                blobs[path] = blob.id
        base_tree = self.repo[_b(current)].tree if current else None
        tree_id = self.build_tree(base_tree, blobs)

        now = int(time.time()) if timestamp is None else timestamp
        c = Commit()
        c.tree = tree_id
        c.parents = ([_b(current)] if current else []) + [
            _b(self.resolve(p)) for p in merge_parents
        ]
        c.author = author.encode()
        c.committer = committer.encode()
        c.author_time = c.commit_time = now
        c.author_timezone = c.commit_timezone = 0
        c.encoding = b"UTF-8"
        c.message = _b(message if message.endswith("\n") else message + "\n")
        store.add_object(c)
        return _s(c.id)

    def build_tree(
        self, base_tree: bytes | None, changes: Mapping[str, bytes | None]
    ) -> bytes:
        """The tree of ``base_tree`` (a tree id, None: empty) with ``changes``
        (``path -> blob id`` to write, None to delete), every file as a plain
        file (:data:`FILE_MODE`): the tree a commit holds.

        Only the folders the changes touch are written again (on a CJK font,
        ``glyphs/`` and the root); the others are kept by their id. The
        result is the very tree :meth:`full_tree` makes from the whole
        listing (the commits of Hive before 2026-12), byte for byte; where
        the base holds something that one would write differently (a link,
        an executable, a submodule, an empty folder) or a path changes from
        a file to a folder, :meth:`full_tree` makes it."""
        try:
            return _TreeBuilder(self).build(base_tree, changes)
        except _NotPlain:
            return self.full_tree(base_tree, changes)

    def full_tree(
        self, base_tree: bytes | None, changes: Mapping[str, bytes | None]
    ) -> bytes:
        """The tree of ``base_tree`` with ``changes``, built from the whole
        listing of its files (every folder written again)."""
        store = self.repo.object_store
        entries: dict[bytes, bytes] = {}
        if base_tree is not None:
            for entry in iter_tree_contents(store, base_tree):
                pause()
                entries[entry.path] = entry.sha
        for path, blob_id in changes.items():
            if blob_id is None:
                entries.pop(_b(path), None)
            else:
                entries[_b(path)] = blob_id
        return commit_tree(
            store, ((p, sha, FILE_MODE) for p, sha in sorted(entries.items()))
        )

    def import_directory(
        self,
        source: os.PathLike | str,
        *,
        branch: str = DEFAULT_BRANCH,
        message: str = "Import",
        author: Signature = SERVER_SIGNATURE,
    ) -> str:
        """Commit every file of a directory (a ``.fontra`` package) as the tree
        of a new commit on ``branch``. Files already in the branch and absent
        from the directory are removed."""
        current = self.head(branch)
        changes = self.import_changes(directory_files(source), current)
        return self.commit(changes, branch=branch, message=message, author=author)

    def import_changes(
        self, files: dict[str, bytes], head: str | None
    ) -> dict[str, bytes | None]:
        """The changes that make the tree of ``head`` the ``files`` of a
        directory (:func:`directory_files`): each of them, and every other
        file of ``head`` removed."""
        changes: dict[str, bytes | None] = {}
        if head:
            for path in self.list_tree(head):
                changes[path] = None
        changes.update(files)
        return changes

    def export(self, ref: str, destination: os.PathLike | str) -> None:
        """Write the full tree of ``ref`` to ``destination`` (a ``.fontra`` folder)."""
        destination = pathlib.Path(destination)
        destination.mkdir(parents=True, exist_ok=True)
        sha = self.resolve(ref)
        for path, blob_sha in self.list_tree(sha).items():
            target = destination / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.read_blob(blob_sha))

    # --- history -----------------------------------------------------------

    def log(
        self,
        ref: str = DEFAULT_BRANCH,
        *,
        path: str | tuple[str, ...] | None = None,
        glyph: str | None = None,
        limit: int | None = None,
        snapshots: list[SnapshotInfo] | None = None,
        glyph_snapshots: list[GlyphSnapshotInfo] | None = None,
        order: list[tuple[str, str]] | None = None,
        keep: Callable[[CommitInfo], bool] | None = None,
    ) -> list[CommitInfo]:
        """Commits reachable from ``ref``, newest first, optionally only those
        that changed ``path`` (a file, or a directory: its subtree; several
        paths as a tuple: any of them).

        ``keep``: a further test on each commit found (the font's history
        filtered on what changed); ``limit`` counts the commits kept.

        ``glyph`` is the glyph name stored at ``path``: commits written by
        Fontra Hive carry a ``Hive-Glyphs:`` trailer listing the glyphs they
        changed, which answers the question without reading any tree.

        When ``snapshots`` is a list, the walk follows first parents only,
        every returned commit gets the name of the snapshot it belongs to
        (``CommitInfo.snapshot``) and the snapshots met on the way are
        appended to the list, newest first. Snapshot commits themselves are
        not returned in path mode (they change nothing).

        ``glyph_snapshots``: the glyph snapshots of ``glyph`` (from
        :meth:`glyph_snapshots`); those met on the way are kept in the list
        (the others removed), newest first, and each commit gets the one it
        belongs to (``CommitInfo.glyph_snapshot``). ``order``, when a list,
        receives the walk as ``(kind, key)`` pairs, newest first: ``("commit",
        sha)``, ``("snapshot", name)``, ``("glyph-snapshot", name)``.
        """
        sha = self.resolve(ref)
        if path is None and snapshots is None and glyph_snapshots is None and keep is None:
            walker = self.repo.get_walker(include=[_b(sha)], max_entries=limit)
            return [self.commit_info(_s(entry.commit.id)) for entry in walker]
        if isinstance(path, tuple):
            paths = tuple(_normalize_path(p) for p in path)
        else:
            paths = (_normalize_path(path),) if path is not None else None
        return self._log_first_parent(
            sha,
            paths,
            glyph,
            limit,
            snapshots,
            glyph_snapshots,
            order,
            keep,
        )

    def _log_first_parent(
        self,
        sha: str,
        paths: tuple[str, ...] | None,
        glyph: str | None,
        limit: int | None,
        snapshots: list[SnapshotInfo] | None,
        glyph_snapshots: list[GlyphSnapshotInfo] | None = None,
        order: list[tuple[str, str]] | None = None,
        keep: Callable[[CommitInfo], bool] | None = None,
    ) -> list[CommitInfo]:
        """History along the first-parent line, of one path (or of everything
        when ``path`` is None), optionally annotated with snapshots.

        For each commit, the ``Hive-Glyphs`` trailer decides when it is
        present and ``glyph`` is given (tiny commit objects only). Otherwise
        the object at ``path`` (a blob, or a subtree) is compared with the one
        in the first parent: two tree lookups, no full tree diff, which keeps
        this usable on repositories with tens of thousands of glyph files.
        """
        store = self.repo.object_store
        path = paths[0] if paths is not None and len(paths) == 1 else None
        cache: dict[bytes, tuple] = {}

        def object_at(commit_id: bytes) -> tuple:
            """The objects at ``paths`` in a commit (None: absent)."""
            if commit_id not in cache:
                tree = store[store[commit_id].tree]
                objects = []
                for p in paths or ():
                    try:
                        _mode, obj = tree.lookup_path(store.__getitem__, _b(p))
                    except KeyError:
                        obj = None
                    objects.append(obj)
                cache[commit_id] = tuple(objects)
            return cache[commit_id]

        result: list[CommitInfo] = []
        current_snapshot: str | None = None
        current_glyph_snapshot: str | None = None
        by_target: dict[bytes, list[GlyphSnapshotInfo]] = {}
        for gs in glyph_snapshots or ():
            by_target.setdefault(_b(gs.sha), []).append(gs)
        met: list[GlyphSnapshotInfo] = []
        commit_id: bytes | None = _b(sha)
        while commit_id is not None and (limit is None or len(result) < limit):
            commit = store[commit_id]
            parent = commit.parents[0] if commit.parents else None
            # A glyph snapshot names the state at this commit: it comes
            # before it (newest first), and groups it.
            for gs in sorted(by_target.get(commit_id, ()), key=lambda g: -g.time):
                met.append(gs)
                current_glyph_snapshot = gs.name
                if order is not None:
                    order.append(("glyph-snapshot", gs.name))
            if snapshots is not None:
                snapshot_name = self._snapshot_name(commit)
                if snapshot_name is not None:
                    snapshots.append(self._snapshot_info(commit))
                    current_snapshot = snapshot_name
                    if order is not None:
                        order.append(("snapshot", snapshot_name))
                    # A snapshot changes no file: skipped in path mode only
                    # when its tree is its parent's (anything else is shown).
                    if paths is not None and (
                        parent is not None and store[parent].tree == commit.tree
                    ):
                        commit_id = parent
                        continue
            if paths is None:
                touched = True
            else:
                glyphs = (
                    _hive_glyphs_trailer(commit.message)
                    if glyph is not None and path is not None
                    else None
                )
                if glyphs is not None:
                    touched = glyph in glyphs
                else:
                    touched = object_at(commit_id) != (
                        object_at(parent) if parent else (None,) * len(paths)
                    )
            info = self.commit_info(_s(commit_id)) if touched else None
            if info is not None and keep is not None and not keep(info):
                info = None
            if info is not None:
                if snapshots is not None:
                    info = replace(info, snapshot=current_snapshot)
                if glyph_snapshots is not None:
                    info = replace(info, glyph_snapshot=current_glyph_snapshot)
                result.append(info)
                if order is not None:
                    order.append(("commit", info.sha))
            commit_id = parent
        if glyph_snapshots is not None:
            glyph_snapshots[:] = met
        return result

    # --- snapshots ---------------------------------------------------------

    def snapshots(self, ref: str = DEFAULT_BRANCH) -> list[SnapshotInfo]:
        """Snapshots on the first-parent line of ``ref``, newest first.

        Only commit objects are read (no trees): the same cost as the
        per-glyph history.
        """
        store = self.repo.object_store
        result = []
        commit_id: bytes | None = _b(self.resolve(ref))
        while commit_id is not None:
            commit = store[commit_id]
            if self._snapshot_name(commit) is not None:
                result.append(self._snapshot_info(commit))
            commit_id = commit.parents[0] if commit.parents else None
        return result

    def snapshot_tag_names(self) -> tuple[str, ...]:
        """The names of the ``snapshot/…`` tags, sorted: listed, not read
        (what a cache of the snapshots is keyed on, with the head)."""
        base = _b("refs/tags/" + SNAPSHOT_TAG_PREFIX.rstrip("/"))
        return tuple(sorted(_s(name) for name in self.repo.refs.keys(base=base)))

    def latest_snapshot(self, ref: str = DEFAULT_BRANCH) -> SnapshotInfo | None:
        """The newest snapshot on the first-parent line of ``ref``."""
        store = self.repo.object_store
        commit_id: bytes | None = _b(self.resolve(ref))
        while commit_id is not None:
            commit = store[commit_id]
            if self._snapshot_name(commit) is not None:
                return self._snapshot_info(commit)
            commit_id = commit.parents[0] if commit.parents else None
        return None

    def commits_between(self, base: str | None, head: str) -> list[CommitInfo]:
        """First-parent commits after ``base`` up to ``head`` included, newest
        first (all of them down to the root when ``base`` is None)."""
        store = self.repo.object_store
        stop = _b(self.resolve(base)) if base else None
        result = []
        commit_id: bytes | None = _b(self.resolve(head))
        while commit_id is not None and commit_id != stop:
            commit = store[commit_id]
            result.append(self.commit_info(_s(commit_id)))
            commit_id = commit.parents[0] if commit.parents else None
        if stop is not None and commit_id != stop:
            raise ValueError(f"{base} is not on the first-parent line of {head}")
        return result

    def create_snapshot(
        self,
        title: str,
        *,
        branch: str = DEFAULT_BRANCH,
        author: Signature,
        expected_head: str | None | object = ...,
        timestamp: int | None = None,
    ) -> SnapshotInfo:
        """Name the current state of ``branch``, grouping the commits made
        since the previous snapshot.

        Adds an empty commit (same tree as the head) whose message summarises
        the grouped commits (count, authors, glyphs) and carries the
        ``Hive-Snapshot:`` trailer, then an annotated tag
        ``snapshot/<name>`` on it. History is not rewritten.

        Raises ``ValueError`` for an empty or already used name, or when
        nothing was committed since the previous snapshot;
        :class:`RefMovedError` when the branch moved (compare-and-swap).
        """
        title = " ".join(one_line(title).split())
        name = snapshot_slug(title)
        if not name:
            raise ValueError("a snapshot needs a name")
        if self.repo.refs.read_ref(_tag_ref(SNAPSHOT_TAG_PREFIX + name)):
            raise ValueError(f"snapshot {name!r} already exists")
        head = self.head(branch)
        if head is None:
            raise KeyError(f"no branch {branch!r}")
        if expected_head is not ... and expected_head != head:
            raise RefMovedError(branch, expected_head, head)
        previous = self.latest_snapshot(head)
        grouped = self.commits_between(previous.sha if previous else None, head)
        if not grouped:
            raise ValueError(
                f"nothing changed since snapshot {previous.name!r}"
                if previous
                else "nothing to snapshot"
            )

        store = self.repo.object_store
        glyphs: set[str] = set()
        authors: list[str] = []
        unknown = 0
        for info in reversed(grouped):  # authors in order of first change
            if one_line(info.author) not in authors:
                authors.append(one_line(info.author))
            listed = _hive_glyphs_trailer(_b(info.message))
            if listed is None:
                unknown += 1
            else:
                glyphs |= listed
        count = len(grouped)
        since = f"snapshot {previous.title!r}" if previous else "the beginning"
        body = [
            f"{count} change{'s' if count != 1 else ''} since {since}, "
            f"by {', '.join(authors)}."
        ]
        if glyphs:
            shown = sorted(glyphs)
            more = f" (+{len(shown) - 40})" if len(shown) > 40 else ""
            body.append(f"Glyphs: {one_line(' '.join(shown[:40]))}{more}")
        if unknown:
            body.append(f"{unknown} commit(s) without a glyph list (import, external).")
        message = (
            f"Snapshot: {title}\n\n"
            + "\n".join(body)
            + "\n\n"
            + f"Hive-Snapshot: {name}\n"
            + f"Hive-Snapshot-Base: {previous.sha if previous else 'none'}\n"
            + f"Hive-Snapshot-Changes: {count}\n"
            + f"Hive-Snapshot-Glyphs: {one_line(' '.join(sorted(glyphs)))}\n"
            # An empty glyph list: the snapshot changes no glyph, and the
            # per-glyph history skips it without reading any tree.
            + "Hive-Glyphs:\n"
        )

        now = int(time.time()) if timestamp is None else timestamp
        c = Commit()
        c.tree = store[_b(head)].tree
        c.parents = [_b(head)]
        c.author = author.encode()
        c.committer = SERVER_SIGNATURE.encode()
        c.author_time = c.commit_time = now
        c.author_timezone = c.commit_timezone = 0
        c.encoding = b"UTF-8"
        c.message = _b(message)
        store.add_object(c)
        if not self.repo.refs.set_if_equals(_branch_ref(branch), _b(head), c.id):
            raise RefMovedError(branch, head, self.head(branch))
        self.create_tag(
            SNAPSHOT_TAG_PREFIX + name, _s(c.id), message=title, tagger=author
        )
        return self._snapshot_info(c)

    # --- glyph snapshots ---------------------------------------------------

    def glyph_snapshots(self, glyph: str | None = None) -> list[GlyphSnapshotInfo]:
        """All glyph snapshots (of ``glyph`` only, if given), newest first.
        Reads the ``glyph-snapshot/*`` tags only (small objects)."""
        prefix = _b("refs/tags/" + GLYPH_SNAPSHOT_TAG_PREFIX)
        result = []
        for ref in self.repo.refs.keys():
            if not ref.startswith(prefix):
                continue
            tag = self.repo[self.repo.refs[ref]]
            if not isinstance(tag, Tag):
                continue
            glyphs = tuple(
                (
                    _trailer(tag.message, HIVE_GLYPH_SNAPSHOT_GLYPHS_TRAILER) or ""
                ).split()
            )
            if glyph is not None and glyph not in glyphs:
                continue
            tagger = _s(tag.tagger)
            result.append(
                GlyphSnapshotInfo(
                    name=_s(ref[len(prefix) :]),
                    title=_s(tag.message).split("\n", 1)[0],
                    sha=_s(tag.object[1]),
                    author=tagger.split(" <", 1)[0],
                    time=tag.tag_time,
                    glyphs=glyphs,
                )
            )
        result.sort(key=lambda g: (-g.time, g.name))
        return result

    def create_glyph_snapshot(
        self,
        title: str,
        glyphs: Iterable[str],
        *,
        ref: str = DEFAULT_BRANCH,
        author: Signature,
        timestamp: int | None = None,
    ) -> GlyphSnapshotInfo:
        """Name the current version of ``glyphs``: an annotated tag
        ``glyph-snapshot/<name>`` on ``ref`` (the branch head), no commit.
        The name is made unique (``-2``, ``-3``…): the same title can name
        versions of different glyphs. Whether the glyphs changed since their
        previous glyph snapshot is for the caller to check (it knows their
        paths)."""
        title = " ".join(one_line(title).split())
        glyphs = sorted(set(glyphs))
        base = snapshot_slug(title)
        if not base:
            raise ValueError("a snapshot needs a name")
        if not glyphs or any(
            not g or g != one_line(g) or any(c.isspace() for c in g) for g in glyphs
        ):
            raise ValueError("unexpected glyph names")
        sha = self.resolve(ref)
        name, n = base, 1
        while self.repo.refs.read_ref(_tag_ref(GLYPH_SNAPSHOT_TAG_PREFIX + name)):
            n += 1
            name = f"{base}-{n}"
        tag = Tag()
        tag.name = _b(GLYPH_SNAPSHOT_TAG_PREFIX + name)
        tag.object = (Commit, _b(sha))
        tag.tagger = author.encode()
        tag.tag_time = int(time.time()) if timestamp is None else timestamp
        tag.tag_timezone = 0
        tag.message = _b(f"{title}\n\nHive-Glyph-Snapshot-Glyphs: {' '.join(glyphs)}\n")
        self.repo.object_store.add_object(tag)
        if not self.repo.refs.add_if_new(
            _tag_ref(GLYPH_SNAPSHOT_TAG_PREFIX + name), tag.id
        ):
            raise ValueError(f"glyph snapshot {name!r} already exists")
        return GlyphSnapshotInfo(
            name=name,
            title=title,
            sha=sha,
            author=author.name,
            time=tag.tag_time,
            glyphs=tuple(glyphs),
        )

    def snapshot_at(self, sha: str) -> SnapshotInfo | None:
        """The snapshot a commit is (None: an ordinary commit)."""
        commit = self.repo[_b(sha)]
        if not isinstance(commit, Commit):
            return None
        if self._snapshot_name(commit) is None:
            return None
        return self._snapshot_info(commit)

    def snapshot_commit(self, name: str) -> str | None:
        """The commit of the snapshot ``name`` (its ``snapshot/<name>`` tag
        only: never a branch, nor another kind of tag), or None."""
        try:
            ref = _tag_ref(SNAPSHOT_TAG_PREFIX + name)
        except KeyError:
            return None
        sha = self.repo.refs.read_ref(ref)
        if not sha:
            return None
        obj = self.repo[sha]
        if isinstance(obj, Tag):
            obj = self.repo[obj.object[1]]
        return _s(obj.id) if isinstance(obj, Commit) else None

    def _snapshot_name(self, commit: Commit) -> str | None:
        """The name of the snapshot ``commit`` is, or None.

        A snapshot is known by its tag ``snapshot/<name>`` pointing at the
        commit, which only Hive writes. The ``Hive-Snapshot`` trailer says
        which tag to look for, nothing more: a commit whose message was
        forged (a name with a blank line, written before the trailers were
        made safe) has no such tag, and stays an ordinary commit."""
        name = _trailer(commit.message, HIVE_SNAPSHOT_TRAILER)
        if not name:
            return None
        return name if self.snapshot_commit(name) == _s(commit.id) else None

    def _snapshot_info(self, commit: Commit) -> SnapshotInfo:
        info = self.commit_info(_s(commit.id))
        title = info.message.splitlines()[0]
        if title.startswith("Snapshot: "):
            title = title[len("Snapshot: ") :]
        base = _trailer(commit.message, HIVE_SNAPSHOT_BASE_TRAILER)
        glyphs = _trailer(commit.message, HIVE_SNAPSHOT_GLYPHS_TRAILER) or ""
        changes = _trailer(commit.message, HIVE_SNAPSHOT_CHANGES_TRAILER) or "0"
        return SnapshotInfo(
            name=_trailer(commit.message, HIVE_SNAPSHOT_TRAILER) or "",
            title=title,
            sha=info.sha,
            author=info.author,
            time=info.time,
            base=None if base in (None, "none") else base,
            changes=int(changes) if changes.isdigit() else 0,
            glyphs=tuple(glyphs.split()),
        )

    def diff(self, old_ref: str | None, new_ref: str) -> list[TreeChange]:
        """Paths that differ between two commits (``old_ref`` may be ``None``
        for an empty tree)."""
        store = self.repo.object_store
        old_tree = _b(self.tree_sha(self.resolve(old_ref))) if old_ref else None
        new_tree = _b(self.tree_sha(self.resolve(new_ref)))
        result = []
        for change in diff_tree.tree_changes(store, old_tree, new_tree):
            if change.type == diff_tree.CHANGE_ADD:
                result.append(TreeChange("add", _s(change.new.path)))
            elif change.type == diff_tree.CHANGE_DELETE:
                result.append(TreeChange("delete", _s(change.old.path)))
            else:
                result.append(TreeChange("modify", _s(change.new.path)))
        return result

    def merge_base(self, a: str, b: str) -> str | None:
        """The best common ancestor of two commits (None: unrelated)."""
        from dulwich.graph import find_merge_base

        bases = find_merge_base(self.repo, [_b(self.resolve(a)), _b(self.resolve(b))])
        return _s(bases[0]) if bases else None

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        a = _b(self.resolve(ancestor))
        for entry in self.repo.get_walker(include=[_b(self.resolve(descendant))]):
            if entry.commit.id == a:
                return True
        return False

    def fast_forward(
        self, branch: str, to_ref: str, *, expected_head: str | None | object = ...
    ) -> str:
        """Move ``branch`` to ``to_ref`` if it is a descendant of the branch
        head. ``expected_head``: the head the caller saw (when given and the
        branch has moved, :class:`RefMovedError`, nothing moved)."""
        current = self.head(branch)
        if expected_head is not ... and expected_head != current:
            raise RefMovedError(branch, expected_head, current)
        target = self.resolve(to_ref)
        if current is not None and not self.is_ancestor(current, target):
            raise ValueError(f"{to_ref!r} is not a fast-forward of {branch!r}")
        if not self.repo.refs.set_if_equals(
            _branch_ref(branch), _b(current) if current else None, _b(target)
        ):
            raise RefMovedError(branch, current, self.head(branch))
        return target


def directory_files(source: os.PathLike | str) -> dict[str, bytes]:
    """Every file of a directory (a ``.fontra`` package), ``{path: bytes}``,
    what git ignores left out (:meth:`GitRepoStore.import_directory`)."""
    source = pathlib.Path(source)
    return {
        file.relative_to(source).as_posix(): file.read_bytes()
        for file in sorted(source.rglob("*"))
        if file.is_file() and not _is_ignored(file.relative_to(source))
    }


HIVE_GLYPHS_TRAILER = b"Hive-Glyphs:"
HIVE_SNAPSHOT_TRAILER = b"Hive-Snapshot:"
HIVE_SNAPSHOT_BASE_TRAILER = b"Hive-Snapshot-Base:"
HIVE_SNAPSHOT_GLYPHS_TRAILER = b"Hive-Snapshot-Glyphs:"
HIVE_SNAPSHOT_CHANGES_TRAILER = b"Hive-Snapshot-Changes:"
HIVE_GLYPH_SNAPSHOT_GLYPHS_TRAILER = b"Hive-Glyph-Snapshot-Glyphs:"


# Every control character (C0, DEL, C1: "\r", "\n", "\x0b", "\x0c",
# "\x1c"–"\x1e", "\x85"…) and the Unicode line and paragraph separators.
_NOT_IN_A_LINE = {
    c: " "
    for c in [*range(0x00, 0x20), *range(0x7F, 0xA0), 0x2028, 0x2029]
}


def one_line(text: object) -> str:
    """``text`` as it may enter a commit message: every control character
    and line separator replaced by a space, so that a name taken from the
    font or from a person (a glyph, a source, an axis, a snapshot title…)
    can never start a line of its own, and so never forge a trailer."""
    return str(text).translate(_NOT_IN_A_LINE)


def person_name(text: object) -> str:
    """A person's name (or address) as it may enter a commit's author,
    committer or ``Co-authored-by``: on one line (:func:`one_line`), and with
    ``<`` and ``>`` replaced by ``‹`` and ``›``. Git and GitHub read the first
    ``<…>`` of the line as the address: a display name "X <someone@studio>"
    would otherwise give a pushed commit to someone else's address."""
    return one_line(text).replace("<", "\u2039").replace(">", "\u203a")


def glyphs_trailer(names: Iterable[str]) -> str | None:
    """The ``Hive-Glyphs:`` trailer line listing ``names``, or None when one
    of them cannot be listed faithfully (a name with a space, or that a line
    break made one): the commit then has no glyph list, and the per-glyph
    history compares its trees instead, which is always right."""
    names = [one_line(n) for n in names]
    if any(not n or any(c.isspace() for c in n) for n in names):
        return None
    return ("Hive-Glyphs: " + " ".join(names)).rstrip()


def trailer_lines(message: bytes | str) -> list[bytes]:
    """The lines of the trailer block of a commit message: its last
    paragraph, when it is not the title. Only there are ``Hive-…:`` lines
    read, so a line in the body (an old commit whose body carries a forged
    line) is never taken for a trailer. Lines end at "\\n" only, as in git."""
    if isinstance(message, str):
        message = _b(message)
    lines = [line.rstrip(b"\r") for line in message.split(b"\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    block: list[bytes] = []
    while lines and lines[-1].strip():
        block.append(lines.pop())
    if not any(line.strip() for line in lines):
        return []  # one paragraph: the title, never trailers
    block.reverse()
    return block


def _trailer(message: bytes | str, key: bytes) -> str | None:
    """The value of the last ``key`` line of the trailer block of a commit
    message (:func:`trailer_lines`), stripped, or None when there is none."""
    value = None
    for line in trailer_lines(message):
        if line.startswith(key):
            value = _s(line[len(key) :]).strip()
    return value


def _hive_glyphs_trailer(message: bytes) -> set[str] | None:
    """The glyph names listed in a commit's ``Hive-Glyphs:`` trailer, or None
    when the commit has no such trailer (an import, an external commit)."""
    value = _trailer(message, HIVE_GLYPHS_TRAILER)
    return None if value is None else set(value.split())


def hive_glyphs(message: str) -> set[str] | None:
    """The glyphs a commit message lists in its ``Hive-Glyphs:`` trailer, or
    None when it has none."""
    return _hive_glyphs_trailer(_b(message))


def _normalize_path(path: str) -> str:
    path = path.replace(os.sep, "/").lstrip("/")
    if not path or ".." in path.split("/"):
        raise ValueError(f"invalid path {path!r}")
    return path


def _is_ignored(relative: pathlib.Path) -> bool:
    return (
        any(part.startswith(".") for part in relative.parts)
        or relative.name == ".DS_Store"
    )


def iter_glyph_paths(paths: Iterable[str]) -> Iterator[str]:
    for path in paths:
        if path.startswith("glyphs/") and path.endswith(".json"):
            yield path


# --- writing a tree folder by folder (GitRepoStore.build_tree) ----------------

DIR_MODE_TEXT = b"40000"
FILE_MODE_TEXT = b"100644"

# The trees build_tree read or wrote, raw, with where each name's id is in
# them: a CJK font's glyphs/ (63,000 files, 2.7 MB raw) is then never parsed
# again to change one glyph. Kept per (repository, tree id), bounded in
# bytes: about two trees of glyphs/ for 63,000 glyphs per branch edited.
RAW_TREE_BYTES = 64 * 1024 * 1024
RAW_TREE_ENTRIES = 256
RAW_TREES = SizedCache(RAW_TREE_BYTES, RAW_TREE_ENTRIES)


class _NotPlain(Exception):
    """The tree holds what build_tree would not write as it is: the whole
    listing decides (GitRepoStore.full_tree)."""


class _RawTree:
    """A tree as git stores it (``raw``), with ``where``: name -> (offset of
    the entry's id in ``raw``, is a folder). ``plain``: every file of it, and
    of its folders, has :data:`FILE_MODE`, every folder ``40000`` and holds
    something: the tree full_tree would make of its files."""

    __slots__ = ("raw", "where", "plain")

    def __init__(self, raw: bytes, where: dict[bytes, tuple[int, bool]], plain):
        self.raw = raw
        self.where = where
        self.plain = plain

    @classmethod
    def parse(cls, raw: bytes) -> "_RawTree":
        where: dict[bytes, tuple[int, bool]] = {}
        files_plain = True
        position, end = 0, len(raw)
        while position < end:
            space = raw.index(b" ", position)
            nul = raw.index(b"\0", space)
            mode = raw[position:space]
            is_dir = mode == DIR_MODE_TEXT
            if not is_dir and mode != FILE_MODE_TEXT:
                files_plain = False
            where[raw[space + 1 : nul]] = (nul + 1, is_dir)
            position = nul + 21
        # Folders are checked when needed (_TreeBuilder._plain).
        return cls(raw, where, None if files_plain else False)

    def id_of(self, name: bytes) -> bytes | None:
        found = self.where.get(name)
        if found is None:
            return None
        offset = found[0]
        return self.raw[offset : offset + 20].hex().encode("ascii")

    def __len__(self) -> int:
        return len(self.raw)


def _tree_sort_key(item: tuple[bytes, bool]) -> bytes:
    name, is_dir = item
    return name + b"/" if is_dir else name


class _RawObject:
    """An object already serialized, as DiskObjectStore.add_object takes it
    (``id``, ``get_id``, ``as_legacy_object``): a tree of 63,000 entries is
    written without dulwich parsing it back."""

    def __init__(self, type_name: bytes, raw: bytes):
        import hashlib

        self._header = type_name + b" " + str(len(raw)).encode("ascii") + b"\0"
        self._raw = raw
        self.id = hashlib.sha1(self._header + raw).hexdigest().encode("ascii")

    def get_id(self, object_format=None) -> bytes:
        return self.id

    def as_legacy_object(self, compression_level: int = -1) -> bytes:
        compressor = zlib.compressobj(compression_level)
        return (
            compressor.compress(self._header)
            + compressor.compress(self._raw)
            + compressor.flush()
        )


class _TreeBuilder:
    def __init__(self, store: "GitRepoStore"):
        self.store = store
        self.objects = store.repo.object_store
        self.key = os.fspath(store.repo.path)
        self.reader = store._raw_reader()

    # --- reading -------------------------------------------------------------

    def tree(self, tree_id: bytes) -> _RawTree:
        key = (self.key, tree_id)
        found = RAW_TREES.get(key)
        if found is None:
            found = _RawTree.parse(self.reader(tree_id))
            RAW_TREES.set(key, found, size=256 + len(found.raw) + 120 * len(found.where))
        return found

    def _plain(self, tree_id: bytes) -> bool:
        """Whether a folder kept as it is would be written the same by
        full_tree (checked once per tree id)."""
        tree = self.tree(tree_id)
        if tree.plain is None:
            plain = bool(tree.where)
            for name, (offset, is_dir) in tree.where.items():
                if is_dir and not self._plain(
                    tree.raw[offset : offset + 20].hex().encode("ascii")
                ):
                    plain = False
                    break
            tree.plain = plain
        return tree.plain

    # --- writing -------------------------------------------------------------

    def build(self, base: bytes | None, changes: Mapping[str, bytes | None]) -> bytes:
        nested: dict = {}
        for path, blob_id in changes.items():
            parts = _b(path).split(b"/")
            if not all(parts):
                raise _NotPlain(path)
            node = nested
            for part in parts[:-1]:
                node = node.setdefault(part, {})
                if not isinstance(node, dict):
                    raise _NotPlain(path)  # a file and a folder of one name
            if isinstance(node.get(parts[-1]), dict):
                raise _NotPlain(path)
            node[parts[-1]] = blob_id
        tree_id = self._write(base, nested)
        if tree_id is None:  # nothing left: the empty tree, as full_tree
            tree_id = self._add(b"")
        return tree_id

    def _write(self, base: bytes | None, changes: dict) -> bytes | None:
        """The id of the folder ``base`` with ``changes`` (name -> blob id,
        None, or a dict for a subfolder), None when it ends up empty."""
        tree = self.tree(base) if base is not None else None
        if tree is not None and tree.plain is False:
            raise _NotPlain(base)
        files_only = all(not isinstance(v, dict) for v in changes.values())
        if (
            tree is not None
            and files_only
            and self._only_replaces(tree, changes)
            and self._plain(base)
        ):
            # The usual edit: the same names, new ids. The entries stay
            # where they are; only their 20 bytes change.
            raw = bytearray(tree.raw)
            for name, blob_id in changes.items():
                offset = tree.where[name][0]
                raw[offset : offset + 20] = bytes.fromhex(blob_id.decode("ascii"))
            raw = bytes(raw)
            tree_id = self._add(raw)
            # Same names at the same places: the index is shared, not copied.
            self._keep(tree_id, _RawTree(raw, tree.where, True), shared=True)
            return tree_id

        entries: dict[bytes, tuple[bool, bytes]] = {}  # name -> (is_dir, id hex)
        if tree is not None:
            for name, (offset, is_dir) in tree.where.items():
                entries[name] = (is_dir, tree.raw[offset : offset + 20].hex().encode())
        for name, change in changes.items():
            old = entries.get(name)
            if isinstance(change, dict):
                if old is not None and not old[0]:
                    raise _NotPlain(name)  # a file becomes a folder
                sub = self._write(old[1] if old else None, change)
                if sub is None:
                    entries.pop(name, None)
                else:
                    entries[name] = (True, sub)
            else:
                if old is not None and old[0]:
                    raise _NotPlain(name)  # a folder becomes a file
                if change is None:
                    entries.pop(name, None)
                else:
                    entries[name] = (False, change)
        if not entries:
            return None
        for name, (is_dir, sub) in entries.items():
            if is_dir and name not in changes and not self._plain(sub):
                raise _NotPlain(name)
        parts = []
        where: dict[bytes, tuple[int, bool]] = {}
        position = 0
        for name, is_dir in sorted(
            ((name, value[0]) for name, value in entries.items()), key=_tree_sort_key
        ):
            head = (DIR_MODE_TEXT if is_dir else FILE_MODE_TEXT) + b" " + name + b"\0"
            parts.append(head)
            parts.append(bytes.fromhex(entries[name][1].decode("ascii")))
            where[name] = (position + len(head), is_dir)
            position += len(head) + 20
        raw = b"".join(parts)
        tree_id = self._add(raw)
        self._keep(tree_id, _RawTree(raw, where, True))
        return tree_id

    @staticmethod
    def _only_replaces(tree: _RawTree, changes: dict) -> bool:
        for name, blob_id in changes.items():
            found = tree.where.get(name)
            if blob_id is None or found is None or found[1]:
                return False
        return True

    def _add(self, raw: bytes) -> bytes:
        if hasattr(self.objects, "path"):  # on disk: written as it is
            obj = _RawObject(b"tree", raw)
            self.objects.add_object(obj)
            return obj.id
        from dulwich.objects import Tree

        tree = Tree.from_raw_string(Tree.type_num, raw)
        self.objects.add_object(tree)
        return tree.id

    def _keep(self, tree_id: bytes, tree: _RawTree, shared: bool = False) -> None:
        index = 0 if shared else 120 * len(tree.where)
        RAW_TREES.set((self.key, tree_id), tree, size=256 + len(tree.raw) + index)
