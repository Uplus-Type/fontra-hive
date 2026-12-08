"""G2-F4 (final verification of G2, 8 Dec 2026): a forced flush (a snapshot, a
glyph's snapshot, the Download of an open branch, a merge, a new branch)
committed what waited on the event loop, under the backend's commit lock:
made while *Update metrics* of 5,000 glyphs committed in the backend's
thread, it waited there for the gesture's commit, and the loop with it,
1.05 to 1.11 s.

Now these routes commit what waits with ``await
backend.commit_in_background()``: after the commit in flight, in the commit
thread; the event loop never takes the commit lock for them. The proof's
bench, turned round: the loop does not wait more than 100 ms.

Python's garbage collector, when it makes a full pass, stops every thread
the time it looks at every object of the process: in a long session of
tests, 50 to 100 ms that are not the route's. As in the test of G2-R3, what
the earlier tests left is frozen (``gc.freeze``) for the measure; the
longest pause of the collector is measured beside it."""

import asyncio
import copy
import gc
import inspect
import pathlib
import sys
import time

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from final_g2_bench import (  # noqa: E402
    N_BIG,
    Ticker,
    big_package,
    call,
    make_hive,
    measure,
    open_font,
    request,
    run,
    watch_gesture_commits,
)

from fontra_hive.projectmanager import DevHiveProjectManager  # noqa: E402

class CollectorPauses:
    """The longest pause of the garbage collector (gc.callbacks)."""

    def __init__(self):
        self.longest = 0.0
        self.started = None

    def __call__(self, phase, info):
        if phase == "start":
            self.started = time.perf_counter()
        elif self.started is not None:
            self.longest = max(self.longest, time.perf_counter() - self.started)
            self.started = None


SCENES = {
    "snapshot": lambda m: m.snapshotHandler(request("jeremie", method="POST", name="Final")),
    "glyph-snapshot": lambda m: m.glyphSnapshotHandler(request("jeremie", method="POST", name="H now", glyph="H")),
    "new-branch": lambda m: m.createBranchHandler(request("jeremie", method="POST", name="later")),
}


@pytest.mark.parametrize("scene", sorted(SCENES))
def test_a_forced_flush_during_the_gesture_commit_leaves_the_loop_free(tmp_path, monkeypatch, scene):
    """Update metrics of N_BIG glyphs commits in the backend's thread; the
    route ``scene`` is asked as soon as that commit begins: both answer, and
    the event loop waits less than 100 ms."""
    package = big_package(tmp_path)
    started = watch_gesture_commits(monkeypatch)
    hive = make_hive(tmp_path, package)

    async def go():
        fontHandler, backend, _ = await open_font(hive)
        await backend.glyphDependencies
        started.clear()
        pauses = CollectorPauses()
        gc.collect()
        gc.freeze()  # what earlier tests left is not looked at again
        gc.callbacks.append(pauses)
        try:
            ticker = Ticker().start()
            await asyncio.sleep(0.05)
            task = asyncio.ensure_future(call(hive.manager.metricsUpdateHandler(request("mei", method="POST"))))
            while not started.is_set():
                await asyncio.sleep(0.001)
            asked, _ = await call(SCENES[scene](hive.manager))
            update, _ = await task
            longest = await ticker.stop()
        finally:
            gc.callbacks.remove(pauses)
            gc.unfreeze()
        await hive.manager.aclose()
        return update, asked, longest, round(pauses.longest, 3)

    update, asked, longest, collector = run(go())
    measure("final_g2_f4", scene=scene, glyphs=N_BIG, update=update, asked=asked, loop_blocked=longest,
            longest_collector_pause=collector)
    assert update == 200 and asked == 200
    assert longest < 0.1


@pytest.mark.parametrize(
    "handler", ["snapshotHandler", "glyphSnapshotHandler", "createBranchHandler", "exportHandler", "mergeHandler"]
)
def test_no_route_flushes_on_the_loop(handler):
    """The Download and the merge too: what waits goes through
    commit_in_background, never through flush() on the event loop."""
    source = inspect.getsource(getattr(DevHiveProjectManager, handler))
    assert ".flush()" not in source
    assert "commit_in_background()" in source


def test_flush_branch_commits_in_the_thread(tmp_path):
    """flushBranch (an import into a new branch, into the default branch):
    a coroutine, what waits committed in the backend's commit thread."""
    import threading

    from final_g2_bench import write_package

    from fontra_hive.gitstore import GitRepoStore

    assert inspect.iscoroutinefunction(DevHiveProjectManager.flushBranch)
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    threads = []
    original = GitRepoStore.commit

    def commit(store, *args, **kwargs):
        threads.append(threading.current_thread() is threading.main_thread())
        return original(store, *args, **kwargs)

    async def go():
        fontHandler, backend, _ = await open_font(hive)
        glyph = copy.deepcopy(await backend.getGlyph("n"))
        glyph.customData = {"com.example.flush": 1}
        await backend.putGlyph("n", glyph, (await backend.getGlyphMap())["n"])
        GitRepoStore.commit = commit
        try:
            found = await hive.manager.flushBranch(hive.root / "Metrics.git", "main")
        finally:
            GitRepoStore.commit = original
        pending = backend.tree.has_pending()
        await hive.manager.aclose()
        return found is backend, pending

    same, pending = run(go())
    assert same and not pending
    assert threads and not any(threads)  # never on the event loop's thread
