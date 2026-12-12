"""g3-corr5, G3R2-1 (claude/audit-securite-2026-12-11-g3-reverification-2.md):
a reload from outside is made inside the font's section (G3R-3, 68c6b95),
and Fontra's ``reloadData`` waited for each page's own reload, without a
delay. A page that never answers (a forced client, or a page closed while
it reloads: Fontra fails no call pending when a connection closes) held the
section: no final edit of the font went through, for anyone. Now the pages
are told beside (``HiveFontHandler.reloadData``, ``_beside``), and a write
that fails tells its page beside too (``_processWritesOneCycle``)."""

from __future__ import annotations

import asyncio
import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, connection, run  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive import fonthandler  # noqa: E402

HELD = 3.0


async def drawing_edit(b, width):
    """A change of A's drawing (the advance of its first layer), and its undo."""
    from fontra.core.classes import unstructure

    glyph = unstructure(await b.handler.getGlyph("A"))
    layer = sorted(glyph["layers"])[0]
    old = glyph["layers"][layer]["glyph"].get("xAdvance")
    path = ["glyphs", "A", "layers", layer, "glyph"]
    return (
        {"p": path, "f": "=", "a": ["xAdvance", width]},
        {"p": path, "f": "=", "a": ["xAdvance", old]},
    )


def silent(b, name="silent"):
    """A page that never answers the server's calls."""
    c = connection(name)

    async def never(*args, **kwargs):
        await asyncio.Event().wait()

    c.proxy.reloadData = never
    c.proxy.externalChange = never
    c.proxy.messageFromServer = never
    b.handler.connections.add(c)
    b.handler.clientData[c.clientUUID] = {}
    return c


def closing(b, name="closing"):
    """A page whose connection closed: each call fails."""
    c = connection(name)

    async def closed(*args, **kwargs):
        raise ConnectionResetError("the page closed")

    c.proxy.reloadData = closed
    c.proxy.messageFromServer = closed
    b.handler.connections.add(c)
    b.handler.clientData[c.clientUUID] = {}
    return c


def test_a_silent_page_holds_neither_the_reload_nor_the_edits(tmp_path):
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            silent(b)
            reload = asyncio.get_running_loop().create_task(b.handler.processExternalChanges(None))
            await asyncio.wait_for(reload, HELD)  # done, whatever the silent page does
            change, rollback = await drawing_edit(b, 777)
            await asyncio.wait_for(
                b.handler.editFinal(change, rollback, "edit", True, connection=b.designer), HELD
            )
            await asyncio.sleep(0.05)
            state["reloaded"] = (list(b.designer.reloaded), list(b.manager.reloaded))
            state["free"] = not b.handler._editSection().locked()
            state["width"] = None
            from fontra.core.classes import unstructure

            glyph = unstructure(await b.handler.getGlyph("A"))
            state["width"] = glyph["layers"][sorted(glyph["layers"])[0]]["glyph"]["xAdvance"]

    run(go())
    assert state["reloaded"] == ([None], [None])  # the pages that answer were told
    assert state["free"]
    assert state["width"] == 777


def test_a_page_that_closes_while_told_lets_the_others_reload(tmp_path):
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            closing(b)
            await asyncio.wait_for(b.handler.processExternalChanges(None), HELD)
            await asyncio.sleep(0.05)
            state["reloaded"] = (list(b.designer.reloaded), list(b.manager.reloaded))
            state["tasks"] = b.handler._pageCallsPending()

    run(go())
    assert state["reloaded"] == ([None], [None])
    assert state["tasks"] == 0  # the failed call is not left behind


