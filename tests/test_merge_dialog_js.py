"""The merge dialog at the scale of a CJK font (R2d, session 4): Everything
as it was, Only… (merge/mergedialog.js: presets, rules, the sentence, the
numbers, the virtualized grid, side by side, what travels with the
selection, the conflicts by group, the 409, Save as preset…), and Take from
branch… in the branch pill's menu. In a headless browser, against a fake
Fontra page and a mocked server; the catalog is generated here (3,000
ideographs and more). Skipped without Playwright."""

import base64
import functools
import http.server
import json
import os
import pathlib
import re
import threading

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

CLIENT_DIR = pathlib.Path(__file__).parent.parent / "src" / "fontra_hive" / "client"
CHROMIUM = "/opt/pw-browsers/chromium"
FROM, INTO = "ana/round2", "main"
FROM_HEAD, INTO_HEAD = "f" * 40, "e" * 40

# --- a catalog, as merge-preview sends it ---------------------------------------------


def ideograph(i: int) -> str:
    return f"uni{0x4E00 + i:04X}"


def source(name, status):
    return {"name": name, "status": status, "locationBase": name.lower(), "location": {}}


def catalog(n=3000, conflicts=12):
    """What a branch brings: ``n`` ideographs changed (their Light source; the
    first 100 their Bold too; the first 200 approved), a radical used as a
    component, 3 kana, a glyph made on the branch, 60 kerning pairs, the
    font info. The first ``conflicts`` ideographs conflict with main."""
    glyphMap = {ideograph(i): [0x4E00 + i] for i in range(n + 200)}
    glyphMap["rad05"] = [0x2F05]
    glyphMap.update({f"kana{i}": [0x3042 + 2 * i] for i in range(3)})
    glyphMap["uni9FA0"] = [0x9FA0]
    glyphs, units = {}, []
    for i in range(n):
        name = ideograph(i)
        sources = {"light": source("Light", 4 if i < 200 else 0)}
        if i < 100:
            sources["bold"] = source("Bold", 1)
        glyphs[name] = {
            "codePoints": [0x4E00 + i],
            "change": "changed",
            "sources": sources,
            "components": ["rad05"] if i % 10 == 0 else [],
            "authors": ["Ana López" if i < 1500 else "Leo Martin"],
            "time": 1764000000 + i,
            "usedBy": 0,
        }
        for layer in sources:
            unit = {"key": ["source", name, layer], "area": "glyphs", "glyph": name}
            if i < conflicts and layer == "light":
                unit["conflict"] = True
            units.append(unit)
    glyphs["rad05"] = {
        "codePoints": [0x2F05],
        "change": "changed",
        "sources": {"light": source("Light", 0)},
        "components": [],
        "authors": ["Leo Martin"],
        "time": 1764100000,
        "usedBy": 486,
    }
    units.append({"key": ["source", "rad05", "light"], "area": "glyphs", "glyph": "rad05"})
    for i in range(3):
        name = f"kana{i}"
        glyphs[name] = {
            "codePoints": [0x3042 + 2 * i],
            "change": "changed",
            "sources": {"light": source("Light", 0)},
            "components": [],
            "authors": ["Leo Martin"],
            "time": 1764200000,
        }
        units.append({"key": ["source", name, "light"], "area": "glyphs", "glyph": name})
    glyphs["uni9FA0"] = {
        "codePoints": [0x9FA0],
        "change": "created",
        "sources": {"light": source("Light", 0)},
        "components": [],
        "authors": ["Ana López"],
        "time": 1764300000,
    }
    units.append({"key": ["glyph", "uni9FA0"], "area": "glyphs", "glyph": "uni9FA0"})
    units.append({"key": ["source", "uni9FA0", "light"], "area": "glyphs", "glyph": "uni9FA0"})
    units.append({"key": ["info", "uni9FA0"], "area": "glyphInfo", "glyph": "uni9FA0"})
    for i in range(60):
        units.append(
            {
                "key": ["pair", "kern", ideograph(i), ideograph(i + 60)],
                "area": "kerning",
                "glyph": None,
            }
        )
    units.append({"key": ["fontData", "fontInfo"], "area": "fontInfo", "glyph": None})
    return {
        "version": 1,
        "glyphMap": glyphMap,
        "glyphs": glyphs,
        "units": units,
        "groups": {"kern": {"1": {}, "2": {}}},
        "fontSources": {
            "light": {"name": "Light", "location": {}},
            "bold": {"name": "Bold", "location": {}},
        },
        "featureGlyphs": [],
    }


def preview(cat=None, **extra):
    data = {
        "from": FROM,
        "into": INTO,
        "fromHead": FROM_HEAD,
        "intoHead": INTO_HEAD,
        "ahead": 9,
        "behind": 2,
        "upToDate": False,
        "fastForward": False,
        "changes": {
            "from": [ideograph(i) for i in range(20)],
            "into": ["uni5000"],
            "files": ["kerning.csv"],
        },
        "merged": [],
        "conflicts": [],
        "canMerge": True,
        "cannotMerge": None,
        "closedDomains": [],
        "beyondTheGlyph": [],
        "broughtBack": [],
        "partialMerges": [],
        "partlyMerged": False,
        "default": "main",
    }
    if cat is not None:
        data["catalog"] = cat
        data["left"] = len(cat["units"])
    data.update(extra)
    return data


def conflict(i):
    name = ideograph(i)
    return {"path": f"glyphs/{name}.json", "kind": "glyph", "glyph": name, "parts": ["layer light"]}


def dry(units=10, **extra):
    data = {
        "from": FROM,
        "into": INTO,
        "partial": True,
        "fromHead": FROM_HEAD,
        "intoHead": INTO_HEAD,
        "units": units,
        "conflicts": [],
        "resolved": [],
        "closedDomains": [],
        "cannotMerge": None,
        "blocking": None,
        "glyphs": [],
        "title": f"Merge {units} glyphs from {FROM} into {INTO} (partial)",
        "left": 3500,
        "added": [],
        "signalled": {},
        "unmatched": [],
        "inapplicable": [],
        "preset": None,
    }
    data.update(extra)
    return data


PRESETS = {
    "presets": [
        {
            "id": "hive:kerning-only",
            "name": "Kerning only",
            "scope": "hive",
            "version": 1,
            "selection": {
                "version": 1,
                "include": [{"type": "area", "area": "kerning"}],
                "exclude": [],
                "add": [],
                "remove": [],
            },
            "files": [],
            "inapplicable": [],
        },
        {
            "id": "p-jis",
            "name": "JIS list, kerning of these glyphs",
            "scope": "project",
            "version": 4,
            "selection": {
                "version": 1,
                "include": [
                    {"type": "list", "file": "f1"},
                    {"type": "area", "area": "kerning", "of": "selectedGlyphs"},
                ],
                "exclude": [{"type": "pattern", "pattern": "uni4E0*"}],
                "add": [],
                "remove": [],
            },
            "files": [{"id": "f1", "name": "jis1.txt", "version": 2}],
            "inapplicable": [],
        },
        {
            "id": "o-gb",
            "name": "GB 2312 approved",
            "scope": "organization",
            "owner": "uplustype",
            "version": 1,
            "selection": {
                "version": 1,
                "include": [
                    {"type": "glyphSet", "name": "GB 2312"},
                    {"type": "status", "status": 4},
                ],
                "exclude": [],
                "add": [],
                "remove": [],
            },
            "files": [],
            "inapplicable": [{"part": "include", "index": 0, "name": "GB 2312"}],
        },
    ],
    "default": "main",
    "glyphSets": [],
}

