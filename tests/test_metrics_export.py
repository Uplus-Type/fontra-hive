"""Update metrics, then the Download as a .glyphs (G2 session 5): HiveTest
with H redrawn 20 wider to the left in Light is imported, Update metrics
is run on the commit, and the file the export writes is read back. I
(left and right ``=H``) is the one glyph that moves, in Light alone; its
keys, the other glyphs and the Bold layer are as they were. Needs Fontra
and fontra-glyphs (skipped without them)."""

import copy
import importlib.util
import pathlib
import shutil
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from test_glyphs_export import ME, export_to, needs_glyphs  # noqa: E402

from fontra_hive import metricskeys as mk  # noqa: E402
from fontra_hive.gitstore import GitRepoStore  # noqa: E402

DATA = pathlib.Path(__file__).parent / "data" / "glyphs"
LIGHT = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E01"
BOLD = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E02"


def make_module():
    spec = importlib.util.spec_from_file_location("make_hivetest", DATA / "make_hivetest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def wider_h(path: pathlib.Path) -> pathlib.Path:
    """HiveTest, H 20 wider to the left in Light (stems from x=20)."""
    module = make_module()
    font = copy.deepcopy(module.font)
    H = next(g for g in font["glyphs"] if g["glyphname"] == "H")
    rect = module.rect
    H["layers"][0]["shapes"] = [rect(20, 0, 90, 700), rect(560, 0, 610, 700), rect(20, 320, 610, 345)]
    path.write_text(module.dump(font) + "\n", encoding="utf-8")
    return path


def glyph_of(font, name):
    return next(g for g in font["glyphs"] if g["glyphname"] == name)


def layer_of(glyph, layerId):
    return next(l for l in glyph["layers"] if l["layerId"] == layerId)


def xs(layer):
    return sorted({node[0] for shape in layer["shapes"] for node in shape["nodes"]})


@pytest.fixture
def updated(tmp_path):
    """(the variant, the file exported after Update metrics, the report)."""
    needs_glyphs()
    from fontra_hive import importer

    source = wider_h(tmp_path / "HiveTest.glyphs")
    work = tmp_path / "work"
    work.mkdir()
    font = importer.convertToFontra(source, "HiveTest.glyphs", work)
    store = GitRepoStore.create(tmp_path / "project.git")
    head = store.import_directory(font, message="Import HiveTest.glyphs", author=ME)
    report, provider = mk.compute(store, head)
    changes = mk.glyph_changes(provider, report)
    new = store.commit(changes, branch="main", message=mk.commit_message(sorted(report.glyphs), report), author=ME, expected_head=head)
    package = tmp_path / "read" / "HiveTest.fontra"
    store.export(new, package)
    store.close()
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    return glyphsdiff.load(source), glyphsdiff.load(out), report


def test_only_i_moves_and_only_in_light(updated):
    before, after, report = updated
    assert list(report.changes) == ["I"]
    assert len(report.changes["I"]) == 1  # Light alone
    i0, i1 = glyph_of(before, "I"), glyph_of(after, "I")
    # Light: the left side bearing is H's now (20), the width follows (20 + 50 + 40).
    assert xs(layer_of(i0, LIGHT)) == [40, 90] and layer_of(i0, LIGHT)["width"] == 130
    assert xs(layer_of(i1, LIGHT)) == [20, 70] and layer_of(i1, LIGHT)["width"] == 110
    # Bold as it was.
    assert layer_of(i1, BOLD) == layer_of(i0, BOLD)


def test_the_keys_and_the_other_glyphs_are_as_they_were(updated):
    before, after, _ = updated
    i1 = glyph_of(after, "I")
    assert i1["metricLeft"] == "=H" and i1["metricRight"] == "=H"
    for name in [g["glyphname"] for g in before["glyphs"] if g["glyphname"] != "I"]:
        assert glyph_of(after, name) == glyph_of(before, name), name
    assert {k: v for k, v in after.items() if k != "glyphs"} == {k: v for k, v in before.items() if k != "glyphs"}


def test_a_second_update_has_nothing_to_do(tmp_path, updated):
    needs_glyphs()
    # `updated` exported the file; the same font imported again follows its keys but for I,
    # which the first Update settled: the report of the exported file is empty.
    from fontra_hive import importer

    _, _, _ = updated
    out = tmp_path / "out.glyphs"
    work = tmp_path / "again"
    work.mkdir()
    font = importer.convertToFontra(out, "HiveTest.glyphs", work)
    store = GitRepoStore.create(tmp_path / "again.git")
    head = store.import_directory(font, message="Import", author=ME)
    report, _ = mk.compute(store, head)
    store.close()
    assert not report.changes
