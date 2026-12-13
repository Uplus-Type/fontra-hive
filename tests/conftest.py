import asyncio
import pathlib
import shutil

import pytest

DATA_DIR = pathlib.Path(__file__).parent / "data"
FIXTURE = DATA_DIR / "MutatorSansLocationBase.fontra"


@pytest.fixture
def fixture_fontra(tmp_path) -> pathlib.Path:
    """A private copy of the .fontra test package."""
    dest = tmp_path / "source.fontra"
    shutil.copytree(FIXTURE, dest)
    return dest


def run(coro):
    """Run a coroutine in a fresh event loop (no pytest-asyncio needed)."""
    return asyncio.run(coro)


def files_of(folder: pathlib.Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and not p.name.startswith(".")
    }


@pytest.fixture
def fontra_without_axes(tmp_path, fixture_fontra):
    """MutatorSans with every axis dropped: a single source, no axis."""
    pytest.importorskip("fontra")
    from fontra.backends import getFileSystemBackend
    from fontra.workflow.workflow import Workflow

    async def reduce():
        source = fixture_fontra.resolve()
        backend = getFileSystemBackend(source)
        names = [axis.name for axis in (await backend.getAxes()).axes]
        steps = [
            dict(filter="subset-axes", dropAxisNames=names),
            dict(output="fontra-write", destination="plain.fontra"),
        ]
        workflow = Workflow(config=dict(steps=steps), parentDir=source.parent)
        async with workflow.endPoints(backend) as endPoints:
            for output in endPoints.outputs:
                await output.process(tmp_path / "reduced", continueOnError=False)

    (tmp_path / "reduced").mkdir()
    run(reduce())
    return tmp_path / "reduced" / "plain.fontra"


def as_imported(package) -> pathlib.Path:
    """A package as Hive's import makes it now (lot g3-s5): with the option
    GlyphsApp-compatible set, as the import that makes a project sets it (on
    with the Glyphs source of a .glyphs, off otherwise). Since lot g3-s5b a
    project that keeps none gets no commit for it either (the rule of the
    fallback reads it): the benches keep the pose because they imitate a
    project made by the import. A package of ``tests/data`` is never
    written: a copy is made aside."""
    import tempfile

    from fontra_hive import glyphscompat

    package = pathlib.Path(package)
    if DATA_DIR.resolve() in package.resolve().parents:
        copy = pathlib.Path(tempfile.mkdtemp(prefix="as-imported-")) / package.name
        shutil.copytree(package, copy)
        package = copy
    glyphscompat.stamp_package(package, glyphscompat.package_on(package))
    return package


def set_glyphsapp_compatible(repo, on: bool, branch: str = "main") -> str:
    """Turn the option GlyphsApp-compatible on or off at the head of a
    branch of a project's repository, as Project settings does (lot g3-s5):
    for the tests of G3 that suppose it (and those of g3-s5). The new head."""
    from fontra_hive import glyphscompat
    from fontra_hive.gitstore import GitRepoStore, Signature

    store = GitRepoStore.open(pathlib.Path(repo))
    try:
        head = store.head(branch)
        data = store.read_file(head, glyphscompat.FONT_DATA)
        return store.commit(
            {glyphscompat.FONT_DATA: glyphscompat.font_data_with(data, on)},
            branch=branch,
            message=f"GlyphsApp-compatible: {glyphscompat.words(on)}",
            author=Signature("Admin", "admin@example.com"),
            expected_head=head,
        )
    finally:
        store.close()
