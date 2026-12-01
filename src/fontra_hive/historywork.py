"""The heavy reading of a font's history, kept apart from everything else.

Describing the history (``fontdiff``) is pure Python: while it runs in a
thread it holds the GIL, and a thread pool shared with push, pull, import
and Try lets one person who sends many requests make the whole Instance
wait. :class:`HistoryWork` runs these computations (the history, the font
diff, the merge preview and the merge's domain check):

- in an executor of their own, small (:data:`THREADS`): push, pull, import
  and Try keep the default pool;
- the merges (their previews, their preparation, ``dryRun`` included, their
  commits, what a branch has left) are ``heavy``: they run in a second
  executor of :data:`HEAVY_THREADS`, so that however many people merge at
  once, the history, the font diffs and the drawings keep their own
  threads (audit R2D-2: two people's dry runs no longer make a third
  person's history wait);
- at most :data:`PER_PERSON` at once for one person, who gets 429 with
  :data:`BUSY` beyond (``asyncio.Semaphore``-like, without waiting);
- identical requests in progress (same key) share one computation;
- a time limit, when one is given, counted from the start of the
  computation, never from the moment the request entered the queue: a
  request that only waited is never told it takes too long;
- a person's place is given back when the **thread** ends, not when the
  answer leaves: a computation that outran its time limit (or whose
  request went away) cannot be stopped and goes on in its thread, and it
  still counts among the person's places until it ends (audit R2D-1).
  So one person never holds every thread, even by sending again what took
  too long;
- the computations running are counted (:mod:`fontra_hive.yielding`): a
  long one (a merge preview of a CJK branch) rests now and then while
  another runs, so that a short one is not made to wait.
"""

from __future__ import annotations

import asyncio
import collections
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Hashable

from aiohttp import web

from . import yielding

# One person never holds every thread: one is always left to the others.
THREADS = 3
PER_PERSON = 2
assert PER_PERSON < THREADS
# The merges' own threads (heavy=True), beside the THREADS of the rest.
HEAVY_THREADS = 2
BUSY = "Hive is still working on your last request. Try again in a moment."


class TooLong(Exception):
    """The computation ran longer than its time limit."""


class _Job:
    """One computation in a thread: ``thread`` (concurrent.futures), done
    when the thread is; ``work``, the same for the event loop; ``started``,
    when the thread began (time.monotonic())."""

    def __init__(self, executor: ThreadPoolExecutor, function, args):
        loop = asyncio.get_running_loop()
        self.started: asyncio.Future = loop.create_future()

        def call():
            try:
                loop.call_soon_threadsafe(_set, self.started, time.monotonic())
            except RuntimeError:  # the loop is gone: nobody waits any more
                pass
            # Counted while it runs: the long ones make room (yielding.pause).
            yielding.working(1)
            try:
                return function(*args)
            finally:
                yielding.working(-1)

        self.thread: Future = executor.submit(call)
        self.work: asyncio.Future = asyncio.wrap_future(self.thread, loop=loop)
        self.work.add_done_callback(_consume)


class HistoryWork:
    def __init__(
        self,
        threads: int = THREADS,
        perPerson: int = PER_PERSON,
        heavyThreads: int = HEAVY_THREADS,
    ):
        self.threads = threads
        self.perPerson = perPerson
        self.heavyThreads = heavyThreads
        self._executor: ThreadPoolExecutor | None = None
        self._heavyExecutor: ThreadPoolExecutor | None = None
        # person -> requests in progress (waiting, running, or whose thread
        # still runs after the answer left). Given back from the worker
        # threads too: behind a lock.
        self._busy: collections.Counter = collections.Counter()
        self._lock = threading.Lock()
        # key -> the shared computation in progress
        self._shared: dict[Hashable, _Job] = {}

    @property
    def executor(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(
                self.threads, thread_name_prefix="hive-history"
            )
        return self._executor

    @property
    def heavyExecutor(self) -> ThreadPoolExecutor:
        if self._heavyExecutor is None:
            self._heavyExecutor = ThreadPoolExecutor(
                self.heavyThreads, thread_name_prefix="hive-merge"
            )
        return self._heavyExecutor

    def busy(self, person: str) -> int:
        with self._lock:
            return self._busy[person]

    def _take(self, person: str) -> None:
        with self._lock:
            if self._busy[person] >= self.perPerson:
                raise web.HTTPTooManyRequests(text=BUSY, headers={"Retry-After": "1"})
            self._busy[person] += 1

    def _giveBack(self, person: str) -> None:
        with self._lock:
            self._busy[person] -= 1
            if self._busy[person] <= 0:
                del self._busy[person]

    async def run(
        self,
        person: str,
        key: Hashable | None,
        function: Callable[..., Any],
        *args,
        timeout: float | None = None,
        heavy: bool = False,
    ):
        """``function(*args)`` in the history's executor, for ``person``.
        ``key``: requests with the same key in progress share one
        computation (None: never shared). Raises ``web.HTTPTooManyRequests``
        when the person has :attr:`perPerson` requests in progress already,
        :class:`TooLong` when the computation outran ``timeout``. The
        person's place is given back when both the answer has left and the
        thread has ended. ``heavy``: a merge's work, in the merges' own
        threads (a person's places count both kinds together)."""
        self._take(person)
        executor = self.heavyExecutor if heavy else self.executor
        job: _Job | None = None
        try:
            if key is None:
                job = _Job(executor, function, args)
                try:
                    return await self._wait(job, timeout, shared=False)
                except asyncio.CancelledError:
                    # The request went away: a computation still in the
                    # queue never starts (one that runs cannot be stopped).
                    job.work.cancel()
                    raise
            job = self._shared.get(key)
            if job is None:
                job = _Job(executor, function, args)
                self._shared[key] = job
                job.work.add_done_callback(lambda _f, key=key, job=job: self._forget(key, job))
            # Shielded: one person leaving does not stop the others' answer.
            return await self._wait(job, timeout, shared=True)
        finally:
            if job is None:
                self._giveBack(person)
            else:
                # Now if the thread has ended (or never started), else when
                # it ends: from that thread.
                job.thread.add_done_callback(lambda _f, person=person: self._giveBack(person))

    def _forget(self, key: Hashable, job: _Job) -> None:
        if self._shared.get(key) is job:
            del self._shared[key]

    async def _wait(self, job: _Job, timeout: float | None, shared: bool):
        work = asyncio.shield(job.work) if shared else job.work
        if timeout is None:
            return await work
        # Wait in the queue as long as it takes; the time limit runs from
        # the start of the computation.
        await asyncio.wait({job.work, job.started}, return_when=asyncio.FIRST_COMPLETED)
        if job.work.done():
            return job.work.result()
        try:
            return await asyncio.wait_for(asyncio.shield(job.work), timeout)
        except asyncio.TimeoutError:
            # The thread is not stopped (it cannot be): its answer is lost,
            # and its person's place stays taken until it ends.
            raise TooLong()

    def shutdown(self) -> None:
        for name in ("_executor", "_heavyExecutor"):
            executor = getattr(self, name)
            if executor is not None:
                executor.shutdown(wait=False, cancel_futures=True)
                setattr(self, name, None)


def _set(future: asyncio.Future, value) -> None:
    if not future.done():
        future.set_result(value)


def _consume(future) -> None:
    if not future.cancelled():
        future.exception()
