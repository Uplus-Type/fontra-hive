"""The routes of the metrics keys (G2, session 5): ``GET …/metrics`` (what
does not follow its key) and ``POST …/metrics/update`` (*Update metrics* for
the whole font: one commit, in the name of the person; D14)."""

import asyncio
import json
import pathlib
import sys
import types

import pytest

pytest.importorskip("fontra")
from aiohttp import web  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from conftest import run  # noqa: E402
from fontra_hive import metricskeys as mk  # noqa: E402
from fontra_hive.access import DevDirectory  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import (  # noqa: E402
    DEV_USER_COOKIE,
    DevHiveProjectManager,
    glyphPath,
)
from test_metrics_keys import CASES, write_package  # noqa: E402

ME = Signature("Import", "import@example.com")
UP = "upstream/main"

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie Hornus"},
        "fabio": {"name": "Fabio Rossi"},
        "mei": {"name": "Mei Chen"},
        "rita": {"name": "Rita Reviewer"},
    },
    "organizations": {
        "uplustype": {
            "name": "U+Type",
            "members": {"jeremie": "owner", "fabio": "member"},
            "base_role": "designer",
        }
    },
    "projects": {
        "Metrics": {
            "owner": "uplustype",
            "collaborators": {"mei": "manager", "rita": "reviewer"},
        },
    },
}


@pytest.fixture
def hive(tmp_path):
    root = tmp_path / "repos"
    root.mkdir()
    package = write_package(tmp_path / "package.fontra")
    store = GitRepoStore.create(root / "Metrics.git")
    store.import_directory(package, message="Import", author=ME)
    head = store.head("main")
    store.create_branch(UP, head)
    store.close()
    users = tmp_path / "hive-dev-users.json"
    users.write_text(json.dumps(USERS), encoding="utf-8")
    manager = DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=0.05)
    return types.SimpleNamespace(root=root, manager=manager, head=head)


def request(user, **query):
    return types.SimpleNamespace(
        match_info={"name": "Metrics"},
        query=query,
        cookies={DEV_USER_COOKIE: user} if user else {},
        headers={},
        host="localhost:8000",
        method="GET",
    )


def get(hive, user="rita", **query):
    response = run(hive.manager.metricsHandler(request(user, **query)))
    return response.status, json.loads(response.body)


def update(hive, user="mei", **query):
    response = run(hive.manager.metricsUpdateHandler(request(user, **query)))
    return response.status, json.loads(response.body)


def store_of(hive):
    return GitRepoStore.open(hive.root / "Metrics.git")


def tree(hive, ref="main"):
    store = store_of(hive)
    try:
        sha = store.resolve_commit(ref) if len(ref) == 40 else store.head(ref)
        return {path: store.read_file(sha, path) for path in store.list_tree(sha)}
    finally:
        store.close()


KEYED = sorted(g for g, v in CASES["glyphs"].items() if v.get("keys") or v.get("sourceKeys"))


# --- the preview ---------------------------------------------------------------------------


def test_the_preview_lists_what_does_not_follow(hive):
    status, data = get(hive)
    assert status == 200
    assert data["branch"] == "main" and data["head"] == hive.head
    assert data["checked"] == len(KEYED)
    listed = {g["glyph"] for g in data["outOfSync"]}
    assert {"I", "u", "E", "Eogonek", "M", "L", "plus"} <= listed
    assert "H" not in listed and "space" in listed  # space is 300 wide, its key says 240
    assert {p["glyph"] for p in data["problems"]} >= {"X", "Y", "Z", "G", "U1", "U2", "U3", "U4", "P", "empty"}
    assert data["outOfSyncCount"] == len(data["outOfSync"])


def test_the_preview_of_some_glyphs(hive):
    status, data = get(hive, glyphs=json.dumps(["I", "H", "Nothing"]))
    assert status == 200
    assert data["checked"] == 1  # H has no key, Nothing is not a glyph
    assert [g["glyph"] for g in data["outOfSync"]] == ["I"]
    light = data["outOfSync"][0]["layers"][0]
    assert (light["layer"], light["dx"], light["xAdvance"]) == ("light/foreground", -30, 240)


@pytest.mark.parametrize("glyphs", ["not json", json.dumps({"I": 1}), json.dumps([1]), json.dumps(["x"] * (mk.MAX_ASKED + 1))])
def test_a_bad_list_of_glyphs(hive, glyphs):
    with pytest.raises(web.HTTPBadRequest):
        get(hive, glyphs=glyphs)


def test_a_branch_that_is_not_there(hive):
    with pytest.raises(web.HTTPNotFound):
        get(hive, branch="nowhere")


def test_the_preview_writes_nothing(hive):
    before = tree(hive)
    get(hive)
    assert tree(hive) == before
    store = store_of(hive)
    try:
        assert store.head("main") == hive.head
    finally:
        store.close()


