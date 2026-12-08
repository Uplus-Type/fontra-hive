"""The metrics keys and *Update metrics* (G2, session 5): the syntax, the
calculation, and what it writes (:mod:`fontra_hive.metricskeys`).

The cases are in ``tests/data/metricskeys.json`` and run twice: on a table
(a stand-in for the font, no Fontra needed) and on a real ``.fontra`` package
in a Git store, drawn by Fontra's instancer. The second run is skipped
without Fontra."""

import asyncio
import json
import pathlib
import sys

import pytest

from fontra_hive import metricskeys as mk

DATA = pathlib.Path(__file__).parent / "data"
CASES = json.loads((DATA / "metricskeys.json").read_text("utf-8"))
sys.path.insert(0, str(pathlib.Path(__file__).parent))


def run(coro):
    return asyncio.run(coro)


# --- the syntax ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, kind, glyph, op, operand",
    [
        ("=E", "glyph", "E", None, None),
        ("=E+10", "glyph", "E", "+", 10),
        ("=E-10", "glyph", "E", "-", 10),
        ("=E*1.5", "glyph", "E", "*", 1.5),
        ("=E/2", "glyph", "E", "/", 2),
        ("=|E", "opposite", "E", None, None),
        ("=|E+5", "opposite", "E", "+", 5),
        ("=40", "number", None, None, None),
        ("=-40", "number", None, None, None),
        ("= E + 10 ", "glyph", "E", "+", 10),
        ("=a-cy", "glyph", "a-cy", None, None),
        ("=a-cy+10", "glyph", "a-cy", "+", 10),
        ("=Eogonek.alt", "glyph", "Eogonek.alt", None, None),
        ("=ä", "glyph", "ä", None, None),
    ],
)
def test_the_syntax_glyphs_writes(text, kind, glyph, op, operand):
    key = mk.parse_key(text)
    assert (key.kind, key.glyph, key.op, key.operand) == (kind, glyph, op, operand)
    assert not key.local


def test_a_local_key():
    key = mk.parse_key("==E+10")
    assert key.local and key.glyph == "E" and key.op == "+"
    assert mk.parse_key("==40").local


@pytest.mark.parametrize(
    "text",
    ["", "E", "=", "==", "=H+O", "=(H+O)/2", "=H*2+10", "=H/0", "=|", "=40+10", "= | ", None, 40, "=H H"],
)
def test_what_is_not_understood_is_said(text):
    assert mk.key_problem(text)
    with pytest.raises(mk.KeyNotUnderstood):
        mk.parse_key(text)


def test_a_glyph_called_like_an_operation():
    key = mk.parse_key("=E-10")
    assert key.glyph == "E" and key.whole == "E-10"
    assert key.references({"E", "E-10"}) == "E-10"  # a glyph of that name wins
    assert key.operation({"E", "E-10"}) == (None, None)
    assert key.references({"E"}) == "E"
    assert key.operation({"E"}) == ("-", 10)


def test_the_key_the_import_keeps():
    from fontra_hive import glyphsimport

    assert mk.METRICS_KEYS == glyphsimport.METRICS_KEYS
    assert set(mk.SIDES) == set(glyphsimport.METRICS_KEY_NAMES[3])


def test_rounding_is_half_up():
    assert [mk.round_half_up(v) for v in (0.5, 1.5, 2.4, -0.5, -1.5, 104.99)] == [1, 2, 2, 0, -1, 105]


def test_the_keys_in_glyphs_order():
    measured = mk.Measured(100, 100, 300)  # ink 100
    assert mk.apply_targets(measured, {"left": 70}) == (70, 100, 270)  # the drawing moves, the right bearing stays
    assert mk.apply_targets(measured, {"right": 70}) == (100, 70, 270)  # the width changes
    assert mk.apply_targets(measured, {"width": 400}) == (100, 200, 400)  # the drawing stays
    assert mk.apply_targets(measured, {"left": 70, "right": 70}) == (70, 70, 240)
    assert mk.apply_targets(measured, {"left": 70, "width": 500}) == (70, 330, 500)  # the width has the last word
    assert mk.apply_targets(mk.Measured(None, None, 300), {"width": 240}) == (None, None, 240)
    assert mk.apply_targets(mk.Measured(None, None, 300), {}) == (None, None, 300)


# --- the cases, on a table -----------------------------------------------------------------


