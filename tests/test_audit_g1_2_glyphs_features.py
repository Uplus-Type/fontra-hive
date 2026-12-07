"""G1-2 (security audit of G1, 7 Dec 2026): the import of a ``.glyphs`` or
``.glyphspackage`` followed the ``include`` of its feature code. The audit's
proofs, turned round.

``check_features`` looked only at the UFOs: a Glyphs file went straight to
fontra-glyphs, which read every included file without bound (a file of the
server copied into ``features.txt``, an import blocked on a pipe, a large
file read whole). Now the file is read first as data
(``fontra_hive.glyphsfeatures``: every prefix, class and feature, disabled
ones included, the text of ``xyz.fontra.invalid-features``, the custom
parameters) and each ``include`` goes through the checks of the UFOs: in
the upload, a regular file, 5 MB together, 5 deep, and there (a name
fontra-glyphs does not find beside the file, it looks for in the server's
working folder). Refused: 422, before Fontra opens anything."""

import os
import pathlib
import shutil
import threading
import zipfile
from types import SimpleNamespace
from unittest import mock

import pytest

from conftest import run
from fontra_hive import glyphsfeatures, importer
from fontra_hive.export import FEATURES_REFUSED

from test_glyphs_export import HIVETEST, imported, make_package, needs_glyphs
from test_glyphs_import import glyph_of, write_variant

SECRET = "@G1SECRET = [H I];\n"


def with_prefix(path, code, **more):
    """HiveTest with one more feature prefix ``code``; ``more``: other
    changes, as ``key=function(font)``."""

    def change(font):
        font["featurePrefixes"] = list(font["featurePrefixes"]) + [
            {"code": code, "name": "Extra"}
        ]
        for function in more.values():
            function(font)

    return write_variant(path, change)


def variant(path, change):
    return write_variant(path, change)


def no_conversion(monkeypatch):
    async def converted(source, destination):
        raise AssertionError("Fontra read the file")

    monkeypatch.setattr(importer, "_convert", converted)


def convert(tmp_path, upload, filename="HiveTest.glyphs"):
    work = tmp_path / "work"
    work.mkdir()
    return importer.convertToFontra(upload, filename, work), work


def refused(tmp_path, upload, monkeypatch, filename="HiveTest.glyphs"):
    no_conversion(monkeypatch)
    with pytest.raises(importer.ImportError_) as error:
        convert(tmp_path, upload, filename)
    assert str(error.value) == FEATURES_REFUSED
    assert not (tmp_path / "work" / "converted.fontra").exists()


def contents(folder: pathlib.Path) -> bytes:
    return b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())


def zipped(folder: pathlib.Path, archive: pathlib.Path) -> pathlib.Path:
    with zipfile.ZipFile(archive, "w") as zf:
        for path in sorted(folder.rglob("*")):
            zf.write(path, path.relative_to(folder.parent).as_posix())
    return archive


# --- the audit's proofs ------------------------------------------------------------


def test_a_file_of_the_server_is_refused_not_inlined(tmp_path, monkeypatch):
    secret = tmp_path / "server" / "valid.fea"
    secret.parent.mkdir()
    secret.write_text(SECRET, encoding="utf-8")
    for i, include in enumerate([str(secret), "../../server/valid.fea"]):
        case = tmp_path / f"case{i}"
        case.mkdir()
        upload = with_prefix(case / "trap.glyphs", f"include({include});\n")
        refused(case, upload, monkeypatch)
        assert b"G1SECRET" not in contents(case / "work")


def test_a_pipe_is_refused_without_being_opened(tmp_path, monkeypatch):
    pipe = tmp_path / "server" / "pipe"
    pipe.parent.mkdir()
    os.mkfifo(pipe)
    upload = with_prefix(tmp_path / "trap.glyphs", f"include({pipe});\n")
    done = []

    def go():
        try:
            refused(tmp_path, upload, monkeypatch)
            done.append(True)
        except BaseException as error:  # noqa: BLE001
            done.append(error)

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    thread.join(20)
    assert done == [True], "blocked on the pipe" if not done else done

    # A pipe beside the file, in the upload: refused too, unread.
    folder = tmp_path / "upload"
    folder.mkdir()
    os.mkfifo(folder / "pipe.fea")
    glyphs = folder / "Font.glyphs"
    with_prefix(glyphs, "include(pipe.fea);\n")
    with pytest.raises(importer.ImportError_, match=FEATURES_REFUSED):
        importer.check_features(folder, glyphs)


