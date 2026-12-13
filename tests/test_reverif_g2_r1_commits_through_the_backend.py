"""G2-R1 (re-verification of G2, 8 Dec 2026): what waited in the backend won,
whole file, over the commit of a gesture of the server. An edit of ``I``
waiting for the backend (2 to 5 s) when *Update metrics* committed went back
on top with its whole file: ``I`` at 300 again, without a word. A glyph
added while *Restore font* committed was committed again on the new head
with its whole ``glyph-info.csv``: the glyph restored stayed out of the
font, its file orphaned in git.

Now *Update metrics*, *Restore* and *Restore font* commit through the
backend (``GitFontraBackend.commit_on_top``): in its commit thread, under
its commit lock, after the commit in flight and after what is pending,
which goes first; if the branch is then no longer where the gesture was
computed, nothing is committed and the gesture is computed again. The
branch never moves under a job of the backend. The proof's two benches,
turned round (Jérémie, 8 Dec 2026: a glyph added in the last seconds is
committed first, then *Restore font* brings the whole font back to the
version, without it)."""

import asyncio
import json
import pathlib
import sys
import threading
import types

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from conftest import as_imported, run  # noqa: E402
from fontra_hive import fontrestore  # noqa: E402
from fontra_hive import metricskeys as mk  # noqa: E402
from fontra_hive.access import DevDirectory, token_for  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, RefMovedError, Signature  # noqa: E402
from fontra_hive.projectmanager import (  # noqa: E402
    DEV_USER_COOKIE,
    DevHiveProjectManager,
    glyphPath,
)
from test_metrics_keys import write_package  # noqa: E402

ME = Signature("Import", "import@example.com")
MEI = Signature("Mei Chen", "mei@example.com")
LIGHT = "light/foreground"
GLYPH_INFO = "glyph-info.csv"

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie Hornus"},
        "mei": {"name": "Mei Chen"},
    },
    "organizations": {
        "uplustype": {"name": "U+Type", "members": {"jeremie": "owner"}, "base_role": "designer"}
    },
    "projects": {"Metrics": {"owner": "uplustype", "collaborators": {"mei": "manager"}}},
}


def make_hive(tmp_path, before=None):
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Metrics.git")
    store.import_directory(as_imported(write_package(tmp_path / "package.fontra")), message="Import", author=ME)
    head = store.head("main")
    extra = before(store, head) if before else None
    store.close()
    users = tmp_path / "hive-dev-users.json"
    users.write_text(json.dumps(USERS), encoding="utf-8")
    manager = DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=60.0)
    return types.SimpleNamespace(root=root, manager=manager, head=head, extra=extra)


def request(user, method="POST", **query):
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


async def open_font(hive):
    """Mei's open font, its poll asleep: what is reloaded is reloaded by
    the gesture, not by the poll."""
    fontHandler = await hive.manager.getRemoteSubject("Metrics", token_for("mei"))
    backend = fontHandler.backend
    if backend._poll_task is not None:
        backend._poll_task.cancel()
        try:
            await backend._poll_task
        except BaseException:  # noqa: BLE001 - cancelled
            pass
        backend._poll_task = None
    backend.poll_interval = 3600.0
    backend.commit_max_interval = 0.0
    received = []

    async def callback(pattern):
        received.append(pattern)

    await backend.watchExternalChanges(callback)
    return fontHandler, backend, received


def git_store(hive):
    return GitRepoStore.open(hive.root / "Metrics.git")


def git_file(hive, path):
    store = git_store(hive)
    try:
        try:
            return store.read_file(store.head("main"), path)
        except KeyError:
            return None
    finally:
        store.close()


def advance_in(data: bytes):
    return json.loads(data)["layers"][LIGHT]["glyph"]["xAdvance"]


def glyph_info_names(data: bytes) -> set[str]:
    return {line.split(";")[0] for line in data.decode("utf-8").splitlines()[1:] if line.strip()}


def titles_since(hive, base):
    store = git_store(hive)
    try:
        return [(c.message, c.author) for c in store.commits_between(base, store.head("main"))]
    finally:
        store.close()


# --- Update metrics and an edit in waiting --------------------------------------------------


