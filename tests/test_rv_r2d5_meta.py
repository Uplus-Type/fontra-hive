"""RV-R2D-5 (R2d's re-check, 1 Dec 2026): three writers of refs/hive/meta at
once exhausted the compare-and-swap's five tries (one write lost in five
runs of six), and a partial merge whose commit was made could answer 500
with its record unwritten. Now the writers of one repository in a process
wait their turn (a lock per repository), and once the commit is made,
what it took is written however long another process keeps writing."""

from __future__ import annotations

import threading

import pytest

pytest.importorskip("fontra")

from fontra_hive import projectmanager as pm  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, RefMovedError  # noqa: E402
from r2c_bench import store_of  # noqa: E402
from r2d_bench import cjk_project  # noqa: E402


def test_rv_r2d5_three_writers_at_once_lose_nothing_ten_times(tmp_path):
    """The re-check's trial, ten times: three threads of 40 writes each,
    without a pause (one write lost in five runs of six before)."""
    manager = cjk_project(tmp_path, n=50, work=False)
    path = manager.rootPath / "Mutator.git"
    store = store_of(manager)
    try:
        for b in ("b0", "b1"):
            store.create_branch(b, store.head("main"))
            store.set_branch_info(b, {"createdBy": "ana", "writers": ["ana"]})
    finally:
        store.close()
    N = 40
    for run_ in range(10):
        errors = []

        def writer(i):
            s = GitRepoStore.open(path)
            try:
                for j in range(N):
                    key = f"r{run_}-k{i}-{j}"
                    try:
                        s.update_meta(
                            {f"b{(i + j) % 2}": lambda info, key=key: dict(info or {}, **{key: 1})},
                            {f"partial-merges/{key}.json": b"{}"},
                            message=key,
                        )
                    except RefMovedError as error:
                        errors.append((key, repr(error)))
            finally:
                s.close()

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        store = store_of(manager)
        try:
            info = store.branch_info()
            keys = set(info["b0"]) | set(info["b1"])
            missing = [
                f"r{run_}-k{i}-{j}"
                for i in range(3)
                for j in range(N)
                if f"r{run_}-k{i}-{j}" not in keys
                or store.meta_file(f"partial-merges/r{run_}-k{i}-{j}.json") is None
            ]
            writers = [info[b].get("writers") for b in ("b0", "b1")]
        finally:
            store.close()
        assert errors == [] and missing == [], (run_, errors[:3], missing[:3])
        assert writers == [["ana"], ["ana"]]


def test_rv_r2d5_a_merge_done_is_written_even_when_meta_kept_moving(monkeypatch, caplog):
    """Once the commit is made, what it took is written however many times
    refs/hive/meta moved meanwhile (another process); if it never stops
    moving, said in the log, never a 500."""
    monkeypatch.setattr(pm.time, "sleep", lambda seconds: None)
    calls = []

    class Store:
        def __init__(self, failures):
            self.failures = failures

        def update_meta(self, branches, files, *, message, author):
            calls.append(message)
            if len(calls) <= self.failures:
                raise RefMovedError("refs/hive/meta", None, None)

    pm._writeMetaAfterCommit(Store(3), {}, {}, message="Partial merge", author=None)
    assert len(calls) == 4
    calls.clear()
    with caplog.at_level("ERROR"):
        pm._writeMetaAfterCommit(Store(10**6), {}, {}, message="Partial merge", author=None)
    assert len(calls) == pm.META_AFTER_COMMIT_ROUNDS
    assert "not on refs/hive/meta" in caplog.text
