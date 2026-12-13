"""The bench of the final verification of G2 (8 Dec 2026), for the tests of
its fixes (``test_final_g2_*.py``): a project ``Metrics`` on a development
manager, people with their roles, an open font whose poll sleeps, the
routes called as functions, and a ticker that measures how long the event
loop goes without running."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import pathlib
import resource
import sys
import threading
import time
import types

import pytest

pytest.importorskip("fontra")

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from aiohttp import web  # noqa: E402

from conftest import as_imported, run  # noqa: E402
from fontra_hive import metricskeys as mk  # noqa: E402
from fontra_hive.access import DevDirectory, token_for  # noqa: E402
from fontra_hive.gitstore import GitRepoStore, Signature  # noqa: E402
from fontra_hive.projectmanager import (  # noqa: E402
    DEV_USER_COOKIE,
    DevHiveProjectManager,
    glyphPath,
)
from test_metrics_keys import CASES, write_package  # noqa: E402

__all__ = ["run", "glyphPath", "write_package"]

ME = Signature("Import", "import@example.com")
MEI = Signature("Mei Chen", "mei@example.com")
FABIO = Signature("Fabio Rossi", "fabio@example.com")
LIGHT = "light/foreground"
GLYPH_INFO = "glyph-info.csv"
FONT_DATA = "font-data.json"

USERS = {
    "users": {
        "jeremie": {"name": "Jérémie Hornus"},
        "fabio": {"name": "Fabio Rossi"},
        "mei": {"name": "Mei Chen"},
        "rita": {"name": "Rita Reviewer"},
        "olga": {"name": "Olga Observer"},
    },
    "organizations": {
        "uplustype": {
            "name": "U+Type",
            "members": {"jeremie": "owner", "fabio": "member"},
            "base_role": "designer",
        }
    },
    "projects": {
        "Metrics": {
            "owner": "uplustype",
            "collaborators": {"mei": "manager", "rita": "reviewer", "olga": "reviewer"},
        },
    },
}


# --------------------------------------------------------------------------------------
# The bench
# --------------------------------------------------------------------------------------


def measure(name, **values):
    """What a test measured, printed (``pytest -s``)."""
    print("MEASURE", json.dumps({"test": name, **values}, ensure_ascii=False, default=str))


def make_hive(tmp_path, package, commitDelay=60.0, before=None):
    root = tmp_path / "repos"
    root.mkdir()
    store = GitRepoStore.create(root / "Metrics.git")
    store.import_directory(as_imported(package), message="Import", author=ME)
    head = store.head("main")
    extra = before(store, head) if before else None
    store.close()
    users = tmp_path / "hive-dev-users.json"
    users.write_text(json.dumps(USERS), encoding="utf-8")
    manager = DevHiveProjectManager(root, directory=DevDirectory(users), commitDelay=commitDelay)
    return types.SimpleNamespace(root=root, manager=manager, head=head, extra=extra)


def request(user, method="GET", body_=None, **query):
    """A request of ``user`` to a route of the project ``Metrics``;
    ``body_``: its JSON body."""

    async def json_():
        if body_ is None:
            raise ValueError("no body")
        return body_

    return types.SimpleNamespace(
        match_info={"name": "Metrics"},
        query=query,
        cookies={DEV_USER_COOKIE: user} if user else {},
        headers={},
        host="localhost:8000",
        method=method,
        json=json_,
    )


def connection(user):
    async def externalChange(change, isLiveChange):
        pass

    async def messageFromServer(*a):
        pass

    return types.SimpleNamespace(
        authorizationToken=token_for(user),
        clientUUID=f"c-{user}",
        proxy=types.SimpleNamespace(externalChange=externalChange, messageFromServer=messageFromServer),
    )


async def open_font(hive, user="mei", branch="main"):
    """The open font of ``user`` on ``branch``, its poll put to sleep (an
    hour)."""
    identifier = "Metrics" if branch == "main" else f"Metrics@{branch}"
    fontHandler = await hive.manager.getRemoteSubject(identifier, token_for(user))
    backend = fontHandler.backend
    if backend._poll_task is not None:
        backend._poll_task.cancel()
        try:
            await backend._poll_task
        except BaseException:  # noqa: BLE001 - cancelled
            pass
        backend._poll_task = None
    backend.poll_interval = 3600.0
    backend.commit_max_interval = 0.0
    received = []

    async def callback(pattern):
        received.append(pattern)

    await backend.watchExternalChanges(callback)
    return fontHandler, backend, received


async def close_font(fontHandler):
    """What happens when the last connection of an open font goes:
    DevHiveProjectManager's closeFontHandler (forget it, close it, close its
    repository)."""
    await fontHandler.allConnectionsClosedCallback()


async def call(coroutine):
    try:
        response = await coroutine
        return response.status, getattr(response, "body", None)
    except web.HTTPException as error:
        return error.status, (error.text or "").encode()
    except Exception as error:  # noqa: BLE001
        return type(error).__name__, None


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
        return round(self.longest, 3)


def strict_json(body: bytes):
    def refuse(constant):
        raise ValueError(f"not JSON: {constant}")

    return json.loads(body, parse_constant=refuse)


def maxrss_mb():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6)  # macOS: bytes


def git_file(hive, path, ref="main"):
    store = GitRepoStore.open(hive.root / "Metrics.git")
    try:
        sha = store.head(ref) if not ref or len(ref) < 40 else ref
        try:
            return store.read_file(sha, path)
        except KeyError:
            return None
    finally:
        store.close()


def git_head(hive, branch="main"):
    store = GitRepoStore.open(hive.root / "Metrics.git")
    try:
        return store.head(branch)
    finally:
        store.close()


def git_log(hive, base, branch="main"):
    """(author, title) of the commits after ``base``, oldest first."""
    store = GitRepoStore.open(hive.root / "Metrics.git")
    try:
        commits = store.commits_between(base, store.head(branch))
    finally:
        store.close()
    return [(c.author, c.message.splitlines()[0]) for c in reversed(commits)]


def git_commits(hive, base, branch="main"):
    """(sha, author, title) of the commits after ``base``, oldest first."""
    store = GitRepoStore.open(hive.root / "Metrics.git")
    try:
        commits = store.commits_between(base, store.head(branch))
    finally:
        store.close()
    return [(c.sha, c.author, c.message.splitlines()[0]) for c in reversed(commits)]


def advance_in(data: bytes, layer=LIGHT):
    return json.loads(data)["layers"][layer]["glyph"]["xAdvance"]


def with_advance(data: bytes, value, layer=LIGHT) -> bytes:
    glyph = json.loads(data)
    glyph["layers"][layer]["glyph"]["xAdvance"] = value
    return (json.dumps(glyph, indent=0) + "\n").encode("utf-8")


def glyph_info_names(data: bytes) -> list[str]:
    lines = data.decode("utf-8").splitlines()[1:]
    return [line.split(";")[0] for line in lines if line.strip()]


def data_with(glyphs: dict) -> dict:
    data = copy.deepcopy({k: CASES[k] for k in ("axis", "sources")})
    data["glyphs"] = glyphs
    return data


def keyed(keys, ink=(100, 200), width=300):
    return {
        "keys": keys,
        "layers": {
            "light": {"ink": list(ink), "width": width},
            "bold": {"ink": list(ink), "width": width},
        },
    }


def slowed_compute(monkeypatch, first_only=True):
    """metricskeys.compute (Update metrics' calculation, in the history's
    thread) waits for ``release`` (the first call only, by default);
    ``entered`` says it began; ``calls`` counts the calculations."""
    entered, release = threading.Event(), threading.Event()
    calls = {"n": 0}
    original = mk.compute

    def compute(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1 or not first_only:
            entered.set()
            release.wait(30)
        return original(*args, **kwargs)

    monkeypatch.setattr(mk, "compute", compute)
    return entered, release, calls


async def edit_custom_data(fontHandler, glyph, user, value):
    """An edit of ``glyph`` as the editor sends it: a key of its custom
    data, nothing of its metrics."""
    who = connection(user)
    await fontHandler.getGlyph(glyph, connection=who)
    await fontHandler.editFinal(
        {"p": ["glyphs", glyph, "customData"], "f": "=", "a": ["com.example.final", value]},
        {},
        "edit",
        False,
        connection=who,
    )
    await fontHandler.finishWriting()


N_BIG = int(os.environ.get("FINAL_G2_N", "5000"))


def axis_font(chars):
    """Six discrete axes of two values (64 files, the most the export
    writes), each named by ``chars`` more characters."""
    axes = [{"name": "Weight", "label": "Weight", "tag": "wght", "minValue": 100, "defaultValue": 100, "maxValue": 900}]
    for i in range(6):
        axes.append({"name": f"D{i}" + "a" * chars, "label": f"D{i}", "tag": f"{i:04x}",
                     "values": [0, 1], "defaultValue": 0})
    return {
        "unitsPerEm": 1000,
        "axes": {"axes": axes},
        "sources": {
            "light": {"name": "Light", "location": {"Weight": 100}},
            "bold": {"name": "Bold", "location": {"Weight": 900}},
        },
    }


def discrete_package(folder: pathlib.Path, fontData: dict) -> pathlib.Path:
    folder.mkdir(parents=True)
    (folder / FONT_DATA).write_text(json.dumps(fontData) + "\n", "utf-8")
    (folder / "glyphs").mkdir()
    (folder / "glyphs" / "A^1.json").write_text(
        json.dumps({"name": "A", "sources": [{"name": "Light", "layerName": "light", "locationBase": "light"}],
                    "layers": {"light": {"glyph": {"xAdvance": 500}}}}) + "\n",
        "utf-8",
    )
    (folder / GLYPH_INFO).write_text("glyph name;code points\nA;U+0041\n", "utf-8")
    return folder


def big_package(tmp_path):
    glyphs = {"H": copy.deepcopy(CASES["glyphs"]["H"])}
    for i in range(N_BIG):
        glyphs[f"g{i:05d}"] = keyed({"left": "=H", "right": "=H"})
    return write_package(tmp_path / "big.fontra", data_with(glyphs))


def watch_gesture_commits(monkeypatch, gate=None):
    """``started`` is set when a commit of Update metrics begins in a
    thread; with ``gate``, that commit waits for it."""
    started = threading.Event()
    original = GitRepoStore.commit

    def commit(store, *args, **kwargs):
        message = str(kwargs.get("message") or "")
        if threading.current_thread() is not threading.main_thread() and message.startswith("Update metrics"):
            started.set()
            if gate is not None:
                gate.wait(30)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(GitRepoStore, "commit", commit)
    return started
