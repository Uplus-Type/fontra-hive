"""Lot g3-corr7, G3R4-2 (``claude/audit-securite-2026-12-13-g3-reverification-4.md``),
piste (a), Jérémie's decision: without the key ``com.fontrahive.glyphsappCompatible``,
the rule of the fallback reads the Glyphs source of the **first commit** of
the project's default branch (the import that made the project), no longer
its head. A merge, a *Restore* of the whole font or an import into the
default branch moves the head, never the first commit: the option of a
project that keeps none no longer flips without an admin. It is read once
per project and kept (the server reads it at each change of the font).
Nothing is written.

People: jeremie (admin), ana (designer), mei (manager), as in
test_g3s5b_nothing_written. No client's name."""

from __future__ import annotations

import json
import pathlib
import sys
import time

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from aiohttp import web  # noqa: E402

import test_g3s5b_nothing_written as nw  # noqa: E402
from conftest import run  # noqa: E402
from fontra_hive import glyphscompat as gc  # noqa: E402
from fontra_hive.access import token_for  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from r2c_bench import request  # noqa: E402
from test_glyphs_export import HIVETEST  # noqa: E402

ME = Signature("Import", "import@example.com")
TEMPLATE = "hive/glyphs/HiveTest.glyphs"
ON = {"server": True, "access": True, "route": True, "view": True}
OFF = {"server": False, "access": False, "route": False, "view": False}


def store(manager):
    return GitRepoStore.open(manager.rootPath / "Mutator.git")


def head(manager, branch):
    s = store(manager)
    try:
        return s.head(branch)
    finally:
        s.close()


def template_commit(manager, branch, add=True):
    """The Glyphs source of an import arrives on ``branch`` (``add``), or
    leaves it (what an import of a UFO in its place does to it)."""
    s = store(manager)
    try:
        sha = s.head(branch)
        if add:
            changes = {TEMPLATE: HIVETEST.read_bytes()}
        else:
            changes = {path: None for path in s.folder_files(sha, "hive/glyphs")}
        s.commit(changes, branch=branch, message="The Glyphs source", author=ME, expected_head=sha)
    finally:
        s.close()


async def restore(manager, user, ref):
    try:
        response = await manager.restoreFontHandler(
            request("Mutator", user, method="POST", ref=ref, branch="main")
        )
        return response.status
    except web.HTTPException as error:
        return error.status, error.text


async def merge(manager, user, source, into="main"):
    try:
        response = await manager.mergeHandler(
            request("Mutator", user, method="POST", body={}, **{"from": source, "into": into})
        )
        return response.status
    except web.HTTPException as error:
        return error.status, error.text


@pytest.fixture(autouse=True)
def no_origins_kept():
    getattr(gc, "_ORIGINS", {}).clear()
    yield
    getattr(gc, "_ORIGINS", {}).clear()


def test_a_project_from_a_glyphs_stays_on_whatever_its_head(tmp_path):
    """A project from before, made by the import of a .glyphs (on). Its
    Glyphs source leaves main (a UFO imported in its place), Mei restores
    the whole font of a version from before and after, merges a branch
    without it: on, at each step, everywhere, a font open before included."""
    manager = nw.project(tmp_path / "p", {"main": nw.glyphs_package(tmp_path), "u": "main"})
    first = head(manager, "main")
    template_commit(manager, "u", add=False)
    found = {}

    async def go():
        handler = await manager.getRemoteSubject("Mutator@u", token_for("ana"))
        found["start"] = await nw.read_everywhere(manager, None)
        found["merge"] = await merge(manager, "mei", "u")
        found["after merge"] = await nw.read_everywhere(manager, None)
        template_commit(manager, "main", add=False)
        without = head(manager, "main")
        found["without"] = await nw.read_everywhere(manager, None)
        found["restore old"] = await restore(manager, "mei", first)
        found["after restore old"] = await nw.read_everywhere(manager, None)
        found["restore without"] = await restore(manager, "mei", without)
        found["after restore without"] = await nw.read_everywhere(manager, None)
        found["u"] = await nw.read_everywhere(manager, "u")
        found["open"] = await handler._glyphsCompatible()
        await manager.aclose()

    run(go())
    for step in ("start", "after merge", "without", "after restore old", "after restore without", "u"):
        assert found[step] == ON, (step, found[step])
    assert found["open"] is True
    assert set(nw.kept_everywhere(manager).values()) == {None}  # nothing written


