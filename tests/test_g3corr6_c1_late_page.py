"""g3-corr6, G3R3-1 (claude/audit-securite-2026-12-12-g3-reverification-3.md):
the delay of ``_beside`` (``PAGE_CALL_SECONDS``) cancelled the server's call
to a page, so the future where Fontra waits for the page's answer
(``RemoteObjectConnection.callReturnFutures``). A page that answered after
the delay (a large font to reload, a page slowed down) made Fontra's reading
loop fail (``InvalidStateError``): its websocket was closed, and the edit it
sent just after was lost. Now the call is never cancelled at the delay (the
delay is logged); it is let go when the page leaves ``connections``
(``HiveFontHandler.useConnection``).

The page goes through Fontra's real connection (``RemoteObjectConnection``)
on a fake websocket, as in the proof of g3-reverif3."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")
pytest.importorskip("aiohttp")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, run  # noqa: E402
from test_g3corr5_r1_reload_pages import drawing_edit  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive import fonthandler  # noqa: E402

HELD = 3.0


class _Message:
    def __init__(self, obj):
        from aiohttp import WSMsgType

        self.type = WSMsgType.TEXT
        self._obj = obj

    def json(self):
        return self._obj


class FakeSocket:
    """What ``RemoteObjectConnection`` expects of an aiohttp websocket: the
    page's messages (``put``), what the server sends it (``sent``), and
    whether the server closed it (``closed``)."""

    def __init__(self):
        self.queue: asyncio.Queue = asyncio.Queue()
        self.sent: list = []
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        obj = await self.queue.get()
        if obj is None:
            raise StopAsyncIteration
        return _Message(obj)

    async def send_json(self, obj):
        self.sent.append(obj)

    async def close(self):
        self.closed = True

    def put(self, obj):
        self.queue.put_nowait(obj)


async def a_page(b, stack, token, uuid):
    """A page open on the bench's font, by Fontra's ``RemoteObjectConnection``,
    in ``connections`` through ``useConnection`` (as Fontra's server does)."""
    from fontra.core.remote import RemoteObjectConnection

    ws = FakeSocket()
    conn = RemoteObjectConnection(ws, "/websocket", b.handler, False, token)
    ws.put({"client-uuid": uuid})
    task = asyncio.get_running_loop().create_task(conn.handleConnection())
    await asyncio.sleep(0.01)
    await stack.enter_async_context(b.handler.useConnection(conn))
    b.handler.clientData.setdefault(conn.clientUUID, {})
    return conn, ws, task


async def width_of_A(b):
    from fontra.core.classes import unstructure

    glyph = unstructure(await b.handler.getGlyph("A"))
    return glyph["layers"][sorted(glyph["layers"])[0]]["glyph"]["xAdvance"]


def _answer(tmp_path, monkeypatch, late):
    """Mei's page is sent its reload, answers it (after the delay if
    ``late``), then sends an edit of A's drawing."""
    monkeypatch.setattr(fonthandler, "PAGE_CALL_SECONDS", 0.2)
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            async with contextlib.AsyncExitStack() as stack:
                conn, ws, task = await a_page(b, stack, "token-mei", "page-mei")
                await asyncio.wait_for(b.handler.processExternalChanges(None), HELD)
                await asyncio.sleep(0.05)
                calls = [m for m in ws.sent if m.get("method-name") == "reloadData"]
                state["asked"] = len(calls)
                if late:
                    await asyncio.sleep(0.4)  # the page still reads the font
                    state["waiting past the delay"] = b.handler._pageCallsPending(conn)
                ws.put({"server-call-id": calls[0]["server-call-id"], "return-value": None})
                change, rollback = await drawing_edit(b, 777)
                ws.put({"client-call-id": 1, "method-name": "editFinal", "arguments": [change, rollback, "edit", True]})
                await asyncio.sleep(0.5)
                await b.handler.finishWriting()
                state["closed"] = ws.closed
                state["answered"] = [m for m in ws.sent if m.get("client-call-id") == 1]
                state["pending"] = b.handler._pageCallsPending(conn)
                state["width"] = await width_of_A(b)
                ws.put(None)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(task, HELD)

    run(go())
    return state


def test_a_page_that_answers_its_reload_after_the_delay_keeps_its_connection(tmp_path, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        state = _answer(tmp_path, monkeypatch, late=True)
    assert state["asked"] == 1
    assert state["waiting past the delay"] == 1  # not let go at the delay
    assert not state["closed"] and state["answered"] and state["width"] == 777, state
    assert state["pending"] == 0  # answered, done
    assert any("has not answered within" in r.getMessage() for r in caplog.records)  # the delay, logged
    assert not any("InvalidStateError" in r.getMessage() for r in caplog.records)


def test_a_page_that_answers_its_reload_in_time_keeps_its_connection(tmp_path, monkeypatch):
    state = _answer(tmp_path, monkeypatch, late=False)
    assert state["asked"] == 1
    assert not state["closed"] and state["answered"] and state["width"] == 777, state
    assert state["pending"] == 0


def test_the_calls_of_a_page_that_leaves_are_let_go_and_no_other(tmp_path, monkeypatch):
    """Two pages that do not answer their reload: the one that leaves
    (``useConnection`` exits, after Fontra's) has its call let go; the
    other's goes on waiting. The tasks are kept by connection."""
    monkeypatch.setattr(fonthandler, "PAGE_CALL_SECONDS", 0.05)
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            async with contextlib.AsyncExitStack() as stays:
                stayer, ws1, t1 = await a_page(b, stays, "token-mei", "page-mei-1")
                async with contextlib.AsyncExitStack() as leaves:
                    leaver, ws2, t2 = await a_page(b, leaves, "token-mei", "page-mei-2")
                    await asyncio.wait_for(b.handler.processExternalChanges(None), HELD)
                    await asyncio.sleep(0.2)
                    state["before"] = (b.handler._pageCallsPending(stayer), b.handler._pageCallsPending(leaver))
                await asyncio.sleep(0.05)
                state["after"] = (b.handler._pageCallsPending(stayer), b.handler._pageCallsPending(leaver))
                state["left"] = leaver not in b.handler.connections and stayer in b.handler.connections
                ws2.put(None)
                ws1.put(None)
                for t in (t1, t2):
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(t, HELD)
            await asyncio.sleep(0.05)
            state["all gone"] = b.handler._pageCallsPending()

    run(go())
    assert state["before"] == (1, 1), state
    assert state["after"] == (1, 0) and state["left"], state
    assert state["all gone"] == 0, state