JIS_TEXT = (
    "# JIS level 1 (a part)\n"
    + "".join(chr(0x4E00 + i) + "\n" for i in range(150))
    + "U+9F00\nnoSuchGlyph\n"
)


def preset_preview(pid):
    if pid == "p-jis":
        return {
            "id": "p-jis",
            "name": "JIS list, kerning of these glyphs",
            "scope": "project",
            "version": 4,
            "selection": {
                "version": 1,
                "include": [
                    {
                        "type": "list",
                        "text": JIS_TEXT,
                        "file": {"id": "f1", "name": "jis1.txt", "version": 2, "sha256": "ab"},
                    },
                    {"type": "area", "area": "kerning", "of": "selectedGlyphs"},
                ],
                "exclude": [{"type": "pattern", "pattern": "uni4E0*"}],
                "add": [],
                "remove": [],
                "preset": {
                    "id": "p-jis",
                    "name": "JIS list, kerning of these glyphs",
                    "scope": "project",
                    "version": 4,
                },
            },
            "inapplicable": [],
            "glyphSetsToRead": [],
        }
    if pid == "o-gb":
        return {
            "id": "o-gb",
            "name": "GB 2312 approved",
            "scope": "organization",
            "version": 1,
            "selection": {
                "version": 1,
                "include": [{"type": "status", "status": 4}],
                "exclude": [],
                "add": [],
                "remove": [],
            },
            "inapplicable": [
                {
                    "part": "include",
                    "index": 0,
                    "type": "glyphSet",
                    "name": "GB 2312",
                    "reason": "This project has no glyph set called GB 2312.",
                }
            ],
            "glyphSetsToRead": [],
        }
    raise KeyError(pid)


# --- the page ---------------------------------------------------------------------------

# A Fontra-like page with a fake server: `fake.answers["METHOD path"]` is a
# list of [status, body] answered in turn (the last one again and again);
# merge-preview answers by its query; every call is in window.calls.
PAGE = """<!doctype html><html><head>
<script src="/views/register.js"></script>
<script>
  window.__hiveViewsNoAutoStart = true;
  window.calls = [];
  window.fake = %(fake)s;
  const realFetch = window.fetch.bind(window);
  window.fetch = async (url, options = {}) => {
    const parsed = new URL(url, location.href);
    const path = parsed.pathname;
    if (!path.startsWith("/api/")) return realFetch(url, options);
    const method = options.method || "GET";
    const body = options.body ? JSON.parse(options.body) : null;
    const query = Object.fromEntries(parsed.searchParams);
    window.calls.push({ path, method, body, query });
    const json = (data, status = 200) =>
      new Response(typeof data === "string" ? data : JSON.stringify(data), { status });
    const key = `${method} ${path}`;
    if (fake.answers[key]) {
      const list = fake.answers[key];
      const [status, data] = list.length > 1 ? list.shift() : list[0];
      return json(data, status);
    }
    if (path === "/api/hive/me") return json(fake.me);
    if (path.endsWith("/merge-preview")) {
      if (query.preset) return json({ ...fake.everything, preset: fake.presetPreviews[query.preset] });
      return json(query.units === "0" ? fake.everything : fake.withCatalog);
    }
    if (path.endsWith("/merge-presets")) return json(fake.presets);
    if (path.endsWith("/glyph")) {
      const name = query.glyph;
      if (!(name in fake.catalogGlyphs)) return new Response("", { status: 404 });
      const width = query.ref === "%(intoHead)s" ? 300 : 500;
      return json({ name, sources: [{ name: "Light", layerName: "light" }],
        layers: { light: { glyph: { xAdvance: 1000, path: { contours: [{ isClosed: true,
          points: [{x: 100, y: 0}, {x: width, y: 0}, {x: width, y: 700}, {x: 100, y: 700}] }] } } } } });
    }
    if (path.endsWith("/glyph-outline")) {
      const width = query.ref === "%(intoHead)s" ? 300 : 500;
      return json({ xAdvance: 1000, contours: [{ isClosed: true,
        points: [{x: 100, y: 0}, {x: width, y: 0}, {x: width, y: 700}, {x: 100, y: 700}] }], missing: [], errors: [] });
    }
    if (path.endsWith("/font-axes")) return new Response("", { status: 404 });
    if (path.endsWith("/branches")) return json(fake.branches);
    if (path.endsWith("/access")) return json(fake.access);
    if (path.endsWith("/presence")) return json({ others: [] });
    if (path.endsWith("/members")) return json({ members: [], canManage: false, you: "mei", roles: [] });
    if (path.endsWith("/snapshots")) return json({ snapshots: [] });
    return new Response("", { status: 404 });
  };
</script>
</head><body>
<div class="top-bar-container">
  <div class="menubar">Fontra File Edit</div>
  <div id="fontra-project-name">Mutator</div>
</div>
</body></html>"""


def branches(current_can_edit=True):
    def branch(name, **extra):
        data = {
            "name": name,
            "head": "1" * 40,
            "isDefault": name == "main",
            "time": 1764000000,
            "author": "Ana López",
            "message": "Edit",
            "ahead": 0 if name == "main" else 9,
            "behind": 0 if name == "main" else 2,
            "merged": False,
            "createdBy": "ana",
            "createdByName": "Ana López",
            "open": False,
            "canEdit": True,
            "partlyMerged": False,
            "left": None,
        }
        data.update(extra)
        return data

    return {
        "default": "main",
        "branches": [
            branch("main"),
            branch(FROM, partlyMerged=True, left=150),
            branch(
                "leo/kana",
                createdBy="leo",
                createdByName="Leo Martin",
                canEdit=current_can_edit,
                cannotEdit=(
                    None if current_can_edit else "This branch is Ana López's. Ask them to add you."
                ),
            ),
        ],
        "archived": [],
        "you": "leo",
        "can": {"create": True, "delete": False, "merge": False},
    }


def fake(cat, **extra):
    data = {
        "me": {"user": {"username": "mei", "name": "Mei Chen", "email": "m@x"}, "accounts": True},
        "access": {"role": "manager", "capabilities": ["read", "edit", "merge", "branch"]},
        "answers": {},
        "everything": preview(),
        "withCatalog": preview(cat),
        "presets": PRESETS,
        "presetPreviews": {"p-jis": preset_preview("p-jis"), "o-gb": preset_preview("o-gb")},
        "catalogGlyphs": {name: True for name in cat["glyphs"]},
        "branches": branches(),
    }
    data.update(extra)
    return data


@pytest.fixture(scope="module")
def browser_and_url():
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=os.fspath(CLIENT_DIR)
    )
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with playwright_sync.sync_playwright() as p:
            options = {"executable_path": CHROMIUM} if os.path.exists(CHROMIUM) else {}
            try:
                browser = p.chromium.launch(**options)
            except Exception as error:
                pytest.skip(f"no Chromium for Playwright: {error}")
            yield browser, f"http://127.0.0.1:{server.server_address[1]}"
            browser.close()
    finally:
        server.shutdown()


@pytest.fixture(scope="module")
def cat():
    return catalog()