def test_a_large_file_is_refused_unread(tmp_path, monkeypatch):
    big = tmp_path / "server" / "big.fea"
    big.parent.mkdir()
    with open(big, "wb") as f:
        f.truncate(256 * 1024 * 1024)
    upload = with_prefix(tmp_path / "trap.glyphs", f"include({big});\n")
    real_open = open

    def unread(file, mode="r", *args, **kwargs):
        assert pathlib.Path(file).name != "big.fea", "read"
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(importer, "open", unread, raising=False)
    monkeypatch.setattr(glyphsfeatures, "open", unread, raising=False)
    refused(tmp_path, upload, monkeypatch)

    # In the upload, beside the file, but above the bound: refused unread.
    folder = tmp_path / "upload"
    folder.mkdir()
    with open(folder / "big.fea", "wb") as f:
        f.truncate(importer.MAX_INCLUDED + 1)
    glyphs = folder / "Font.glyphs"
    with_prefix(glyphs, "include(big.fea);\n")
    with pytest.raises(importer.ImportError_, match=FEATURES_REFUSED):
        importer.check_features(folder, glyphs)


def test_the_route_answers_422_and_creates_nothing(tmp_path, monkeypatch):
    from aiohttp import web

    from test_import_limits import FakeApi, make_manager

    upload = with_prefix(tmp_path / "trap.glyphs", "include(/etc/hostname);\n")
    data = upload.read_bytes()

    class Part:
        name = "file"
        filename = "Trap.glyphs"

        async def read_chunk(self, size):
            nonlocal data
            chunk, data = data[:size], data[size:]
            return chunk

    class Reader:
        part = Part()

        async def next(self):
            part, self.part = self.part, None
            return part

    no_conversion(monkeypatch)
    manager = make_manager(tmp_path, FakeApi())
    access = run(manager._projectAccess(None, "ana/AnaSans"))
    request = SimpleNamespace(multipart=mock.AsyncMock(return_value=Reader()))
    with pytest.raises(web.HTTPUnprocessableEntity) as answer:
        run(manager._import(request, access))
    assert answer.value.text == FEATURES_REFUSED
    assert list((tmp_path / "repos").iterdir()) == []


# --- every place feature code can come from --------------------------------------------


def _feature(font, code, **extra):
    font["features"] = list(font["features"]) + [{"code": code, "tag": "ss10", **extra}]


