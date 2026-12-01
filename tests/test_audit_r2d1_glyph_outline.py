"""R2D-1 (security audit of R2d, 1 Dec 2026), the drawing of a version by
the server: the audit's proofs, turned round.

``glyph-outline`` drew nested components without limit: a glyph that uses
another twice, which uses another twice… cost twice as much at each level
(47 min at 26 levels, by extrapolation), and an observer could ask for it.
Now the server draws as the browser does, 8 levels of components, and at
most 20,000 contours: beyond, the drawing is simplified and says so
(``simplified``, ``simplification``), a component too deep drawn as its box.
And a computation that outruns its time limit keeps its person's place
until its thread ends (test_audit_r2d1_history_work.py for HistoryWork
alone; here through the route)."""

import asyncio
import json
import threading
import time

import pytest

pytest.importorskip("fontra")

from aiohttp import web  # noqa: E402

from fontra_hive import projectmanager as pm  # noqa: E402
from fontra_hive import versionglyph  # noqa: E402
from fontra_hive.projectmanager import glyphPath  # noqa: E402
from r2d_bench import (  # noqa: E402
    TRANSFORM,
    bomb,
    bomb_files,
    call,
    cjk_project,
    dump,
    run,
    square,
    store_of,
)
from test_partial_merge import ANA, LIGHT  # noqa: E402

DEPTH = 30


def glyph(name, components=(), contours=()):
    return dump(
        {
            "name": name,
            "sources": [{"name": "Light", "layerName": LIGHT, "locationBase": LIGHT}],
            "layers": {
                LIGHT: {
                    "glyph": {
                        "xAdvance": 500,
                        "path": {"contours": list(contours)},
                        "components": [
                            {
                                "name": c,
                                "transformation": dict(TRANSFORM, translateX=dx),
                                "location": {},
                            }
                            for c, dx in components
                        ],
                    }
                }
            },
        }
    )


@pytest.fixture
def bombed(tmp_path):
    manager = cjk_project(tmp_path, n=50, work=False)
    store = store_of(manager)
    try:
        head = store.commit(bomb_files(DEPTH), branch="main", message="Bomb", author=ANA)
    finally:
        store.close()
    return manager, head


def test_thirty_levels_are_drawn_in_well_under_a_second(bombed):
    manager, head = bombed
    store = store_of(manager)
    try:
        started = time.perf_counter()
        result = versionglyph.glyph_outline(store, head, bomb(0))
        seconds = time.perf_counter() - started
    finally:
        store.close()
    assert seconds < 1.0
    assert result["simplified"] is True
    assert "more than 8 levels deep are drawn as their boxes" in result["simplification"]
    # 8 levels drawn (2^8 glyphs at the eighth), each of their two
    # components a box: 512 rectangles.
    assert len(result["contours"]) == 2**9
    box = result["contours"][0]["points"]
    xs = sorted({p["x"] for p in box})
    ys = sorted({p["y"] for p in box})
    # bomb09 holds 2^21 squares of 10, each one unit to the right of the
    # other: its box is 10 + 21 wide, 10 high.
    assert xs[1] - xs[0] == 10 + (DEPTH - 9) and ys == [0, 10]


def test_eight_levels_are_drawn_as_they_are(tmp_path):
    manager = cjk_project(tmp_path, n=50, work=False)
    store = store_of(manager)
    try:
        head = store.commit(bomb_files(8), branch="main", message="Eight", author=ANA)
        result = versionglyph.glyph_outline(store, head, bomb(0))
    finally:
        store.close()
    assert result["simplified"] is False and result["simplification"] is None
    assert len(result["contours"]) == 2**8


def test_the_drawing_stops_at_twenty_thousand_contours(tmp_path):
    """Two levels, 200 components of 200 squares: 40,000 contours."""
    manager = cjk_project(tmp_path, n=50, work=False)
    store = store_of(manager)
    try:
        files = {
            glyphPath("dot"): glyph("dot", contours=[square()]),
            glyphPath("row"): glyph("row", components=[("dot", i) for i in range(200)]),
            glyphPath("wide"): glyph("wide", components=[("row", i) for i in range(200)]),
        }
        head = store.commit(files, branch="main", message="Wide", author=ANA)
        started = time.perf_counter()
        result = versionglyph.glyph_outline(store, head, "wide")
        seconds = time.perf_counter() - started
    finally:
        store.close()
    assert result["simplified"] is True
    assert "stops at 20,000 contours" in result["simplification"]
    assert 0 < len(result["contours"]) <= versionglyph.MAX_CONTOURS
    assert seconds < 5.0


def test_a_cycle_is_said_and_stopped(tmp_path):
    manager = cjk_project(tmp_path, n=50, work=False)
    store = store_of(manager)
    try:
        files = {
            glyphPath("ping"): glyph("ping", components=[("pong", 0)], contours=[square()]),
            glyphPath("pong"): glyph("pong", components=[("ping", 0)], contours=[square(20)]),
        }
        head = store.commit(files, branch="main", message="Cycle", author=ANA)
        result = versionglyph.glyph_outline(store, head, "ping")
    finally:
        store.close()
    assert len(result["contours"]) == 2
    assert any("cyclical" in e for e in result["errors"])


def test_an_observer_asks_the_route_and_gets_the_simplified_drawing(bombed):
    manager, _ = bombed

    async def go():
        started = time.perf_counter()
        answer = await call(
            manager.glyphOutlineHandler,
            who="olga",
            glyph=bomb(0),
            ref="main",
            location=json.dumps({"weight": 300}),
        )
        return answer, time.perf_counter() - started

    answer, seconds = run(go())
    manager.historyWork.shutdown()
    assert seconds < 1.0
    assert answer["simplified"] is True and answer["simplification"]


def test_one_reader_no_longer_holds_every_thread(bombed, monkeypatch):
    """The audit's second proof, turned round: Olga's drawings outrun the
    time limit (a drawing made slow on purpose: the budget makes a real one
    quick); after two 503s her two places stay taken while the threads run,
    the next request gets 429, and Mei's history is answered at once."""
    manager, _ = bombed
    gate = threading.Event()
    monkeypatch.setattr(pm, "GLYPH_OUTLINE_SECONDS", 0.2)
    monkeypatch.setattr(manager, "_glyphOutline", lambda *args: gate.wait(10))

    async def go():
        async def outline(i):
            try:
                await call(
                    manager.glyphOutlineHandler,
                    who="olga",
                    glyph=bomb(0),
                    ref="main",
                    location=json.dumps({"weight": 300 + i}),
                )
                return "drawn"
            except web.HTTPServiceUnavailable:
                return "too long"
            except web.HTTPTooManyRequests:
                return "busy"

        first = await asyncio.gather(outline(1), outline(2))
        held = manager.historyWork.busy("olga")
        third = await outline(3)
        started = time.perf_counter()
        await manager.historyWork.run("mei", None, lambda: None)
        waited = time.perf_counter() - started
        gate.set()
        for _ in range(200):
            if manager.historyWork.busy("olga") == 0:
                break
            await asyncio.sleep(0.01)
        return first, held, third, waited, manager.historyWork.busy("olga")

    try:
        first, held, third, waited, after = run(go())
    finally:
        gate.set()
        manager.historyWork.shutdown()
    assert first == ["too long", "too long"]
    assert held == 2
    assert third == "busy"
    assert waited < 0.5
    assert after == 0