def open_page(browser_and_url, data, project="Mutator@leo/kana"):
    browser, base = browser_and_url
    page = browser.new_page(viewport={"width": 1300, "height": 1000})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(
        re.compile(r".*/editor\.html.*"),
        lambda route: route.fulfill(
            content_type="text/html",
            body=PAGE % {"fake": json.dumps(data), "intoHead": INTO_HEAD},
        ),
    )
    page.goto(f"{base}/editor.html?project={project}")
    page.evaluate("""async () => { window.hiveModule = await import('/views/hive-views.js'); }""")
    page.errors = errors
    return page


def open_dialog(page, mode="everything", **options):
    """openMergeDialog as the pill opens it (merge FROM into main)."""
    page.evaluate(
        """([mode, options]) => {
          window.merged = [];
          window.dialog = window.hiveModule.openMergeDialog('Mutator', {
            from: options.from || 'ana/round2', into: options.into || 'main', mode,
            defaultBranch: 'main', take: !!options.take,
            onDone: (done) => window.merged.push(done), onMerged: () => window.merged.push('open'),
          });
        }""",
        [mode, options],
    )


def start_pill(page):
    """Hive's view script as at the end of Fontra's editor page."""
    page.evaluate("""async () => {
      window.editorController = {sceneSettings: {selectedGlyphName: 'A'},
        fontController: {backendInfo: {projectManagerFeatures: {}}, glyphMap: {}}};
      window.hive = await window.hiveModule.start();
    }""")


def calls(page, method=None, ending=""):
    return [
        c
        for c in page.evaluate("calls")
        if (method is None or c["method"] == method) and c["path"].endswith(ending)
    ]


def only(page):
    page.click(".hive-merge label.mode-choice:has-text('Only')")
    page.wait_for_selector(".merge-only .only-main:not([hidden])", timeout=20000)
    wait_resolved(page)


def wait_resolved(page, n=None):
    page.wait_for_function(
        "n => { const d = document.querySelector('.merge-only'); return d && d.dataset.resolved"
        " && (n === null || Number(d.dataset.resolved) >= n); }",
        arg=n,
    )


def sentence(page):
    return page.inner_text(".merge-only .sentence")


def set_rules(page, selection):
    """A selection as the rules would make it (the rules' own controls are
    tested below)."""
    before = page.evaluate("Number(document.querySelector('.merge-only').dataset.resolved || 0)")
    page.evaluate(
        "s => (window.dialog || document.querySelector('.hive-merge')).hiveOnly.setSelection(s)",
        selection,
    )
    wait_resolved(page, before + 1)


def wait_ready(page):
    page.wait_for_function(
        "() => document.querySelector('.merge-only') && document.querySelector('.merge-only').dataset.ready === 'yes'"
    )


SEL = lambda include=(), exclude=(), add=(), remove=(): {  # noqa: E731
    "version": 1,
    "include": list(include),
    "exclude": list(exclude),
    "add": list(add),
    "remove": list(remove),
}
CJK = {"type": "unicode", "block": "CJK Unified Ideographs"}


# --- Everything, as it was ----------------------------------------------------------------


def test_everything_is_the_dialog_as_it_was(browser_and_url, cat):
    page = open_page(browser_and_url, fake(cat))
    open_dialog(page)
    page.wait_for_selector(".hive-merge .merge-everything ul.merge-facts")
    text = page.inner_text(".hive-merge .merge-everything")
    assert "9 changes on ana/round2; main has 2 of its own since they parted." in text
    # The preview without the catalog: Only… asks for it.
    [asked] = calls(page, "GET", "/merge-preview")
    assert asked["query"] == {"from": FROM, "into": INTO, "units": "0"}
    assert page.is_checked(".hive-merge input[value=everything]")
    page.click(".hive-merge .merge-everything button.blue")
    page.wait_for_function("calls.some(c => c.path.endsWith('/merge') && c.method === 'POST')")
    [post] = calls(page, "POST", "/merge")
    # No selection: the whole branch, as always.
    assert post["body"] == {"resolutions": {}}
    assert post["query"]["fromHead"] == FROM_HEAD
    assert page.errors == []
    page.close()


def test_only_reads_the_catalog_says_so_and_can_be_cancelled(browser_and_url, cat):
    data = fake(cat)
    # The first look takes a while: answered after a 429 (the person's two
    # places in the history work), as the server does.
    data["answers"]["GET /api/hive/projects/Mutator/merge-preview"] = [
        [200, preview()],
        [429, "Busy"],
        [200, preview(cat)],
    ]
    page = open_page(browser_and_url, data)
    page.evaluate(
        "window.editorController = {fontController: {glyphMap: Object.fromEntries(Array.from({length: 63675}, (_, i) => ['g' + i, []]))}}"
    )
    open_dialog(page)
    page.wait_for_selector(".hive-merge .merge-everything ul.merge-facts")
    page.click(".hive-merge label.mode-choice:has-text('Only')")
    page.wait_for_selector(".merge-only .reading")
    assert page.inner_text(".merge-only .reading") == "Reading 63,675 glyphs…"
    page.wait_for_selector(".merge-only .only-main:not([hidden])", timeout=20000)
    asked = calls(page, "GET", "/merge-preview")
    assert [c["query"].get("units") for c in asked] == ["0", None, None]
    page.close()

    # Cancel: back to Everything, the dialog still open.
    data = fake(cat)
    page = open_page(browser_and_url, data)
    page.evaluate("""() => { const f = window.fetch; window.fetch = (url, o) =>
        String(url).includes('merge-preview') && !String(url).includes('units=0')
          ? new Promise((_, reject) => o.signal.addEventListener('abort', () => reject(new DOMException('a', 'AbortError'))))
          : f(url, o); }""")
    open_dialog(page)
    page.click(".hive-merge label.mode-choice:has-text('Only')")
    page.wait_for_selector(".merge-only .cancel-reading")
    page.click(".merge-only .cancel-reading")
    page.wait_for_selector(".hive-merge .merge-everything:not([hidden])")
    assert page.is_checked(".hive-merge input[value=everything]")
    assert page.query_selector(".hive-dialog") is not None
    assert page.errors == []
    page.close()


# --- the selection: rules, presets, the sentence, the numbers --------------------------------


def test_rules_with_an_exception_the_sentence_and_the_numbers(browser_and_url, cat):
    page = open_page(browser_and_url, fake(cat))
    open_dialog(page)
    only(page)
    assert sentence(page) == "Nothing taken yet: ana/round2 changed 3,005 glyphs, font info and kerning"
    assert (
        page.inner_text(".merge-only .why")
        == "Nothing chosen: a preset, a rule, or glyphs in the grid."
    )
    assert page.is_disabled(".merge-only .merge-selected")
    # A rule by its controls: the block with the most changed glyphs first.
    page.click(".merge-only .add-rule[data-part=include]")
    wait_resolved(page, 2)
    assert page.input_value(".merge-only .rule-part.include .rule select.rule-type") == "unicode"
    # The block's 3,000 ideographs and the one made on the branch.
    assert sentence(page) == "Takes 3,001 of 3,005 changed glyphs · no font info · no kerning"
    # An exception: a pattern, typed.
    page.click(".merge-only .add-rule[data-part=exclude]")
    assert page.input_value(".merge-only .rule-part.exclude .rule select.rule-value") == "starts"
    page.fill(".merge-only .rule-part.exclude .rule input.rule-text", "uni4E0")
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.startsWith('Takes 2,985')"
    )
    # Kerning of these glyphs: a rule of the "Beyond the glyph" kind.
    page.click(".merge-only .add-rule[data-part=include]")
    page.select_option(".merge-only .rule-part.include .rule:nth-child(2) select.rule-type", "area")
    page.select_option(
        ".merge-only .rule-part.include .rule:nth-child(2) select.rule-value",
        "kerning:selectedGlyphs",
    )
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.includes('kerning of these')"
    )
    assert (
        sentence(page)
        == "Takes 2,985 of 3,005 changed glyphs · kerning of these glyphs · no font info"
    )
    numbers = page.eval_on_selector_all(
        ".merge-only ul.categories li",
        "ls => ls.map(l => [l.dataset.area, l.querySelector('.count').textContent, l.querySelector('.domain').textContent])",
    )
    assert ["glyphs", "2,985 of 3,005", "Glyphs"] in numbers
    assert ["kerning", "44 of 60", "Kerning"] in numbers
    assert ["fontInfo", "0 of 1", "Font settings"] in numbers
    assert page.errors == []
    page.close()