# --- Update metrics, the whole font ---------------------------------------------------------


def test_one_commit_in_the_name_of_the_person(hive):
    before = tree(hive)
    listed = {g["glyph"] for g in get(hive)[1]["outOfSync"]}
    status, data = update(hive, user="mei")
    assert status == 200 and data["changed"] is True
    count = data["glyphs"]
    assert count == len(listed)
    store = store_of(hive)
    try:
        info = store.commit_info(data["head"])
        assert info.parents == (hive.head,)  # a new commit on top: nothing rewritten
        assert info.author == "Mei Chen"
    finally:
        store.close()
    assert data["title"] == f"Update metrics: {count} glyphs"
    assert "Hive-Glyphs: " in info.message
    after = tree(hive)
    changed = {p for p, d in after.items() if before.get(p) != d}
    assert changed == {glyphPath(n) for n in listed}  # only the drawings that did not follow
    for name in ("H", "n", "Z", "X", "empty", "U1"):  # in sync, or refused: untouched
        assert after[glyphPath(name)] == before[glyphPath(name)], name
    assert "now follow their metrics keys" in data["result"]
    assert data["problems"] == get(hive)[1]["problemsCount"]  # the keys it could not apply
    assert "Hive cannot apply" in data["result"]


def test_afterwards_nothing_is_out_of_sync(hive):
    update(hive)
    status, data = get(hive)
    assert data["outOfSync"] == [] and data["outOfSyncCount"] == 0
    assert data["problems"]  # what Hive cannot apply is still said


def test_the_values_are_the_ones_of_the_cases(hive):
    """After the update, every drawing of the cases is as the case says."""
    update(hive)
    store = store_of(hive)
    try:
        provider = mk.StoreProvider(store, store.head("main"))
        for case in CASES["cases"]:
            expect = case.get("expect")
            if not expect or expect.get("unchanged"):
                continue
            layer = f"{case['layer']}/foreground"
            location = next(s.location for s in run(provider.sources(case["glyph"])) if s.layer == layer)
            measured = run(provider.measure(case["glyph"], location))
            for side in ("left", "right", "width"):
                if side in expect:
                    assert measured.side(side) == pytest.approx(expect[side]), (case["id"], side)
    finally:
        store.close()


def test_a_second_update_has_nothing_to_do(hive):
    update(hive)
    status, data = update(hive)
    assert status == 200 and data["changed"] is False and data["glyphs"] == 0
    assert data["result"].startswith("Every glyph already follows its metrics keys.")
    store = store_of(hive)
    try:
        assert store.head("main") == data["head"]  # no new commit
        assert len(store.commits_between(hive.head, data["head"])) == 1
    finally:
        store.close()


def test_two_updates_at_once_make_one_commit(hive):
    """A double click on the batch's confirmation that the panel would let
    through (hotfix g2-metrics): two requests at once, one commit; the
    second has nothing left to do."""

    async def both():
        return await asyncio.gather(
            hive.manager.metricsUpdateHandler(request("mei")),
            hive.manager.metricsUpdateHandler(request("mei")),
        )

    answers = [json.loads(r.body) for r in run(both())]
    assert sorted(a["changed"] for a in answers) == [False, True]
    store = store_of(hive)
    try:
        head = store.head("main")
        assert len(store.commits_between(hive.head, head)) == 1
    finally:
        store.close()


def test_who_may_update(hive):
    with pytest.raises(web.HTTPForbidden):  # a reviewer cannot edit
        update(hive, user="rita")
    for user in ("fabio", "jeremie", "mei"):  # a designer, the owner, a manager can
        assert update(hive, user=user)[0] == 200
    store = store_of(hive)
    try:
        assert store.head("main") != hive.head
    finally:
        store.close()


def test_a_branch_that_follows_the_remote_is_not_written(hive):
    store = store_of(hive)
    try:
        before = store.head(UP)
    finally:
        store.close()
    with pytest.raises(web.HTTPForbidden) as refused:
        update(hive, branch=UP)
    assert "follows the remote repository" in refused.value.text
    store = store_of(hive)
    try:
        assert store.head(UP) == before
    finally:
        store.close()
    assert get(hive, branch=UP)[0] == 200  # reading it is fine


def test_a_long_list_of_glyphs_has_no_trailer(tmp_path):
    names = [f"g{i}" for i in range(mk.MAX_TRAILER_GLYPHS + 1)]
    report = mk.Report()
    message = mk.commit_message(names, report)
    assert message.startswith(f"Update metrics: {len(names)} glyphs\n") and "Hive-Glyphs" not in message
    assert "Hive-Glyphs: a b" in mk.commit_message(["a", "b"], report)
    assert mk.commit_message(["a"], report).startswith("Update metrics: 1 glyph\n")
    assert "Hive-Glyphs" not in mk.commit_message(["a b"], report)  # a name with a space: no trailer
