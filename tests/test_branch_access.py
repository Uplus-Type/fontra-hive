"""Who may write a branch (R2d, session 1): the default branch kept to some
people ("editdefault"), and a branch kept by its maker to the people they
choose (fontra_hive.branchaccess). The editor's edits, every route that
writes a branch, the recipes' hive-write, the pages' answers."""

import asyncio
import json

import pytest

pytest.importorskip("fontra")
from aiohttp import web  # noqa: E402

from conftest import run  # noqa: E402
from fontra_hive.access import (
    CAPABILITIES,
    Access,
    HiveUser,
    closedDomains,
)  # noqa: E402
from fontra_hive.branchaccess import (  # noqa: E402
    BranchInfoCache,
    branchRefusal,
    branchWriters,
    defaultBranchRefusal,
    mayChangeWriters,
    reservedRefusal,
)
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402
from fontra_hive.hiveapi import allowedCapabilities  # noqa: E402
from r2c_bench import body, connection, make_manager, request, store_of  # noqa: E402

PROTECTED = "main is protected on this project. Work on a branch."
ANAS = "This branch is Ana López's. Ask them to add you."
BRANCH = "ana/bold"

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie Hornus"},
        "fabio": {"name": "Fabio Rossi"},
        "ana": {"name": "Ana López"},
        "leo": {"name": "Leo Martin"},
        "mei": {"name": "Mei Chen"},
        "sam": {"name": "Sam Reviewer"},
        "zoe": {"name": "Zoé Outside"},
    },
    "organizations": {
        "org": {
            "name": "Org",
            "members": {
                "jeremie": "owner",
                "fabio": "member",
                "ana": "member",
                "leo": "member",
            },
            "base_role": "designer",
        }
    },
    "projects": {
        "Mutator": {
            "owner": "org",
            "collaborators": {"mei": "manager", "sam": "reviewer", "zoe": "designer"},
            "writers": {},
        },
    },
}


def access(username, role, capabilities=None):
    caps = CAPABILITIES[role] if capabilities is None else frozenset(capabilities)
    return Access(HiveUser(username, username.title(), ""), role, caps)


# --- the table and the rules -------------------------------------------------------


def test_designers_and_up_have_editdefault_by_role():
    for role in ("designer", "manager", "admin"):
        assert "editdefault" in CAPABILITIES[role]
    for role in ("observer", "reviewer"):
        assert "editdefault" not in CAPABILITIES[role]


def test_the_development_directory_setting():
    assert closedDomains({"editdefault": "managers"}, "fabio", "designer") == {
        "editdefault"
    }
    assert closedDomains({"editdefault": ["fabio"]}, "fabio", "designer") == set()
    assert closedDomains({"editdefault": ["fabio"]}, "ana", "designer") == {
        "editdefault"
    }
    assert closedDomains({"editdefault": "managers"}, "mei", "manager") == set()
    assert closedDomains({}, "ana", "designer") == set()


def test_hive_api_decides_it_and_an_older_one_leaves_main_open():
    designer = CAPABILITIES["designer"]
    known = ["fontsettings", "kerning", "plugindata", "editdefault"]
    listed = sorted(designer - {"editdefault"})
    assert allowedCapabilities("designer", listed, known) == designer - {"editdefault"}
    # An older hive-api (R2c): it does not know editdefault, which follows edit.
    r2c = ["fontsettings", "kerning", "plugindata"]
    assert "editdefault" in allowedCapabilities("designer", listed, r2c)
    assert "editdefault" in allowedCapabilities("designer", listed)
    # Never without edit, never more than the role.
    assert "editdefault" not in allowedCapabilities(
        "designer", ["read", "comment"], r2c
    )
    assert "editdefault" not in allowedCapabilities("reviewer", ["editdefault"], known)


