"""What Fontra's editor does with the conditional substitutions: the
function ``prepareConditionalSubstitutions`` of Fontra itself
(``src-js/fontra-core/src/shaper-controller.js``), read from Fontra's
sources and run with node, as the editor runs it before it builds the font
it shapes text with (g3-corr2). Fontra is read, never changed.

``ranges(rules, axes)``: for each rule, the ranges, in the editor's
coordinates (Fontra's shaper: user coordinates, without the mapping), where
its substitutions apply.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

FONTRA = pathlib.Path(os.environ.get("G3_FONTRA") or pathlib.Path.home() / "GitHub" / "fontra")
SHAPER = "src-js/fontra-core/src/shaper-controller.js"
VAR_MODEL = "src-js/fontra-core/src/var-model.js"


def _function(source: str, name: str) -> str:
    """The text of ``export function name(...) {...}`` (braces counted)."""
    match = re.search(rf"export function {name}\s*\(", source)
    if match is None:
        raise LookupError(f"{name} is no longer in Fontra")
    start = source.index("{", source.index(")", match.end()))
    depth = 0
    for i in range(start, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[match.start() + len("export "): i + 1]
    raise LookupError(f"{name}: unbalanced")


def needs_fontra():
    if not (FONTRA / SHAPER).exists():
        pytest.skip(f"Fontra's sources are not at {FONTRA} (G3_FONTRA)")
    if shutil.which("node") is None:
        pytest.skip("no node")


def source_space(axis: dict) -> dict:
    """Fontra's mapAxesFromUserSpaceToSourceSpace for one axis."""
    mapping = axis.get("mapping") or []
    if not mapping:
        return dict(axis)
    from fontTools.varLib.models import piecewiseLinearMap

    table = {a: b for a, b in mapping}
    return dict(
        axis,
        minValue=piecewiseLinearMap(axis["minValue"], table),
        defaultValue=piecewiseLinearMap(axis["defaultValue"], table),
        maxValue=piecewiseLinearMap(axis["maxValue"], table),
    )


def ranges(rules: list, axes: list, glyphNames) -> list:
    """``[[{tag: [min, max]}, ...] per rule, substitutions]``: what Fontra's
    editor makes of the rules (``axes``: Fontra's axes, user space, as
    font-data.json has them)."""
    needs_fontra()
    shaper = (FONTRA / SHAPER).read_text("utf-8")
    varModel = (FONTRA / VAR_MODEL).read_text("utf-8")
    script = "\n".join(
        [
            _function(varModel, "piecewiseLinearMap"),
            "function filterObject(o, f) { return Object.fromEntries(Object.entries(o).filter(([k, v]) => f(k, v))); }",
            _function(shaper, "prepareConditionalSubstitutions"),
            "const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));",
            "const out = prepareConditionalSubstitutions(",
            "  { featureTags: ['rvrn'], rules: input.rules }, input.axes, input.sourceAxes, input.glyphMap);",
            "process.stdout.write(JSON.stringify(out.rules));",
        ]
    )
    data = {
        "rules": rules,
        "axes": axes,
        "sourceAxes": [source_space(a) for a in axes],
        "glyphMap": {name: [] for name in glyphNames},
    }
    done = subprocess.run(
        ["node", "-e", script], input=json.dumps(data), capture_output=True, text=True, timeout=60
    )
    if done.returncode:
        raise RuntimeError(done.stderr)
    return json.loads(done.stdout)


def user_value(axis: dict, design: float) -> float:
    """A design value in the editor's coordinates: the shaper scales source
    space to user space by the axis' extremes and default (scene-model
    getShaperLocation), it does not apply the mapping backwards."""
    src = source_space(axis)
    lo, default, hi = src["minValue"], src["defaultValue"], src["maxValue"]
    if design >= default:
        span = hi - default
        t = 0 if span == 0 else (design - default) / span
        return axis["defaultValue"] + t * (axis["maxValue"] - axis["defaultValue"])
    span = default - lo
    t = 0 if span == 0 else (default - design) / span
    return axis["defaultValue"] - t * (axis["defaultValue"] - axis["minValue"])
