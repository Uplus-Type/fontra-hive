"""The server's side of drawing a past version (R2d, correctifs 1): the
routes font-axes and glyph-outline (versionglyph.py), on the generated font
of tests/varcomponents.py. What they draw is compared with Fontra's editor
in test_version_drawing_js.py; here, with Fontra's own instancer reading
the same version from a .fontra folder."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from aiohttp import web

import varcomponents as vc
from conftest import run
from fontra.backends.fontra import FontraBackend
from fontra.core.instancer import FontInstancer
from fontra_hive import versionglyph
from fontra_hive.gitstore import GitRepoStore, Signature
from fontra_hive.projectmanager import DevHiveProjectManager

ME = Signature("Jérémie", "j@example.com")


def fake_request(project, **query):
    return SimpleNamespace(match_info={"name": project}, query=query)


@pytest.fixture
def project(tmp_path):
    """A project whose first commit is the past version, the second now."""
    root = tmp_path / "repos"
    root.mkdir()
    now = vc.now()
    store = GitRepoStore.create(root / "VarComponents.git")
    store.import_directory(
        vc.write(vc.past(now), tmp_path / "past.fontra"), message="Import", author=ME
    )
    past = store.head("main")
    store.commit(
        {path: text.encode() for path, text in vc.files(now).items()},
        message="Now",
        author=ME,
    )
    head = store.head("main")
    store.close()
    return SimpleNamespace(
        manager=DevHiveProjectManager(root),
        past=past,
        head=head,
        pastDir=tmp_path / "past.fontra",
    )


def fontra_outline(fontDir, glyphName, location):
    """Fontra's own instancer on the .fontra folder: the reference."""

    async def go():
        fontInstancer = FontInstancer(FontraBackend(path=fontDir))
        instancer = await fontInstancer.getGlyphInstancer(glyphName, True)
        decomposed = await instancer.instantiate(location).decomposed()
        return decomposed.path.unpackedContours()

    return asyncio.run(go())


def test_the_committed_font_is_the_generators():
    """tests/data/VarComponents.fontra is what tests/varcomponents.py writes."""
    for relative, text in vc.files(vc.now()).items():
        assert (vc.FONT_DIR / relative).read_text(encoding="utf-8") == text
    assert sorted(p.name for p in (vc.FONT_DIR / "glyphs").iterdir()) == [
        "bar.json",
        "hook.json",
        "stem.json",
        "t.json",
    ]


def test_font_axes_at_a_version(project):
    async def go():
        response = await project.manager.fontAxesHandler(
            fake_request("VarComponents", ref=project.past)
        )
        data = json.loads(response.body)
        assert data["sources"]["bold"]["location"] == {"weight": 180}
        assert data["axes"]["axes"][0]["mapping"] == [[100, 20], [400, 80], [900, 200]]
        now = json.loads(
            (await project.manager.fontAxesHandler(fake_request("VarComponents"))).body
        )
        assert now["sources"]["bold"]["location"] == {"weight": 200}
        with pytest.raises(web.HTTPNotFound):
            await project.manager.fontAxesHandler(
                fake_request("VarComponents", ref="nope")
            )

    run(go())


def test_glyph_outline_is_fontras_instance_of_the_version(project):
    async def go():
        for location in ({"weight": 80}, {"weight": 140}, {"weight": 180}):
            response = await project.manager.glyphOutlineHandler(
                fake_request(
                    "VarComponents",
                    glyph="t",
                    ref=project.past,
                    location=json.dumps(location),
                )
            )
            data = json.loads(response.body)
            expected = await asyncio.to_thread(fontra_outline, project.pastDir, "t", location)
            assert data["contours"] == json.loads(json.dumps(expected))
            assert data["missing"] == [] and data["errors"] == []
        # Now differs from the past (the bar is thicker).
        response = await project.manager.glyphOutlineHandler(
            fake_request("VarComponents", glyph="t", location=json.dumps({"weight": 140}))
        )
        assert json.loads(response.body)["contours"] != data["contours"]

    run(go())


def test_glyph_outline_of_a_layer_as_it_is(project):
    async def go():
        response = await project.manager.glyphOutlineHandler(
            fake_request("VarComponents", glyph="t", ref=project.past, layer="bold")
        )
        data = json.loads(response.body)
        assert data["layerName"] == "bold" and data["sourceName"] == "Bold"
        # The layer as it is, its components at its source's position (180
        # in that version): the same as the instance there.
        expected = await asyncio.to_thread(
            fontra_outline, project.pastDir, "t", {"weight": 180}
        )
        got = [[(p["x"], p["y"]) for p in c["points"]] for c in data["contours"]]
        want = [[(p["x"], p["y"]) for p in c["points"]] for c in expected]
        _close(got, want)
        # A layer the version does not have: interpolated at the position.
        response = await project.manager.glyphOutlineHandler(
            fake_request(
                "VarComponents",
                glyph="t",
                ref=project.past,
                layer="bold-italic",
                location=json.dumps({"weight": 80}),
            )
        )
        assert json.loads(response.body)["layerName"] is None

    run(go())


def _close(got, want, tolerance=1e-6):
    assert len(got) == len(want)
    for a, b in zip(got, want):
        assert len(a) == len(b)
        for (xa, ya), (xb, yb) in zip(a, b):
            assert abs(xa - xb) <= tolerance and abs(ya - yb) <= tolerance
    return True


def test_glyph_outline_says_what_is_missing(project, tmp_path):
    store = GitRepoStore.open(project.manager.rootPath / "VarComponents.git")
    try:
        store.commit(
            {"glyphs/hook.json": None},
            message="Delete hook",
            author=ME,
        )
        sha = store.head("main")
        data = versionglyph.glyph_outline(store, sha, "t", None, {"weight": 80})
        assert data["missing"] == ["hook"]
        assert any("hook" in error for error in data["errors"])
        assert versionglyph.glyph_outline(store, sha, "hook") is None
    finally:
        store.close()


def test_glyph_outline_refusals(project):
    async def go():
        with pytest.raises(web.HTTPNotFound):
            await project.manager.glyphOutlineHandler(
                fake_request("VarComponents", glyph="nothing", ref=project.past)
            )
        with pytest.raises(web.HTTPNotFound):
            await project.manager.glyphOutlineHandler(fake_request("VarComponents"))
        for bad in ("[1]", '{"weight": "x"}', '{"weight": true}', "{"):
            with pytest.raises(web.HTTPUnprocessableEntity):
                await project.manager.glyphOutlineHandler(
                    fake_request("VarComponents", glyph="t", location=bad)
                )

    run(go())
