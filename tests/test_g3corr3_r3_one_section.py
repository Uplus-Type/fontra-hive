"""g3-corr3, G3R-3 (claude/audit-securite-2026-12-11-g3-reverification.md):
one critical section per font around a final edit (its domains, the rules
before and after, the guards, the change applied, the brackets brought in
line). Two people in Font info at once: a pair written while someone else
deletes a rule still becomes a bracket; the refusal of a pair whose bracket
another glyph uses sees a component added at the same moment (§ 2.6)."""

from __future__ import annotations

import asyncio
import copy
import pathlib
import sys

import pytest

pytest.importorskip("fontra")
pytest.importorskip("fontra_glyphs")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from g3corr_bench import Bench, rules_change, run  # noqa: E402
from test_g3corr2_rules import add_glyph_like, glyph_json, rule, with_hand_rule  # noqa: E402
from test_glyphs_export import imported  # noqa: E402

from fontra_hive.fonthandler import ReadOnlyError  # noqa: E402

H1 = "H.BRACKET.varAlt01"


def _slow_glyph(handler, name, delay):
    backend = handler.backend
    original = backend.getGlyph

    async def getGlyph(glyphName, *args, **kwargs):
        if glyphName == name:
            await asyncio.sleep(delay)
        return await original(glyphName, *args, **kwargs)

    backend.getGlyph = getGlyph
    handler.localData.pop(("glyphs", name), None)


async def _pairs(b):
    return {p: v for r in (await b.rules())["rules"] for p, v in (r.get("substitutions") or {}).items()}


@pytest.mark.parametrize("deleted", ["first", "the-one-before-the-new"])
def test_a_pair_written_while_a_rule_is_deleted_becomes_a_bracket(tmp_path, deleted):
    package = with_hand_rule(tmp_path)
    state = {}

    async def go():
        async with Bench(package) as b:
            subs = copy.deepcopy(await b.rules())
            hand = next(r for r in subs["rules"] if r["name"] == "testrule")
            others = [r for r in subs["rules"] if r is not hand]
            # "first": the rule made by hand first; else last, just before
            # Mei's new rule (her index then names another rule, or none).
            ordered = [hand] + others if deleted == "first" else others + [hand]
            await b.edit(*rules_change(subs, dict(subs, rules=ordered)), who=b.manager)
            subs = copy.deepcopy(await b.rules())
            at = next(i for i, r in enumerate(subs["rules"]) if r["name"] == "testrule")
            n = len(subs["rules"])
            _slow_glyph(b.handler, "n", 0.3)
            mine = rule("", {"n": "n.alt"}, ("Weight", 300, 400))
            mei = (
                {"p": ["conditionalSubstitutions", "rules"], "f": "+", "a": [n, mine]},
                {"p": ["conditionalSubstitutions", "rules"], "f": "-", "a": [n, 1]},
            )
            zoe = (
                {"p": ["conditionalSubstitutions", "rules"], "f": "-", "a": [at, 1]},
                {"p": ["conditionalSubstitutions", "rules"], "f": "+", "a": [at, hand]},
            )

            async def zoeLater():
                await asyncio.sleep(0.05)
                await b.handler.editFinal(*zoe, "rule", True, connection=b.manager)

            await asyncio.gather(
                b.handler.editFinal(*mei, "rule", True, connection=b.designer), zoeLater()
            )
            await b.handler.finishWriting()
            state["pairs"] = await _pairs(b)
            state["glyphMap"] = await b.glyphMap()
            state["rules"] = (await b.rules())["rules"]

    run(go())
    names = [r["name"] for r in state["rules"]]
    assert "testrule" not in names, names  # Zoé's deletion went through
    assert "BRACKET.Weight_600_900" in names, names  # and took nothing else
    assert state["pairs"].get("n") == "n.BRACKET.varAlt01", state["rules"]
    assert "n.BRACKET.varAlt01" in state["glyphMap"]
    # Every pair of the font is a bracket, or the rule made by hand
    # (deleted by Zoé, or kept as it was).
    assert all(v in state["glyphMap"] for v in state["pairs"].values()), state["pairs"]
    assert all(n_ == "testrule" or n_.startswith("BRACKET.") for n_ in names), names


