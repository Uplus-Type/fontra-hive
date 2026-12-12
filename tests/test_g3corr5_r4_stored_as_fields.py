"""g3-corr5, G3R2-4 (claude/audit-securite-2026-12-11-g3-reverification-2.md):
the comparison « as it goes into the .glyphs » (G3R-4) hid a change of what
the package compiles. A project imported before G2 has fsType, Use Typo
Metrics and the typo metrics in its template only; its .glyphs re-imported
stores them as fields of Fontra. The .glyphs does not change, but the OTF
(fontmake), fontc's fallback and Try compile the package itself. Now Font
history says it in a neutral line, in no domain: « fsType, Use Typo
Metrics…: stored as fields now, same in the .glyphs »."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from test_g3corr3_r4_as_written import _before_g2, _data, _templates  # noqa: E402
from test_glyphs_export import export_to, imported  # noqa: E402

from fontra_hive import fontdiff  # noqa: E402

SAME = ": stored as fields now, same in the .glyphs"


def pair(tmp_path):
    main = _before_g2(imported(tmp_path / "main"))
    out = tmp_path / "out.glyphs"
    export_to(main, out)
    branch = imported(tmp_path / "branch", source=out)
    return main, branch


def test_the_fields_stored_now_are_said_in_no_domain(tmp_path):
    main, branch = pair(tmp_path)
    changes = fontdiff.font_data_changes(_data(main), _data(branch), _templates(main, branch))
    assert [c.area for c in changes] == ["storedAsFields"]
    line = changes[0]
    assert line.summary.startswith("fsType, Use Typo Metrics") and line.summary.endswith(SAME), line.summary
    labels = [f.label for f in line.fields]
    assert "fsType" in labels and "Use Typo Metrics" in labels
    assert any(label.endswith(": typo ascender") for label in labels)
    assert all(f.before is None and f.after is not None for f in line.fields)
    assert line.domain == fontdiff.NO_DOMAIN and line.to_json()["domain"] == ""
    assert fontdiff.domains_of(changes) == []
    assert fontdiff.title_words(changes) == "fields stored"


def test_a_merge_counts_no_domain_and_lists_nothing_closed(tmp_path):
    main, branch = pair(tmp_path)
    templates = _templates(main, branch)
    changes, domains = fontdiff.domains_written(
        {fontdiff.FONT_DATA: _data(main)},
        {fontdiff.FONT_DATA: _data(branch)},
        templates={"before": templates[0], "after": templates[1]},
    )
    assert domains == [] and changes == []


def test_the_other_way_is_said_too(tmp_path):
    main, branch = pair(tmp_path)
    changes = fontdiff.font_data_changes(_data(branch), _data(main), _templates(branch, main))
    assert [c.area for c in changes] == ["storedAsFields"]
    assert changes[0].summary.endswith(": left to the .glyphs now, same in the .glyphs")


def test_without_the_templates_it_is_said_without_the_glyphs(tmp_path):
    main, branch = pair(tmp_path)
    changes = fontdiff.font_data_changes(_data(main), _data(branch), (fontdiff.UNKNOWN, fontdiff.UNKNOWN))
    assert [c.area for c in changes] == ["storedAsFields"]
    assert changes[0].summary.endswith(": stored as fields now")


def test_a_real_change_stays_in_its_area_and_its_domain(tmp_path):
    main = _before_g2(imported(tmp_path / "main"))
    out = tmp_path / "out.glyphs"
    export_to(main, out)
    raw = s4.raw_of(out)
    for parameter in raw["customParameters"]:
        if parameter["name"] == "fsType":
            parameter["value"] = [3]
    branch = imported(tmp_path / "branch", source=s4.write_glyphs(raw, tmp_path / "changed.glyphs"))
    changes = fontdiff.font_data_changes(_data(main), _data(branch), _templates(main, branch))
    neutral = [c for c in changes if c.area == "storedAsFields"]
    assert neutral and "fsType" not in [f.label for f in neutral[0].fields]
    assert "fontsettings" in fontdiff.domains_of(changes)


def test_nothing_for_a_project_imported_after_g2(tmp_path):
    main = imported(tmp_path / "main")
    out = tmp_path / "out.glyphs"
    export_to(main, out)
    branch = imported(tmp_path / "branch", source=out)
    assert fontdiff.font_data_changes(_data(main), _data(branch), _templates(main, branch)) == []


def test_stored_as_fields_pure():
    a = {"fontInfo": {"customData": {}}, "sources": {"s": {"name": "Light", "customData": {}}}}
    b = {
        "fontInfo": {"customData": {"openTypeOS2Type": []}},
        "sources": {"s": {"name": "Light", "customData": {"openTypeOS2TypoAscender": 800}}},
    }
    said = fontdiff.stored_as_fields(a, b, b, b, ("t", "t"))
    assert [c.summary for c in said] == ["fsType, typo ascender" + SAME]
    assert [f.label for f in said[0].fields] == ["fsType", "Light: typo ascender"]
    # Not the same once completed: a change of the .glyphs, said by its area.
    other = json.loads(json.dumps(b))
    other["fontInfo"]["customData"]["openTypeOS2Type"] = [3]
    said = fontdiff.stored_as_fields(a, b, other, b, ("t", "t"))
    assert [f.label for f in said[0].fields] == ["Light: typo ascender"]
    assert fontdiff.stored_as_fields(b, b, b, b) == []