def test_a_project_from_a_ufo_stays_off_whatever_its_head(tmp_path, fixture_fontra):
    """A project from before, made from a UFO (off). The Glyphs source
    arrives on main, by a merge and by a commit of its own (what an import
    of a .glyphs in its place brings): off, everywhere. Only the PUT turns
    it on."""
    manager = nw.project(tmp_path / "p", {"main": nw.plain_package(tmp_path, fixture_fontra), "g": "main"})
    template_commit(manager, "g")
    found = {}

    async def go():
        found["merge"] = await merge(manager, "mei", "g")
        found["after merge"] = await nw.read_everywhere(manager, None)
        template_commit(manager, "main")
        found["after commit"] = await nw.read_everywhere(manager, None)
        found["g"] = await nw.read_everywhere(manager, "g")
        await manager.aclose()

    run(go())
    assert found["merge"] == 200, found["merge"]
    assert found["after merge"] == OFF and found["after commit"] == OFF and found["g"] == OFF
    assert set(nw.kept_everywhere(manager).values()) == {None}


def test_the_module_reads_the_first_commit_once(tmp_path, fixture_fontra, monkeypatch):
    """project_template on a real repository: the first commit of the
    default branch, read once per project and kept; a repository made
    again at the same place is read again; a version without the default
    branch is read on its own first commit, not kept."""
    path = tmp_path / "p.git"
    s = GitRepoStore.create(path)
    try:
        s.import_directory(nw.glyphs_package(tmp_path), message="Import", author=ME)
        s.create_branch("other")
        sha = s.head("main")
        s.commit({path_: None for path_ in s.folder_files(sha, "hive/glyphs")}, message="Out",
                 author=ME, expected_head=sha)
        assert s.glyphs_template(s.head("main")) is None
        walks = []
        real = GitRepoStore.first_commit
        monkeypatch.setattr(GitRepoStore, "first_commit", lambda self, c: walks.append(c) or real(self, c))
        assert gc.project_template(s, "main") is True
        for _ in range(100):
            assert gc.project_template(s, "main", s.head("main")) is True
        assert len(walks) == 1
        # Not the default branch's: read each time, never kept.
        assert gc.project_template(s, None, s.head("other")) is True
        assert gc.project_template(s, "gone", s.head("other")) is True
        assert len(walks) == 3 and list(gc._ORIGINS) == [(str(s.path), "main")]
    finally:
        s.close()
    # The same place, another repository (a project removed and made again).
    import shutil

    shutil.rmtree(path)
    s = GitRepoStore.create(path)
    try:
        s.import_directory(nw.plain_package(tmp_path, fixture_fontra), message="Import", author=ME)
        assert gc.project_template(s, "main") is False
    finally:
        s.close()


def test_the_fallback_read_at_each_edit_costs_nothing(tmp_path):
    """The server reads the fallback at each change of the font (note of
    § 4 of g3-reverif4): a project without the key, 60 branches, now as
    cheap as one that keeps it, after the first reading."""
    branches = {"main": nw.glyphs_package(tmp_path), **{f"b{i:02}": "main" for i in range(59)}}
    manager = nw.project(tmp_path / "p", branches)

    async def go():
        handler = await manager.getRemoteSubject("Mutator", token_for("ana"))
        assert await handler._glyphsCompatible() is True
        n = 300
        start = time.perf_counter()
        for _ in range(n):
            await handler._glyphsCompatible()
        elapsed = (time.perf_counter() - start) / n * 1000
        await manager.aclose()
        return elapsed

    ms = run(go())
    assert ms < 0.2, ms
    print(json.dumps({"mesure": "repli par édition (ms), g3-corr7", "sans clé": round(ms, 4)}))
