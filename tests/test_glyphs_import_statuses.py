"""The statuses of a Glyphs import stay those of the project: the status
definitions it already has (its default branch) are kept in their order,
with their values; a color of the file is the definition of the same RGBA;
a color none has is added at the end. So an import into a new branch merged
back by *Font settings only* does not change what the statuses of the
project's glyphs mean.

On variants of tests/data/glyphs/HiveTest.glyphs (its colors: Light green
on H and I, Purple on n, RGBA 255,200,0,255 on o). Skipped without Fontra
and fontra-glyphs."""

import asyncio
import json
import pathlib
import sys
from types import SimpleNamespace
from unittest import mock

import pytest

from fontra_hive import glyphsimport as gi
from fontra_hive.gitstore import GitRepoStore

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_glyphs_export import HIVETEST, imported, needs_glyphs  # noqa: E402
from test_glyphs_import import (  # noqa: E402
    USERS,
    glyph_of,
    read,
    sorted_dict,
    statuses,
    write_variant,
)

ORANGE = 1  # one of Glyphs' twelve colors, by index; HiveTest has none of it


def run(coro):
    return asyncio.run(coro)


def with_a_new_color(path: pathlib.Path) -> pathlib.Path:
    """HiveTest with one color more: Orange on A, which had none. Sorted by
    index, Orange comes before every color HiveTest has."""

    def change(font):
        index = font["glyphs"].index(glyph_of(font, "A"))
        font["glyphs"][index] = sorted_dict({**font["glyphs"][index], "color": ORANGE})

    return write_variant(path, change)


def convert(tmp_path, upload, statusDefinitions=None):
    from fontra_hive import importer

    work = tmp_path / "work"
    work.mkdir()
    extra = {"statusDefinitions": statusDefinitions} if statusDefinitions else {}
    return importer.convertToFontra(upload, upload.name, work, **extra)


def labels(definitions):
    return [(d["label"], d["value"]) for d in definitions]


def by_name(definitions, value):
    return next(d["label"] for d in definitions if d["value"] == value)


# --- pure helpers ----------------------------------------------------------------------


def test_the_definitions_kept_and_the_next_value():
    assert gi.base_definitions(None) is None and gi.base_definitions([]) is None
    kept = gi.base_definitions(
        [{"label": "Done", "value": 0, "color": [0, 1, 0, 1]}, "junk", {"value": True}, {"value": 1}]
    )
    assert kept == [{"label": "Done", "value": 0, "color": [0, 1, 0, 1]}, {"value": 1}]
    assert gi.next_status_value([{"value": 0}, {"value": 1}]) == 2
    assert gi.next_status_value([{"value": 0}, {"value": 5}]) == 6  # never a value taken
    assert gi.next_status_value([]) == 0


# --- the pass ---------------------------------------------------------------------------


def test_a_new_color_comes_last_and_moves_no_status(tmp_path):
    needs_glyphs()
    main = imported(tmp_path / "main")
    mainCustom, _, _, mainGlyphs = read(main)
    mainDefinitions = mainCustom[gi.STATUS_DEFINITIONS]
    assert labels(mainDefinitions) == [("Light green", 0), ("Purple", 1), ("255,200,0,255", 2)]

    upload = with_a_new_color(tmp_path / "HiveTest.glyphs")

    # Without the project's definitions (the defect): rebuilt from the
    # file alone, Orange first, and every status moves.
    alone = tmp_path / "alone"
    alone.mkdir()
    custom, _, _, glyphs = read(convert(alone, upload))
    assert labels(custom[gi.STATUS_DEFINITIONS])[0] == ("Orange", 0)
    assert statuses(glyphs["n"]) != statuses(mainGlyphs["n"])

    # With them: kept as they are, Orange added at the end.
    kept = tmp_path / "kept"
    kept.mkdir()
    custom, _, _, glyphs = read(convert(kept, upload, mainDefinitions))
    definitions = custom[gi.STATUS_DEFINITIONS]
    assert definitions[:3] == mainDefinitions
    assert labels(definitions) == [
        ("Light green", 0),
        ("Purple", 1),
        ("255,200,0,255", 2),
        ("Orange", 3),
    ]
    assert definitions[3]["color"] == pytest.approx(list(gi.GLYPHS_COLORS[ORANGE]))
    # No source that kept its color changes value; A has the new one.
    for name, glyph in mainGlyphs.items():
        if name != "A":
            assert statuses(glyphs[name]) == statuses(glyph), name
    assert statuses(glyphs["A"]) == [3, 3]


