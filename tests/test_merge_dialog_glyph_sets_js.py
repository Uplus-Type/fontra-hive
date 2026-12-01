"""The merge dialog on the project's page, which has no font open (R2d,
correctifs 2): a preset that names a project glyph set is applied there.
The page reads the glyph set at the address the server gave
(merge-presets, merge-preview with the preset), never the server, as
Fontra's overview reads it (here a data: address), with its options (a
header, a column of decimal code points, comment characters). In a
headless browser, on the real home page with a mocked server. Skipped
without Playwright."""

import json
import urllib.parse

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

from test_account_js import CLIENT_DIR, browser_and_url  # noqa: E402,F401
from test_home_js import BRANCHES, answers, project  # noqa: E402
from test_merge_dialog_js import catalog, dry, ideograph, preview  # noqa: E402

HIVE = "/api/hive/projects/uplustype%2FMutator"
FROM = "bold"

# JIS 1, as a glyph set of Fontra: a table with a header (its first line,
# as in Fontra), the code points in decimal, a comment, and a line that
# names nothing. 130 ideographs (all 60 kerning pairs of the catalog).
JIS1_TEXT = (
    "glyph\tdecimal\tnote\n"
    "% JIS level 1, a part\n"
    + "".join(f"\t{0x4E00 + i}\tkanji {i}\n" for i in range(130))
    + "nothing\t\t% no code point, no such glyph\n"
)
JIS1 = {
    "name": "JIS 1",
    "url": "data:text/plain;charset=utf-8," + urllib.parse.quote(JIS1_TEXT),
    "dataFormat": "tsv/csv",
    "commentChars": "%",
    "hasHeader": True,
    "glyphNameColumn": "glyph",
    "codePointColumn": "decimal",
    "codePointIsDecimal": True,
}

KERNING_OF_THESE = {"type": "area", "area": "kerning", "of": "selectedGlyphs"}

PRESET = {
    "id": "o-jis1",
    "name": "JIS 1 and its kerning",
    "scope": "organization",
    "owner": "uplustype",
    "version": 3,
    "selection": {
        "version": 1,
        "include": [{"type": "glyphSet", "name": "JIS 1"}, KERNING_OF_THESE],
        "exclude": [],
        "add": [],
        "remove": [],
    },
    "files": [],
    "inapplicable": [],
}

# The server's preview with the preset: the glyph set taken out of the
# selection (the browser reads it), with what the target's font says of it.
PRESET_PREVIEW = {
    "id": "o-jis1",
    "name": "JIS 1 and its kerning",
    "scope": "organization",
    "version": 3,
    "selection": {
        "version": 1,
        "include": [KERNING_OF_THESE],
        "exclude": [],
        "add": [],
        "remove": [],
        "preset": {"id": "o-jis1", "name": "JIS 1 and its kerning", "scope": "organization", "version": 3},
    },
    "inapplicable": [],
    "glyphSetsToRead": ["JIS 1"],
    "glyphSets": {"JIS 1": JIS1},
}

# The mock of hive-api and of the server of Fontra: answers by method and
# path, merge-preview by its query; a data: address and the page's own
# files are read for real.
MOCK = """
window.calls = [];
const realFetch = window.fetch.bind(window);
window.fetch = async (url, options = {}) => {
  const parsed = new URL(url, location.href);
  if (parsed.protocol === "data:") {
    window.calls.push({ path: "data:", credentials: options.credentials || null });
    return realFetch(url, options);
  }
  const path = parsed.pathname;
  if (!path.startsWith("/api/")) return realFetch(url, options);
  const method = options.method || "GET";
  const body = options.body ? JSON.parse(options.body) : null;
  const query = Object.fromEntries(parsed.searchParams);
  window.calls.push({ method, path, body, query });
  const json = (data, status = 200) => new Response(JSON.stringify(data), { status });
  if (path.endsWith("/merge-preview")) {
    if (query.preset) return json({ ...window.fake.everything, preset: window.fake.presetPreview });
    return json(query.units === "0" ? window.fake.everything : window.fake.withCatalog);
  }
  if (path.endsWith("/glyph-outline")) {
    return json({ xAdvance: 1000, contours: [{ isClosed: true, points: [
      {x: 100, y: 0}, {x: 500, y: 0}, {x: 500, y: 700}, {x: 100, y: 700}] }], missing: [], errors: [] });
  }
  const [status, data] = window.answers[`${method} ${path}${parsed.search}`] ||
    window.answers[`${method} ${path}`] || [404, { detail: "Not found." }];
  return new Response(data === null ? null : JSON.stringify(data), { status });
};
"""


