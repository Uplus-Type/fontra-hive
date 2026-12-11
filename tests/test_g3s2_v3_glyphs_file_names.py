"""G3 session 2, audit G2-V3: the names of the files of the export to
Glyphs are bounded whatever the number of discrete axes (the whole name is
cut, with a hash), the discrete axes of one value name no file, and the
answer of the glyphs-file route is bounded hard (``filesCount``)."""

from __future__ import annotations

import json
import pathlib
import sys
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from fontra_hive import export  # noqa: E402
from fontra_hive import glyphssettings as gs  # noqa: E402


def font(singles, doubles=6, nameChars=48):
    """``doubles`` discrete axes of two values and ``singles`` of one."""
    axes = [{"name": "Weight", "label": "Weight", "tag": "wght", "minValue": 100, "defaultValue": 100, "maxValue": 900}]
    for i in range(doubles):
        axes.append({"name": f"D{i}", "label": f"D{i}", "tag": f"D{i:03d}", "values": [0, 1], "defaultValue": 0})
    for i in range(singles):
        axes.append({"name": f"S{i:05d}".ljust(nameChars, "s"), "label": f"S{i}", "tag": f"S{i:03x}"[:4], "values": [0], "defaultValue": 0})
    return {
        "unitsPerEm": 1000,
        "axes": {"axes": axes},
        "sources": {"light": {"name": "Light", "location": {"Weight": 100}}, "bold": {"name": "Bold", "location": {"Weight": 900}}},
    }


# --- pure ----------------------------------------------------------------------------


def test_the_whole_name_is_cut_with_a_hash():
    combination = {f"D{i}" + "a" * 60: i % 2 for i in range(40)}
    other = dict(combination)
    other[list(other)[-1]] = 0  # the last axis only differs
    a = export.combination_stem("Font", combination)
    b = export.combination_stem("Font", other)
    assert len(a) <= export.FILE_STEM_CHARACTERS and len(b) <= export.FILE_STEM_CHARACTERS
    assert a != b and a[:150] == b[:150]
    assert export.combination_stem("Font", combination) == a  # the same file
    # A short name is as it was.
    assert export.combination_stem("HiveBorn", {"Italic": 1.0}) == "HiveBorn-Italic-1"


def test_the_axes_of_one_value_name_no_file():
    assert export.combination_stem("Font", {"Italic": 1, "Opsz": 0}, {"Opsz"}) == "Font-Italic-1"
    assert export.combination_stem("Font", {"Opsz": 0}, {"Opsz"}) == "Font"


def test_exported_files_with_many_axes_of_one_value():
    t0 = time.perf_counter()
    files = gs.exported_files(font(6000), "Font")
    seconds = time.perf_counter() - t0
    names = [f["file"] for f in files]
    assert len(files) == 64 and len(set(names)) == 64
    assert max(len(n) for n in names) <= export.FILE_STEM_CHARACTERS + len(".glyphs")
    assert names[0] == "Font-D0-0-D1-0-D2-0-D3-0-D4-0-D5-0.glyphs"
    assert all("S0" not in n for n in names)
    assert files[0]["masters"] == ["Light", "Bold"]  # the sources are at the defaults; Hive's order (g3-s4)
    assert seconds < 5, seconds


def test_only_axes_of_one_value_make_one_file():
    files = gs.exported_files(font(3, doubles=0), "Font")
    assert [f["file"] for f in files] == ["Font.glyphs"]
    assert files[0]["masters"] == ["Light", "Bold"]  # Hive's order (g3-s4), with discrete axes


def test_a_source_off_the_value_of_an_axis_of_one_value_is_in_no_file():
    data = font(1, doubles=1)
    single = data["axes"]["axes"][-1]["name"]
    data["sources"]["odd"] = {"name": "Odd", "location": {"Weight": 100, single: 5}}
    files = gs.exported_files(data, "Font")
    assert [f["file"] for f in files] == ["Font-D0-0.glyphs", "Font-D0-1.glyphs"]
    assert all("Odd" not in f["masters"] for f in files)


def test_the_export_names_its_files_as_the_panel_does():
    pytest.importorskip("fontra")
    from fontra.core.classes import Axes, structure

    data = font(5, doubles=2)
    axes = structure(data["axes"], Axes).axes
    combinations = export.discrete_combinations(axes)
    single = export.discrete_single_axes(axes)
    names = [export.combination_stem("Font", c, single) + ".glyphs" for c in combinations]
    assert names == [f["file"] for f in gs.exported_files(data, "Font")]
    # Each combination still pins the axes of one value (instantiated).
    assert all(all(c[name] == 0 for name in single) for c in combinations)
    assert len(combinations) == 4


# --- the route --------------------------------------------------------------------------


def test_the_answer_with_6000_axes_of_one_value_is_bounded(tmp_path):
    pytest.importorskip("fontra")
    from final_g2_bench import Ticker, call, discrete_package, make_hive, request, run

    from fontra_hive.projectmanager import GLYPHS_FILE_ANSWER_BYTES

    hive = make_hive(tmp_path, discrete_package(tmp_path / "d.fontra", font(6000)))

    async def go():
        ticker = Ticker().start()
        status, body = await call(hive.manager.glyphsFileHandler(request("rita")))
        loop = await ticker.stop()
        await hive.manager.aclose()
        return status, body, loop

    status, body, loop = run(go())
    assert status == 200
    assert len(body) <= GLYPHS_FILE_ANSWER_BYTES < 100_000
    answer = json.loads(body)
    assert len(answer["files"]) == 64
    assert loop < 0.1


def test_the_bound_is_hard(tmp_path, monkeypatch):
    """Beyond the bound once the masters are cut: the first files, and how
    many there are."""
    pytest.importorskip("fontra")
    from final_g2_bench import discrete_package, make_hive, run

    from fontra_hive import projectmanager as pm

    hive = make_hive(tmp_path, discrete_package(tmp_path / "d.fontra", font(0)))
    store = pm.GitRepoStore.open(hive.root / "Metrics.git")
    try:
        head = store.head("main")
    finally:
        store.close()
    monkeypatch.setattr(pm, "GLYPHS_FILE_ANSWER_BYTES", 3000)
    body = pm._glyphsFile(hive.root / "Metrics.git", head, "Font")
    answer = json.loads(body)
    assert len(body) <= 3000
    assert answer["filesCount"] == 64
    assert 0 < len(answer["files"]) < 64
    assert answer["files"][0]["file"] == "Font-D0-0-D1-0-D2-0-D3-0-D4-0-D5-0.glyphs"
    assert answer["files"][0]["mastersCount"] == 2
    monkeypatch.setattr(pm, "GLYPHS_FILE_ANSWER_BYTES", 64_000)
    whole = json.loads(pm._glyphsFile(hive.root / "Metrics.git", head, "Font"))
    assert "filesCount" not in whole and len(whole["files"]) == 64
    run(hive.manager.aclose())