class Table(mk.Provider):
    """The font of the cases as a table: boxes of ink, interpolated on the
    one axis."""

    def __init__(self, data=CASES):
        self.data = data
        self.axis = data["axis"]["name"]

    def known(self, name):
        return name in self.data["glyphs"]

    def _weights(self):
        return {key: s["weight"] for key, s in self.data["sources"].items()}

    async def sources(self, name):
        glyph = self.data["glyphs"].get(name)
        if glyph is None:
            return None
        weights = self._weights()
        return [
            mk.SourceInfo(
                f"{key}/foreground",
                self.data["sources"][key]["name"],
                ((self.axis, weights[key]),),
                dict((glyph.get("sourceKeys") or {}).get(key, {})),
            )
            for key in glyph["layers"]
        ]

    async def glyph_keys(self, name):
        return dict(self.data["glyphs"][name].get("keys") or {})

    def _ink(self, name, layerKey):
        layer = self.data["glyphs"][name]["layers"][layerKey]
        boxes = []
        if "ink" in layer:
            boxes.append(tuple(layer["ink"]))
        for component in layer.get("components", []):
            inner = self._ink_at(component["name"], self._weights()[layerKey])
            if inner is not None:
                boxes.append((inner[0] + component["x"], inner[1] + component["x"]))
        if not boxes:
            return None, layer["width"]
        return (min(b[0] for b in boxes), max(b[1] for b in boxes)), layer["width"]

    def _ink_at(self, name, weight):
        glyph = self.data["glyphs"][name]
        weights = self._weights()
        known = sorted((weights[k], k) for k in glyph["layers"])
        for w, key in known:
            if w == weight:
                return self._ink(name, key)[0]
        below = [x for x in known if x[0] < weight][-1]
        above = [x for x in known if x[0] > weight][0]
        t = (weight - below[0]) / (above[0] - below[0])
        a, b = self._ink(name, below[1])[0], self._ink(name, above[1])[0]
        if a is None or b is None:
            return None
        return tuple(x + (y - x) * t for x, y in zip(a, b))

    def _width_at(self, name, weight):
        glyph = self.data["glyphs"][name]
        weights = self._weights()
        known = sorted((weights[k], k) for k in glyph["layers"])
        for w, key in known:
            if w == weight:
                return self._ink(name, key)[1]
        below = [x for x in known if x[0] < weight][-1]
        above = [x for x in known if x[0] > weight][0]
        t = (weight - below[0]) / (above[0] - below[0])
        a, b = self._ink(name, below[1])[1], self._ink(name, above[1])[1]
        return a + (b - a) * t

    async def measure(self, name, location):
        if name not in self.data["glyphs"]:
            return None
        weight = dict(location)[self.axis]
        ink, width = self._ink_at(name, weight), self._width_at(name, weight)
        if ink is None:
            return mk.Measured(None, None, width)
        return mk.Measured(ink[0], width - ink[1], width)


async def run_case(provider, case):
    glyph, layer = case["glyph"], f"{case['layer']}/foreground"
    calculator = mk.Calculator(provider)
    source = next(s for s in await calculator._sources_of(glyph) if s.layer == layer)
    settled = await calculator.settle(glyph, source.location, (), source)
    report = await mk.build_report(provider, [glyph])
    return settled, [c for c in report.changes.get(glyph, []) if c.layer == layer], report


def check_case(case, settled, changes, report):
    expect, problem = case.get("expect"), case.get("problem")
    if problem:
        side = settled.sides[problem["side"]]
        assert side.problem and problem["contains"] in side.problem, side.problem
        assert any(
            p["glyph"] == case["glyph"] and p["side"] == problem["side"] and problem["contains"] in p["text"]
            for p in report.problems
        )
        assert not changes
        return
    if expect.get("unchanged"):
        assert not changes
        return
    for name in ("left", "right", "width"):
        if name in expect:
            assert settled.after.side(name) == pytest.approx(expect[name]), (name, settled.after)
    assert len(changes) == 1
    assert changes[0].dx == pytest.approx(expect["dx"])
    if "width" in expect:
        assert changes[0].xAdvance == pytest.approx(expect["width"])


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["id"] for c in CASES["cases"]])
def test_the_cases_on_a_table(case):
    check_case(case, *run(run_case(Table(), case)))


