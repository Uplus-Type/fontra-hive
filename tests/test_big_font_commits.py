"""Commits on a big font (session « grosses fontes », December 2026).

- ``GitRepoStore.build_tree`` writes only the folders a commit touches, and
  gives the very tree the whole listing gave before (``full_tree``);
- ``GitFontraBackend`` commits in a thread: the event loop goes on meanwhile,
  an edit made during a commit goes into the next one, two authors keep two
  commits, one person commits at most every ``commit_max_interval`` seconds,
  and a forced flush (snapshot, merge, closing) commits at once;
- the glyphs' components are read in a subprocess at the opening.
"""

from __future__ import annotations

import asyncio
import copy
import json
import stat
import threading
import time

import pytest
from dulwich.object_store import iter_tree_contents
from dulwich.objects import Blob, Tree

from conftest import run
from fontra_hive import backend_git
from fontra_hive.backend_git import GitFontraBackend, current_author
from fontra_hive.gitstore import GitRepoStore, Signature

ME = Signature("Jérémie", "j@example.com")
ANA = Signature("Ana", "ana@example.com")
BOB = Signature("Bob", "bob@example.com")


# --- the tree, folder by folder ---------------------------------------------


def big_font(n=3000) -> dict[str, bytes]:
    files = {
        f"glyphs/uni{0x4E00 + i:04X}^1.json": json.dumps({"name": f"g{i}"}).encode()
        for i in range(n)
    }
    files["font-data.json"] = b'{"unitsPerEm": 1000}\n'
    files["glyph-info.csv"] = b"glyph name;code points\r\n"
    files["kerning.csv"] = b""
    files["background-images/one.png"] = b"\x89PNG one"
    return files


@pytest.fixture
def cjk_store(tmp_path):
    store = GitRepoStore.create(tmp_path / "cjk.git")
    store.commit(big_font(), message="Import", author=ME)
    yield store
    store.close()


def blob(store, data: bytes) -> bytes:
    b = Blob.from_string(data)
    store.repo.object_store.add_object(b)
    return b.id


