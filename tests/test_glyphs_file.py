"""What the GlyphsApp panel says of a branch's ``.glyphs`` (G2, session 4):
the route ``glyphs-file`` and :func:`fontra_hive.glyphssettings.exported_files`,
the masters of each file the export of a font without template writes, in
the file's order, and its default master (the panel names it when it is not
the first, as in HiveBorn-Italic-0). Checked against the export itself.
The pure part needs nothing; the rest is skipped without Fontra and
fontra-glyphs."""

import asyncio
import importlib.util
import json
import pathlib
import sys
import zipfile

import pytest

from fontra_hive import glyphssettings as gs

sys.path.insert(0, str(pathlib.Path(__file__).parent))

DATA = pathlib.Path(__file__).parent / "data"


def run(coro):
    return asyncio.run(coro)


def hiveborn():
    spec = importlib.util.spec_from_file_location("make_hiveborn", DATA / "make_hiveborn.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def font_data(package):
    return json.loads((package / "font-data.json").read_text("utf-8"))


def test_one_file_its_masters_and_its_default(tmp_path):
    package = hiveborn().write(tmp_path)
    assert gs.exported_files(font_data(package), "HiveBorn") == [
        # Hive's order (Fontra's Sources panel: by Weight, then Width), g3-s4.
        {"file": "HiveBorn.glyphs", "masters": ["Light", "Light Wide", "Bold"], "default": "Light"}
    ]


def test_a_discrete_axis_one_file_per_value_masters_by_id(tmp_path):
    package = hiveborn().write(tmp_path, discrete=True)
    assert gs.exported_files(font_data(package), "HiveBorn") == [
        # Hive's order, no more the ids' (g3-s4): Light, the default, first.
        {"file": "HiveBorn-Italic-0.glyphs", "masters": ["Light", "Light Wide", "Bold"], "default": "Light"},
        {"file": "HiveBorn-Italic-1.glyphs", "masters": ["Light Italic"], "default": "Light Italic"},
    ]


def test_no_master_at_the_default():
    data = {
        "axes": {"axes": [{"name": "Weight", "minValue": 100, "defaultValue": 400, "maxValue": 900}]},
        "sources": {"a": {"name": "Thin", "location": {"Weight": 100}},
                    "b": {"name": "Black", "location": {"Weight": 900}}},
    }
    assert gs.exported_files(data, "X") == [{"file": "X.glyphs", "masters": ["Thin", "Black"], "default": None}]


def test_what_the_export_writes_is_what_the_panel_says(tmp_path):
    pytest.importorskip("fontra")
    pytest.importorskip("fontra_glyphs")
    import glyphsdiff

    from fontra_hive import export

    for discrete in (False, True):
        folder = tmp_path / str(discrete)
        package = hiveborn().write(folder, discrete=discrete)
        said = gs.exported_files(font_data(package), "HiveBorn")
        result = run(export.build(package, folder / "work", "HiveBorn", "glyphs", None))
        unzipped = folder / "unzipped"
        if result.suffix == ".zip":
            with zipfile.ZipFile(result) as archive:
                archive.extractall(unzipped)
        else:
            unzipped.mkdir()
            (unzipped / "HiveBorn.glyphs").write_bytes(result.read_bytes())
        for entry in said:
            data = glyphsdiff.load(unzipped / entry["file"])
            assert [m["name"] for m in data["fontMaster"]] == entry["masters"]
            first = data["fontMaster"][0]["name"] == entry["default"]
            origins = [p for p in data.get("customParameters") or [] if p.get("name") == "Variable Font Origin"]
            assert bool(origins) == (not first)


def test_the_route(tmp_path):
    pytest.importorskip("fontra")
    pytest.importorskip("fontra_glyphs")
    from r2c_bench import body, make_manager, request
    from test_glyphs_export import imported

    async def ask(manager, **query):
        return await body(await manager.glyphsFileHandler(request("Mutator", "jeremie", **query)))

    package = hiveborn().write(tmp_path / "born", discrete=True)
    (tmp_path / "a").mkdir()
    manager = make_manager(tmp_path / "a", package)
    answer = run(ask(manager, branch="main"))
    assert answer == {
        "template": False,
        "files": [
            {"file": "Mutator-Italic-0.glyphs", "masters": ["Light", "Light Wide", "Bold"], "default": "Light"},
            {"file": "Mutator-Italic-1.glyphs", "masters": ["Light Italic"], "default": "Light Italic"},
        ],
        "instances": None,
        "customParameters": 0,
    }

    # Imported from Glyphs: the template says it all; its three instances.
    (tmp_path / "b").mkdir()
    manager = make_manager(tmp_path / "b", imported(tmp_path / "hivetest"))
    answer = run(ask(manager, branch="main"))
    assert (answer["template"], answer["files"], answer["instances"]) == (True, [], 3)
