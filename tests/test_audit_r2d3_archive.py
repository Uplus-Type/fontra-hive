"""R2D-3 (security audit of R2d, 1 Dec 2026): a branch merged wholly by
partial merges, then deleted, kept nothing. The audit's proof, turned round.

A partial merge is a commit with one parent: no reference keeps the
branch's commits. With nothing left, the branch was judged merged and
deleted without an archive: its commits (10 of 10 in the audit) were no
longer reached by any reference, lost to the next gc and absent from the
backups, and with them the sides left out of the conflicts and the glyphs'
history, authors and dates. Now a branch whose head is not in the default
branch's history is always archived (``archive/<name>``)."""

import pytest

pytest.importorskip("fontra")

from fontra_hive.projectmanager import DEFAULT_BRANCH  # noqa: E402
from r2d_bench import call, cjk_project, only_on, reachable, run, store_of  # noqa: E402
from test_partial_merge import BOLD, MEI, change_glyphs, ideograph, wider  # noqa: E402


def scenario(base, partial: bool):
    manager = cjk_project(base)
    store = store_of(manager)
    try:
        # A conflict: main and the branch both widened ideograph 0's Bold.
        change_glyphs(store, "main", [ideograph(0)], wider(BOLD, 3), MEI)
        branchHead = store.head("cjk")
        branchOnly = only_on(store, "cjk", "main")
    finally:
        store.close()

    async def go():
        seen = await call(manager.mergePreviewHandler, **{"from": "cjk", "units": "0"})
        payload = {"resolveAll": "ours"}  # "Main everywhere"
        if partial:
            payload["selection"] = {"version": 1, "include": [{"type": "everything"}]}
        done = await call(
            manager.mergeHandler,
            method="POST",
            body_=payload,
            **{"from": "cjk", "fromHead": seen["fromHead"], "intoHead": seen["intoHead"]},
        )
        branches = await call(manager.branchesHandler)
        deleted = await call(manager.deleteBranchHandler, method="DELETE", branch="cjk")
        return done, branches, deleted

    done, branches, deleted = run(go())
    manager.historyWork.shutdown()
    store = store_of(manager)
    try:
        seen = reachable(store)
        lost = [c for c in branchOnly if c not in seen]
        archived = store.archived_branches()
    finally:
        store.close()
    listed = next((b for b in branches["branches"] if b["name"] == "cjk"), None)
    return done, listed, deleted, branchHead in seen, len(branchOnly), lost, archived


def test_a_branch_merged_wholly_in_parts_is_archived_when_deleted(tmp_path):
    done, listed, deleted, kept, n, lost, archived = scenario(tmp_path / "partial", True)
    assert done["left"] == 0
    # The page said so before the deletion: merged in part, nothing left.
    assert listed["partlyMerged"] and listed["left"] == 0
    # Merged (nothing of it is left), and kept all the same.
    assert deleted["merged"] is True and deleted["left"] == 0
    assert deleted["archived"] == "archive/cjk"
    assert [a.tag for a in archived] == ["archive/cjk"]
    assert kept and lost == [] and n > 0


def test_a_branch_merged_whole_is_not_archived(tmp_path):
    """The audit's control: a merge commit keeps the branch as its second
    parent; nothing to archive."""
    done, _, deleted, kept, _, lost, archived = scenario(tmp_path / "whole", False)
    assert deleted["merged"] is True and deleted["archived"] is None
    assert kept and lost == [] and archived == []
    assert DEFAULT_BRANCH == "main"
