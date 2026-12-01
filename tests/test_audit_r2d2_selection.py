"""R2D-2 (security audit of R2d, 1 Dec 2026), what a selection costs: the
audit's proofs, turned round.

A range of code points in a list (``U+0000..U+10FFFF``) was resolved by
walking it, 1,114,112 code points in Python, and one line of a 1 MiB body
held 61,676 of them (22 min of computing, without a time limit); a Unicode
rule with many ranges compared every glyph with every range. Now a range is
looked up among the font's code points (sorted, by bisection), the ranges
of a list or of a Unicode rule are merged first, a selection has a budget
(100,000 entries, 10,000 ranges, 100 groups of conflicts, and since
R2d's re-check 20 rules: 422 beyond, before anything is computed), and the preview and
the preparation of a merge have a time limit (503). The browser resolves
the same way (mergeselect.js): the shared cases below check that both
agree, sentences included."""

import asyncio
import json
import re
import threading
import time

import pytest

from conftest import DATA_DIR
from fontra_hive import mergeselect
from fontra_hive.mergeselect import SelectionTooLarge, check_size, resolve

CATALOG = json.loads((DATA_DIR / "merge-select-catalog.json").read_text(encoding="utf-8"))
RANGE = "U+0000..U+10FFFF"


# --- the resolution, the same as walking the ranges -----------------------------------------


def walked(text, catalog):
    """What a list of ranges gave when each range was walked (before)."""
    font = mergeselect._Font(catalog)
    names = set()
    for token in re.split(r"[\s,;]+", text):
        if not token:
            continue
        lo, hi = mergeselect.parse_code_points(token)
        names |= {font.cmap[cp] for cp in range(lo, hi + 1) if cp in font.cmap}
    return sorted(names)


@pytest.mark.parametrize(
    "text",
    [
        "U+0041..U+0051",
        "U+0041..U+0042\nU+0051..U+0056",
        "U+4E00..U+4E01, U+4E01..U+6C38; U+0000..U+0040",
        "U+0000..U+10FFFF",
        "U+1F600..U+1F600\nU+3042..U+3042",
    ],
)
def test_a_range_gives_what_walking_it_gave(text):
    names = resolve({"include": [{"type": "list", "text": text}]}, CATALOG)["glyphs"]
    assert names == walked(text, CATALOG)


def test_a_unicode_rule_gives_what_comparing_each_range_gave():
    ranges = "U+0040..U+0042, U+0050..U+0057, U+4E00, U+6000..U+6C35, U+1F000..U+1FFFF"
    font = mergeselect._Font(CATALOG)
    parsed = mergeselect.parse_ranges(ranges)
    expected = sorted(
        n
        for n in font.names
        if any(lo <= cp <= hi for cp in font.code_points(n) for lo, hi in parsed)
    )
    got = resolve({"include": [{"type": "unicode", "ranges": ranges}]}, CATALOG)["glyphs"]
    assert got == expected


def test_ranges_that_match_nothing_are_still_said():
    resolved = resolve(
        {"include": [{"type": "list", "text": "U+0041\nU+E000..U+E0FF\nU+0042..U+0042"}]}, CATALOG
    )
    assert resolved["glyphs"] == ["A", "B"]
    assert resolved["unmatched"][0]["count"] == 1
    assert resolved["unmatched"][0]["entries"] == ["U+E000..U+E0FF"]


# --- the budget ------------------------------------------------------------------------------


def test_the_audits_request_is_refused_before_anything_is_resolved():
    """61,676 ranges on one line (1 MiB): refused at once (a list is 1 MB at
    most, and 58,000 ranges, under 1 MB, are beyond the budget)."""
    for k, said in ((61_676, "A list is 1 MB at most."), (58_000, "58,000 ranges")):
        text = ",".join([RANGE] * k)
        started = time.perf_counter()
        with pytest.raises(mergeselect.SelectionError) as refused:
            resolve({"include": [{"type": "list", "text": text}]}, CATALOG)
        assert time.perf_counter() - started < 2.0
        assert said in str(refused.value)
    assert isinstance(refused.value, SelectionTooLarge)
    assert str(refused.value).startswith("This selection is too large: 58,000 ranges")


def test_ten_thousand_ranges_are_resolved_in_a_moment():
    text = ",".join([RANGE] * 10_000)
    started = time.perf_counter()
    names = resolve({"include": [{"type": "list", "text": text}]}, CATALOG)["glyphs"]
    assert time.perf_counter() - started < 1.0
    assert names == walked(RANGE, CATALOG)


