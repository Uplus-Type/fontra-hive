"""G2-R3 (re-verification of G2, 8 Dec 2026): the commit of *Update metrics*
of the whole font was made on the event loop, and the reload after it read
every glyph changed again, on the loop, for its components: 5,000 glyphs
that follow ``H`` blocked the whole server 1.25 to 1.41 s, at the right
``edit``, as often as one liked.

Now the commit is made by the open font's backend in its commit thread
(``GitFontraBackend.commit_on_top``), with the new head's listing and the
components of the glyphs it changed read there too: the event loop only
puts them in place, and tells the editors. Without an open font, the commit
is made in a commit thread as well. The measure's bench, turned round.

What the event loop still does (the tree's listing, the reload, the
editors told) takes about 15 ms. A full pass of Python's garbage collector,
started by any thread, holds every thread for as long as it takes to look
at every object of the process: in a long session of tests, about 100 ms.
That is not the gesture's: the objects of the tests before are frozen
(``gc.freeze``) for the measure, those of the gesture are not."""

import asyncio
import copy
import gc
import json
import pathlib
import sys
import threading
import time
import types

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from conftest import run  # noqa: E402
from fontra_hive.access import DevDirectory, token_for  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import DEV_USER_COOKIE, DevHiveProjectManager  # noqa: E402
from test_metrics_keys import CASES, write_package  # noqa: E402

ME = Signature("Import", "import@example.com")
LOOP_LATENCY = 0.1  # what the event loop may wait, at most
N = 5000

USERS = {
    "users": {"jeremie": {"name": "Jérémie Hornus"}, "mei": {"name": "Mei Chen"}},
    "organizations": {
        "uplustype": {"name": "U+Type", "members": {"jeremie": "owner"}, "base_role": "designer"}
    },
    "projects": {"Metrics": {"owner": "uplustype", "collaborators": {"mei": "manager"}}},
}


def keyed(keys, ink=(100, 200), width=300, components=None):
    layer = {"ink": list(ink), "width": width}
    if components:
        layer["components"] = components
    return {"keys": keys, "layers": {k: copy.deepcopy(layer) for k in ("light", "bold")}}


def big_font(folder, n):
    data = copy.deepcopy({k: CASES[k] for k in ("axis", "sources")})
    data["glyphs"] = {"H": copy.deepcopy(CASES["glyphs"]["H"]), "dot": copy.deepcopy(CASES["glyphs"]["dot"])}
    for i in range(n):
        data["glyphs"][f"g{i:05d}"] = keyed({"left": "=H", "right": "=H"})
    # One that uses a component: "glyphs using dot" must still say it.
    data["glyphs"]["gdot"] = keyed({"left": "=H"}, components=[{"name": "dot", "x": 10}])
    return write_package(folder, data)


def make_hive(tmp_path, n):
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Metrics.git")
    store.import_directory(big_font(tmp_path / "big.fontra", n), message="Import", author=ME)
    store.close()
    users = tmp_path / "hive-dev-users.json"
    users.write_text(json.dumps(USERS), encoding="utf-8")
    return DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=60.0)


def request(user, method="POST", **query):
    return types.SimpleNamespace(match_info={"name": "Metrics"}, query=query,
                                 cookies={DEV_USER_COOKIE: user}, headers={},
                                 host="localhost:8000", method=method)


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


def test_update_metrics_of_5000_glyphs_leaves_the_loop_free(tmp_path, monkeypatch):
    manager = make_hive(tmp_path, N)
    onLoop = []
    original = GitRepoStore.commit

    def commit(store, *args, **kwargs):
        if threading.current_thread() is threading.main_thread():
            onLoop.append(True)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(GitRepoStore, "commit", commit)

    async def go():
        fontHandler = await manager.getRemoteSubject("Metrics", token_for("mei"))
        backend = fontHandler.backend
        received = []

        async def callback(pattern):
            received.append(pattern)

        await backend.watchExternalChanges(callback)
        await backend.glyphDependencies  # read once, as an open font has it
        gc.collect()
        gc.freeze()  # what earlier tests left is not looked at again
        try:
            ticker = Ticker().start()
            await asyncio.sleep(0.05)
            response = await manager.metricsUpdateHandler(request("mei"))
            longest = await ticker.stop()
        finally:
            gc.unfreeze()
        data = json.loads(response.body)
        usingDot = await backend.findGlyphsThatUseGlyph("dot")
        g = await backend.getGlyph("g00000")
        headOk = backend.tree.commit_sha == data["head"]
        await manager.aclose()
        return response.status, data, longest, usingDot, g, headOk, received

    status, data, longest, usingDot, g, headOk, received = run(go())
    assert status == 200 and data["changed"] and data["glyphs"] == N + 1
    assert not onLoop  # no commit on the event loop
    assert longest < LOOP_LATENCY, longest
    assert headOk and received  # the open font has it, the editors were told
    assert "gdot" in usingDot  # the components, read in the thread, are right
    assert g.layers["light/foreground"].glyph.xAdvance != 300
