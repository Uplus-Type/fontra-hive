"""R2d's re-check (1 Dec 2026), its findings turned round: simpler rules.

The re-check (claude/audit-securite-2026-12-01-r2d-reverification.md, its
trials in fontra-hive-docs/Claude outputs/audit-r2d-reverification/) found
that the rules of a selection were rich enough to cost without limit:

- RV-R2D-1: a name pattern with stars inside (``*a*a*…*b``) backtracked in
  Python's ``re`` without giving back the global lock: the whole server
  stopped;
- RV-R2D-2: a status rule with a long list of statuses counted as one
  entry, and cost (units × statuses);
- RV-R2D-3: the drawing of a version counted contours, not points;
- RV-R2D-4: restoring an archive compared the deleter's username only;
- RV-R2D-5: refs/hive/meta written by three writers at once lost a write,
  and a partial merge done could answer 500.

Rather than harden rich rules, the rules are simpler (Jérémie's decision):
a pattern is a beginning or an end, compared as text; a status, a source,
an author rule names one; at most 20 rules. Any other form is refused
(422, a sentence); a preset that uses one says the rule is not read, as a
glyph set the project does not have. The drawing stops at 200,000 points,
counted before a glyph is instantiated (test_rv_r2d3_points.py). The
archive keeps the deleter's account (test_rv_r2d4_deleter.py); the writers
of refs/hive/meta wait their turn (test_rv_r2d5_meta.py)."""

from __future__ import annotations

import asyncio
import time

import pytest

from fontra_hive import mergepresets, mergeselect

# --- presets: the old forms are said, not read -------------------------------------------------


def old_preset():
    return {
        "id": "p1",
        "name": "Old rules",
        "scope": "project",
        "version": 3,
        "files": [],
        "selection": {
            "version": 1,
            "include": [
                {"type": "pattern", "pattern": "uni4E* *.vert"},
                {"type": "status", "statuses": [3, 4]},
                {"type": "source", "axis": "wght", "value": 700},
                {"type": "author", "authors": ["ana", "leo"]},
                {"type": "pattern", "pattern": "uni4E*"},
            ],
            "exclude": [{"type": "source", "names": ["Bold"]}],
        },
    }


def test_a_preset_with_old_forms_says_which_rules_are_not_read():
    listed = mergepresets.summary(old_preset(), set())
    assert [(i["part"], i["index"]) for i in listed["inapplicable"]] == [
        ("include", 0),
        ("include", 1),
        ("include", 2),
        ("include", 3),
        ("exclude", 0),
    ]
    assert listed["inapplicable"][0] == {"part": "include", "index": 0, "name": None}
    prepared = mergepresets.prepare(old_preset())
    # The rules Hive reads apply; the others are left out and said.
    assert prepared["selection"]["include"] == [{"type": "pattern", "pattern": "uni4E*"}]
    assert prepared["selection"]["exclude"] == []
    assert [i["reason"] for i in prepared["inapplicable"]] == [
        mergeselect.PATTERN_FORM,
        mergeselect.STATUS_FORM,
        mergeselect.SOURCE_FORM,
        mergeselect.AUTHOR_FORM,
        mergeselect.SOURCE_FORM,
    ]
    mergeselect.resolve(prepared["selection"], {"version": 1, "glyphMap": {"uni4E00": [0x4E00]}})


def test_the_browsers_selection_in_an_old_form_is_refused():
    browser = {"version": 1, "include": [{"type": "status", "statuses": [4]}]}
    with pytest.raises(mergeselect.SelectionError, match="one status"):
        mergepresets.prepare(old_preset(), selection=browser)


def test_approved_sources_only_takes_one_status():
    preset = mergepresets.builtin("hive:approved-sources-only")
    assert mergepresets.summary(preset, set())["inapplicable"] == []
    approved = [{"label": "Draft", "value": 0}, {"label": "Approved", "value": 3}]
    prepared = mergepresets.prepare(preset, statusDefinitions=approved)
    assert prepared["selection"]["include"] == [{"type": "status", "status": 3}]
    # Fontra's definitions: "Validated" is 4, the preset's own value.
    prepared = mergepresets.prepare(preset)
    assert prepared["selection"]["include"] == [{"type": "status", "status": 4}]
    assert prepared["inapplicable"] == []


