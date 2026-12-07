"""G2-1 (security audit of G2, 7 Dec 2026): ``glyphs-file`` built the list of
every combination of the values of a font's discrete axes on the server's
event loop, without a bound: six axes of ten values, a million combinations,
7 s of a frozen server and 600 MB, for a reader. The audit's measure,
turned round.

Now there are at most :data:`fontra_hive.export.MAX_COMBINATIONS` (64)
combinations wherever they are counted (``exported_files``,
``export.discrete_combinations``, the panel through the route); beyond, the
route, the Download and the panel say one sentence
(:data:`fontra_hive.export.TOO_MANY_COMBINATIONS`). ``glyphs-file`` is
computed in the history's executor. The Download erases the copy of each
combination once its file is written; a value given twice counts once."""

import asyncio
import importlib.util
import json
import pathlib
import sys
import time
import types

import pytest

from fontra_hive import export
from fontra_hive import glyphssettings as gs

sys.path.insert(0, str(pathlib.Path(__file__).parent))

DATA = pathlib.Path(__file__).parent / "data"
LATENCY = 0.1  # seconds: the loop's longest wait allowed

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie Hornus"},
        "mei": {"name": "Mei Chen"},
        "rita": {"name": "Rita Reviewer"},
    },
    "organizations": {
        "uplustype": {"name": "U+Type", "members": {"jeremie": "owner"}, "base_role": "designer"}
    },
    "projects": {
        "Discrete": {"owner": "uplustype", "collaborators": {"mei": "manager", "rita": "reviewer"}},
    },
}


def font_data(axes: int, values: int = 10) -> dict:
    """A font with one continuous axis and ``axes`` discrete axes of
    ``values`` values each."""
    allAxes = [{"name": "Weight", "label": "Weight", "tag": "wght", "minValue": 100,
                "defaultValue": 100, "maxValue": 900}]
    for i in range(axes):
        allAxes.append({"name": f"D{i}", "label": f"D{i}", "tag": f"D{i:03d}",
                        "values": list(range(values)), "defaultValue": 0})
    return {
        "unitsPerEm": 1000,
        "axes": {"axes": allAxes},
        "sources": {
            "light": {"name": "Light", "location": {"Weight": 100}},
            "bold": {"name": "Bold", "location": {"Weight": 900}},
        },
    }


def write_package(folder: pathlib.Path, data: dict) -> pathlib.Path:
    folder.mkdir(parents=True)
    (folder / "font-data.json").write_text(json.dumps(data) + "\n", "utf-8")
    (folder / "glyphs").mkdir()
    (folder / "glyphs" / "A^1.json").write_text(
        json.dumps({"name": "A", "sources": [{"name": "Light", "layerName": "light", "locationBase": "light"}],
                    "layers": {"light": {"glyph": {"xAdvance": 500}}}}) + "\n",
        "utf-8",
    )
    (folder / "glyph-info.csv").write_text("glyph name;code points\nA;U+0041\n", "utf-8")
    return folder


def hiveborn():
    spec = importlib.util.spec_from_file_location("make_hiveborn", DATA / "make_hiveborn.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- the count, pure --------------------------------------------------------------------


def test_six_axes_of_ten_values_are_refused_before_any_is_named():
    started = time.perf_counter()
    with pytest.raises(export.TooManyCombinations) as refused:
        gs.exported_files(font_data(6), "Font")
    assert time.perf_counter() - started < LATENCY
    assert str(refused.value) == export.TOO_MANY_COMBINATIONS
    assert export.combinations_refusal(font_data(6)) == export.TOO_MANY_COMBINATIONS


def test_sixty_four_is_the_most():
    assert export.MAX_COMBINATIONS == 64
    assert len(gs.exported_files(font_data(6, values=2), "Font")) == 64  # 2**6
    assert export.combinations_refusal(font_data(6, values=2)) is None
    data = font_data(2, values=2)
    data["axes"]["axes"][1]["values"] = list(range(5))
    data["axes"]["axes"][2]["values"] = list(range(13))  # 5 × 13 = 65
    with pytest.raises(export.TooManyCombinations):
        gs.exported_files(data, "Font")
    assert export.combinations_refusal(data) == export.TOO_MANY_COMBINATIONS


def test_one_axis_of_a_million_values_is_counted_cheaply():
    data = font_data(1, values=10**6)
    started = time.perf_counter()
    assert export.combinations_refusal(data) == export.TOO_MANY_COMBINATIONS
    assert time.perf_counter() - started < LATENCY
    assert len(export.discrete_values(0, list(range(10**6)))) == export.MAX_COMBINATIONS + 1


def test_a_value_given_twice_counts_once():
    data = font_data(1, values=2)
    data["axes"]["axes"][1]["values"] = [0, 1, 1, 1.0]
    files = gs.exported_files(data, "Font")
    assert [f["file"] for f in files] == ["Font-D0-0.glyphs", "Font-D0-1.glyphs"]
    assert export.discrete_values(1, [0, 1, 1, 1.0, 2]) == [1, 0, 2]  # the default first


def test_hiveborn_still_gives_two_files(tmp_path):
    package = hiveborn().write(tmp_path, discrete=True)
    data = json.loads((package / "font-data.json").read_text("utf-8"))
    assert [f["file"] for f in gs.exported_files(data, "HiveBorn")] == [
        "HiveBorn-Italic-0.glyphs",
        "HiveBorn-Italic-1.glyphs",
    ]


def test_the_export_counts_as_the_panel_does():
    pytest.importorskip("fontra")
    from fontra.core.classes import DiscreteFontAxis

    axes = [DiscreteFontAxis(name=f"D{i}", label=f"D{i}", tag=f"D{i:03d}", values=list(range(10)), defaultValue=0)
            for i in range(6)]
    with pytest.raises(export.TooManyCombinations):
        export.discrete_combinations(axes)
    axes = [DiscreteFontAxis(name="D", label="D", tag="DDDD", values=[0, 1, 1, 1.0], defaultValue=1)]
    assert export.discrete_combinations(axes) == [{"D": 1}, {"D": 0}]


# --- the route, the Download ------------------------------------------------------------


def make_manager(tmp_path, package):
    from fontra_hive.access import DevDirectory
    from fontra_hive.gitstore import GitRepoStore, Signature
    from fontra_hive.projectmanager import DevHiveProjectManager

    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Discrete.git")
    store.import_directory(package, message="Import", author=Signature("Import", "import@example.com"))
    store.close()
    users = tmp_path / "hive-dev-users.json"
    users.write_text(json.dumps(USERS), encoding="utf-8")
    return DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=60.0)


