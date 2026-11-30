"""Long computations of the history's executor that make room for the
short ones.

Describing a font's history, previewing or making a merge is pure Python:
while one runs in a thread it holds the GIL, and Python shares it between
threads about evenly. A merge preview of a CJK branch (seconds) then makes
another person's history (a fraction of a second) take twice as long. A
long computation calls :func:`pause` in its loops: when another computation
of the history is running (:func:`working` counts them), it rests
:data:`REST` seconds every :data:`SLICE` seconds of its own work, and the
short one runs alone meanwhile. Alone, it never rests.

Standard library only (merge.py, which calls it, also runs in Pyodide).

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import threading
import time

SLICE = 0.02
REST = 0.02

_lock = threading.Lock()
_running = 0
_local = threading.local()


def working(delta: int) -> None:
    """One more (1) or one less (-1) computation running in the history's
    executor (historywork.HistoryWork)."""
    global _running
    with _lock:
        _running += delta


def others() -> bool:
    """Whether another computation of the history runs besides this one."""
    return _running > 1


def pause() -> None:
    """Called often in a long loop: rest a moment when others are waiting."""
    now = time.perf_counter()
    started = getattr(_local, "started", None)
    if started is None or now - started > 1.0:  # a new computation
        _local.started = now
        return
    if now - started < SLICE:
        return
    _local.started = now
    if _running > 1:
        time.sleep(REST)
        _local.started = time.perf_counter()