def open_project(browser_and_url, glyphSetInfos, presetPreview):  # noqa: F811
    browser, base = browser_and_url
    page = browser.new_page(viewport={"width": 1300, "height": 1000})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    cat = catalog(n=600, conflicts=0)
    data = answers()
    data.update(
        {
            "GET /api/projects/uplustype/Mutator": [
                200,
                {"project": project("uplustype", "Mutator", "admin")},
            ],
            f"GET {HIVE}/repository": [200, {"exists": True}],
            f"GET {HIVE}/branches": [200, BRANCHES],
            f"GET {HIVE}/merge-presets": [
                200,
                {
                    "presets": [PRESET],
                    "default": "main",
                    "glyphSets": sorted(i["name"] for i in glyphSetInfos),
                    "glyphSetInfos": glyphSetInfos,
                },
            ],
            f"POST {HIVE}/merge": [200, dry(130, **{"from": FROM})],
        }
    )
    fake = {
        "everything": preview(**{"from": FROM}),
        "withCatalog": preview(cat, **{"from": FROM}),
        "presetPreview": presetPreview,
    }
    html = (CLIENT_DIR / "account" / "home.html").read_text()
    html = html.replace("/hive/account/", "/account/").replace("/hive/views/", "/views/")
    html = html.replace(
        "<head>",
        "<head><script>"
        + MOCK
        + f"window.answers = {json.dumps(data)}; window.fake = {json.dumps(fake)};"
        + "</script>",
    )
    page.route(
        lambda url: "/home.html" in url,
        lambda route: route.fulfill(content_type="text/html", body=html),
    )
    page.goto(f"{base}/home.html#project/uplustype/Mutator")
    page.errors = errors
    page.wait_for_selector("table.branches tr[data-branch='bold']")
    page.click("tr[data-branch='bold'] >> text=Merge…")
    page.click(".hive-merge label.mode-choice:has-text('Only')")
    page.wait_for_selector(".merge-only .only-main:not([hidden])", timeout=20000)
    page.wait_for_function("document.querySelector('.merge-only')?.dataset.resolved")
    return page


def calls(page, method=None, ending=""):
    return [
        c
        for c in page.evaluate("calls")
        if (method is None or c.get("method") == method) and c["path"].endswith(ending)
    ]


