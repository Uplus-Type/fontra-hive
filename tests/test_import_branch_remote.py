"""D10 of the Glyphs export (G2, session 4): a project that follows a Git
repository has no *Import into a new branch…*: ``can.import`` is false in
the Branches menu, and the import route (and its check) refuse with the
same words, before the upload is read. Other projects keep it. hive-api is
a fake; the repository, a local one."""

import asyncio
import json
from unittest import mock

import pytest

pytest.importorskip("aiohttp.test_utils")
from aiohttp import web  # noqa: E402
from aiohttp.test_utils import make_mocked_request  # noqa: E402
from conftest import FIXTURE  # noqa: E402

from fontra_hive.access import CAPABILITIES, Access, HiveUser  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.hiveapi import HiveApiUnavailable, ProjectAccess  # noqa: E402
from fontra_hive.hivemanager import FOLLOWS_REPOSITORY, HiveProjectManager  # noqa: E402
from fontra_hive.remotesync import RemoteNotUsable  # noqa: E402

PROJECT = "uplustype/Mutator"
ADMIN = HiveUser("jeremie", "Jérémie Hornus", "j@example.com", "uid-1")


class FakeApi:
    """hive-api: the project's repository (``remote``: None for none), and
    the imports a day (never refused here)."""

    def __init__(self, remote=None):
        self.remote_info = remote
        self.not_usable = None
        self.down = False
        self.asked = []

    async def remote(self, project):
        self.asked.append(project)
        if self.down:
            raise HiveApiUnavailable("down")
        if self.not_usable:
            raise RemoteNotUsable(self.not_usable)
        return self.remote_info

    async def importStarted(self, uid, project, *, check=False):
        return None

    async def aclose(self):
        pass


REPOSITORY = {"provider": "github", "url": "https://github.com/o/r", "branch": "main"}


def make(tmp_path, remote=None, role="admin"):
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "abc.git")
    store.import_directory(FIXTURE, message="Import", author=Signature("A", "a@hive"))
    store.close()
    api = FakeApi(remote)
    manager = HiveProjectManager(root, api=api, proxy=False)
    manager.role = role

    async def projectAccess(request, name):
        return ProjectAccess(Access(ADMIN, manager.role, CAPABILITIES[manager.role]), "abc.git", "main", PROJECT)

    manager._projectAccess = projectAccess
    return manager, api


def request(path, query=""):
    return make_mocked_request(
        "GET", f"/api/hive/projects/{PROJECT}/{path}" + (f"?{query}" if query else ""),
        match_info={"name": PROJECT},
    )


def run(coroutine):
    async def go():
        try:
            return await coroutine
        except web.HTTPException as error:
            return error

    return asyncio.run(go())


def can_import(manager):
    response = run(manager.branchesHandler(request("branches")))
    assert response.status == 200, response.text
    return json.loads(response.text)["can"]["import"]


def test_a_project_without_repository_keeps_the_import_into_a_branch(tmp_path):
    manager, api = make(tmp_path)
    assert can_import(manager) is True
    assert run(manager.importCheckHandler(request("import/check", "branch=production"))).status == 200


def test_a_project_that_follows_a_repository_has_no_import_into_a_branch(tmp_path):
    manager, api = make(tmp_path, remote=REPOSITORY)
    assert can_import(manager) is False
    # The route says why, before anything of the upload is read.
    manager._import = mock.AsyncMock()
    refused = run(manager.importHandler(request("import", "branch=production")))
    assert refused.status == 403
    assert refused.text == FOLLOWS_REPOSITORY
    manager._import.assert_not_called()
    assert manager._importing == set()
    checked = run(manager.importCheckHandler(request("import/check", "branch=production")))
    assert (checked.status, checked.text) == (403, FOLLOWS_REPOSITORY)
    # Replacing the font (no branch) is not this rule's business.
    assert run(manager.importCheckHandler(request("import/check"))).status == 200


def test_a_repository_that_cannot_be_used_still_counts(tmp_path):
    manager, api = make(tmp_path, remote=REPOSITORY)
    api.not_usable = "The GitHub app was uninstalled."
    assert can_import(manager) is False
    assert run(manager.importCheckHandler(request("import/check", "branch=x"))).status == 403


def test_hive_api_down_offers_nothing_and_refuses(tmp_path):
    manager, api = make(tmp_path)
    api.down = True
    assert can_import(manager) is False
    assert run(manager.importCheckHandler(request("import/check", "branch=x"))).status == 503


def test_who_may_not_import_is_not_asked_about_the_repository(tmp_path):
    manager, api = make(tmp_path, role="designer")
    assert can_import(manager) is False
    assert api.asked == []
