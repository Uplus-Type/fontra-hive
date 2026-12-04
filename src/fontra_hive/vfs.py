"""A tiny virtual file system over a git commit.

:class:`GitTree` holds the file listing of one commit (``path -> blob sha``)
plus a set of pending changes. :class:`GitPath` is the ``pathlib.Path``-like
object handed to Fontra's ``FontraBackend``: it reads blobs lazily from the
repository and records writes as pending changes, so the ``.fontra``
serialisation code of Fontra is reused untouched and the files it writes are
byte-for-byte what a ``FontraBackend`` on disk would write.

Only the operations ``FontraBackend`` performs are implemented.
"""

from __future__ import annotations

import fnmatch
import io
import posixpath
from typing import Iterator

from .gitstore import GitRepoStore
from .sizedcache import SizedCache


# What one open branch keeps of the files it read (by blob id: a file
# changed is a new id, nothing to forget). Bounded: reading every glyph of a
# CJK font (its components) would otherwise keep the whole font in memory.
BLOB_CACHE_BYTES = 32 * 1024 * 1024
BLOB_CACHE_ENTRIES = 20_000


class GitTree:
    """The files of one commit (``entries``: path -> blob id) under the
    edits not committed yet: ``pending`` (written since the last commit
    started) over ``inflight`` (being committed, in a thread) over
    ``entries``."""

    def __init__(self, store: GitRepoStore, commit_sha: str | None, *, label: str = ""):
        self.store = store
        self.commit_sha = commit_sha
        self.label = label  # used to build informative fspath strings
        self.entries: dict[str, str] = store.list_tree(commit_sha) if commit_sha else {}
        self.pending: dict[str, bytes | None] = {}
        self.inflight: dict[str, bytes | None] = {}
        self._cache = SizedCache(BLOB_CACHE_BYTES, BLOB_CACHE_ENTRIES)
        self._folders: _Folders | None = None  # built when first asked
        self.read_only = False

    # --- state ------------------------------------------------------------

    def reset(self, commit_sha: str | None, entries: dict[str, str] | None = None) -> None:
        """Forget pending changes and reload the listing from ``commit_sha``
        (``entries``: its listing, when the caller read it already)."""
        self.commit_sha = commit_sha
        if entries is None:
            entries = self.store.list_tree(commit_sha) if commit_sha else {}
        self.entries = entries
        self.pending = {}
        self.inflight = {}
        self._folders = None

    def take_pending(self, paths=None) -> dict[str, bytes | None]:
        """The pending changes (of ``paths`` only, when given), now in
        flight: still read as they are until :meth:`apply_committed` (or
        :meth:`restore_inflight`)."""
        if paths is None:
            changes, self.pending = self.pending, {}
        else:
            changes = {p: self.pending.pop(p) for p in paths if p in self.pending}
        self.inflight.update(changes)
        return changes

    def restore_inflight(self) -> None:
        """The commit of the changes in flight failed: they are pending
        again, under what was written since."""
        self.pending = {**self.inflight, **self.pending}
        self.inflight = {}

    def apply_committed(
        self,
        commit_sha: str,
        changes: dict[str, bytes | None],
        entries: dict[str, str] | None = None,
    ) -> None:
        """Update the listing after ``changes`` were committed as
        ``commit_sha``: in place, without reading the tree again, unless
        the commit went on another head than ours (``entries``: the
        listing of ``commit_sha``, read by the caller)."""
        from dulwich.objects import Blob

        self.commit_sha = commit_sha
        for path in changes:
            if self.inflight.get(path, _ABSENT) is changes[path]:
                del self.inflight[path]
        if entries is not None:
            self.entries = entries
            self._folders = None
            return
        for path, data in changes.items():
            if data is None:
                if self.entries.pop(path, None) is not None and self._folders:
                    self._folders.remove(path)
            else:
                new = path not in self.entries
                self.entries[path] = Blob.from_string(data).id.decode("ascii")
                if new and self._folders:
                    self._folders.add(path)

    def snapshot(self) -> dict[str, str | bytes | None]:
        """Every file as it reads now: path -> blob id (committed), bytes
        (not committed yet) or None (deleted, not committed yet). For a
        thread that reads the files while the tree changes."""
        files: dict[str, str | bytes | None] = dict(self.entries)
        files.update(self.inflight)
        files.update(self.pending)
        return files

    # --- file operations ----------------------------------------------------

    def _overlay(self, path: str):
        """The uncommitted state of ``path``: bytes, None (deleted) or
        _ABSENT (as committed)."""
        data = self.pending.get(path, _ABSENT)
        if data is _ABSENT:
            data = self.inflight.get(path, _ABSENT)
        return data

    def exists(self, path: str) -> bool:
        data = self._overlay(path)
        if data is not _ABSENT:
            return data is not None
        return path in self.entries

    def _index(self) -> "_Folders":
        if self._folders is None:
            self._folders = _Folders(self.entries)
        return self._folders

    def is_dir(self, path: str) -> bool:
        if not path:
            return True
        prefix = path + "/"
        removed = 0
        for p, data in {**self.inflight, **self.pending}.items():
            if p.startswith(prefix):
                if data is not None:
                    return True
                if p in self.entries:
                    removed += 1
        return self._index().count(path) > removed

    def read(self, path: str) -> bytes:
        data = self._overlay(path)
        if data is not _ABSENT:
            if data is None:
                raise FileNotFoundError(path)
            return data
        try:
            sha = self.entries[path]
        except KeyError:
            raise FileNotFoundError(path) from None
        data = self._cache.get(sha)
        if data is None:
            data = self.store.read_blob(sha)
            self._cache.set(sha, data, size=64 + len(data))
        return data

    def write(self, path: str, data: bytes) -> None:
        self._check_writable(path)
        self.pending[path] = data

    def _check_writable(self, path: str) -> None:
        if self.read_only:
            raise PermissionError(f"{self.label} is read-only ({path})")

    def delete(self, path: str) -> None:
        self._check_writable(path)
        if not self.exists(path):
            raise FileNotFoundError(path)
        self.pending[path] = None

    def listdir(self, path: str) -> list[str]:
        prefix = path + "/" if path else ""
        names = set(self._index().children(path))
        changed = {**self.inflight, **self.pending}
        for p in changed:
            if not p.startswith(prefix):
                continue
            name = p[len(prefix) :].split("/", 1)[0]
            if "/" in p[len(prefix) :]:
                # A folder: listed while anything is left in it.
                if self.is_dir(prefix + name):
                    names.add(name)
                else:
                    names.discard(name)
            elif changed[p] is None:
                names.discard(name)
            else:
                names.add(name)
        return sorted(names)

    def has_pending(self) -> bool:
        return bool(self.pending)