def test_a_preset_with_a_glyph_set_on_the_projects_page(browser_and_url):  # noqa: F811
    page = open_project(browser_and_url, [JIS1], PRESET_PREVIEW)
    # No font on this page: no Fontra, the glyph sets come from the server.
    assert page.evaluate("typeof window.editorController") == "undefined"
    page.select_option(".merge-only .preset-menu", "o-jis1")
    page.wait_for_function(
        "document.querySelector('.merge-only .sentence').textContent.startsWith('Takes 130 of')"
    )
    # The glyph set applied: its 130 ideographs (the header, the comment and
    # the line of nothing are not glyphs), and the kerning of these glyphs.
    assert page.inner_text(".merge-only .sentence").startswith(
        "Takes 130 of 605 changed glyphs · kerning of these glyphs"
    )
    assert page.inner_text(".merge-only .preset-note") == ""
    assert page.eval_on_selector_all(
        ".merge-only .rule-part.include .rule", "rules => rules.map(r => r.dataset.type)"
    ) == ["glyphSet", "area"]
    # Read by the page, at the data: address, without its cookies.
    assert page.evaluate("calls.filter(c => c.path === 'data:')") == [
        {"path": "data:", "credentials": "omit"}
    ]
    # What the server is sent: the preset, and the names the page read.
    page.wait_for_function(
        "calls.some(c => c.method === 'POST' && c.path.endsWith('/merge') && c.body.dryRun)"
    )
    sent = [c for c in calls(page, "POST", "/merge") if c["body"].get("dryRun")][-1]["body"]
    assert sent["preset"] == {"id": "o-jis1", "version": 3}
    assert "selection" not in sent
    assert sent["glyphSets"] == {"JIS 1": [ideograph(i) for i in range(130)]}

    # The grid fills its box on this page too (the home page's own .grid,
    # its cards, does not make it a grid of columns).
    widths = page.evaluate(
        """() => { const g = document.querySelector('.merge-only .grid');
          const s = g.querySelector('.grid-space');
          return [g.clientWidth, s.getBoundingClientRect().width,
                  g.querySelector('.cell[data-glyph]').getBoundingClientRect().width]; }"""
    )
    assert widths[1] == widths[0] and widths[2] == 74
    # A thumbnail is drawn in the cell's own colour, never the page's text
    # colour on the cell's background (white on light grey here).
    colours = page.evaluate(
        """() => { const c = getComputedStyle(document.querySelector('.merge-only .cell[data-glyph]'));
          return [c.color, c.backgroundColor]; }"""
    )
    assert colours == ["rgb(26, 26, 26)", "rgb(236, 236, 236)"]
    # The grid grouped by glyph set, on this page too.
    page.select_option(".merge-only select.group-by", "glyphSet")
    page.wait_for_selector(".merge-only .group-header[data-group='JIS 1']")
    assert page.errors == []
    page.close()


def test_a_glyph_set_the_page_cannot_read_is_left_out_and_said(browser_and_url):  # noqa: F811
    """An address that is not one a page may read (here javascript:): the
    rule is left out, and the dialog says why; the other rules apply."""
    bad = dict(JIS1, url="javascript:alert(1)")
    page = open_project(browser_and_url, [bad], dict(PRESET_PREVIEW, glyphSets={"JIS 1": bad}))
    page.select_option(".merge-only .preset-menu", "o-jis1")
    page.wait_for_selector(".merge-only .preset-note:has-text('JIS 1')")
    assert page.inner_text(".merge-only .preset-note") == (
        "The glyph set JIS 1 could not be read (its address is not one a page may read):"
        " it is left out."
    )
    assert page.evaluate("calls.filter(c => c.path === 'data:')") == []
    assert page.errors == []
    page.close()


def test_a_glyph_sets_address_read_as_fontra_reads_it(browser_and_url):  # noqa: F811
    """Fontra's redirectGlyphSetURL: a GitHub page through jsDelivr, a
    Google sheet or doc by its export; data: and http(s) as they are;
    nothing else (a page reads only these)."""
    browser, base = browser_and_url
    page = browser.new_page()
    page.goto(f"{base}/merge/mergeselect.js")
    urls = page.evaluate(
        """async () => {
          const { glyphSetURL } = await import('/merge/mergedialog.js');
          return [
            'https://github.com/googlefonts/glyphsets/blob/main/data/results/txt/nice-names/GF_Latin_Core.txt',
            'https://docs.google.com/spreadsheets/d/1abc/edit',
            'https://docs.google.com/document/d/1abc/edit',
            'https://example.com/jis1.txt',
            'data:text/plain,A%0AB',
            'javascript:alert(1)',
            '/api/hive/projects/x/glyph',
            'not an address',
          ].map(glyphSetURL);
        }"""
    )
    assert urls == [
        "https://cdn.jsdelivr.net/gh/googlefonts/glyphsets@main/data/results/txt/nice-names/GF_Latin_Core.txt",
        "https://docs.google.com/spreadsheets/d/1abc/export?format=csv",
        "https://docs.google.com/document/d/1abc/export?format=txt",
        "https://example.com/jis1.txt",
        "data:text/plain,A%0AB",
        None,
        None,
        None,
    ]
    page.close()
