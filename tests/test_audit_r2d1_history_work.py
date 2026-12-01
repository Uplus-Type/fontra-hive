"""R2D-1 (security audit of R2d, 1 Dec 2026), the history's places: the
audit's proof, turned round.

A computation that outruns its time limit cannot be stopped: its thread
runs on. Before, the person's place was given back with the 503, so that
one person (an observer, say) could send again and hold every thread of
:class:`fontra_hive.historywork.HistoryWork`, and the history of everyone
else waited. Now the place is given back when the thread ends: after two
503s, Olga still has her two places, a third request gets 429, and Mei's
history is answered at once by the thread left to the others."""

import asyncio
import threading
import time

import pytest
from aiohttp import web

from fontra_hive.historywork import BUSY, HistoryWork, TooLong


def test_a_computation_that_took_too_long_keeps_its_place_until_it_ends():
    work = HistoryWork(threads=3, perPerson=2)
    gate = threading.Event()

    async def go():
        async def olga():
            try:
                await work.run("olga", None, gate.wait, 10, timeout=0.1)
                return "drawn"
            except TooLong:
                return "too long"

        first = await asyncio.gather(olga(), olga())
        held = work.busy("olga")
        # A third request while her two threads run on: refused at once.
        started = time.perf_counter()
        with pytest.raises(web.HTTPTooManyRequests) as refused:
            await work.run("olga", None, gate.wait, 10, timeout=0.1)
        refusedIn = time.perf_counter() - started
        # Mei's history: the third thread is still the others'.
        started = time.perf_counter()
        await work.run("mei", None, lambda: None)
        waited = time.perf_counter() - started
        gate.set()
        for _ in range(100):
            if work.busy("olga") == 0:
                break
            await asyncio.sleep(0.01)
        return first, held, refused.value, refusedIn, waited, work.busy("olga")

    try:
        first, held, refused, refusedIn, waited, after = asyncio.run(go())
    finally:
        work.shutdown()
    assert first == ["too long", "too long"]
    assert held == 2  # her places stay taken while the threads run
    assert refused.text == BUSY and refusedIn < 0.5
    assert waited < 0.5  # RV-4 holds: the history answers at once
    assert after == 0  # the threads ended: her places are back


def test_a_shared_computation_counts_for_everyone_who_waits_on_it():
    """Identical requests share one thread: each person's place stays
    taken until that thread ends, even when they stopped waiting."""
    work = HistoryWork(threads=3, perPerson=2)
    gate = threading.Event()

    async def go():
        async def ask(who):
            try:
                return await work.run(who, "k", gate.wait, 10, timeout=0.1)
            except TooLong:
                return "too long"

        answers = await asyncio.gather(ask("olga"), ask("ana"))
        during = (work.busy("olga"), work.busy("ana"))
        gate.set()
        for _ in range(100):
            if not work.busy("olga") and not work.busy("ana"):
                break
            await asyncio.sleep(0.01)
        return answers, during, (work.busy("olga"), work.busy("ana"))

    try:
        answers, during, after = asyncio.run(go())
    finally:
        work.shutdown()
    assert answers == ["too long", "too long"]
    assert during == (1, 1)
    assert after == (0, 0)


def test_a_request_that_goes_away_while_queued_is_never_computed():
    """The place of a request cancelled in the queue is given back, and its
    computation never starts."""
    work = HistoryWork(threads=1, perPerson=2)
    gate = threading.Event()
    calls = []

    async def go():
        running = asyncio.ensure_future(work.run("ana", None, gate.wait, 10))
        await asyncio.sleep(0.05)
        queued = asyncio.ensure_future(work.run("olga", None, calls.append, 1))
        await asyncio.sleep(0.05)
        queued.cancel()
        await asyncio.sleep(0.05)
        busy = work.busy("olga")
        gate.set()
        await running
        await asyncio.sleep(0.05)
        return busy

    try:
        busy = asyncio.run(go())
    finally:
        work.shutdown()
    assert busy == 0
    assert calls == []


def test_an_answer_in_time_gives_the_place_back_at_once():
    work = HistoryWork(threads=2, perPerson=2)

    async def go():
        answers = [await work.run("olga", None, lambda i=i: i, timeout=1) for i in range(5)]
        return answers, work.busy("olga")

    try:
        answers, busy = asyncio.run(go())
    finally:
        work.shutdown()
    assert answers == [0, 1, 2, 3, 4]
    assert busy == 0
