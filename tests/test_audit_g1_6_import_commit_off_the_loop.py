"""G1-6 (security audit of G1, 7 Dec 2026): the commit of an import ran on
the server's event loop: 7.5 s for a Glyphs source of 200 MB, every editor
of every project waiting. The audit's measure, turned round.

Now the commit of an import (into a new project, into a project, into a new
branch) runs in a thread, with a repository object of its own; the pending
edits are committed first, on the loop. While it runs, the loop answers."""

import asyncio
import json
import random
import shutil
import threading
import time
from types import SimpleNamespace
from unittest import mock

from fontra_hive import importer
from fontra_hive.gitstore import GitRepoStore

from test_import_limits import FakeApi, make_manager

LATENCY = 0.1  # seconds: the loop's longest wait allowed


def request(**query):
    data = b"{}"

    class Part:
        name = "file"
        filename = "Font.glyphs"

        async def read_chunk(self, size):
            nonlocal data
            chunk, data = data[:size], data[size:]
            return chunk

    class Reader:
        part = Part()

        async def next(self):
            part, self.part = self.part, None
            return part

    return SimpleNamespace(multipart=mock.AsyncMock(return_value=Reader()), query=query)


def with_template(fixture_fontra, megabytes):
    def converted(upload, filename, work, warnings=None):
        font = work / "font.fontra"
        shutil.copytree(fixture_fontra, font)
        if megabytes:
            template = font / "hive" / "glyphs" / "Font.glyphs"
            template.parent.mkdir(parents=True)
            rnd = random.Random(1)
            with open(template, "w", encoding="utf-8") as f:
                written = 0
                while written < megabytes * 2**20:
                    line = "".join(
                        f"({rnd.randint(-999, 999)},{rnd.randint(-999, 999)},l),\n" for _ in range(200)
                    )
                    f.write(line)
                    written += len(line)
        return font

    return converted


async def with_ticks(work):
    """``(result, longest wait of the loop)`` while ``work`` runs."""
    longest, done = 0.0, False

    async def tick():
        nonlocal longest
        last = time.monotonic()
        while not done:
            await asyncio.sleep(0.005)
            now = time.monotonic()
            longest = max(longest, now - last)
            last = now

    ticker = asyncio.ensure_future(tick())
    try:
        result = await work
    finally:
        done = True
        await ticker
    return result, longest


def test_the_commits_of_an_import_leave_the_loop_free(tmp_path, monkeypatch, fixture_fontra):
    monkeypatch.setattr(importer, "convertToFontra", with_template(fixture_fontra, 0))
    loop_threads, commit_threads = set(), []
    real = GitRepoStore.import_directory

    def slow(self, *args, **kwargs):
        commit_threads.append(threading.get_ident())
        time.sleep(0.5)  # as a large Glyphs source takes
        return real(self, *args, **kwargs)

    monkeypatch.setattr(GitRepoStore, "import_directory", slow)
    manager = make_manager(tmp_path, FakeApi())
    access = asyncio.run(manager._projectAccess(None, "ana/AnaSans"))

    async def go():
        loop_threads.add(threading.get_ident())
        found = []
        for query in ({}, {}, {"branch": "production"}):  # new project, again, into a branch
            response, longest = await with_ticks(manager._import(request(**query), access))
            found.append((query, json.loads(response.body), longest))
        return found

    for query, answer, longest in asyncio.run(go()):
        assert answer["head"]
        assert longest < LATENCY, (query, longest)
    assert len(commit_threads) == 3 and not set(commit_threads) & loop_threads


def test_a_large_glyphs_source_is_committed_off_the_loop(tmp_path, monkeypatch, fixture_fontra):
    """The audit's measure (a 50 MB template; 1.8 s on the loop before)."""
    monkeypatch.setattr(importer, "convertToFontra", with_template(fixture_fontra, 50))
    manager = make_manager(tmp_path, FakeApi())
    access = asyncio.run(manager._projectAccess(None, "ana/AnaSans"))

    async def go():
        await manager._import(request(), access)  # the project, with its font
        started = time.monotonic()
        response, longest = await with_ticks(manager._import(request(), access))
        return response, longest, time.monotonic() - started

    response, longest, seconds = asyncio.run(go())
    print(f"[g1-6] import of a 50 MB Glyphs source: {seconds:.1f} s, loop waited at most {longest * 1000:.0f} ms")
    assert json.loads(response.body)["head"]
    assert longest < LATENCY


def test_an_editor_s_commit_meanwhile_does_not_fail_the_import(tmp_path, fixture_fontra):
    from fontra_hive import hivemanager
    from test_glyphs_export import ME

    store = GitRepoStore.create(tmp_path / "p.git")
    store.import_directory(fixture_fontra, message="Import", author=ME)
    real = GitRepoStore.import_directory
    moved = []

    def once_moved(self, *args, **kwargs):
        if not moved:  # an editor commits just before the import's commit
            other = GitRepoStore.open(tmp_path / "p.git")
            try:
                other.commit({"notes.txt": b"edit"}, message="Edit", author=ME)
            finally:
                other.close()
            moved.append(True)
            from fontra_hive.gitstore import RefMovedError

            raise RefMovedError("main", None, None)
        return real(self, *args, **kwargs)

    with mock.patch.object(GitRepoStore, "import_directory", once_moved):
        head = hivemanager._importCommit(tmp_path / "p.git", fixture_fontra, "main", "Import", ME)
    assert moved and store.head("main") == head
    store.close()
