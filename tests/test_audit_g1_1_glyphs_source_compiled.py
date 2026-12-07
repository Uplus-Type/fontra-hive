"""G1-1 (security audit of G1, 7 Dec 2026): fontc read a file of the server
through the Glyphs source of a project. The audit's proofs, turned round.

The Download checked the feature code of the ``.fontra`` package, then gave
fontc the ``.glyphs`` written into the template: the export kept the
template's features when Fontra saw the package's as unchanged, and the two
differed when the template had ``userData["xyz.fontra.invalid-features"]``
(fontra-glyphs reads that text instead). Now:

- the template's feature code is checked, read as data, before the export
  opens it, and the file written is checked again before fontc reads it
  (``fontra_hive.glyphsfeatures``): ``FeaturesRefused``, the build refused;
- the import refuses such a file (G1-2), and keeps the template without
  ``xyz.fontra.invalid-features``;
- a ``.fontra`` uploaded with a forged template keeps none (G1-5).
"""

import logging
import pathlib
import shutil

import pytest

from conftest import run
from fontra_hive import export, glyphsexport, glyphsfeatures, importer

from test_glyphs_export import HIVETEST, imported, needs_glyphs
from test_glyphs_import import write_variant

SECRET_FEA = "feature ss09 {\n    sub H by I;\n} ss09;\n"


def package_features(package: pathlib.Path) -> str:
    path = package / "features.txt"
    return path.read_text("utf-8") if path.is_file() else ""


def trap(path, include, userdata_features):
    def change(font):
        font["featurePrefixes"] = list(font["featurePrefixes"]) + [
            {"code": f"include({include});\n", "name": "Audit"}
        ]
        if userdata_features is not None:
            font["userData"] = {
                **font["userData"],
                glyphsfeatures.INVALID_FEATURES_KEY: userdata_features,
            }

    return write_variant(path, change)


def secret(tmp_path) -> pathlib.Path:
    path = tmp_path / "server" / "secret.fea"
    path.parent.mkdir(parents=True)
    path.write_text(SECRET_FEA, encoding="utf-8")
    return path


def as_include(path: pathlib.Path, how: str) -> str:
    return str(path) if how == "absolute" else "../" * 40 + str(path).lstrip("/")


@pytest.mark.parametrize("how", ["absolute", "relative"])
def test_such_a_glyphs_file_is_refused_at_import(tmp_path, how):
    needs_glyphs()
    clean = package_features(imported(tmp_path / "clean"))
    upload = trap(tmp_path / "trap.glyphs", as_include(secret(tmp_path), how), clean)
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(importer.ImportError_, match=export.FEATURES_REFUSED):
        importer.convertToFontra(upload, "HiveTest.glyphs", work)


@pytest.mark.parametrize("how", ["absolute", "relative"])
def test_a_template_that_includes_a_file_of_the_server_is_not_compiled(
    tmp_path, monkeypatch, caplog, how
):
    """The template got into the project some other way (an older version,
    a merge): the Download refuses, fontc never runs."""
    needs_glyphs()
    package = imported(tmp_path / "imp")
    clean = package_features(package)
    forged = trap(tmp_path / "forged.glyphs", as_include(secret(tmp_path), how), clean)
    shutil.copyfile(forged, glyphsexport.template_in(package))
    export.check_feature_includes(package_features(package))  # the package is clean

    ran = []

    async def no_fontc(source, destination, timeout=None):
        ran.append(source)
        raise AssertionError("fontc ran")

    monkeypatch.setattr(export, "can_run_fontc", lambda: pathlib.Path("/usr/bin/true"))
    monkeypatch.setattr(export, "_compile_fontc", no_fontc)
    with caplog.at_level(logging.INFO, logger="fontra_hive"):
        with pytest.raises(export.FeaturesRefused):
            run(export.build(package, tmp_path / "work", "HiveTest", "ttf"))
    assert ran == []
    assert "via=glyphs" not in caplog.text
    # The download as .glyphs is refused too: the export reads the template.
    with pytest.raises(export.FeaturesRefused):
        run(export.build(package, tmp_path / "work2", "HiveTest", "glyphs"))


def test_what_fontc_reads_is_checked_after_the_export(tmp_path, monkeypatch):
    """The file written, not the package: what the export put into it is
    read again before fontc."""
    needs_glyphs()
    package = imported(tmp_path / "imp")

    async def export_with_an_include(source, template, out, **kwargs):
        trap(pathlib.Path(out), "/etc/hostname", None)
        return glyphsexport.ExportReport()

    monkeypatch.setattr(glyphsexport, "export", export_with_an_include)
    with pytest.raises(export.FeaturesRefused):
        run(export._glyphs_input(package, tmp_path / "out", "HiveTest"))


def test_the_template_is_kept_without_the_text_fontra_reads_instead(tmp_path):
    needs_glyphs()
    clean = package_features(imported(tmp_path / "clean"))
    upload = write_variant(
        tmp_path / "keyed.glyphs",
        lambda font: font.__setitem__(
            "userData", {**font["userData"], glyphsfeatures.INVALID_FEATURES_KEY: clean}
        ),
    )
    package = imported(tmp_path / "imp", source=upload)
    template = glyphsexport.template_in(package)
    text = template.read_text("utf-8")
    assert glyphsfeatures.INVALID_FEATURES_KEY not in text
    assert "com.example.test" in text  # the rest of userData stays
    assert package_features(package) == clean


def test_a_template_without_the_key_is_kept_as_it_came(tmp_path):
    package = tmp_path / "font.fontra"
    package.mkdir()
    assert glyphsexport.keep_template(HIVETEST, package)
    assert glyphsexport.template_in(package).read_bytes() == HIVETEST.read_bytes()


def test_hivetest_still_compiles_through_its_glyphs_source(tmp_path, caplog):
    needs_glyphs()
    if export.can_run_fontc() is None:
        pytest.skip("fontc is not installed")
    package = imported(tmp_path / "imp")
    with caplog.at_level(logging.INFO, logger="fontra_hive"):
        result = run(export.build(package, tmp_path / "work", "HiveTest", "ttf"))
    assert result.is_file()
    assert "via=glyphs" in caplog.text
