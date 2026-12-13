"""Lot g3-s5b, point 1 (Jérémie's decision of 13 December 2026): nothing is
written at the first loading. A project whose font does not keep the option
GlyphsApp-compatible (``com.fontrahive.glyphsappCompatible``) gets no commit
for it, from the server nor from anywhere else. The option is read by the
rule of the fallback, on the project's **default branch** (on when its head
has the Glyphs source of an import, ``hive/glyphs/``; off otherwise),
wherever it is read: the server (the font handler), the export, Font info
(the view's page), the route ``access`` (the line of the GlyphsApp panel),
and the ``GET`` of ``…/glyphsapp-compatible``. It is written only by an
admin's ``PUT`` and by the import that makes a project."""

from __future__ import annotations

import json
import pathlib
import shutil
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from aiohttp.test_utils import make_mocked_request  # noqa: E402

from conftest import run  # noqa: E402
from fontra_hive import glyphscompat as gc  # noqa: E402
from fontra_hive.access import DevDirectory, token_for  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import DEV_USER_COOKIE, DevHiveProjectManager  # noqa: E402

ME = Signature("Import", "import@example.com")

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie Hornus"},
        "ana": {"name": "Ana López"},
        "mei": {"name": "Mei Chen"},
    },
    "organizations": {
        "uplustype": {"name": "U+Type", "members": {"jeremie": "owner", "ana": "member"}, "base_role": "designer"},
    },
    "projects": {
        "Mutator": {"owner": "uplustype", "collaborators": {"mei": "manager"}},
    },
}


# --- packages and projects from before the option ------------------------------------


def keyless(package, where):
    """A copy of ``package`` whose font keeps no option (a project from
    before it)."""
    copy = pathlib.Path(where) / pathlib.Path(package).name
    shutil.copytree(package, copy)
    gc.stamp_package(copy, None)
    assert gc.kept(gc.custom_data_of((copy / gc.FONT_DATA).read_bytes())) is None
    return copy


def glyphs_package(tmp_path):
    """HiveTest as the import makes it (its Glyphs source kept), no option."""
    from test_glyphs_export import imported

    package = imported(tmp_path / "hivetest")
    assert gc.package_template(package)
    return keyless(package, tmp_path / "glyphs-keyless")


def plain_package(tmp_path, fixture_fontra):
    package = keyless(fixture_fontra, tmp_path / "plain-keyless")
    assert not gc.package_template(package)
    return package


def project(tmp_path, branches: dict, *, default=None):
    """The repository ``Mutator`` with ``branches`` (name: a package, or the
    name of a branch to copy), the default branch ``default`` (main when
    None), and a project manager on it."""
    users = json.loads(json.dumps(USERS))
    if default is not None:
        users["projects"]["Mutator"]["defaultBranch"] = default
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "hive-dev-users.json"
    path.write_text(json.dumps(users), encoding="utf-8")
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Mutator.git")
    try:
        for branch, source in branches.items():
            if isinstance(source, str):
                store.create_branch(branch, source)
            else:
                store.import_directory(source, branch=branch, message="Import", author=ME)
    finally:
        store.close()
    manager = manager_on(root, path)
    manager.usersPath = path
    return manager


def manager_on(root, users):
    return DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=0.05)


def heads(manager):
    store = GitRepoStore.open(manager.rootPath / "Mutator.git")
    try:
        return {b: store.head(b) for b in store.branches()}
    finally:
        store.close()


def kept_everywhere(manager):
    store = GitRepoStore.open(manager.rootPath / "Mutator.git")
    try:
        return {b: gc.kept_at(store, store.head(b)) for b in store.branches()}
    finally:
        store.close()


def get(user, path):
    return make_mocked_request(
        "GET", path, headers={"Cookie": f"{DEV_USER_COOKIE}={user}"}, match_info={"name": "Mutator"}
    )