def test_a_closed_domain_is_red_and_its_part_left_out_merges(browser_and_url, cat):
    data = fake(cat)
    data["withCatalog"] = preview(
        cat,
        canMerge=False,
        closedDomains=["kerning"],
        cannotMerge="Kerning is kept to some people on this project. Ask a manager.",
    )
    data["answers"]["POST /api/hive/projects/Mutator/merge"] = [[200, dry(3000)]]
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    assert (
        page.get_attribute(".merge-only ul.categories li[data-area=kerning]", "class").strip()
        == "closed"
    )
    set_rules(page, SEL([CJK]))
    wait_ready(page)
    assert page.inner_text(".merge-only .merge-selected") == "Merge 3,001 glyphs into main"
    # Taking the kerning too: the server's dry run says no.
    data_closed = dry(
        3060,
        closedDomains=["kerning"],
        cannotMerge="Kerning is kept to some people on this project. Ask a manager.",
    )
    page.evaluate(
        "d => { fake.answers['POST /api/hive/projects/Mutator/merge'] = [[200, d]]; }", data_closed
    )
    set_rules(page, SEL([CJK, {"type": "area", "area": "kerning"}]))
    page.wait_for_function(
        "document.querySelector('.merge-only .why').textContent.startsWith('Kerning is kept')"
    )
    assert page.is_disabled(".merge-only .merge-selected")
    page.close()


def test_a_preset_its_lists_and_what_it_cannot_apply_here(browser_and_url, cat):
    data = fake(cat)
    data["answers"]["POST /api/hive/projects/Mutator/merge"] = [[200, dry(134)]]
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    groups = page.eval_on_selector_all(
        ".merge-only .preset-menu optgroup",
        "gs => gs.map(g => [g.label, [...g.children].map(o => o.textContent)])",
    )
    assert groups == [
        ["Hive", ["Kerning only"]],
        ["This project", ["JIS list, kerning of these glyphs"]],
        ["Organization · uplustype", ["GB 2312 approved · a rule left out here"]],
    ]
    page.select_option(".merge-only .preset-menu", "p-jis")
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.startsWith('Takes 134')"
    )
    [asked] = [c for c in calls(page, "GET", "/merge-preview") if c["query"].get("preset")]
    assert asked["query"] == {"from": FROM, "into": INTO, "units": "0", "preset": "p-jis"}
    # 150 characters, less uni4E00..uni4E0F; kerning of these glyphs.
    assert (
        sentence(page) == "Takes 134 of 3,005 changed glyphs · kerning of these glyphs · no font info"
    )
    # The list from the preset is said, not edited; what matched nothing, as text.
    assert (
        page.inner_text(".merge-only .rule[data-type=list] .rule-file")
        == "jis1.txt (from the preset)"
    )
    page.click(".merge-only details.unmatched summary")
    assert page.inner_text(".merge-only details.unmatched summary") == (
        "the list jis1.txt: 2 entries matched no glyph"
    )
    wait_ready(page)
    page.click(".merge-only .merge-selected")
    page.wait_for_function("window.merged.length")
    merge = [c for c in calls(page, "POST", "/merge") if not c["body"].get("dryRun")][-1]
    # The preset at the version of the look, its lists read by the server.
    assert merge["body"]["preset"] == {"id": "p-jis", "version": 4}
    assert "selection" not in merge["body"]
    # A preset of the organization with a glyph set this project lacks.
    page.close()
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    page.select_option(".merge-only .preset-menu", "o-gb")
    page.wait_for_selector(".merge-only .preset-note:has-text('Left out')")
    assert page.inner_text(".merge-only .preset-note") == (
        "Left out here: This project has no glyph set called GB 2312."
    )
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.startsWith('Takes 200')"
    )
    # Changed by hand: the preset stays, the selection goes with it.
    page.click(".merge-only .rule-part.include .rule .remove")
    page.wait_for_function(
        "document.querySelector('.merge-only .preset-menu option:checked').textContent.includes('changed')"
    )
    set_rules(page, SEL([CJK]))
    wait_ready(page)
    last = calls(page, "POST", "/merge")[-1]
    assert last["body"]["preset"] == {"id": "o-gb", "version": 1}
    assert last["body"]["selection"]["include"] == [CJK]
    assert page.errors == []
    page.close()


# --- the grid ---------------------------------------------------------------------------


def test_the_grid_is_virtualized_and_draws_on_demand(browser_and_url, cat):
    page = open_page(browser_and_url, fake(cat))
    open_dialog(page)
    only(page)
    headers = page.eval_on_selector_all(
        ".merge-only .group-header .group-name", "h => h.map(e => e.textContent)"
    )
    assert headers[:3] == ["Kangxi Radicals", "Hiragana", "CJK Unified Ideographs"]
    cells = page.eval_on_selector_all(".merge-only .cell", "c => c.length")
    # 3,005 changed glyphs, a few rows of them in the page.
    assert 0 < cells < 250
    page.wait_for_function("calls.filter(c => c.path.endsWith('/glyph')).length > 10")
    page.wait_for_timeout(300)
    fetched = len(calls(page, "GET", "/glyph"))
    assert fetched < 250
    # Scrolled far down: other glyphs, still few elements, drawn as they come.
    page.eval_on_selector(".merge-only .grid", "g => g.scrollTop = g.scrollHeight / 2")
    page.wait_for_timeout(200)
    names = page.eval_on_selector_all(".merge-only .cell", "c => c.map(e => e.dataset.glyph)")
    assert "uni4E00" not in names and len(names) < 250
    assert any(n > "uni5000" for n in names)
    page.wait_for_function(
        "() => [...document.querySelectorAll('.merge-only .cell canvas')].filter(c => c.hiveOutline).length > 5"
    )
    # Each glyph and commit asked once.
    paths = [c["query"]["glyph"] + c["query"]["ref"] for c in calls(page, "GET", "/glyph")]
    assert len(paths) == len(set(paths))
    # A group's box: by a rule; a cell's: by hand.
    page.eval_on_selector(".merge-only .grid", "g => g.scrollTop = 0")
    page.wait_for_timeout(100)
    page.click(".merge-only .group-header[data-group='Hiragana'] input.group-box")
    wait_resolved(page)
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.startsWith('Takes 3 of')"
    )
    assert page.evaluate("window.dialog.hiveOnly.state.selection.include") == [
        {"type": "unicode", "block": "Hiragana"}
    ]
    page.click(".merge-only .cell[data-glyph=kana1] input.cell-box")
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.startsWith('Takes 2 of')"
    )
    assert page.evaluate("window.dialog.hiveOnly.state.selection.remove") == ["kana1"]
    assert page.evaluate(
        "document.querySelector(\".merge-only .group-header[data-group='Hiragana'] input\").indeterminate"
    )
    assert page.inner_text(".merge-only .by-hand").startswith("By hand: 1 glyph left out.")
    # Folding a group.
    page.click(".merge-only .group-header[data-group='Hiragana'] .toggle")
    assert page.query_selector(".merge-only .cell[data-glyph=kana0]") is None
    assert page.errors == []
    page.close()


