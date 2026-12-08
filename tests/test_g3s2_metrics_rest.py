"""G3 session 2, what hotfix g2-metrics left (``claude/correctifs-g2-hotfix-
metrics.md``, "Ce qui reste"):

- a source of a glyph without a source of the font (an intermediate layer of
  Glyphs) in a font where a source has an italic angle is italic too: not
  measured upright, said with the same note as an italic master;
- the key fields of the GlyphsApp panel show a slashed zero (``=0`` and
  ``=O`` apart)."""

from __future__ import annotations

import json
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from fontra_hive import metricskeys as mk  # noqa: E402

LIGHT = "light/foreground"


def package_with_an_intermediate(tmp_path, angle):
    """The cases' package; the light source of the font has ``angle``; ``I``
    gets an intermediate source at weight 300 (no source of the font there),
    drawn as its light one, with its own keys."""
    pytest.importorskip("fontra")
    from test_metrics_keys import write_package

    from fontra_hive.projectmanager import glyphPath

    folder = write_package(tmp_path / f"italic{angle}.fontra")
    font = json.loads((folder / "font-data.json").read_text("utf-8"))
    font["sources"]["light"]["italicAngle"] = angle
    (folder / "font-data.json").write_text(json.dumps(font, indent=0) + "\n", "utf-8")
    path = folder / glyphPath("I")
    glyph = json.loads(path.read_text("utf-8"))
    glyph["sources"].append(
        {
            "name": "{300}",
            "layerName": "between",
            "location": {"weight": 300},
            "customData": {mk.METRICS_KEYS: {"left": "=40"}},
        }
    )
    glyph["layers"]["between"] = json.loads(json.dumps(glyph["layers"][LIGHT]))
    path.write_text(json.dumps(glyph, indent=0) + "\n", "utf-8")
    return folder


def report_of(tmp_path, angle):
    from final_g2_bench import ME

    from fontra_hive.gitstore import GitRepoStore

    folder = package_with_an_intermediate(tmp_path, angle)
    store = GitRepoStore.create(tmp_path / f"r{angle}.git")
    try:
        store.import_directory(folder, message="Import", author=ME)
        report, _ = mk.compute(store, store.head("main"), ["I"])
    finally:
        store.close()
    return report


def test_an_intermediate_source_of_an_italic_font_is_said_not_measured(tmp_path):
    report = report_of(tmp_path, -12)
    notes = {(n["glyph"], n["layer"], n["text"]) for n in report.notes}
    assert ("I", "between", mk.ITALIC_NOTE) in notes
    assert ("I", LIGHT, mk.ITALIC_NOTE) in notes  # the italic master, as before
    layers = {c.layer for c in report.changes.get("I", [])}
    assert "between" not in layers and LIGHT not in layers


def test_an_intermediate_source_of_an_upright_font_is_calculated(tmp_path):
    report = report_of(tmp_path, 0)
    assert not report.notes
    between = [c for c in report.changes.get("I", []) if c.layer == "between"]
    assert between and between[0].sides["left"].target == 40


def test_the_key_fields_show_a_slashed_zero():
    source = (
        pathlib.Path(mk.__file__).parent / "client" / "plugin" / "glyphsapp.js"
    ).read_text("utf-8")
    styles = source[source.index("const STYLES = `") :]
    styles = styles[: styles.index("`;")]
    rule = re.search(r"\.fields \.key input \{([^}]*)\}", styles)
    assert rule, "no rule for the key fields"
    assert "slashed-zero" in rule.group(1)
    assert "monospace" in rule.group(1)  # a font whose zero is slashed, else monospace's
    assert re.search(r"\.drift \{[^}]*slashed-zero", styles)
