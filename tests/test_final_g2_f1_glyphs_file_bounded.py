"""G2-F1 (final verification of G2, 8 Dec 2026): ``GET …/glyphs-file``, what
the GlyphsApp panel asks, named each of the 64 files of a font after every
discrete axis, the whole name, without a bound, and serialized the answer on
the event loop: 6 MB of axis names (6.4 kB once compressed in git) gave a
answer of 384 MB, the loop blocked 0.62 s, the memory up to 1.9 GB. A reader
was enough.

Now a discrete axis' name enters a file name cut to 40 characters, then a
short hash of the whole name (``export.axis_in_file``), for the Download's
files too; the answer is written as bytes in the history's thread, its
masters' names cut the same way, and weighs at most
``GLYPHS_FILE_ANSWER_BYTES``. The proof's bench, turned round: under 100 kB
whatever the axes' names, and under 100 ms of loop."""

import asyncio
import json
import pathlib
import sys
import time
import zipfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from fontra_hive import export  # noqa: E402
from fontra_hive import glyphssettings as gs  # noqa: E402

LONG = 1_000_000


def test_a_long_axis_name_is_cut_and_keeps_apart():
    short = "Italic"
    assert export.axis_in_file(short) == short
    exact = "x" * export.AXIS_NAME_IN_FILE
    assert export.axis_in_file(exact) == exact
    a, b = "D" + "a" * LONG, "D" + "a" * (LONG - 1) + "b"
    cutA, cutB = export.axis_in_file(a), export.axis_in_file(b)
    assert cutA != cutB
    assert cutA.startswith(a[: export.AXIS_NAME_IN_FILE])
    assert len(cutA) == export.AXIS_NAME_IN_FILE + 9
    assert export.axis_in_file(a) == cutA  # the same name, the same file
    # Not text: said as text, cut the same way.
    assert export.axis_in_file(12) == "12"


def test_the_file_names_are_bounded_whatever_the_axes():
    axes = [{"name": "Weight", "minValue": 100, "defaultValue": 100, "maxValue": 900}]
    for i in range(6):
        axes.append({"name": f"D{i}" + "a" * LONG, "values": [0, 1], "defaultValue": 0})
    data = {"axes": {"axes": axes}, "sources": {"light": {"name": "Light", "location": {"Weight": 100}}}}
    files = gs.exported_files(data, "Font")
    assert len(files) == 64
    names = [f["file"] for f in files]
    assert len(set(names)) == 64
    longest = max(len(n) for n in names)
    assert longest <= len("Font") + 6 * (2 + export.AXIS_NAME_IN_FILE + 9 + 1 + 1) + len(".glyphs")


def _answer(tmp_path, chars):
    from final_g2_bench import (
        Ticker,
        axis_font,
        call,
        discrete_package,
        make_hive,
        measure,
        request,
        run,
        strict_json,
    )

    folder = tmp_path / f"a{chars}"
    folder.mkdir()
    package = discrete_package(folder / "d.fontra", axis_font(chars))
    hive = make_hive(folder, package)

    async def go():
        ticker = Ticker().start()
        await asyncio.sleep(0.05)
        started = time.perf_counter()
        status, body = await call(hive.manager.glyphsFileHandler(request("rita")))
        took = time.perf_counter() - started
        longest = await ticker.stop()
        await hive.manager.aclose()
        return status, body, took, longest

    status, body, took, longest = run(go())
    data = strict_json(body) if status == 200 else {}
    files = data.get("files") or []
    measure(
        "final_g2_f1",
        axis_name_chars=chars,
        status=status,
        files=len(files),
        response_bytes=len(body or b""),
        longest_file_name=max((len(f["file"]) for f in files), default=0),
        seconds=round(took, 2),
        loop_blocked=longest,
    )
    return status, body, data, longest


@pytest.mark.parametrize("chars", [0, 100_000, LONG])
def test_the_glyphs_file_answer_stays_small_whatever_the_axis_names(tmp_path, chars):
    """The proof's bench (Rita, a reviewer): six discrete axes of two
    values, each named by ``chars`` more characters."""
    pytest.importorskip("fontra")
    status, body, data, longest = _answer(tmp_path, chars)
    assert status == 200
    assert len(data["files"]) == 64
    assert len({f["file"] for f in data["files"]}) == 64
    assert len(body) < 100_000
    assert longest < 0.1