def test_branch_refusal():
    fabio = access("fabio", "designer")
    closed = access("fabio", "designer", CAPABILITIES["designer"] - {"editdefault"})
    assert branchRefusal(fabio, "main", "main", None) is None
    assert branchRefusal(closed, "main", "main", None) == PROTECTED
    # The real name of the default branch, whatever its case is asked.
    assert branchRefusal(closed, "master", "master", None) == (
        "master is protected on this project. Work on a branch."
    )
    assert branchRefusal(closed, "Main", "main", None) == PROTECTED
    # Another branch: open unless it is kept.
    assert branchRefusal(closed, "draft", "main", None) is None
    info = {"createdBy": "ana", "createdByName": "Ana López", "writers": ["fabio"]}
    assert branchRefusal(fabio, BRANCH, "main", info) is None
    assert branchRefusal(access("leo", "designer"), BRANCH, "main", info) == ANAS
    assert branchRefusal(access("ana", "designer"), BRANCH, "main", info) is None
    for manager in (access("mei", "manager"), access("jeremie", "admin")):
        assert branchRefusal(manager, BRANCH, "main", info) is None
    # No accounts: everyone.
    assert branchRefusal(None, "main", "main", None) is None
    assert defaultBranchRefusal("main") == PROTECTED
    assert reservedRefusal({"createdBy": "ana"}) == (
        "This branch is ana's. Ask them to add you."
    )


def test_the_maker_is_always_on_the_list():
    assert branchWriters(None) is None
    assert branchWriters({"createdBy": "ana"}) is None
    assert branchWriters({"createdBy": "ana", "writers": []}) == ["ana"]
    assert branchWriters(
        {"createdBy": "ana", "writers": ["fabio", "ana", "fabio", 3]}
    ) == [
        "ana",
        "fabio",
    ]


def test_who_changes_a_branchs_list():
    info = {"createdBy": "ana"}
    assert mayChangeWriters(access("ana", "designer"), info)
    assert not mayChangeWriters(access("fabio", "designer"), info)
    assert mayChangeWriters(access("mei", "manager"), info)
    assert mayChangeWriters(access("jeremie", "admin"), info)
    # Without edit (no plan): nobody.
    assert not mayChangeWriters(
        access("jeremie", "admin", {"read", "administer"}), info
    )
    assert mayChangeWriters(None, info)


# --- a bench -----------------------------------------------------------------------


def set_writers(manager, writers):
    directory = manager.directory
    data = json.loads(directory.path.read_text())
    data["projects"]["Mutator"]["writers"] = writers
    directory.path.write_text(json.dumps(data), encoding="utf-8")
    directory._mtime = None  # the same second: read it again


def remove_from_project(manager, username):
    directory = manager.directory
    data = json.loads(directory.path.read_text())
    data["projects"]["Mutator"]["collaborators"].pop(username, None)
    data["organizations"]["org"]["members"].pop(username, None)
    directory.path.write_text(json.dumps(data), encoding="utf-8")
    directory._mtime = None


@pytest.fixture
def manager(tmp_path, fixture_fontra):
    manager = make_manager(tmp_path, fixture_fontra, users=USERS)
    store = store_of(manager)
    try:
        head = store.head("main")
        store.create_branch("draft", head)
        store.create_branch(BRANCH, head)
        store.set_branch_info(
            BRANCH,
            {
                "createdBy": "ana",
                "createdByName": "Ana López",
                "from": "main",
                "base": head,
            },
        )
    finally:
        store.close()
    return manager


def heads(manager):
    store = store_of(manager)
    try:
        return {b: store.head(b) for b in store.branches()}
    finally:
        store.close()


def keep(manager, branch, writers):
    store = store_of(manager)
    try:
        info = dict(store.branch_info().get(branch) or {})
        if writers is None:
            info.pop("writers", None)
        else:
            info["writers"] = writers
        store.set_branch_info(branch, info)
    finally:
        store.close()


async def glyph_edit(handler, who, value=600):
    glyph = await handler.getGlyph("B", connection=who)
    path = ["glyphs", "B", "layers", next(iter(glyph.layers)), "glyph"]
    return {"p": path, "f": "=", "a": ["xAdvance", value]}


FONT_INFO = {"p": ["fontInfo"], "f": "=", "a": ["familyName", "Mutator Test"]}


# --- the default branch in the editor ----------------------------------------------


