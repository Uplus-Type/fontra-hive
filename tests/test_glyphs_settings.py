"""The settings of a font and the font level of a Glyphs file
(fontra_hive.glyphssettings): read at import, written at export, a part
written only when it changed in Hive.

Made on tests/data/glyphs/HiveTest.glyphs. The pure tests run anywhere; the
others need glyphsLib, Fontra and fontra-glyphs (skipped without them), and
those that compile, fontc. The tables fontc builds differently are printed
(``-s``) for the journal.
"""

import asyncio
import copy
import pathlib
import re
import sys
from dataclasses import replace

import pytest

from fontra_hive import glyphssettings as gs
from fontra_hive import mergeunits, writedomains

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import glyphsdiff  # noqa: E402
from test_glyphs_export import (  # noqa: E402
    HIVETEST,
    LIGHT,
    compile_with_fontc,
    export_to,
    find_fontc,
    imported,
    needs_glyphs,
    tables,
    text_noise,
)

BOLD = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E02"
MEDIUM = "8E2B1C40-0D5A-4C7E-9F10-1A2B3C4D5E03"


def run(coro):
    return asyncio.run(coro)


# --- without Fontra ------------------------------------------------------------------


def test_the_glyphs_version_a_file_born_in_hive_says():
    """D8: the Glyphs 3 version where a file born in Hive opens without a
    version alert, a constant changed by hand."""
    assert gs.APP_VERSION == "3532"
    assert gs.FORMAT_VERSION == 3


def test_the_three_keys_are_font_settings():
    assert gs.KEYS == (
        "com.fontrahive.glyphs.instances",
        "com.fontrahive.glyphs.customParameters",
        "com.fontrahive.glyphs.properties",
    )
    for key in gs.KEYS:
        assert writedomains.customDataDomain(key) == writedomains.FONTSETTINGS
        # Font settings only brings them, with the template.
        assert mergeunits.unit_area(("fontData", "customData", key)) == "fontInfo"


def test_fontras_keys_are_those_of_its_font_info():
    """FAMILY_KEYS and SOURCE_KEYS are Fontra's own lists (font-info-data.js),
    as the Fontra installed has them."""
    fontra = pytest.importorskip("fontra")
    root = pathlib.Path(fontra.__file__).resolve().parents[2]
    path = root / "src-js" / "fontra-core" / "src" / "font-info-data.js"
    if not path.is_file():
        pytest.skip("Fontra's sources are not beside the package")
    text = path.read_text("utf-8")

    def keys(name):
        start = text.index(f"export const {name}")
        block = text[start : text.index("\n];", start)]
        lines = [line for line in block.splitlines() if not line.strip().startswith("//")]
        return tuple(re.findall(r'key:\s*"(\w+)"', "\n".join(lines)))

    assert keys("openTypeSettingsFontFamilyLevel") == gs.FAMILY_KEYS
    assert keys("openTypeSettingsFontSourcesLevel") == gs.SOURCE_KEYS


def test_entries_merge_in_the_files_order():
    current = [
        {"name": "glyphOrder", "value": ["a"]},
        {"name": "fsType", "value": []},
        {"name": "Use Typo Metrics", "value": 1},
    ]
    same = [dict(p) for p in current]
    same[2]["value"] = True  # glyphsLib's True is the file's 1
    merged = gs.merge_entries(current, same, "name")
    assert merged == current and merged[2] is current[2]
    changed = gs.merge_entries(
        current,
        [{"name": "Use Typo Metrics", "value": 1}, {"name": "fsType", "value": [2]}, {"name": "X", "value": 0}],
        "name",
    )
    assert [p["name"] for p in changed] == ["fsType", "Use Typo Metrics", "X"]
    assert changed[0]["value"] == [2]


def test_axis_mappings_for_every_axis():
    weight = {"name": "Weight", "tag": "wght", "minValue": 300, "defaultValue": 300, "maxValue": 900}
    width = {"name": "Width", "tag": "wdth", "minValue": 0, "defaultValue": 0, "maxValue": 100}
    assert gs.axis_mappings([weight, width]) is None
    mapped = dict(weight, mapping=[[300, 300], [600, 580], [900, 900]])
    assert gs.axis_mappings([mapped, width]) == {
        "wght": {"300": 300, "600": 580, "900": 900},
        "wdth": {"0": 0, "100": 100},
    }
    assert gs.axis_location([580, 0], [mapped, width]) == [
        {"Axis": "Weight", "Location": 600},
        {"Axis": "Width", "Location": 0},
    ]