def test_the_budget_counts_everything_together():
    half = {"type": "list", "text": ",".join([RANGE] * 6_000)}
    check_size({"include": [half]})
    with pytest.raises(SelectionTooLarge, match="12,000 ranges"):
        check_size({"include": [half], "exclude": [half]})
    with pytest.raises(SelectionTooLarge, match="ranges"):
        check_size({"include": [half]}, groups=[half])
    unicode = {"type": "unicode", "ranges": ", ".join(f"U+{0xE000 + i:04X}" for i in range(10_001))}
    with pytest.raises(SelectionTooLarge, match="10,001 ranges"):
        check_size({"include": [unicode]})
    with pytest.raises(SelectionTooLarge, match="21 \\(20 at most\\)"):
        check_size({"include": [{"type": "pattern", "pattern": "a*"}] * 21})
    with pytest.raises(SelectionTooLarge, match="entries"):
        check_size({"include": [{"type": "glyphSet", "glyphs": ["A"] * 100_001}]})
    with pytest.raises(SelectionTooLarge, match="entries"):
        check_size({"add": ["A"] * 50_001, "remove": ["B"] * 50_000})
    with pytest.raises(SelectionTooLarge, match="101 groups"):
        check_size(None, groups=[{"type": "everything"}] * 101)
    check_size(None, groups=[{"type": "everything"}] * 100)


# --- the merges' own threads ------------------------------------------------------------------


def test_merges_of_two_people_leave_the_history_its_threads():
    """Three heavy computations of two people (Leo's two places, one of
    Ana's) in the merges' threads: Mei's history has a thread at once."""
    from fontra_hive.historywork import HistoryWork

    work = HistoryWork()
    gate = threading.Event()

    async def go():
        merges = [
            asyncio.ensure_future(work.run(who, None, gate.wait, 10, heavy=True))
            for who in ("leo", "leo", "ana")
        ]
        await asyncio.sleep(0.05)
        started = time.perf_counter()
        await work.run("mei", None, lambda: None)
        waited = time.perf_counter() - started
        gate.set()
        await asyncio.gather(*merges)
        return waited

    try:
        waited = asyncio.run(go())
    finally:
        gate.set()
        work.shutdown()
    assert waited < 0.5


# --- the browser and the server, on the same cases -------------------------------------------

try:
    from test_merge_select_js import NODE, js_answers, normalized, python_answer
except Exception:  # pragma: no cover
    NODE = None


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_browser_resolves_ranges_and_says_the_budget_as_the_server(tmp_path):
    many = ",".join(f"U+{0x3000 + i:04X}..U+{0x4E00 + i:04X}" for i in range(500))
    selections = [
        {"include": [{"type": "list", "text": "U+0041..U+0051"}]},
        {"include": [{"type": "list", "text": "U+0041..U+0042\nU+0051..U+0056\nU+E000..U+E0FF"}]},
        {"include": [{"type": "list", "text": "U+4E00..U+4E01, U+4E01..U+6C38; U+0000..U+0040"}]},
        {"include": [{"type": "list", "text": "U+E000..U+E001, A B"}]},
        {"include": [{"type": "list", "text": many}]},
        {"include": [{"type": "list", "text": ",".join([RANGE] * 10_000)}]},
        {
            "include": [{"type": "unicode", "ranges": "U+0040..U+0042, U+0050..U+0057, U+4E00"}],
            "exclude": [{"type": "list", "text": "U+0051..U+0051"}],
        },
        {"include": [{"type": "unicode", "ranges": many.replace(",", " ")}]},
        # The budget, said the same way.
        {"include": [{"type": "list", "text": ",".join([RANGE] * 10_001)}]},
        {"include": [{"type": "list", "text": " ".join(["A"] * 100_001)}]},
        {"include": [{"type": "pattern", "pattern": "A*"}] * 21},
        {
            "include": [{"type": "list", "text": ",".join([RANGE] * 6_000)}],
            "exclude": [{"type": "list", "text": ",".join([RANGE] * 6_000)}],
        },
        {"add": ["A"] * 100_001},
    ]
    js = js_answers(tmp_path, selections, CATALOG)
    differ = [
        (i, s if len(json.dumps(s)) < 300 else "…", js[i])
        for i, s in enumerate(selections)
        if normalized(js[i]) != normalized(python_answer(s, CATALOG))
    ]
    assert differ == []
    errors = [a.get("error") for a in js]
    assert errors[8].startswith("This selection is too large: 10,001 ranges")
    assert "100,001 entries" in errors[9]
    assert "too many rules: 21 (20 at most)" in errors[10]
    assert "12,000 ranges" in errors[11]
    assert "100,001 entries" in errors[12]


# --- through the routes: the audit's scenario, turned round ----------------------------------

pytest.importorskip("fontra")

from aiohttp import web  # noqa: E402

from fontra_hive import projectmanager as pm  # noqa: E402
from r2d_bench import call, cjk_project, run, store_of  # noqa: E402


def selection(k):
    return {"version": 1, "include": [{"type": "list", "text": ",".join([RANGE] * k)}]}


