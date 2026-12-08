"""G3 session 2, audit G2-V1: *Update metrics* computes again when a file it
**read** moved during its calculation (the glyphs the keys follow, their
components, ``font-data.json``), not only a file it writes; and is committed
on top as computed when what moved is a glyph it did not read, or only what
it does not read of a file (the custom data of a reference: someone sets a
status on ``n`` while it runs)."""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from final_g2_bench import (  # noqa: E402
    FONT_DATA,
    LIGHT,
    ME,
    advance_in,
    call,
    connection,
    edit_custom_data,
    git_file,
    make_hive,
    open_font,
    request,
    run,
    slowed_compute,
)
from fontra_hive import metricskeys as mk  # noqa: E402
from fontra_hive.backend_git import untouched  # noqa: E402
from fontra_hive.gitstore import GitRepoStore  # noqa: E402
from fontra_hive.projectmanager import glyphPath  # noqa: E402
from test_metrics_keys import CASES, glyph_file, write_package  # noqa: E402


def store_of(hive):
    return GitRepoStore.open(hive.root / "Metrics.git")


def h_with_sidebearings(lsb):
    data = {
        "layers": {
            "light": {"ink": [lsb, 600 - lsb], "width": 600},
            "bold": dict(CASES["glyphs"]["H"]["layers"]["bold"]),
        }
    }
    return glyph_file("H", data, CASES["sources"])


def commit_on_main(store, path, transform, message):
    head = store.head("main")
    data = transform(store.read_file(head, path))
    store.commit({path: data}, branch="main", message=message, author=ME, expected_head=head)


def commit_h(store):
    head = store.head("main")
    store.commit(
        {glyphPath("H"): h_with_sidebearings(100)},
        branch="main",
        message="H: sidebearings",
        author=ME,
        expected_head=head,
    )


def custom_key(name):
    def transform(data):
        glyph = json.loads(data)
        glyph.setdefault("customData", {})["com.example.other"] = 1
        return (json.dumps(glyph, indent=0) + "\n").encode()

    return lambda store: commit_on_main(store, glyphPath(name), transform, f"{name}: custom data")


def wider(name, by=50, layer=LIGHT):
    def transform(data):
        glyph = json.loads(data)
        glyph["layers"][layer]["glyph"]["xAdvance"] += by
        return (json.dumps(glyph, indent=0) + "\n").encode()

    return lambda store: commit_on_main(store, glyphPath(name), transform, f"Wider {name}")


def font_data(change):
    def transform(data):
        font = json.loads(data)
        change(font)
        return (json.dumps(font, indent=0) + "\n").encode()

    return lambda store: commit_on_main(store, FONT_DATA, transform, "Font data")


def font_note(font):
    font.setdefault("customData", {})["com.example.other"] = 1


def renamed_source(font):
    font["sources"]["light"]["name"] = "Lighter"


async def out_of_sync(hive):
    status, body = await call(hive.manager.metricsHandler(request("jeremie")))
    answer = json.loads(body) if status == 200 else {}
    return {e.get("glyph") for e in answer.get("outOfSync") or [] if isinstance(e, dict)}


def update_metrics_while(tmp_path, monkeypatch, during, *, openFont=False):
    """*Update metrics* of the whole font; during its calculation,
    ``during(store)`` commits to ``main`` (or, ``openFont``, Mei edits the
    open font: ``during`` is then a coroutine on the font handler)."""
    hive = make_hive(tmp_path, write_package(tmp_path / "package.fontra"))
    entered, release, calls = slowed_compute(monkeypatch)

    async def go():
        fontHandler = None
        if openFont:
            fontHandler, _, _ = await open_font(hive)
        task = asyncio.ensure_future(
            call(hive.manager.metricsUpdateHandler(request("jeremie", method="POST")))
        )
        for _ in range(2000):
            if entered.is_set():
                break
            await asyncio.sleep(0.005)
        if openFont:
            await during(fontHandler)
        elif during is not None:
            store = store_of(hive)
            try:
                during(store)
            finally:
                store.close()
        release.set()
        status, _ = await task
        computations = calls["n"]
        listed = await out_of_sync(hive)
        found = {
            "status": status,
            "computations": computations,
            "I": advance_in(git_file(hive, glyphPath("I"))),
            "out_of_sync": sorted(x for x in listed if x),
        }
        await hive.manager.aclose()
        return found

    return run(go())


def test_a_reference_changed_during_the_calculation_is_computed_again(tmp_path, monkeypatch):
    found = update_metrics_while(tmp_path, monkeypatch, commit_h)
    assert found["status"] == 200
    assert found["computations"] == 2
    assert found["I"] == 300  # on the new H
    assert "I" not in found["out_of_sync"]


def test_a_component_of_a_measured_glyph_changed_is_computed_again(tmp_path, monkeypatch):
    # Hdot is drawn from H and dot: its measure reads dot.
    found = update_metrics_while(tmp_path, monkeypatch, wider("dot"))
    assert found["status"] == 200 and found["computations"] == 2