def test_a_localized_property_keeps_its_other_languages():
    like = {"key": "copyrights", "values": [{"language": "dflt", "value": "a"}, {"language": "DEU", "value": "b"}]}
    assert gs.main_value(like) == "a"
    assert gs.property_entry("copyrights", "z", like) == {
        "key": "copyrights",
        "values": [{"language": "dflt", "value": "z"}, {"language": "DEU", "value": "b"}],
    }
    assert gs.property_entry("licenseURL", "u") == {"key": "licenseURL", "value": "u"}
    assert gs.property_entry("designers", "d") == {"key": "designers", "values": [{"language": "dflt", "value": "d"}]}


def test_components_without_alignment_are_frozen():
    from fontra_hive.glyphsexport import freeze_components

    raw = [
        {"glyphname": "Aacute", "layers": [
            {"shapes": [{"ref": "A"}, {"ref": "acute", "alignment": 1}, {"nodes": []}],
             "background": {"shapes": [{"ref": "A"}]}},
        ]},
        {"glyphname": "B", "layers": [{"shapes": [{"ref": "A"}]}]},
    ]
    assert freeze_components(raw, ["Aacute"]) == 2
    layer = raw[0]["layers"][0]
    assert layer["shapes"][0] == {"alignment": -1, "ref": "A"}
    assert layer["shapes"][1]["alignment"] == 1
    assert layer["background"]["shapes"][0]["alignment"] == -1
    assert "alignment" not in raw[1]["layers"][0]["shapes"][0]  # not asked


def test_components_of_an_added_master_take_their_alignment():
    from fontra_hive.glyphsexport import align_like_masters

    raw = [{"glyphname": "Aacute", "layers": [
        {"layerId": "L", "shapes": [{"ref": "A"}, {"alignment": -1, "ref": "acutecomb"}]},
        {"layerId": "M", "shapes": [{"ref": "A"}, {"ref": "acutecomb"}, {"nodes": []}],
         "background": {"shapes": [{"ref": "n"}]}},
    ]}]
    assert align_like_masters(raw, {"M"}) == 3
    medium = raw[0]["layers"][1]
    assert medium["shapes"][0] == {"alignment": -1, "ref": "A"}  # none elsewhere: frozen
    assert medium["shapes"][1] == {"alignment": -1, "ref": "acutecomb"}  # Light's
    assert medium["background"]["shapes"][0]["alignment"] == -1
    assert "alignment" not in raw[0]["layers"][0]["shapes"][0]  # not an added master


# --- glyphsLib's table -----------------------------------------------------------------


def test_glyphslib_says_which_parameters_are_fontras():
    pytest.importorskip("glyphsLib")
    assert gs.to_fontra({"name": "fsType", "value": []}, "font") == {"openTypeOS2Type": []}
    assert gs.to_fontra({"name": "Use Typo Metrics", "value": 1}, "font") == {"openTypeOS2Selection": [7]}
    assert gs.to_fontra({"name": "typoAscender", "value": 800}, "master") == {"openTypeOS2TypoAscender": 800}
    # Not in Fontra's font info: kept as it is.
    assert gs.to_fontra({"name": "Don't use Production Names", "value": 1}, "font") is None
    assert gs.to_fontra({"name": "typoAscender", "value": 800}, "font") is None  # a master's
    assert gs.to_fontra({"name": "fsType", "value": [], "disabled": 1}, "font") is None
    assert gs.to_glyphs({"openTypeOS2Selection": [7, 8]}, "font") == [
        {"name": "Use Typo Metrics", "value": 1},
        {"name": "Has WWS Names", "value": 1},
    ]


def test_what_the_import_reads_of_hivetest():
    needs_glyphs()
    from fontra_glyphs.utils import openstepPlistFromPath

    raw = openstepPlistFromPath(HIVETEST)  # as fontra-glyphs reads it
    found = gs.read_glyphs(raw)
    assert found.info == {}
    assert found.fontCustomData == {"openTypeOS2Type": [], "openTypeOS2Selection": [7]}
    for master in (LIGHT, BOLD):
        assert found.sourceCustomData[master] == {
            "openTypeOS2TypoAscender": 800,
            "openTypeOS2TypoDescender": -250,
        }
    assert [i["name"] for i in found.keys[gs.INSTANCES]] == ["Light", "Regular", "Bold"]
    assert found.keys[gs.CUSTOM_PARAMETERS] == []  # glyphOrder is the export's
    assert found.keys[gs.PROPERTIES] == []  # copyrights, designers, vendorID: Fontra's
    assert found.problems == []