CASES = {
    "a feature": lambda font: _feature(font, "include(/etc/hostname);\n"),
    "a disabled feature": lambda font: _feature(font, "include(/etc/hostname);\n", disabled=1),
    "a class": lambda font: font["classes"].append({"code": "include(/etc/hostname)", "name": "X"}),
    "a feature's notes": lambda font: _feature(font, "sub H by I;", notes="include(/etc/hostname);"),
    "the text fontra-glyphs reads instead": lambda font: font.__setitem__(
        "userData",
        {**font.get("userData", {}), glyphsfeatures.INVALID_FEATURES_KEY: "include(/etc/hostname);\n"},
    ),
    "a custom parameter": lambda font: font["customParameters"].append(
        {"name": "Replace Feature", "value": "ss01; include(/etc/hostname);"}
    ),
    "an include split between two prefixes": lambda font: font["featurePrefixes"].extend(
        [{"code": "include\n", "name": "A"}, {"code": "(/etc/hostname);\n", "name": "B"}]
    ),
    "an include after a comment": lambda font: _feature(font, "include # x\n(/etc/hostname);\n"),
    "an include in a string, as Fontra lists them": lambda font: _feature(
        font, 'featureNames { name "x\ninclude(/etc/hostname);\n"; };\n'
    ),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_every_place_of_feature_code_is_read(tmp_path, monkeypatch, case):
    refused(tmp_path, variant(tmp_path / "trap.glyphs", CASES[case]), monkeypatch)


def test_a_glyph_name_that_a_token_expands_is_read(tmp_path, monkeypatch):
    def change(font):
        glyph = dict(glyph_of(font, "H"))
        glyph["glyphname"] = "include(/etc/hostname)"
        glyph.pop("unicode", None)
        font["glyphs"].append(glyph)
        font["classes"].append({"code": '$[name like "include*"]', "name": "Tokens"})

    refused(tmp_path, variant(tmp_path / "trap.glyphs", change), monkeypatch)
    # Without a token, glyph names are not feature code.
    def named(font):
        glyph = dict(glyph_of(font, "H"))
        glyph["glyphname"] = "include(/etc/hostname)"
        glyph.pop("unicode", None)
        font["glyphs"].append(glyph)

    texts = glyphsfeatures.feature_texts(variant(tmp_path / "plain.glyphs", named))
    assert "include(/etc/hostname)" not in texts


def test_a_glyphspackage_is_read_too(tmp_path, monkeypatch):
    package = make_package(tmp_path / "src")
    info = package / "fontinfo.plist"
    text = info.read_text("utf-8")
    info.write_text(
        text.replace("featurePrefixes = (\n", 'featurePrefixes = (\n{\ncode = "include(/etc/hostname);";\nname = X;\n},\n', 1),
        "utf-8",
    )
    assert "include(/etc/hostname)" in info.read_text("utf-8")
    upload = zipped(package, tmp_path / "upload.zip")
    refused(tmp_path, upload, monkeypatch, filename="HiveTest.glyphspackage.zip")


def test_an_unreadable_glyphs_file_is_not_given_to_fontra(tmp_path, monkeypatch):
    upload = tmp_path / "broken.glyphs"
    upload.write_text("{\nfamilyName = \"x\";\nfeaturePrefixes = (\n", "utf-8")
    no_conversion(monkeypatch)
    with pytest.raises(importer.ImportError_, match="Could not read"):
        convert(tmp_path, upload, "Broken.glyphs")


# --- what stays as it was ----------------------------------------------------------------


def test_an_include_of_a_file_of_the_upload_passes(tmp_path):
    folder = tmp_path / "Font"
    (folder / "features").mkdir(parents=True)
    (folder / "features" / "classes.fea").write_text("include(more.fea);\n", "utf-8")
    (folder / "features" / "more.fea").write_text(SECRET, "utf-8")
    glyphs = folder / "HiveTest.glyphs"
    with_prefix(glyphs, "include(features/classes.fea);\n")
    importer.check_features(folder, glyphs)  # no refusal


def test_an_include_of_a_missing_file_is_refused(tmp_path):
    folder = tmp_path / "Font"
    folder.mkdir()
    glyphs = folder / "HiveTest.glyphs"
    with_prefix(glyphs, "include(features/kern.fea);\n")
    with pytest.raises(importer.ImportError_, match=FEATURES_REFUSED):
        importer.check_features(folder, glyphs)


def test_hivetest_and_a_word_include_in_a_comment_pass(tmp_path):
    folder = tmp_path / "Font"
    folder.mkdir()
    shutil.copyfile(HIVETEST, folder / "HiveTest.glyphs")
    importer.check_features(folder, folder / "HiveTest.glyphs")
    glyphs = folder / "Commented.glyphs"
    with_prefix(glyphs, "# included in the font\nlanguagesystem DFLT dflt;\n")
    importer.check_features(folder, glyphs)


def test_an_include_of_a_file_of_the_upload_is_imported_as_before(tmp_path):
    needs_glyphs()
    folder = tmp_path / "HiveTest"
    (folder / "features").mkdir(parents=True)
    (folder / "features" / "classes.fea").write_text(SECRET, "utf-8")
    with_prefix(folder / "HiveTest.glyphs", "include(features/classes.fea);\n")
    upload = zipped(folder, tmp_path / "upload.zip")
    font, _ = convert(tmp_path, upload, "HiveTest.zip")
    assert "G1SECRET" in (font / "features.txt").read_text("utf-8")
