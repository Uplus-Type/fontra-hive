"""RV-R2D-3 (R2d's re-check, 1 Dec 2026): the drawing of a version counted
contours, not points: 10,000 components of a contour of 2,000 points passed
without simplification (about 5 GiB). Now the points of each glyph are read
from its file before it is instantiated, and a drawing stops at
versionglyph.MAX_POINTS (200,000): a component beyond is drawn as its box,
the box of its sources, never instantiated, and the answer says so."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("fontra")

from fontra_hive import merge, versionglyph  # noqa: E402
from fontra_hive.projectmanager import glyphPath  # noqa: E402
from r2c_bench import store_of  # noqa: E402
from r2d_bench import TRANSFORM, cjk_project  # noqa: E402
from test_partial_merge import LIGHT, MEI  # noqa: E402

dump = merge._dump_json


def points_files(components: int, points: int) -> dict[str, bytes]:
    """``dense``: one contour of ``points`` points; ``wide``: ``components``
    times ``dense`` (the re-check's glyphs)."""
    contour = {
        "points": [{"x": (i * 37) % 1000, "y": (i * 61) % 1000} for i in range(points)],
        "isClosed": True,
    }
    source = [{"name": "Light", "layerName": LIGHT, "locationBase": LIGHT}]
    return {
        glyphPath("dense"): dump(
            {
                "name": "dense",
                "sources": source,
                "layers": {LIGHT: {"glyph": {"xAdvance": 1000, "path": {"contours": [contour]}}}},
            }
        ),
        glyphPath("wide"): dump(
            {
                "name": "wide",
                "sources": source,
                "layers": {
                    LIGHT: {
                        "glyph": {
                            "xAdvance": 1000,
                            "components": [
                                {
                                    "name": "dense",
                                    "transformation": dict(TRANSFORM, translateX=i),
                                    "location": {},
                                }
                                for i in range(components)
                            ],
                        }
                    }
                },
            }
        ),
    }


def outline_of(tmp_path, components, points, glyph="wide"):
    manager = cjk_project(tmp_path, n=50, work=False)
    store = store_of(manager)
    try:
        head = store.commit(
            points_files(components, points), branch="main", message="Dense", author=MEI
        )
        started = time.perf_counter()
        result = versionglyph.glyph_outline(store, head, glyph)
        return result, time.perf_counter() - started
    finally:
        store.close()


def drawn_points(result):
    return sum(len(c["points"]) for c in result["contours"])


def test_rv_r2d3_ten_thousand_dense_components_stop_at_the_points(tmp_path):
    """The re-check's glyph: 10,000 components of a contour of 2,000 points
    (20 million points, about 5 GiB before). The points of ``dense`` are
    read once, before it is instantiated: 100 drawn, the others as their
    box, said."""
    result, seconds = outline_of(tmp_path, 10_000, 2_000)
    boxes = len(result["contours"]) - versionglyph.MAX_POINTS // 2_000
    assert result["simplified"] is True
    assert boxes > 9_000
    assert drawn_points(result) == versionglyph.MAX_POINTS + 4 * boxes
    assert "200,000 points" in result["simplification"]
    assert seconds < 10
    # Each box is the bounds of dense, moved as its component.
    xs = [p["x"] for p in result["contours"][-1]["points"]]
    assert min(xs) >= 9_000


def test_rv_r2d3_within_the_points_nothing_changes(tmp_path):
    """50 × 2,000 points: within the budget, drawn whole, as before."""
    result, _ = outline_of(tmp_path, 50, 2_000)
    assert result["simplified"] is False and result["simplification"] is None
    assert drawn_points(result) == 50 * 2_000


def test_rv_r2d3_one_component_too_dense_is_its_box(tmp_path):
    """A component of 300,000 points: its box, never instantiated; the
    glyph asked for is its own file, drawn whole."""
    result, _ = outline_of(tmp_path, 1, 300_000)
    assert result["simplified"] is True
    assert len(result["contours"]) == 1 and drawn_points(result) == 4
    alone, _ = outline_of(tmp_path / "alone", 1, 300_000, glyph="dense")
    assert alone["simplified"] is False and drawn_points(alone) == 300_000


def test_rv_r2d3_the_budget_reads_points_before_instantiating(monkeypatch):
    """Budget.spendPoints reads a glyph's points from its layers, once per
    glyph; a glyph that does not fit is not spent."""
    from types import SimpleNamespace

    from fontra.core.path import PackedPath

    path = PackedPath.fromUnpackedContours(
        [{"points": [{"x": i, "y": i} for i in range(1_500)], "isClosed": True}]
    )
    layer = SimpleNamespace(glyph=SimpleNamespace(path=path))
    glyph = SimpleNamespace(name="g", layers={"a": layer, "b": layer})
    budget = versionglyph.Budget(points=4_000)
    assert budget.spendPoints(glyph) and budget.spendPoints(glyph)
    assert budget.pointsLeft == 1_000
    assert not budget.spendPoints(glyph)
    assert budget.pointsLeft == 1_000 and budget.pointCounts == {"g": 1_500}


