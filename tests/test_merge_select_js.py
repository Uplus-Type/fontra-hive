"""The browser's resolution of a selection (client/merge/mergeselect.js)
gives the server's (fontra_hive.mergeselect) on the same data: every case
of tests/data/merge-select-cases.json, each with every other case's rules
as exclusions, and what travels with the units chosen. Run with Node;
skipped without it."""

import json
import pathlib
import shutil
import subprocess

import pytest

from conftest import DATA_DIR
from fontra_hive import mergeselect

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")

CLIENT = pathlib.Path(mergeselect.__file__).parent / "client" / "merge"
CATALOG = json.loads((DATA_DIR / "merge-select-catalog.json").read_text(encoding="utf-8"))
CASES = json.loads((DATA_DIR / "merge-select-cases.json").read_text(encoding="utf-8"))

SCRIPT = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const [modulePath, inputPath] = process.argv.slice(2);
const m = await import(pathToFileURL(modulePath).href);
const input = JSON.parse(readFileSync(inputPath, "utf-8"));
const blocks = JSON.parse(readFileSync(input.blocks, "utf-8"));
const answers = input.selections.map((selection) => {
  try {
    const resolved = m.resolve(selection, input.catalog, blocks);
    return {
      resolved,
      dependencies: m.dependencies(resolved.units, input.catalog),
      counts: m.counts(resolved.units, input.catalog),
    };
  } catch (error) {
    if (error instanceof m.SelectionError) return { error: error.message };
    throw error;
  }
});
process.stdout.write(JSON.stringify(answers));
"""


def python_answer(selection, catalog):
    try:
        resolved = mergeselect.resolve(selection, catalog)
    except mergeselect.SelectionError as error:
        return {"error": str(error)}
    return {
        "resolved": resolved,
        "dependencies": mergeselect.dependencies(resolved["units"], catalog),
        "counts": mergeselect.counts(resolved["units"], catalog),
    }


def js_answers(tmp_path, selections, catalog):
    script = tmp_path / "run.mjs"
    script.write_text(SCRIPT, encoding="utf-8")
    data = tmp_path / "input.json"
    data.write_text(
        json.dumps(
            {
                "selections": selections,
                "catalog": catalog,
                "blocks": str(CLIENT / "unicode-blocks.json"),
            }
        ),
        encoding="utf-8",
    )
    done = subprocess.run(
        [NODE, str(script), str(CLIENT / "mergeselect.js"), str(data)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def normalized(answer):
    """The order of the units added follows the catalog's glyphs, which
    JavaScript lists numbers first: compared as sets."""
    if "dependencies" in answer:
        answer = json.loads(json.dumps(answer))
        answer["dependencies"]["added"] = sorted(answer["dependencies"]["added"])
    return answer


def selections():
    found = [c["selection"] for c in CASES]
    for a in CASES:
        for b in CASES:
            if a is b:
                continue
            found.append(
                {
                    "include": a["selection"].get("include", []),
                    "exclude": b["selection"].get("include", []),
                    "add": b["selection"].get("add", []),
                    "remove": a["selection"].get("remove", []),
                }
            )
    # Errors too: said the same way.
    found += [
        {"include": [{"type": "unicode", "block": "Klingon"}]},
        {"include": [{"type": "list", "text": 3}]},
        {"version": 2},
        # A glyph set's options that cannot be read.
        {"include": [{"type": "list", "text": "A", "options": {"dataFormat": "tsv/csv"}}]},
        {
            "include": [
                {
                    "type": "list",
                    "text": "name\nA",
                    "options": {"dataFormat": "tsv/csv", "hasHeader": True, "codePointColumn": "u"},
                }
            ]
        },
        {"include": [{"type": "list", "text": "A", "options": {"dataFormat": "xml"}}]},
        {"include": [{"type": "list", "text": "A", "options": []}]},
        # Columns given oddly: a float, a negative index, a list.
        {
            "include": [
                {
                    "type": "list",
                    "text": "A;41\nB;42\n",
                    "options": {"dataFormat": "tsv/csv", "glyphNameColumn": 0.9, "codePointColumn": -1},
                }
            ]
        },
        {
            "include": [
                {
                    "type": "list",
                    "text": "\ufeffA;0041\r\nO;004f\r\n",
                    "options": {"dataFormat": "tsv/csv", "glyphNameColumn": [0], "codePointColumn": " 1px"},
                }
            ]
        },
    ]
    # The forms of R2d's re-check: the same rules read, the same refused,
    # with the same sentences, and the same limit of rules.
    one = {"type": "pattern", "pattern": "A*"}
    found += [{"include": [rule]} for rule in FORMS]
    found += [
        {"include": [one] * 20},
        {"include": [one] * 21},
        {"include": [one] * 10, "exclude": [one] * 11},
        {"include": [{"type": "magic"}] * 30},
        {"include": [{"type": "pattern", "pattern": "*a*"}], "exclude": [one] * 25},
    ]
    return found


# Rules read and refused, alike in the browser and on the server.
FORMS = [
    {"type": "pattern", "pattern": "uni4E*"},
    {"type": "pattern", "pattern": "*.vert"},
    {"type": "pattern", "pattern": "?*"},
    {"type": "pattern", "pattern": "*" + "x" * 63},
    {"type": "pattern", "pattern": "\U0002a6d6" * 63 + "*"},
    {"type": "pattern", "pattern": "\U0002a6d6" * 64 + "*"},
    {"type": "pattern", "pattern": "*"},
    {"type": "pattern", "pattern": ""},
    {"type": "pattern", "pattern": "uni*E"},
    {"type": "pattern", "pattern": "*a*a*a*b"},
    {"type": "pattern", "pattern": "uni4E* *.vert"},
    {"type": "pattern", "pattern": 3},
    {"type": "pattern", "pattern": "A*", "x": 1},
    {"type": "status", "status": 4},
    {"type": "status", "status": 4.0},
    {"type": "status", "status": 0},
    {"type": "status", "status": 1000},
    {"type": "status", "status": 1001},
    {"type": "status", "status": -1},
    {"type": "status", "status": 2.5},
    {"type": "status", "status": "4"},
    {"type": "status", "status": True},
    {"type": "status", "status": None},
    {"type": "status", "statuses": [4]},
    {"type": "status", "status": 4, "labels": ["Approved"]},
    {"type": "source", "source": "Bold"},
    {"type": "source", "source": "s-light"},
    {"type": "source", "source": "Heavy"},
    {"type": "source", "source": ""},
    {"type": "source", "source": "x" * 256},
    {"type": "source", "source": "x" * 257},
    {"type": "source", "names": ["Bold"]},
    {"type": "source", "axis": "wght", "value": 700},
    {"type": "author", "author": "ana lópez"},
    {"type": "author", "author": "LEO"},
    {"type": "author", "author": ["Leo"]},
    {"type": "author", "authors": ["Leo"]},
]


def test_the_browser_resolves_as_the_server(tmp_path):
    chosen = selections()
    js = js_answers(tmp_path, chosen, CATALOG)
    assert len(js) == len(chosen)
    differ = [
        (i, s)
        for i, (s, a) in enumerate(zip(chosen, js))
        if normalized(a) != normalized(python_answer(s, CATALOG))
    ]
    assert differ == [], differ[:3]


def test_the_browser_on_a_cjk_catalog(tmp_path):
    """Names beyond the BMP and many glyphs: the same order, the same cmap."""
    glyphMap = {}
    glyphs = {}
    units = []
    for i in range(3000):
        cp = 0x20000 + i if i % 3 == 0 else 0x4E00 + i
        name = f"u{cp:05X}" if cp > 0xFFFF else f"uni{cp:04X}"
        glyphMap[name] = [cp]
        if i % 7 == 0:
            glyphs[name] = {
                "codePoints": [cp],
                "change": "changed",
                "sources": {"L": {"name": "Light", "status": i % 5, "locationBase": "l"}},
                "components": [],
                "authors": ["Mei" if i % 2 else "Leo"],
                "time": 1764000000 + i,
            }
            units.append({"key": ["source", name, "L"], "area": "glyphs", "glyph": name})
    # Two glyphs with one code point: the first by name (code points) wins.
    glyphMap["\U0002a6d6"] = [0x4E01]
    catalog = dict(
        version=1,
        glyphMap=glyphMap,
        glyphs=glyphs,
        units=units,
        groups={},
        fontSources={},
        featureGlyphs=[],
    )
    chosen = [
        {"include": [{"type": "unicode", "block": "CJK Unified Ideographs Extension B"}]},
        {"include": [{"type": "list", "text": "".join(chr(0x4E00 + i) for i in range(0, 400, 5))}]},
        {
            "include": [{"type": "pattern", "pattern": "u2*"}],
            "exclude": [{"type": "status", "status": 1}],
        },
        {"include": [{"type": "pattern", "pattern": "*\U0002a6d6"}]},
        {
            "include": [
                {"type": "author", "author": "mei"},
                {"type": "period", "since": 1764002000},
            ]
        },
    ]
    js = js_answers(tmp_path, chosen, catalog)
    for selection, answer in zip(chosen, js):
        assert normalized(answer) == normalized(python_answer(selection, catalog))
    assert js[1]["resolved"]["unmatched"] == []
