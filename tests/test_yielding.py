"""Long computations of the history's executor make room for the short
ones (fontra_hive.yielding): they rest now and then while another runs,
never alone."""

import time

from fontra_hive import yielding


def busy_loop(seconds, monkeypatch):
    rests = []
    monkeypatch.setattr(yielding.time, "sleep", lambda s: rests.append(s))
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        yielding.pause()
    return rests


def test_alone_it_never_rests(monkeypatch):
    yielding.working(1)
    try:
        assert busy_loop(0.1, monkeypatch) == []
    finally:
        yielding.working(-1)


def test_with_another_it_rests_every_slice(monkeypatch):
    yielding.working(2)
    try:
        rests = busy_loop(0.2, monkeypatch)
    finally:
        yielding.working(-2)
    # About one rest per slice of work.
    assert 3 <= len(rests) <= 0.2 / yielding.SLICE + 1
    assert set(rests) == {yielding.REST}
    assert not yielding.others()