def test_a_glyph_side_by_side_with_its_sources(browser_and_url, cat):
    page = open_page(browser_and_url, fake(cat))
    open_dialog(page)
    only(page)
    page.click(".merge-only .cell[data-glyph=uni4E05]")
    page.wait_for_selector(".merge-only .compare:not([hidden])")
    assert page.inner_text(".merge-only .compare-head b") == "uni4E05"
    assert "U+4E05 · changed on ana/round2 · by Ana López" in page.inner_text(
        ".merge-only .compare-head small"
    )
    assert page.eval_on_selector_all(
        ".merge-only .compare figcaption", "f => f.map(e => e.textContent)"
    ) == [FROM, INTO]
    chips = page.eval_on_selector_all(".merge-only .source-chip", "c => c.map(e => e.textContent)")
    assert chips == ["LightValidated", "BoldChecking-1"]
    # Both sides drawn, each from its own commit.
    page.wait_for_function(
        "() => [...document.querySelectorAll('.merge-only .compare canvas')].every(c => c.hiveOutline)"
    )
    widths = page.eval_on_selector_all(
        ".merge-only .compare canvas",
        "cs => cs.map(c => Math.max(...c.hiveOutline.contours[0].points.map(p => p.x)))",
    )
    assert widths == [500, 300]
    refs = {
        c["query"]["ref"] for c in calls(page, "GET", "/glyph") if c["query"]["glyph"] == "uni4E05"
    }
    assert refs == {FROM_HEAD, INTO_HEAD}
    page.close()


# --- what travels with the selection, the conflicts --------------------------------------------


def test_dependencies_added_signalled_and_blocking(browser_and_url, cat):
    data = fake(cat)
    blocking = (
        "uni4E00 has a source for Bold, which main after this merge would not have. "
        "Take Axes and sources too, or leave these changes out."
    )
    data["answers"]["POST /api/hive/projects/Mutator/merge"] = [[200, dry(3, blocking=blocking)]]
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    # A glyph made on the branch: its glyph info travels with it.
    set_rules(page, SEL(add=["uni9FA0"]))
    assert (
        "Taken along, so that the font holds together: their rows of glyph info (uni9FA0)."
        in page.inner_text(".merge-only .deps")
    )
    # Components changed and not chosen; a component used on main.
    set_rules(page, SEL([{"type": "pattern", "pattern": "uni4E0*"}]))
    deps = page.inner_text(".merge-only .deps")
    assert (
        "2 selected glyphs use components changed on this branch that you didn't select: rad05."
        in deps
    )
    page.click(".merge-only .add-components")
    page.wait_for_function(
        "document.querySelector('.merge-only .deps').textContent.includes('rad05 is used by 486 glyphs on main')"
    )
    assert page.evaluate("window.dialog.hiveOnly.state.selection.add") == ["rad05"]
    # Blocking, from the server's dry run, once the selection is still.
    page.wait_for_selector(".merge-only .dep-blocking")
    assert page.inner_text(".merge-only .dep-blocking") == blocking
    assert page.is_disabled(".merge-only .merge-selected")
    assert page.inner_text(".merge-only .why") == blocking
    dry_runs = [c for c in calls(page, "POST", "/merge") if c["body"].get("dryRun")]
    # Asked when the selection was still: not for each change.
    assert 1 <= len(dry_runs) <= 3
    assert dry_runs[-1]["body"]["selection"]["add"] == ["rad05"]
    page.close()


def test_conflicts_by_group_everywhere_and_one_by_one(browser_and_url, cat):
    data = fake(cat)
    data["answers"]["POST /api/hive/projects/Mutator/merge"] = [
        [200, dry(3100, conflicts=[conflict(i) for i in range(12)])],
    ]
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    set_rules(page, SEL([CJK]))
    page.wait_for_selector(".merge-only .conflicts h4")
    assert page.inner_text(".merge-only .conflicts h4") == (
        "12 conflicts among the changes you chose: changed differently on both sides. 12 still to choose."
    )
    assert page.inner_text(".merge-only .why") == "Choose a side for 12 conflicts first."
    assert page.eval_on_selector_all(
        ".merge-only .everywhere", "b => b.map(e => e.textContent)"
    ) == ["Branch everywhere", "Main everywhere"]
    # One by one: drawn, both sides.
    page.click(
        ".merge-only .merge-conflict[data-path='glyphs/uni4E00.json'] .side[data-side=theirs]"
    )
    assert "11 still to choose" in page.inner_text(".merge-only .conflicts h4")
    # By group: the block's rule, a side.
    page.evaluate(
        "d => { fake.answers['POST /api/hive/projects/Mutator/merge'] = [[200, d]]; }",
        dry(3100, conflicts=[], resolved=[dict(conflict(i), side="theirs") for i in range(12)]),
    )
    page.click(
        ".merge-only .conflict-group[data-group='CJK Unified Ideographs'] .side-pick[data-side=theirs]"
    )
    assert "All chosen." in page.inner_text(".merge-only .conflicts h4")
    wait_ready(page)
    body = calls(page, "POST", "/merge")[-1]["body"]
    assert body["resolveGroups"] == [{"rule": CJK, "side": "theirs"}]
    assert body["resolutions"] == {"glyphs/uni4E00.json": "theirs"}
    # A side chosen stays readable: the dialog's own look, not white on pale
    # blue (Jérémie, 30 Nov.).
    colors = page.eval_on_selector(
        ".merge-only .merge-conflict[data-path='glyphs/uni4E00.json'] .side.chosen",
        "b => [getComputedStyle(b).color, getComputedStyle(b).backgroundColor]",
    )
    assert colors[0] != "rgb(255, 255, 255)"
    chosen_pick = ".merge-only .conflict-group .side-pick.chosen"
    assert page.eval_on_selector(chosen_pick, "b => getComputedStyle(b).color") == "rgb(255, 255, 255)"
    assert page.eval_on_selector(chosen_pick, "b => getComputedStyle(b).backgroundColor") == "rgb(68, 102, 255)"
    # Everywhere.
    page.click(".merge-only .everywhere[data-side=ours]")
    wait_ready(page)
    assert calls(page, "POST", "/merge")[-1]["body"]["resolveAll"] == "ours"
    # The conflicts stay listed once chosen (the server says them resolved).
    assert len(page.query_selector_all(".merge-only .merge-conflict")) == 12
    assert page.inner_text(".merge-only .merge-selected") == "Merge 3,001 glyphs into main"
    page.close()


# --- the button, the merge, the 409 --------------------------------------------------------


