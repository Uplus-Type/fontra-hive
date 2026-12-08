"""G3 session 2: someone who is not a member of a project, opening one of
its pages (the editor, Font info…), reads "You don't have access to this
project", not Fontra's "The connection to the server closed unexpectedly"
(the server closed the editor's connection without a word). The same page
for a project that does not exist; a member gets Fontra's page; hive-api
down is said as such."""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import types

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from aiohttp import web  # noqa: E402
from final_g2_bench import USERS, make_hive, run  # noqa: E402

from fontra_hive import projectmanager as pm  # noqa: E402
from fontra_hive.access import DevDirectory  # noqa: E402
from test_metrics_keys import write_package  # noqa: E402


def hive_with_an_outsider(tmp_path):
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    users = json.loads(json.dumps(USERS))
    users["users"]["zoe"] = {"name": "Zoé Outsider"}  # in no organization, on no project
    path = tmp_path / "users-with-zoe.json"
    path.write_text(json.dumps(users), encoding="utf-8")
    hive.manager.directory = DevDirectory(path)
    return hive


def page(user, view="editor", **query):
    return types.SimpleNamespace(
        match_info={},
        query=query,
        cookies={pm.DEV_USER_COOKIE: user},
        headers={},
        host="localhost:8000",
        path_qs=f"/{view}.html",
        rel_url=None,
    )


def open_view(hive, user, view="editor", **query):
    async def go():
        try:
            response = await hive.manager.viewHandler(page(user, view, **query), view=view)
        except web.HTTPException as error:
            response = error
        await hive.manager.aclose()
        return response

    return run(go())


@pytest.mark.parametrize("view", ["editor", "fontinfo"])
def test_a_non_member_reads_that_they_have_no_access(tmp_path, view):
    hive = hive_with_an_outsider(tmp_path)
    response = open_view(hive, "zoe", view, project="Metrics")
    assert response.status == 403
    assert pm.NO_ACCESS in response.text
    assert response.headers["Cache-Control"] == "no-cache"


def test_a_branch_of_the_project_too(tmp_path):
    hive = hive_with_an_outsider(tmp_path)
    response = open_view(hive, "zoe", project="Metrics@work")
    assert response.status == 403 and pm.NO_ACCESS in response.text


def test_a_project_that_does_not_exist_gets_the_same_page(tmp_path):
    hive = hive_with_an_outsider(tmp_path)
    absent = open_view(hive, "jeremie", project="Nowhere")
    (tmp_path / "b").mkdir()
    outsider = open_view(hive_with_an_outsider(tmp_path / "b"), "zoe", project="Metrics")
    assert absent.status == outsider.status == 403
    assert absent.text == outsider.text


@pytest.mark.parametrize("user", ["jeremie", "rita", "mei"])
def test_a_member_gets_fontras_page(tmp_path, user):
    hive = hive_with_an_outsider(tmp_path)
    response = open_view(hive, user, project="Metrics")
    assert response.status == 200
    assert pm.NO_ACCESS not in response.text


def test_a_page_without_a_project_is_as_it_was(tmp_path):
    hive = hive_with_an_outsider(tmp_path)
    response = open_view(hive, "zoe", "applicationsettings")
    assert response.status == 200


def test_signed_out_still_goes_to_sign_in(tmp_path):
    hive = hive_with_an_outsider(tmp_path)
    response = open_view(hive, "nobody", project="Metrics")
    assert response.status == 302 and response.location.startswith("/?ref=")


def test_hive_api_down_is_not_said_as_a_refusal():
    """The production manager: hive-api down is a 503, not 'no access'."""
    from fontra_hive.hivemanager import HiveProjectManager

    async def projectAccess(self, request, name):
        raise web.HTTPServiceUnavailable(text="The accounts service does not answer.")

    async def notMember(self, request, name):
        raise web.HTTPNotFound()

    manager = types.SimpleNamespace()

    async def go(fake):
        manager._projectAccess = types.MethodType(fake, manager)
        return await HiveProjectManager._mayOpen(manager, None, "Metrics")

    with pytest.raises(web.HTTPServiceUnavailable):
        asyncio.run(go(projectAccess))
    assert asyncio.run(go(notMember)) is False