async def read_everywhere(manager, branch, user="ana"):
    """The option of ``branch`` as each place reads it: the font handler
    (the server's guards and gestures), the route ``access`` (the line of
    the GlyphsApp panel, Font info), the ``GET`` of the route of Project
    settings, and the view's page (Font info read-only or not)."""
    identifier = "Mutator" if branch is None else f"Mutator@{branch}"
    query = "" if branch is None else f"?branch={branch}"
    found = {}
    handler = await manager.getRemoteSubject(identifier, token_for(user))
    found["server"] = await handler._glyphsCompatible()
    response = await manager.accessHandler(get(user, f"/api/hive/projects/Mutator/access{query}"))
    found["access"] = json.loads(response.body).get("glyphsappCompatible")
    response = await manager.glyphsCompatibleHandler(
        get(user, f"/api/hive/projects/Mutator/glyphsapp-compatible{query}")
    )
    found["route"] = json.loads(response.body)["on"]
    page = make_mocked_request(
        "GET",
        f"/fontinfo.html?project={identifier}",
        headers={"Cookie": f"{DEV_USER_COOKIE}={user}"},
    )
    found["view"] = await manager._glyphsCompatibleOfView(page, "Mutator")
    await handler.finishWriting()
    return found


# --- opening a branch writes nothing; the value read --------------------------------


@pytest.mark.parametrize("glyphs", [False, True], ids=["without-template", "with-template"])
def test_opening_a_branch_of_a_project_from_before_makes_no_commit(tmp_path, fixture_fontra, glyphs):
    package = glyphs_package(tmp_path) if glyphs else plain_package(tmp_path, fixture_fontra)
    manager = project(tmp_path, {"main": package, "draft": "main", "upstream/main": "main"})
    before = heads(manager)

    async def go(manager):
        found = {}
        for branch in (None, "draft", "upstream/main"):
            for user in ("ana", "jeremie", "mei"):  # a designer, the admin, a manager
                found[(branch, user)] = await read_everywhere(manager, branch, user)
        await manager.aclose()
        return found

    found = run(go(manager))
    assert heads(manager) == before  # no commit, on any branch
    for where, values in found.items():
        assert values == {"server": glyphs, "access": glyphs, "route": glyphs, "view": glyphs}, where
    # A second loading, by another server: nothing either.
    again = manager_on(manager.rootPath, manager.usersPath)
    found = run(go(again))
    assert heads(again) == before
    assert set(kept_everywhere(again).values()) == {None}
    assert all(v == {"server": glyphs, "access": glyphs, "route": glyphs, "view": glyphs} for v in found.values())


def test_an_edit_of_a_project_from_before_writes_the_edit_only(tmp_path, fixture_fontra):
    """A designer draws in a branch of a project from before the option: the
    commit is the drawing's; font-data.json does not move."""
    package = plain_package(tmp_path, fixture_fontra)
    manager = project(tmp_path, {"main": package, "draft": "main"})
    store = GitRepoStore.open(manager.rootPath / "Mutator.git")
    fontData = store.read_file(store.head("draft"), gc.FONT_DATA)
    store.close()

    async def externalChange(change, isLiveChange):
        pass

    ana = SimpleNamespace(
        authorizationToken=token_for("ana"),
        clientUUID="c-ana",
        proxy=SimpleNamespace(externalChange=externalChange),
    )

    async def go():
        handler = await manager.getRemoteSubject("Mutator@draft", token_for("ana"))
        glyph = await handler.getGlyph("B", connection=ana)
        layer = next(iter(glyph.layers))
        width = glyph.layers[layer].glyph.xAdvance
        path = ["glyphs", "B", "layers", layer, "glyph"]
        change = {"p": path, "f": "=", "a": ["xAdvance", width + 7]}
        rollback = {"p": path, "f": "=", "a": ["xAdvance", width]}
        await handler.editFinal(change, rollback, "draw", False, connection=ana)
        await handler.finishWriting()
        await manager.aclose()

    before = heads(manager)
    run(go())
    after = heads(manager)
    assert after["main"] == before["main"]
    store = GitRepoStore.open(manager.rootPath / "Mutator.git")
    try:
        assert store.read_file(after["draft"], gc.FONT_DATA) == fontData
        assert not store.commit_info(after["draft"]).message.startswith("GlyphsApp-compatible")
    finally:
        store.close()


