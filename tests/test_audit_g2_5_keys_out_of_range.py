"""G2-5 (security audit of G2, 7 Dec 2026): a trapped metrics key (``=``
and 400 digits, ``=H*`` and 309 digits, a chain of 700 glyphs) made the
calculation of the whole font fail: ``OverflowError`` or ``RecursionError``
up to aiohttp, a 500 for ``GET …/metrics`` and *Update metrics*, without
the glyph in question. The audit's keys, turned round.

Now a number a key says or gives is finite and within
:data:`metricskeys.MAX_UNITS`; a drawing beyond :data:`metricskeys.
MAX_MEASURED` is not calculated; a chain is followed at most
:data:`metricskeys.MAX_CHAIN` glyphs deep; and whatever stops the
calculation of one glyph is one of its problems: the others are
calculated."""

import asyncio
import copy
import json
import pathlib
import sys
import types

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from fontra_hive import metricskeys as mk  # noqa: E402
from test_metrics_keys import CASES, Table  # noqa: E402

TRAPS = {
    "number": "=" + "9" * 400,
    "times": "=H*" + "9" * 400,
    "times-finite": "=H*" + "9" * 306,
}


def keyed(keys, ink=(100, 200), width=300):
    return {
        "keys": keys,
        "layers": {
            "light": {"ink": list(ink), "width": width},
            "bold": {"ink": list(ink), "width": width},
        },
    }


def data_with(extra: dict) -> dict:
    data = copy.deepcopy(CASES)
    data["glyphs"].update(copy.deepcopy(extra))
    return data


def chain(length):
    glyphs = {f"c{i:04d}": keyed({"left": f"=c{i + 1:04d}"}) for i in range(length)}
    glyphs[f"c{length:04d}"] = keyed({})
    return glyphs


def report_of(data):
    table = Table(data)
    names = sorted(data["glyphs"])
    return asyncio.run(mk.build_report(table, names))


def problems_of(report, glyph):
    return [p for p in report.problems if p["glyph"] == glyph]


# --- the syntax ----------------------------------------------------------------------------


@pytest.mark.parametrize("key", list(TRAPS.values()), ids=list(TRAPS))
def test_a_number_beyond_is_not_understood(key):
    with pytest.raises(mk.KeyNotUnderstood) as refused:
        mk.parse_key(key)
    text = str(refused.value)
    assert "beyond 1,000,000 units" in text
    assert len(text) < 120  # the key is quoted, not copied whole


def test_the_numbers_of_a_font_still_are():
    assert mk.parse_key("=999").number == 999
    assert mk.parse_key("=-1000000").number == -1_000_000
    assert mk.parse_key("=H*1.5").operand == 1.5
    assert mk.parse_key("=H+1000000").operand == 1_000_000
    for refused in ("=1000001", "=H+1000001", "=H/0." + "0" * 400 + "1"):
        assert mk.key_problem(refused), refused


# --- the calculation, on a table --------------------------------------------------------------


@pytest.mark.parametrize("key", list(TRAPS.values()), ids=list(TRAPS))
def test_a_trapped_key_is_a_problem_of_its_glyph(key):
    report = report_of(data_with({"zz": keyed({"width": key})}))
    found = problems_of(report, "zz")
    assert [(p["side"], p["key"]) for p in found] == [("width", key)] * len(found) and found
    assert "I" in report.changes  # the others are calculated


def test_a_result_beyond_is_a_problem():
    # A finite operand, a result beyond: 300 × 10,000 = 3,000,000 units.
    report = report_of(data_with({"zz": keyed({"width": "=I*10000"})}))
    assert all("beyond 1,000,000 units" in p["text"] for p in problems_of(report, "zz"))
    assert problems_of(report, "zz") and "I" in report.changes


def test_a_long_chain_is_named_not_followed_to_the_end():
    report = report_of(data_with(chain(700)))
    found = problems_of(report, "c0000")
    assert found and all(p["text"].startswith(mk.CHAIN_TOO_LONG) for p in found)
    assert "from c0000" in found[0]["text"]
    assert "I" in report.changes


def test_a_short_chain_is_calculated():
    assert mk.MAX_CHAIN == 100
    report = report_of(data_with(chain(50)))
    assert not [p for p in report.problems if p["glyph"].startswith("c0")]