def test_a_call_unanswered_is_let_go_when_the_page_leaves(tmp_path, monkeypatch, caplog):
    """G3R3-1 (g3-corr6): past its delay, a call to a page is not cancelled
    (a late answer would close the page's connection); the delay is logged,
    and the call goes on waiting. It is let go when the page leaves
    ``connections`` (``useConnection``, after Fontra's): it can no longer
    answer then."""
    import contextlib
    import logging

    monkeypatch.setattr(fonthandler, "PAGE_CALL_SECONDS", 0.1)
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            c = connection("silent")
            called = []

            async def never(*args, **kwargs):
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    called.append("let go")
                    raise

            c.proxy.reloadData = never
            async with contextlib.AsyncExitStack() as stack:
                await stack.enter_async_context(b.handler.useConnection(c))
                b.handler.clientData[c.clientUUID] = {}
                await asyncio.wait_for(b.handler.processExternalChanges(None), HELD)
                state["pending"] = b.handler._pageCallsPending(c)
                await asyncio.sleep(0.4)  # past the delay
                state["after delay"] = b.handler._pageCallsPending(c)
                state["let go before"] = list(called)
            await asyncio.sleep(0.05)  # the page has left
            state["gone"] = c not in b.handler.connections
            state["after leaving"] = b.handler._pageCallsPending(c)
            state["let go"] = list(called)

    with caplog.at_level(logging.WARNING, logger=fonthandler.logger.name):
        run(go())
    assert state["pending"] == 1 and state["after delay"] == 1, state  # not let go at the delay
    assert state["let go before"] == []
    assert state["gone"] and state["after leaving"] == 0 and state["let go"] == ["let go"], state
    assert any("has not answered within" in r.getMessage() for r in caplog.records)


def test_the_server_drops_its_data_as_fontra_does(tmp_path):
    """Hive's reloadData drops the same local data as Fontra's (only the
    pages are told otherwise)."""
    from fontra.core.fonthandler import FontHandler

    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            for pattern in (None, {"glyphs": {"A": None}}, {"glyphs": None, "axes": None}, {"conditionalSubstitutions": None}):
                await b.handler.getGlyph("A")
                await b.handler.getGlyph("B")
                for key in ("axes", "sources", "conditionalSubstitutions", "glyphMap"):
                    await b.handler.getData(key)
                kept = dict(b.handler.localData)
                connections = b.handler.connections
                b.handler.connections = set()  # Fontra's alone: nobody to tell
                try:
                    await FontHandler.reloadData(b.handler, copy.deepcopy(pattern))
                    fontras = set(b.handler.localData)
                    b.handler.localData.update(kept)
                finally:
                    b.handler.connections = connections
                await b.handler.reloadData(copy.deepcopy(pattern))
                state[str(pattern)] = (fontras, set(b.handler.localData))

    run(go())
    for pattern, (fontras, hives) in state.items():
        assert fontras == hives, pattern


def test_a_write_that_fails_tells_its_silent_page_beside(tmp_path):
    """A write that fails, sent by a page that does not answer: Fontra
    awaited its message in the write queue, and finishWriting (inside the
    section) waited for the queue. The edit is taken back and the next one
    goes through."""
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            page = silent(b, "mei-silent")
            page.authorizationToken = b.designer.authorizationToken
            backend = b.handler.backend
            original = backend.putGlyph
            calls = {"n": 0}

            async def failing(*args, **kwargs):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise OSError("disk full")
                return await original(*args, **kwargs)

            backend.putGlyph = failing
            change, rollback = await drawing_edit(b, 711)
            await asyncio.wait_for(b.handler.editFinal(change, rollback, "edit", True, connection=page), HELD)
            await asyncio.wait_for(b.handler.finishWriting(), HELD)
            change, rollback = await drawing_edit(b, 712)
            await asyncio.wait_for(
                b.handler.editFinal(change, rollback, "edit", True, connection=b.designer), HELD
            )
            await asyncio.wait_for(b.handler.finishWriting(), HELD)
            state["writes"] = calls["n"]

    run(go())
    assert state["writes"] == 2


def test_fontra_still_has_what_hive_replaces():
    """The names of Fontra that Hive's handler takes over (G3R2-1): if Fontra
    renames them, this test says so before the pages hold the section again."""
    from fontra.core import fonthandler as fontras

    assert hasattr(fontras.FontHandler, "_processWritesOneCycle")
    assert hasattr(fontras.FontHandler, "_getCombinedSubscribePattern")
    assert callable(fontras.popFirstItem)
    for name in ("reloadData", "_processWritesOneCycle"):
        assert getattr(fonthandler.HiveFontHandler, name) is not getattr(fontras.FontHandler, name)
