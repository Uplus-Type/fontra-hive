"""G3 session 2, the notes of the final reverification of G2:

- ``advance`` (``_advanceBranch``) and ``hive-write`` compare the branch
  with the default one whatever its case (``isDefaultBranch``), as the rest
  of Hive: ``Main`` is refused as ``main``;
- an import into the default branch goes through the font open on it
  (``commit_on_top``): an edit made during the import is committed first,
  the import laid again on top of it, never undone by it;
- the first pull of a fresh project moves its default branch through the
  font open on it, against the head it saw (``expected_head``): an edit
  made meanwhile keeps the project from being taken over."""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import threading

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from final_g2_bench import (  # noqa: E402
    GLYPH_INFO,
    ME,
    git_file,
    git_head,
    git_log,
    glyph_info_names,
    make_hive,
    open_font,
    run,
)
from fontra.workflow.actions import ActionError  # noqa: E402

from fontra_hive import hivemanager  # noqa: E402
from fontra_hive.access import token_for  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import glyphPath  # noqa: E402
from fontra_hive.recipe import DevProjectResolver, HiveProjectRef  # noqa: E402
from test_final_g2_f2_merge_through_the_backend import add_pending_glyph  # noqa: E402
from test_metrics_keys import write_package  # noqa: E402
from test_recipe_actions import hive  # noqa: E402,F401 - a fixture

# --- isDefaultBranch ---------------------------------------------------------------------


def a_commit_on_main(hive):
    store = GitRepoStore.open(hive.root / "Metrics.git")
    try:
        base = store.head("main")
        commit = store.make_commit({"notes.txt": b"recipe\n"}, parent=base, message="Recipe", author=ME)
        return base, commit
    finally:
        store.close()


@pytest.mark.parametrize("branch", ["main", "Main", "MAIN"])
def test_advance_refuses_the_default_branch_whatever_its_case(tmp_path, monkeypatch, branch):
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    base, commit = a_commit_on_main(hive)
    asked = []

    async def advanceBranch(repoPath, branch_, base_, commit_):
        asked.append(branch_)

    monkeypatch.setattr(hive.manager, "advanceBranch", advanceBranch)
    resolver = DevProjectResolver(hive.manager, token_for("fabio"))

    async def go():
        try:
            await resolver.advance(HiveProjectRef("Metrics"), branch, base, commit)
            return "moved"
        except ActionError as error:
            return str(error)
        finally:
            await hive.manager.aclose()

    answer = run(go())
    assert "never writes" in answer and asked == []
    assert git_head(hive) == base


@pytest.mark.parametrize("branch", ["Main", "MAIN"])
def test_hive_write_refuses_main_in_another_case_before_running(recipeHive, tmp_path, branch):
    from test_recipe_actions import RecipeAccessDenied, context, runRecipe

    text = f"steps: [{{output: hive-write, project: Target, branch: {branch}}}]"
    with pytest.raises(RecipeAccessDenied) as info:
        run(runRecipe(text, context(recipeHive), tmp_path))
    assert info.value.problems == ["steps[0] (hive-write): never writes to the default branch"]


def test_hive_write_refuses_main_in_another_case_when_running(recipeHive, tmp_path):
    import yaml
    from fontra.workflow.workflow import Workflow
    from test_recipe_actions import context

    from fontra_hive.recipe import hiveRecipeContext

    ctx = context(recipeHive)
    ctx.checked = True  # as if a runner had skipped part of the check
    text = "steps: [{output: hive-write, project: Target, branch: Main}]"

    async def go():
        with hiveRecipeContext(ctx):
            async with Workflow(config=yaml.safe_load(text)).endPoints() as ends:
                for output in ends.outputs:
                    await output.process(tmp_path)

    with pytest.raises(ActionError) as info:
        run(go())
    assert str(info.value).startswith("hive-write: never writes to the default branch (Main)")


@pytest.fixture
def recipeHive(hive):
    """test_recipe_actions' three projects."""
    return hive


# --- the import into the default branch ------------------------------------------------


def imported_package(tmp_path):
    """The font as an import brings it: H wider, a glyph ``zimport``."""
    folder = write_package(tmp_path / "imported.fontra")
    h = json.loads((folder / glyphPath("H")).read_text("utf-8"))
    for layer in h["layers"].values():
        layer["glyph"]["xAdvance"] = layer["glyph"].get("xAdvance", 0) + 77
    (folder / glyphPath("H")).write_text(json.dumps(h, indent=0) + "\n", "utf-8")
    zimport = json.loads((folder / glyphPath("n")).read_text("utf-8"))
    zimport["name"] = "zimport"
    (folder / glyphPath("zimport")).write_text(json.dumps(zimport, indent=0) + "\n", "utf-8")
    info = (folder / GLYPH_INFO).read_text("utf-8").rstrip("\n") + "\nzimport;\n"
    (folder / GLYPH_INFO).write_text(info, "utf-8")
    return folder


IMPORTER = Signature("Jérémie Hornus", "jeremie@example.com")