def test_merged_partly_and_what_is_left(browser_and_url, cat):
    data = fake(cat)
    done = dry(
        150, glyphs=[ideograph(i) for i in range(150)], head="9" * 40, left=150, merged=False
    )
    data["answers"]["POST /api/hive/projects/Mutator/merge"] = [[200, dry(150)], [200, done]]
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    set_rules(page, SEL([{"type": "list", "text": "\n".join(chr(0x4E00 + i) for i in range(150))}]))
    wait_ready(page)
    assert page.inner_text(".merge-only .merge-selected") == "Merge 150 glyphs into main"
    page.click(".merge-only .merge-selected")
    page.wait_for_selector(".merge-only .left-line")
    assert (
        page.inner_text(".merge-only .left-line") == "ana/round2: partly merged · 150 changes left"
    )
    assert page.inner_text(".merge-only .open-target") == "Open main"
    page.click(".merge-only .open-target")
    assert page.evaluate("window.merged.length") == 2
    # The branch's state, in the pill's menu and the project's page.
    assert (
        page.evaluate(
            "window.hiveModule.compareWithDefault({ahead: 9, behind: 2, partlyMerged: true, left: 150}, 'main')"
        )
        == "partly merged · 150 changes left · 2 behind main"
    )
    assert (
        page.evaluate(
            "window.hiveModule.compareWithDefault({ahead: 9, behind: 0, partlyMerged: true, left: 0}, 'main')"
        )
        == "merged into main"
    )
    page.close()


def test_a_409_says_look_again_and_does_it(browser_and_url, cat):
    data = fake(cat)
    data["answers"]["POST /api/hive/projects/Mutator/merge"] = [
        [200, dry(3000)],
        [409, "The branches changed since the preview: look again."],
        [200, dry(3000)],
    ]
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    set_rules(page, SEL([CJK]))
    wait_ready(page)
    page.click(".merge-only .merge-selected")
    page.wait_for_selector(".merge-only .look-again")
    assert page.inner_text(".merge-only .merge-error").startswith(
        "The branches changed since this look: look again before merging."
    )
    assert page.is_disabled(".merge-only .merge-selected")
    before = len(calls(page, "GET", "/merge-preview"))
    page.click(".merge-only .look-again")
    page.wait_for_function(
        f"calls.filter(c => c.path.endsWith('/merge-preview')).length > {before}"
    )
    wait_ready(page)
    # The selection kept.
    assert page.evaluate("window.dialog.hiveOnly.state.selection.include") == [CJK]
    assert page.inner_text(".merge-only .merge-error") == ""
    # A preset changed since: the same.
    page.evaluate("""() => { fake.answers['POST /api/hive/projects/Mutator/merge'] = [
        [409, 'This preset changed since the preview: look again.'], [200, {}]]; }""")
    page.click(".merge-only .merge-selected")
    page.wait_for_selector(".merge-only .look-again")
    assert page.inner_text(".merge-only .merge-error").startswith(
        "This preset changed since the preview: look again."
    )
    page.close()


# --- Save as preset… ---------------------------------------------------------------------


def test_save_as_preset_with_a_long_list_as_a_file(browser_and_url, cat):
    data = fake(cat)
    hive = "/api/projects/uplustype/Mutator/merge-presets"
    data["answers"][f"GET {hive}"] = [
        [
            200,
            {
                "presets": [],
                "canChange": True,
                "organization": {"login": "uplustype", "name": "U+Type", "canChange": False},
            },
        ]
    ]
    data["answers"][f"POST {hive}"] = [
        [201, {"preset": {"id": "p-new", "files": [{"id": "f-new"}]}}]
    ]
    data["answers"][f"PATCH {hive}/p-new"] = [[200, {"preset": {"id": "p-new"}}]]
    page = open_page(browser_and_url, data, project="uplustype/Mutator@leo/kana")
    page.evaluate("""() => window.dialog = window.hiveModule.openMergeDialog('uplustype/Mutator',
        {from: 'ana/round2', into: 'main', defaultBranch: 'main'})""")
    page.evaluate("""() => { const f = window.fetch; window.fetch = (url, o = {}) => f(
        String(url).replace('/projects/uplustype%2FMutator/', '/projects/Mutator/'), o); }""")
    only(page)
    long_list = "".join(chr(0x4E00 + i) + "\n" for i in range(3000)) * 10  # about 120 KB
    set_rules(
        page,
        SEL(
            [
                {"type": "glyphSet", "name": "JIS 1", "glyphs": ["uni4E00"]},
                {"type": "list", "text": long_list},
            ],
            [{"type": "pattern", "pattern": "*.vert"}],
        ),
    )
    page.click(".merge-only .save-preset")
    page.wait_for_selector(".merge-only .save-form input.preset-name")
    assert page.eval_on_selector_all(
        ".merge-only .preset-where option", "o => o.map(e => e.textContent)"
    ) == ["This project"]
    page.fill(".merge-only .save-form input.preset-name", "Round 2 <b>list</b>")
    page.click(".merge-only .save-form button")
    page.wait_for_selector(".merge-only .save-said:has-text('Saved')")
    assert (
        page.inner_text(".merge-only .save-said")
        == "Saved as “Round 2 <b>list</b>” in this project."
    )
    [post] = calls(page, "POST", hive)
    assert post["body"]["name"] == "Round 2 <b>list</b>"
    assert base64.b64decode(post["body"]["file"]["content"]).decode() == long_list
    assert post["body"]["file"]["name"] == "Round 2 blistb.txt"
    [patch] = calls(page, "PATCH", f"{hive}/p-new")
    # Glyph sets by their name; the list by its file.
    assert patch["body"]["selection"] == {
        "version": 1,
        "include": [{"type": "glyphSet", "name": "JIS 1"}, {"type": "list", "file": "f-new"}],
        "exclude": [{"type": "pattern", "pattern": "*.vert"}],
        "add": [],
        "remove": [],
    }
    # A short selection: in one call.
    page.evaluate(
        "() => { fake.answers['POST /api/projects/uplustype/Mutator/merge-presets'] = [[201, {preset: {id: 'p2'}}]]; }"
    )
    set_rules(page, SEL([CJK]))
    page.fill(".merge-only .save-form input.preset-name", "CJK")
    page.click(".merge-only .save-form button")
    page.wait_for_function(
        "calls.filter(c => c.method === 'POST' && c.path.endsWith('uplustype/Mutator/merge-presets')).length === 2"
    )
    assert calls(page, "POST", hive)[-1]["body"] == {"name": "CJK", "selection": SEL([CJK])}
    page.close()


def test_names_are_text(browser_and_url):
    trap = '<img src=x onerror="window.trapped=1">'
    cat = catalog(n=30)
    cat["glyphMap"][trap] = []
    cat["glyphs"][trap] = {
        "codePoints": [],
        "change": "created",
        "sources": {"light": source(trap, 0)},
        "components": [],
        "authors": [trap],
        "time": 1,
    }
    cat["units"].append({"key": ["glyph", trap], "area": "glyphs", "glyph": trap})
    data = fake(cat)
    data["presets"] = {"presets": [dict(PRESETS["presets"][1], name=trap)], "glyphSets": []}
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    page.eval_on_selector(".merge-only .grid", "g => g.scrollTop = g.scrollHeight")
    page.wait_for_selector(".merge-only .group-header[data-group='Without a code point']")
    page.click(f".merge-only .cell[data-glyph='{trap}']")
    page.wait_for_selector(".merge-only .compare:not([hidden])")
    set_rules(page, SEL([{"type": "list", "text": trap}]))
    page.wait_for_timeout(300)
    assert not page.evaluate("window.trapped")
    assert page.query_selector(".merge-only img") is None
    assert trap in page.inner_text(".merge-only .compare-head")
    page.close()


# --- Take from branch… -----------------------------------------------------------------------


