"""Lot g3-s5, point 1: the option GlyphsApp-compatible, kept in the font's
custom data (``com.fontrahive.glyphsappCompatible``, Jérémie's decisions of
13 December 2026, ``claude/brief-g3-creer-depuis-hive.md`` § 3):

- off by default; on for a project made by the import of a ``.glyphs``; an
  import into a project (a new branch, the default branch) keeps the
  project's;
- set once at the first loading of a branch that keeps none: on with the
  Glyphs source of an import (``hive/glyphs/``), off otherwise;
- changed by the project's admins only, by a route of the server, in every
  branch but ``upstream/…`` (Jérémie's answer of 13 December 2026, 11 h 18);
  a change of the font that writes it is refused for everyone; a *Restore*
  of the whole font keeps the head's."""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import make_mocked_request  # noqa: E402

from conftest import as_imported, run  # noqa: E402
from fontra_hive import glyphscompat as gc  # noqa: E402
from fontra_hive.access import DevDirectory, token_for  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import DEV_USER_COOKIE, DevHiveProjectManager  # noqa: E402

ME = Signature("Import", "import@example.com")
KEY = gc.KEY

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie Hornus"},
        "ana": {"name": "Ana López"},
        "mei": {"name": "Mei Chen"},
        "rita": {"name": "Rita Reviewer"},
    },
    "organizations": {
        "uplustype": {"name": "U+Type", "members": {"jeremie": "owner", "ana": "member"}, "base_role": "designer"},
    },
    "projects": {
        "Mutator": {"owner": "uplustype", "collaborators": {"mei": "manager", "rita": "reviewer"}},
    },
}


# --- the module ------------------------------------------------------------------


def test_is_on_reads_the_font_else_its_glyphs_source():
    assert gc.is_on({KEY: True}, False) is True
    assert gc.is_on({KEY: False}, True) is False
    assert gc.is_on({}, True) is True and gc.is_on({}, False) is False
    asked = []
    assert gc.is_on({KEY: False}, lambda: asked.append(1) or True) is False and not asked
    assert gc.is_on({KEY: "yes"}, False) is False  # not a boolean: not kept


def test_font_data_with_changes_the_option_only():
    data = (json.dumps({"unitsPerEm": 1000, "customData": {"a": 1}}, indent=0, ensure_ascii=False) + "\n").encode()
    on = gc.font_data_with(data, True)
    assert json.loads(on) == {"unitsPerEm": 1000, "customData": {"a": 1, KEY: True}}
    assert gc.font_data_with(on, None) == data  # taken out: the bytes of before
    assert json.loads(gc.font_data_with(b'{"unitsPerEm": 1000}\n', False))["customData"] == {KEY: False}


def test_a_restore_of_the_whole_font_keeps_the_heads_option():
    head = gc.font_data_with(b'{"customData": {"a": 1}}', True)
    old = b'{"customData": {"a": 2}}\n'
    changes = gc.kept_as_head({gc.FONT_DATA: old, "glyphs/A.json": b"x"}, head)
    assert json.loads(changes[gc.FONT_DATA])["customData"] == {"a": 2, KEY: True}
    assert changes["glyphs/A.json"] == b"x"
    # The head kept none: the older version's is taken out.
    changes = gc.kept_as_head({gc.FONT_DATA: gc.font_data_with(old, False)}, b"{}")
    assert KEY not in json.loads(changes[gc.FONT_DATA]).get("customData", {})


def test_a_change_that_writes_the_option_is_seen():
    before = {"a": 1, KEY: True}
    assert gc.written({"p": ["customData"], "f": "=", "a": [KEY, False]}, before)
    assert gc.written({"p": ["customData"], "f": "d", "a": [KEY]}, before)
    assert gc.written({"p": [], "f": "=", "a": ["customData", {"a": 1}]}, before)  # the whole custom data
    assert gc.written({"c": [{"p": ["customData"], "f": "=", "a": [KEY, False]}]}, before)
    assert not gc.written({"p": [], "f": "=", "a": ["customData", {"a": 2, KEY: True}]}, before)
    assert not gc.written({"p": ["customData"], "f": "=", "a": ["a", 3]}, before)
    assert not gc.written({"p": ["glyphs", "A"], "f": "=", "a": ["name", "A"]}, before)


# --- a project: the first loading, the route, the guard -------------------------


@pytest.fixture
def directory(tmp_path):
    path = tmp_path / "hive-dev-users.json"
    path.write_text(json.dumps(USERS), encoding="utf-8")
    return DevDirectory(path)


def project(tmp_path, package, directory, *, branches=("draft", "upstream/main")):
    """A repository made from ``package`` without the option (a project from
    before it), with branches."""
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Mutator.git")
    store.import_directory(package, message="Import", author=ME)
    for branch in branches:
        store.create_branch(branch, "main")
    store.close()
    return DevHiveProjectManager(root, directory=directory, commitDelay=0.05)


