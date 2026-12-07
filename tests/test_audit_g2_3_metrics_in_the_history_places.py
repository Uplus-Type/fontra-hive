"""G2-3 (security audit of G2, 7 Dec 2026): the computations of the metrics
keys (``GET …/metrics``, *Update metrics*) and ``glyphs-file`` took the
default pool of threads, the one push, pull, import and Try wait for,
without a limit per person: 22 requests of one reviewer made an empty
``asyncio.to_thread`` wait 12 to 15 s. The audit's measure, turned round.

Now they run in the history's executor (``HistoryWork``, the module of
R2D-1 and R2D-2): two computations at once per person (429 beyond),
identical requests shared, a time limit (``METRICS_SECONDS``)."""

import asyncio
import copy
import json
import os
import pathlib
import sys
import threading
import time
import types

import pytest

pytest.importorskip("fontra")
from aiohttp import web  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from conftest import run  # noqa: E402
from fontra_hive import metricskeys as mk  # noqa: E402
from fontra_hive import projectmanager  # noqa: E402
from fontra_hive.access import DevDirectory  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.historywork import BUSY, PER_PERSON  # noqa: E402
from fontra_hive.projectmanager import DEV_USER_COOKIE, DevHiveProjectManager  # noqa: E402
from test_metrics_keys import CASES, write_package  # noqa: E402

ME = Signature("Import", "import@example.com")
LATENCY = 0.1  # seconds: the longest an empty to_thread may wait
PEOPLE = [f"reader{i:02d}" for i in range(20)]

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie Hornus"},
        "mei": {"name": "Mei Chen"},
        "rita": {"name": "Rita Reviewer"},
        **{p: {"name": p.title()} for p in PEOPLE},
    },
    "organizations": {
        "uplustype": {"name": "U+Type", "members": {"jeremie": "owner"}, "base_role": "designer"}
    },
    "projects": {
        "Metrics": {
            "owner": "uplustype",
            "collaborators": {"mei": "manager", "rita": "reviewer", **{p: "reviewer" for p in PEOPLE}},
        },
    },
}

H = copy.deepcopy(CASES["glyphs"]["H"])
N_BIG = 800


def keyed(keys, ink=(100, 200), width=300):
    return {
        "keys": keys,
        "layers": {
            "light": {"ink": list(ink), "width": width},
            "bold": {"ink": list(ink), "width": width},
        },
    }


def big_package(folder):
    data = copy.deepcopy({k: CASES[k] for k in ("axis", "sources")})
    data["glyphs"] = {"H": H, **{f"g{i:05d}": keyed({"left": "=H", "right": "=H"}) for i in range(N_BIG)}}
    return write_package(folder, data)


def make_hive(tmp_path, package=None):
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Metrics.git")
    store.import_directory(package or write_package(tmp_path / "package.fontra"), message="Import", author=ME)
    store.close()
    users = tmp_path / "hive-dev-users.json"
    users.write_text(json.dumps(USERS), encoding="utf-8")
    return DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=60.0)


def request(user, method="GET", **query):
    return types.SimpleNamespace(
        match_info={"name": "Metrics"},
        query=query,
        cookies={DEV_USER_COOKIE: user},
        headers={},
        host="localhost:8000",
        method=method,
    )


def blocked_compute(monkeypatch):
    """mk.compute waits for ``release``; ``entered`` counts the calls."""
    release = threading.Event()
    entered = []
    original = mk.compute

    def compute(*args, **kwargs):
        entered.append(threading.current_thread().name)
        release.wait(20)
        return original(*args, **kwargs)

    monkeypatch.setattr(mk, "compute", compute)
    return release, entered


@pytest.mark.parametrize("glyphs", [None, json.dumps(["I"])], ids=["whole-font", "one-glyph"])
def test_a_third_request_of_one_person_gets_429(tmp_path, monkeypatch, glyphs):
    manager = make_hive(tmp_path)
    release, entered = blocked_compute(monkeypatch)
    query = {} if glyphs is None else {"glyphs": glyphs}

    async def go():
        tasks = [asyncio.ensure_future(manager.metricsHandler(request("rita", **query))) for _ in range(3)]
        while not entered:
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.05)
        third = tasks[2]
        assert third.done()
        refused = third.exception()
        release.set()
        first = await tasks[0]
        second = await tasks[1]
        await manager.aclose()
        return refused, first, second

    refused, first, second = run(go())
    assert PER_PERSON == 2
    assert isinstance(refused, web.HTTPTooManyRequests) and refused.text == BUSY
    assert first.status == 200 and second.status == 200
    assert json.loads(first.body) == json.loads(second.body)  # one computation, shared
    assert all(name.startswith("hive-history") for name in entered)