def test_take_from_branch_in_the_pill(browser_and_url, cat):
    data = fake(cat)
    data["me"]["user"]["username"] = "leo"
    data["access"] = {"role": "designer", "capabilities": ["read", "edit", "branch"]}
    data["answers"]["POST /api/hive/projects/Mutator/merge"] = [[200, dry(3000, into="leo/kana")]]
    page = open_page(browser_and_url, data)
    start_pill(page)
    page.wait_for_selector(".hive-branch")
    page.click(".hive-branch")
    page.wait_for_selector(".hive-menu a.take-from")
    items = page.eval_on_selector_all(".hive-menu a", "as => as.map(a => a.textContent)")
    assert items.index("Take from branch…") == items.index("Update from main… (2 new)") + 1
    page.click(".hive-menu a.take-from")
    page.wait_for_selector(".hive-dialog select.take-branch")
    assert page.eval_on_selector_all(
        ".hive-dialog select.take-branch option", "o => o.map(e => e.value)"
    ) == ["main", FROM]
    page.select_option(".hive-dialog select.take-branch", FROM)
    page.click(".hive-dialog button:has-text('Look at its changes')")
    page.wait_for_selector(".merge-only .only-main:not([hidden])", timeout=20000)
    assert page.inner_text(".hive-merge h3") == "Take from “ana/round2” into “leo/kana”"
    asked = calls(page, "GET", "/merge-preview")[-1]
    assert asked["query"] == {"from": FROM, "into": "leo/kana"}
    wait_resolved(page)
    page.evaluate("s => document.querySelector('.hive-merge').hiveOnly.setSelection(s)", SEL([CJK]))
    wait_ready(page)
    assert page.inner_text(".merge-only .merge-selected") == "Take 3,001 glyphs from ana/round2"
    # Choices by side name the branches.
    assert page.evaluate(
        "document.querySelector('.hive-merge').hiveOnly.state.selection.include"
    ) == [CJK]
    post = calls(page, "POST", "/merge")[-1]
    assert post["query"]["into"] == "leo/kana" and post["body"]["dryRun"] is True
    assert page.errors == []
    page.close()


def test_take_from_branch_is_refused_on_a_branch_not_open_to_you(browser_and_url, cat):
    data = fake(cat, branches=branches(current_can_edit=False))
    page = open_page(browser_and_url, data)
    start_pill(page)
    page.wait_for_selector(".hive-branch")
    page.click(".hive-branch")
    page.wait_for_selector(".hive-menu a.take-from")
    assert "disabled" in page.get_attribute(".hive-menu a.take-from", "class")
    assert page.get_attribute(".hive-menu a.take-from", "title") == (
        "This branch is Ana López's. Ask them to add you."
    )
    page.close()


# --- the pure parts ---------------------------------------------------------------------------


def test_the_layout_and_the_words(browser_and_url, cat):
    page = open_page(browser_and_url, fake(cat))
    found = page.evaluate("""async () => {
      const m = await import('/merge/mergedialog.js');
      const groups = [{key: 'A', names: Array.from({length: 25}, (_, i) => 'a' + i)},
                      {key: 'B', names: ['b0']}];
      const {rows, height} = m.layoutRows(groups, 10);
      const folded = m.layoutRows(groups, 10, new Set(['A']));
      return {
        rows: rows.map(r => [r.type, r.top, (r.names || []).length]), height,
        folded: folded.rows.length,
        visible: m.visibleRows(rows, 40, 130),
        label: m.mergeLabel({counts: {glyphs: 312, areas: {glyphs: 400, kerning: 3, fontInfo: 1}}}, {from: 'bold', into: 'main'}),
        only: m.mergeLabel({counts: {glyphs: 0, areas: {kerning: 3}}}, {from: 'bold', into: 'main'}),
        take: m.mergeLabel({counts: {glyphs: 1, areas: {glyphs: 1}}}, {from: 'bold', into: 'leo', take: true}),
        block: m.blockOf(0x4E00, await (await fetch('/merge/unicode-blocks.json')).json()),
      };
    }""")
    assert found["rows"] == [
        ["header", 0, 0],
        ["cells", 32, 10],
        ["cells", 122, 10],
        ["cells", 212, 5],
        ["header", 302, 0],
        ["cells", 334, 1],
    ]
    assert found["height"] == 424
    assert found["folded"] == 3
    assert found["visible"] == [1, 2]
    assert found["label"] == "Merge 312 glyphs, kerning and font info into main"
    assert found["only"] == "Merge kerning into main"
    assert found["take"] == "Take 1 glyph from bold"
    assert found["block"] == "CJK Unified Ideographs"
    page.close()


def test_the_worker_and_the_page_agree(browser_and_url, cat):
    """The worker answers as the page's own resolution (mergeselect.js)."""
    page = open_page(browser_and_url, fake(cat))
    same = page.evaluate(
        """async (cat) => {
      const w = await import('/merge/mergeworker.js');
      const s = await import('/merge/mergeselect.js');
      const blocks = await s.loadUnicodeBlocks();
      const selection = {version: 1, include: [{type: 'unicode', block: 'CJK Unified Ideographs'},
        {type: 'area', area: 'kerning', of: 'selectedGlyphs'}], exclude: [{type: 'status', status: 4}], add: ['uni9FA0'], remove: []};
      const here = w.computeSelection(selection, w.prepareCatalog(cat), blocks);
      const worker = new Worker('/merge/mergeworker.js', {type: 'module'});
      const ready = new Promise(r => worker.onmessage = r);
      worker.postMessage({type: 'catalog', text: JSON.stringify({catalog: cat}), blocks});
      await ready;
      const answer = new Promise(r => worker.onmessage = (e) => r(e.data));
      worker.postMessage({type: 'resolve', id: 1, selection});
      const there = await answer;
      worker.terminate();
      const pick = (a) => JSON.stringify([a.units, a.added, a.counts, a.cells, a.unmatched]);
      return [pick(here) === pick(there), here.counts, here.cells['uni4E00'], here.cells['uni4E64'], here.cells['uni4F00']];
    }""",
        cat,
    )
    agree, counts, part, none, whole = same
    assert agree
    # uni4E00: its Light approved (left out), its Bold taken: in part;
    # uni4E64: its only source approved; uni4F00: not approved, taken.
    assert (part, none, whole) == (1, 0, 2)
    assert counts["areas"]["glyphInfo"] == 1  # the new glyph's row, along
    page.close()


def test_an_unnamed_source_is_said_by_its_font_source(browser_and_url):
    # A glyph source can be unnamed: its layer ("::fontra000") is no name.
    cat = catalog(n=30)
    light = cat["glyphs"]["uni4E05"]["sources"].pop("light")
    cat["glyphs"]["uni4E05"]["sources"]["::fontra000"] = dict(light, name="")
    for unit in cat["units"]:
        if unit["key"] == ["source", "uni4E05", "light"]:
            unit["key"] = ["source", "uni4E05", "::fontra000"]
    data = fake(cat)
    data["answers"]["POST /api/hive/projects/Mutator/merge"] = [
        [200, dry(30, conflicts=[dict(conflict(5), parts=["layer ::fontra000"])])]
    ]
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    page.click(".merge-only .cell[data-glyph=uni4E05]")
    page.wait_for_selector(".merge-only .compare:not([hidden])")
    chips = page.eval_on_selector_all(".merge-only .source-chip", "c => c.map(e => e.textContent)")
    assert chips == ["LightValidated", "BoldChecking-1"]
    set_rules(page, SEL([CJK]))
    page.wait_for_selector(".merge-only .merge-conflict")
    assert page.inner_text(".merge-only .merge-conflict .what small") == "source Light"
    page.close()


