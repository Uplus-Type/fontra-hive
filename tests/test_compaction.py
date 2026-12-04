"""Packing a project's loose objects (fontra_hive.compaction, fontra-hive gc).

Nothing reachable is lost (every reference reads, ``git fsck`` is clean),
one compaction at a time per repository, a commit made meanwhile goes
through, and an object no reference reaches is kept (two weeks).
"""

from __future__ import annotations

import shutil
import subprocess
import threading

import pytest
from dulwich.objects import Blob

from conftest import run
from fontra_hive import cli, compaction
from fontra_hive.backend_git import GitFontraBackend
from fontra_hive.gitstore import GitRepoStore, Signature

ME = Signature("Jérémie", "j@example.com")

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="no git")


def project(tmp_path, commits=30, glyphs=400):
    store = GitRepoStore.create(tmp_path / "p.git")
    files = {f"glyphs/g{i:04d}^1.json": f'{{"n": {i}}}'.encode() for i in range(glyphs)}
    files["font-data.json"] = b"{}"
    store.commit(files, message="Import", author=ME)
    for i in range(commits):
        store.commit(
            {f"glyphs/g{i % glyphs:04d}^1.json": f'{{"v": {i}}}'.encode()},
            message=f"edit {i}",
            author=ME,
        )
    store.create_branch("other")
    store.create_snapshot("Proofs", author=ME)
    return store


def everything_reads(store) -> None:
    for branch in store.branches():
        head = store.head(branch)
        for path, sha in store.list_tree(head).items():
            assert store.read_blob(sha) is not None
        assert store.log(branch, limit=100)
    for tag in store.tags():
        store.resolve(tag)


def fsck(store) -> None:
    result = subprocess.run(
        ["git", "--git-dir", str(store.path), "fsck", "--full", "--no-dangling"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "missing" not in result.stdout + result.stderr


@needs_git
def test_compaction_packs_and_loses_nothing(tmp_path):
    store = project(tmp_path)
    before = compaction.count_objects(store.path)
    assert before.loose > 60 and before.packs == 0
    result = compaction.compact(store.path)
    assert result.after.loose < 5 and result.after.packs == 1
    assert result.after.bytes < before.bytes
    everything_reads(store)
    fsck(store)
    # The store opened before reads on (the loose objects are gone).
    reopened = GitRepoStore.open(store.path)
    everything_reads(reopened)
    reopened.close()
    store.close()


@needs_git
def test_an_object_no_reference_reaches_is_kept(tmp_path):
    store = project(tmp_path, commits=3)
    orphan = Blob.from_string(b"written, never committed")
    store.repo.object_store.add_object(orphan)
    compaction.compact(store.path)
    compaction.gc(store.path)  # by hand: prunes only after two weeks
    assert store.read_blob(orphan.id.decode()) == b"written, never committed"
    store.close()


@needs_git
def test_the_small_packs_are_rolled_up(tmp_path):
    store = project(tmp_path, commits=2)
    for round in range(4):
        for i in range(3):
            store.commit(
                {f"glyphs/g{i:04d}^1.json": f"{round}{i}".encode()},
                message="edit",
                author=ME,
            )
        compaction.compact(store.path, roll_up=False)
    assert compaction.count_objects(store.path).packs >= 4
    compaction.compact(store.path, roll_up=True)
    assert compaction.count_objects(store.path).packs < 4
    everything_reads(store)
    fsck(store)
    store.close()


@needs_git
def test_one_compaction_at_a_time(tmp_path, monkeypatch):
    store = project(tmp_path, commits=10)
    monkeypatch.setattr(compaction, "LOOSE_LIMIT", 1)
    gate = threading.Event()
    calls = []
    original = compaction.compact

    def slow(repo, **kwargs):
        calls.append(repo)
        gate.wait(10)
        return original(repo, **kwargs)

    monkeypatch.setattr(compaction, "compact", slow)
    first = compaction.compact_soon(store.path)
    second = compaction.compact_soon(store.path)
    assert second is first
    gate.set()
    first.result(30)
    assert len(calls) == 1
    assert compaction.compact_soon(store.path) is not first  # a new one, later
    store.close()


@needs_git
def test_a_commit_during_a_compaction(tmp_path, monkeypatch):
    store = project(tmp_path, commits=10)
    started, gate = threading.Event(), threading.Event()
    original = compaction._run_git

    def slow(repo, *arguments):
        started.set()
        gate.wait(10)
        return original(repo, *arguments)

    monkeypatch.setattr(compaction, "_run_git", slow)
    worker = threading.Thread(target=compaction.compact, args=(store.path,))
    worker.start()
    started.wait(10)
    sha = store.commit({"glyphs/new^1.json": b"meanwhile"}, message="m", author=ME)
    gate.set()
    worker.join(30)
    assert store.read_file(sha, "glyphs/new^1.json") == b"meanwhile"
    everything_reads(store)
    fsck(store)
    store.close()


@needs_git
def test_the_backend_compacts_after_its_commits(tmp_path, fixture_fontra, monkeypatch):
    monkeypatch.setattr(compaction, "LOOSE_LIMIT", 10)
    monkeypatch.setattr("fontra_hive.backend_git.COMPACTION_CHECK", 5)

    async def go():
        store = GitRepoStore.create(tmp_path / "proj.git")
        store.import_directory(fixture_fontra, message="Import", author=ME)
        backend = GitFontraBackend(store, "main", author=ME, commit_delay=60)
        for i in range(6):
            glyph = await backend.getGlyph("A")
            next(iter(glyph.layers.values())).glyph.xAdvance += 1
            await backend.putGlyph("A", glyph, [0x41, 0x61])
            await backend.commit_in_background()
        await backend.wait_for_compaction()
        objects = compaction.count_objects(store.path)
        assert objects.packs >= 1 and objects.loose < 10
        # The backend reads and writes on.
        glyph = await backend.getGlyph("A")
        next(iter(glyph.layers.values())).glyph.xAdvance += 1
        await backend.putGlyph("A", glyph, [0x41, 0x61])
        await backend.commit_in_background()
        everything_reads(store)
        fsck(store)
        await backend.aclose()
        store.close()

    run(go())


@needs_git
def test_fontra_hive_gc(tmp_path, capsys):
    store = project(tmp_path)
    store.close()
    assert cli.main(["gc", str(tmp_path / "p.git")]) == 0
    out = capsys.readouterr().out
    assert "p.git:" in out and "->" in out
    objects = compaction.count_objects(tmp_path / "p.git")
    assert objects.packs == 1 and objects.loose == 0
    assert cli.main(["gc", str(tmp_path / "nothing.git")]) == 1


def test_without_git_the_loose_objects_are_packed_by_dulwich(tmp_path, monkeypatch):
    store = project(tmp_path, commits=5)
    monkeypatch.setattr(compaction, "_git", lambda: None)
    result = compaction.compact(store.path)
    assert result.commands == ["dulwich pack_loose_objects"]
    assert result.after.loose == 0 and result.after.packs == 1
    everything_reads(store)
    store.close()