def test_a_preset_beyond_twenty_rules_is_refused():
    preset = dict(old_preset(), selection={"include": [{"type": "everything"}] * 21})
    with pytest.raises(mergeselect.SelectionTooLarge, match="21 \\(20 at most\\)"):
        mergeselect.check_size(preset["selection"])


# --- through the routes ---------------------------------------------------------------------

pytest.importorskip("fontra")

from aiohttp import web  # noqa: E402

from conftest import run  # noqa: E402
from r2c_bench import store_of  # noqa: E402
from r2d_bench import call, cjk_project  # noqa: E402

LONG = "a" * 63  # with its star, the longest pattern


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


async def dry(manager, selection, who="leo"):
    return await call(
        manager.mergeHandler,
        who=who,
        method="POST",
        body_={"selection": selection, "dryRun": True},
        **{"from": "cjk", "into": f"{who}/side"},
    )


async def refused(manager, selection, who="leo"):
    started = time.perf_counter()
    try:
        await dry(manager, selection, who)
    except web.HTTPUnprocessableEntity as error:
        return error.text, time.perf_counter() - started
    return None, time.perf_counter() - started


def test_rv_r2d1_the_re_checks_pattern_is_refused_at_once(sides):
    """The re-check's pattern (eight stars, 4.2 s of a stopped server, 50 min
    at twelve) is refused before anything is resolved; a beginning or an end
    is compared as text: the event loop never stops."""

    async def go():
        said = []
        for pattern in ("*a*a*a*a*a*a*a*a*b", "*a" * 12 + "*b", "uni4E* *.vert", "uni4E0?"):
            said.append(await refused(sides, {"include": [{"type": "pattern", "pattern": pattern}]}))
        gaps = []
        stop = asyncio.Event()

        async def ticker():
            last = time.perf_counter()
            while not stop.is_set():
                await asyncio.sleep(0.01)
                now = time.perf_counter()
                gaps.append(now - last)
                last = now

        tick = asyncio.ensure_future(ticker())
        answers = []
        for pattern in (LONG + "*", "*" + LONG, "uni4E*", "*.vert"):
            try:
                answers.append(
                    await dry(sides, {"include": [{"type": "pattern", "pattern": pattern}]})
                )
            except web.HTTPException as error:  # nothing taken: said, not computed
                answers.append(error.status)
        stop.set()
        await tick
        return said, answers, max(gaps)

    said, answers, gap = run(go())
    assert [text for text, _ in said] == [mergeselect.PATTERN_FORM] * 4
    assert all(seconds < 1.0 for _, seconds in said)
    assert answers[2]["partial"] and answers[2]["counts"]["glyphs"] > 0
    assert all(isinstance(a, dict) or a < 500 for a in answers)
    assert gap < 0.5


def test_rv_r2d2_one_status_one_source_one_author(sides):
    """A list of statuses (the re-check's 75,488) is refused at once; one
    status costs what any rule costs."""

    async def go():
        said = [
            await refused(sides, {"include": [{"type": "status", "statuses": [4] * 75_488}]}),
            await refused(sides, {"include": [{"type": "source", "names": ["Light"] * 1000}]}),
            await refused(sides, {"include": [{"type": "author", "authors": ["ana"] * 1000}]}),
            await refused(sides, {"include": [{"type": "status", "status": 4}] * 21}),
        ]
        answer = await dry(sides, {"include": [{"type": "status", "status": 4}]})
        return said, answer

    said, answer = run(go())
    assert said[0][0] == mergeselect.STATUS_FORM
    assert said[1][0] == mergeselect.SOURCE_FORM
    assert said[2][0] == mergeselect.AUTHOR_FORM
    assert said[3][0].startswith("This selection has too many rules: 21 (20 at most).")
    assert all(seconds < 1.0 for _, seconds in said)
    assert answer["partial"]
