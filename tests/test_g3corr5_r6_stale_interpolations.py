"""g3-corr5, G3R2-6 (claude/audit-securite-2026-12-11-g3-reverification-2.md):
an instance whose ``axesValues`` did not change took back the template's
``instanceInterpolations`` without a look at the masters of the file
written. A master added in Hive (SemiBold at 500): Regular (600) kept Light
0.5 / Bold 0.5 in a file of three masters. The template's are rendered only
while its masters (identifiers and places) are those of the file written;
otherwise none is written, GlyphsApp computes them again (an instance with
``manualInterpolation`` keeps its weights, but for a master the file no
longer has)."""

from __future__ import annotations

import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from test_g3s4_masters import SEMIBOLD, add_semibold  # noqa: E402
from test_glyphs_export import HIVETEST, export_to, imported  # noqa: E402

from fontra_hive import glyphssettings  # noqa: E402

LIGHT, BOLD = s4.LIGHT, s4.BOLD
INTERPOLATIONS = glyphssettings.INSTANCE_INTERPOLATIONS


def test_a_master_added_in_hive_leaves_the_weights_to_glyphsapp(tmp_path):
    package = imported(tmp_path / "p")
    add_semibold(package)
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    raw = s4.raw_of(out)
    assert {m["id"] for m in raw["fontMaster"]} == {LIGHT, SEMIBOLD, BOLD}
    for instance in raw["instances"]:
        assert INTERPOLATIONS not in instance, instance
    # Imported again and exported again: the same file (the template is now
    # the file of three masters, without weights).
    again = imported(tmp_path / "again", source=out)
    out2 = tmp_path / "out2.glyphs"
    export_to(again, out2)
    assert out2.read_bytes() == out.read_bytes()


def test_a_manual_instance_keeps_its_weights_when_a_master_is_added(tmp_path):
    def manual(raw):
        raw["instances"][1]["manualInterpolation"] = 1

    source = s4.rich_hivetest(tmp_path / "manual.glyphs", manual)
    package = imported(tmp_path / "p", source=source)
    add_semibold(package)
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    instances = s4.raw_of(out)["instances"]
    assert instances[1][INTERPOLATIONS] == s4.raw_of(source)["instances"][1][INTERPOLATIONS]
    assert INTERPOLATIONS not in instances[0] and INTERPOLATIONS not in instances[2]


def test_an_unchanged_font_keeps_them_byte_for_byte(tmp_path):
    package = imported(tmp_path / "p")
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    assert out.read_bytes() == HIVETEST.read_bytes()


def masters(*items):
    return {"fontMaster": [{"id": i, "axesValues": list(v)} for i, v in items]}


def test_without_stale_interpolations_pure():
    template = glyphssettings.masters_print(masters(("L", [300]), ("B", [900])))
    computed = {"name": "R", "axesValues": [600], INTERPOLATIONS: {"L": 0.5, "B": 0.5}}
    manual = {"name": "D", "axesValues": [600], "manualInterpolation": 1, INTERPOLATIONS: {"L": 0.2, "B": 0.8}}

    def run(font):
        font = dict(copy.deepcopy(font), instances=[copy.deepcopy(computed), copy.deepcopy(manual)])
        changed = glyphssettings.without_stale_interpolations(font, template)
        return changed, font["instances"]

    # The same masters, in another order: kept.
    assert run(masters(("B", [900]), ("L", [300]))) == (0, [computed, manual])
    # A master added: the computed ones out, the manual ones as they are.
    changed, instances = run(masters(("L", [300]), ("S", [500]), ("B", [900])))
    assert changed == 1 and INTERPOLATIONS not in instances[0] and instances[1] == manual
    # A master moved: the same.
    changed, instances = run(masters(("L", [300]), ("B", [800])))
    assert changed == 1 and INTERPOLATIONS not in instances[0]
    # A master taken out: a manual instance loses its weight for it only.
    changed, instances = run(masters(("L", [300])))
    assert changed == 2 and instances[1][INTERPOLATIONS] == {"L": 0.2}
    # No template (a font born in Hive): nothing.
    font = dict(masters(("L", [300])), instances=[copy.deepcopy(computed)])
    assert glyphssettings.without_stale_interpolations(font, None) == 0
    # Glyphs 2: the places by weightValue…
    g2 = {"fontMaster": [{"id": "L", "weightValue": 300}, {"id": "B", "weightValue": 900}]}
    assert glyphssettings.masters_print(g2) != glyphssettings.masters_print(
        {"fontMaster": [{"id": "L", "weightValue": 300}, {"id": "B", "weightValue": 800}]}
    )
