"""G3 session 2: the modules of the Hive editor plug-in (``client/plugin``)
carry the plug-in's version in the address of each module they import, so
that a deployment never mixes an old module with a new ``init.js`` (Safari,
8 Dec 2026). ``init.js`` itself, at the address Fontra's plug-in list
gives, is revalidated each time; a versioned address is the same file for
ever; an address of another version is refused."""

from __future__ import annotations

import asyncio
import pathlib
import re
import types

import pytest
from aiohttp import web

from fontra_hive import projectmanager as pm


def get(path, **query):
    request = types.SimpleNamespace(match_info={"path": path}, query=query, headers={})
    handler = pm.DevHiveProjectManager.clientFileHandler

    async def go():
        try:
            return await handler(None, request)
        except web.HTTPException as error:
            return error

    return asyncio.run(go())


def imports(body: bytes) -> list[str]:
    return re.findall(r'from "(\./[^"]+)"', body.decode("utf-8"))


def test_init_is_revalidated_and_imports_the_current_version():
    version = pm.pluginVersion()
    response = get("plugin/init.js")
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-cache" and response.headers["ETag"]
    found = imports(response.body)
    assert found and all(i.endswith(f".js?v={version}") for i in found)
    assert "./glyphsapp.js?v=" + version in found


def test_a_module_of_the_current_version_is_immutable_and_versioned_too():
    version = pm.pluginVersion()
    response = get("plugin/glyphsapp.js", v=version)
    assert response.status == 200
    assert "immutable" in response.headers["Cache-Control"]
    assert f"./sidebar-titles.js?v={version}" in imports(response.body)


def test_a_module_of_another_version_is_refused():
    response = get("plugin/glyphsapp.js", v="000000000000")
    assert response.status == 404
    assert response.headers.get("Cache-Control") == "no-store"
    assert "reload" in response.text


def test_the_other_files_are_as_they_were():
    response = get("plugin/plugin.json")
    assert response.status == 200 and response.headers["Cache-Control"] == "no-cache"
    assert b"?v=" not in response.body
    svg = get("plugin/glyphsapp.svg")
    assert svg.status == 200 and svg.headers["Cache-Control"] == "no-cache"


def test_the_imports_written():
    source = (
        b'import { a } from "./a.js";\n'
        b"} from './b.js';\n"
        b'const m = await import("./c.js");\n'
        b'import "./d.js";\n'
        b'x.from("./e.js"); const text = "see ./f.js"; import { g } from "https://x/g.js";\n'
    )
    out = pm.versionedImports(source, "V").decode()
    assert 'from "./a.js?v=V"' in out and "from './b.js?v=V'" in out
    assert 'import("./c.js?v=V")' in out and 'import "./d.js?v=V"' in out
    assert 'x.from("./e.js")' in out and '"see ./f.js"' in out and '"https://x/g.js"' in out


def test_the_version_follows_the_files(tmp_path, monkeypatch):
    plugin = tmp_path / "fontra_hive" / "client" / "plugin"
    plugin.mkdir(parents=True)
    (plugin / "init.js").write_text('import "./a.js";\n')
    (plugin / "a.js").write_text("export const a = 1;\n")
    monkeypatch.setattr(pm.resources, "files", lambda package: tmp_path / package)
    first = pm.pluginVersion()
    assert re.fullmatch(r"[0-9a-f]{12}", first)
    assert pm.pluginVersion() == first
    (plugin / "a.js").write_text("export const a = 22;\n")  # a deployment
    second = pm.pluginVersion()
    assert second != first


def test_every_module_of_the_plugin_imports_only_its_neighbours_by_a_relative_address():
    """What the rewriting covers: each import of a module of the plug-in is
    ``./name.js`` (none from ``../`` or without ``./``)."""
    folder = pathlib.Path(pm.__file__).parent / "client" / "plugin"
    for module in folder.glob("*.js"):
        text = module.read_text("utf-8")
        statements = re.findall(r'^import\b[^;]*?\bfrom\s*["\']([^"\']+)["\']', text, re.M)
        assert statements or module.name not in ("init.js", "glyphsapp.js", "comments.js")
        for specifier in statements:
            assert specifier.startswith("./") and specifier.endswith(".js"), (module.name, specifier)


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__])