def test_main_kept_to_managers_opens_read_only_and_refuses_edits(manager):
    set_writers(manager, {"editdefault": "managers"})

    async def go():
        handler = await manager.getRemoteSubject("Mutator", "hive-user:fabio", False)
        fabio = connection("fabio")
        assert await handler.isReadOnly(connection=fabio) is True
        change = await glyph_edit(handler, fabio)
        with pytest.raises(ReadOnlyError) as refused:
            await handler.editFinal(change, {}, "edit", False, connection=fabio)
        assert str(refused.value) == PROTECTED
        with pytest.raises(ReadOnlyError, match="protected"):
            await handler.editIncremental(change, connection=fabio)
        with pytest.raises(ReadOnlyError, match="protected"):
            await handler.editFinal(FONT_INFO, {}, "edit", False, connection=fabio)
        with pytest.raises(ReadOnlyError, match="protected"):
            await handler.putBackgroundImage("x", b"", connection=fabio)
        # A manager and an admin write it.
        for who in ("mei", "jeremie"):
            assert await handler.isReadOnly(connection=connection(who)) is False
            await handler.editFinal(
                change, {}, "edit", False, connection=connection(who)
            )
        await handler.finishWriting()
        await manager.aclose()

    run(go())


def test_main_kept_to_these_people(manager):
    set_writers(manager, {"editdefault": ["ana"]})

    async def go():
        handler = await manager.getRemoteSubject("Mutator", "hive-user:ana", False)
        ana, fabio = connection("ana"), connection("fabio")
        change = await glyph_edit(handler, ana)
        assert await handler.isReadOnly(connection=ana) is False
        await handler.editFinal(change, {}, "edit", False, connection=ana)
        assert await handler.isReadOnly(connection=fabio) is True
        with pytest.raises(ReadOnlyError, match="protected"):
            await handler.editFinal(change, {}, "edit", False, connection=fabio)
        await handler.finishWriting()
        await manager.aclose()

    run(go())


def test_a_setting_changed_while_main_is_open(manager):
    async def go():
        handler = await manager.getRemoteSubject("Mutator", "hive-user:fabio", False)
        fabio = connection("fabio")
        change = await glyph_edit(handler, fabio, 610)
        await handler.editFinal(change, {}, "edit", False, connection=fabio)
        set_writers(manager, {"editdefault": "managers"})
        with pytest.raises(ReadOnlyError, match="protected"):
            await handler.editFinal(
                await glyph_edit(handler, fabio, 620),
                {},
                "edit",
                False,
                connection=fabio,
            )
        await handler.finishWriting()
        await manager.aclose()

    run(go())


def test_main_open_by_default_and_other_branches_stay_open(manager):
    async def go():
        handler = await manager.getRemoteSubject("Mutator", "hive-user:fabio", False)
        fabio = connection("fabio")
        assert await handler.isReadOnly(connection=fabio) is False
        await handler.editFinal(
            await glyph_edit(handler, fabio), {}, "edit", False, connection=fabio
        )
        set_writers(manager, {"editdefault": "managers"})
        draft = await manager.getRemoteSubject(
            "Mutator@draft", "hive-user:fabio", False
        )
        assert await draft.isReadOnly(connection=fabio) is False
        await draft.editFinal(
            await glyph_edit(draft, fabio), {}, "edit", False, connection=fabio
        )
        await handler.finishWriting()
        await draft.finishWriting()
        await manager.aclose()

    run(go())


# --- the default branch: the routes ------------------------------------------------

WRITES_ON_MAIN = [
    ("restoreHandler", {"glyph": "B", "ref": "main~0", "branch": "main"}),
    ("restoreFontHandler", {"ref": "main", "branch": "main", "parts": "fontInfo"}),
    ("snapshotHandler", {"name": "Round 1", "branch": "main"}),
    ("glyphSnapshotHandler", {"name": "B1", "glyph": "B", "branch": "main"}),
]


@pytest.mark.parametrize("handler, query", WRITES_ON_MAIN)
def test_every_route_refuses_a_protected_main(manager, handler, query):
    set_writers(manager, {"editdefault": ["ana"]})
    before = heads(manager)

    async def go():
        with pytest.raises(web.HTTPForbidden) as refused:
            await getattr(manager, handler)(
                request("Mutator", "fabio", method="POST", **query)
            )
        await manager.aclose()
        return refused.value

    assert run(go()).text == PROTECTED
    assert heads(manager) == before
    store = store_of(manager)
    try:
        assert not store.snapshots("main")
        assert not store.glyph_snapshots()
    finally:
        store.close()