def test_the_sources_changed_is_computed_again(tmp_path, monkeypatch):
    found = update_metrics_while(tmp_path, monkeypatch, font_data(renamed_source))
    assert found["status"] == 200 and found["computations"] == 2


def test_font_data_changed_elsewhere_does_not_compute_again(tmp_path, monkeypatch):
    found = update_metrics_while(tmp_path, monkeypatch, font_data(font_note))
    assert found["status"] == 200 and found["computations"] == 1


def test_the_custom_data_of_a_reference_does_not_compute_again(tmp_path, monkeypatch):
    # H's custom data (a status, a note): nothing Update metrics read of H.
    found = update_metrics_while(tmp_path, monkeypatch, custom_key("H"))
    assert found["status"] == 200 and found["computations"] == 1
    assert found["I"] == 240


def test_a_glyph_it_did_not_read_does_not_compute_again(tmp_path, monkeypatch):
    # X and Y follow each other: their keys cannot be applied, nothing is
    # calculated from them, so X is not read.
    found = update_metrics_while(tmp_path, monkeypatch, custom_key("X"))
    assert found["status"] == 200 and found["computations"] == 1
    assert found["I"] == 240


def test_the_reference_edited_in_the_open_font_is_computed_again(tmp_path, monkeypatch):
    """Through the open font's backend (``commit_on_top``): Mei's edit of H
    (its advance), pending, is committed first; it changed what the gesture
    read."""

    async def during(fontHandler):
        await edit_advance(fontHandler, "H", "mei", 650)

    found = update_metrics_while(tmp_path, monkeypatch, during, openFont=True)
    assert found["status"] == 200 and found["computations"] == 2


def test_a_status_set_in_the_open_font_on_a_reference_does_not_compute_again(
    tmp_path, monkeypatch
):
    async def during(fontHandler):
        await edit_custom_data(fontHandler, "H", "mei", 3)

    found = update_metrics_while(tmp_path, monkeypatch, during, openFont=True)
    assert found["status"] == 200 and found["computations"] == 1


async def edit_advance(fontHandler, glyph, user, value):
    """An edit of the advance of the light layer of ``glyph``, as the editor
    sends it."""
    who = connection(user)
    await fontHandler.getGlyph(glyph, connection=who)
    await fontHandler.editFinal(
        {"p": ["glyphs", glyph, "layers", LIGHT, "glyph"], "f": "=", "a": ["xAdvance", value]},
        {},
        "edit",
        False,
        connection=who,
    )


def test_for_metrics():
    glyph = {
        "name": "H",
        "sources": [{"name": "Light", "layerName": "light", "customData": {"x": 1, mk.METRICS_KEYS: {"left": "=n"}}}],
        "layers": {"light": {"glyph": {"xAdvance": 600}, "customData": {"y": 2}}},
        "customData": {"status": 1},
    }
    other = json.loads(json.dumps(glyph))
    other["customData"]["status"] = 2
    other["layers"]["light"]["customData"]["y"] = 3
    other["sources"][0]["customData"]["x"] = 4
    a, b = (json.dumps(g).encode() for g in (glyph, other))
    assert mk.ReadFiles.alike(glyphPath("H"), a, b)
    other["sources"][0]["customData"][mk.METRICS_KEYS] = {"left": "=o"}
    assert not mk.ReadFiles.alike(glyphPath("H"), a, json.dumps(other).encode())
    other = json.loads(a)
    other["layers"]["light"]["glyph"]["xAdvance"] = 601
    assert not mk.ReadFiles.alike(glyphPath("H"), a, json.dumps(other).encode())
    assert not mk.ReadFiles.alike(glyphPath("H"), a, None)


def test_the_reads_of_a_report(tmp_path):
    package = write_package(tmp_path / "package.fontra")
    store = GitRepoStore.create(tmp_path / "r.git")
    try:
        store.import_directory(package, message="Import", author=ME)
        head = store.head("main")
        report, provider = mk.compute(store, head)
        reads = provider.read_paths(report)
    finally:
        store.close()
    assert FONT_DATA in reads
    for name in ("H", "I", "n", "u", "E", "Eogonek", "dot", "Hdot"):
        assert glyphPath(name) in reads, name
    for name in ("X", "Y", "Z", "U1"):  # keys that cannot be applied
        assert glyphPath(name) not in reads, name


def test_untouched_with_reads(tmp_path):
    package = write_package(tmp_path / "package.fontra")
    store = GitRepoStore.create(tmp_path / "r.git")
    try:
        store.import_directory(package, message="Import", author=ME)
        before = store.head("main")
        commit_h(store)
        after = store.head("main")
        I = {glyphPath("I"): b"x"}
        assert untouched(store, before, after, I)
        assert not untouched(store, before, after, I, {glyphPath("H")})
        assert not untouched(store, before, after, I, mk.ReadFiles({glyphPath("H")}))
        assert untouched(store, before, after, I, {glyphPath("n")})
        custom_key("H")(store)
        last = store.head("main")
        assert untouched(store, after, last, I, mk.ReadFiles({glyphPath("H")}))
        assert not untouched(store, after, last, I, {glyphPath("H")})
    finally:
        store.close()