def test_a_glyph_without_keys_is_not_looked_at():
    report = run(mk.build_report(Table(), ["H", "n"]))
    assert report.checked == 0 and not report.changes and not report.problems


def test_the_report_in_json():
    names = ["I", "u", "X", "Z"]
    report = run(mk.build_report(Table(), names))
    out = report.as_json()
    assert out["checked"] == 4
    assert [g["glyph"] for g in out["outOfSync"]] == ["I", "u"]
    layer = out["outOfSync"][0]["layers"][0]
    assert layer == {
        "layer": "light/foreground",
        "source": "Light",
        "dx": -30,
        "xAdvance": 240,
        "sides": {"left": {"key": "=H", "now": 100, "target": 70}, "right": {"key": "=H", "now": 100, "target": 70}},
        "targets": {"left": 70, "right": 70},
    }
    assert {p["glyph"] for p in out["problems"]} == {"X", "Z"}
    json.dumps(out)


def test_a_side_in_sync_is_not_listed():
    """Eogonek's right side is already what its key says; only the left is out."""
    out = run(mk.build_report(Table(), ["Eogonek"])).as_json()
    light = out["outOfSync"][0]["layers"][0]
    assert list(light["sides"]) == ["left"]


def test_half_a_unit_is_in_sync():
    table = Table(json.loads(json.dumps(CASES)))
    table.data["glyphs"]["I"]["layers"]["light"]["ink"] = [70.4, 169.6]  # L 70.4, R 130.4 → ink 99.2
    table.data["glyphs"]["I"]["keys"] = {"left": "=H"}
    out = run(mk.build_report(table, ["I"])).as_json()
    assert all(layer["layer"] != "light/foreground" for g in out["outOfSync"] for layer in g["layers"])


def test_the_key_of_a_source_goes_before_the_key_of_the_glyph():
    data = json.loads(json.dumps(CASES))
    data["glyphs"]["I"]["sourceKeys"] = {"light": {"left": "=40"}}
    out = run(mk.build_report(Table(data), ["I"])).as_json()
    light = next(l for g in out["outOfSync"] for l in g["layers"] if l["layer"] == "light/foreground")
    assert light["sides"]["left"] == {"key": "=40", "now": 100, "target": 40}
    assert light["sides"]["right"]["key"] == "=H"  # the glyph's key stays for the other side


class TwoGlyphs(mk.Provider):
    """An S (left side bearing 350) whose left key is ``key``, and an O (left
    side bearing 60), one source each at one place (hotfix g2-metrics)."""

    DRAWN = {"S": mk.Measured(350.0, 40.0, 900.0), "O": mk.Measured(60.0, 60.0, 700.0)}

    def __init__(self, key):
        self.key = key

    def known(self, name):
        return name in self.DRAWN

    async def sources(self, name):
        if name not in self.DRAWN:
            return None
        return [mk.SourceInfo("regular", "Regular", (("wght", 400),), {})]

    async def glyph_keys(self, name):
        return {"left": self.key} if name == "S" else {}

    async def measure(self, name, location):
        return self.DRAWN.get(name)


def test_a_number_key_gives_that_number_whatever_the_drawing():
    """``=0`` is a number: it gives 0, whatever the S has, as in Glyphs. The
    panel's line "=0 gives 60" cannot come from it; ``=O`` (the letter, the
    left side bearing of O) gives 60. Hotfix g2-metrics."""
    zero = run(mk.build_report(TwoGlyphs("=0"), ["S"])).as_json()["outOfSync"][0]["layers"][0]
    assert zero["sides"] == {"left": {"key": "=0", "now": 350, "target": 0}}
    assert zero["dx"] == -350 and zero["xAdvance"] == 550 and zero["targets"] == {"left": 0}
    letter = run(mk.build_report(TwoGlyphs("=O"), ["S"])).as_json()["outOfSync"][0]["layers"][0]
    assert letter["sides"] == {"left": {"key": "=O", "now": 350, "target": 60}}
    assert letter["dx"] == -290 and letter["xAdvance"] == 610


def test_an_italic_source_is_not_calculated_and_says_so():
    class Slanted(Table):
        async def sources(self, name):
            found = await super().sources(name)
            for s in found:
                s.italic = True
            return found

    report = run(mk.build_report(Slanted(), ["I"]))
    assert not report.changes and not report.problems
    assert {n["text"] for n in report.notes} == {mk.ITALIC_NOTE}