def heads(manager):
    store = GitRepoStore.open(manager.rootPath / "Mutator.git")
    try:
        return {b: store.head(b) for b in store.branches()}
    finally:
        store.close()


def option_at(manager, branch):
    store = GitRepoStore.open(manager.rootPath / "Mutator.git")
    try:
        return gc.kept_at(store, store.head(branch))
    finally:
        store.close()


def message_at(manager, branch):
    store = GitRepoStore.open(manager.rootPath / "Mutator.git")
    try:
        return store.commit_info(store.head(branch)).message
    finally:
        store.close()


def route(user, method="GET", body=None, query=""):
    request = make_mocked_request(
        method,
        f"/api/hive/projects/Mutator/glyphsapp-compatible{query}",
        headers={"Cookie": f"{DEV_USER_COOKIE}={user}"},
        match_info={"name": "Mutator"},
    )

    async def as_json(*args, **kwargs):
        return body

    request.json = as_json
    return request


async def answer(manager, request):
    try:
        response = await manager.glyphsCompatibleHandler(request)
    except web.HTTPException as error:
        return error.status, error.text
    return response.status, json.loads(response.body)


def test_a_project_from_before_the_option_has_it_set_once_at_its_first_loading(tmp_path, fixture_fontra, directory):
    """No Glyphs source: off, set once, in a commit of its own on each
    branch; a second loading sets nothing; upstream/… is never written."""
    manager = project(tmp_path, fixture_fontra, directory)
    before = heads(manager)

    async def go():
        handler = await manager.getRemoteSubject("Mutator", token_for("ana"))
        await handler.finishWriting()
        await manager.aclose()

    run(go())
    assert option_at(manager, "main") is False
    assert message_at(manager, "main").startswith("GlyphsApp-compatible: off")
    once = heads(manager)
    # Every branch at once (but upstream/…): they never differ by it.
    assert once["main"] != before["main"] and once["draft"] != before["draft"]
    assert option_at(manager, "draft") is False
    assert once["upstream/main"] == before["upstream/main"]
    manager2 = DevHiveProjectManager(manager.rootPath, directory=directory, commitDelay=0.05)

    async def again():
        await manager2.getRemoteSubject("Mutator", token_for("ana"))
        await manager2.getRemoteSubject("Mutator@upstream/main", token_for("ana"))
        await manager2.aclose()

    run(again())
    assert heads(manager2) == once  # nothing set again, upstream/… untouched
    assert option_at(manager2, "upstream/main") is None


def test_with_the_glyphs_source_of_an_import_it_is_set_on(tmp_path, directory):
    from test_glyphs_export import imported

    package = imported(tmp_path / "hivetest")
    assert gc.package_on(package) is True
    manager = project(tmp_path, package, directory, branches=())

    async def go():
        await manager.getRemoteSubject("Mutator", token_for("ana"))
        await manager.aclose()

    run(go())
    assert option_at(manager, "main") is True
    assert "comes from a .glyphs" in message_at(manager, "main")


def test_only_the_admins_change_it_in_every_branch(tmp_path, fixture_fontra, directory):
    manager = project(tmp_path, as_imported(fixture_fontra), directory)
    assert option_at(manager, "main") is False

    async def go():
        found = {}
        before = heads(manager)
        found["read"] = await answer(manager, route("rita"))
        for user in ("ana", "mei", "rita"):  # designer, manager, reviewer
            found[user] = await answer(manager, route(user, "PUT", {"on": True}))
        assert heads(manager) == before  # nothing written
        # The admin, with the font open on draft (the editors reload).
        handler = await manager.getRemoteSubject("Mutator@draft", token_for("ana"))
        found["bad"] = await answer(manager, route("jeremie", "PUT", {"on": "yes"}))
        found["on"] = await answer(manager, route("jeremie", "PUT", {"on": True}))
        found["open"] = (await handler.getData("customData")).get(KEY)
        found["again"] = await answer(manager, route("jeremie", "PUT", {"on": True}))
        found["draft"] = await answer(manager, route("rita", query="?branch=draft"))
        await manager.aclose()
        return found

    found = run(go())
    assert found["read"] == (200, {"on": False, "branch": "main", "mayChange": False})
    for user in ("ana", "mei", "rita"):
        status, text = found[user]
        assert status == 403 and "admins" in text, (user, found[user])
    assert found["bad"][0] == 400
    status, body = found["on"]
    assert status == 200 and body["on"] is True and sorted(body["changed"]) == ["draft", "main"]
    assert found["open"] is True
    assert found["again"][1]["changed"] == []
    assert found["draft"][1]["on"] is True
    assert option_at(manager, "main") is True and option_at(manager, "draft") is True
    assert option_at(manager, "upstream/main") is False  # as imported: only the pull writes it
    assert message_at(manager, "main").startswith("GlyphsApp-compatible: on")


