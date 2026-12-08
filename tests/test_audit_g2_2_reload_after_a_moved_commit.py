"""G2-2 (security audit of G2, 7 Dec 2026): a commit made by another path
(*Update metrics*, *Restore font*…) while the backend's own commit was in
flight was never reloaded. The backend's commit, refused on the old head,
was made again on the new one: the head was then its own, the poll saw
nothing, the open font kept the glyphs of before and the next edit of one
of them undid the other commit, without a word. The audit's bench, turned
round.

Now, when the backend's commit had to be made again on another head, what
the others committed meanwhile is reloaded and every open editor is told,
as ``check_external_changes`` does (``_CommitJob.external``): for *Update
metrics*, for *Restore font*, for any commit from elsewhere.

Since G2-R1 (re-verification, 8 Dec 2026), *Update metrics* and *Restore
font* commit through the backend, after the commit in flight: the route
waits for it, and computes again on top of it. The benches release the
backend's commit while the route waits."""

import asyncio
import copy
import json
import pathlib
import sys
import threading
import types

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from conftest import run  # noqa: E402
from fontra_hive import fontrestore  # noqa: E402
from fontra_hive import metricskeys as mk  # noqa: E402
from fontra_hive.access import DevDirectory, token_for  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import (  # noqa: E402
    DEV_USER_COOKIE,
    DevHiveProjectManager,
    glyphPath,
)
from test_metrics_keys import write_package  # noqa: E402

ME = Signature("Import", "import@example.com")
LIGHT = "light/foreground"

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie Hornus"},
        "mei": {"name": "Mei Chen"},
        "rita": {"name": "Rita Reviewer"},
    },
    "organizations": {
        "uplustype": {"name": "U+Type", "members": {"jeremie": "owner"}, "base_role": "designer"}
    },
    "projects": {
        "Metrics": {"owner": "uplustype", "collaborators": {"mei": "manager", "rita": "reviewer"}},
    },
}


def make_hive(tmp_path, before=None):
    """The project; ``before(store, head)`` may commit on it first."""
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Metrics.git")
    store.import_directory(write_package(tmp_path / "package.fontra"), message="Import", author=ME)
    extra = before(store, store.head("main")) if before else None
    store.close()
    users = tmp_path / "hive-dev-users.json"
    users.write_text(json.dumps(USERS), encoding="utf-8")
    manager = DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=60.0)
    return types.SimpleNamespace(root=root, manager=manager, extra=extra)


def request(user, method="GET", **query):
    return types.SimpleNamespace(
        match_info={"name": "Metrics"},
        query=query,
        cookies={DEV_USER_COOKIE: user},
        headers={},
        host="localhost:8000",
        method=method,
    )


def connection(user):
    async def externalChange(change, isLiveChange):
        pass

    async def messageFromServer(*a):
        pass

    return types.SimpleNamespace(
        authorizationToken=token_for(user),
        clientUUID=f"c-{user}",
        proxy=types.SimpleNamespace(externalChange=externalChange, messageFromServer=messageFromServer),
    )


def advance(store, ref, name="I"):
    data = json.loads(store.read_file(store.resolve_commit(ref), glyphPath(name)))
    return data["layers"][LIGHT]["glyph"]["xAdvance"]


def with_advance(data: bytes, value) -> bytes:
    glyph = json.loads(data)
    glyph["layers"][LIGHT]["glyph"]["xAdvance"] = value
    return (json.dumps(glyph, indent=0) + "\n").encode("utf-8")


def gate_backend_commits(monkeypatch):
    """The commits made in a thread (the backend's, and since G2-R1 those
    of Update metrics and Restore font) wait for ``gate``; ``inThread``
    says one has begun."""
    gate, inThread = threading.Event(), threading.Event()
    original = GitRepoStore.commit

    def commit(store, *args, **kwargs):
        if threading.current_thread() is not threading.main_thread():
            inThread.set()
            gate.wait(20)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(GitRepoStore, "commit", commit)
    return gate, inThread


async def after_the_race(hive, fontHandler, mei, received):
    """What the open font says of I, what the editors were told, and I in
    git after mei's next edit of I (a key of its custom data, nothing of
    its metrics: the FontHandler writes the glyph it holds)."""
    backend = fontHandler.backend
    await backend.commit_in_background()  # the commit in flight, and its reload
    await backend.check_external_changes()  # what the poll does next
    cached = (await fontHandler.getGlyph("I", connection=mei)).layers[LIGHT].glyph.xAdvance
    notified = [p for p in received if p is None or "I" in json.dumps(p)]
    await fontHandler.editFinal(
        {"p": ["glyphs", "I", "customData"], "f": "=", "a": ["com.example.audit", 1]},
        {},
        "edit",
        False,
        connection=mei,
    )
    await fontHandler.finishWriting()
    await asyncio.sleep(0.2)
    backend.flush()
    store = GitRepoStore.open(hive.root / "Metrics.git")
    try:
        afterEdit = advance(store, store.head("main"))
    finally:
        store.close()
    return cached, notified, afterEdit