# --- the same cases on a real package ------------------------------------------------------


def contours(ink):
    x0, x1 = ink
    return [{"points": [{"x": x0, "y": 0}, {"x": x1, "y": 0}, {"x": x1, "y": 700}, {"x": x0, "y": 700}], "isClosed": True}]


def glyph_file(name, glyph, sources):
    layers = {}
    for key, layer in glyph["layers"].items():
        static = {"xAdvance": layer["width"]}
        if "ink" in layer:
            static["path"] = {"contours": contours(layer["ink"])}
        if "components" in layer:
            static["components"] = [
                {"name": c["name"], "transformation": {"translateX": c["x"]}} for c in layer["components"]
            ]
        layers[f"{key}/foreground"] = {"glyph": static}
    data = {
        "name": name,
        "sources": [
            {
                "name": sources[key]["name"],
                "layerName": f"{key}/foreground",
                "locationBase": key,
                **({"customData": {mk.METRICS_KEYS: glyph["sourceKeys"][key]}} if key in glyph.get("sourceKeys", {}) else {}),
            }
            for key in glyph["layers"]
        ],
        "layers": layers,
    }
    if glyph.get("keys"):
        data["customData"] = {mk.METRICS_KEYS: glyph["keys"]}
    return (json.dumps(data, indent=0, ensure_ascii=False) + "\n").encode("utf-8")


def write_package(folder, data=CASES):
    from fontra.backends.filenames import stringToFileName

    folder.mkdir(parents=True)
    axis = data["axis"]
    font = {
        "unitsPerEm": 1000,
        "axes": {
            "axes": [
                {
                    "name": axis["name"],
                    "label": axis["name"],
                    "tag": "wght",
                    "minValue": axis["min"],
                    "defaultValue": axis["default"],
                    "maxValue": axis["max"],
                    **({"mapping": axis["mapping"]} if axis.get("mapping") else {}),
                }
            ]
        },
        "sources": {key: {"name": s["name"], "location": {axis["name"]: s["weight"]}} for key, s in data["sources"].items()},
    }
    (folder / "font-data.json").write_text(json.dumps(font, indent=0) + "\n", "utf-8")
    (folder / "glyphs").mkdir()
    rows = ["glyph name;code points"]
    for name, glyph in data["glyphs"].items():
        (folder / "glyphs" / f"{stringToFileName(name)}.json").write_bytes(glyph_file(name, glyph, data["sources"]))
        rows.append(f"{name};")
    (folder / "glyph-info.csv").write_text("\n".join(rows) + "\n", "utf-8")
    return folder


@pytest.fixture
def store(tmp_path):
    pytest.importorskip("fontra")
    from fontra_hive.gitstore import GitRepoStore, Signature

    package = write_package(tmp_path / "package.fontra")
    store = GitRepoStore.create(tmp_path / "Metrics.git")
    store.import_directory(package, message="Import", author=Signature("Import", "import@example.com"))
    yield store
    store.close()


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["id"] for c in CASES["cases"]])
def test_the_cases_on_a_package(store, case):
    provider = mk.StoreProvider(store, store.head("main"))
    check_case(case, *run(run_case(provider, case)))


def test_the_package_says_what_the_table_says(store):
    names = sorted(g for g, v in CASES["glyphs"].items() if v.get("keys") or v.get("sourceKeys"))
    provider = mk.StoreProvider(store, store.head("main"))
    assert provider.names_with_keys() == names
    real = run(mk.build_report(provider, names)).as_json()
    table = run(mk.build_report(Table(), names)).as_json()
    assert real == table
    assert real["outOfSync"] and real["problems"]


def test_a_glyph_is_measured_where_the_source_is(store):
    """The bounds are those of the curves, the advance the glyph's."""
    sha = store.head("main")
    provider = mk.StoreProvider(store, sha)
    measured = run(provider.measure("H", (("weight", 100),)))
    assert measured == (70, 70, 600)
    assert run(provider.measure("space", (("weight", 100),))) == (None, None, 300)
    assert run(provider.measure("Nothing", (("weight", 100),))) is None


