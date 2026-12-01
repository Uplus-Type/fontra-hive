"""R2D-4 (security audit of R2d, 1 Dec 2026): changing who can edit a
branch during a partial merge erased that merge from the branch's
information. The audit's proof, turned round.

``PUT branches/writers`` read the branch's information, waited for hive-api,
then wrote the whole entry back: a partial merge finished meanwhile lost its
``partialMerges`` entry, the base per unit was lost, and the next preview
showed a false conflict. Now each writer of a branch's information changes
only its own keys, on the information as it is when written, inside the
compare-and-swap of ``refs/hive/meta`` (``update_branch_info``, a
``mutate(info)`` given to ``update_meta``), and the PUT asks hive-api
before it reads anything."""

import asyncio
import json

import pytest

pytest.importorskip("fontra")

from fontra_hive import gitstore  # noqa: E402
from r2d_bench import call, cjk_project, run, store_of  # noqa: E402
from test_partial_merge import BOLD, MEI, change_glyphs, ideograph, jis, wider  # noqa: E402


def scenario(base, race: bool):
    manager = cjk_project(base)
    original = manager.projectMembers

    async def go():
        gate = asyncio.Event()
        calls = {"n": 0}

        async def slow(name):  # hive-api answering in a second, say
            calls["n"] += 1
            if calls["n"] == 1:
                await gate.wait()
            return await original(name)

        manager.projectMembers = slow
        put = None
        if race:
            put = asyncio.ensure_future(
                call(
                    manager.branchWritersHandler,
                    who="ana",
                    method="PUT",
                    body_={"writers": ["ana"]},
                    branch="cjk",
                )
            )
            await asyncio.sleep(0.2)  # the PUT is waiting for hive-api
        seen = await call(manager.mergePreviewHandler, **{"from": "cjk", "units": "0"})
        done = await call(
            manager.mergeHandler,
            method="POST",
            body_={"selection": {"version": 1, "include": [jis(range(100))]}},
            **{"from": "cjk", "fromHead": seen["fromHead"], "intoHead": seen["intoHead"]},
        )
        gate.set()
        answer = await put if put is not None else None
        return done, answer

    done, answer = run(go())
    store = store_of(manager)
    try:
        info = store.branch_info().get("cjk") or {}
        # main retouches a glyph taken; the branch does not touch it again.
        change_glyphs(store, "main", [ideograph(5)], wider(BOLD, 1), MEI)
    finally:
        store.close()

    async def again():
        return await call(manager.mergePreviewHandler, **{"from": "cjk", "units": "0"})

    after = run(again())
    manager.historyWork.shutdown()
    conflicts = sorted({c.get("glyph") for c in after["conflicts"]})
    return info, answer, conflicts, after


def test_a_writers_change_during_a_partial_merge_keeps_both(tmp_path):
    info, answer, conflicts, after = scenario(tmp_path / "race", True)
    assert info.get("writers") == ["ana"]  # the PUT went through…
    assert len(info.get("partialMerges") or []) == 1  # …and the merge is kept
    assert [w["username"] for w in answer["writers"]] == ["ana"]
    assert conflicts == []  # no false conflict: the base per unit holds
    assert after["partlyMerged"] is True


def test_without_a_race_the_same(tmp_path):
    info, _, conflicts, _ = scenario(tmp_path / "control", False)
    assert len(info.get("partialMerges") or []) == 1 and conflicts == []


def test_two_partial_merges_into_two_targets_at_once(tmp_path):
    """Into main (Mei) and into Leo's branch (Take from branch…), at the
    same time: both are in the branch's information."""
    manager = cjk_project(tmp_path)
    store = store_of(manager)
    try:
        store.create_branch("leo/side", store.head("main"))
        store.set_branch_info("leo/side", {"createdBy": "leo", "createdByName": "Leo Martin"})
    finally:
        store.close()

    async def merge(who, into, units):
        query = {"from": "cjk"} if into is None else {"from": "cjk", "into": into}
        seen = await call(manager.mergePreviewHandler, who=who, units="0", **query)
        return await call(
            manager.mergeHandler,
            who=who,
            method="POST",
            body_={"selection": {"version": 1, "include": [jis(units)]}},
            fromHead=seen["fromHead"],
            intoHead=seen["intoHead"],
            **query,
        )

    async def go():
        return await asyncio.gather(
            merge("mei", None, range(0, 100)), merge("leo", "leo/side", range(100, 200))
        )

    done = run(go())
    manager.historyWork.shutdown()
    store = store_of(manager)
    try:
        merges = (store.branch_info().get("cjk") or {}).get("partialMerges") or []
    finally:
        store.close()
    assert sorted(m["into"] for m in merges) == ["leo/side", "main"]
    assert {m["commit"] for m in merges} == {d["head"] for d in done}


def test_a_change_made_meanwhile_is_never_undone(tmp_path, monkeypatch):
    """update_meta with a mutate: when the compare-and-swap misses
    (someone wrote meanwhile), the change is made again on what that other
    writer wrote, and neither is lost."""
    manager = cjk_project(tmp_path, n=50, work=False)
    store = store_of(manager)
    other = store_of(manager)
    original = gitstore.swap_ref
    state = {"first": True}

    def swap(refs, ref, old, new):
        if state["first"]:
            state["first"] = False
            # Meanwhile, the list of writers changes.
            other.update_branch_info("cjk", lambda info: dict(info or {}, writers=["ana"]))
        return original(refs, ref, old, new)

    monkeypatch.setattr(gitstore, "swap_ref", swap)
    try:
        store.update_branch_info(
            "cjk", lambda info: dict(info or {}, partialMerges=[{"commit": "c"}])
        )
        info = store.branch_info()["cjk"]
    finally:
        store.close()
        other.close()
    assert info["writers"] == ["ana"]
    assert info["partialMerges"] == [{"commit": "c"}]
    assert info["createdBy"] == "ana"
    assert json.dumps(info)  # still JSON
