"""Lot g3-corr7, note of § 4 of g3-reverif4: ``_glyphsCompatibleOfView`` (the
option of the branch a view page opens) is None when the branch is not
there or cannot be read, no longer True. Font info then opens as for a
project without the option: read-only for a designer without *Font
settings*. The server checks each edit anyway. No client's name."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import make_mocked_request  # noqa: E402

import test_g3s5b_nothing_written as nw  # noqa: E402
from conftest import run  # noqa: E402
from fontra_hive.projectmanager import DEV_USER_COOKIE  # noqa: E402


def manager_with_closed_font_settings(tmp_path, package):
    saved = nw.USERS
    users = json.loads(json.dumps(saved))
    users["projects"]["Mutator"]["writers"] = {"fontsettings": "managers"}
    nw.USERS = users
    try:
        return nw.project(tmp_path, {"main": package, "draft": "main"})
    finally:
        nw.USERS = saved


def page(user, identifier, name="Mutator"):
    return make_mocked_request(
        "GET", f"/fontinfo.html?project={identifier}", headers={"Cookie": f"{DEV_USER_COOKIE}={user}"}
    )


async def opens(manager, user, identifier):
    try:
        await manager.viewHandler(page(user, identifier), view="fontinfo")
    except web.HTTPFound as moved:
        return moved.location
    except web.HTTPNotFound:
        return "page"  # no Fontra client built here: not redirected
    return "page"


def test_the_view_says_none_for_a_branch_not_there(tmp_path):
    """A project from a .glyphs (on). The branch: there, on; not there,
    None; a project not there, None. Ana (designer, no Font settings):
    Font info opens as it should on main, read-only on a branch not there."""
    manager = manager_with_closed_font_settings(tmp_path, nw.glyphs_package(tmp_path))
    found = {}

    async def go():
        for identifier in ("Mutator", "Mutator@draft", "Mutator@gone", "Mutator@"):
            found[identifier] = await manager._glyphsCompatibleOfView(page("ana", identifier), "Mutator")
        found["other project"] = await manager._glyphsCompatibleOfView(page("ana", "Nothing"), "Nothing")
        found["opens main"] = await opens(manager, "ana", "Mutator")
        found["opens gone"] = await opens(manager, "ana", "Mutator@gone")
        await manager.aclose()

    run(go())
    assert found["Mutator"] is True and found["Mutator@draft"] is True
    assert found["Mutator@gone"] is None and found["other project"] is None
    assert found["Mutator@"] is True  # no branch named: the default branch
    assert found["opens main"] == "page"
    assert "read-only=true" in found["opens gone"], found["opens gone"]