def test_update_metrics_during_a_commit_is_reloaded(tmp_path, monkeypatch):
    hive = make_hive(tmp_path)
    entered, release = threading.Event(), threading.Event()
    original_compute = mk.compute

    def slow_compute(*args, **kwargs):
        entered.set()
        release.wait(20)
        return original_compute(*args, **kwargs)

    monkeypatch.setattr(mk, "compute", slow_compute)
    gate, inThread = gate_backend_commits(monkeypatch)

    async def go():
        manager = hive.manager
        fontHandler = await manager.getRemoteSubject("Metrics", token_for("mei"))
        backend = fontHandler.backend
        mei = connection("mei")
        received = []

        async def callback(pattern):
            received.append(pattern)

        await backend.watchExternalChanges(callback)
        assert (await fontHandler.getGlyph("I", connection=mei)).layers[LIGHT].glyph.xAdvance == 300

        task = asyncio.ensure_future(manager.metricsUpdateHandler(request("mei", method="POST")))
        while not entered.is_set():
            await asyncio.sleep(0.005)
        # Meanwhile, someone's edit of n, committed by the backend's thread.
        n = copy.deepcopy(await backend.getGlyph("n"))
        n.layers[LIGHT].glyph.xAdvance += 1
        await backend.putGlyph("n", n, [])
        job = asyncio.ensure_future(backend.commit_in_background())
        while not inThread.is_set():
            await asyncio.sleep(0.005)
        release.set()
        # The route waits for the commit in flight (G2-R1): it goes first,
        # and Update metrics is computed again on top of it.
        await asyncio.sleep(0.2)
        assert not task.done()
        gate.set()
        response = await task
        await job
        data = json.loads(response.body)
        store = GitRepoStore.open(hive.root / "Metrics.git")
        try:
            inGit = advance(store, store.head("main"))
        finally:
            store.close()
        found = await after_the_race(hive, fontHandler, mei, received)
        await manager.aclose()
        return response.status, data, inGit, found

    status, data, inGit, (cached, notified, afterEdit) = run(go())
    assert status == 200 and data["changed"]
    assert inGit == 240  # Update metrics is in git…
    assert notified  # …every editor is told…
    assert cached == 240  # …the open font has it…
    assert afterEdit == 240  # …and mei's next edit of I keeps it


def test_restore_font_during_a_commit_is_reloaded(tmp_path, monkeypatch):
    def before(store, head):
        # I at 240 (the version restored), then back at 300 (the head).
        data = store.read_file(head, glyphPath("I"))
        at240 = store.commit({glyphPath("I"): with_advance(data, 240)}, branch="main",
                             message="I at 240", author=ME, expected_head=head)
        store.commit({glyphPath("I"): data}, branch="main", message="I at 300", author=ME,
                     expected_head=at240)
        return at240

    hive = make_hive(tmp_path, before)
    gate, inThread = gate_backend_commits(monkeypatch)
    holder = {}
    original_restore = fontrestore.restore_changes

    def restore_changes(*args, **kwargs):
        found = original_restore(*args, **kwargs)
        if "started" not in holder:
            # After Restore's own flush, before its commit: the timer of
            # the backend starts the commit of an edit of n, in its thread.
            holder["started"] = True
            backend = holder["backend"]
            path = glyphPath("n")
            data = backend.tree.read(path)
            backend.tree.write(path, with_advance(data, advance_of(data) + 1))
            backend._commit_soon()
        return found

    monkeypatch.setattr(fontrestore, "restore_changes", restore_changes)

    async def go():
        manager = hive.manager
        fontHandler = await manager.getRemoteSubject("Metrics", token_for("mei"))
        backend = holder["backend"] = fontHandler.backend
        mei = connection("mei")
        received = []

        async def callback(pattern):
            received.append(pattern)

        await backend.watchExternalChanges(callback)
        assert (await fontHandler.getGlyph("I", connection=mei)).layers[LIGHT].glyph.xAdvance == 300
        task = asyncio.ensure_future(
            manager.restoreFontHandler(request("mei", method="POST", ref=hive.extra))
        )
        while not inThread.is_set():
            await asyncio.sleep(0.005)
        # The restoration waits for the commit in flight (G2-R1): it goes
        # first, and the restoration is computed again on top of it.
        await asyncio.sleep(0.2)
        assert holder.get("started") and not task.done()
        gate.set()
        response = await task
        data = json.loads(response.body)
        store = GitRepoStore.open(hive.root / "Metrics.git")
        try:
            inGit = advance(store, store.head("main"))
        finally:
            store.close()
        found = await after_the_race(hive, fontHandler, mei, received)
        await manager.aclose()
        return response.status, data, inGit, found

    status, data, inGit, (cached, notified, afterEdit) = run(go())
    assert status == 200 and data["changed"]
    assert inGit == 240  # the restoration is in git…
    assert notified  # …every editor is told…
    assert cached == 240  # …the open font has it…
    assert afterEdit == 240  # …and mei's next edit of I keeps it


def advance_of(data: bytes):
    return json.loads(data)["layers"][LIGHT]["glyph"]["xAdvance"]


def test_without_a_commit_in_flight_nothing_changes(tmp_path):
    """The other path, as before: Update metrics with no commit of the
    backend in flight is reloaded by check_external_changes."""
    hive = make_hive(tmp_path)

    async def go():
        manager = hive.manager
        fontHandler = await manager.getRemoteSubject("Metrics", token_for("mei"))
        mei = connection("mei")
        received = []

        async def callback(pattern):
            received.append(pattern)

        await fontHandler.backend.watchExternalChanges(callback)
        await fontHandler.getGlyph("I", connection=mei)
        response = await manager.metricsUpdateHandler(request("mei", method="POST"))
        found = await after_the_race(hive, fontHandler, mei, received)
        await manager.aclose()
        return response.status, found

    status, (cached, notified, afterEdit) = run(go())
    assert status == 200
    assert notified and cached == 240 and afterEdit == 240
