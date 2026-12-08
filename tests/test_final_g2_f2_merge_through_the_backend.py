"""G2-F2 (final verification of G2, 8 Dec 2026): a merge into an open branch
(*Update from main…*, *Merge into main…*) committed outside its backend. An
edit made while the merge was prepared waited in the backend, then went on
top with its whole files: the glyph the merge brought left
``glyph-info.csv``, its file orphaned in git, and the open font did not have
it.

Now a merge into a branch open in an editor, whole, partial or a
fast-forward, is committed by that branch's backend
(``GitFontraBackend.commit_on_top`` with the head it was prepared on): what
waits goes first, then the merge is prepared again on it, or refused (409)
when it cannot be (a conflict, a branch that keeps moving). A recipe's
``hive-write`` into an existing branch makes its commit and asks the server
to move the branch to it, through the open font the same way; when what
waited went first, the recipe's font is written again on top (it replaces
the branch's font, as always). The proof's bench, turned round: ``zwork``
and ``zmei`` are both in ``glyph-info.csv``, in git and in the open font."""

import asyncio
import copy
import dataclasses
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
    MEI,
    call,
    git_file,
    git_head,
    glyph_info_names,
    make_hive,
    open_font,
    request,
    run,
)
from fontra.backends.fontra import FontraBackend  # noqa: E402

from fontra_hive import projectmanager as pm  # noqa: E402
from fontra_hive.backend_git import GitFontraBackend  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, RefMovedError  # noqa: E402
from fontra_hive.projectmanager import DevHiveProjectManager, glyphPath  # noqa: E402
from test_metrics_keys import write_package  # noqa: E402


def add_glyph(store, branch, head, name, author=MEI, base="n"):
    """A glyph ``name`` (a copy of ``base``) and its line of glyph-info.csv,
    committed on ``branch``."""
    glyph = json.loads(store.read_file(head, glyphPath(base)))
    glyph["name"] = name
    info = store.read_file(head, GLYPH_INFO).decode().rstrip("\n") + f"\n{name};\n"
    return store.commit(
        {glyphPath(name): (json.dumps(glyph, indent=0) + "\n").encode(), GLYPH_INFO: info.encode()},
        branch=branch,
        message=f"Add {name}",
        author=author,
        expected_head=head,
    )


def slowed_merge(monkeypatch):
    """The merge's preparation (``_mergeWork``, in the history's thread)
    waits for ``release`` the first time; ``calls`` counts them."""
    entered, release = threading.Event(), threading.Event()
    calls = {"n": 0}
    original = DevHiveProjectManager._mergeWork

    def slow(self, *args, **kwargs):
        calls["n"] += 1
        entered.set()
        release.wait(30)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DevHiveProjectManager, "_mergeWork", slow)
    return entered, release, calls


async def add_pending_glyph(backend, name, base="n"):
    """What an editor's new glyph is in the backend: its file and
    glyph-info.csv, waiting for the backend's commit."""
    glyph = copy.deepcopy(await backend.getGlyph(base))
    glyph = dataclasses.replace(glyph, name=name)
    await backend.putGlyph(name, glyph, [])
    FontraBackend.flush(backend)  # Fontra's writer: glyph-info.csv waits now
    return sorted(backend.tree.pending)


def merge_while_editing(tmp_path, monkeypatch, *, into="main", source="work", before, edit, body_=None):
    """Merge ``source`` into ``into``, open in Mei's editor; while the merge
    is prepared, ``edit(backend)`` runs (None: no edit). What git and the
    open font say after the backend's next commit."""
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"), before=before)
    entered, release, calls = slowed_merge(monkeypatch)

    async def go():
        fontHandler, backend, _ = await open_font(hive, branch=into)
        task = asyncio.ensure_future(
            call(
                hive.manager.mergeHandler(
                    request("jeremie", method="POST", body_=body_, **{"from": source, "into": into})
                )
            )
        )
        while not entered.is_set():
            await asyncio.sleep(0.005)
        pending = await edit(backend) if edit is not None else []
        release.set()
        status, answer = await task
        backend.flush()  # what the backend's timer does next
        info = glyph_info_names(git_file(hive, GLYPH_INFO, ref=into))
        glyphMap = await fontHandler.getGlyphMap()
        store = GitRepoStore.open(hive.root / "Metrics.git")
        try:
            log = [c.message.splitlines()[0] for c in store.commits_between(hive.head, store.head(into))]
            last = store.commit_info(store.head(into))
            zmeiUnderTheLast = bool(last.parents) and (
                store.file_sha(last.parents[0], glyphPath("zmei")) is not None
            )
        finally:
            store.close()
        await hive.manager.aclose()
        return {
            "status": status,
            "answer": json.loads(answer) if status == 200 else (answer or b"").decode(errors="replace"),
            "pending": pending,
            "preparations": calls["n"],
            "glyph_info": info,
            "open_font": set(glyphMap),
            "log": list(reversed(log)),
            "zmei_under_the_last_commit": zmeiUnderTheLast,
        }

    return run(go())