def test_the_drawing_is_the_true_bounds_of_the_curves(tmp_path):
    pytest.importorskip("fontra")
    from fontra_hive.gitstore import GitRepoStore, Signature

    package = write_package(tmp_path / "package.fontra")
    from fontra.backends.filenames import stringToFileName

    # A bulge on the left: the control points are at x = 20, the curve itself
    # only reaches 40 (the control bounds would say 20).
    curve = {
        "points": [
            {"x": 100, "y": 0},
            {"x": 20, "y": 0, "type": "cubic"},
            {"x": 20, "y": 700, "type": "cubic"},
            {"x": 100, "y": 700},
            {"x": 300, "y": 700},
            {"x": 300, "y": 0},
        ],
        "isClosed": True,
    }
    path = package / "glyphs" / f"{stringToFileName('H')}.json"
    data = json.loads(path.read_text("utf-8"))
    for layer in data["layers"].values():
        layer["glyph"]["path"] = {"contours": [curve]}
    path.write_text(json.dumps(data, indent=0) + "\n", "utf-8")
    store = GitRepoStore.create(tmp_path / "Curve.git")
    store.import_directory(package, message="Import", author=Signature("Import", "import@example.com"))
    try:
        measured = run(mk.StoreProvider(store, store.head("main")).measure("H", (("weight", 100),)))
    finally:
        store.close()
    # At t = .5: x = .125 * 100 + .375 * 20 + .375 * 20 + .125 * 100 = 40.
    assert measured.left == pytest.approx(40)
    assert measured.right == pytest.approx(600 - 300)


# --- writing the result --------------------------------------------------------------------


def test_a_file_that_does_not_change_comes_back_as_it_was():
    pytest.importorskip("fontra")
    fixture = DATA / "MutatorSansLocationBase.fontra" / "glyphs"
    for path in sorted(fixture.glob("*.json"))[:12]:
        data = path.read_bytes()
        assert mk.rewrite_glyph(data, json.loads(data)["name"], {}) == data, path.name


def test_the_layer_moves_and_its_advance_changes():
    pytest.importorskip("fontra")
    from fontra.backends.fontra import deserializeGlyph

    data = {
        "name": "Q",
        "sources": [{"name": "Light", "layerName": "light/foreground", "locationBase": "light"}],
        "layers": {
            "light/foreground": {
                "glyph": {
                    "path": {"contours": contours([100, 200])},
                    "components": [{"name": "H", "transformation": {"translateX": 10, "translateY": 5}}],
                    "anchors": [{"name": "top", "x": 150, "y": 700}],
                    "xAdvance": 300,
                }
            },
            "light/background": {"glyph": {"path": {"contours": contours([100, 200])}, "xAdvance": 300}},
        },
    }
    text = (json.dumps(data, indent=0) + "\n").encode()
    new = mk.rewrite_glyph(text, "Q", {"light/foreground": (-30.0, 240.0)})
    glyph = deserializeGlyph(new.decode(), "Q")
    layer = glyph.layers["light/foreground"].glyph
    assert layer.path.coordinates[::2] == [70, 170, 170, 70] and layer.path.coordinates[1::2] == [0, 0, 700, 700]
    assert layer.components[0].transformation.translateX == -20 and layer.components[0].transformation.translateY == 5
    assert (layer.anchors[0].x, layer.anchors[0].y) == (120, 700)
    assert layer.xAdvance == 240
    other = glyph.layers["light/background"].glyph  # not a source of the glyph: not touched
    assert other.path.coordinates[::2] == [100, 200, 200, 100] and other.xAdvance == 300
    # A layer the glyph does not have is ignored.
    assert mk.rewrite_glyph(text, "Q", {"nowhere": (5, 5)}) == mk.rewrite_glyph(text, "Q", {})


def test_what_update_writes_is_what_the_calculation_says(store):
    """Every glyph that was out of sync, updated: its layers are where the
    cases say, and a second look finds nothing out of sync but the refused."""
    sha = store.head("main")
    provider = mk.StoreProvider(store, sha)
    report = run(mk.build_report(provider, provider.names_with_keys()))
    assert report.changes
    changes = mk.glyph_changes(provider, report)
    assert set(changes) == {provider.paths[n] for n in report.changes}
    from fontra_hive.gitstore import Signature

    new = store.commit(
        changes, message="Update metrics", author=Signature("Mei", "mei@example.com"), branch="main", expected_head=sha
    )
    again = mk.StoreProvider(store, new)
    after = run(mk.build_report(again, again.names_with_keys()))
    assert not after.changes, after.as_json()
    assert {p["glyph"] for p in after.problems} == {p["glyph"] for p in report.problems}
    measured = run(again.measure("I", (("weight", 100),)))
    assert measured == (70, 70, 240)
    assert run(again.measure("u", (("weight", 900),))) == (90, 70, 580)
    assert run(again.measure("Hdot", (("weight", 100),))) == (70, 70, 730)


