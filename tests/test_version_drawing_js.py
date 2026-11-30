"""A past version of a glyph made of variable components, drawn as Fontra
draws it (R2d, correctifs 1): the history panel's preview, a merge
conflict, and the server's drawing for the pages without Fontra
(client/plugin/versionglyph.js, versionglyph.py).

Fontra's real editor runs in a headless browser on Try Fontra's engine
(test_try_js.py), with the generated font of tests/varcomponents.py in
place of the demo: one page holds the font as it is now, where the past
version is drawn; another holds the past version itself, where Fontra
draws it. The two must give the same contours. Skipped without Playwright,
or when Fontra's built client is not installed.
"""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

import varcomponents as vc  # noqa: E402
from test_try_js import Handler, browser, server  # noqa: E402,F401

TOLERANCE = 0.01
REGULAR = {"weight": 80}
BOLD = {"weight": 200}
BETWEEN = {"weight": 140}


@pytest.fixture(scope="module")
def fonts():
    now = vc.now()
    return {"now": now, "past": vc.past(now), "nohook": vc.without(vc.past(now), "hook")}


def open_font(browser, server, font, query="text=t"):
    if Handler.fontraClient is None:
        pytest.skip("Fontra's built client is not installed")
    page = browser.new_page(viewport={"width": 1200, "height": 800})
    page.errors = []
    page.on("pageerror", lambda error: page.errors.append(f"{error}\n{error.stack}"))
    body = json.dumps(vc.demoFont(font))
    page.route(
        "**/hive/try/demo-font.json",
        lambda route: route.fulfill(status=200, content_type="application/json", body=body),
    )
    page.goto(f"{server}/editor.html?project=demo%3AMutatorSans&{query}")
    page.wait_for_function("window.editorController?.fontController?.glyphMap?.t", timeout=30000)
    return page


# What Fontra draws for a glyph, at a position and a layer: the instance
# the editor's scene asks for (FontController.getGlyphInstance), its
# flattened path (components included) as unpacked contours.
FONTRA = """async ([name, location, layerName]) => {
  const fc = editorController.fontController;
  const instance = await fc.getGlyphInstance(name, location, layerName || undefined);
  return { contours: instance.flattenedPath.unpackedContours(),
           xAdvance: instance.xAdvance, layerName: instance.layerName ?? null };
}"""

# The same, drawn from a version's data on a page that holds another font.
GHOST = """async ([name, location, layerName, version]) => {
  const m = await import("/hive/plugin/versionglyph.js");
  const glyphs = await m.loadVersionGlyphs(name, async (n) => version.glyphs[n] ?? null);
  const r = await m.drawVersionGlyph({ glyphName: name, glyphs, fontData: version.fontData,
                                       location, layerName });
  return r && { contours: r.contours, xAdvance: r.xAdvance, layerName: r.layerName,
                notes: r.notes, by: r.by, isPath: r.path instanceof Path2D };
}"""


def points(contours):
    return [
        [(round(p["x"], 6), round(p["y"], 6), p.get("type")) for p in c["points"]]
        for c in contours
    ]


def assert_same(drawn, expected):
    a, b = points(drawn["contours"]), points(expected["contours"])
    assert [len(c) for c in a] == [len(c) for c in b], (a, b)
    for ca, cb in zip(a, b):
        for (xa, ya, ta), (xb, yb, tb) in zip(ca, cb):
            assert ta == tb
            assert abs(xa - xb) <= TOLERANCE and abs(ya - yb) <= TOLERANCE, (ca, cb)
    assert abs(drawn["xAdvance"] - expected["xAdvance"]) <= TOLERANCE


@pytest.fixture(scope="module")
def pages(browser, server, fonts):  # noqa: F811
    opened = {name: open_font(browser, server, font) for name, font in fonts.items()}
    yield opened
    for name, page in opened.items():
        assert page.errors == [], name
        page.close()


def version(font):
    return {"glyphs": font["glyphs"], "fontData": font["fontData"]}