@pytest.mark.parametrize("user", ["ana", "mei", "jeremie"])
@pytest.mark.parametrize("handler, query", WRITES_ON_MAIN)
def test_the_people_who_may_pass_the_check(manager, handler, query, user):
    set_writers(manager, {"editdefault": ["ana"]})

    async def go():
        try:
            await getattr(manager, handler)(
                request("Mutator", user, method="POST", **query)
            )
        except web.HTTPException as error:
            # Past the check: what the route says next (nothing to restore,
            # nothing new to name), never the protection.
            assert error.status != 403, error.text
        await manager.aclose()

    run(go())


def test_a_merge_into_main_stays_merge(manager):
    """Into the default branch, "merge" decides: editdefault is not asked."""
    set_writers(manager, {"editdefault": "managers"})
    store = store_of(manager)
    try:
        data = json.loads(store.read_file(store.head("draft"), "font-data.json"))
        data.setdefault("fontInfo", {})["copyright"] = "draft"
        from fontra_hive.gitstore import Signature

        store.commit(
            {"font-data.json": json.dumps(data, indent=0).encode()},
            branch="draft",
            message="Copyright",
            author=Signature("Mei", "mei@hive"),
        )
    finally:
        store.close()
    mergeOnly = access("mei", "manager", CAPABILITIES["manager"] - {"editdefault"})
    manager.accessFor = lambda token, name: mergeOnly

    async def go():
        response = await manager.mergeHandler(
            request(
                "Mutator",
                "mei",
                method="POST",
                body={},
                **{"from": "draft", "into": "main"},
            )
        )
        await manager.aclose()
        return response

    assert run(go()).status == 200


# --- a branch kept to some people ---------------------------------------------------


def writers_request(user, method="GET", body=None, branch=BRANCH):
    return request("Mutator", user, method=method, body=body, branch=branch)


def test_the_maker_keeps_a_branch_and_the_others_read_it(manager):
    async def go():
        response = await manager.branchWritersHandler(
            writers_request("ana", "PUT", {"writers": ["fabio"]})
        )
        data = await body(response)
        assert [w["username"] for w in data["writers"]] == ["ana", "fabio"]
        assert [w["name"] for w in data["writers"]] == ["Ana López", "Fabio Rossi"]
        handler = await manager.getRemoteSubject(
            f"Mutator@{BRANCH}", "hive-user:leo", False
        )
        leo = connection("leo")
        # Read: yes. Write: no, with whose branch it is.
        assert (await handler.getGlyph("B", connection=leo)) is not None
        assert await handler.isReadOnly(connection=leo) is True
        change = await glyph_edit(handler, leo)
        with pytest.raises(ReadOnlyError) as refused:
            await handler.editFinal(change, {}, "edit", False, connection=leo)
        assert str(refused.value) == ANAS
        # The maker, the person added, a manager, an admin.
        for who in ("ana", "fabio", "mei", "jeremie"):
            assert await handler.isReadOnly(connection=connection(who)) is False
            await handler.editFinal(
                change, {}, "edit", False, connection=connection(who)
            )
        # Fabio taken off while the branch is open: his next edit is refused.
        await manager.branchWritersHandler(
            writers_request("ana", "PUT", {"writers": []})
        )
        with pytest.raises(ReadOnlyError, match="Ana López's"):
            await handler.editFinal(
                change, {}, "edit", False, connection=connection("fabio")
            )
        # Open again to everyone who can edit.
        await manager.branchWritersHandler(
            writers_request("mei", "PUT", {"writers": None})
        )
        await handler.editFinal(change, {}, "edit", False, connection=leo)
        await handler.finishWriting()
        await manager.aclose()

    run(go())


def test_someone_who_left_the_project_writes_nothing(manager):
    keep(manager, BRANCH, ["zoe"])
    remove_from_project(manager, "zoe")

    async def go():
        handler = await manager.getRemoteSubject(
            f"Mutator@{BRANCH}", "hive-user:ana", False
        )
        zoe = connection("zoe")
        assert await handler.isReadOnly(connection=zoe) is True
        with pytest.raises(ReadOnlyError):
            await handler.editFinal(
                await glyph_edit(handler, connection("ana")),
                {},
                "edit",
                False,
                connection=zoe,
            )
        await handler.finishWriting()
        await manager.aclose()

    run(go())