CASES = {
    "modify a glyph": lambda s: {"glyphs/uni4E10^1.json": blob(s, b"{}")},
    "add glyphs": lambda s: {
        "glyphs/zzz^1.json": blob(s, b"z"),
        "glyphs/aaa^1.json": blob(s, b"a"),
    },
    "delete a glyph": lambda s: {"glyphs/uni4E11^1.json": None},
    "a file beside glyphs/": lambda s: {"font-data.json": blob(s, b'{"a": 1}')},
    "add an image": lambda s: {"background-images/two.png": blob(s, b"two")},
    "delete the last image": lambda s: {"background-images/one.png": None},
    "a new nested folder": lambda s: {"a/b/c.txt": blob(s, b"c")},
    "everything at once": lambda s: {
        "glyphs/uni4E12^1.json": blob(s, b"m"),
        "glyphs/uni4E13^1.json": None,
        "glyphs/new^1.json": blob(s, b"n"),
        "kerning.csv": blob(s, b"k"),
        "background-images/one.png": blob(s, b"one, again"),
    },
    "nothing left": lambda s: {path: None for path in s.list_tree(s.head())},
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_tree_is_the_one_the_whole_listing_gives(cjk_store, case):
    store = cjk_store
    base = store.repo[store.head().encode()].tree
    changes = CASES[case](store)
    # Twice: the second time from the trees build_tree keeps (RAW_TREES).
    assert store.build_tree(base, changes) == store.full_tree(base, changes)
    assert store.build_tree(base, changes) == store.full_tree(base, changes)


def test_a_run_of_commits_gives_the_same_trees(cjk_store):
    store = cjk_store
    for i in range(30):
        head = store.head()
        changes = {f"glyphs/uni{0x4E00 + 7 * i:04X}^1.json": f"v{i}".encode()}
        if i % 5 == 0:
            changes[f"glyphs/new{i}^1.json"] = b"new"
        if i % 7 == 0:
            changes[f"glyphs/uni{0x4E00 + 1000 + i:04X}^1.json"] = None
        blobs = {
            p: (None if d is None else Blob.from_string(d).id)
            for p, d in changes.items()
        }
        expected = store.full_tree(store.repo[head.encode()].tree, blobs)
        sha = store.commit(changes, message=f"edit {i}", author=ME)
        assert store.repo[sha.encode()].tree == expected


def test_a_tree_git_would_write_otherwise_is_built_from_the_listing(cjk_store):
    """An executable file, a link: what Hive commits is a plain file (as
    before); build_tree falls back on the whole listing for those."""
    store = cjk_store
    root = store.repo[store.repo[store.head().encode()].tree]
    images = store.repo[root[b"background-images"][1]]
    odd = Tree()
    for name, mode, sha in images.iteritems():
        odd.add(name, mode, sha)
    odd.add(b"run.sh", 0o100755, blob(store, b"#!/bin/sh\n"))
    odd.add(b"link", stat.S_IFLNK, blob(store, b"one.png"))
    store.repo.object_store.add_object(odd)
    new_root = Tree()
    for name, mode, sha in root.iteritems():
        new_root.add(name, mode, odd.id if name == b"background-images" else sha)
    store.repo.object_store.add_object(new_root)

    changes = {"glyphs/uni4E10^1.json": blob(store, b"x")}
    built = store.build_tree(new_root.id, changes)
    assert built == store.full_tree(new_root.id, changes)
    modes = {
        e.path: e.mode
        for e in iter_tree_contents(store.repo.object_store, built)
        if e.path.startswith(b"background-images/")
    }
    assert set(modes.values()) == {0o100644}


def test_a_file_that_becomes_a_folder_is_built_from_the_listing(cjk_store):
    store = cjk_store
    base = store.repo[store.head().encode()].tree
    changes = {"kerning.csv/inside.txt": blob(store, b"x")}
    assert store.build_tree(base, changes) == store.full_tree(base, changes)


# --- commits in a thread -----------------------------------------------------


def make(tmp_path, fixture_fontra, **kwargs):
    store = GitRepoStore.create(tmp_path / "proj.git")
    sha = store.import_directory(fixture_fontra, message="Import", author=ME)
    kwargs.setdefault("commit_delay", 0.05)
    backend = GitFontraBackend(store, "main", author=ME, **kwargs)
    return store, sha, backend


async def edited(backend, name="A", step=10):
    glyph = copy.deepcopy(await backend.getGlyph(name))
    layer = next(iter(glyph.layers.values()))
    layer.glyph.xAdvance = (layer.glyph.xAdvance or 0) + step
    return glyph


async def put(backend, name, author=None, step=10):
    glyph = await edited(backend, name, step)
    codePoints = (await backend.getGlyphMap())[name]
    token = current_author.set(author) if author else None
    try:
        await backend.putGlyph(name, glyph, codePoints)
    finally:
        if token is not None:
            current_author.reset(token)
    return glyph


class SlowCommits:
    """GitRepoStore.commit made to wait for ``gate`` (or ``delay`` seconds,
    the GIL released) in the commit's thread."""

    def __init__(self, monkeypatch, delay=0.0):
        self.gate = threading.Event()
        self.entered = threading.Event()
        self.delay = delay
        original = GitRepoStore.commit
        slow = self

        def commit(store, *args, **kwargs):
            slow.entered.set()
            if slow.delay:
                time.sleep(slow.delay)
            else:
                slow.gate.wait(10)
            return original(store, *args, **kwargs)

        monkeypatch.setattr(GitRepoStore, "commit", commit)


def test_the_event_loop_goes_on_during_a_commit(tmp_path, fixture_fontra, monkeypatch):
    async def go():
        store, sha0, backend = make(tmp_path, fixture_fontra, commit_delay=60)
        SlowCommits(monkeypatch, delay=0.4)
        await put(backend, "A")
        longest, beating = 0.0, True

        async def beat():
            nonlocal longest
            last = time.perf_counter()
            while beating:
                await asyncio.sleep(0.01)
                now = time.perf_counter()
                longest = max(longest, now - last - 0.01)
                last = now

        task = asyncio.create_task(beat())
        started = time.perf_counter()
        head = await backend.commit_in_background()
        took = time.perf_counter() - started
        beating = False
        await task
        assert took >= 0.4 and head == store.head() != sha0
        assert longest < 0.05
        await backend.aclose()

    run(go())


def test_an_edit_during_a_commit_goes_into_the_next(
    tmp_path, fixture_fontra, monkeypatch
):
    async def go():
        store, sha0, backend = make(tmp_path, fixture_fontra, commit_delay=60)
        slow = SlowCommits(monkeypatch)
        a = await put(backend, "A")
        committing = asyncio.ensure_future(backend.commit_in_background())
        while not slow.entered.is_set():
            await asyncio.sleep(0.005)
        # Meanwhile: A is read as written, B is edited.
        assert await backend.getGlyph("A") == a
        b = await put(backend, "B")
        assert await backend.check_external_changes() == {}  # our own commit
        slow.gate.set()
        first = await committing
        assert {c.path for c in store.diff(sha0, first)} == {"glyphs/A^1.json"}
        assert backend.tree.has_pending()
        second = await backend.commit_in_background()
        assert store.commit_info(second).parents == (first,)
        assert {c.path for c in store.diff(first, second)} == {"glyphs/B^1.json"}
        assert await backend.getGlyph("A") == a and await backend.getGlyph("B") == b
        assert backend.tree.entries == store.list_tree(second)
        await backend.aclose()

    run(go())


def test_two_authors_in_one_window_keep_two_commits(tmp_path, fixture_fontra):
    async def go():
        store, sha0, backend = make(tmp_path, fixture_fontra, commit_delay=60)
        await put(backend, "A", ANA)
        await put(backend, "B", BOB)
        await backend.commit_in_background()
        log = store.log(limit=3)
        assert sorted(c.author for c in log[:2]) == ["Ana", "Bob"]
        assert log[2].sha == sha0
        await backend.aclose()

    run(go())


def test_one_commit_per_person_per_interval(tmp_path, fixture_fontra):
    async def go():
        store, sha0, backend = make(
            tmp_path, fixture_fontra, commit_delay=0.05, commit_max_interval=0.8
        )

        def ana():
            return [c for c in store.log(limit=50) if c.author == "Ana"]

        await put(backend, "A", ANA, 1)
        await asyncio.sleep(0.3)
        assert len(ana()) == 1  # the first edit: after the pause
        await put(backend, "A", ANA, 2)
        await asyncio.sleep(0.15)
        await put(backend, "B", ANA, 3)  # grouped with the previous one
        await asyncio.sleep(0.2)
        assert len(ana()) == 1
        await asyncio.sleep(0.6)
        commits = ana()
        assert len(commits) == 2
        assert {c.path for c in store.diff(commits[1].sha, commits[0].sha)} == {
            "glyphs/A^1.json",
            "glyphs/B^1.json",
        }
        await backend.aclose()

    run(go())


def test_another_person_is_not_held_by_the_interval(tmp_path, fixture_fontra):
    async def go():
        store, sha0, backend = make(
            tmp_path, fixture_fontra, commit_delay=0.05, commit_max_interval=30
        )
        await put(backend, "A", ANA)
        await asyncio.sleep(0.4)
        await put(backend, "A", ANA, 20)
        await put(backend, "B", BOB)
        await asyncio.sleep(0.4)
        authors = [c.author for c in store.log(limit=10)]
        assert authors[:2] == ["Bob", "Ana"]  # Ana's second edit still waits
        assert backend.tree.pending
        await backend.aclose()  # closing commits it
        assert store.log(limit=1)[0].author == "Ana"

    run(go())


def test_a_forced_flush_commits_at_once(tmp_path, fixture_fontra):
    async def go():
        store, sha0, backend = make(
            tmp_path, fixture_fontra, commit_delay=0.05, commit_max_interval=60
        )
        await put(backend, "A")
        await asyncio.sleep(0.4)
        first = store.head()
        await put(backend, "B")
        await asyncio.sleep(0.3)
        assert store.head() == first  # held by the interval
        backend.flush()  # what a snapshot, a merge, a restoration do first
        assert store.head() != first and not backend.tree.has_pending()
        snapshot = store.create_snapshot("Proofs", author=ME)
        assert "glyphs/B^1.json" in {c.path for c in store.diff(first, snapshot.sha)}
        await backend.aclose()

    run(go())


def test_a_forced_flush_waits_for_the_commit_in_flight(
    tmp_path, fixture_fontra, monkeypatch
):
    async def go():
        store, sha0, backend = make(tmp_path, fixture_fontra, commit_delay=60)
        slow = SlowCommits(monkeypatch)
        await put(backend, "A")
        committing = asyncio.ensure_future(backend.commit_in_background())
        while not slow.entered.is_set():
            await asyncio.sleep(0.005)
        await put(backend, "B")
        threading.Timer(0.2, slow.gate.set).start()
        backend.flush()  # waits for the thread, then commits B
        head = store.head()
        paths = {c.path for c in store.diff(sha0, head)}
        assert paths == {"glyphs/A^1.json", "glyphs/B^1.json"}
        assert len(store.log(limit=5)) == 3
        assert await committing is not None
        assert backend.tree.entries == store.list_tree(head)
        await backend.aclose()

    run(go())


class LazyExecutor:
    """An executor that runs nothing until asked."""

    def __init__(self):
        self.calls = []

    def submit(self, function, *args):
        from concurrent.futures import Future

        future = Future()
        self.calls.append((future, function, args))
        return future

    def run_all(self):
        for future, function, args in self.calls:
            future.set_result(function(*args))


def test_a_forced_flush_takes_over_a_commit_not_started(
    tmp_path, fixture_fontra, monkeypatch
):
    async def go():
        lazy = LazyExecutor()
        monkeypatch.setattr(backend_git, "_COMMIT_THREADS", lazy)
        store, sha0, backend = make(tmp_path, fixture_fontra, commit_delay=60)
        await put(backend, "A")
        backend._commit_soon()  # the timer: queued, not started
        assert lazy.calls and not backend.tree.pending and backend.tree.inflight
        backend.flush()
        head = store.head()
        assert {c.path for c in store.diff(sha0, head)} == {"glyphs/A^1.json"}
        lazy.run_all()  # the thread comes too late: nothing more
        await asyncio.sleep(0.05)
        assert store.head() == head and not backend.tree.inflight
        await backend.aclose()

    run(go())


def test_a_failed_commit_keeps_the_edits(tmp_path, fixture_fontra, monkeypatch):
    async def go():
        store, sha0, backend = make(tmp_path, fixture_fontra, commit_delay=60)
        a = await put(backend, "A")
        original = GitRepoStore.commit

        def broken(*args, **kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(GitRepoStore, "commit", broken)
        with pytest.raises(OSError):
            await backend.commit_in_background()
        assert store.head() == sha0
        assert "glyphs/A^1.json" in backend.tree.pending
        assert await backend.getGlyph("A") == a
        monkeypatch.setattr(GitRepoStore, "commit", original)
        await backend.commit_in_background()
        assert {c.path for c in store.diff(sha0, store.head())} == {"glyphs/A^1.json"}
        await backend.aclose()

    run(go())


def test_the_branch_moved_by_someone_else_during_a_commit(tmp_path, fixture_fontra):
    async def go():
        store, sha0, backend = make(tmp_path, fixture_fontra, commit_delay=60)
        await put(backend, "A")
        other = store.commit(
            {"features.txt": b"# other\n"},
            message="other",
            author=Signature("Other", "x@example.com"),
        )
        head = await backend.commit_in_background()
        assert store.commit_info(head).parents == (other,)
        assert backend.tree.entries == store.list_tree(head)
        await backend.aclose()

    run(go())


# --- the glyphs' components, read at the opening --------------------------------


def test_glyphs_using_a_glyph_right_after_the_opening(tmp_path, fixture_fontra):
    async def go():
        store, sha0, backend = make(tmp_path, fixture_fontra)
        backend.startOptionalBackgroundTasks()
        assert backend._dependencies_task is not None
        assert backend._glyphDependencies is None  # being read
        # Asked before the reading ends: waits for it, without reading again.
        assert await backend.findGlyphsThatUseGlyph("A") == ["A.alt"]
        assert backend._glyphDependencies is not None
        assert await backend.findGlyphsThatUseGlyph("A") == ["A.alt"]
        await backend.aclose()

    run(go())


def test_an_edit_while_the_components_are_read(tmp_path, fixture_fontra):
    async def go():
        store, sha0, backend = make(tmp_path, fixture_fontra)
        backend.startOptionalBackgroundTasks()
        # B now uses A as a component, written before the reading ends.
        b = await backend.getGlyph("B")
        aalt = await backend.getGlyph("A.alt")
        for name, layer in b.layers.items():
            source = aalt.layers.get(name) or next(iter(aalt.layers.values()))
            layer.glyph.components = copy.deepcopy(source.glyph.components)
        await backend.putGlyph("B", b, (await backend.getGlyphMap())["B"])
        assert backend._glyphDependencies is None
        assert await backend.findGlyphsThatUseGlyph("A") == ["A.alt", "B"]
        await backend.aclose()

    run(go())


# --- the folder index and the bounded cache -----------------------------------


def test_folders_follow_the_edits(tmp_path, fixture_fontra):
    async def go():
        store, sha0, backend = make(tmp_path, fixture_fontra, commit_delay=60)
        tree = backend.tree
        assert tree.is_dir("glyphs") and not tree.is_dir("glyphs/A^1.json")
        assert not tree.is_dir("background-images")
        tree.write("background-images/x.png", b"x")
        assert tree.is_dir("background-images")
        assert tree.listdir("background-images") == ["x.png"]
        backend.commit_pending()
        assert tree.is_dir("background-images")
        tree.delete("background-images/x.png")
        assert not tree.is_dir("background-images")
        assert "background-images" not in tree.listdir("")
        backend.commit_pending()
        assert not tree.is_dir("background-images")
        names = tree.listdir("glyphs")
        assert names == sorted(
            n.rsplit("/", 1)[1] for n in tree.entries if n.startswith("glyphs/")
        )
        await backend.aclose()

    run(go())
