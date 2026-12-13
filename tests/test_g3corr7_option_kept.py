"""Lot g3-corr7, G3R4-1 (``claude/audit-securite-2026-12-13-g3-reverification-4.md``):
the option GlyphsApp-compatible (``com.fontrahive.glyphsappCompatible``) is
written only by an admin's ``PUT`` and by the import that makes a project.
Wherever Hive writes ``font-data.json`` outside the editor, the file written
keeps the key as the target has it, presence included
(:func:`fontra_hive.glyphscompat.kept_as_head`, :func:`~fontra_hive.glyphscompat.as_target`):

- a recipe's ``hive-write`` (the domains are still those of the recipe's
  font as it is: a font that carries another option is a change of *Font
  settings*, as before);
- a whole merge, never a fast-forward that would bring another option;
- a merge of a part: the key is never a unit of the catalog, the previews
  never list it;
- the pull of the remote repository: ``upstream/…`` carries the option as
  the project's default branch has it.

People: jeremie (admin), ana (designer), mei (manager), as in
test_g3s5b_nothing_written. No client's name."""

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
from conftest import FIXTURE, files_of, run  # noqa: E402
from fontra_hive import glyphscompat as gc  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import DEV_USER_COOKIE  # noqa: E402
from r2c_bench import body, request  # noqa: E402

GIT_CLIENT = Signature("A git client", "git@example.com")
KEY_UNIT = ["fontData", "customData", gc.KEY]


# --- helpers ---------------------------------------------------------------------------


def project(tmp_path, branches, writers=None):
    """nw.project, with the project's ``writers`` setting (None: the default)."""
    if writers is None:
        return nw.project(tmp_path, branches)
    saved = nw.USERS
    users = json.loads(json.dumps(saved))
    users["projects"]["Mutator"]["writers"] = writers
    nw.USERS = users
    try:
        return nw.project(tmp_path, branches)
    finally:
        nw.USERS = saved


def store(manager):
    return GitRepoStore.open(manager.rootPath / "Mutator.git")


def kept(manager, branch):
    s = store(manager)
    try:
        return gc.kept_at(s, s.head(branch))
    finally:
        s.close()


def font_info(manager, branch):
    s = store(manager)
    try:
        return json.loads(s.read_file(s.head(branch), gc.FONT_DATA)).get("fontInfo", {})
    finally:
        s.close()


def head(manager, branch):
    s = store(manager)
    try:
        return s.head(branch)
    finally:
        s.close()


def write_font_data(manager, branch, option="keep", familyName=None):
    """A commit on ``branch`` written outside Hive (a git client): the option
    set to ``option`` (None: taken out; "keep": untouched), and the family
    name when given."""
    s = store(manager)
    try:
        sha = s.head(branch)
        data = s.read_file(sha, gc.FONT_DATA)
        if option != "keep":
            data = gc.font_data_with(data, option)
        if familyName is not None:
            font = json.loads(data)
            font.setdefault("fontInfo", {})["familyName"] = familyName
            data = gc._serialize(font)
        s.commit({gc.FONT_DATA: data}, branch=branch, message="Font data from a git client",
                 author=GIT_CLIENT, expected_head=sha)
    finally:
        s.close()


async def put(manager, user, on):
    req = make_mocked_request(
        "PUT",
        "/api/hive/projects/Mutator/glyphsapp-compatible",
        headers={"Cookie": f"{DEV_USER_COOKIE}={user}"},
        match_info={"name": "Mutator"},
    )

    async def as_json(*a, **k):
        return {"on": on}

    req.json = as_json
    response = await manager.glyphsCompatibleHandler(req)
    return response.status, json.loads(response.body)


async def merge(manager, user, source, into="main", selection=None):
    payload = {} if selection is None else {"selection": selection}
    try:
        response = await manager.mergeHandler(
            request("Mutator", user, method="POST", body=payload, **{"from": source, "into": into})
        )
    except web.HTTPException as error:
        return error.status, error.text
    return response.status, await body(response)


async def preview(manager, user, source, into="main"):
    response = await manager.mergePreviewHandler(
        request("Mutator", user, **{"from": source, "into": into})
    )
    return await body(response)


RECIPE = """
steps:
- input: hive-read
  project: Mutator
  ref: {ref}
- output: hive-write
  project: Mutator
  branch: {branch}
  message: Recipe
"""


# --- the module ------------------------------------------------------------------------


