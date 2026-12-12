"""g3-corr5, G3R2-3 (claude/audit-securite-2026-12-11-g3-reverification-2.md):
one function for the feature of a font's brackets
(``bracketsync.bracket_feature_tags``), read by the server, its warning and
the export: the *Feature for Feature Variations* Hive keeps
(``com.fontrahive.glyphs.customParameters``), else the one of the ``.glyphs``
the font was imported from (its template), else rvrn. A project imported
before G2 has no kept parameters: the server read rvrn while the export kept
the file's rclt. The GlyphsApp panel neither takes that parameter out nor
changes it: it is Font info's Rule processing."""

from __future__ import annotations

import copy
import json
import pathlib
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import g3s4_bench as s4  # noqa: E402
from g3corr_bench import Bench, run  # noqa: E402
from test_g3corr3_r4_as_written import _before_g2  # noqa: E402
from test_glyphs_export import HIVETEST, export_to, imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402
from fontra_hive import fontdiff, glyphsexport  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

A1 = "A.BRACKET.varAlt01"
FFV = bs.FEATURE_FOR_VARIATIONS
NODE = shutil.which("node")
PANEL = pathlib.Path(bs.__file__).parent / "client" / "plugin" / "glyphsapp.js"


def ffv_glyphs(tmp_path, value="rclt"):
    raw = s4.raw_of(HIVETEST)
    raw.setdefault("customParameters", []).append({"name": FFV, "value": value})
    return s4.write_glyphs(raw, tmp_path / "ffv.glyphs")


def before_g2_with_ffv(tmp_path):
    package = imported(tmp_path / "p", source=ffv_glyphs(tmp_path))
    _before_g2(package, fields=False)
    custom = json.loads((pathlib.Path(package) / "font-data.json").read_text("utf-8"))["customData"]
    assert bs.CUSTOM_PARAMETERS not in custom  # as a project imported before G2
    return package


