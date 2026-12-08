"""The two notes of the final verification of G2 (8 Dec 2026).

- *Update metrics* while someone draws: each edit waiting at the commit went
  first, the branch moved, and the gesture was computed again, three times,
  then 409 "The branch kept moving". Now it is computed again only when what
  went first wrote one of the glyphs it writes; otherwise it is committed on
  the new head as computed (``unless_touched``), by the open font's backend
  or, without one, in a thread.
- The answer of ``metrics``: a first entry heavier than its share of the
  budget ended the list (0 listed out of 500). Now it is left out, counted,
  and the next ones are listed."""

import asyncio
import json
import pathlib
import sys
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from fontra_hive import metricskeys as mk  # noqa: E402


def test_a_heavy_first_glyph_no_longer_hides_the_others():
    report = mk.Report(checked=500)
    for i in range(500):
        layer = ("l" + "x" * 3_000_000) if i == 0 else "light"
        name = f"g{i:04d}"
        report.changes[name] = [
            mk.LayerChange(glyph=name, layer=layer, source="Light", dx=-30.0, xAdvance=270.0,
                           sides={"left": mk.Side("=H", 100.0, 70.0)})
        ]
    data = report.as_json()
    names = [entry["glyph"] for entry in data["outOfSync"]]
    assert data["outOfSyncCount"] == 500
    assert "g0000" not in names
    assert names == [f"g{i:04d}" for i in range(1, 500)]
    assert len(json.dumps(data)) <= mk.MAX_ANSWER_BYTES


def test_a_heavy_problem_in_the_middle_is_left_out():
    report = mk.Report(checked=3)
    for i, text in enumerate(["short", "x" * 2_000_000, "short too"]):
        report.problems.append({"glyph": f"p{i}", "layer": "light", "source": "Light",
                                "side": "left", "key": "=H", "text": text})
    data = report.as_json()
    assert [p["glyph"] for p in data["problems"]] == ["p0", "p2"]
    assert data["problemsCount"] == 3


# --------------------------------------------------------------------------------------
# Update metrics: computed again only when what went first wrote its glyphs
# --------------------------------------------------------------------------------------


def test_update_metrics_while_someone_draws_another_glyph(tmp_path, monkeypatch):
    """Mei edits ``n`` (a key of its custom data, nothing Update metrics
    writes) every 0.25 s while Update metrics, computed in 0.5 s, runs: it is
    committed on top of her edits, computed once, not refused."""
    pytest.importorskip("fontra")
    from final_g2_bench import call, edit_custom_data, git_file, make_hive, open_font, request, run

    from fontra_hive.projectmanager import glyphPath
    from test_metrics_keys import write_package

    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    calls = {"n": 0}
    original = mk.compute

    def compute(*args, **kwargs):
        calls["n"] += 1
        time.sleep(0.5)
        return original(*args, **kwargs)

    monkeypatch.setattr(mk, "compute", compute)

    async def go():
        fontHandler, backend, _ = await open_font(hive)
        state = {"on": True, "edits": 0}

        async def draw():
            while state["on"]:
                state["edits"] += 1
                await edit_custom_data(fontHandler, "n", "mei", state["edits"])
                await asyncio.sleep(0.25)

        drawer = asyncio.ensure_future(draw())
        status, body = await call(hive.manager.metricsUpdateHandler(request("jeremie", method="POST")))
        state["on"] = False
        await drawer
        backend.flush()
        I = json.loads(git_file(hive, glyphPath("I")))["layers"]["light/foreground"]["glyph"]["xAdvance"]
        n = json.loads(git_file(hive, glyphPath("n")))
        await hive.manager.aclose()
        return status, state["edits"], I, (n.get("customData") or {}).get("com.example.final")

    status, edits, I, lastEdit = run(go())
    assert status == 200
    assert calls["n"] == 1
    assert I == 240
    assert edits >= 2 and lastEdit == edits  # every edit of Mei kept


@pytest.mark.parametrize("touched", [False, True])
def test_without_an_open_font_a_commit_meanwhile(tmp_path, monkeypatch, touched):
    """No font open: someone commits while Update metrics is computed. A
    commit of ``n`` (not written by Update metrics): committed on top, one
    computation. A commit of ``I`` (written by it): computed again, the
    other commit kept under it."""
    pytest.importorskip("fontra")
    from final_g2_bench import (
        ME,
        call,
        git_file,
        git_log,
        make_hive,
        request,
        run,
        slowed_compute,
        advance_in,
    )

    from fontra_hive.gitstore import GitRepoStore
    from fontra_hive.projectmanager import glyphPath
    from test_metrics_keys import write_package

    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    entered, release, calls = slowed_compute(monkeypatch)
    glyph = "I" if touched else "n"

    async def go():
        task = asyncio.ensure_future(call(hive.manager.metricsUpdateHandler(request("jeremie", method="POST"))))
        while not entered.is_set():
            await asyncio.sleep(0.005)
        store = GitRepoStore.open(hive.root / "Metrics.git")
        try:
            head = store.head("main")
            data = store.read_file(head, glyphPath(glyph))
            glyphData = json.loads(data)
            # A key of its custom data, its metrics keys kept.
            glyphData.setdefault("customData", {})["com.example.other"] = 1
            store.commit({glyphPath(glyph): (json.dumps(glyphData, indent=0) + "\n").encode()},
                         branch="main", message=f"Other {glyph}", author=ME, expected_head=head)
        finally:
            store.close()
        release.set()
        status, _ = await task
        await hive.manager.aclose()
        return status

    status = run(go())
    assert status == 200
    assert calls["n"] == (2 if touched else 1)
    log = [title for _, title in git_log(hive, hive.head)]
    assert log[0] == f"Other {glyph}" and log[-1].startswith("Update metrics")
    final = json.loads(git_file(hive, glyphPath(glyph)))
    assert (final.get("customData") or {}).get("com.example.other") == 1
    assert advance_in(git_file(hive, glyphPath("I"))) == 240