# --- the import, with Fontra ------------------------------------------------------------


def settings_of(package):
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            return (
                await backend.getFontInfo(),
                await backend.getSources(),
                await backend.getCustomData(),
            )
        finally:
            await backend.aclose()

    return run(go())


def test_the_import_puts_the_settings_into_fontras_fields(tmp_path):
    needs_glyphs()
    package = imported(tmp_path)
    info, sources, custom = settings_of(package)
    assert info.customData == {"openTypeOS2Type": [], "openTypeOS2Selection": [7]}
    assert sources[LIGHT].customData == {"openTypeOS2TypoAscender": 800, "openTypeOS2TypoDescender": -250}
    assert [i["name"] for i in custom[gs.INSTANCES]] == ["Light", "Regular", "Bold"]
    assert custom[gs.CUSTOM_PARAMETERS] == [] and custom[gs.PROPERTIES] == []


def without_the_keys(package):
    """The package as Hive's first Glyphs release imported it: none of the
    settings this module adds."""
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            info = await backend.getFontInfo()
            await backend.putFontInfo(replace(info, customData={}))
            sources = await backend.getSources()
            await backend.putSources({k: replace(s, customData={}) for k, s in sources.items()})
            custom = {k: v for k, v in (await backend.getCustomData()).items() if k not in gs.KEYS}
            await backend.putCustomData(custom)
        finally:
            await backend.aclose()

    run(go())


@pytest.mark.parametrize("force", [False, True])
def test_a_package_of_the_first_release_exports_as_before(tmp_path, force):
    """An absent key means "as the template has it": the same file."""
    needs_glyphs()
    package = imported(tmp_path)
    without_the_keys(package)
    out = tmp_path / "out.glyphs"
    report = export_to(package, out, force=force)
    assert report.settingsWritten == []
    assert out.read_bytes() == HIVETEST.read_bytes()


# --- each setting changed in Hive --------------------------------------------------------


def edit(package, change):
    """``change(font)`` on the package's settings: ``font`` has ``info``,
    ``axes``, ``sources``, ``custom`` (the font's customData), written back."""
    from types import SimpleNamespace

    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            font = SimpleNamespace(
                info=await backend.getFontInfo(),
                axes=await backend.getAxes(),
                sources=dict(await backend.getSources()),
                custom=dict(await backend.getCustomData()),
            )
            change(font)
            await backend.putFontInfo(font.info)
            await backend.putAxes(font.axes)
            await backend.putSources(font.sources)
            await backend.putCustomData(font.custom)
        finally:
            await backend.aclose()

    run(go())


def _family(font):
    font.info = replace(font.info, familyName="Hive Test Two")


def _version(font):
    font.info = replace(font.info, versionMinor=1)  # 1.001


def _designer(font):
    font.info = replace(font.info, designer="Someone Else")


def _licence_url(font):
    font.info = replace(font.info, licenseInfoURL="https://example.com/licence")


def _x_height(font):
    light = font.sources[LIGHT]
    metrics = dict(light.lineMetricsHorizontalLayout)
    metrics["xHeight"] = replace(metrics["xHeight"], value=520)
    font.sources[LIGHT] = replace(light, lineMetricsHorizontalLayout=metrics)


def _italic_angle(font):
    font.sources[BOLD] = replace(font.sources[BOLD], italicAngle=8)


def _axis_mapping(font):
    (axis,) = font.axes.axes
    axis.mapping = [[300, 300], [600, 580], [900, 900]]


def _instances(font):
    instances = copy.deepcopy(font.custom[gs.INSTANCES])
    instances[1]["name"] = "Medium"
    instances.append({"axesValues": [750], "name": "SemiBold"})
    font.custom[gs.INSTANCES] = instances


def _fs_type(font):
    font.info = replace(font.info, customData={**font.info.customData, "openTypeOS2Type": [2]})


def _custom_parameter(font):
    font.custom[gs.CUSTOM_PARAMETERS] = [{"name": "Don't use Production Names", "value": 1}]


