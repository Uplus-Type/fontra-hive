"""g3-corr4, point 2 (Jérémie's decision of 11 December 2026, 13 h 19): a
rule processing other than the brackets' one (rvrn, or the parameter
Feature for Feature Variations a .glyphs was imported with), written into a
font that has brackets, is refused with a warning that says how many
brackets and what changes (in Hive's fonts they apply after the other
features; the .glyphs keeps rvrn), until the person confirms it.

Where the confirmation lives: Fontra's Font info is not changed; Hive's
page reads the warning (it begins "Rule processing to confirm [tags]: "),
asks in a dialog of its own, and, confirmed, sends the same change again
with the rule processing confirmed (``hiveEditFinalConfirmed``): every
check is made again, only the warning passes, for that rule processing
only. The page side: tests/test_g3corr4_views_js.py."""

from __future__ import annotations

import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, rules_change, run  # noqa: E402
from test_g3corr2_rules import rule  # noqa: E402
from test_g3corr4_p1_bracket_rvrn import born_in_hive  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive import bracketsync as bs  # noqa: E402
from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

DOLLAR = "dollar.BRACKET.varAlt01"


def fs(tags):
    return {"p": ["conditionalSubstitutions"], "f": "=", "a": ["featureTags", list(tags)]}


def test_rclt_in_a_font_with_a_bracket_asks_to_confirm_then_passes(tmp_path):
    package = imported(tmp_path / "p")  # HiveTest: the bracket of dollar, rvrn
    state = {}

    async def go():
        async with Bench(package) as b:
            before = copy.deepcopy(await b.rules())
            with pytest.raises(ReadOnlyError) as asked:
                await b.edit(fs(["rclt"]), fs(["rvrn"]), who=b.manager)
            state["question"] = str(asked.value)
            state["same"] = (await b.rules()) == before
            state["beforeRules"] = before["rules"]
            # Confirmed for another rule processing than the one written: no.
            with pytest.raises(ReadOnlyError, match="Rule processing to confirm"):
                await b.confirmed(fs(["rclt"]), fs(["rvrn"]), ["calt"])
            await b.confirmed(fs(["rclt"]), fs(["rvrn"]), ["rclt"])
            state["after"] = copy.deepcopy(await b.rules())
            # Its undo, back to rvrn: nothing to confirm.
            await b.edit(fs(["rvrn"]), fs(["rclt"]), who=b.manager)
            state["back"] = (await b.rules())["featureTags"]
            state["told"] = list(b.manager.told)

    run(go())
    q = state["question"]
    assert q.startswith("Rule processing to confirm [rclt]: the font has 1 bracket (dollar).")
    assert "they will apply after the other features (rvrn applies them first)" in q
    assert "the .glyphs keeps rvrn, as GlyphsApp does for bracket layers" in q
    assert state["same"]
    assert state["after"]["featureTags"] == ["rclt"]
    assert state["after"]["rules"] == state["beforeRules"]
    assert state["back"] == ["rvrn"]
    assert state["told"] == []  # nothing set by the server


def test_the_warning_counts_the_brackets_and_says_what_changes(tmp_path):
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            for parent in ("A", "H"):
                name, change, rollback = await b.bracket(parent, {"Weight": (300, 400)})
                await b.edit(change, rollback)  # Mei: rvrn already
            for tags in (["calt"], []):
                with pytest.raises(ReadOnlyError) as asked:
                    await b.edit(fs(tags), fs(["rvrn"]), who=b.manager)
                state[str(tags)] = str(asked.value)

    run(go())
    assert state["['calt']"].startswith("Rule processing to confirm [calt]: the font has 3 brackets (A, H, dollar).")
    assert "they will apply in calt, not first as with rvrn" in state["['calt']"]
    assert state["[]"].startswith("Rule processing to confirm [none]: the font has 3 brackets")
    assert "will not apply them (no feature)" in state["[]"]


def test_no_bracket_no_question(tmp_path):
    package = born_in_hive(tmp_path, tags=("rvrn",))

    async def go():
        async with Bench(package) as b:
            await b.edit(fs(["rclt"]), fs(["rvrn"]), who=b.manager)
            assert (await b.rules())["featureTags"] == ["rclt"]

    run(go())


def test_a_designer_is_not_asked_she_is_refused(tmp_path):
    """The rule processing stays Font settings: a designer is refused by
    her rights, confirmed or not."""
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            before = copy.deepcopy(await b.rules())
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.edit(fs(["rclt"]), fs(["rvrn"]))
            with pytest.raises(ReadOnlyError, match="Font settings"):
                await b.confirmed(fs(["rclt"]), fs(["rvrn"]), ["rclt"], who=b.designer)
            assert (await b.rules()) == before

    run(go())


def test_a_change_confirmed_with_a_new_bracket_keeps_its_rule_processing(tmp_path):
    """A manager writes a pair and rclt in one change: she is asked, and,
    confirmed, her rclt stays (point 1 does not set rvrn over a rule
    processing the change itself writes)."""
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            now = copy.deepcopy(await b.rules())
            after = dict(now, featureTags=["rclt"], rules=now["rules"] + [rule("", {"A": "A.new"}, ("Weight", 300, 400))])
            change = {"p": [], "f": "=", "a": ["conditionalSubstitutions", after]}
            back = {"p": [], "f": "=", "a": ["conditionalSubstitutions", now]}
            with pytest.raises(ReadOnlyError, match=r"Rule processing to confirm \[rclt\]: the font has 2 brackets"):
                await b.edit(change, back, who=b.manager)
            await b.confirmed(change, back, ["rclt"])
            state["rules"], state["glyphs"] = await b.rules(), await b.glyphMap()
            state["told"] = list(b.manager.told)

    run(go())
    assert state["rules"]["featureTags"] == ["rclt"]
    assert "A.BRACKET.varAlt01" in state["glyphs"]
    assert state["told"] == []


def test_a_glyphs_file_with_feature_for_feature_variations(tmp_path):
    """Imported with Feature for Feature Variations = rclt: rclt is the
    brackets' one, rvrn is what asks (the .glyphs keeps rclt)."""
    ffv = [{"name": "Feature for Feature Variations", "value": "rclt"}]
    package = born_in_hive(tmp_path, tags=("rclt",), parameters=ffv)
    state = {}

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("A", {"Weight": (500, 900)})
            await b.edit(change, rollback)  # Mei: rclt is the brackets' here
            with pytest.raises(ReadOnlyError) as asked:
                await b.edit(fs(["rvrn"]), fs(["rclt"]), who=b.manager)
            state["question"] = str(asked.value)

    run(go())
    assert state["question"].startswith("Rule processing to confirm [rvrn]: the font has 1 bracket (A).")
    assert "the .glyphs keeps rclt" in state["question"]


def test_a_confirmation_that_is_not_tags_is_refused(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            with pytest.raises(ReadOnlyError, match="not a list of feature tags"):
                await b.confirmed(fs(["rclt"]), fs(["rvrn"]), "rclt")

    run(go())


def test_the_question_is_read_by_the_page():
    q = bs.rule_processing_question(["rclt"], ["rvrn"], [("A", "A.BRACKET.varAlt01")])
    assert q.startswith(bs.CONFIRM_PREFIX + " [rclt]: ")
