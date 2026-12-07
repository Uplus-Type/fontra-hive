"""G1-5 (security audit of G1, 7 Dec 2026): the Glyphs source of an uploaded
``.fontra`` package was kept without the rules of an import from Glyphs
(no size bound, no check of its feature code: the second way of G1-1). The
audit's proof, turned round.

Now what an uploaded ``.fontra`` has under ``hive/`` goes through
``importer.uploaded_template``: one template, at most
``MAX_TEMPLATE_BYTES``, its feature code checked as for an imported
``.glyphs``, without ``xyz.fontra.invalid-features``; nothing else of
``hive/``. A template left out is said to the person."""

import pathlib
import shutil
import zipfile

import pytest

from fontra_hive import glyphsexport, importer
from fontra_hive.gitstore import GitRepoStore

from test_glyphs_export import HIVETEST, ME, make_package
from test_glyphs_import import write_variant


@pytest.fixture(autouse=True)
def fontra_is_readable(monkeypatch):
    monkeypatch.setattr(importer, "readableExtensions", lambda: {"fontra", "glyphs", "ufo"})


def upload_of(tmp_path, fixture_fontra, files) -> pathlib.Path:
    """A zipped .fontra: the fixture, plus ``files`` ({path in the package:
    a file or a folder to copy there})."""
    package = tmp_path / "Font.fontra"
    shutil.copytree(fixture_fontra, package)
    for relative, source in files.items():
        target = package / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copyfile(source, target)
    archive = tmp_path / "upload.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in sorted(package.rglob("*")):
            zf.write(path, path.relative_to(tmp_path).as_posix())
    return archive


def imported(tmp_path, upload):
    work = tmp_path / "work"
    work.mkdir()
    warnings = []
    font = importer.convertToFontra(upload, "Font.fontra.zip", work, warnings)
    store = GitRepoStore.create(tmp_path / "p.git")
    try:
        head = store.import_directory(font, message="Import", author=ME)
        return store.glyphs_template(head), store.list_tree(head), warnings
    finally:
        store.close()


def test_a_template_above_the_bound_is_left_out(tmp_path, fixture_fontra, monkeypatch):
    monkeypatch.setattr(glyphsexport, "MAX_TEMPLATE_BYTES", 1000)
    upload = upload_of(tmp_path, fixture_fontra, {"hive/glyphs/HiveTest.glyphs": HIVETEST})
    template, tree, warnings = imported(tmp_path, upload)
    assert template is None and not any(p.startswith("hive/") for p in tree)
    assert warnings == [importer.TEMPLATE_LEFT_OUT]


@pytest.mark.parametrize("include", ["/etc/hostname", "../../server/secret.fea", "absent.fea"])
def test_a_template_with_an_include_is_left_out(tmp_path, fixture_fontra, include):
    forged = write_variant(
        tmp_path / "HiveTest.glyphs",
        lambda font: font["featurePrefixes"].append({"code": f"include({include});\n", "name": "X"}),
    )
    upload = upload_of(tmp_path, fixture_fontra, {"hive/glyphs/HiveTest.glyphs": forged})
    template, tree, warnings = imported(tmp_path, upload)
    assert template is None and not any(p.startswith("hive/") for p in tree)
    assert warnings == [importer.TEMPLATE_LEFT_OUT]


def test_a_sound_template_is_kept_as_it_came(tmp_path, fixture_fontra):
    upload = upload_of(
        tmp_path,
        fixture_fontra,
        {
            "hive/glyphs/HiveTest.glyphs": HIVETEST,
            "hive/glyphs/Other.glyphs": HIVETEST,  # one template only
            "hive/notes.txt": HIVETEST,  # nothing else of hive/
        },
    )
    template, tree, warnings = imported(tmp_path, upload)
    assert template == "hive/glyphs/HiveTest.glyphs" and warnings == []
    assert sorted(p for p in tree if p.startswith("hive/")) == ["hive/glyphs/HiveTest.glyphs"]


def test_a_glyphspackage_template_too(tmp_path, fixture_fontra):
    source = make_package(tmp_path / "src")
    upload = upload_of(tmp_path, fixture_fontra, {"hive/glyphs/HiveTest.glyphspackage": source})
    template, tree, warnings = imported(tmp_path, upload)
    assert template == "hive/glyphs/HiveTest.glyphspackage" and warnings == []


def test_a_package_without_hive_is_taken_as_is(tmp_path, fixture_fontra):
    upload = upload_of(tmp_path, fixture_fontra, {})
    template, tree, warnings = imported(tmp_path, upload)
    assert template is None and warnings == []