# --- a font with an avar (the weight of the user is not the weight of the drawing) -----------

# Weight 300-700 for the user, 300-900 for the drawing: 300 → 300, 400 → 600,
# 700 → 900; the masters are drawn at 300 and 900, as HiveTest is.
AVAR = {
    "axis": {"name": "weight", "min": 300, "default": 300, "max": 700, "mapping": [[300, 300], [400, 600], [700, 900]]},
    "sources": {"light": {"name": "Light", "weight": 300}, "bold": {"name": "Bold", "weight": 900}},
    "glyphs": {
        "H": {
            "layers": {
                "light": {"ink": [20, 610], "width": 650},
                "bold": {"ink": [40, 690], "width": 730},
            }
        },
        "I": {
            "keys": {"left": "=H", "right": "=H"},
            "layers": {
                "light": {"ink": [20, 70], "width": 110},
                "bold": {"ink": [40, 170], "width": 210},
            },
        },
        "Blank": {"layers": {"light": {"width": 500}, "bold": {"width": 780}}},
        "J": {
            "keys": {"left": "=Blank", "right": "=Blank"},
            "layers": {
                "light": {"ink": [20, 70], "width": 110},
                "bold": {"ink": [40, 170], "width": 210},
            },
        },
    },
}


@pytest.fixture
def avar_store(tmp_path):
    pytest.importorskip("fontra")
    from fontra_hive.gitstore import GitRepoStore, Signature

    package = write_package(tmp_path / "avar.fontra", AVAR)
    store = GitRepoStore.create(tmp_path / "Avar.git")
    store.import_directory(package, message="Import", author=Signature("Import", "import@example.com"))
    yield store
    store.close()


def test_a_master_is_measured_where_it_is_drawn_with_an_avar(avar_store):
    """The Bold master is at 900 in the drawing, 700 for the user: H there
    has its own margins (40 and 40), not those of another place."""
    provider = mk.StoreProvider(avar_store, avar_store.head("main"))
    assert run(provider.measure("H", (("weight", 300),))) == (20, 40, 650)
    assert run(provider.measure("H", (("weight", 900),))) == (40, 40, 730)
    sources = run(provider.sources("I"))
    assert [s.location for s in sources] == [(("weight", 300),), (("weight", 900),)]


def test_a_font_with_an_avar_follows_its_keys(avar_store):
    """I follows H on both masters: nothing out of sync, and the target of
    the right side in Bold is H's right side there (40), not a width."""
    provider = mk.StoreProvider(avar_store, avar_store.head("main"))
    report = run(mk.build_report(provider, ["I"]))
    assert not report.changes and not report.problems
    calculator = mk.Calculator(provider)
    bold = next(s for s in run(calculator._sources_of("I")) if s.location == (("weight", 900),))
    settled = run(calculator.settle("I", bold.location, (), bold))
    assert settled.sides["right"].now == 40 and settled.sides["right"].target == 40
    assert settled.sides["left"].target == 40


def test_a_between_place_is_interpolated_in_the_coordinates_of_the_drawing(avar_store):
    provider = mk.StoreProvider(avar_store, avar_store.head("main"))
    assert run(provider.measure("H", (("weight", 600),))) == (30, 40, 690)


def test_a_glyph_without_outline_never_gives_its_width_as_a_margin(avar_store):
    """Blank is 780 wide in Bold and has no outline: a side that follows it
    is refused, whatever the place; only a width could follow."""
    provider = mk.StoreProvider(avar_store, avar_store.head("main"))
    for place in ((("weight", 300),), (("weight", 900),), (("weight", 600),)):
        assert run(provider.measure("Blank", place))[:2] == (None, None)
    report = run(mk.build_report(provider, ["J"]))
    assert not report.changes
    assert {(p["side"], p["layer"]) for p in report.problems} == {
        (side, layer) for side in ("left", "right") for layer in ("light/foreground", "bold/foreground")
    }
    assert all("no outline" in p["text"] for p in report.problems)