# --- R2d's re-check: the simpler rules -------------------------------------------------------

OLD_PRESET = {
    "id": "p-old",
    "name": "Old rules",
    "scope": "project",
    "version": 2,
    "selection": {
        "version": 1,
        "include": [
            {"type": "unicode", "block": "CJK Unified Ideographs"},
            {"type": "status", "statuses": [3, 4]},
        ],
        "exclude": [{"type": "pattern", "pattern": "uni4E0? uni4E1?"}],
        "add": [],
        "remove": [],
    },
    "files": [],
    # As the server lists it (mergepresets.summary).
    "inapplicable": [
        {"part": "include", "index": 1, "name": None},
        {"part": "exclude", "index": 0, "name": None},
    ],
}
OLD_PRESET_PREVIEW = {
    "id": "p-old",
    "name": "Old rules",
    "scope": "project",
    "version": 2,
    "selection": {
        "version": 1,
        "include": [{"type": "unicode", "block": "CJK Unified Ideographs"}],
        "exclude": [],
        "add": [],
        "remove": [],
        "preset": {"id": "p-old", "name": "Old rules", "scope": "project", "version": 2},
    },
    # As the server prepares it (mergepresets.prepare): why each is left out.
    "inapplicable": [
        {
            "part": "include",
            "index": 1,
            "type": "status",
            "name": None,
            "reason": "A status rule takes one status of the font.",
        },
        {
            "part": "exclude",
            "index": 0,
            "type": "pattern",
            "name": None,
            "reason": "A name pattern is a beginning or an end, with one star:"
            " uni4E* or *.vert (64 characters at most).",
        },
    ],
    "glyphSetsToRead": [],
}


def capture(page, name):
    """With HIVE_CAPTURES (check.sh), the dialog as Jérémie will see it."""
    folder = os.environ.get("HIVE_CAPTURES")
    if folder:
        pathlib.Path(folder).mkdir(parents=True, exist_ok=True)
        page.locator(".hive-merge").screenshot(path=os.path.join(folder, f"{name}.png"))


def rule_state(page, part, index):
    return page.evaluate(
        "([part, index]) => window.dialog.hiveOnly.state.selection[part][index]", [part, index]
    )


def test_the_simpler_rules_in_the_dialog(browser_and_url, cat):
    """A name pattern: "starts with" or "ends with" and its text (one star,
    put by the dialog); a status, a source, an author: one, from a menu; at
    most 20 rules; a preset in the old forms says which rules it leaves out."""
    presets = json.loads(json.dumps(PRESETS))
    presets["presets"].append(OLD_PRESET)
    data = fake(
        cat,
        presets=presets,
        presetPreviews={
            "p-jis": preset_preview("p-jis"),
            "o-gb": preset_preview("o-gb"),
            "p-old": OLD_PRESET_PREVIEW,
        },
    )
    page = open_page(browser_and_url, data)
    open_dialog(page)
    only(page)
    rule = ".merge-only .rule-part.{part} .rule:nth-child({n})"

    # Take: the block (the first rule), then the approved sources.
    page.click(".merge-only .add-rule[data-part=include]")
    wait_resolved(page, 2)
    page.click(".merge-only .add-rule[data-part=include]")
    page.select_option(rule.format(part="include", n=2) + " select.rule-type", "status")
    assert not page.eval_on_selector(rule.format(part="include", n=2) + " select.rule-value", "s => s.multiple")
    page.select_option(rule.format(part="include", n=2) + " select.rule-value", "4")
    assert rule_state(page, "include", 1) == {"type": "status", "status": 4}
    # A source, an author: one each.
    page.click(".merge-only .add-rule[data-part=include]")
    page.select_option(rule.format(part="include", n=3) + " select.rule-type", "source")
    page.select_option(rule.format(part="include", n=3) + " select.rule-value", "Bold")
    assert rule_state(page, "include", 2) == {"type": "source", "source": "Bold"}
    page.click(".merge-only .add-rule[data-part=include]")
    page.select_option(rule.format(part="include", n=4) + " select.rule-type", "author")
    page.select_option(rule.format(part="include", n=4) + " select.rule-value", "Leo Martin")
    assert rule_state(page, "include", 3) == {"type": "author", "author": "Leo Martin"}
    page.click(rule.format(part="include", n=4) + " button.remove")
    page.click(rule.format(part="include", n=3) + " button.remove")

    # Except: the names that end with "0" (a name pattern).
    page.click(".merge-only .add-rule[data-part=exclude]")
    pattern = rule.format(part="exclude", n=1)
    assert page.input_value(pattern + " select.rule-type") == "pattern"
    assert page.eval_on_selector_all(
        pattern + " select.rule-value option", "os => os.map(o => o.textContent)"
    ) == ["starts with", "ends with"]
    page.select_option(pattern + " select.rule-value", "ends")
    # A star typed is not a second star: the dialog puts the one there is.
    page.type(pattern + " input.rule-text", "*0*")
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.includes('changed glyphs')"
        " && window.dialog.hiveOnly.state.selection.exclude[0].pattern === '*0'"
    )
    assert page.input_value(pattern + " input.rule-text") == "0"
    wait_resolved(page)
    page.wait_for_timeout(300)
    capture(page, "01-rules")
    taken = page.evaluate("window.dialog.hiveOnly.state.selection")
    assert taken["include"][1] == {"type": "status", "status": 4}
    assert taken["exclude"] == [{"type": "pattern", "pattern": "*0"}]
    assert not sentence(page).startswith("A name pattern")

    # 20 rules at most: the buttons say so.
    set_rules(page, SEL([CJK] * 15, [{"type": "pattern", "pattern": "uni4E0*"}] * 5))
    for part in ("include", "exclude"):
        button = f".merge-only .add-rule[data-part={part}]"
        assert page.is_disabled(button)
        assert page.get_attribute(button, "title") == (
            "20 rules at most: a list or a glyph set holds many names in one rule."
        )
    # Beyond (a selection set otherwise): said, as the server says it.
    page.evaluate("s => window.dialog.hiveOnly.setSelection(s)", SEL([CJK] * 21))
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.startsWith('This selection has too many rules')"
    )
    assert sentence(page) == (
        "This selection has too many rules: 21 (20 at most). Use a list or a glyph set for many names."
    )

    # A preset in the old forms: the rules it cannot read are said.
    groups = page.eval_on_selector_all(
        ".merge-only .preset-menu optgroup",
        "gs => gs.map(g => [g.label, [...g.children].map(o => o.textContent)])",
    )
    assert ["This project", ["JIS list, kerning of these glyphs", "Old rules · 2 rules left out here"]] in groups
    page.select_option(".merge-only .preset-menu", "p-old")
    page.wait_for_function(
        "document.querySelector('.merge-only .preset-note').textContent.includes('Left out here')"
    )
    note = page.inner_text(".merge-only .preset-note")
    assert "Left out here: A status rule takes one status of the font." in note
    assert "Left out here: A name pattern is a beginning or an end" in note
    wait_resolved(page)
    page.wait_for_timeout(300)
    assert page.evaluate("window.dialog.hiveOnly.state.selection.include") == [CJK]
    capture(page, "02-old-preset")
    assert page.errors == []
    page.close()
