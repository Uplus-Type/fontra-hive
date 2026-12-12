"""g3-corr3, G3R-4 (claude/audit-securite-2026-12-11-g3-reverification.md,
§ 2.5): two versions of ``font-data.json`` are compared as they go into the
.glyphs. A key Hive keeps of a .glyphs (``com.fontrahive.glyphs.*``), and,
for a project imported before G2, a setting glyphsLib translates into a
field of Fontra (fsType, Use Typo Metrics, the typo metrics), absent on one
side: the value today's import reads from that side's template. GlyphsApp's
``instanceInterpolations`` are left out at the import (but with
``manualInterpolation``) and put back from the template at the export for an
instance that did not change. In Font history (fontdiff), in a merge's
domains (domains_written), in a selective merge's catalog (partialmerge)."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from test_glyphs_export import HIVETEST, export_to, imported  # noqa: E402

from fontra_hive import fontdiff, glyphssettings, partialmerge  # noqa: E402
from fontra_hive.merge import UnitMerge  # noqa: E402

FAMILY_FIELDS = ("openTypeOS2Type", "openTypeOS2Selection")
SOURCE_FIELDS = ("openTypeOS2TypoAscender", "openTypeOS2TypoDescender")


def _data(package) -> bytes:
    return (pathlib.Path(package) / "font-data.json").read_bytes()


def _before_g2(package, fields=True):
    """The package as an import before G2 left it: no key
    com.fontrahive.glyphs.*, and (``fields``) no field glyphsLib's
    parameters became since (fsType, Use Typo Metrics, the typo metrics):
    the export took them from the template."""
    path = pathlib.Path(package) / "font-data.json"
    data = json.loads(path.read_text("utf-8"))
    for key in [k for k in data.get("customData") or {} if k.startswith("com.fontrahive.glyphs.")]:
        del data["customData"][key]
    info = (data.get("fontInfo") or {}).get("customData") or {}
    for source in (data.get("sources") or {}).values():
        custom = source.get("customData") or {}
        for key in [k for k in custom if k.startswith("com.fontrahive.glyphs.")]:
            del custom[key]
        if fields:
            for key in SOURCE_FIELDS:
                custom.pop(key, None)
    if fields:
        for key in FAMILY_FIELDS:
            info.pop(key, None)
    path.write_text(json.dumps(data, indent=0), encoding="utf-8")
    return package


def _templates(*packages):
    return tuple(fontdiff.package_template(p) for p in packages)


def test_hivetest_has_what_the_test_needs(tmp_path):
    package = imported(tmp_path / "p")
    data = json.loads(_data(package))
    info = data["fontInfo"]["customData"]
    assert all(k in info for k in FAMILY_FIELDS), info
    for source in data["sources"].values():
        assert all(k in source.get("customData", {}) for k in SOURCE_FIELDS)


@pytest.mark.parametrize("known", [True, False], ids=["templates", "unknown"])
def test_a_reimport_of_a_project_imported_before_g2_is_no_change(tmp_path, known):
    """fsType, Use Typo Metrics and the typo metrics: fields after the
    re-import, parameters of the template before."""
    main = _before_g2(imported(tmp_path / "main"))
    out = tmp_path / "out.glyphs"
    export_to(main, out)
    assert out.read_bytes() == HIVETEST.read_bytes()  # the export completes from the template
    branch = imported(tmp_path / "branch", source=out)
    assert json.loads(_data(branch))["fontInfo"]["customData"].get("openTypeOS2Type") is not None
    templates = _templates(main, branch) if known else (fontdiff.UNKNOWN, fontdiff.UNKNOWN)
    changes = fontdiff.font_data_changes(_data(main), _data(branch), templates)
    # Nothing that goes into the .glyphs; the fields of Fontra stored now
    # are said in a neutral line, in no domain (G3R2-4, g3-corr5).
    assert [c.area for c in changes] == ["storedAsFields"], [c.summary for c in changes]
    assert fontdiff.domains_of(changes) == []
    # And so in a merge's domains.
    before, after = {fontdiff.FONT_DATA: _data(main)}, {fontdiff.FONT_DATA: _data(branch)}
    if known:
        _, domains = fontdiff.domains_written(
            before, after, templates={"before": templates[0], "after": templates[1]}
        )
        assert domains == []


def test_without_the_templates_a_domain_counts_absent_as_absent(tmp_path):
    main = _before_g2(imported(tmp_path / "main"))
    out = tmp_path / "out.glyphs"
    export_to(main, out)
    branch = imported(tmp_path / "branch", source=out)
    _, domains = fontdiff.domains_written({fontdiff.FONT_DATA: _data(main)}, {fontdiff.FONT_DATA: _data(branch)})
    assert domains == ["fontsettings"]


def test_a_real_change_in_the_file_is_still_seen(tmp_path):
    """The .glyphs comes back with fsType (3) and another typo ascender:
    with the templates, the change is told, in its words."""
    main = _before_g2(imported(tmp_path / "main"))
    out = tmp_path / "out.glyphs"
    export_to(main, out)
    raw = s4.raw_of(out)
    for parameter in raw["customParameters"]:
        if parameter["name"] == "fsType":
            parameter["value"] = [3]
    for parameter in raw["fontMaster"][0]["customParameters"]:
        if parameter["name"] == "typoAscender":
            parameter["value"] = 820
    changed = s4.write_glyphs(raw, tmp_path / "changed.glyphs")
    branch = imported(tmp_path / "branch", source=changed)
    changes = fontdiff.font_data_changes(_data(main), _data(branch), _templates(main, branch))
    said = " ".join(c.summary for c in changes)
    assert "openTypeOS2Type" in said and "custom data changed" in said, said


def test_a_key_absent_on_both_sides_is_left_alone(tmp_path):
    main = imported(tmp_path / "main")
    data = json.loads(_data(main))
    a = fontdiff.as_written(data, data, None)
    assert a["customData"] == {
        **data["customData"],
        fontdiff.INSTANCES_KEY: glyphssettings.without_interpolations(data["customData"][fontdiff.INSTANCES_KEY]),
    }


# --- instanceInterpolations ---------------------------------------------------------------


def test_the_import_leaves_instance_interpolations_out_but_manual(tmp_path):
    def manual(raw):
        raw["instances"][1]["manualInterpolation"] = 1

    source = s4.rich_hivetest(tmp_path / "manual.glyphs", manual)
    package = imported(tmp_path / "p", source=source)
    instances = s4.custom_of(package)[fontdiff.INSTANCES_KEY]
    assert "instanceInterpolations" not in instances[0]
    assert instances[1].get("instanceInterpolations") and instances[1].get("manualInterpolation")
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    assert out.read_bytes() == source.read_bytes()


def test_an_instance_changed_is_written_without_and_the_others_with(tmp_path):
    package = imported(tmp_path / "p")

    def move(custom):
        custom[fontdiff.INSTANCES_KEY][1]["axesValues"] = [650]

    s4.edit_font_custom(package, move)
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    instances = s4.raw_of(out)["instances"]
    assert "instanceInterpolations" not in instances[1]  # GlyphsApp computes them
    original = s4.raw_of(HIVETEST)["instances"]
    assert instances[0]["instanceInterpolations"] == original[0]["instanceInterpolations"]
    assert instances[2]["instanceInterpolations"] == original[2]["instanceInterpolations"]


def test_with_file_interpolations_pure():
    current = [{"name": "A", "axesValues": [1], "instanceInterpolations": {"m": 1}}]
    assert glyphssettings.with_file_interpolations([{"name": "A", "axesValues": [1]}], current) == current
    assert glyphssettings.with_file_interpolations([{"name": "A", "axesValues": [2]}], current) == [
        {"name": "A", "axesValues": [2]}
    ]
    # Renamed, at the same place: GlyphsApp's interpolations are the same.
    assert glyphssettings.with_file_interpolations([{"name": "B", "axesValues": [1]}], current) == [
        {"axesValues": [1], "instanceInterpolations": {"m": 1}, "name": "B"}
    ]
    # Two at one place: by name first.
    two = current + [{"name": "C", "axesValues": [1], "instanceInterpolations": {"m": 2}}]
    assert glyphssettings.with_file_interpolations([{"name": "C", "axesValues": [1]}], two)[0]["instanceInterpolations"] == {"m": 2}
    # Manual: its own, as it is.
    manual = {"name": "A", "axesValues": [1], "manualInterpolation": 1}
    assert glyphssettings.with_file_interpolations([manual], current) == [manual]


def test_a_renamed_instance_keeps_the_files_interpolations(tmp_path):
    """g3-corr3, after the Mac run (13 h 08): the panel's test renames
    Regular to Medium; its axesValues do not change, so GlyphsApp's
    interpolations stay (test_glyphs_panel_export)."""
    package = imported(tmp_path / "p")

    def rename(custom):
        custom[fontdiff.INSTANCES_KEY][1]["name"] = "Medium"

    s4.edit_font_custom(package, rename)
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    written = s4.raw_of(out)["instances"][1]
    assert written == {**s4.raw_of(HIVETEST)["instances"][1], "name": "Medium"}


# --- the catalog of a selective merge -----------------------------------------------------


def _tree(package, read):
    root = pathlib.Path(package)
    tree = {}
    for path in [root / "font-data.json", *sorted((root / "hive" / "glyphs").rglob("*"))]:
        if path.is_file():
            data = path.read_bytes()
            blob = fontdiff.blob_id(data)
            read[blob] = data
            tree[path.relative_to(root).as_posix()] = blob
    return tree


def test_the_catalog_does_not_offer_what_goes_into_the_glyphs_the_same(tmp_path):
    main = _before_g2(imported(tmp_path / "main"))
    out = tmp_path / "out.glyphs"
    export_to(main, out)
    branch = imported(tmp_path / "branch", source=out)
    blobs: dict = {}
    base, theirs = _tree(main, blobs), _tree(branch, blobs)
    um = UnitMerge(base, base, theirs, blobs.__getitem__)
    fontUnits = [u for u, path, _ in um.changed() if path == fontdiff.FONT_DATA]
    assert fontUnits  # the keys and fields the re-import wrote
    left = [u for u, path, _ in partialmerge.same_as_written(um, um.changed()) if path == fontdiff.FONT_DATA]
    assert left == []