def fs(tags):
    return {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", tags]}


def test_a_project_imported_before_g2_keeps_its_files_choice_server_and_export(tmp_path):
    package = before_g2_with_ffv(tmp_path)
    state = {}

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("A", {"Weight": (300, 400)})
            await b.edit(change, rollback)  # Mei: no refusal
            state["rules"] = copy.deepcopy(await b.rules())
            state["told"] = list(b.designer.told)

    run(go())
    assert state["rules"]["featureTags"] == ["rclt"]
    assert ("A", A1) in bs.named_bracket_pairs(state["rules"]["rules"])
    assert state["told"] == []
    out = tmp_path / "out.glyphs"
    export_to(package, out)
    ffv = [p for p in s4.raw_of(out).get("customParameters") or [] if p.get("name") == FFV]
    assert [p.get("value") for p in ffv] == ["rclt"]


def test_the_warning_says_what_the_glyphs_keeps(tmp_path):
    """The same project (it has dollar's bracket): Zoé sets rvrn. Before, the
    server thought rvrn was the brackets' feature and asked nothing; the
    .glyphs keeps rclt: the warning asks, and says so."""
    package = before_g2_with_ffv(tmp_path)
    state = {}

    async def go():
        async with Bench(package) as b:
            before = copy.deepcopy(await b.rules())
            with pytest.raises(ReadOnlyError) as refused:
                await b.edit(fs(["rvrn"]), fs(["rclt"]), who=b.manager)
            state["question"] = str(refused.value)
            state["same"] = (await b.rules()) == before

    run(go())
    assert state["question"].startswith(f"{bs.CONFIRM_PREFIX} [rvrn]")
    assert "the .glyphs keeps rclt" in state["question"]
    assert state["same"]


def test_the_same_file_imported_today_reads_the_same(tmp_path):
    package = imported(tmp_path / "p", source=ffv_glyphs(tmp_path))
    custom = json.loads((pathlib.Path(package) / "font-data.json").read_text("utf-8"))["customData"]
    template = fontdiff.template_parameters(fontdiff.package_template(package))
    assert bs.bracket_feature_tags(custom) == ["rclt"]
    assert bs.bracket_feature_tags(custom, template) == ["rclt"]
    assert bs.bracket_feature_tags({}, template) == ["rclt"]  # before G2: the file's


def test_the_backend_template_is_read_from_a_fontra_package(tmp_path):
    package = before_g2_with_ffv(tmp_path)
    template = fontdiff.template_parameters(fontdiff.backend_template(SimpleNamespace(path=pathlib.Path(package))))
    assert bs.ffv_value(template()) == "rclt"
    assert fontdiff.template_parameters(lambda: None)() is None
    born = SimpleNamespace(path=tmp_path / "nothing")
    assert bs.bracket_feature_tags({}, fontdiff.template_parameters(fontdiff.backend_template(born))) == ["rvrn"]


def test_bracket_feature_tags_pure():
    kept = lambda value, **k: {bs.CUSTOM_PARAMETERS: [{"name": FFV, "value": value, **k}]}  # noqa: E731
    template = [{"name": FFV, "value": "calt"}]
    assert bs.bracket_feature_tags({}) == ["rvrn"]
    assert bs.bracket_feature_tags(kept("rclt")) == ["rclt"]
    assert bs.bracket_feature_tags(kept("rclt"), template) == ["rclt"]  # Hive's first
    assert bs.bracket_feature_tags({}, template) == ["calt"]  # else the file's
    assert bs.bracket_feature_tags({}, lambda: template) == ["calt"]
    assert bs.bracket_feature_tags(kept("rclt", disabled=1), template) == ["calt"]  # off: not said
    assert bs.bracket_feature_tags({bs.CUSTOM_PARAMETERS: []}, None) == ["rvrn"]
    assert bs.bracket_feature_tags({}, [{"name": FFV, "value": " ", "disabled": 0}]) == ["rvrn"]
    assert bs.first_feature_tags is bs.bracket_feature_tags


def test_the_export_writes_the_feature_the_server_reads():
    rules = SimpleNamespace(rules=[{"x": 1}], featureTags=["rclt"])
    original = {"customParameters": [{"name": "a", "value": 1}, {"name": FFV, "value": "rclt"}]}
    # Hive keeps none (before G2): the original's, at its place, as it has it.
    raw = {"customParameters": [{"name": "a", "value": 1}]}
    assert glyphsexport.write_feature_tags(raw, rules, original, None) == []
    assert raw["customParameters"] == original["customParameters"]
    # Hive keeps the same: the original's.
    raw = {"customParameters": [{"name": "a", "value": 1}, {"name": FFV, "value": "rclt", "disabled": 0}]}
    glyphsexport.write_feature_tags(raw, rules, original, [{"name": FFV, "value": "rclt"}])
    assert raw["customParameters"] == original["customParameters"]
    # Hive keeps another (no template, or another value): Hive's, and said.
    raw = {}
    said = glyphsexport.write_feature_tags(raw, rules, None, [{"name": FFV, "value": "calt"}])
    assert raw["customParameters"] == [{"name": FFV, "value": "calt"}]
    assert said and "written as Hive keeps it (calt)" in said[0]
    # Neither: rvrn, no parameter.
    raw = {"customParameters": [{"name": FFV, "value": "rclt"}]}
    said = glyphsexport.write_feature_tags(raw, rules, {"customParameters": []}, [])
    assert "customParameters" not in raw and "written with rvrn" in said[0]


SCRIPT = """
globalThis.HTMLElement = class {};
globalThis.customElements = { define() {}, get() {} };
const m = await import(process.argv[2]);
const F = "Feature for Feature Variations";
const t = (f) => { try { return f(); } catch (e) { return "Error: " + e.message; } };
process.stdout.write(JSON.stringify([
  t(() => m.parametersWith([{ name: F, value: "rclt" }], 0, null)),
  t(() => m.parametersWith([{ name: F, value: "rclt" }], 0, { name: F, value: "calt" })),
  t(() => m.parametersWith([{ name: F, value: "rclt" }], 0, { name: "Other", value: 1 })),
  t(() => m.parametersWith([{ name: F, value: "rclt" }, { name: "x", value: 1 }], 1, null)),
  t(() => m.parametersWith([], -1, { name: F, value: "rclt" })),
]));
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_panel_neither_takes_out_nor_changes_it(tmp_path):
    script = tmp_path / "run.mjs"
    script.write_text(SCRIPT, encoding="utf-8")
    done = subprocess.run([NODE, str(script), PANEL.resolve().as_uri()], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    removed, changed, renamed, other, added = json.loads(done.stdout)
    for answer in (removed, changed, renamed, added):
        assert isinstance(answer, str) and answer.startswith("Error:") and "Rule processing" in answer, answer
    assert other == [{"name": FFV, "value": "rclt"}]


def test_the_backend_template_is_read_from_the_branch_of_a_git_backend(tmp_path):
    """The server's backend (GitFontraBackend): the template of its branch's
    head, read from the repository."""
    from fontra_hive.backend_git import GitFontraBackend
    from fontra_hive.gitstore import GitRepoStore

    package = before_g2_with_ffv(tmp_path)
    store = GitRepoStore.create(tmp_path / "repo")
    store.import_directory(package)
    state = {}

    async def go():
        backend = GitFontraBackend(store)
        try:
            template = fontdiff.template_parameters(fontdiff.backend_template(backend))
            custom = dict(await backend.getCustomData())
            state["tags"] = bs.bracket_feature_tags(custom, template)
            state["without"] = bs.bracket_feature_tags(custom)
        finally:
            await backend.aclose()

    run(go())
    assert state == {"tags": ["rclt"], "without": ["rvrn"]}