_ABSENT = object()


class _Folders:
    """The folders of a listing: what each holds (its names) and how many
    files are under it, kept up to date as files come and go; asking
    whether a folder exists, or what it holds, no longer goes through every
    file of the font."""

    def __init__(self, entries):
        self._children: dict[str, set[str]] = {"": set()}
        self._counts: dict[str, int] = {"": 0}
        for path in entries:
            self.add(path)

    def add(self, path: str) -> None:
        parent, name = "", path
        self._counts[""] += 1
        for part in path.split("/")[:-1]:
            folder = f"{parent}/{part}" if parent else part
            self._children.setdefault(parent, set()).add(part)
            self._counts[folder] = self._counts.get(folder, 0) + 1
            parent = folder
        name = path.rsplit("/", 1)[-1]
        self._children.setdefault(parent, set()).add(name)

    def remove(self, path: str) -> None:
        parts = path.split("/")
        folders = ["/".join(parts[:i]) for i in range(len(parts))]  # "" first
        self._children.get(folders[-1], set()).discard(parts[-1])
        for i in range(len(folders) - 1, -1, -1):
            folder = folders[i]
            self._counts[folder] = self._counts.get(folder, 1) - 1
            if folder and self._counts[folder] <= 0:
                del self._counts[folder]
                self._children.pop(folder, None)
                self._children.get(folders[i - 1], set()).discard(parts[i - 1])

    def count(self, folder: str) -> int:
        return self._counts.get(folder, 0)

    def children(self, folder: str) -> set[str]:
        return self._children.get(folder, set())


