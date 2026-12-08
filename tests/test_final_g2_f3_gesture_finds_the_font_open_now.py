"""G2-F3 (final verification of G2, 8 Dec 2026): *Update metrics*, *Restore*
and *Restore font* found the open font once, at the start of the route, and
committed through it. A font closed and opened again, or opened, while the
gesture was computed was another backend: the gesture went through the old
one (closed, its repository object opened again and left open) or in a
thread, and what waited in the font open meanwhile went back on top with its
whole file: ``I`` at 300 again.

Now ``_commitGesture`` looks for the font open when it commits, and a
closed backend refuses a gesture (``BackendClosedError``, a
``RefMovedError``: the route computes again); its repository object stays
closed. The proof's bench, turned round: ``I`` stays at 240 with Mei's key
in both cases."""

import asyncio
import json
import pathlib
import sys

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from final_g2_bench import (  # noqa: E402
    LIGHT,
    ME,
    advance_in,
    call,
    close_font,
    connection,
    edit_custom_data,
    git_file,
    git_log,
    make_hive,
    open_font,
    request,
    run,
    slowed_compute,
    with_advance,
)

from fontra_hive.backend_git import BackendClosedError  # noqa: E402
from fontra_hive.gitstore import RefMovedError  # noqa: E402
from fontra_hive.projectmanager import glyphPath  # noqa: E402
from test_metrics_keys import write_package  # noqa: E402


def update_around_an_opening(tmp_path, monkeypatch, case):
    """Jérémie runs Update metrics of the whole font. While it is computed
    the open font changes (``reopened``: the last editor leaves and comes
    back; ``opened``: none was open, one opens; ``same``: it stays), and
    Mei edits a key of the custom data of ``I`` in it."""
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    entered, release, calls = slowed_compute(monkeypatch)

    async def go():
        first = firstHandler = None
        if case in ("reopened", "same"):
            firstHandler, first, _ = await open_font(hive)
            await firstHandler.getGlyph("I", connection=connection("mei"))
        task = asyncio.ensure_future(call(hive.manager.metricsUpdateHandler(request("jeremie", method="POST"))))
        while not entered.is_set():
            await asyncio.sleep(0.005)
        if case == "reopened":
            await close_font(firstHandler)
        if case == "same":
            fontHandler, backend = firstHandler, first
        else:
            fontHandler, backend, _ = await open_font(hive)
        await edit_custom_data(fontHandler, "I", "mei", 1)
        pending = sorted(backend.tree.pending)
        release.set()
        status, body = await task
        backend.flush()  # what the timer of the open font does next
        final = json.loads(git_file(hive, glyphPath("I")))
        cached = (await fontHandler.getGlyph("I", connection=connection("mei"))).layers[LIGHT].glyph.xAdvance
        leaked = first is not None and case == "reopened" and first._commit_store is not None
        await hive.manager.aclose()
        if leaked:
            first._commit_store.close()
        return {
            "status": status,
            "computations": calls["n"],
            "pending_at_commit": pending,
            "git_I": final["layers"][LIGHT]["glyph"]["xAdvance"],
            "open_font_I": cached,
            "edit_kept": (final.get("customData") or {}).get("com.example.final") == 1,
            "closed_backend_left_a_repository_open": leaked,
        }

    return run(go())


@pytest.mark.parametrize("case", ["reopened", "opened", "same"])
def test_update_metrics_commits_through_the_font_open_now(tmp_path, monkeypatch, case):
    found = update_around_an_opening(tmp_path, monkeypatch, case)
    assert found["status"] == 200
    assert glyphPath("I") in found["pending_at_commit"]
    assert found["edit_kept"]
    assert found["git_I"] == 240 and found["open_font_I"] == 240
    assert found["computations"] == 2  # Mei's edit went first: computed again
    assert not found["closed_backend_left_a_repository_open"]


def test_restore_of_a_glyph_through_a_font_opened_meanwhile(tmp_path, monkeypatch):
    """*Restore* of ``n`` while a font opens and Mei edits ``n`` in it: her
    edit goes first (in the history), then the restoration, on top: git and
    the open font say the restored ``n``."""
    from fontra_hive import projectmanager as pm

    def before(store, head):
        n = store.read_file(head, glyphPath("n"))
        store.commit({glyphPath("n"): with_advance(n, advance_in(n) + 50)}, branch="main",
                     message="Wider n", author=ME, expected_head=head)
        return head

    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"), before=before)
    gate, entered = asyncio.Event(), asyncio.Event()
    original = pm.DevHiveProjectManager._commitGesture

    async def slow(self, *args, **kwargs):
        if not entered.is_set():
            entered.set()
            await gate.wait()
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(pm.DevHiveProjectManager, "_commitGesture", slow)
    wanted = advance_in(git_file(hive, glyphPath("n"), ref=hive.extra))

    async def go():
        base = hive.head
        task = asyncio.ensure_future(call(hive.manager.restoreHandler(
            request("jeremie", method="POST", glyph="n", ref=hive.extra))))
        await entered.wait()
        fontHandler, backend, _ = await open_font(hive)
        await edit_custom_data(fontHandler, "n", "mei", 3)
        gate.set()
        status, _ = await task
        backend.flush()
        gitN = json.loads(git_file(hive, glyphPath("n")))
        cached = (await fontHandler.getGlyph("n", connection=connection("mei"))).layers[LIGHT].glyph.xAdvance
        log = git_log(hive, base)
        await hive.manager.aclose()
        return status, gitN, cached, log

    status, gitN, cached, log = run(go())
    assert status == 200
    assert gitN["layers"][LIGHT]["glyph"]["xAdvance"] == wanted == cached
    assert log[-1][1].startswith("Restore n")
    assert len(log) >= 3  # Wider n, Mei's edit, the restoration


def test_a_closed_backend_refuses_a_gesture_and_stays_closed(tmp_path):
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))

    async def go():
        fontHandler, backend, _ = await open_font(hive)
        head = backend.head
        await close_font(fontHandler)
        with pytest.raises(BackendClosedError) as raised:
            await backend.commit_on_top(
                {glyphPath("I"): b"{}\n"}, message="x", author=ME, expected_head=head
            )
        assert isinstance(raised.value, RefMovedError)
        assert await backend.commit_in_background() is None
        store = backend._commit_store
        await hive.manager.aclose()
        return head, store

    head, store = run(go())
    assert store is None  # not opened again
    assert git_file(hive, glyphPath("I")) == git_file(hive, glyphPath("I"), ref=head)