@pytest.fixture
def sides(tmp_path):
    manager = cjk_project(tmp_path)
    store = store_of(manager)
    try:
        for who, name in (("leo", "Leo Martin"), ("ana", "Ana López")):
            store.create_branch(f"{who}/side", store.head("main"))
            store.set_branch_info(f"{who}/side", {"createdBy": who, "createdByName": name})
    finally:
        store.close()
    yield manager
    manager.historyWork.shutdown()


async def dry(manager, k, who="leo"):
    return await call(
        manager.mergeHandler,
        who=who,
        method="POST",
        body_={"selection": selection(k), "dryRun": True},
        **{"from": "cjk", "into": f"{who}/side"},
    )


def test_the_audits_dry_run_is_refused_at_once(sides):
    async def go():
        said = []
        for k in (61_676, 58_000):
            started = time.perf_counter()
            try:
                await dry(sides, k)
            except web.HTTPUnprocessableEntity as error:
                said.append((error.text, time.perf_counter() - started))
        return said

    said = run(go())
    assert [text for text, _ in said][0] == "A list is 1 MB at most."
    assert said[1][0].startswith("This selection is too large: 58,000 ranges")
    assert all(seconds < 2.0 for _, seconds in said)


def test_a_dry_run_with_ten_thousand_ranges_answers_in_a_moment(sides):
    async def go():
        await dry(sides, 1)  # the catalog, kept
        started = time.perf_counter()
        answer = await dry(sides, 10_000)
        return answer, time.perf_counter() - started

    answer, seconds = run(go())
    assert answer["partial"] and answer["counts"]["glyphs"] > 0
    assert seconds < 2.0


def test_meis_history_during_three_dry_runs_of_two_people(sides):
    """Leo's two places and one of Ana's, each a dry run at the budget's
    10,000 full ranges (before: 278 ranges each made Mei wait 15 s). A dry
    run of 10,000 ranges now costs about what a dry run of one range costs,
    and the merges have their own threads: Mei's history is answered in
    under half a second while the three run."""

    async def alone(k):
        started = time.perf_counter()
        await dry(sides, k)
        return time.perf_counter() - started

    async def go():
        await dry(sides, 1)  # the catalog, kept
        await dry(sides, 1, "ana")
        one = min([await alone(1) for _ in range(3)])
        many = min([await alone(10_000) for _ in range(3)])
        attacks = [asyncio.ensure_future(dry(sides, 10_000, who)) for who in ("leo", "leo", "ana")]
        await asyncio.sleep(0.05)
        started = time.perf_counter()
        await sides.historyWork.run("mei", None, lambda: None)
        waited = time.perf_counter() - started
        answers = await asyncio.gather(*attacks, return_exceptions=True)
        return one, many, waited, answers

    one, many, waited, answers = run(go())
    print(
        f"[r2d-2] a dry run: {one:.2f} s with one range, {many:.2f} s with 10,000;"
        f" Mei waited {waited:.2f} s during three of them"
    )
    assert all(isinstance(a, dict) and a["partial"] for a in answers)
    assert many < one + 0.5
    assert waited < 0.5


def test_too_many_groups_of_conflicts_are_refused(sides):
    async def go():
        try:
            await call(
                sides.mergeHandler,
                method="POST",
                body_={
                    "selection": {"include": [{"type": "everything"}]},
                    "dryRun": True,
                    "resolveGroups": [{"rule": {"type": "everything"}, "side": "ours"}] * 101,
                },
                **{"from": "cjk"},
            )
        except web.HTTPUnprocessableEntity as error:
            return error.text

    assert "101 groups" in run(go())


def test_preparing_a_merge_has_a_time_limit(sides, monkeypatch):
    """A merge prepared for longer than MERGE_SECONDS: 503 with a sentence,
    nothing written, and the place kept until the thread ends."""
    gate = threading.Event()
    monkeypatch.setattr(pm, "MERGE_SECONDS", 0.2)
    monkeypatch.setattr(sides, "_mergeWork", lambda *args: gate.wait(10))
    store = store_of(sides)
    try:
        before = store.head("leo/side")
    finally:
        store.close()

    async def go():
        try:
            await dry(sides, 1)
        except web.HTTPServiceUnavailable as error:
            held = sides.historyWork.busy("leo")
            gate.set()
            return error.text, held
        finally:
            gate.set()

    text, held = run(go())
    store = store_of(sides)
    try:
        after = store.head("leo/side")
    finally:
        store.close()
    assert text == pm.MERGE_TOO_LONG
    assert held == 1
    assert after == before


def test_the_preview_has_a_time_limit(sides, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(pm, "MERGE_SECONDS", 0.2)
    original = sides._mergeState

    def slow(*args, **kwargs):
        gate.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(sides, "_mergeState", slow)

    async def go():
        try:
            await call(sides.mergePreviewHandler, **{"from": "cjk", "units": "0"})
        except web.HTTPServiceUnavailable as error:
            return error.text
        finally:
            gate.set()

    assert run(go()) == pm.PREVIEW_TOO_LONG