@pytest.mark.parametrize(
    "location, layerName",
    [
        (REGULAR, "regular"),  # the default source, as it is
        (BOLD, "bold"),  # the other source (at 180 in the past version)
        (BETWEEN, None),  # between the two: interpolated
        ({"weight": 180}, None),  # the past Bold's own position
    ],
)
def test_the_past_version_is_drawn_as_fontra_draws_it(pages, fonts, location, layerName):
    past = version(fonts["past"])
    for name in ("t", "hook"):  # t: three variable components; hook: bar inside
        ghost = pages["now"].evaluate(GHOST, [name, location, layerName, past])
        expected = pages["past"].evaluate(FONTRA, [name, location, layerName])
        assert ghost["by"] == "fontra" and ghost["isPath"]
        assert ghost["layerName"] == expected["layerName"]
        assert_same(ghost, expected)
        assert ghost["notes"] == []
        # And it is the past, not the font as it is now.
        today = pages["now"].evaluate(FONTRA, [name, location, layerName])
        if name == "t":
            assert points(today["contours"]) != points(ghost["contours"])


def test_the_component_location_and_the_versions_base_glyph_count(pages, fonts):
    """The two things the old drawing missed: the base glyph's own axes
    (component.location) and its interpolation at the parent's position."""
    past = version(fonts["past"])
    ghost = pages["now"].evaluate(GHOST, ["t", BETWEEN, None, past])
    stem, bar = ghost["contours"][0], ghost["contours"][1]
    xs = sorted({p["x"] for p in stem["points"]})
    ys = sorted({p["y"] for p in stem["points"]})
    # The stem: height 700 → 675 between Regular (700) and Bold (650), at
    # the weight between 80 and 180 (the past Bold): 140 is 0.6 of the way.
    assert ys == [0, pytest.approx(700 + (650 - 700) * 0.6)]
    assert xs[1] - xs[0] == pytest.approx(80 + (200 - 80) * 0.6)
    # The bar: length 340 (Regular) → 460 (Bold), its thickness 50 → 100.
    bar_ys = sorted({p["y"] for p in bar["points"]})
    assert bar_ys[1] - bar_ys[0] == pytest.approx(50 + (100 - 50) * 0.6)


def test_a_base_glyph_absent_from_the_version(pages, fonts):
    """The version has no "hook": drawn as Fontra draws a missing component
    (its placeholder), and said."""
    nohook = version(fonts["nohook"])
    for location, layerName in [(REGULAR, "regular"), (BETWEEN, None)]:
        ghost = pages["now"].evaluate(GHOST, ["t", location, layerName, nohook])
        expected = pages["nohook"].evaluate(FONTRA, ["t", location, layerName])
        assert_same(ghost, expected)
        assert ghost["notes"] == ["this version has no glyph “hook”, used as a component"]


def test_today_s_axes_when_the_server_does_not_say(pages, fonts):
    """Without the version's font data (an older server): today's axes and
    sources, as the page's FontController has them."""
    past = {"glyphs": fonts["past"]["glyphs"], "fontData": None}
    ghost = pages["now"].evaluate(GHOST, ["t", BETWEEN, None, past])
    # Today's Bold is at 200: 140 is half way.
    stem = ghost["contours"][0]
    xs = sorted({p["x"] for p in stem["points"]})
    assert xs[1] - xs[0] == pytest.approx(140)


def test_a_layer_the_version_does_not_have_and_a_position_outside(pages, fonts):
    past = version(fonts["past"])
    ghost = pages["now"].evaluate(GHOST, ["t", BETWEEN, "bold-italic", past])
    assert ghost["layerName"] is None
    assert ghost["notes"] == ["this version has no layer “bold-italic”"]
    expected = pages["past"].evaluate(FONTRA, ["t", BETWEEN, None])
    assert_same(ghost, expected)
    ghost = pages["now"].evaluate(GHOST, ["stem", {"weight": 80, "height": 900}, None, past])
    assert ghost["notes"] == ["the position is outside this version's axes"]
    assert pages["now"].evaluate(GHOST, ["nothing", REGULAR, None, past]) is None


# --- the history panel, on the real editor -------------------------------------------

PAST, NOW = "1" * 40, "2" * 40