def test_an_edit_during_the_import_goes_first_and_the_import_on_top(tmp_path, monkeypatch):
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    font = imported_package(tmp_path)
    entered, release = threading.Event(), threading.Event()
    calls = {"n": 0}
    original = hivemanager._importChanges

    def slow(*args):
        calls["n"] += 1
        if calls["n"] == 1:
            entered.set()
            release.wait(10)
        return original(*args)

    monkeypatch.setattr(hivemanager, "_importChanges", slow)

    async def go():
        fontHandler, backend, _ = await open_font(hive)
        base = backend.head
        task = asyncio.ensure_future(
            hivemanager.HiveProjectManager._importIntoTheDefaultBranch(
                hive.manager, hive.root / "Metrics.git", "main", font, "Import Font.glyphs", IMPORTER
            )
        )
        while not entered.is_set():
            await asyncio.sleep(0.005)
        pending = await add_pending_glyph(backend, "zmei")  # Mei, during the import
        release.set()
        head = await task
        info = glyph_info_names(git_file(hive, GLYPH_INFO))
        result = {
            "head": head,
            "pending": pending,
            "log": git_log(hive, base),
            "info": info,
            "zmei": git_file(hive, glyphPath("zmei")),
            "H": json.loads(git_file(hive, glyphPath("H"))),
            "backend_head": backend.head,
        }
        await hive.manager.aclose()
        return result

    found = run(go())
    assert calls["n"] == 2  # laid again on the head Mei's edit moved
    assert GLYPH_INFO in found["pending"]
    titles = [title for _, title in found["log"]]
    assert titles[-1] == "Import Font.glyphs" and len(titles) == 2  # Mei's edit, then the import
    assert found["head"] == git_head(hive) == found["backend_head"]
    # The import is the font: its glyph-info.csv, H as it brings it.
    assert "zimport" in found["info"] and "zmei" not in found["info"]
    assert found["zmei"] is None
    imported = json.loads((font / glyphPath("H")).read_text("utf-8"))
    assert found["H"]["layers"] == imported["layers"]


def test_without_an_open_font_the_import_commits_in_a_thread(tmp_path):
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    font = imported_package(tmp_path)

    async def go():
        head = await hivemanager.HiveProjectManager._importIntoTheDefaultBranch(
            hive.manager, hive.root / "Metrics.git", "main", font, "Import Font.glyphs", IMPORTER
        )
        await hive.manager.aclose()
        return head

    head = run(go())
    assert head == git_head(hive)
    assert "zimport" in glyph_info_names(git_file(hive, GLYPH_INFO))


# --- the first pull of a fresh project ----------------------------------------------


def fresh(tmp_path):
    from conftest import FIXTURE, files_of
    from test_remote_sync import OUTSIDER, PROJECT, FakeApi

    remote_store = GitRepoStore.create(tmp_path / "remote.git")
    remote_store.commit(
        {f"Font.fontra/{p}": d for p, d in files_of(FIXTURE).items()},
        message="Initial",
        author=OUTSIDER,
    )
    repo = tmp_path / "fresh.git"
    store = GitRepoStore.create(repo)
    store.commit({"font-data.json": b"{}\n"}, message=f"New project {PROJECT}", author=ME)
    store.close()
    return FakeApi(remote_store.path), repo, PROJECT


def test_the_first_pull_moves_the_default_branch_through_advance(tmp_path):
    from fontra_hive.remotesync import RemoteSync

    api, repo, project = fresh(tmp_path)
    asked = []

    async def advance(path, branch, base, commit):
        asked.append((branch, base, commit))
        store = GitRepoStore.open(path)
        try:
            store.fast_forward(branch, commit, expected_head=base)
        finally:
            store.close()
        return None

    sync = RemoteSync(api, allowLocal=True, advance=advance)
    result = asyncio.run(sync.pull(repo, project, "main"))
    store = GitRepoStore.open(repo)
    try:
        assert result["merged"] == "main"
        assert store.head("main") == store.head("upstream/main")
        [(branch, base, commit)] = asked
        assert branch == "main" and commit == store.head("upstream/main")
        assert base == store.commit_info(commit).parents[0] or base != commit
    finally:
        store.close()


def test_the_first_pull_does_not_take_over_a_project_drawn_meanwhile(tmp_path):
    """``advance`` finds a head that moved (someone drew in the open font
    meanwhile): nothing moved, the pull stays in upstream/…, to merge."""
    from fontra_hive.remotesync import RemoteSync

    api, repo, project = fresh(tmp_path)
    store = GitRepoStore.open(repo)
    try:
        before = store.head("main")
    finally:
        store.close()

    async def advance(path, branch, base, commit):
        return "f" * 40  # the head it found instead

    sync = RemoteSync(api, allowLocal=True, advance=advance)
    result = asyncio.run(sync.pull(repo, project, "main"))
    assert result["merged"] is None
    store = GitRepoStore.open(repo)
    try:
        assert store.head("main") == before
        assert store.head("upstream/main") != before
    finally:
        store.close()


def test_without_advance_the_first_pull_expects_the_head_it_saw(tmp_path, monkeypatch):
    """No manager (``advance`` None): the fast-forward in the pull's thread
    expects the head the project was fresh at; one that moved under it is
    not taken over."""
    from fontra_hive import remotesync
    from fontra_hive.remotesync import RemoteSync

    api, repo, project = fresh(tmp_path)
    real = remotesync.is_fresh_project

    def fresh_then_drawn(store, branch):
        answer = real(store, branch)
        # Someone commits right after the check (another server, a route).
        other = GitRepoStore.open(repo)
        try:
            other.commit({"notes.txt": b"drawn\n"}, branch=branch, message="Drawn", author=ME)
        finally:
            other.close()
        return answer

    monkeypatch.setattr(remotesync, "is_fresh_project", fresh_then_drawn)
    sync = RemoteSync(api, allowLocal=True)
    result = asyncio.run(sync.pull(repo, project, "main"))
    assert result["merged"] is None
    store = GitRepoStore.open(repo)
    try:
        assert store.commit_info(store.head("main")).message.startswith("Drawn")
    finally:
        store.close()