def request(user, **query):
    from fontra_hive.projectmanager import DEV_USER_COOKIE

    return types.SimpleNamespace(
        match_info={"name": "Discrete"},
        query=query,
        cookies={DEV_USER_COOKIE: user},
        headers={"Origin": "http://localhost:8000"},
        host="localhost:8000",
        method="GET",
    )


class Ticker:
    """The longest the event loop went without running a 10 ms sleeper."""

    def __init__(self):
        self.longest = 0.0
        self.on = True

    async def run(self):
        last = time.perf_counter()
        while self.on:
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            self.longest = max(self.longest, now - last - 0.01)
            last = now

    def start(self):
        self.task = asyncio.ensure_future(self.run())
        return self

    async def stop(self):
        self.on = False
        await self.task
        return self.longest


def test_the_route_refuses_quickly_and_the_loop_answers(tmp_path):
    pytest.importorskip("fontra")
    manager = make_manager(tmp_path, write_package(tmp_path / "d.fontra", font_data(6)))

    async def go():
        ticker = Ticker().start()
        await asyncio.sleep(0.05)
        started = time.perf_counter()
        response = await manager.glyphsFileHandler(request("rita"))  # a reviewer: read only
        took = time.perf_counter() - started
        longest = await ticker.stop()
        await manager.aclose()
        return response, took, longest

    response, took, longest = asyncio.run(go())
    body = json.loads(response.body)
    assert response.status == 200
    assert body["files"] == [] and body["refused"] == export.TOO_MANY_COMBINATIONS
    assert body["template"] is False
    assert len(response.body) < 2000
    assert took < 1.0
    assert longest < LATENCY


def test_the_route_runs_in_the_history_executor(tmp_path, monkeypatch):
    pytest.importorskip("fontra")
    import threading

    from fontra_hive import projectmanager

    manager = make_manager(tmp_path, write_package(tmp_path / "d.fontra", font_data(1, values=2)))
    threads = []
    original = projectmanager._glyphsFile

    def spy(*args):
        threads.append(threading.current_thread().name)
        return original(*args)

    monkeypatch.setattr(projectmanager, "_glyphsFile", spy)

    async def go():
        response = await manager.glyphsFileHandler(request("rita"))
        await manager.aclose()
        return json.loads(response.body)

    body = asyncio.run(go())
    assert [f["file"] for f in body["files"]] == ["Discrete-D0-0.glyphs", "Discrete-D0-1.glyphs"]
    assert "refused" not in body
    assert threads and all(name.startswith("hive-history") for name in threads)


def test_the_download_refuses_with_the_same_sentence(tmp_path):
    pytest.importorskip("fontra")
    pytest.importorskip("fontra_glyphs")
    from aiohttp import web

    manager = make_manager(tmp_path, write_package(tmp_path / "d.fontra", font_data(6)))

    async def go():
        try:
            with pytest.raises(web.HTTPUnprocessableEntity) as refused:
                await manager.exportHandler(request("mei", format="glyphs", branch="main"))
            return refused.value.text, set(manager.exportsInProgress)
        finally:
            await manager.aclose()

    text, inProgress = asyncio.run(go())
    assert text == export.TOO_MANY_COMBINATIONS
    assert inProgress == set()  # the next export is not refused as "in progress"


def test_a_refused_run_says_the_sentence():
    from fontra_hive import runner

    result = types.SimpleNamespace(reason=runner.REFUSED_COMBINATIONS, state=runner.INVALID)
    assert export.failure_message(result) == export.TOO_MANY_COMBINATIONS
    error = RuntimeError("in an action")
    error.__cause__ = export.TooManyCombinations(export.TOO_MANY_COMBINATIONS)
    assert runner._refusedCombinations(error) and not runner._refusedFeatures(error)


def test_each_copy_is_erased_once_its_file_is_written(tmp_path, monkeypatch):
    pytest.importorskip("fontra")
    package = hiveborn().write(tmp_path / "born", discrete=True)
    out = tmp_path / "out"
    work = tmp_path / "work"
    out.mkdir()
    work.mkdir()
    seen = []

    async def write(package, folder, stem):
        # What is left of the copies when a file is written: its own only.
        seen.append(sorted(p.name for p in (out / "discrete").iterdir()))
        folder.mkdir(parents=True, exist_ok=True)
        written = folder / f"{stem}.glyphs"
        written.write_text("{}\n", "utf-8")
        report = types.SimpleNamespace(seconds=0.0, refused=[], summary=lambda: "Glyphs: 1 master")
        return written, report

    monkeypatch.setattr(export, "_write_glyphs", write)
    result = asyncio.run(export._build_glyphs(package, work, out, "HiveBorn"))
    assert result.name == "HiveBorn-glyphs.zip"
    assert seen == [["HiveBorn-Italic-0.fontra"], ["HiveBorn-Italic-1.fontra"]]
    assert list((out / "discrete").iterdir()) == []
