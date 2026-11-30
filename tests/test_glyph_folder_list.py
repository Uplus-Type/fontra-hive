"""The list of a commit's glyphs/ folder, read once per tree and kept
(R2d, correctifs 2): the routes glyph and glyph-outline find a file of a
large font without parsing the folder again (60 ms a glyph on 63,000
glyphs: the merge dialog's grid came at 16 glyphs a second)."""

import json
from types import SimpleNamespace

import pytest
from aiohttp import web

from conftest import run
from fontra_hive import gitstore, versionglyph
from fontra_hive.gitstore import GitRepoStore, Signature
from fontra_hive.projectmanager import DevHiveProjectManager
from fontra_hive.sizedcache import SizedCache

ME = Signature("Jérémie", "j@example.com")
GLYPHS = 3000

FONT_DATA = {
    "axes": {"axes": []},
    "sources": {"regular": {"name": "Regular", "location": {}}},
}


def square(size):
    return {
        "contours": [
            {
                "points": [
                    {"x": 0, "y": 0},
                    {"x": size, "y": 0},
                    {"x": size, "y": size},
                    {"x": 0, "y": size},
                ],
                "isClosed": True,
            }
        ]
    }


def glyph(name, size=100, components=()):
    return {
        "name": name,
        "sources": [{"name": "Regular", "layerName": "regular", "locationBase": "regular"}],
        "layers": {
            "regular": {
                "glyph": {
                    "path": square(size),
                    "components": [{"name": c} for c in components],
                    "xAdvance": 500,
                }
            }
        },
    }


def name_of(i):
    return f"g{i:04d}"


def encode(data):
    return json.dumps(data, indent=0).encode()


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A font of 3,000 glyphs (one, ``c``, made of two others), then a
    commit that changes g0001 and deletes g0002."""
    # A cache of its own, and a spy on the reading of a folder.
    monkeypatch.setattr(gitstore, "FOLDER_LISTS", SizedCache(64 * 1024 * 1024, 64))
    reads = []
    original = GitRepoStore._read_folder

    def spy(self, tree_sha):
        reads.append(tree_sha)
        return original(self, tree_sha)

    monkeypatch.setattr(GitRepoStore, "_read_folder", spy)

    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Big.git")
    files = {"font-data.json": encode(FONT_DATA)}
    for i in range(GLYPHS):
        files[f"glyphs/{name_of(i)}.json"] = encode(glyph(name_of(i), 100 + i % 50))
    files["glyphs/c.json"] = encode(glyph("c", 10, components=("g0001", "g0003")))
    store.commit(files, message="Import", author=ME)
    first = store.head("main")
    store.commit(
        {"glyphs/g0001.json": encode(glyph("g0001", 999)), "glyphs/g0002.json": None},
        message="Change g0001, delete g0002",
        author=ME,
    )
    second = store.head("main")
    store.close()
    reads.clear()
    return SimpleNamespace(
        manager=DevHiveProjectManager(root),
        root=root,
        first=first,
        second=second,
        reads=reads,
    )


def request(**query):
    return SimpleNamespace(match_info={"name": "Big"}, query=query)


def size_of(data):
    return data["layers"]["regular"]["glyph"]["path"]["contours"][0]["points"][1]["x"]


def test_the_glyph_route_reads_the_folder_once_per_commit(project):
    async def go():
        for i in range(0, GLYPHS, 10):
            response = await project.manager.glyphHandler(
                request(glyph=name_of(i), ref=project.first)
            )
            assert size_of(json.loads(response.body)) == 100 + i % 50
        assert len(project.reads) == 1
        # Asked again: the same list.
        await project.manager.glyphHandler(request(glyph="g0007", ref=project.first))
        assert len(project.reads) == 1

    run(go())


def test_another_commit_does_not_borrow_the_list_of_another(project):
    async def go():
        async def size(ref, name):
            response = await project.manager.glyphHandler(request(glyph=name, ref=ref))
            return size_of(json.loads(response.body))

        assert await size(project.first, "g0001") == 101
        assert await size(project.first, "g0002") == 102
        # The other commit: its own list, its own g0001, no g0002.
        assert await size(project.second, "g0001") == 999
        assert await size("main", "g0001") == 999
        with pytest.raises(web.HTTPNotFound):
            await project.manager.glyphHandler(request(glyph="g0002", ref=project.second))
        # And the first one still has its own.
        assert await size(project.first, "g0001") == 101
        assert await size(project.first, "g0002") == 102
        assert len(project.reads) == 2
        assert len(set(project.reads)) == 2

    run(go())


def test_glyph_outline_reads_the_folder_once_for_the_glyph_and_its_components(project):
    async def go():
        for ref in (project.first, project.first):
            response = await project.manager.glyphOutlineHandler(request(glyph="c", ref=ref))
            data = json.loads(response.body)
            # c, g0001 and g0003 decomposed: three squares.
            assert len(data["contours"]) == 3
            assert data["missing"] == []
        assert len(project.reads) == 1
        # At the second commit, g0001 is the large one.
        response = await project.manager.glyphOutlineHandler(
            request(glyph="c", ref=project.second)
        )
        xs = [max(p["x"] for p in c["points"]) for c in json.loads(response.body)["contours"]]
        assert 999 in xs and 101 not in xs
        assert len(project.reads) == 2

    run(go())


def test_file_sha_and_read_file_through_the_list(project):
    store = GitRepoStore.open(project.root / "Big.git")
    try:
        sha = store.file_sha(project.first, "glyphs/g0005.json")
        assert sha is not None
        assert store.read_blob(sha) == store.read_file(project.first, "glyphs/g0005.json")
        assert store.file_sha(project.second, "glyphs/g0002.json") is None
        with pytest.raises(KeyError):
            store.read_file(project.second, "glyphs/g0002.json")
        # Beyond glyphs/ (or deeper in it), as before.
        assert json.loads(store.read_file(project.first, "font-data.json")) == FONT_DATA
        assert store.file_sha(project.first, "glyphs/a/b.json") is None
        assert store.file_sha(project.first, "nothing.json") is None
        # The history's own lookups (versionglyph's reader) share the list.
        reader = versionglyph.VersionReader(store, project.first)
        assert run(reader.getGlyph("g0010")).name == "g0010"
        assert len(project.reads) == 2  # first and second commits
    finally:
        store.close()


def test_the_lists_are_kept_in_a_bounded_cache(project):
    cache = gitstore.FOLDER_LISTS
    store = GitRepoStore.open(project.root / "Big.git")
    try:
        store.file_sha(project.first, "glyphs/g0001.json")
        store.file_sha(project.second, "glyphs/g0001.json")
    finally:
        store.close()
    assert len(cache) == 2
    assert 0 < cache.size <= cache.maxBytes
    # A cache too small for one list keeps none, and still answers.
    small = SizedCache(1000, 64)
    gitstore.FOLDER_LISTS = small
    store = GitRepoStore.open(project.root / "Big.git")
    try:
        assert store.file_sha(project.first, "glyphs/g0001.json") is not None
        assert store.file_sha(project.first, "glyphs/g0001.json") is not None
    finally:
        store.close()
    assert len(small) == 0
    assert len(project.reads) == 4