def test_definitions_of_the_project_that_the_file_does_not_use_stay(tmp_path):
    """A definition made in Hive (no color of the file has it) keeps its
    place and value; a file color that matches it by RGBA takes it."""
    needs_glyphs()
    project = [
        {"label": "To check", "value": 0, "color": [0.2, 0.2, 0.2, 1]},
        {"label": "Fine", "value": 1, "color": list(gi.GLYPHS_COLORS[8])},  # Purple's RGBA
    ]
    custom, _, _, glyphs = read(convert(tmp_path, with_a_new_color(tmp_path / "HiveTest.glyphs"), project))
    definitions = custom[gi.STATUS_DEFINITIONS]
    assert definitions[:2] == project
    assert labels(definitions[2:]) == [("Orange", 2), ("Light green", 3), ("255,200,0,255", 4)]
    assert statuses(glyphs["n"]) == [1, 1]  # Purple: the project's "Fine"
    assert statuses(glyphs["A"]) == [2, 2] and statuses(glyphs["H"]) == [3, 3]


# --- the route: the project's definitions reach the pass --------------------------------


def multipart_request(path: pathlib.Path, **query):
    data = path.read_bytes()

    class Part:
        name = "file"
        filename = path.name

        async def read_chunk(self, size):
            nonlocal data
            chunk, data = data[:size], data[size:]
            return chunk

    class Reader:
        part = Part()

        async def next(self):
            part, self.part = self.part, None
            return part

    return SimpleNamespace(multipart=mock.AsyncMock(return_value=Reader()), query=query)


def test_an_import_into_a_branch_keeps_the_statuses_of_the_default_branch(tmp_path):
    needs_glyphs()
    from test_import_limits import FakeApi, make_manager

    manager = make_manager(tmp_path, FakeApi())
    access = run(manager._projectAccess(None, "ana/AnaSans"))
    run(manager._import(multipart_request(HIVETEST), access))  # the project's font
    upload = with_a_new_color(tmp_path / "HiveTest.glyphs")
    answer = json.loads(
        run(manager._import(multipart_request(upload, branch="production"), access)).body
    )
    assert answer["branch"]["name"] == "production"

    store = GitRepoStore.open(manager.rootPath / "uid.git")
    try:
        main, branch = tmp_path / "main.fontra", tmp_path / "production.fontra"
        store.export(store.head("main"), main)
        store.export(store.head("production"), branch)
    finally:
        store.close()
    mainCustom, _, _, mainGlyphs = read(main)
    custom, _, _, glyphs = read(branch)
    definitions = custom[gi.STATUS_DEFINITIONS]
    assert definitions[:3] == mainCustom[gi.STATUS_DEFINITIONS]
    assert labels(definitions[3:]) == [("Orange", 3)]
    for name in ("H", "I", "n", "o"):
        assert statuses(glyphs[name]) == statuses(mainGlyphs[name]), name


def test_merged_font_settings_only_the_colors_of_main_stay(tmp_path):
    """The way back from production: the .glyphs with a new color into a new
    branch, merged into main by Font settings only. On main, n stays Purple
    and o stays 255,200,0,255; A, not merged, has no status."""
    needs_glyphs()
    from fontra_hive import hivemanager, importer
    from r2c_bench import body, make_manager, request, store_of

    manager = make_manager(tmp_path, imported(tmp_path / "main"), users=USERS)
    repo = manager.rootPath / "Mutator.git"
    definitions = hivemanager._statusDefinitionsOf(repo, "main")
    assert labels(definitions) == [("Light green", 0), ("Purple", 1), ("255,200,0,255", 2)]

    upload = with_a_new_color(tmp_path / "HiveTest.glyphs")
    work = tmp_path / "work"
    work.mkdir()
    font = importer.convertToFontra(upload, upload.name, work, statusDefinitions=definitions)
    manager.importIntoNewBranch(repo, None, "main", "production", font, filename=upload.name)

    async def preview():
        return await body(
            await manager.mergePreviewHandler(
                request("Mutator", "jeremie", **{"from": "production", "preset": "hive:font-settings-only"})
            )
        )

    seen = run(preview())

    async def merge():
        return await body(
            await manager.mergeHandler(
                request(
                    "Mutator",
                    "jeremie",
                    method="POST",
                    body={"preset": {"id": "hive:font-settings-only", "version": seen["preset"]["version"]}},
                    **{"from": "production", "fromHead": seen["fromHead"], "intoHead": seen["intoHead"]},
                )
            )
        )

    run(merge())
    store = store_of(manager)
    try:
        package = tmp_path / "merged.fontra"
        store.export(store.head("main"), package)
    finally:
        store.close()
    custom, _, _, glyphs = read(package)
    merged = custom[gi.STATUS_DEFINITIONS]
    assert labels(merged)[-1] == ("Orange", 3)  # the font settings came
    assert [by_name(merged, s) for s in statuses(glyphs["n"])] == ["Purple", "Purple"]
    assert [by_name(merged, s) for s in statuses(glyphs["o"])] == ["255,200,0,255"] * 2
    assert [by_name(merged, s) for s in statuses(glyphs["H"])] == ["Light green"] * 2
    assert statuses(glyphs["A"]) == [None, None]
