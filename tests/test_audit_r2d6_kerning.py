"""R2D-6 (security audit of R2d, 1 Dec 2026): a kerning pair for a glyph
main will not have passed without blocking. The audit's proof, turned
round.

The brief of the selective merge (§3 B.5) counts among the blocking
dependencies "a kerning pair that names a glyph or a group main will not
have". ``partialmerge.blocking`` looked only at the sources: *Kerning only*
brought a pair for a glyph made on the branch and not taken, and main's
kerning named a glyph it did not have. Now the pairs and groups the merge
adds or changes, and those that name a glyph or a group it removes, are
checked (``partialmerge.kerning_orphans``): a sentence that proposes to
take the glyphs, and the merge refused (409) as for the other blockings."""

import pytest

pytest.importorskip("fontra")

from aiohttp import web  # noqa: E402

from fontra_hive.projectmanager import glyphPath  # noqa: E402
from r2d_bench import call, cjk_project, run, store_of  # noqa: E402
from test_partial_merge import ANA, BOLD, LIGHT, MEI, ideograph, kerning_csv  # noqa: E402

KERNING = {"type": "area", "area": "kerning"}


def kerned(tmp_path, values, branch="cjk", who=ANA):
    manager = cjk_project(tmp_path)
    store = store_of(manager)
    try:
        current = store.read_file(store.head(branch), "kerning.csv")
        store.commit(
            {"kerning.csv": kerning_csv(values)},
            branch=branch,
            message="Kern",
            author=who,
        )
    finally:
        store.close()
    return manager, current


async def attempt(manager, selection):
    seen = await call(manager.mergePreviewHandler, **{"from": "cjk", "units": "0"})
    query = {"from": "cjk", "fromHead": seen["fromHead"], "intoHead": seen["intoHead"]}
    dry = await call(
        manager.mergeHandler, method="POST", body_={"selection": selection, "dryRun": True}, **query
    )
    try:
        done = await call(
            manager.mergeHandler, method="POST", body_={"selection": selection}, **query
        )
    except web.HTTPConflict as error:
        done = {"refused": error.text}
    return dry, done


THE_BRANCHS_KERNING = {
    ideograph(0): {ideograph(1): {LIGHT: -15, BOLD: -25}},
    ideograph(2): {ideograph(3): {LIGHT: -30}},
    # uni9FA0: made on the branch (branch_work), not taken.
    "uni9FA0": {ideograph(5): {LIGHT: -40, BOLD: -40}},
}


def test_kerning_only_with_a_pair_for_a_glyph_not_taken_blocks(tmp_path):
    manager, _ = kerned(tmp_path, THE_BRANCHS_KERNING)
    dry, done = run(attempt(manager, {"version": 1, "include": [KERNING]}))
    manager.historyWork.shutdown()
    assert dry["blocking"] == (
        "The kerning would name a glyph main will not have after this merge: uni9FA0."
        " Take it too, or leave these pairs out."
    )
    assert "blocking" in done["refused"] and "uni9FA0" in done["refused"]
    store = store_of(manager)
    try:
        kerning = store.read_file(store.head("main"), "kerning.csv").decode()
        info = store.read_file(store.head("main"), "glyph-info.csv").decode()
    finally:
        store.close()
    assert "uni9FA0" not in kerning and "uni9FA0" not in info


def test_a_pair_added_by_hand_blocks_too(tmp_path):
    manager, _ = kerned(tmp_path, THE_BRANCHS_KERNING)
    selection = {"version": 1, "add": [["pair", "kern", "uni9FA0", ideograph(5)]]}
    dry, done = run(attempt(manager, selection))
    manager.historyWork.shutdown()
    assert dry["units"] == 1 and "uni9FA0" in (dry["blocking"] or "")
    assert "refused" in done


def test_taking_the_glyph_too_merges(tmp_path):
    manager, _ = kerned(tmp_path, THE_BRANCHS_KERNING)
    selection = {
        "version": 1,
        "include": [KERNING, {"type": "list", "text": "uni9FA0"}],
    }
    dry, done = run(attempt(manager, selection))
    manager.historyWork.shutdown()
    assert dry["blocking"] is None and done.get("head")


def test_a_glyph_deleted_by_the_merge_that_mains_kerning_names_blocks(tmp_path):
    """The branch deleted a glyph (branch_work: the last ideograph); main
    kerns it. Taking the deletion would leave main's pair orphan."""
    gone = ideograph(1999)
    manager = cjk_project(tmp_path)
    store = store_of(manager)
    try:
        store.commit(
            {"kerning.csv": kerning_csv({gone: {ideograph(1): {LIGHT: -20}}})},
            branch="main",
            message="Kern on main",
            author=MEI,
        )
        assert store.file_sha(store.head("cjk"), glyphPath(gone)) is None
    finally:
        store.close()
    selection = {"version": 1, "include": [{"type": "glyphSet", "name": "x", "glyphs": [gone]}]}
    dry, done = run(attempt(manager, selection))
    manager.historyWork.shutdown()
    assert gone in (dry["blocking"] or "")
    assert "refused" in done


def test_a_pair_main_already_had_wrong_is_not_the_merges_doing(tmp_path):
    """main's own orphan pair, untouched by the merge: no blocking."""
    manager = cjk_project(tmp_path)
    store = store_of(manager)
    try:
        store.commit(
            {"kerning.csv": kerning_csv({"nothere": {ideograph(1): {LIGHT: -20}}})},
            branch="main",
            message="An old pair",
            author=MEI,
        )
    finally:
        store.close()
    selection = {"version": 1, "include": [{"type": "list", "text": ideograph(7)}]}
    dry, _ = run(attempt(manager, selection))
    manager.historyWork.shutdown()
    assert dry["blocking"] is None
