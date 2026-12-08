"""G2-R2 (re-verification of G2, 8 Dec 2026): ``GET …/metrics`` copied the
text of each key once per source and per side, without bound (``=H``
followed by 50,000 spaces is a valid key), and the phrases of the problems
quoted the glyph a key names whole; the answer was built and serialized on
the event loop. 50 MB of keys gave an answer of 501 MB, the loop blocked
0.86 s, the process grew by 1.8 GB.

Now a key longer than :data:`metricskeys.MAX_KEY_CHARACTERS` (256) is
refused, and quoted on 40 characters; the answer gives every key cut at 40
characters, the sentences quote the keys and the glyphs they name the same
way; the answer weighs at most :data:`metricskeys.MAX_ANSWER_BYTES`, and it
is written in the history's thread: the event loop only sends the bytes.
The proof's bench, turned round."""

import asyncio
import copy
import json
import pathlib
import sys
import time
import types

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from fontra_hive import metricskeys as mk  # noqa: E402
from test_metrics_keys import CASES, Table  # noqa: E402

LOOP_LATENCY = 0.1  # what the event loop may wait, at most


def keyed(keys, ink=(100, 200), width=300):
    return {
        "keys": keys,
        "layers": {
            "light": {"ink": list(ink), "width": width},
            "bold": {"ink": list(ink), "width": width},
        },
    }


def report_of(extra):
    data = copy.deepcopy(CASES)
    data["glyphs"].update(copy.deepcopy(extra))
    return asyncio.run(mk.build_report(Table(data), sorted(data["glyphs"])))


def problems_of(report, glyph):
    return [p for p in report.problems if p["glyph"] == glyph]


# --- the key ---------------------------------------------------------------------------------


def test_a_key_of_256_characters_is_applied_one_more_is_refused():
    assert mk.parse_key("=H" + " " * 254).glyph == "H"
    for text in ("=H" + " " * 255, "=H" + " " * 50_000, "=" + "a" * 1_000_000):
        with pytest.raises(mk.KeyNotUnderstood) as refused:
            mk.parse_key(text)
        said = str(refused.value)
        assert "too long" in said and "256" in said
        assert len(said) < 120  # the key is quoted, never copied whole


def test_what_is_not_understood_is_quoted_too():
    for text in ("H" * 10_000, "=" + "(" * 10_000, "= " + " " * 200):
        said = mk.key_problem(text)
        assert said and len(said) < 120, said


def test_the_sentences_quote_the_glyph_a_key_names():
    # 201 characters: a key Hive reads, naming a glyph the font does not have.
    report = report_of({"zz": keyed({"left": "=" + "a" * 200})})
    found = problems_of(report, "zz")
    assert found and all("is not in the font" in p["text"] for p in found)
    assert all(len(p["text"]) < 120 for p in found)


def test_a_chain_of_glyphs_that_cannot_be_calculated_does_not_nest_without_end():
    glyphs = {f"c{i:03d}": keyed({"left": f"=c{i + 1:03d}"}) for i in range(60)}
    glyphs["c060"] = keyed({"left": "=" + "b" * 200})  # names a glyph that is not there
    report = report_of(glyphs)
    longest = max(len(p["text"]) for p in report.problems if p["glyph"].startswith("c"))
    assert longest < 2 * mk.MAX_INNER_SENTENCE


def test_a_million_characters_give_a_problem_quoted_on_40():
    report = report_of({"zz": keyed({"left": "=" + "a" * 1_000_000})})
    out = report.as_json()
    found = [p for p in out["problems"] if p["glyph"] == "zz"]
    assert found
    for p in found:
        assert len(p["key"]) <= mk.QUOTED_CHARACTERS
        assert "too long" in p["text"] and len(p["text"]) < 120
    assert len(json.dumps(out)) < 100_000


# --- the answer ------------------------------------------------------------------------------


def test_the_answer_is_bounded_whatever_the_sources():
    """500 glyphs out of sync on 200 sources with long names: the answer
    stays within MAX_ANSWER_BYTES; a glyph is listed with all its layers or
    not at all; every glyph is counted."""
    report = mk.Report()
    for g in range(500):
        name = f"g{g:04d}"
        report.checked += 1
        report.changes[name] = [
            mk.LayerChange(
                name,
                f"layer{s:03d}",
                f"Source {s:03d} " + "x" * 1000,
                1.0,
                301.0,
                {"left": mk.Side("=H", 100.0, 101.0)},
            )
            for s in range(200)
        ]
    out = report.as_json()
    size = len(json.dumps(out))
    assert size <= mk.MAX_ANSWER_BYTES
    assert out["outOfSyncCount"] == 500 and 0 < len(out["outOfSync"]) < 500
    assert all(len(g["layers"]) == 200 for g in out["outOfSync"])


