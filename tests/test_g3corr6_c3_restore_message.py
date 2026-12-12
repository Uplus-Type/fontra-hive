"""g3-corr6, the note of § 4 of g3-reverif3
(claude/audit-securite-2026-12-12-g3-reverification-3.md) on the message of
a Restore: ``fontrestore.commit_message`` compared ``font-data.json`` « as
it goes into the .glyphs » without templates (``UNKNOWN``): a field absent
on one side was completed from the other side, so a real change of a field
absent on one side was said as a neutral line (« left to the .glyphs
now »), outside Font settings. It now passes the templates of the head and
of the font once restored, as a commit does (``backend_git._templates``):
the line is exact."""

from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from test_g3corr3_r4_as_written import _before_g2  # noqa: E402
from test_glyphs_export import export_to, imported  # noqa: E402

from fontra_hive import fontdiff, fontrestore  # noqa: E402


class Store:
    """Two versions of a package, in memory: what ``commit_message`` and
    the templates read of a git store."""

    def __init__(self, **versions):
        self.blobs = {}
        self.trees = {}
        for sha, package in versions.items():
            root = pathlib.Path(package)
            files = {}
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    data = path.read_bytes()
                    blob = fontdiff.blob_id(data)
                    self.blobs[blob] = data
                    files[path.relative_to(root).as_posix()] = blob
            self.trees[sha] = files

    def list_tree(self, sha):
        return dict(self.trees[sha])

    def read_blob(self, blob):
        return self.blobs[blob]

    def folder_files(self, sha, folder):
        if sha is None:
            return {}
        return {p: b for p, b in self.trees[sha].items() if p.startswith(folder + "/")}

    def snapshot_at(self, sha):
        return None

    def commit_info(self, sha):
        return SimpleNamespace(time=0)


def versions(tmp_path):
    """« old »: a project imported before G2 (fsType in its template only).
    « head »: its .glyphs re-imported with another fsType (a field now)."""
    old = _before_g2(imported(tmp_path / "old"))
    out = tmp_path / "out.glyphs"
    export_to(old, out)
    raw = s4.raw_of(out)
    for parameter in raw["customParameters"]:
        if parameter["name"] == "fsType":
            parameter["value"] = [3]
    head = imported(tmp_path / "head", source=s4.write_glyphs(raw, tmp_path / "changed.glyphs"))
    store = Store(old=old, head=head)
    return store, fontrestore.Tree(store, "head"), fontrestore.Tree(store, "old")


def test_a_restore_says_a_real_change_of_a_field_absent_on_one_side(tmp_path):
    store, head, old = versions(tmp_path)
    changes = fontrestore.whole_font_changes(head, old)
    assert any(p.startswith(fontdiff.GLYPHS_SOURCE_FOLDER + "/") for p in changes)  # the template comes back
    message, summary = fontrestore.commit_message(store, head, old, None, changes)
    neutral = [c for c in summary if c.area == "storedAsFields"]
    assert all("fsType" not in [f.label for f in c.fields] for c in neutral), [c.summary for c in neutral]
    assert "fontsettings" in fontdiff.domains_of(summary), [c.summary for c in summary]
    assert "Hive-Font:" in message and "fontsettings" in message.split("Hive-Font:", 1)[1].splitlines()[0]


def test_without_the_templates_it_was_a_neutral_line(tmp_path, monkeypatch):
    """The message before g3-corr6 (``UNKNOWN``): the same restoration said
    fsType as « left to the .glyphs now », in no domain."""
    store, head, old = versions(tmp_path)
    monkeypatch.setattr(fontrestore, "_templates", lambda *a: (fontdiff.UNKNOWN, fontdiff.UNKNOWN))
    _, summary = fontrestore.commit_message(store, head, old, None, fontrestore.whole_font_changes(head, old))
    neutral = [c for c in summary if c.area == "storedAsFields"]
    assert neutral and "fsType" in [f.label for f in neutral[0].fields]
    assert neutral[0].summary.endswith("left to the .glyphs now")


def test_the_templates_are_the_heads_and_the_restored_fonts(tmp_path):
    """Before: the head's template; after: the restored version's, which
    the whole restoration brings back; a restoration of a part alone that
    leaves hive/glyphs/ keeps the head's on both sides."""
    store, head, old = versions(tmp_path)

    before, after = fontrestore._templates(store, head, fontrestore.whole_font_changes(head, old))
    want = (fontdiff.package_template(tmp_path / "head" / "read" / "HiveTest.fontra")(),
            fontdiff.package_template(tmp_path / "old" / "read" / "HiveTest.fontra")())
    assert (before(), after()) == want
    assert want[0] != want[1]
    before, after = fontrestore._templates(store, head, {fontdiff.FONT_DATA: old.read(fontdiff.FONT_DATA)})
    assert before() == after() == want[0]