def work_adds(name):
    def before(store, head):
        store.create_branch("work", "main")
        return add_glyph(store, "work", head, name)

    return before


def test_a_merge_into_an_open_branch_keeps_what_waited_and_what_it_brings(tmp_path, monkeypatch):
    found = merge_while_editing(
        tmp_path, monkeypatch, before=work_adds("zwork"), edit=lambda b: add_pending_glyph(b, "zmei")
    )
    assert found["status"] == 200, found["answer"]
    assert GLYPH_INFO in found["pending"]
    assert found["preparations"] == 2  # what waited went first: prepared again
    assert "zwork" in found["glyph_info"] and "zmei" in found["glyph_info"]
    assert {"zwork", "zmei"} <= found["open_font"]
    # Mei's glyph first, then the merge, last.
    assert found["log"][-1].startswith("Merge work into main")
    assert found["zmei_under_the_last_commit"]


def test_a_merge_without_an_edit_is_prepared_once(tmp_path, monkeypatch):
    found = merge_while_editing(tmp_path, monkeypatch, before=work_adds("zwork"), edit=None)
    assert found["status"] == 200
    assert found["preparations"] == 1
    assert "zwork" in found["glyph_info"] and "zwork" in found["open_font"]


def test_an_edit_that_conflicts_with_the_merge_is_refused_and_kept(tmp_path, monkeypatch):
    """Mei changes ``n`` while a merge that changes ``n`` too is prepared:
    her edit goes first, the merge, prepared again, has a conflict: 409 with
    the conflicts, her edit in git, the merge not."""

    def before(store, head):
        store.create_branch("work", "main")
        n = json.loads(store.read_file(head, glyphPath("n")))
        n["customData"] = {"com.example.side": "work"}
        return store.commit({glyphPath("n"): (json.dumps(n, indent=0) + "\n").encode()},
                            branch="work", message="n on work", author=ME, expected_head=head)

    async def edit(backend):
        glyph = copy.deepcopy(await backend.getGlyph("n"))
        glyph.customData = {"com.example.side": "mei"}
        await backend.putGlyph("n", glyph, (await backend.getGlyphMap())["n"])
        return sorted(backend.tree.pending)

    found = merge_while_editing(tmp_path, monkeypatch, before=before, edit=edit)
    assert found["status"] == 409
    assert "conflicts" in found["answer"]
    assert not any(title.startswith("Merge") for title in found["log"])
    assert found["log"]  # Mei's edit is committed


def test_a_merge_that_keeps_moving_is_refused(tmp_path, monkeypatch):
    """The target moves under every commit of the merge: prepared
    MERGE_ATTEMPTS times, then 409, nothing merged."""

    async def moved(self, *args, **kwargs):
        raise RefMovedError(self.branch, kwargs.get("expected_head"), "0" * 40)

    monkeypatch.setattr(GitFontraBackend, "commit_on_top", moved)
    found = merge_while_editing(tmp_path, monkeypatch, before=work_adds("zwork"), edit=None)
    assert found["status"] == 409
    assert "kept changing" in found["answer"]
    assert found["preparations"] == pm.MERGE_ATTEMPTS
    assert "zwork" not in found["glyph_info"]


def test_update_from_main_into_an_open_branch_fast_forward(tmp_path, monkeypatch):
    """*Update from main…* into ``work``, open, which has nothing of its own:
    a fast-forward made by its backend; the open font has what it brings."""

    def before(store, head):
        store.create_branch("work", "main")
        return add_glyph(store, "main", head, "zmain")

    found = merge_while_editing(tmp_path, monkeypatch, into="work", source="main", before=before, edit=None)
    assert found["status"] == 200
    assert found["answer"]["fastForward"] is True
    assert "zmain" in found["glyph_info"] and "zmain" in found["open_font"]


def test_update_from_main_with_an_edit_is_prepared_again_as_a_merge(tmp_path, monkeypatch):
    """The same with Mei adding a glyph meanwhile: her glyph goes first,
    ``work`` has a commit of its own, the merge is prepared again (a merge
    commit now): both glyphs, in git and in the open font."""

    def before(store, head):
        store.create_branch("work", "main")
        return add_glyph(store, "main", head, "zmain")

    found = merge_while_editing(
        tmp_path, monkeypatch, into="work", source="main", before=before,
        edit=lambda b: add_pending_glyph(b, "zmei"),
    )
    assert found["status"] == 200, found["answer"]
    assert found["answer"]["fastForward"] is False
    assert found["preparations"] == 2
    assert {"zmain", "zmei"} <= set(found["glyph_info"])
    assert {"zmain", "zmei"} <= found["open_font"]