# (change, the font keys the file changes, the part written, the tables fontc
# may build differently)
SETTINGS = {
    "family name": (_family, ["familyName"], "fontInfo", {"name", "STAT"}),
    "version 1.001": (_version, ["versionMinor"], "fontInfo", {"head", "name"}),
    "designer": (_designer, ["properties"], "fontInfo", {"name"}),
    "licence URL": (_licence_url, ["properties"], "fontInfo", {"name"}),
    "x-height of Light": (_x_height, ["fontMaster"], "masters", {"OS/2", "MVAR"}),
    "italic angle of Bold": (_italic_angle, ["fontMaster", "metrics"], "masters", {"post", "hhea", "MVAR", "OS/2"}),
    "mapping of the axis": (_axis_mapping, ["customParameters", "fontMaster"], "axes", {"avar", "fvar", "STAT", "name"}),
    # Glyphs makes the axis' mapping from the instances' weight classes (no
    # Axis Mappings in HiveTest): an instance added, avar changes.
    "instances": (_instances, ["instances"], "instances", {"fvar", "name", "STAT", "avar"}),
    "fsType": (_fs_type, ["customParameters"], "fontInfo", {"OS/2"}),
    "custom parameter": (_custom_parameter, ["customParameters"], "customParameters", {"post", "OS/2"}),
}


@pytest.mark.parametrize("what", list(SETTINGS))
def test_a_setting_changed_in_hive_is_all_that_changes(tmp_path, what):
    needs_glyphs()
    change, keys, part, _ = SETTINGS[what]
    package = imported(tmp_path)
    edit(package, change)
    out = tmp_path / "changed.glyphs"
    report = export_to(package, out)
    assert report.settingsWritten == [part], report.to_json()
    assert report.written == [] and report.added == [] and report.deleted == []
    differences = glyphsdiff.diff(HIVETEST, out)
    assert sorted(differences["font"]) == sorted(keys), glyphsdiff.summary(differences)
    glyphs = differences["glyphs"]
    assert not (glyphs["added"] or glyphs["removed"] or glyphs["changed"] or glyphs["order changed"])
    assert ("master" if part == "masters" else gs.PART_LABELS[part]) in report.summary()
    data, original = glyphsdiff.load(out), glyphsdiff.load(HIVETEST)
    if what == "x-height of Light":
        light, bold = data["fontMaster"]
        assert bold == original["fontMaster"][1]
        assert [k for k in light if light[k] != original["fontMaster"][0].get(k)] == ["metricValues"]
        assert light["metricValues"][2] == {"over": 10, "pos": 520}
    if what == "fsType":
        assert differences["font"]["customParameters"] == {"added": [], "removed": [], "changed": ["fsType"]}
    if what == "custom parameter":
        assert differences["font"]["customParameters"]["added"] == ["Don't use Production Names"]
    if what == "licence URL":
        assert {"key": "licenseURL", "value": "https://example.com/licence"} in data["properties"]
    if what == "instances":
        assert [i["name"] for i in data["instances"]] == ["Light", "Medium", "Bold", "SemiBold"]
    if what == "mapping of the axis":
        mappings = next(p for p in data["customParameters"] if p["name"] == "Axis Mappings")
        assert mappings["value"] == {"wght": {"300": 300, "600": 580, "900": 900}}
    assert text_noise(HIVETEST, out) < 40


@pytest.mark.parametrize("what", list(SETTINGS))
def test_fontc_builds_only_the_tables_a_setting_touches(tmp_path, what):
    needs_glyphs()
    fontc = find_fontc()
    if fontc is None:
        pytest.skip("fontc is not installed")
    change, _, _, allowed = SETTINGS[what]
    package = imported(tmp_path)
    edit(package, change)
    out = tmp_path / "changed.glyphs"
    export_to(package, out)
    compile_with_fontc(fontc, HIVETEST, tmp_path / "original.ttf")
    compile_with_fontc(fontc, out, tmp_path / "changed.ttf")
    original, changed = tables(tmp_path / "original.ttf"), tables(tmp_path / "changed.ttf")
    different = sorted(t for t in set(original) | set(changed) if original.get(t) != changed.get(t))
    print(f"\n[{what}] tables built differently: {different}")
    for tag in different:
        print(f"  {tag}: {changed_lines(original.get(tag) or [], changed.get(tag) or [])}")
    assert set(different) <= allowed, different


def changed_lines(a, b, limit=6) -> list:
    """The lines of a table's XML that differ, for the journal."""
    import difflib

    return [
        line.strip()
        for line in difflib.unified_diff(a, b, lineterm="", n=0)
        if line[:1] in "+-" and line[:3] not in ("+++", "---")
    ][:limit]


# --- masters added and deleted in Hive ---------------------------------------------------