def test_the_fallback_is_read_on_the_default_branch(tmp_path, fixture_fontra):
    """The rule of the fallback reads the project's default branch, not the
    branch opened: a branch with the Glyphs source in a project whose
    default branch has none is off; the other way round, on."""
    plain, glyphs = plain_package(tmp_path, fixture_fontra), glyphs_package(tmp_path)
    off = project(tmp_path / "off", {"main": plain, "glyphs": glyphs})
    on = project(tmp_path / "on", {"main": plain, "glyphs": glyphs}, default="glyphs")
    before = heads(off), heads(on)

    async def go():
        found = {
            "off main": await read_everywhere(off, "main"),
            "off glyphs": await read_everywhere(off, "glyphs"),
            "on main": await read_everywhere(on, "main"),
            "on glyphs": await read_everywhere(on, "glyphs"),
            "on default": await read_everywhere(on, None),
        }
        await off.aclose()
        await on.aclose()
        return found

    found = run(go())
    assert (heads(off), heads(on)) == before
    for where, values in found.items():
        want = where.startswith("on")
        assert values == {"server": want, "access": want, "route": want, "view": want}, where


def test_the_font_keeps_it_the_fallback_does_not_count(tmp_path, fixture_fontra):
    """Once an admin's PUT has written it, the font's value is read, whatever
    the default branch has."""
    from conftest import set_glyphsapp_compatible

    glyphs = glyphs_package(tmp_path)
    manager = project(tmp_path, {"main": glyphs, "draft": "main"})
    set_glyphsapp_compatible(manager.rootPath / "Mutator.git", False, branch="draft")
    before = heads(manager)

    async def go():
        found = await read_everywhere(manager, "draft"), await read_everywhere(manager, "main")
        await manager.aclose()
        return found

    draft, main = run(go())
    assert heads(manager) == before
    assert draft == {"server": False, "access": False, "route": False, "view": False}
    assert main == {"server": True, "access": True, "route": True, "view": True}


def test_the_module_reads_the_default_branch():
    """glyphscompat.on_at_branch and project_template, on a fake store."""

    class Store:
        heads = {"main": "m", "glyphs": "g"}
        templates = {"g": "hive/glyphs/Font.glyphs"}
        data = {}

        def head(self, branch):
            return self.heads.get(branch)

        def glyphs_template(self, commit):
            return self.templates.get(commit)

        def read_file(self, commit, path):
            if commit in self.data:
                return self.data[commit]
            raise KeyError(path)

    store = Store()
    assert gc.on_at_branch(store, "glyphs", "main") is False
    assert gc.on_at_branch(store, "main", "glyphs") is True
    assert gc.on_at_branch(store, "glyphs") is True  # no default given: itself
    assert gc.on_at_branch(store, "glyphs", "gone") is True  # no such default: itself
    assert gc.on_at_branch(store, "nothing", "main") is None
    store.data["g"] = gc.font_data_with(b"{}", False)
    assert gc.on_at_branch(store, "glyphs", "glyphs") is False  # kept: the font's
    assert gc.project_template(store, "main") is False
    assert gc.project_template(store, None, "g") is True


# --- the export ---------------------------------------------------------------------


def _with_a_hand_rule(package):
    from test_g3corr2_rules import rule

    async def go():
        from fontra.backends import getFileSystemBackend
        from fontra.core.classes import ConditionalSubstitutions, structure, unstructure

        backend = getFileSystemBackend(package)
        try:
            subs = unstructure(await backend.getConditionalSubstitutions())
            subs["rules"].append(rule("testrule", {"A": "A.alt"}, ("Weight", 650, 900)))
            await backend.putConditionalSubstitutions(structure(subs, ConditionalSubstitutions))
        finally:
            await backend.aclose()

    run(go())


def test_the_export_reads_the_fallback_it_is_given(tmp_path):
    """A font that keeps no option: the export takes the fallback the caller
    read (the default branch's Glyphs source); without one, its own."""
    from test_glyphs_export import needs_glyphs

    needs_glyphs()
    from fontra_hive import glyphsexport

    package = glyphs_package(tmp_path)
    _with_a_hand_rule(package)
    template = glyphsexport.template_in(package)

    def problems(name, fallback):
        report = run(
            glyphsexport.export(package, template, tmp_path / f"{name}.glyphs", compatibleFallback=fallback)
        )
        return [p for p in report.problems if p.startswith("rule testrule")]

    off = problems("off", False)
    assert off and "the project is not GlyphsApp-compatible" in off[0] and "Make it a bracket" not in off[0]
    for name, fallback in (("on", True), ("own", None)):
        said = problems(name, fallback)
        assert said and "Make it a bracket" in said[0], name
    assert gc.kept(gc.custom_data_of((package / gc.FONT_DATA).read_bytes())) is None  # nothing written


