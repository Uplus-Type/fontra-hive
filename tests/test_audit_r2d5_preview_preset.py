"""R2D-5 (security audit of R2d, 1 Dec 2026): an observer read a preset,
and the text of its lists, through the merge preview. The audit's proof,
turned round: ``merge-preview?preset=`` asks ``merge`` or ``edit`` before
it reads the preset, as ``merge-presets`` and hive-api do; the preview
without a preset stays open to whoever reads the project."""

import pytest

pytest.importorskip("fontra")

from aiohttp import web  # noqa: E402

import test_merge_presets_routes as presets_bench  # noqa: E402
from r2d_bench import call, cjk_project, run  # noqa: E402


def test_an_observer_no_longer_reads_a_preset_through_the_preview(tmp_path):
    manager = cjk_project(tmp_path, users=presets_bench.users())
    read = []
    original = manager._mergePreset

    async def spy(request, name, presetId, version=None):
        read.append(presetId)
        return await original(request, name, presetId, version)

    manager._mergePreset = spy

    async def go():
        refused = {}
        for route, query in (
            (manager.mergePresetsHandler, {}),
            (manager.mergePreviewHandler, {"from": "cjk", "units": "0", "preset": "p-jis"}),
            (manager.mergePreviewHandler, {"from": "cjk", "units": "0", "preset": "glyphs-only"}),
        ):
            try:
                await call(route, who="olga", **query)
            except web.HTTPForbidden as error:
                refused[query.get("preset", "list")] = error.text
        plain = await call(manager.mergePreviewHandler, who="olga", **{"from": "cjk", "units": "0"})
        designer = await call(
            manager.mergePreviewHandler,
            who="ana",
            **{"from": "cjk", "units": "0", "preset": "p-jis"},
        )
        return refused, plain, designer

    refused, plain, designer = run(go())
    manager.historyWork.shutdown()
    said = "observer cannot merge: no merge presets."
    assert refused == {"list": said, "p-jis": said, "glyphs-only": said}
    assert "preset" not in plain and plain["fromHead"]
    assert designer["preset"]["name"] == "JIS list"
    assert read == ["p-jis"]  # Olga's requests never read a preset
