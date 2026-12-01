"""RV-R2D-4 (R2d's re-check, 1 Dec 2026): restoring an archive compared the
username of whoever deleted the branch, not the account: a new account
with that username restored it. Now the archive keeps the account
(``Hive-Deleted-By-Uid``) and the restoration compares both; an archive
made before uses the account the branch's information knew."""

from __future__ import annotations

import pytest

pytest.importorskip("fontra")

from aiohttp import web  # noqa: E402

from conftest import run  # noqa: E402
from r2c_bench import make_manager, store_of  # noqa: E402
from r2d_bench import call  # noqa: E402
from test_partial_merge import ANA  # noqa: E402


def account_manager(tmp_path, fixture_fontra, anaUid):
    from test_audit_r2d8_accounts import users

    return make_manager(tmp_path, fixture_fontra, users=users(anaUid))


def archive(manager, *, uid=None, info_uids=None, branch="ana-sketches"):
    store = store_of(manager)
    try:
        head = store.head("main")
        store.create_branch(branch, head)
        info = {"createdBy": "leo", "from": "main", "base": head, "writers": ["leo"]}
        if info_uids is not None:
            info["uids"] = info_uids
        store.set_branch_info(branch, info)
        store.commit({"notes/sketch.txt": b"A sketch\n"}, branch=branch, message="A sketch", author=ANA)
        tag = store.archive_branch(branch, deleted_by="ana", deleted_by_uid=uid)
        store.delete_branch(branch, "main")
        store.set_branch_info(branch, None)
        return tag
    finally:
        store.close()


def restore(manager, tag):
    async def go():
        try:
            await call(manager.restoreBranchHandler, who="ana", method="POST", tag=tag)
            return 200
        except web.HTTPException as error:
            return error.status

    return run(go())


def test_rv_r2d4_the_archive_keeps_the_deleters_account(tmp_path, fixture_fontra):
    manager = account_manager(tmp_path, fixture_fontra, "A")
    tag = archive(manager, uid="A")
    store = store_of(manager)
    try:
        found = [a for a in store.archived_branches() if a.tag == tag][0]
    finally:
        store.close()
    assert (found.deletedByUsername, found.deletedByUid) == ("ana", "A")
    assert restore(manager, tag) == 200


def test_rv_r2d4_a_successor_to_the_username_does_not_restore(tmp_path, fixture_fontra):
    """Ana (account A) deleted the branch; "ana" is now account B: 403.
    An archive made before (no account in it) uses the account the
    branch's information knew; with neither, the username, as before."""
    manager = account_manager(tmp_path, fixture_fontra, "B")
    assert restore(manager, archive(manager, uid="A", branch="b1")) == 403
    assert restore(manager, archive(manager, info_uids={"ana": "A"}, branch="b2")) == 403
    assert restore(manager, archive(manager, branch="b3")) == 200


def test_rv_r2d4_the_route_writes_the_account(tmp_path, fixture_fontra):
    manager = account_manager(tmp_path, fixture_fontra, "A")
    store = store_of(manager)
    try:
        head = store.head("main")
        store.create_branch("ana/notes", head)
        store.set_branch_info("ana/notes", {"createdBy": "ana", "uids": {"ana": "A"}})
        store.commit({"notes/a.txt": b"a\n"}, branch="ana/notes", message="a", author=ANA)
    finally:
        store.close()
    deleted = run(call(manager.deleteBranchHandler, who="ana", method="DELETE", branch="ana/notes"))
    store = store_of(manager)
    try:
        found = [a for a in store.archived_branches() if a.tag == deleted["archived"]][0]
    finally:
        store.close()
    assert found.deletedByUid == "A"


