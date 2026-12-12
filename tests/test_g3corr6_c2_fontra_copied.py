"""g3-corr6, the note of § 4 of g3-reverif3
(claude/audit-securite-2026-12-12-g3-reverification-3.md): what Hive copies
of Fontra for G3R2-1 (``reloadData``, the write cycle, the condition of
``scheduleDataWrite`` when the write task has stopped) is still Fontra's
code, but for the way the pages are told. ``test_g3corr5_r1_reload_pages.
test_fontra_still_has_what_hive_replaces`` keeps only the names; this test
compares the syntax trees, and breaks when Fontra changes the body of what
Hive copied: to read again at the next update of Fontra (skill
``mettre-a-jour-fontra``).

From the proof ``test_rv_what_hive_copies_of_fontra_is_still_fontras`` of
g3-reverif3, kept as it was: the correction of G3R3-1 (g3-corr6) only
changed how ``_beside`` waits, not what Hive copies."""

from __future__ import annotations

import ast
import inspect
import textwrap

import pytest

pytest.importorskip("fontra")


def _body(f):
    """The statements of ``f``, its docstring left out."""
    node = ast.parse(textwrap.dedent(inspect.getsource(f))).body[0]
    stmts = node.body
    if stmts and isinstance(stmts[0], ast.Expr) and isinstance(getattr(stmts[0], "value", None), ast.Constant):
        stmts = stmts[1:]
    return stmts


def _dump(nodes):
    return [ast.dump(n) for n in nodes]


def test_reload_data_is_fontras_but_for_how_the_pages_are_told():
    """All of it, but the last statement: Fontra's ``asyncio.gather`` of
    the pages, Hive's calls sent beside (``_beside``)."""
    from fontra.core.fonthandler import FontHandler

    from fontra_hive.fonthandler import HiveFontHandler

    fr, hv = _body(FontHandler.reloadData), _body(HiveFontHandler.reloadData)
    assert _dump(fr[:-1]) == _dump(hv[:-1])
    assert "gather" in ast.dump(fr[-1]) and "_beside" in ast.dump(hv[-1])


def test_the_write_cycle_is_fontras_but_for_how_the_page_is_told():
    """The loop, the item taken, the log line, the write, the reload on an
    error, the step given back: Fontra's. The page told (``_tell``) and the
    log of the error (``logger.exception``) are Hive's."""
    from fontra.core.fonthandler import FontHandler

    from fontra_hive.fonthandler import HiveFontHandler

    fw = [s for s in _body(FontHandler._processWritesOneCycle) if isinstance(s, ast.While)][0]
    hw = [s for s in _body(HiveFontHandler._processWritesOneCycle) if isinstance(s, ast.While)][0]
    assert ast.dump(fw.test) == ast.dump(hw.test)
    assert _dump(fw.body[:2]) == _dump(hw.body[:2])  # popFirstItem, logger.info
    ftry, htry = fw.body[2], hw.body[2]
    assert _dump(ftry.body) == _dump(htry.body)  # await writeFunc()
    reload = [ast.dump(n) for n in ftry.handlers[0].body if "reloadData" in ast.dump(n)]
    assert reload and reload == [ast.dump(n) for n in htry.handlers[0].body if "reloadData" in ast.dump(n)]
    assert _dump(fw.body[3:]) == _dump(hw.body[3:])  # await asyncio.sleep(0)


def test_schedule_data_write_has_fontras_condition():
    """The branch « the write task no longer runs »: the same test."""
    from fontra.core.fonthandler import FontHandler

    from fontra_hive.fonthandler import HiveFontHandler

    fs = _body(FontHandler.scheduleDataWrite)[0]
    hs = _body(HiveFontHandler.scheduleDataWrite)[0]
    assert ast.dump(fs.test) == ast.dump(hs.test)


def test_use_connection_is_fontras_then_lets_go_of_the_page_calls():
    """G3R3-1: Hive's ``useConnection`` enters Fontra's, and lets go of the
    page's calls after it (once the connection has left ``connections``)."""
    from fontra_hive.fonthandler import HiveFontHandler

    src = ast.dump(ast.parse(textwrap.dedent(inspect.getsource(HiveFontHandler.useConnection))))
    assert "useConnection" in src and "super" in src and "_letGoOfPageCalls" in src
    tryNode = [s for s in _body(HiveFontHandler.useConnection) if isinstance(s, ast.Try)][0]
    assert "super" in ast.dump(tryNode.body[0]) and "_letGoOfPageCalls" in ast.dump(tryNode.finalbody[0])