def add_a_master(package):
    """A master Medium at Weight 600, between Light and Bold: each glyph (not
    the bracket glyphs) a source there, its drawing interpolated; the
    kerning a column, the mean of the two."""
    from fontra.backends import getFileSystemBackend
    from fontra.core.classes import GlyphSource, Layer
    from fontra.core.instancer import FontInstancer

    async def go():
        backend = getFileSystemBackend(package)
        try:
            sources = dict(await backend.getSources())
            sources[MEDIUM] = replace(
                sources[LIGHT], name="Medium", location={"Weight": 600}, guidelines=[]
            )
            await backend.putSources(sources)
            glyphMap = await backend.getGlyphMap()
            instancer = FontInstancer(backend)
            for name in glyphMap:
                if ".BRACKET." in name:
                    continue
                glyph = await backend.getGlyph(name)
                instance = (await instancer.getGlyphInstancer(name)).instantiate({"Weight": 600})
                glyph.sources.append(GlyphSource(name="Medium", layerName=MEDIUM, locationBase=MEDIUM))
                glyph.layers[MEDIUM] = Layer(glyph=instance.glyph)
                await backend.putGlyph(name, glyph, glyphMap[name])
            kerning = await backend.getKerning()
            kern = kerning["kern"]
            kern.sourceIdentifiers.append(MEDIUM)
            for rights in kern.values.values():
                for right, values in rights.items():
                    known = [v for v in values if v is not None]
                    values.append(sum(known) / len(known) if known else None)
            await backend.putKerning(kerning)
        finally:
            await backend.aclose()

    run(go())


def test_a_master_added_in_hive(tmp_path):
    needs_glyphs()
    package = imported(tmp_path)
    add_a_master(package)
    out = tmp_path / "three.glyphs"
    report = export_to(package, out)
    assert report.mastersAdded == ["Medium"] and "masters" in report.settingsWritten
    assert "1 master" in report.summary()
    data = glyphsdiff.load(out)
    # At its place in Hive's order (g3-s4), the file's masters in theirs.
    assert [m["name"] for m in data["fontMaster"]] == ["Light", "Medium", "Bold"]
    medium = data["fontMaster"][1]
    assert medium["id"] == MEDIUM and medium["axesValues"] == [600]
    for glyph in data["glyphs"]:
        assert MEDIUM in [L["layerId"] for L in glyph["layers"]], glyph["glyphname"]
    assert set(data["kerningLTR"]) == {LIGHT, BOLD, MEDIUM}
    # The two other masters as they were.
    original = glyphsdiff.load(HIVETEST)
    assert [data["fontMaster"][0], data["fontMaster"][2]] == original["fontMaster"]
    # No component of the new layers without alignment: Glyphs would offer
    # to realign it (seen at the trial of 7 Dec., acutecomb in Aacute).
    for glyph in data["glyphs"]:
        for layer in glyph["layers"]:
            if layer["layerId"] != MEDIUM:
                continue
            for owner in (layer, layer.get("background") or {}):
                for shape in owner.get("shapes") or []:
                    if "ref" in shape:
                        assert "alignment" in shape, (glyph["glyphname"], shape)
    assert report.componentsAligned > 0


def delete_bold(package):
    from fontra.backends import getFileSystemBackend

    async def go():
        backend = getFileSystemBackend(package)
        try:
            sources = {k: v for k, v in (await backend.getSources()).items() if k != BOLD}
            await backend.putSources(sources)
            glyphMap = await backend.getGlyphMap()
            for name in glyphMap:
                glyph = await backend.getGlyph(name)
                gone = {s.layerName for s in glyph.sources if s.locationBase == BOLD}
                if not gone:
                    continue
                glyph.sources = [s for s in glyph.sources if s.layerName not in gone]
                glyph.layers = {
                    n: L for n, L in glyph.layers.items() if n.split("^", 1)[0] not in gone
                }
                await backend.putGlyph(name, glyph, glyphMap[name])
            kerning = await backend.getKerning()
            kern = kerning["kern"]
            index = kern.sourceIdentifiers.index(BOLD)
            del kern.sourceIdentifiers[index]
            for rights in kern.values.values():
                for values in rights.values():
                    del values[index]
            await backend.putKerning(kerning)
        finally:
            await backend.aclose()

    run(go())


def test_a_master_deleted_in_hive(tmp_path):
    needs_glyphs()
    package = imported(tmp_path)
    delete_bold(package)
    out = tmp_path / "one.glyphs"
    report = export_to(package, out)
    assert report.mastersDeleted == ["Bold"], report.to_json()
    data = glyphsdiff.load(out)
    assert [m["id"] for m in data["fontMaster"]] == [LIGHT]
    assert set(data["kerningLTR"]) == {LIGHT}
    for glyph in data["glyphs"]:
        for layer in glyph["layers"]:
            assert BOLD not in (layer.get("layerId"), layer.get("associatedMasterId")), glyph["glyphname"]