def test_a_drawing_beyond_is_not_measured():
    far = keyed({"width": "=600"}, ink=(0, 100), width=1e12)
    endless = {"layers": {"light": {"ink": [0, 100], "width": float("inf")},
                          "bold": {"ink": [0, 100], "width": float("inf")}}}
    report = report_of(data_with({
        "far": far,
        "endless": endless,
        "afterFar": keyed({"left": "=far"}),
        "afterEndless": keyed({"width": "=endless"}),
    }))
    assert all("too far to be measured" in p["text"] for p in problems_of(report, "far"))
    assert problems_of(report, "far") and problems_of(report, "afterFar")
    assert all("beyond" in p["text"] for p in problems_of(report, "afterEndless"))
    assert problems_of(report, "afterEndless")
    assert "far" not in report.changes and "afterEndless" not in report.changes
    json.dumps(report.as_json(), allow_nan=False)  # nothing that is not a number
    assert "I" in report.changes


def test_whatever_stops_one_glyph_is_its_problem():
    class Broken(Table):
        async def measure(self, name, location):
            if name == "boom":
                raise RuntimeError("a glyph Hive cannot read")
            return await super().measure(name, location)

    data = data_with({"boom": keyed({"width": "=400"}), "afterBoom": keyed({"left": "=boom"})})
    report = asyncio.run(mk.build_report(Broken(data), sorted(data["glyphs"])))
    found = problems_of(report, "boom")
    assert found and found[0]["text"] == "boom cannot be calculated (RuntimeError)"
    assert found[0]["side"] == "width" and found[0]["key"] == "=400"
    assert problems_of(report, "afterBoom")
    assert "I" in report.changes


# --- the routes -----------------------------------------------------------------------------


def make_hive(tmp_path, data):
    from fontra_hive.access import DevDirectory
    from fontra_hive.gitstore import GitRepoStore, Signature
    from fontra_hive.projectmanager import DevHiveProjectManager
    from test_metrics_keys import write_package

    users = {
        "users": {"jeremie": {"name": "Jérémie Hornus"}, "mei": {"name": "Mei Chen"},
                  "rita": {"name": "Rita Reviewer"}},
        "organizations": {"uplustype": {"name": "U+Type", "members": {"jeremie": "owner"},
                                        "base_role": "designer"}},
        "projects": {"Metrics": {"owner": "uplustype",
                                 "collaborators": {"mei": "manager", "rita": "reviewer"}}},
    }
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Metrics.git")
    store.import_directory(write_package(tmp_path / "p.fontra", data), message="Import",
                           author=Signature("Import", "import@example.com"))
    store.close()
    path = tmp_path / "hive-dev-users.json"
    path.write_text(json.dumps(users), encoding="utf-8")
    return DevHiveProjectManager(root, directory=DevDirectory(path), commitDelay=60.0)


def request(user, method="GET", **query):
    from fontra_hive.projectmanager import DEV_USER_COOKIE

    return types.SimpleNamespace(match_info={"name": "Metrics"}, query=query,
                                 cookies={DEV_USER_COOKIE: user}, headers={},
                                 host="localhost:8000", method=method)


@pytest.mark.parametrize(
    "extra, glyph",
    [({"zz": keyed({"width": key})}, "zz") for key in TRAPS.values()] + [(chain(700), "c0000")],
    ids=list(TRAPS) + ["chain"],
)
def test_the_four_keys_of_the_audit_give_200(tmp_path, extra, glyph):
    pytest.importorskip("fontra")
    manager = make_hive(tmp_path, data_with(extra))

    async def go():
        got = await manager.metricsHandler(request("rita"))
        updated = await manager.metricsUpdateHandler(request("mei", method="POST"))
        await manager.aclose()
        return got, updated

    got, updated = asyncio.run(go())
    assert got.status == 200 and updated.status == 200
    body = json.loads(got.body)
    assert any(p["glyph"] == glyph for p in body["problems"])  # the glyph is named
    assert "I" in {g["glyph"] for g in body["outOfSync"]}  # the others are calculated
    done = json.loads(updated.body)
    assert done["changed"] is True and done["glyphs"] >= 1
    assert "Hive cannot apply" in done["result"]