class GitPath:
    """``pathlib.Path``-like view on a :class:`GitTree`."""

    __slots__ = ("tree", "_path")

    def __init__(self, tree: GitTree, path: str = ""):
        self.tree = tree
        self._path = path.strip("/")

    # --- pathlib surface ----------------------------------------------------

    def __truediv__(self, other: str) -> "GitPath":
        return GitPath(
            self.tree,
            posixpath.join(self._path, str(other)) if self._path else str(other),
        )

    def __fspath__(self) -> str:
        return (
            f"/{self.tree.label}/{self._path}" if self._path else f"/{self.tree.label}"
        )

    def __str__(self) -> str:
        return self.__fspath__()

    def __repr__(self) -> str:
        return f"GitPath({self.__fspath__()!r})"

    def __eq__(self, other) -> bool:
        return (
            isinstance(other, GitPath)
            and other.tree is self.tree
            and other._path == self._path
        )

    def __hash__(self) -> int:
        return hash((id(self.tree), self._path))

    @property
    def name(self) -> str:
        return posixpath.basename(self._path)

    @property
    def stem(self) -> str:
        return posixpath.splitext(self.name)[0]

    @property
    def suffix(self) -> str:
        return posixpath.splitext(self.name)[1]

    @property
    def parent(self) -> "GitPath":
        return GitPath(self.tree, posixpath.dirname(self._path))

    @property
    def relative(self) -> str:
        return self._path

    def resolve(self) -> "GitPath":
        return self

    def exists(self) -> bool:
        return self.tree.exists(self._path) or self.tree.is_dir(self._path)

    def is_file(self) -> bool:
        return self.tree.exists(self._path)

    def is_dir(self) -> bool:
        return self.tree.is_dir(self._path)

    def mkdir(self, parents: bool = False, exist_ok: bool = False) -> None:
        pass  # git has no empty directories; nothing to do

    def iterdir(self) -> Iterator["GitPath"]:
        for name in self.tree.listdir(self._path):
            yield self / name

    def glob(self, pattern: str) -> Iterator["GitPath"]:
        for child in self.iterdir():
            if fnmatch.fnmatchcase(child.name, pattern):
                yield child

    def read_bytes(self) -> bytes:
        return self.tree.read(self._path)

    def read_text(self, encoding: str = "utf-8") -> str:
        return self.read_bytes().decode(encoding)

    def write_bytes(self, data: bytes) -> None:
        self.tree.write(self._path, bytes(data))

    def write_text(self, text: str, encoding: str = "utf-8") -> None:
        # FontraBackend passes encoding="utf=8" (sic) in one place; treat any
        # utf-8 spelling the same way pathlib would fail on it: be lenient.
        if encoding.lower().replace("=", "-") in ("utf-8", "utf8"):
            encoding = "utf-8"
        self.tree.write(self._path, text.encode(encoding))

    def unlink(self) -> None:
        self.tree.delete(self._path)

    def open(
        self, mode: str = "r", encoding: str | None = None, newline: str | None = None
    ):
        if "r" in mode:
            data = self.read_bytes()
            if "b" in mode:
                return io.BytesIO(data)
            return io.StringIO(data.decode(encoding or "utf-8"), newline=newline)
        if "w" in mode:
            if "b" in mode:
                return _WriteBack(self, binary=True)
            return _WriteBack(
                self, binary=False, encoding=encoding or "utf-8", newline=newline
            )
        raise ValueError(f"unsupported mode {mode!r}")


class _WriteBack:
    """File object that stores its content in the tree when closed."""

    def __init__(
        self, path: GitPath, *, binary: bool, encoding: str = "utf-8", newline=None
    ):
        self.path = path
        self.binary = binary
        self.encoding = encoding
        self.buffer = io.BytesIO() if binary else io.StringIO(newline=newline)

    def write(self, data):
        return self.buffer.write(data)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        value = self.buffer.getvalue()
        if not self.binary:
            value = value.encode(self.encoding)
        self.path.write_bytes(value)
