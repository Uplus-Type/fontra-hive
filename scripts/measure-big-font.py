#!/usr/bin/env python3
"""Measure Hive on a big font: the cost of a commit, the growth of the
repository, and the opening of an editor next to ``fontra filesystem``.

    python3 scripts/measure-big-font.py ~/Downloads/SomeCJK.fontra
    python3 scripts/measure-big-font.py SomeCJK.fontra --edits 500 --skip-open
    python3 scripts/measure-big-font.py SomeCJK.fontra --only open --keep

The font is never written: it is imported into a throwaway bare repository
in a temporary folder (``--work`` to choose it, ``--keep`` to leave it), and
``fontra filesystem`` opens a copy exported from that repository.

What is measured:

1. ``commit``: ten edits of one glyph, each committed the way the server
   does it, timed from the call to the new head; meanwhile a heartbeat
   every 10 ms on the event loop gives the longest time the loop was held.
2. ``growth``: ``--edits`` edits of one glyph each (500 by default), each
   committed at once (``commit_pending``, no waiting), as if they came
   2.1 s apart; the ``objects/`` folder (packed first by ``git gc``, when
   git is installed, so that only what the edits add is counted), after
   the edits, and after ``git gc``.
3. ``open``: ``fontra hive-dev`` and ``fontra filesystem`` started on the
   same font, an editor opened in Chromium (Playwright) until the glyph
   list of the sidebar shows its rows; meanwhile a request every 25 ms to
   the server gives the longest time a route waited.

The results are printed, and written as JSON with ``--json``.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

HEARTBEAT = 0.010


def main(argv=None) -> int:
    import logging

    logging.basicConfig(level=logging.WARNING, format="   %(name)s: %(message)s")
    logging.getLogger("fontra_hive.compaction").setLevel(logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("font", type=pathlib.Path, help="a .fontra folder (read only)")
    parser.add_argument("--work", type=pathlib.Path, help="folder for the repository")
    parser.add_argument("--keep", action="store_true", help="keep the work folder")
    parser.add_argument("--edits", type=int, default=500)
    parser.add_argument(
        "--only",
        choices=("commit", "growth", "open"),
        action="append",
        help="run only these parts (repeatable)",
    )
    parser.add_argument("--json", type=pathlib.Path, help="write the results here")
    parser.add_argument(
        "--timeout", type=float, default=600, help="seconds to wait for an editor"
    )
    args = parser.parse_args(argv)
    parts = args.only or ["commit", "growth", "open"]

    source = args.font.expanduser().resolve()
    if not (source / "glyph-info.csv").is_file():
        parser.error(f"{source} is not a .fontra folder")
    work = args.work or pathlib.Path(tempfile.mkdtemp(prefix="hive-big-"))
    work.mkdir(parents=True, exist_ok=True)
    results: dict = {"font": source.name, "glyphs": _count(source / "glyphs")}
    try:
        repo = work / "repos" / "Big.git"
        results["import"] = _import(source, repo)
        if "commit" in parts:
            results["commit"] = asyncio.run(_measure_commits(repo))
            _say("commit", results["commit"])
        if "growth" in parts:
            results["growth"] = asyncio.run(_measure_growth(repo, args.edits))
            _say("growth", results["growth"])
        if "open" in parts:
            results["open"] = _measure_open(repo, work, args.timeout)
            _say("open", results["open"])
    finally:
        if args.json:
            args.json.write_text(json.dumps(results, indent=2) + "\n")
        if args.keep:
            print(f"work folder kept: {work}")
        elif args.work is None:
            shutil.rmtree(work, ignore_errors=True)
    return 0


def _say(title, values) -> None:
    print(f"── {title}")
    for key, value in values.items():
        print(f"   {key}: {value}")
    sys.stdout.flush()


def _count(folder: pathlib.Path) -> int:
    return sum(1 for _ in os.scandir(folder))


def _import(source: pathlib.Path, repo: pathlib.Path) -> dict:
    from fontra_hive.gitstore import GitRepoStore

    if repo.exists():
        return {"seconds": 0, "reused": True}
    started = time.perf_counter()
    store = GitRepoStore.create(repo)
    try:
        store.import_directory(source, message="Import")
    finally:
        store.close()
    seconds = round(time.perf_counter() - started, 1)
    print(f"imported {source.name} in {seconds} s")
    return {"seconds": seconds}


# --- 1. commits --------------------------------------------------------------


class Heartbeat:
    """The longest the event loop went without running this task."""

    def __init__(self):
        self.longest = 0.0
        self._task = None

    def start(self):
        self._task = asyncio.create_task(self._beat())

    def reset(self):
        self.longest = 0.0

    async def _beat(self):
        last = time.perf_counter()
        while True:
            await asyncio.sleep(HEARTBEAT)
            now = time.perf_counter()
            self.longest = max(self.longest, now - last - HEARTBEAT)
            last = now

    async def stop(self):
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass


def _edited(glyph, step: int):
    """The glyph with its first point moved by ``step`` units."""
    for layer in glyph.layers.values():
        path = layer.glyph.path
        if path.coordinates:
            path.coordinates[0] = path.coordinates[0] + step
            return glyph
    layer = next(iter(glyph.layers.values()))
    layer.glyph.xAdvance = (layer.glyph.xAdvance or 0) + step
    return glyph


async def _glyph_names(backend, count: int) -> list[str]:
    glyphMap = await backend.getGlyphMap()
    names = sorted(glyphMap)
    step = max(1, len(names) // count)
    return names[::step][:count]


async def _measure_commits(repo: pathlib.Path) -> dict:
    from fontra_hive.backend_git import GitFontraBackend
    from fontra_hive.gitstore import GitRepoStore, Signature

    store = GitRepoStore.open(repo)
    backend = GitFontraBackend(store, author=Signature("Measure", "m@example.com"))
    background = hasattr(backend, "commit_in_background")
    heartbeat = Heartbeat()
    heartbeat.start()
    totals, held = [], []
    try:
        names = await _glyph_names(backend, 10)
        glyphMap = await backend.getGlyphMap()
        for step, name in enumerate(names, 1):
            glyph = _edited(await backend.getGlyph(name), step)
            await backend.putGlyph(name, glyph, glyphMap[name])
            backend._scheduler.flush()  # Fontra's own (glyph info, font data)
            await asyncio.sleep(0.05)
            heartbeat.reset()
            started = time.perf_counter()
            if background:
                # As the timer does it: the commit runs in a thread.
                await backend.commit_in_background()
            else:
                backend.flush()  # as the timer does it: on the loop
            totals.append(time.perf_counter() - started)
            await asyncio.sleep(0.05)
            held.append(heartbeat.longest)
    finally:
        await heartbeat.stop()
        await backend.aclose()
        store.close()
    totals.sort()
    held.sort()
    return {
        "mode": "thread" if background else "event loop",
        "commit_median_s": round(totals[len(totals) // 2], 3),
        "commit_max_s": round(totals[-1], 3),
        "loop_held_median_ms": round(1000 * held[len(held) // 2], 1),
        "loop_held_max_ms": round(1000 * held[-1], 1),
    }


# --- 2. growth ---------------------------------------------------------------


def _objects(repo: pathlib.Path) -> dict:
    loose = files = size = packs = 0
    objects = repo / "objects"
    for folder, _dirs, names in os.walk(objects):
        relative = pathlib.Path(folder).relative_to(objects).as_posix()
        for name in names:
            files += 1
            size += os.path.getsize(os.path.join(folder, name))
            if len(relative) == 2:
                loose += 1
            elif relative == "pack" and name.endswith(".pack"):
                packs += 1
    return {"MB": round(size / 1e6, 1), "files": files, "loose": loose, "packs": packs}


async def _measure_growth(repo: pathlib.Path, edits: int) -> dict:
    from fontra_hive.backend_git import GitFontraBackend
    from fontra_hive.gitstore import GitRepoStore, Signature

    git = shutil.which("git")
    imported = _objects(repo)
    if git:  # from a packed repository: what the edits add, alone
        subprocess.run([git, "--git-dir", str(repo), "gc", "-q"], check=True)
    before = _objects(repo)
    store = GitRepoStore.open(repo)
    backend = GitFontraBackend(store, author=Signature("Measure", "m@example.com"))
    started = time.perf_counter()
    try:
        names = await _glyph_names(backend, 50)
        glyphMap = await backend.getGlyphMap()
        for i in range(edits):
            name = names[i % len(names)]
            glyph = _edited(await backend.getGlyph(name), 1 + i // len(names))
            await backend.putGlyph(name, glyph, glyphMap[name])
            backend._scheduler.flush()
            backend.commit_pending()
            if (i + 1) % 100 == 0:
                print(f"   {i + 1} commits, {_objects(repo)['MB']} MB")
        compaction = getattr(backend, "wait_for_compaction", None)
        if compaction is not None:
            await compaction()
    finally:
        await backend.aclose()
        store.close()
    seconds = time.perf_counter() - started
    after = _objects(repo)
    result = {
        "edits": edits,
        "seconds": round(seconds, 1),
        "imported": imported,
        "before": before,
        "after": after,
        "growth_MB": round(after["MB"] - before["MB"], 1),
        "per_commit_kB": round(1000 * (after["MB"] - before["MB"]) / edits, 1),
    }
    if git:
        subprocess.run([git, "--git-dir", str(repo), "gc", "-q"], check=True)
        gc = _objects(repo)
        result["after_git_gc"] = gc
        result["growth_after_gc_MB"] = round(gc["MB"] - before["MB"], 1)
    return result


# --- 3. opening --------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Prober(threading.Thread):
    """Asks the server for a small file every 25 ms: the longest wait."""

    def __init__(self, url: str):
        super().__init__(daemon=True)
        self.url = url
        self.longest = 0.0
        self.stopped = threading.Event()

    def run(self):
        while not self.stopped.is_set():
            started = time.perf_counter()
            try:
                with urllib.request.urlopen(self.url, timeout=60) as response:
                    response.read()
            except Exception:
                pass
            self.longest = max(self.longest, time.perf_counter() - started)
            self.stopped.wait(0.025)


def _fontra() -> list[str]:
    found = shutil.which("fontra", path=os.path.dirname(sys.executable))
    if found:
        return [found]
    return [sys.executable, "-m", "fontra"]


def _serve(arguments: list[str], port: int) -> subprocess.Popen:
    process = subprocess.Popen(
        _fontra() + ["--http-port", str(port), *arguments],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/robots.txt", timeout=2)
            return process
        except Exception:
            time.sleep(0.2)
    process.kill()
    raise RuntimeError(f"the server did not start: {arguments}")


def _open_editor(url: str, probe: str, timeout: float) -> dict:
    from playwright.sync_api import sync_playwright

    prober = _Prober(probe)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        prober.start()
        started = time.perf_counter()
        page.goto(url)
        rows = page.locator("glyph-search-list ui-list .row")
        rows.first.wait_for(state="attached", timeout=timeout * 1000)
        shown = time.perf_counter() - started
        opening_wait = prober.longest
        # The first edit of a glyph asks which glyphs use it (the server
        # reads every glyph's components the first time).
        started = time.perf_counter()
        page.evaluate(
            """async () => {
              const font = window.editorController.fontController;
              const name = Object.keys(font.glyphMap).sort()[0];
              return await font.font.findGlyphsThatUseGlyph(name);
            }""",
        )
        used_by = time.perf_counter() - started
        time.sleep(3)  # what the server does right after
        prober.stopped.set()
        prober.join()
        browser.close()
    return {
        "glyph_list_s": round(shown, 2),
        "longest_route_wait_opening_ms": round(1000 * opening_wait),
        "first_glyphs_using_glyph_s": round(used_by, 2),
        "longest_route_wait_ms": round(1000 * prober.longest),
    }


def _measure_open(repo: pathlib.Path, work: pathlib.Path, timeout: float) -> dict:
    from fontra_hive.gitstore import GitRepoStore

    copy = work / "fontra" / "Big.fontra"
    if not copy.exists():
        store = GitRepoStore.open(repo)
        try:
            store.export("main", copy)
        finally:
            store.close()
    result = {}
    for label, arguments, project in (
        ("hive-dev", ["hive-dev", str(repo.parent)], "Big"),
        ("filesystem", ["filesystem", str(copy.parent)], "Big.fontra"),
    ):
        port = _free_port()
        process = _serve(arguments, port)
        try:
            base = f"http://127.0.0.1:{port}"
            result[label] = _open_editor(
                f"{base}/editor.html?project={project}",
                f"{base}/robots.txt",
                timeout,
            )
        finally:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
    result["hive_minus_filesystem_s"] = round(
        result["hive-dev"]["glyph_list_s"] - result["filesystem"]["glyph_list_s"], 2
    )
    return result


if __name__ == "__main__":
    sys.exit(main())