def test_a_partial_merge_into_an_open_branch(tmp_path, monkeypatch):
    """*Merge only…* ``zwork`` of a branch that adds ``zwork`` and ``zother``
    into main, open, while Mei adds ``zmei``: ``zwork`` and ``zmei``, not
    ``zother``."""

    def before(store, head):
        store.create_branch("work", "main")
        head2 = add_glyph(store, "work", head, "zwork")
        return add_glyph(store, "work", head2, "zother")

    selection = {"version": 1, "include": [{"type": "glyphSet", "name": "one", "glyphs": ["zwork"]}]}
    found = merge_while_editing(
        tmp_path, monkeypatch, before=before, edit=lambda b: add_pending_glyph(b, "zmei"),
        body_={"selection": selection},
    )
    assert found["status"] == 200, found["answer"]
    assert found["preparations"] == 2
    assert "zwork" in found["glyph_info"] and "zmei" in found["glyph_info"]
    assert "zother" not in found["glyph_info"]
    assert {"zwork", "zmei"} <= found["open_font"] and "zother" not in found["open_font"]


# --------------------------------------------------------------------------------------
# A recipe's hive-write into an open branch
# --------------------------------------------------------------------------------------


RECIPE = """
steps:
- input: hive-read
  project: Metrics
- output: hive-write
  project: Metrics
  branch: work
"""


def test_a_recipe_writes_into_an_open_branch_after_what_waits(tmp_path):
    """``work`` is open in Mei's editor, a glyph of hers waiting; a recipe
    writes main's font (which has ``zmain``) into ``work``. Her glyph is
    committed first, in her name, then the recipe's font on top, which
    replaces the branch's: ``zmain`` in git and in the open font, nothing of
    the recipe undone by what waited."""
    import yaml
    from fontra.workflow.workflow import Workflow

    from fontra_hive.access import token_for
    from fontra_hive.recipe import (
        HiveRecipeContext,
        hiveRecipeContext,
        projectResolverFor,
        requireRecipeAccess,
    )

    def before(store, head):
        store.create_branch("work", "main")
        return add_glyph(store, "main", head, "zmain")

    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"), before=before)
    base = None

    async def go():
        nonlocal base
        fontHandler, backend, _ = await open_font(hive, branch="work")
        base = git_head(hive, "work")
        pending = await add_pending_glyph(backend, "zmei")
        ctx = HiveRecipeContext(
            resolver=projectResolverFor(hive.manager, token_for("jeremie")), recipe="copy"
        )
        config = yaml.safe_load(RECIPE)
        await requireRecipeAccess(config, ctx)
        work = tmp_path / "run"
        work.mkdir()
        with hiveRecipeContext(ctx):
            async with Workflow(config=config, parentDir=work).endPoints() as ends:
                for output in ends.outputs:
                    await output.process(work)
        backend.flush()  # what the backend's timer does next: nothing waits
        info = glyph_info_names(git_file(hive, GLYPH_INFO, ref="work"))
        glyphMap = await fontHandler.getGlyphMap()
        store = GitRepoStore.open(hive.root / "Metrics.git")
        try:
            commits = list(reversed(store.commits_between(base, store.head("work"))))
            zmeiFirst = store.file_sha(commits[0].sha, glyphPath("zmei")) is not None
        finally:
            store.close()
        await hive.manager.aclose()
        return pending, ctx.writes, info, set(glyphMap), commits, zmeiFirst

    pending, writes, info, glyphMap, commits, zmeiFirst = run(go())
    assert GLYPH_INFO in pending
    (write,) = writes
    assert write.commit == commits[-1].sha  # the recipe's, last
    assert len(commits) == 2 and zmeiFirst  # Mei's glyph first, kept in the history
    assert "zmain" in info and "zmain" in glyphMap
    assert "zmei" not in info and "zmei" not in glyphMap  # the recipe's font replaces the branch's


# --------------------------------------------------------------------------------------
# The store
# --------------------------------------------------------------------------------------


def test_make_commit_moves_no_branch_and_fast_forward_checks_the_head(tmp_path):
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    store = GitRepoStore.open(hive.root / "Metrics.git")
    try:
        head = store.head("main")
        commit = store.make_commit({"a.txt": b"a\n"}, parent=head, message="A", author=ME)
        assert store.head("main") == head
        assert store.read_file(commit, "a.txt") == b"a\n"
        other = store.commit({"b.txt": b"b\n"}, branch="main", message="B", author=ME, expected_head=head)
        with pytest.raises(RefMovedError):
            store.fast_forward("main", commit, expected_head=head)
        assert store.head("main") == other
        with pytest.raises(ValueError):
            store.fast_forward("main", commit)  # not a descendant any more
    finally:
        store.close()
    run(hive.manager.aclose())