def test_hive_read_gives_the_default_branchs_fallback(tmp_path, fixture_fontra):
    """What the Download (hive-read, then hive-artifact) gives the export:
    the Glyphs source of the default branch, whatever the version read."""
    from fontra_hive.backend_git import GitFontraBackend
    from fontra_hive.recipe import _compatibleFallback

    plain, glyphs = plain_package(tmp_path, fixture_fontra), glyphs_package(tmp_path)
    store = GitRepoStore.create(tmp_path / "p.git")
    try:
        store.import_directory(plain, branch="main", message="Import", author=ME)
        store.import_directory(glyphs, branch="glyphs", message="Import", author=ME)
        found = {}
        for default, read in (("main", "glyphs"), ("glyphs", "main"), ("main", "main"), ("glyphs", "glyphs")):
            # As hive-read opens it: the default branch, at the commit read.
            backend = GitFontraBackend(store, default, commit=store.head(read))
            try:
                found[(default, read)] = _compatibleFallback(backend)
            finally:
                run(backend.aclose())
    finally:
        store.close()
    assert found == {
        ("main", "glyphs"): False,
        ("glyphs", "main"): True,
        ("main", "main"): False,
        ("glyphs", "glyphs"): True,
    }


# --- the imports, a project started empty -------------------------------------------


def _import_request(**query):
    from test_g3s5_p1_option import _import_request

    return _import_request(**query)


def test_an_import_into_a_project_that_keeps_none_writes_none(tmp_path, monkeypatch, fixture_fontra):
    """An import into a project from before the option (a new branch, the
    default branch) writes no option, even from a .fontra that has one; the
    import that makes a project writes it."""
    import asyncio

    from test_g3s5_p1_option import converted_as
    from test_import_limits import FakeApi, make_manager

    from fontra_hive import importer

    manager = make_manager(tmp_path, FakeApi())
    access = asyncio.run(manager._projectAccess(None, "ana/AnaSans"))
    path = manager._ensureRepo(access)  # started empty: keeps none (below)
    withKey = tmp_path / "with-key"
    withKey.mkdir()

    def converted_with_a_key(upload, filename, work, warnings=None, **kwargs):
        font = converted_as(fixture_fontra, True)(upload, filename, work, warnings, **kwargs)
        gc.stamp_package(font, True)  # a .fontra exported from Hive
        return font

    async def go():
        monkeypatch.setattr(importer, "convertToFontra", converted_as(fixture_fontra, True))
        await manager._import(_import_request(branch="production"), access)
        monkeypatch.setattr(importer, "convertToFontra", converted_with_a_key)
        await manager._import(_import_request(branch="other"), access)
        await manager._import(_import_request(), access)
        await manager.aclose()

    asyncio.run(go())
    store = GitRepoStore.open(path)
    try:
        for branch in ("main", "production", "other"):
            head = store.head(branch)
            assert head is not None, branch
            assert gc.kept_at(store, head) is None, branch
            commit = head
            while commit is not None:  # no commit of the option, ever
                info = store.commit_info(commit)
                assert not info.message.startswith("GlyphsApp-compatible"), (branch, info.message)
                parents = getattr(info, "parents", None) or []
                commit = parents[0] if parents else None
    finally:
        store.close()


def test_a_project_started_empty_keeps_none_and_reads_off(tmp_path):
    from test_import_limits import FakeApi, make_manager

    import asyncio

    manager = make_manager(tmp_path, FakeApi())
    access = asyncio.run(manager._projectAccess(None, "ana/AnaSans"))
    path = manager._ensureRepo(access)
    store = GitRepoStore.open(path)
    try:
        head = store.head("main")
        assert gc.kept_at(store, head) is None
        assert gc.on_at_branch(store, "main", "main") is False
    finally:
        store.close()