def test_as_target_and_kept_as_head():
    on = gc.font_data_with(b'{"fontInfo": {"familyName": "F"}}', True)
    off = gc.font_data_with(on, False)
    none = gc.font_data_with(on, None)
    assert gc.as_target(on, off) == off and gc.as_target(on, none) == none
    assert gc.as_target(none, on) == on
    assert gc.as_target(on, on) is on  # the same bytes when nothing changes
    assert gc.as_target(None, on) is None
    assert gc.as_target(b"not json", on) == b"not json"
    # kept_as_head: a font-data.json that becomes the head's is left out.
    assert gc.kept_as_head({gc.FONT_DATA: on, "x": b"1"}, off) == {"x": b"1"}
    changed = gc.font_data_with(gc.font_data_with(b'{"fontInfo": {"familyName": "G"}}', None), True)
    out = gc.kept_as_head({gc.FONT_DATA: changed}, off)
    assert gc.kept(gc.custom_data_of(out[gc.FONT_DATA])) is False
    assert json.loads(out[gc.FONT_DATA])["fontInfo"]["familyName"] == "G"
    assert gc.kept_as_head({gc.FONT_DATA: None}, off) == {gc.FONT_DATA: None}


# --- hive-write --------------------------------------------------------------------------


def test_a_recipe_keeps_the_option_of_the_branch_it_writes(tmp_path):
    """A project from before, from a .glyphs; the admin turns the option off.
    Ana (designer, Font settings open by default) writes, by a recipe, the
    version from before the PUT into w: w keeps off. Mei (manager) writes
    into w2 a version a git client changed (option on, another family
    name): the family name is written, the option stays off."""
    from test_audit_r2c_domains import run_recipe

    manager = project(tmp_path / "p", {"main": nw.glyphs_package(tmp_path), "x": "main"})
    before = head(manager, "main")
    found = {}

    async def go():
        found["put"] = await put(manager, "jeremie", False)
        write_font_data(manager, "x", True, familyName="From a git client")
        await run_recipe(manager, tmp_path, "ana", RECIPE.format(ref=before, branch="w"), "r1")
        await run_recipe(manager, tmp_path, "mei", RECIPE.format(ref=head(manager, "x"), branch="w2"), "r2")
        found["w"] = await nw.read_everywhere(manager, "w", "ana")
        found["w2"] = await nw.read_everywhere(manager, "w2", "ana")
        await manager.aclose()

    run(go())
    assert found["put"][0] == 200
    assert kept(manager, "w") is False and kept(manager, "w2") is False
    off = {"server": False, "access": False, "route": False, "view": False}
    assert found["w"] == off and found["w2"] == off
    assert font_info(manager, "w2")["familyName"] == "From a git client"
    # Nothing of the option in w's history: the recipe wrote no font-data.json.
    s = store(manager)
    try:
        assert s.read_file(s.head("w"), gc.FONT_DATA) == s.read_file(s.head("main"), gc.FONT_DATA)
    finally:
        s.close()


def test_a_recipe_without_the_key_into_a_branch_that_keeps_it(tmp_path, fixture_fontra):
    """The other way: a branch that keeps the option (on), a recipe's font
    without the key (a version from before): the key stays, on."""
    from test_audit_r2c_domains import run_recipe

    manager = project(tmp_path / "p", {"main": nw.plain_package(tmp_path, fixture_fontra)})
    before = head(manager, "main")

    async def go():
        assert (await put(manager, "jeremie", True))[0] == 200
        await run_recipe(manager, tmp_path, "mei", RECIPE.format(ref=before, branch="w"), "r3")
        await manager.aclose()

    run(go())
    assert kept(manager, "w") is True


# --- merges ----------------------------------------------------------------------------


def option_project(tmp_path, fixture_fontra):
    """A project from a UFO, turned off by the admin; the branch b, where a
    git client turned it on and changed the family name; d, a branch of
    main."""
    manager = project(tmp_path / "p", {"main": nw.plain_package(tmp_path, fixture_fontra),
                                       "b": "main", "d": "main"})

    async def go():
        assert (await put(manager, "jeremie", False))[0] == 200

    run(go())
    write_font_data(manager, "b", True, familyName="Changed on b")
    return manager


def test_a_whole_merge_keeps_the_option_of_its_target(tmp_path, fixture_fontra):
    """Mei merges b into d (a fast-forward otherwise) and into main: the
    family name comes, the option stays off; no fast-forward."""
    manager = option_project(tmp_path, fixture_fontra)
    found = {}

    async def go():
        found["d"] = await merge(manager, "mei", "b", into="d")
        found["main"] = await merge(manager, "mei", "b")
        await manager.aclose()

    run(go())
    assert found["d"][0] == 200 and found["d"][1]["fastForward"] is False, found["d"]
    assert found["main"][0] == 200, found["main"]
    for branch in ("d", "main"):
        assert kept(manager, branch) is False, branch
        assert font_info(manager, branch)["familyName"] == "Changed on b", branch