# The Hive plug-in on the page, against a server answered here: the glyph
# history of t has two versions, the past one and now.
PANEL = """async ([past, now]) => {
  const versions = { [%(PAST)r]: past, [%(NOW)r]: now };
  const json = (data) => new Response(JSON.stringify(data),
    { headers: { "Content-Type": "application/json" } });
  const original = window.fetch;
  window.hiveRequests = [];
  window.fetch = async (url, options) => {
    const parsed = new URL(url, location.href);
    if (!parsed.pathname.startsWith("/api/hive/")) return original(url, options);
    const route = parsed.pathname.split("/").pop();
    const q = Object.fromEntries(parsed.searchParams);
    window.hiveRequests.push({ route, ...q });
    const commit = (sha, message) => ({ sha, author: "J", email: "j@x",
      time: 1790000000, message, parents: [] });
    if (route === "head") return json({ head: %(NOW)r });
    if (route === "log") return json({ head: %(NOW)r,
      commits: [commit(%(NOW)r, "Edit t"), commit(%(PAST)r, "Import")],
      snapshots: [], glyphSnapshots: [] });
    if (route === "glyph") {
      const glyph = versions[q.ref]?.glyphs[q.glyph];
      return glyph ? json(glyph) : new Response("", { status: 404 });
    }
    if (route === "font-axes") return json(versions[q.ref].fontData);
    if (route === "access") return json({ role: "designer", capabilities: ["read", "edit"] });
    return new Response("", { status: 404 });
  };
  const plugin = await import("/hive/plugin/init.js");
  const editor = editorController;
  const before = new Set(document.querySelectorAll("hive-history-panel"));
  plugin.init(editor, "/hive/plugin");
  window.panel = [...document.querySelectorAll("hive-history-panel")].find((p) => !before.has(p));
  await window.panel.toggle(true);
}""" % {"PAST": PAST, "NOW": NOW}


def select_t(page, sourceName):
    """t selected in the editor, at one of its sources."""
    page.evaluate(
        """async (sourceName) => {
          const editor = editorController;
          editor.sceneSettings.selectedGlyph = { lineIndex: 0, glyphIndex: 0, isEditing: true };
          await new Promise((r) => setTimeout(r, 300));
          const glyph = await editor.fontController.getGlyph("t");
          const index = glyph.sources.findIndex((s) => s.name === sourceName);
          editor.sceneSettings.selectedSourceIndex = index;
          await new Promise((r) => setTimeout(r, 300));
        }""",
        sourceName,
    )


def test_the_history_preview_draws_the_past_version_on_the_canvas(pages, fonts):
    page = pages["now"]
    page.evaluate(PANEL, [version(fonts["past"]), version(fonts["now"])])
    for sourceName, layerName in [("Regular", "regular"), ("Bold", "bold")]:
        select_t(page, sourceName)
        location = page.evaluate("editorController.sceneModel.getLocationForGlyph('t')")
        result = page.evaluate(
            """async ([past, layerName, location]) => {
              for (let i = 0; i < 100 && !(panel.lastGlyph === "t" && panel.commits.length); i++) {
                await new Promise((r) => setTimeout(r, 50));
              }
              await panel.startPreview(past, "t");
              const r = await panel.previewOutline(layerName, location);
              return { contours: r.contours, xAdvance: r.xAdvance, layerName: r.layerName,
                       notes: r.notes, by: r.by };
            }""",
            [PAST, layerName, location],
        )
        expected = pages["past"].evaluate(FONTRA, ["t", location, layerName])
        assert result["by"] == "fontra" and result["layerName"] == layerName
        assert_same(result, expected)
    assert {"route": "font-axes", "ref": PAST} == {
        k: v
        for k, v in next(
            r for r in page.evaluate("window.hiveRequests") if r["route"] == "font-axes"
        ).items()
        if k in ("route", "ref")
    }


# --- the merge dialog -----------------------------------------------------------------