def _update_with_an_edit_in_waiting(tmp_path, monkeypatch, edited):
    hive = make_hive(tmp_path)
    entered, release = threading.Event(), threading.Event()
    original = mk.compute

    def slow_compute(*args, **kwargs):
        entered.set()
        release.wait(30)
        return original(*args, **kwargs)

    monkeypatch.setattr(mk, "compute", slow_compute)

    async def go():
        fontHandler, backend, received = await open_font(hive)
        mei = connection("mei")
        await fontHandler.getGlyph("I", connection=mei)
        await fontHandler.getGlyph(edited, connection=mei)
        task = asyncio.ensure_future(hive.manager.metricsUpdateHandler(request("mei")))
        while not entered.is_set():
            await asyncio.sleep(0.005)
        # While the server computes, Mei edits a key of the custom data of
        # a glyph (nothing of its metrics): it waits for the backend.
        await fontHandler.editFinal(
            {"p": ["glyphs", edited, "customData"], "f": "=", "a": ["com.example.reverif", 1]},
            {},
            "edit",
            False,
            connection=mei,
        )
        await fontHandler.finishWriting()
        pending = sorted(backend.tree.pending)
        release.set()
        response = await task
        data = json.loads(response.body)
        afterUpdate = advance_in(git_file(hive, glyphPath("I")))
        cached = (await fontHandler.getGlyph("I", connection=mei)).layers[LIGHT].glyph.xAdvance
        backend.flush()  # what the timer does next: nothing is left
        final = advance_in(git_file(hive, glyphPath("I")))
        kept = json.loads(git_file(hive, glyphPath(edited))).get("customData") or {}
        log = titles_since(hive, hive.head)
        await hive.manager.aclose()
        return {
            "status": response.status,
            "changed": data.get("changed"),
            "pending": pending,
            "afterUpdate": afterUpdate,
            "cached": cached,
            "final": final,
            "kept": kept.get("com.example.reverif") == 1,
            "log": log,
            "notified": len(received),
        }

    return run(go())


@pytest.mark.parametrize("edited", ["I", "n"])
def test_an_edit_in_waiting_goes_first_and_update_metrics_on_top(tmp_path, monkeypatch, edited):
    found = _update_with_an_edit_in_waiting(tmp_path, monkeypatch, edited)
    assert found["status"] == 200 and found["changed"]
    assert glyphPath(edited) in found["pending"]  # the edit waited for the backend
    assert found["afterUpdate"] == 240 and found["cached"] == 240
    assert found["final"] == 240  # nothing went back on top
    assert found["kept"]  # and Mei's edit is there
    titles = [m.splitlines()[0] for m, _ in found["log"]]
    assert len(titles) == 2
    assert titles[0].startswith("Update metrics:")  # the gesture, last
    assert titles[1].startswith("Edit") and edited in titles[1]  # Mei's edit, before it
    assert found["notified"]


# --- Restore font and a glyph added meanwhile ---------------------------------------------------


def _restore_font_with_a_glyph_added(tmp_path, monkeypatch, with_job: bool):
    def before(store, head):
        info = store.read_file(head, GLYPH_INFO).decode()
        info = "\n".join(line for line in info.splitlines() if not line.startswith("u;")) + "\n"
        store.commit({glyphPath("u"): None, GLYPH_INFO: info.encode()}, branch="main",
                     message="Delete u", author=ME, expected_head=head)
        return head  # the version restored: u is there

    hive = make_hive(tmp_path, before)
    gate = threading.Event()
    calls = {"thread": 0}
    original_commit = GitRepoStore.commit

    def commit(store, *args, **kwargs):
        # The backend's commit of the glyph added waits a little: it is in
        # flight when Restore font wants to commit.
        if threading.current_thread() is not threading.main_thread():
            calls["thread"] += 1
            if calls["thread"] == 1:
                gate.wait(10)
        return original_commit(store, *args, **kwargs)

    monkeypatch.setattr(GitRepoStore, "commit", commit)
    holder = {}
    original_restore = fontrestore.restore_changes

    def restore_changes(*args, **kwargs):
        found = original_restore(*args, **kwargs)
        if with_job and "started" not in holder:
            # After Restore's flush, before its commit: the backend's timer
            # starts the commit of a glyph just drawn (its file and
            # glyph-info.csv, whole), in its thread.
            holder["started"] = True
            backend = holder["backend"]
            glyph = json.loads(backend.tree.read(glyphPath("n")))
            glyph["name"] = "zadded"
            backend.tree.write(glyphPath("zadded"), (json.dumps(glyph, indent=0) + "\n").encode())
            info = backend.tree.read(GLYPH_INFO).decode().rstrip("\n") + "\nzadded;\n"
            backend.tree.write(GLYPH_INFO, info.encode())
            backend._commit_soon()
            threading.Timer(0.3, gate.set).start()
        return found

    monkeypatch.setattr(fontrestore, "restore_changes", restore_changes)
    if not with_job:
        gate.set()

    async def go():
        fontHandler, backend, received = await open_font(hive)
        holder["backend"] = backend
        response = await hive.manager.restoreFontHandler(request("mei", ref=hive.extra))
        data = json.loads(response.body)
        inFlight = backend._job is not None
        await backend.commit_in_background()  # nothing should be left
        info = glyph_info_names(git_file(hive, GLYPH_INFO))
        glyphMap = await fontHandler.getGlyphMap()
        found = {
            "status": response.status,
            "changed": data.get("changed"),
            "in_flight_after": inFlight,
            "u_file": git_file(hive, glyphPath("u")) is not None,
            "u_info": "u" in info,
            "u_open": "u" in glyphMap,
            "zadded_file": git_file(hive, glyphPath("zadded")) is not None,
            "zadded_info": "zadded" in info,
            "zadded_open": "zadded" in glyphMap,
            "agree": info == set(glyphMap),
            "log": [m for m, _ in titles_since(hive, hive.extra)],
            "notified": len(received),
        }
        await hive.manager.aclose()
        return found

    return run(go())


