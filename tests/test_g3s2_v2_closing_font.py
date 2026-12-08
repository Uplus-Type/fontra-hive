"""G3 session 2, audit G2-V2: a font that is closing stays found until its
``aclose`` has committed what waited in it. A gesture (*Restore*), a merge,
a recipe's ``advance`` or a new opening made in that window waits for the
end of the closing, then sees the head it moved: nothing commits beside
what waited, nothing goes back on top of it with its whole files."""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import threading

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from final_g2_bench import (  # noqa: E402
    GLYPH_INFO,
    LIGHT,
    ME,
    advance_in,
    call,
    close_font,
    edit_custom_data,
    git_file,
    git_head,
    git_log,
    glyph_info_names,
    make_hive,
    open_font,
    request,
    run,
    watch_gesture_commits,
    with_advance,
)
from fontra_hive.gitstore import GitRepoStore  # noqa: E402
from fontra_hive.projectmanager import glyphPath  # noqa: E402
from test_final_g2_f2_merge_through_the_backend import add_glyph, add_pending_glyph  # noqa: E402
from test_metrics_keys import write_package  # noqa: E402

# How long the gesture in flight is held once the act has begun: the act
# must not end before it (it waits for the closing).
HOLD = 0.4


async def wait_for(predicate, seconds=10.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + seconds
    while loop.time() < end:
        if predicate():
            return True
        await asyncio.sleep(0.005)
    return False


def wider_n(store, head):
    n = store.read_file(head, glyphPath("n"))
    store.commit(
        {glyphPath("n"): with_advance(n, advance_in(n) + 50)},
        branch="main",
        message="Wider n",
        author=ME,
        expected_head=head,
    )
    return head


def with_work(store, head):
    store.create_branch("work", "main")
    add_glyph(store, "work", store.head("work"), "zwork")
    return head


def in_the_closing(tmp_path, monkeypatch, *, act, edit, before=None):
    """Mei has ``main`` open; *Update metrics* (Jérémie) is committing, held
    in the backend's thread; Mei's ``edit`` waits in the backend; the last
    editor goes: the font is closing (forgotten from ``fontHandlers``, its
    ``aclose`` waiting for the gesture). ``act(hive)`` begins then; the
    gesture is let go ``HOLD`` seconds later."""
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"), before=before)
    gate = threading.Event()
    started = watch_gesture_commits(monkeypatch, gate=gate)

    async def go():
        fontHandler, backend, _ = await open_font(hive)
        base = backend.head
        metrics = asyncio.ensure_future(
            call(hive.manager.metricsUpdateHandler(request("jeremie", method="POST")))
        )
        await wait_for(started.is_set)
        pending = await edit(fontHandler, backend)
        closing = asyncio.ensure_future(close_font(fontHandler))
        await wait_for(lambda: not hive.manager.fontHandlers and backend._closed)
        state = {
            "forgotten": not hive.manager.fontHandlers,
            "closing_found": bool(hive.manager._closingFonts),
        }
        acted = asyncio.ensure_future(act(hive))
        done, _ = await asyncio.wait({acted}, timeout=HOLD)
        state["act_done_before_the_gesture"] = bool(done)
        gate.set()
        mStatus, _ = await metrics
        result = await acted
        await closing
        state.update(
            pending=pending,
            metrics=mStatus,
            act=result,
            log=git_log(hive, base),
            repository_left_open=backend._commit_store is not None,
            closing_left=dict(hive.manager._closingFonts),
        )
        await hive.manager.aclose()
        return state

    return hive, run(go())


async def edit_n(fontHandler, backend):
    await edit_custom_data(fontHandler, "n", "mei", 7)
    return sorted(backend.tree.pending)


async def add_zmei(fontHandler, backend):
    return await add_pending_glyph(backend, "zmei")


def test_a_restore_in_the_closing_comes_after_what_waited(tmp_path, monkeypatch):
    def restore(hive):
        return call(
            hive.manager.restoreHandler(request("fabio", method="POST", glyph="n", ref=hive.extra))
        )

    hive, found = in_the_closing(tmp_path, monkeypatch, act=restore, edit=edit_n, before=wider_n)
    assert found["forgotten"] and found["closing_found"]
    assert not found["act_done_before_the_gesture"]
    assert found["act"][0] == 200 and found["metrics"] == 200
    wanted = advance_in(git_file(hive, glyphPath("n"), ref=hive.extra))
    n = json.loads(git_file(hive, glyphPath("n")))
    assert n["layers"][LIGHT]["glyph"]["xAdvance"] == wanted  # restored
    titles = [title for _, title in found["log"]]
    assert titles[-1].startswith("Restore n")
    assert "Edit n" in titles and titles.index("Edit n") < len(titles) - 1
    assert not found["repository_left_open"] and not found["closing_left"]


def test_a_merge_in_the_closing_comes_after_what_waited(tmp_path, monkeypatch):
    def merge(hive):
        return call(
            hive.manager.mergeHandler(
                request("jeremie", method="POST", **{"from": "work", "into": "main"})
            )
        )

    hive, found = in_the_closing(tmp_path, monkeypatch, act=merge, edit=add_zmei, before=with_work)
    assert not found["act_done_before_the_gesture"]
    assert found["act"][0] == 200
    assert GLYPH_INFO in found["pending"]
    info = glyph_info_names(git_file(hive, GLYPH_INFO))
    assert "zwork" in info and "zmei" in info
    assert found["log"][-1][1].startswith("Merge work into main")


def test_an_advance_in_the_closing_sees_the_head_that_moved(tmp_path, monkeypatch):
    """A recipe's commit made on the head before the closing: the head moved
    (what waited, the gesture), nothing moves, the recipe writes again."""
    holder = {}

    def before(store, head):
        commit = store.make_commit(
            {"notes.txt": b"recipe\n"}, parent=head, message="Recipe", author=ME
        )
        holder.update(base=head, commit=commit)
        return head

    async def advance(hive):
        return await hive.manager.advanceBranch(
            hive.root / "Metrics.git", "main", holder["base"], holder["commit"]
        )

    hive, found = in_the_closing(tmp_path, monkeypatch, act=advance, edit=edit_n, before=before)
    assert not found["act_done_before_the_gesture"]
    head = git_head(hive)
    assert found["act"] == head  # the head it moved to: nothing moved
    assert head != holder["commit"]
    n = json.loads(git_file(hive, glyphPath("n")))
    assert (n.get("customData") or {}).get("com.example.final") == 7


def test_opening_the_font_in_the_closing_reads_what_waited(tmp_path, monkeypatch):
    async def reopen(hive):
        fontHandler, backend, _ = await open_font(hive, user="fabio")
        return backend.head, json.loads(git_file(hive, glyphPath("n"))), id(fontHandler)

    hive, found = in_the_closing(tmp_path, monkeypatch, act=reopen, edit=edit_n)
    assert not found["act_done_before_the_gesture"]
    head, n, _ = found["act"]
    assert head == git_head(hive)
    assert (n.get("customData") or {}).get("com.example.final") == 7


def test_open_backend_waits_for_a_closing(tmp_path):
    """While a font closes, whoever looks for it waits for the end."""
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))

    async def go():
        loop = asyncio.get_running_loop()
        key = hive.manager._handlerKey(hive.root / "Metrics.git", "main")
        closing = loop.create_future()
        hive.manager._closingFonts[key] = closing
        waited = asyncio.ensure_future(hive.manager._openBackend(hive.root / "Metrics.git", "main"))
        await asyncio.sleep(0.05)
        early = waited.done()
        del hive.manager._closingFonts[key]
        closing.set_result(None)
        backend = await waited
        await hive.manager.aclose()
        return early, backend

    early, backend = run(go())
    assert not early and backend is None


def test_without_a_closing_nothing_waits(tmp_path):
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))

    async def go():
        fontHandler, backend, _ = await open_font(hive)
        found = await asyncio.wait_for(
            hive.manager._openBackend(hive.root / "Metrics.git", "main"), 1
        )
        await hive.manager.aclose()
        return found is backend

    assert run(go())


def test_the_store_of_the_closed_font_is_closed(tmp_path):
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))

    async def go():
        fontHandler, backend, _ = await open_font(hive)
        await close_font(fontHandler)
        left = dict(hive.manager._closingFonts)
        await hive.manager.aclose()
        return left

    assert run(go()) == {}
    store = GitRepoStore.open(hive.root / "Metrics.git")
    store.close()
