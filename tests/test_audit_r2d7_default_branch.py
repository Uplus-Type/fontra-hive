"""R2D-7 (security audit of R2d, 1 Dec 2026, plausible): an open editor kept
the name of the default branch it had when it opened.

``_openFontHandler`` gave ``branchRefusalFor`` the default branch of the
moment the handler opened, and the handler is shared while a connection
stays open: when an admin made ``release`` the default branch, ``release``
stayed an ordinary branch in the open editor (designers without
``editdefault`` kept writing it) and ``main`` stayed protected. Now
``branchRefusalFor`` reads the default branch from the connection's access
at each edit (hive-api's answer, kept in its cache and refreshed; in
hive-dev the development file's ``projects.<name>.defaultBranch``).

The test the audit proposes: a handler open on ``release``, the default
branch of the development server changed, then ``editFinal`` of a designer
without ``editdefault`` refused."""

import copy
import json

import pytest

pytest.importorskip("fontra")


from fontra_hive.access import DevDirectory  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402
from r2c_bench import connection, make_manager, store_of  # noqa: E402
from test_branch_access import USERS, glyph_edit  # noqa: E402

from conftest import run  # noqa: E402


def users(defaultBranch=None):
    data = copy.deepcopy(USERS)
    data["projects"]["Mutator"]["writers"] = {"editdefault": "managers"}
    if defaultBranch:
        data["projects"]["Mutator"]["defaultBranch"] = defaultBranch
    return data


async def edit(handler, who, value):
    change = await glyph_edit(handler, who, value)
    await handler.editFinal(change, {}, "edit", False, connection=who)


def set_default(manager, branch):
    directory = manager.directory
    data = json.loads(directory.path.read_text())
    data["projects"]["Mutator"]["defaultBranch"] = branch
    directory.path.write_text(json.dumps(data), encoding="utf-8")
    directory._mtime = None  # the same second: read it again


@pytest.fixture
def manager(tmp_path, fixture_fontra):
    manager = make_manager(tmp_path, fixture_fontra, users=users())
    store = store_of(manager)
    try:
        store.create_branch("release", store.head("main"))
    finally:
        store.close()
    return manager


def test_an_open_editor_follows_a_new_default_branch(manager):
    async def go():
        release = await manager.getRemoteSubject("Mutator@release", "hive-user:fabio", False)
        main = await manager.getRemoteSubject("Mutator", "hive-user:fabio", False)
        fabio = connection("fabio")
        # release is an ordinary branch: Fabio (designer) writes it; main is
        # kept to managers.
        await edit(release, fabio, 610)
        with pytest.raises(ReadOnlyError, match="main is protected"):
            await edit(main, fabio, 610)
        # An admin makes release the default branch, both editors open.
        set_default(manager, "release")
        with pytest.raises(ReadOnlyError) as refused:
            await edit(release, fabio, 620)
        assert str(refused.value) == "release is protected on this project. Work on a branch."
        assert await release.isReadOnly(connection=fabio) is True
        # main is an ordinary branch now.
        await edit(main, fabio, 630)
        assert await main.isReadOnly(connection=fabio) is False
        # A manager still writes release.
        mei = connection("mei")
        await edit(release, mei, 640)
        await release.finishWriting()
        await main.finishWriting()
        await manager.aclose()

    run(go())


def test_the_access_says_the_default_branch(tmp_path):
    path = tmp_path / "users.json"
    path.write_text(json.dumps(users("release")), encoding="utf-8")
    directory = DevDirectory(path)
    assert directory.access("fabio", "Mutator").defaultBranch == "release"
    path.write_text(json.dumps(users()), encoding="utf-8")
    directory._mtime = None
    assert directory.access("fabio", "Mutator").defaultBranch is None


def test_hive_api_s_access_carries_it():
    from fontra_hive.hiveapi import HiveApi

    api = HiveApi.__new__(HiveApi)
    api._users, api._access = {}, {}

    async def get(path, **params):
        return {
            "user": {"username": "fabio", "name": "Fabio"},
            "role": "designer",
            "capabilities": ["read", "edit"],
            "writeDomains": ["editdefault"],
            "repo": "x.git",
            "defaultBranch": "release",
            "id": "org/Mutator",
        }

    api._get = get
    result = run(api._fetchAccess("uid-1", "org/Mutator"))
    assert result.access.defaultBranch == "release"
    assert result.defaultBranch == "release"