def test_many_masters_give_the_first_of_each_file_and_their_count(tmp_path):
    """2,000 sources whose names have 200 characters: each name is cut, and
    beyond GLYPHS_FILE_ANSWER_BYTES each file gives its first master (what
    the panel compares with the default) and how many it has."""
    pytest.importorskip("fontra")
    from final_g2_bench import call, discrete_package, make_hive, request, run, strict_json

    from fontra_hive import projectmanager

    axes = [
        {"name": "Weight", "label": "Weight", "tag": "wght", "minValue": 100, "defaultValue": 100, "maxValue": 900},
        {"name": "Italic", "label": "Italic", "tag": "ital", "values": [0, 1], "defaultValue": 0},
    ]
    sources = {
        f"s{i:04d}": {
            "name": f"{i:04d}" + "m" * 200,
            "location": {"Weight": 100 + (i % 800), "Italic": i % 2},
        }
        for i in range(2000)
    }
    package = discrete_package(tmp_path / "d.fontra", {"unitsPerEm": 1000, "axes": {"axes": axes}, "sources": sources})
    hive = make_hive(tmp_path, package)

    async def go():
        status, body = await call(hive.manager.glyphsFileHandler(request("rita")))
        await hive.manager.aclose()
        return status, body

    status, body = run(go())
    assert status == 200
    assert len(body) <= projectmanager.GLYPHS_FILE_ANSWER_BYTES
    data = strict_json(body)
    assert [f["mastersCount"] for f in data["files"]] == [1000, 1000]
    for f in data["files"]:
        assert len(f["masters"]) == 1
        assert len(f["masters"][0]) == export.AXIS_NAME_IN_FILE + 9
        assert f["default"] is None or len(f["default"]) == export.AXIS_NAME_IN_FILE + 9


def test_short_names_are_given_whole(tmp_path):
    """Names of 40 characters at most are given as they are, every master
    listed: the panel's answer does not change for a usual font."""
    pytest.importorskip("fontra")
    from final_g2_bench import call, discrete_package, make_hive, request, run, strict_json

    axes = [
        {"name": "Weight", "label": "Weight", "tag": "wght", "minValue": 100, "defaultValue": 100, "maxValue": 900},
        {"name": "Italic", "label": "Italic", "tag": "ital", "values": [0, 1], "defaultValue": 0},
    ]
    sources = {
        "a": {"name": "Light", "location": {"Weight": 100}},
        "b": {"name": "Bold", "location": {"Weight": 900}},
        "c": {"name": "Light Italic", "location": {"Weight": 100, "Italic": 1}},
    }
    package = discrete_package(tmp_path / "d.fontra", {"unitsPerEm": 1000, "axes": {"axes": axes}, "sources": sources})
    hive = make_hive(tmp_path, package)

    async def go():
        status, body = await call(hive.manager.glyphsFileHandler(request("rita")))
        await hive.manager.aclose()
        return status, body

    status, body = run(go())
    assert status == 200
    assert strict_json(body)["files"] == [
        {"file": "Metrics-Italic-0.glyphs", "masters": ["Light", "Bold"], "default": "Light"},
        {"file": "Metrics-Italic-1.glyphs", "masters": ["Light Italic"], "default": "Light Italic"},
    ]


def test_the_download_names_its_files_with_the_names_cut(tmp_path):
    """The Download of a font whose discrete axis has a name of 100,000
    characters: its Glyphs files are named as the panel says, the name cut."""
    pytest.importorskip("fontra")
    pytest.importorskip("fontra_glyphs")
    import importlib.util

    data = pathlib.Path(__file__).parent / "data"
    spec = importlib.util.spec_from_file_location("make_hiveborn", data / "make_hiveborn.py")
    hiveborn = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hiveborn)
    package = hiveborn.write(tmp_path / "born", discrete=True)
    longName = "Italic" + "x" * 100_000
    for path in package.rglob("*.json"):
        text = path.read_text("utf-8")
        if '"Italic"' in text:
            path.write_text(text.replace('"Italic"', json.dumps(longName)), "utf-8")
    fontData = json.loads((package / "font-data.json").read_text("utf-8"))
    said = [f["file"] for f in gs.exported_files(fontData, "HiveBorn")]
    assert len(said) == 2 and all(len(name) < 120 for name in said)

    result = asyncio.run(export.build(package, tmp_path / "work", "HiveBorn", "glyphs", None))
    assert result.suffix == ".zip"
    with zipfile.ZipFile(result) as archive:
        names = sorted(pathlib.PurePath(n).name for n in archive.namelist() if n.endswith(".glyphs"))
    assert names == sorted(said)