def test_a_change_of_the_font_that_writes_it_is_refused_for_everyone(tmp_path):
    from g3corr_bench import Bench
    from test_glyphs_export import imported

    package = imported(tmp_path / "p")

    async def go():
        refused = []
        async with Bench(package) as b:
            custom = dict(await b.handler.getData("customData"))
            for change, rollback in [
                ({"p": ["customData"], "f": "=", "a": [KEY, False]}, {"p": ["customData"], "f": "d", "a": [KEY]}),
                (
                    {"p": [], "f": "=", "a": ["customData", {**custom, KEY: False}]},
                    {"p": [], "f": "=", "a": ["customData", custom]},
                ),
            ]:
                # The designer: Font settings first; the manager, who has
                # them: Project settings.
                for who in (b.designer, b.manager):
                    with pytest.raises(ReadOnlyError) as error:
                        await b.edit(change, rollback, who=who)
                    refused.append(str(error.value))
                assert "Project settings" in refused[-1]
            # The rest of the custom data stays the managers'.
            await b.edit(
                {"p": ["customData"], "f": "=", "a": ["note", "x"]},
                {"p": ["customData"], "f": "d", "a": ["note"]},
                who=b.manager,
            )
            assert (await b.handler.getData("customData")).get("note") == "x"
            assert KEY not in await b.handler.getData("customData")
        return refused

    assert len(run(go())) == 4


# --- the import ------------------------------------------------------------------


def _import_request(**query):
    data = b"{}"

    class Part:
        name = "file"
        filename = "Font.glyphs"

        async def read_chunk(self, size):
            nonlocal data
            chunk, data = data[:size], data[size:]
            return chunk

    class Reader:
        part = Part()

        async def next(self):
            part, self.part = self.part, None
            return part

    from unittest import mock

    return SimpleNamespace(multipart=mock.AsyncMock(return_value=Reader()), query=query)


def converted_as(fixture_fontra, glyphs: bool):
    """The conversion of an upload: a .glyphs keeps its Glyphs source."""
    import shutil

    def convert(upload, filename, work, warnings=None, **kwargs):
        font = work / "font.fontra"
        shutil.copytree(fixture_fontra, font)
        if glyphs:
            template = font / "hive" / "glyphs" / "Font.glyphs"
            template.parent.mkdir(parents=True)
            template.write_text("{\n}\n", encoding="utf-8")
        return font

    return convert


@pytest.mark.parametrize("glyphs", [True, False])
def test_an_import_makes_the_project_with_it_and_an_import_into_it_keeps_it(tmp_path, monkeypatch, fixture_fontra, glyphs):
    from test_import_limits import FakeApi, make_manager

    from fontra_hive import importer

    manager = make_manager(tmp_path, FakeApi())
    access = asyncio.run(manager._projectAccess(None, "ana/AnaSans"))

    async def go():
        monkeypatch.setattr(importer, "convertToFontra", converted_as(fixture_fontra, glyphs))
        await manager._import(_import_request(), access)  # a new project
        # Imports into it, of the other kind: they keep the project's.
        monkeypatch.setattr(importer, "convertToFontra", converted_as(fixture_fontra, not glyphs))
        await manager._import(_import_request(branch="production"), access)
        await manager._import(_import_request(), access)

    asyncio.run(go())
    store = GitRepoStore.open(tmp_path / "repos" / "uid.git")
    try:
        for branch in ("main", "production"):
            assert gc.kept_at(store, store.head(branch)) is glyphs, branch
    finally:
        store.close()


def test_a_project_started_empty_is_off(tmp_path):
    from test_import_limits import FakeApi, make_manager

    manager = make_manager(tmp_path, FakeApi())
    access = asyncio.run(manager._projectAccess(None, "ana/AnaSans"))
    path = manager._ensureRepo(access)
    store = GitRepoStore.open(path)
    try:
        assert gc.kept_at(store, store.head("main")) is False
    finally:
        store.close()


def test_a_restore_of_the_whole_font_keeps_it(tmp_path, fixture_fontra):
    from fontra_hive import fontrestore

    store = GitRepoStore.create(tmp_path / "p.git")
    store.import_directory(as_imported(fixture_fontra), message="Import", author=ME)
    old = store.head("main")
    data = store.read_file(old, gc.FONT_DATA)
    store.commit({gc.FONT_DATA: gc.font_data_with(data, True)}, message="on", author=ME, expected_head=old)
    head = store.head("main")
    changes, _, _ = fontrestore.restore_changes(store, head, old, None)
    assert gc.FONT_DATA not in changes or gc.kept(gc.custom_data_of(changes[gc.FONT_DATA])) is True
    store.close()
