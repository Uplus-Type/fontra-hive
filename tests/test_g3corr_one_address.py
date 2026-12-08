"""Note of the audit of G3 (claude/audit-securite-2026-12-09-g3.md, Notes):
the page scripts (hive-views.js, hive-notifications.js, mergedialog.js…)
imported comments.js, fonthistory.js and versionglyph.js without the
plug-in's version, the plug-in with it: two instances of each in the
editor. Served, their addresses of the plug-in's modules now carry the
version the plug-in's own imports carry: one address, one instance."""

from __future__ import annotations

import re

from test_g3s2_plugin_cache import get

from fontra_hive import projectmanager as pm

PLUGIN_NAMES = re.compile(r"""["'](\.\./plugin/[A-Za-z0-9_.-]+\.js[^"']*)["']""")


def test_page_scripts_name_the_plugins_modules_at_the_plugins_address():
    version = pm.pluginVersion()
    for path, wanted in [
        ("views/hive-views.js", {"../plugin/versionglyph.js", "../plugin/fonthistory.js"}),
        ("views/hive-notifications.js", {"../plugin/comments.js"}),
        ("merge/mergedialog.js", {"../plugin/fonthistory.js"}),
    ]:
        response = get(path)
        assert response.status == 200
        found = set(PLUGIN_NAMES.findall(response.body.decode("utf-8")))
        assert found, path
        assert all(f.endswith(f"?v={version}") for f in found), (path, found)
        assert {f.split("?")[0] for f in found} >= wanted, (path, found)
        assert response.headers["Cache-Control"] == "no-cache"  # revalidated: the version follows


def test_the_plugin_imports_them_at_that_address():
    version = pm.pluginVersion()
    body = get("plugin/init.js").body.decode("utf-8")
    assert f'"./comments.js?v={version}"' in body


def test_only_the_plugins_addresses_change():
    assert pm.versionedPluginImports(b'import x from "./a.js";', "v1") == b'import x from "./a.js";'
    assert pm.versionedPluginImports(b'import("../plugin/a.js")', "v1") == b'import("../plugin/a.js?v=v1")'