def test_a_component_added_at_the_same_moment_keeps_the_pair(tmp_path):
    """Zoé adds to X a component of H.BRACKET.varAlt01 (X read slowly from
    the disk); at the same moment Mei takes H's pair out of its rule. The
    section orders them: Mei's guard sees X, the pair stays."""
    package = imported(tmp_path / "p")
    state = {}

    async def go():
        async with Bench(package) as b:
            name, change, rollback = await b.bracket("H", {"Weight": (300, 400)})
            await b.edit(change, rollback)
            await add_glyph_like(b, "H", "X")
            await b.handler.finishWriting()
            glyph = await glyph_json(b, "X")
            # Into each layer, as the editor writes a component (a change
            # inside the glyph: the server reads X first, slowly).
            add = {"c": [
                {"p": ["glyphs", "X", "layers", layer, "glyph"], "f": "=", "a": ["components", [{"name": name}]]}
                for layer in glyph["layers"]
            ]}
            back = {"c": [
                {"p": ["glyphs", "X", "layers", layer, "glyph"], "f": "=", "a": ["components", data["glyph"].get("components") or []]}
                for layer, data in glyph["layers"].items()
            ]}
            _slow_glyph(b.handler, "X", 0.3)
            subs = copy.deepcopy(await b.rules())
            after = copy.deepcopy(subs)
            for r in after["rules"]:
                r["substitutions"].pop("H", None)
            after["rules"] = [r for r in after["rules"] if r["substitutions"]]

            async def meiLater():
                await asyncio.sleep(0.05)
                try:
                    await b.handler.editFinal(*rules_change(subs, after), "rule", True, connection=b.designer)
                    state["refused"] = False
                except ReadOnlyError:
                    state["refused"] = True

            await asyncio.gather(
                b.handler.editFinal(add, back, "components", True, connection=b.manager),
                meiLater(),
            )
            await b.handler.finishWriting()
            state["glyphMap"] = await b.glyphMap()
            state["pairs"] = await _pairs(b)

    run(go())
    assert state["refused"], state
    assert H1 in state["glyphMap"] and state["pairs"].get("H") == H1


def test_the_section_is_one_per_font(tmp_path):
    package = imported(tmp_path / "p")

    async def go():
        async with Bench(package) as b:
            assert b.handler._editSection() is b.handler._editSection()

    run(go())


def test_the_bench_watches_no_file(tmp_path):
    """g3-corr3, after the Mac run (13 h 08): the bench's .fontra backend
    does not watch its folder. On macOS, Fontra's watcher took the package
    written just before by with_hand_rule as an external change, read
    font-data.json again from the disk over the edit waiting in its 0.2 s
    write scheduler, and the manager's reordering of the rules was lost
    (the re-check's test_rf_a_pair_written_while_someone_deletes_a_rule_…
    then deleted dollar's rule at index 0). The server's backend polls its
    branch instead and keeps its pending edits."""
    package = with_hand_rule(tmp_path)

    async def go():
        async with Bench(package) as b:
            assert getattr(b.handler.backend, "fileWatcher", None) is None
            assert hasattr(b.designer.proxy, "reloadData")

    run(go())


def test_a_reload_from_outside_waits_for_the_section(tmp_path):
    """The branch moved under the server (a merge, a restoration): its
    reload waits for the final edit being guarded and applied, and for the
    writes already accepted (g3-corr3, after the Mac run)."""
    package = imported(tmp_path / "p")
    order = []

    async def go():
        async with Bench(package) as b:
            handler = b.handler
            sync = handler._syncBrackets
            reload = handler.reloadData

            async def syncBrackets(*args, **kwargs):
                await sync(*args, **kwargs)
                order.append("sync")

            async def reloadData(pattern):
                order.append("reload")
                await reload(pattern)

            handler._syncBrackets = syncBrackets
            handler.reloadData = reloadData
            _slow_glyph(handler, "n", 0.3)
            before = copy.deepcopy(await b.rules())
            after = copy.deepcopy(before)
            after["rules"].append(rule("", {"n": "n.alt"}, ("Weight", 300, 400)))

            async def outside():
                await asyncio.sleep(0.05)
                await handler.processExternalChanges({"conditionalSubstitutions": None})

            await asyncio.gather(
                handler.editFinal(*rules_change(before, after), "rule", True, connection=b.designer), outside()
            )
            await handler.finishWriting()

    run(go())
    assert order == ["sync", "reload"], order