def test_a_fast_forward_stays_when_the_option_is_the_same(tmp_path, fixture_fontra):
    """Control: b changed nothing of the option; merging it into d is still a
    fast-forward."""
    manager = project(tmp_path / "p", {"main": nw.plain_package(tmp_path, fixture_fontra),
                                       "b": "main", "d": "main"})
    write_font_data(manager, "b", familyName="Changed on b")

    async def go():
        found = await merge(manager, "mei", "b", into="d")
        await manager.aclose()
        return found

    status, answer = run(go())
    assert status == 200 and answer["fastForward"] is True
    assert head(manager, "d") == head(manager, "b")


def test_the_key_is_no_unit_of_a_merge_and_no_change_of_a_preview(tmp_path, fixture_fontra):
    """The preview of b into main: the catalog has the family name, never the
    key. A selective merge of the area Font info brings the family name,
    not the option. A branch that differs by the option alone: nothing to
    take, nothing listed."""
    manager = option_project(tmp_path, fixture_fontra)
    found = {}

    async def go():
        seen = await preview(manager, "mei", "b")
        found["units"] = [u["key"] for u in seen["catalog"]["units"]]
        found["merge"] = await merge(manager, "mei", "b",
                                     selection={"version": 1, "include": [{"type": "area", "area": "fontInfo"}]})
        # c: the option alone, by a git client.
        s = store(manager)
        try:
            s.create_branch("c", "main")
        finally:
            s.close()
        write_font_data(manager, "c", True)
        seen = await preview(manager, "mei", "c")
        found["c units"] = [u["key"] for u in seen["catalog"]["units"]]
        found["c files"] = seen["changes"]["files"]
        found["c selective"] = await merge(manager, "mei", "c",
                                           selection={"version": 1, "include": [{"type": "area", "area": "fontInfo"}]})
        found["c whole"] = await merge(manager, "mei", "c")
        await manager.aclose()

    run(go())
    assert ["fontData", "fontInfo"] in found["units"], found["units"]
    assert KEY_UNIT not in found["units"]
    assert found["merge"][0] == 200, found["merge"]
    assert kept(manager, "main") is False
    assert font_info(manager, "main")["familyName"] == "Changed on b"
    assert found["c units"] == [] and gc.FONT_DATA not in found["c files"], found
    assert found["c selective"][0] == 409, found["c selective"]
    assert kept(manager, "main") is False  # the whole merge too
    assert found["c whole"][0] in (200, 409), found["c whole"]


# --- the pull of the remote repository -------------------------------------------------


def remote_with_option(tmp_path, value):
    """A bare repository standing for GitHub: the fixture font, its option
    ``value`` (written by a git client)."""
    files = {f"Font.fontra/{p}": data for p, data in files_of(FIXTURE).items()}
    path = "Font.fontra/" + gc.FONT_DATA
    files[path] = gc.font_data_with(files[path], value)
    s = GitRepoStore.create(tmp_path / "remote.git")
    s.commit(files, message="Initial commit", author=GIT_CLIENT)
    return s


@pytest.mark.parametrize("default", [None, False], ids=["project-without-the-key", "project-off"])
def test_the_pull_keeps_the_option_of_the_default_branch(tmp_path, default):
    """The remote's font is on; the project's default branch keeps none, or
    off. upstream/main has what the default branch has, presence included;
    merging it changes nothing of the option."""
    from fontra_hive import remote as hive_remote

    s = GitRepoStore.create(tmp_path / "project.git")
    try:
        package = nw.keyless(FIXTURE, tmp_path / "pkg")
        if default is not None:
            gc.stamp_package(package, default)
        s.import_directory(package, message="Import", author=GIT_CLIENT)
        remote_store = remote_with_option(tmp_path, True)
        remote = hive_remote.Remote(str(remote_store.path), path="Font.fontra")
        result = hive_remote.pull(s, remote, allow_local=True)
        assert result.commit is not None
        assert gc.kept_at(s, s.head("upstream/main")) == default
        # A second commit of the remote, the option off now: still the project's.
        sha = remote_store.head("main")
        data = remote_store.read_file(sha, "Font.fontra/" + gc.FONT_DATA)
        remote_store.commit({"Font.fontra/" + gc.FONT_DATA: gc.font_data_with(data, False)},
                            message="Off", author=GIT_CLIENT, expected_head=sha)
        hive_remote.pull(s, remote, allow_local=True)
        assert gc.kept_at(s, s.head("upstream/main")) == default
        remote_store.close()
    finally:
        s.close()