def test_update_metrics_takes_a_place_of_the_person(tmp_path, monkeypatch):
    manager = make_hive(tmp_path)
    release, entered = blocked_compute(monkeypatch)

    async def go():
        a = asyncio.ensure_future(manager.metricsHandler(request("mei")))
        b = asyncio.ensure_future(manager.metricsHandler(request("mei", glyphs=json.dumps(["I"]))))
        while len(entered) < 2:
            await asyncio.sleep(0.005)
        with pytest.raises(web.HTTPTooManyRequests):
            await manager.metricsUpdateHandler(request("mei", method="POST"))
        release.set()
        await asyncio.gather(a, b)
        response = await manager.metricsUpdateHandler(request("mei", method="POST"))
        await manager.aclose()
        return response

    response = run(go())
    assert response.status == 200 and json.loads(response.body)["changed"] is True
    assert sum(name.startswith("hive-history") for name in entered) == len(entered) == 3


def test_a_computation_that_takes_too_long_is_said(tmp_path, monkeypatch):
    manager = make_hive(tmp_path)
    monkeypatch.setattr(projectmanager, "METRICS_SECONDS", 0.05)
    original = mk.compute

    def slow(*args, **kwargs):
        time.sleep(0.5)
        return original(*args, **kwargs)

    monkeypatch.setattr(mk, "compute", slow)

    async def go():
        try:
            for call in (
                lambda: manager.metricsHandler(request("rita")),
                lambda: manager.metricsUpdateHandler(request("mei", method="POST")),
            ):
                with pytest.raises(web.HTTPServiceUnavailable) as refused:
                    await call()
                assert refused.value.text == projectmanager.METRICS_TOO_LONG
        finally:
            await asyncio.sleep(0.6)  # the threads end
            await manager.aclose()

    run(go())


def test_twenty_people_leave_the_default_pool_alone(tmp_path):
    manager = make_hive(tmp_path, big_package(tmp_path / "big.fontra"))
    names = ["H"] + [f"g{i:05d}" for i in range(N_BIG)]

    async def go():
        # Twenty people, twenty different questions (nothing shared).
        tasks = [
            asyncio.ensure_future(
                manager.metricsHandler(request(p, glyphs=json.dumps(names[i * 30 : i * 30 + 300])))
            )
            for i, p in enumerate(PEOPLE)
        ]
        await asyncio.sleep(0.3)
        waits = []
        for _ in range(5):
            started = time.perf_counter()
            await asyncio.to_thread(lambda: None)  # what push, pull, import and Try wait for
            waits.append(time.perf_counter() - started)
            await asyncio.sleep(0.05)
        results = await asyncio.gather(*tasks, return_exceptions=True)
        await manager.aclose()
        return waits, results

    waits, results = run(go())
    assert all(getattr(r, "status", None) == 200 for r in results), results
    assert max(waits) < LATENCY, waits


def test_one_reader_cannot_fill_the_default_pool(tmp_path):
    """The audit's bench: 22 whole-font requests of one reviewer, more
    than the default pool has threads. All but two are refused at once,
    and an empty to_thread does not wait."""
    manager = make_hive(tmp_path, big_package(tmp_path / "big.fontra"))
    pool = min(32, (os.cpu_count() or 1) + 4)  # asyncio's default executor

    async def go():
        tasks = [asyncio.ensure_future(manager.metricsHandler(request("rita"))) for _ in range(pool + 2)]
        await asyncio.sleep(0.3)
        started = time.perf_counter()
        await asyncio.to_thread(lambda: None)
        waited = time.perf_counter() - started
        results = await asyncio.gather(*tasks, return_exceptions=True)
        await manager.aclose()
        return waited, results

    waited, results = run(go())
    statuses = [getattr(r, "status", type(r).__name__) for r in results]
    assert statuses.count(200) == PER_PERSON
    assert statuses.count(429) == len(statuses) - PER_PERSON
    assert waited < LATENCY