def test_who_may_change_the_list_and_whom_it_may_hold(manager):
    async def refused(user, body, branch=BRANCH, method="PUT"):
        with pytest.raises(web.HTTPException) as error:
            await manager.branchWritersHandler(
                writers_request(user, method, body, branch)
            )
        return error.value.status, error.value.text

    async def go():
        for user in ("leo", "fabio", "sam"):
            status, text = await refused(user, {"writers": ["leo"]})
            assert status == 403 and text.startswith("Only whoever made a branch")
        # Only people of the project who can edit.
        assert await refused("ana", {"writers": ["sam"]}) == (
            422,
            "sam cannot edit this project: a designer, at least.",
        )
        assert await refused("ana", {"writers": ["nobody"]}) == (
            422,
            "nobody is not on this project.",
        )
        assert (await refused("ana", {"writers": "fabio"}))[0] == 400
        # The default branch has its own setting; an unknown branch is absent.
        assert await refused("jeremie", {"writers": []}, branch="main") == (
            409,
            "main has its own setting, in the project's settings.",
        )
        assert (await refused("jeremie", None, branch="nope", method="GET"))[0] == 404
        # Who can be ticked: the designers (managers and admins always write).
        data = await body(await manager.branchWritersHandler(writers_request("ana")))
        assert [p["username"] for p in data["people"]] == sorted(
            ["ana", "fabio", "leo", "zoe"], key=lambda u: USERS["users"][u]["name"]
        )
        # A manager and an admin may.
        for user in ("mei", "jeremie"):
            data = await body(
                await manager.branchWritersHandler(
                    writers_request(user, "PUT", {"writers": ["leo"]})
                )
            )
            assert [w["username"] for w in data["writers"]] == ["ana", "leo"]
        await manager.aclose()

    run(go())
    store = store_of(manager)
    try:
        assert store.branch_info()[BRANCH]["writers"] == ["ana", "leo"]
    finally:
        store.close()


WRITES_ON_A_BRANCH = [
    ("restoreHandler", {"glyph": "B", "ref": "main", "branch": BRANCH}),
    ("restoreFontHandler", {"ref": "main", "branch": BRANCH, "parts": "fontInfo"}),
    ("snapshotHandler", {"name": "Round 1", "branch": BRANCH}),
    ("glyphSnapshotHandler", {"name": "B1", "glyph": "B", "branch": BRANCH}),
    ("mergeHandler", {"from": "draft", "into": BRANCH}),  # a merge into it
    ("mergeHandler", {"from": "main", "into": BRANCH}),  # Update from main
]


@pytest.mark.parametrize("handler, query", WRITES_ON_A_BRANCH)
def test_every_route_refuses_a_kept_branch(manager, handler, query):
    keep(manager, BRANCH, ["fabio"])
    before = heads(manager)

    async def go():
        with pytest.raises(web.HTTPForbidden) as refused:
            await getattr(manager, handler)(
                request("Mutator", "leo", method="POST", body={}, **query)
            )
        await manager.aclose()
        return refused.value

    assert run(go()).text == ANAS
    assert heads(manager) == before


@pytest.mark.parametrize("user", ["ana", "fabio", "mei", "jeremie"])
@pytest.mark.parametrize("handler, query", WRITES_ON_A_BRANCH)
def test_the_people_of_a_kept_branch_pass_the_check(manager, handler, query, user):
    keep(manager, BRANCH, ["fabio"])

    async def go():
        try:
            await getattr(manager, handler)(
                request("Mutator", user, method="POST", body={}, **query)
            )
        except web.HTTPException as error:
            assert error.status != 403, error.text
        await manager.aclose()

    run(go())


def test_the_merge_preview_says_why_not(manager):
    keep(manager, BRANCH, ["fabio"])

    async def go():
        leo = await body(
            await manager.mergePreviewHandler(
                request("Mutator", "leo", **{"from": "main", "into": BRANCH})
            )
        )
        fabio = await body(
            await manager.mergePreviewHandler(
                request("Mutator", "fabio", **{"from": "main", "into": BRANCH})
            )
        )
        await manager.aclose()
        return leo, fabio

    leo, fabio = run(go())
    assert (leo["canMerge"], leo["cannotMerge"]) == (False, ANAS)
    assert fabio["cannotMerge"] is None