def test_restore_font_after_a_glyph_added_meanwhile(tmp_path, monkeypatch):
    found = _restore_font_with_a_glyph_added(tmp_path, monkeypatch, with_job=True)
    assert found["status"] == 200 and found["changed"]
    assert not found["in_flight_after"]  # the restoration came after the commit in flight
    assert found["u_file"] and found["u_info"] and found["u_open"]  # u is back, everywhere
    # The glyph added was committed first (it is in the history), then the
    # whole font went back to the version, which does not have it.
    assert any("zadded" in m for m in found["log"][1:])
    assert found["log"][0].startswith("Restore")
    assert not found["zadded_file"] and not found["zadded_info"] and not found["zadded_open"]
    assert found["agree"]  # git and the open font say the same glyphs
    assert found["notified"]


def test_restore_font_without_a_commit_in_flight(tmp_path, monkeypatch):
    found = _restore_font_with_a_glyph_added(tmp_path, monkeypatch, with_job=False)
    assert found["status"] == 200 and found["changed"]
    assert found["u_file"] and found["u_info"] and found["u_open"] and found["agree"]


# --- Restore of one glyph -----------------------------------------------------------------------


def test_restore_of_a_glyph_comes_after_its_edit_in_waiting(tmp_path):
    hive = make_hive(tmp_path)

    async def go():
        fontHandler, backend, received = await open_font(hive)
        mei = connection("mei")
        glyph = await fontHandler.getGlyph("I", connection=mei)
        assert glyph.layers[LIGHT].glyph.xAdvance == 300
        await fontHandler.editFinal(
            {"p": ["glyphs", "I", "layers", LIGHT, "glyph"], "f": "=", "a": ["xAdvance", 333]},
            {},
            "edit",
            False,
            connection=mei,
        )
        await fontHandler.finishWriting()
        assert glyphPath("I") in backend.tree.pending
        response = await hive.manager.restoreHandler(request("mei", glyph="I", ref=hive.head))
        data = json.loads(response.body)
        cached = (await fontHandler.getGlyph("I", connection=mei)).layers[LIGHT].glyph.xAdvance
        backend.flush()
        final = advance_in(git_file(hive, glyphPath("I")))
        log = [m.splitlines()[0] for m, _ in titles_since(hive, hive.head)]
        await hive.manager.aclose()
        return response.status, data, cached, final, log

    status, data, cached, final, log = run(go())
    assert status == 200 and data["changed"]
    assert log[0].startswith("Restore I") and len(log) == 2  # the edit, then the restoration
    assert cached == 300 and final == 300


# --- the backend itself -------------------------------------------------------------------------


def test_commit_on_top_commits_what_waits_first_and_says_the_branch_moved(tmp_path):
    hive = make_hive(tmp_path)

    async def go():
        fontHandler, backend, _ = await open_font(hive)
        n = await backend.getGlyph("n")
        n.layers[LIGHT].glyph.xAdvance += 1
        await backend.putGlyph("n", n, [])  # waits for the backend
        head = backend.tree.commit_sha
        data = backend.tree.read(glyphPath("I"))
        glyph = json.loads(data)
        glyph["layers"][LIGHT]["glyph"]["xAdvance"] = 250
        changes = {glyphPath("I"): (json.dumps(glyph, indent=0) + "\n").encode()}
        with pytest.raises(RefMovedError):
            await backend.commit_on_top(changes, message="Gesture\n", author=MEI, expected_head=head)
        moved = backend.tree.commit_sha
        nCommitted = not backend.tree.has_pending() and moved != head
        iUntouched = advance_in(git_file(hive, glyphPath("I"))) == 300
        newHead = await backend.commit_on_top(changes, message="Gesture\n", author=MEI, expected_head=moved)
        cached = (await backend.getGlyph("I")).layers[LIGHT].glyph.xAdvance
        await hive.manager.aclose()
        return nCommitted, iUntouched, newHead, backend.tree.commit_sha, cached

    nCommitted, iUntouched, newHead, treeHead, cached = run(go())
    assert nCommitted and iUntouched  # what waited went first; the gesture is not committed
    assert newHead == treeHead and cached == 250


def test_without_an_open_font_the_commit_is_made_in_a_thread(tmp_path, monkeypatch):
    hive = make_hive(tmp_path)
    threads = []
    original = GitRepoStore.commit

    def commit(store, *args, **kwargs):
        threads.append(threading.current_thread().name)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(GitRepoStore, "commit", commit)

    async def go():
        update = await hive.manager.metricsUpdateHandler(request("mei"))
        restore = await hive.manager.restoreHandler(request("mei", glyph="I", ref=hive.head))
        await hive.manager.aclose()
        return update.status, restore.status

    assert run(go()) == (200, 200)
    assert len(threads) == 2
    assert all(t.startswith("hive-commit") for t in threads)