MERGE = """async ([past, now]) => {
  window.__hiveViewsNoAutoStart = true;
  const views = await import("/hive/views/hive-views.js");
  const versions = { [%(PAST)r]: past, [%(NOW)r]: now };
  const json = (data) => new Response(JSON.stringify(data),
    { headers: { "Content-Type": "application/json" } });
  const original = window.fetch;
  window.fetch = async (url, options) => {
    const parsed = new URL(url, location.href);
    if (!parsed.pathname.startsWith("/api/hive/")) return original(url, options);
    const route = parsed.pathname.split("/").pop();
    const q = Object.fromEntries(parsed.searchParams);
    if (route === "merge-preview") return json({
      upToDate: false, ahead: 1, behind: 1, fromHead: %(PAST)r, intoHead: %(NOW)r,
      changes: { from: ["t"], into: ["t"], files: [] }, merged: [], canMerge: true,
      conflicts: [{ path: "glyphs/t.json", kind: "glyph", glyph: "t", parts: ["source Bold"] }],
    });
    if (route === "glyph") {
      const glyph = versions[q.ref]?.glyphs[q.glyph];
      return glyph ? json(glyph) : new Response("", { status: 404 });
    }
    if (route === "font-axes") return json(versions[q.ref].fontData);
    return new Response("", { status: 404 });
  };
  views.openMergeDialog("VarComponents", { from: "bold", into: "main" });
  const thumbs = () => [...document.querySelectorAll(".hive-merge canvas.thumb")];
  for (let i = 0; i < 100 && !(thumbs().length === 2 && thumbs().every((c) => c.hiveOutline)); i++) {
    await new Promise((r) => setTimeout(r, 50));
  }
  return thumbs().map((c) => {
    const r = c.hiveOutline;
    return { side: c.closest(".side").dataset.side, contours: r.contours,
             xAdvance: r.xAdvance, layerName: r.layerName, by: r.by };
  });
}""" % {"PAST": PAST, "NOW": NOW}


def test_the_merge_dialog_draws_both_sides_as_fontra_does(pages, fonts):
    page = pages["now"]
    sides = page.evaluate(MERGE, [version(fonts["past"]), version(fonts["now"])])
    assert [s["side"] for s in sides] == ["ours", "theirs"]
    ours, theirs = sides
    # "Keep main" is the now font at its Bold source (200), "Take bold" the
    # past one at its own Bold source (180): each layer as it is.
    assert ours["by"] == theirs["by"] == "fontra"
    assert_same(ours, pages["now"].evaluate(FONTRA, ["t", BOLD, "bold"]))
    assert_same(theirs, pages["past"].evaluate(FONTRA, ["t", {"weight": 180}, "bold"]))
    page.keyboard.press("Escape")


# --- the server's drawing (pages without Fontra) ---------------------------------------


def test_the_servers_drawing_is_fontras_too(pages, fonts, tmp_path):
    """The project list has no Fontra: the server draws with Fontra's
    Python classes, and gives what the editor draws."""
    from fontra_hive import versionglyph
    from fontra_hive.gitstore import GitRepoStore, Signature

    store = GitRepoStore.create(tmp_path / "VarComponents.git")
    store.import_directory(
        vc.write(fonts["past"], tmp_path / "past.fontra"),
        message="Import",
        author=Signature("J", "j@x"),
    )
    sha = store.head("main")

    def outline(*args):
        # As the server runs it: in a thread (HistoryWork), off the event
        # loop Playwright keeps in this one.
        with ThreadPoolExecutor(1) as pool:
            return pool.submit(versionglyph.glyph_outline, store, sha, *args).result()

    for name, location, layerName in [
        ("t", None, "regular"),
        ("t", None, "bold"),
        ("t", BETWEEN, None),
        ("hook", BETWEEN, None),
    ]:
        served = outline(name, layerName, location)
        at = location or ({"weight": 180} if layerName == "bold" else REGULAR)
        expected = pages["past"].evaluate(FONTRA, [name, at, layerName])
        assert served["layerName"] == expected["layerName"]
        assert_same(served, expected)
    # And through drawVersionGlyph on a page without Fontra's classes.
    served = outline("t", "bold", None)
    result = pages["now"].evaluate(
        """async (served) => {
          const m = await import("/hive/plugin/versionglyph.js");
          const r = await m.drawVersionGlyph({ glyphName: "t", glyphs: new Map(),
            layerName: "bold", fontController: null, fetchOutline: async () => served });
          return { by: r.by, contours: r.contours, xAdvance: r.xAdvance, isPath: r.path instanceof Path2D };
        }""",
        served,
    )
    assert result["by"] == "server" and result["isPath"]
    assert_same(result, served)
    store.close()