def test_the_branches_say_who_may_write_them(manager):
    keep(manager, BRANCH, ["fabio"])
    set_writers(manager, {"editdefault": "managers"})

    async def go():
        result = {}
        for user in ("leo", "ana", "mei"):
            data = await body(await manager.branchesHandler(request("Mutator", user)))
            result[user] = {b["name"]: b for b in data["branches"]}
        await manager.aclose()
        return result

    seen = run(go())
    leo, ana, mei = seen["leo"], seen["ana"], seen["mei"]
    assert (leo["main"]["canEdit"], leo["main"]["cannotEdit"]) == (False, PROTECTED)
    assert leo["main"]["writers"] is None and not leo["main"]["canChangeWriters"]
    assert (leo[BRANCH]["canEdit"], leo[BRANCH]["cannotEdit"]) == (False, ANAS)
    assert [w["username"] for w in leo[BRANCH]["writers"]] == ["ana", "fabio"]
    assert not leo[BRANCH]["canChangeWriters"]
    assert leo["draft"]["canEdit"] and leo["draft"]["writers"] is None
    assert ana[BRANCH]["canEdit"] and ana[BRANCH]["canChangeWriters"]
    assert not ana["draft"]["canChangeWriters"]  # nobody made it here
    assert mei["main"]["canEdit"] and mei[BRANCH]["canChangeWriters"]
    assert mei["draft"]["canChangeWriters"]


def test_a_reviewer_reads_every_branch(manager):
    keep(manager, BRANCH, ["fabio"])

    async def go():
        data = await body(await manager.branchesHandler(request("Mutator", "sam")))
        handler = await manager.getRemoteSubject(
            f"Mutator@{BRANCH}", "hive-user:sam", False
        )
        glyph = await handler.getGlyph("B", connection=connection("sam"))
        await manager.aclose()
        return data, glyph

    data, glyph = run(go())
    assert BRANCH in [b["name"] for b in data["branches"]]
    assert glyph is not None


def test_the_branch_information_is_read_again_when_it_moves(manager):
    store = store_of(manager)
    try:
        cache = BranchInfoCache()
        assert "writers" not in cache.get(store)[BRANCH]
        info = dict(store.branch_info()[BRANCH], writers=["fabio"])
        store.set_branch_info(BRANCH, info)
        assert cache.get(store)[BRANCH]["writers"] == ["fabio"]
    finally:
        store.close()


# --- the recipes ----------------------------------------------------------------------


def recipe_access(manager, user, branch):
    from fontra.workflow.actions import ActionError  # noqa: F401
    import yaml

    from fontra_hive.access import token_for
    from fontra_hive.recipe import (
        HiveRecipeContext,
        checkRecipeAccess,
        projectResolverFor,
    )

    text = f"""
steps:
- input: hive-read
  project: Mutator
- output: hive-write
  project: Mutator
  branch: {branch}
"""
    ctx = HiveRecipeContext(
        resolver=projectResolverFor(manager, token_for(user)), recipe="r"
    )
    return asyncio.run(checkRecipeAccess(yaml.safe_load(text), ctx))


def test_hive_write_to_a_kept_branch(manager):
    keep(manager, BRANCH, ["fabio"])
    problems = recipe_access(manager, "leo", BRANCH)
    assert len(problems) == 1 and ANAS in problems[0]
    assert recipe_access(manager, "fabio", BRANCH) == []
    assert recipe_access(manager, "mei", BRANCH) == []
    # A new branch of one's own is always possible.
    assert recipe_access(manager, "leo", "leo/new") == []


def test_hive_write_itself_refuses_a_kept_branch(manager, tmp_path):
    """The action checks again when it runs (the list may change between)."""
    from fontra.workflow.actions import ActionError
    from test_reverif_r2c_domains import copy_recipe, run_recipe

    keep(manager, BRANCH, ["fabio"])
    before = heads(manager)
    with pytest.raises(ActionError, match="Ana López's"):
        asyncio.run(
            run_recipe(manager, tmp_path, "leo", copy_recipe("Mutator", BRANCH), "c")
        )
    assert heads(manager) == before
