"""G2-4 (security audit of G2, 7 Dec 2026): each question of the GlyphsApp
panel (``GET …/metrics``, 600 ms after each pause of an edit; and
``glyphs-file``) committed the edits in waiting of the whole branch, on the
event loop: one commit per pause instead of one per interval, the server
frozen for the time of a commit (most of a second for a CJK font), and a
reader could force them. The audit's bench, turned round.

Now the routes of the panel read the branch as committed and commit
nothing; *Update metrics* of the whole font keeps committing the edits in
waiting first, in the backend's commit thread, off the loop."""

import asyncio
import copy
import json
import pathlib
import sys
import threading
import time
import types

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from conftest import as_imported, run  # noqa: E402
from fontra_hive.access import DevDirectory, token_for  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import (  # noqa: E402
    DEV_USER_COOKIE,
    DevHiveProjectManager,
    glyphPath,
)
from test_metrics_keys import write_package  # noqa: E402

ME = Signature("Import", "import@example.com")
LATENCY = 0.1  # seconds: the loop's longest wait allowed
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


def make_hive(tmp_path):
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Metrics.git")
    store.import_directory(as_imported(write_package(tmp_path / "package.fontra")), message="Import", author=ME)
    head = store.head("main")
    store.close()
    users = tmp_path / "hive-dev-users.json"
    users.write_text(json.dumps(USERS), encoding="utf-8")
    manager = DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=60.0)
    return types.SimpleNamespace(root=root, manager=manager, head=head)


def request(user, method="GET", **query):
    return types.SimpleNamespace(
        match_info={"name": "Metrics"},
        query=query,
        cookies={DEV_USER_COOKIE: user},
        headers={},
        host="localhost:8000",
        method=method,
    )


class Ticker:
    """The longest the event loop went without running a 10 ms sleeper."""

    def __init__(self):
        self.longest = 0.0
        self.on = True

    async def run(self):
        last = time.perf_counter()
        while self.on:
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            self.longest = max(self.longest, now - last - 0.01)
            last = now

    def start(self):
        self.task = asyncio.ensure_future(self.run())
        return self

    async def stop(self):
        self.on = False
        await self.task
        return self.longest


def slow_commits(monkeypatch):
    """Every commit takes 0.3 s (a large font) and says in which thread it ran."""
    threads = []
    original = GitRepoStore.commit

    def commit(store, *args, **kwargs):
        threads.append(threading.current_thread().name)
        time.sleep(0.3)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(GitRepoStore, "commit", commit)
    return threads


async def edit_n(backend):
    n = copy.deepcopy(await backend.getGlyph("n"))
    n.layers[LIGHT].glyph.xAdvance += 1
    await backend.putGlyph("n", n, [])
    return n.layers[LIGHT].glyph.xAdvance


@pytest.mark.parametrize("route", ["metrics", "glyphs-file"])
def test_three_edits_three_questions_no_commit(tmp_path, monkeypatch, route):
    hive = make_hive(tmp_path)
    threads = slow_commits(monkeypatch)

    async def go():
        manager = hive.manager
        fontHandler = await manager.getRemoteSubject("Metrics", token_for("mei"))
        backend = fontHandler.backend
        longest = 0.0
        for _ in range(3):
            await edit_n(backend)
            ticker = Ticker().start()
            await asyncio.sleep(0.05)
            # rita (reviewer) asks, as the panel does 600 ms after an edit
            if route == "metrics":
                response = await manager.metricsHandler(request("rita", glyphs=json.dumps(["I"])))
            else:
                response = await manager.glyphsFileHandler(request("rita"))
            longest = max(longest, await ticker.stop())
            assert response.status == 200
        store = GitRepoStore.open(hive.root / "Metrics.git")
        try:
            commits = len(store.commits_between(hive.head, store.head("main")))
        finally:
            store.close()
        madeBefore = list(threads)
        await manager.aclose()
        return commits, madeBefore, longest

    commits, madeBefore, longest = run(go())
    assert commits == 0 and madeBefore == []  # the timer, at 60 s, made none either
    assert longest < LATENCY


def test_the_answer_is_the_branch_as_committed(tmp_path):
    hive = make_hive(tmp_path)

    async def go():
        manager = hive.manager
        fontHandler = await manager.getRemoteSubject("Metrics", token_for("mei"))
        backend = fontHandler.backend
        response = await manager.metricsHandler(request("rita", glyphs=json.dumps(["I"])))
        before = json.loads(response.body)
        await edit_n(backend)
        response = await manager.metricsHandler(request("rita", glyphs=json.dumps(["I"])))
        pending = json.loads(response.body)
        await backend.commit_in_background()
        response = await manager.metricsHandler(request("rita", glyphs=json.dumps(["I"])))
        committed = json.loads(response.body)
        await manager.aclose()
        return before, pending, committed

    before, pending, committed = run(go())
    assert pending["head"] == before["head"]  # nothing committed by the question
    assert committed["head"] != before["head"]  # the backend's commit, then seen


def test_update_metrics_commits_the_edits_in_waiting_off_the_loop(tmp_path, monkeypatch):
    hive = make_hive(tmp_path)
    threads = slow_commits(monkeypatch)

    async def go():
        manager = hive.manager
        fontHandler = await manager.getRemoteSubject("Metrics", token_for("mei"))
        backend = fontHandler.backend
        width = await edit_n(backend)
        ticker = Ticker().start()
        await asyncio.sleep(0.05)
        task = asyncio.ensure_future(manager.metricsUpdateHandler(request("mei", method="POST")))
        while not threads:  # the edit of n, committed first
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.25)  # during that commit, the loop answers
        longestDuringFlush = await ticker.stop()
        response = await task
        store = GitRepoStore.open(hive.root / "Metrics.git")
        try:
            head = store.head("main")
            n = json.loads(store.read_file(head, glyphPath("n")))
            commits = store.commits_between(hive.head, head)
        finally:
            store.close()
        await manager.aclose()
        return width, response, n, len(commits), longestDuringFlush

    width, response, n, commits, longest = run(go())
    assert response.status == 200 and json.loads(response.body)["changed"] is True
    assert n["layers"][LIGHT]["glyph"]["xAdvance"] == width  # nothing lost
    assert commits == 2  # the edit of n, then Update metrics
    assert threads[0].startswith("hive-commit")  # the edit's commit: the commit thread
    assert threads[0] != threading.main_thread().name
    assert longest < LATENCY
