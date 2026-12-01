"""R2D-8 (security audit of R2d, 1 Dec 2026, plausible): the maker of a
branch and its list were usernames, which are freed.

hive-api frees a username when its account is deleted: someone else could
take "ana", be given a designer's role, and write Ana's kept branches,
change their list and delete them. Now a branch's information keeps the
stable id of each account (hive-api's ``uid``) beside its name (``uids``),
and the guard compares both. A branch written before keeps working as
before, and its accounts are completed at the next write (its list, a
merge by one of its people).

The test the audit proposes: a branch kept to "ana" (uid A), a person
"ana" of uid B on the project: refused."""

import copy

import pytest

pytest.importorskip("fontra")

from aiohttp import web  # noqa: E402

from fontra_hive.branchaccess import isMaker, isNamed, withUids  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402
from r2c_bench import body, connection, make_manager, request, store_of  # noqa: E402
from test_branch_access import ANAS, BRANCH, USERS, glyph_edit  # noqa: E402

from conftest import run  # noqa: E402


def users(anaUid="B"):
    data = copy.deepcopy(USERS)
    for name in data["users"]:
        data["users"][name]["uid"] = f"uid-{name}"
    data["users"]["ana"]["uid"] = anaUid
    return data


def put_writers(who, writers):
    return request("Mutator", who, method="PUT", body={"writers": writers}, branch=BRANCH)


def kept_branch(manager, uids):
    store = store_of(manager)
    try:
        head = store.head("main")
        store.create_branch(BRANCH, head)
        info = {
            "createdBy": "ana",
            "createdByName": "Ana López",
            "from": "main",
            "base": head,
            "writers": ["ana"],
        }
        if uids is not None:
            info["uids"] = uids
        store.set_branch_info(BRANCH, info)
    finally:
        store.close()


@pytest.fixture
def manager(tmp_path, fixture_fontra):
    # The "ana" on the project now is account B; the branch was made by A.
    manager = make_manager(tmp_path, fixture_fontra, users=users("B"))
    kept_branch(manager, {"ana": "A"})
    return manager


def test_another_account_with_the_same_username_is_refused(manager):
    async def go():
        try:
            await manager.deleteBranchHandler(
                request("Mutator", "ana", method="DELETE", branch=BRANCH)
            )
        except web.HTTPForbidden as error:
            said = error.text
        handler = await manager.getRemoteSubject(f"Mutator@{BRANCH}", "hive-user:ana", False)
        ana = connection("ana")
        assert await handler.isReadOnly(connection=ana) is True
        with pytest.raises(ReadOnlyError) as refused:
            change = await glyph_edit(handler, ana)
            await handler.editFinal(change, {}, "edit", False, connection=ana)
        assert str(refused.value) == ANAS
        # Nor its list, nor deleting it.
        with pytest.raises(web.HTTPForbidden):
            await manager.branchWritersHandler(
                put_writers("ana", ["ana", "leo"])
            )
        await handler.finishWriting()
        await manager.aclose()
        return said

    said = run(go())
    assert said == "Only managers, admins and whoever made a branch can delete it."


def test_the_same_account_writes_as_before(tmp_path, fixture_fontra):
    manager = make_manager(tmp_path, fixture_fontra, users=users("A"))
    kept_branch(manager, {"ana": "A"})

    async def go():
        handler = await manager.getRemoteSubject(f"Mutator@{BRANCH}", "hive-user:ana", False)
        ana = connection("ana")
        assert await handler.isReadOnly(connection=ana) is False
        change = await glyph_edit(handler, ana)
        await handler.editFinal(change, {}, "edit", False, connection=ana)
        await handler.finishWriting()
        await manager.aclose()

    run(go())


def test_a_branch_without_accounts_is_read_as_before_then_completed(tmp_path, fixture_fontra):
    manager = make_manager(tmp_path, fixture_fontra, users=users("A"))
    kept_branch(manager, None)

    async def go():
        handler = await manager.getRemoteSubject(f"Mutator@{BRANCH}", "hive-user:ana", False)
        assert await handler.isReadOnly(connection=connection("ana")) is False
        await manager.aclose()
        # Mei (manager) adds Leo: the accounts are completed from the
        # project's people.
        return await body(
            await manager.branchWritersHandler(
                put_writers("mei", ["ana", "leo"])
            )
        )

    answer = run(go())
    store = store_of(manager)
    try:
        info = store.branch_info()[BRANCH]
    finally:
        store.close()
    assert [w["username"] for w in answer["writers"]] == ["ana", "leo"]
    assert info["uids"] == {"ana": "A", "leo": "uid-leo"}


def test_a_new_branch_keeps_its_makers_account(tmp_path, fixture_fontra):
    manager = make_manager(tmp_path, fixture_fontra, users=users("A"))

    async def go():
        return await body(
            await manager.createBranchHandler(
                request("Mutator", "ana", method="POST", name="ana/new")
            )
        )

    run(go())
    store = store_of(manager)
    try:
        info = store.branch_info()["ana/new"]
    finally:
        store.close()
    assert info["createdBy"] == "ana" and info["uids"] == {"ana": "A"}


def test_the_guard_compares_both():
    from fontra_hive.access import Access, HiveUser

    def access(uid):
        return Access(HiveUser("ana", "Ana", "", uid=uid), "designer", frozenset({"edit"}))

    info = {"createdBy": "ana", "writers": ["ana"], "uids": {"ana": "A"}}
    assert isNamed(access("A"), info, "ana") and isMaker(access("A"), info)
    assert not isNamed(access("B"), info, "ana") and not isMaker(access("B"), info)
    assert not isNamed(access(""), info, "ana")
    # Not known: the username, as before.
    assert isMaker(access("B"), {"createdBy": "ana"})
    # The maker's account is never replaced; a writer chosen again is.
    done = withUids(
        {
            "createdBy": "ana",
            "writers": ["ana", "leo"],
            "uids": {"ana": "A", "leo": "L1", "gone": "G"},
        },
        {"ana": "B", "leo": "L2"},
        chosen=["ana", "leo"],
    )
    assert done["uids"] == {"ana": "A", "leo": "L2"}
