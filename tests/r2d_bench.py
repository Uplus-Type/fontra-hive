"""A bench for the tests of the R2d audit fixes (test_audit_r2d*_*.py): the
CJK project of test_partial_merge.py with branch "cjk" made by Ana, calls of
the routes as a person, what references reach, and a glyph whose components
nest twice at each level. Taken from the audit's proofs
(fontra-hive-docs/Claude outputs/audit-r2d/test_audit_r2d.py), which stay
there as they were."""

from __future__ import annotations

from conftest import run  # noqa: F401  (for the tests' convenience)
from fontra_hive import merge
from fontra_hive.projectmanager import glyphPath
from r2c_bench import body, make_manager, request, store_of
from test_partial_merge import LIGHT, USERS, branch_work, cjk_files, main_work

dump = merge._dump_json


def cjk_project(base, n=2000, users=USERS, work=True):
    """The CJK font of test_partial_merge.py in ``base``: branch "cjk" made by
    Ana, with the branch's work and main's own (as their fixture)."""
    base.mkdir(parents=True, exist_ok=True)
    folder = base / "cjk.fontra"
    for path, data in cjk_files(n).items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(data)
    manager = make_manager(base, folder, users=users)
    store = store_of(manager)
    try:
        store.create_branch("cjk", store.head())
        store.set_branch_info("cjk", {"createdBy": "ana", "createdByName": "Ana López"})
        if work:
            branch_work(store, n)
            main_work(store)
    finally:
        store.close()
    return manager


async def call(handler, who="mei", method="GET", body_=None, match=None, **query):
    req = request("Mutator", who, method=method, body=body_, **query)
    if match:
        req.match_info.update(match)
    return await body(await handler(req))


def reachable(store) -> set[str]:
    """Every commit some reference reaches (branches, tags peeled, refs/hive/*)."""
    from dulwich.objects import Tag

    heads = []
    for ref in store.repo.refs.allkeys():
        if ref == b"HEAD":
            continue
        try:
            obj = store.repo[store.repo.refs[ref]]
        except KeyError:
            continue
        while isinstance(obj, Tag):
            obj = store.repo[obj.object[1]]
        heads.append(obj.id)
    return {e.commit.id.decode() for e in store.repo.get_walker(include=heads)}


def only_on(store, branch, other) -> list[str]:
    a, b = store.head(branch).encode(), store.head(other).encode()
    return [e.commit.id.decode() for e in store.repo.get_walker(include=[a], exclude=[b])]


# --- components nested twice at each level ----------------------------------------------


def bomb(k: int) -> str:
    return f"bomb{k:02d}"


TRANSFORM = {
    "translateX": 0, "translateY": 0, "rotation": 0, "scaleX": 1, "scaleY": 1,
    "skewX": 0, "skewY": 0, "tCenterX": 0, "tCenterY": 0,
}


def square(x=0, y=0, size=10):
    return {
        "points": [
            {"x": x, "y": y},
            {"x": x + size, "y": y},
            {"x": x + size, "y": y + size},
            {"x": x, "y": y + size},
        ],
        "isClosed": True,
    }


def bomb_files(depth: int) -> dict[str, bytes]:
    """bomb00 uses bomb01 twice, which uses bomb02 twice… bomb<depth> is a
    square: 2^(depth-k) squares under bomb<k>. Ordinary glyphs, as any
    designer makes them in the editor (one source)."""
    files = {}
    for k in range(depth):
        components = [
            {"name": bomb(k + 1), "transformation": dict(TRANSFORM, translateX=dx), "location": {}}
            for dx in (0, 1)
        ]
        files[glyphPath(bomb(k))] = dump(
            {
                "name": bomb(k),
                "sources": [{"name": "Light", "layerName": LIGHT, "locationBase": LIGHT}],
                "layers": {LIGHT: {"glyph": {"xAdvance": 500, "components": components}}},
            }
        )
    files[glyphPath(bomb(depth))] = dump(
        {
            "name": bomb(depth),
            "sources": [{"name": "Light", "layerName": LIGHT, "locationBase": LIGHT}],
            "layers": {
                LIGHT: {"glyph": {"xAdvance": 500, "path": {"contours": [square()]}}}
            },
        }
    )
    return files