def test_a_glyph_bigger_than_the_budget_is_counted_not_listed():
    report = mk.Report()
    report.changes["huge"] = [
        mk.LayerChange("huge", "light", "S" * (mk.MAX_ANSWER_BYTES), 0.0, 300.0,
                       {"width": mk.Side("=300", 299.0, 300.0)})
    ]
    out = report.as_json()
    assert out["outOfSync"] == [] and out["outOfSyncCount"] == 1
    assert len(json.dumps(out)) < 1000


# --- the route, on the proof's bench -----------------------------------------------------------


USERS = {
    "users": {"jeremie": {"name": "Jérémie Hornus"}, "rita": {"name": "Rita Reviewer"}},
    "organizations": {"uplustype": {"name": "U+Type", "members": {"jeremie": "owner"},
                                    "base_role": "designer"}},
    "projects": {"Metrics": {"owner": "uplustype", "collaborators": {"rita": "reviewer"}}},
}


def keyed_font(folder, glyphCount, sourceCount, pad):
    from test_metrics_keys import write_package

    sources = {
        f"s{i:02d}": {"name": f"S{i:02d}", "weight": 100 + i * (800 // max(sourceCount - 1, 1))}
        for i in range(sourceCount)
    }
    glyphs = {"H": {"layers": {k: {"ink": [70, 530], "width": 600} for k in sources}}}
    key = "=H" + " " * pad
    for i in range(glyphCount):
        glyphs[f"g{i:04d}"] = {"keys": {"left": key, "right": key},
                               "layers": {k: {"ink": [100, 200], "width": 300} for k in sources}}
    data = {"axis": {"name": "weight", "min": 100, "default": 100, "max": 900},
            "sources": sources, "glyphs": glyphs}
    return write_package(folder, data)


def make_hive(tmp_path, package):
    from fontra_hive.access import DevDirectory
    from fontra_hive.gitstore import GitRepoStore, Signature
    from fontra_hive.projectmanager import DevHiveProjectManager

    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Metrics.git")
    store.import_directory(package, message="Import", author=Signature("Import", "import@example.com"))
    store.close()
    users = tmp_path / "hive-dev-users.json"
    users.write_text(json.dumps(USERS), encoding="utf-8")
    return DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=60.0)


def request(user, **query):
    from fontra_hive.projectmanager import DEV_USER_COOKIE

    return types.SimpleNamespace(match_info={"name": "Metrics"}, query=query,
                                 cookies={DEV_USER_COOKIE: user}, headers={},
                                 host="localhost:8000", method="GET")


class Ticker:
    """The longest the event loop went without running a 10 ms sleeper."""

    def __init__(self):
        self.longest = 0.0
        self.on = True

    async def run(self):
        last = time.perf_counter()
        while self.on:
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            self.longest = max(self.longest, now - last - 0.01)
            last = now

    def start(self):
        self.task = asyncio.ensure_future(self.run())
        return self

    async def stop(self):
        self.on = False
        await self.task
        return self.longest


@pytest.mark.parametrize("pad", [0, 50_000])
def test_a_readers_question_stays_small_and_off_the_loop(tmp_path, pad):
    """500 glyphs, 10 sources, keys "=H" followed by ``pad`` spaces (50 MB
    of keys for 50,000): Rita, a reviewer, asks for the whole font."""
    pytest.importorskip("fontra")
    manager = make_hive(tmp_path, keyed_font(tmp_path / "k.fontra", 500, 10, pad))

    async def go():
        ticker = Ticker().start()
        await asyncio.sleep(0.05)
        response = await manager.metricsHandler(request("rita"))
        longest = await ticker.stop()
        await manager.aclose()
        return response, longest

    response, longest = asyncio.run(go())
    assert response.status == 200
    body = response.body
    assert len(body) <= mk.MAX_ANSWER_BYTES + 1000
    data = json.loads(body)
    assert longest < LOOP_LATENCY, longest
    if pad:
        assert data["outOfSyncCount"] == 0 and data["problemsCount"] == 500 * 10 * 2
        found = [p for p in data["problems"] if p["glyph"] == "g0000"]
        assert found and all("too long" in p["text"] for p in found)
        assert all(len(p["key"]) <= mk.QUOTED_CHARACTERS for p in data["problems"])
    else:
        assert data["outOfSyncCount"] == 500 and not data["problems"]
