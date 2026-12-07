"""Exact differences between two Glyphs sources, read by :mod:`glyphsplist`
(pure Python, no tolerance): what an export changed, and nothing else.

    python3 tests/glyphsdiff.py a.glyphs b.glyphs     -> a readable summary

:func:`load` reads a ``.glyphs`` file or a ``.glyphspackage`` folder (its
``fontinfo.plist``, then its glyphs in the order of ``order.plist``).
:func:`diff` returns ``{"font": {key: …}, "glyphs": {…}}``; :func:`is_empty`
says whether there is no difference.
"""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import glyphsplist  # noqa: E402


def load(path) -> dict:
    path = pathlib.Path(path)
    if path.is_file():
        return glyphsplist.load(path)
    font = glyphsplist.load(path / "fontinfo.plist")
    order = glyphsplist.load(path / "order.plist") if (path / "order.plist").exists() else []
    position = {name: i for i, name in enumerate(order)}
    glyphs = [glyphsplist.load(p) for p in (path / "glyphs").glob("*.glyph")]
    glyphs.sort(key=lambda g: (position.get(g["glyphname"], 1 << 30), g["glyphname"]))
    font["glyphs"] = glyphs
    return font


def _keyed(entries, key):
    out = {}
    for i, entry in enumerate(entries or []):
        k = entry.get(key) if isinstance(entry, dict) else None
        rank = sum(1 for e in (entries or [])[:i] if isinstance(e, dict) and e.get(key) == k)
        out[(k, rank)] = entry
    return out


def _named(a, b, key):
    A, B = _keyed(a, key), _keyed(b, key)
    return {
        "added": sorted(str(k[0]) for k in B if k not in A),
        "removed": sorted(str(k[0]) for k in A if k not in B),
        "changed": sorted(str(k[0]) for k in A if k in B and A[k] != B[k]),
    }


def diff(a, b) -> dict:
    A = a if isinstance(a, dict) else load(a)
    B = b if isinstance(b, dict) else load(b)
    result = {"font": {}, "glyphs": {}}
    for key in sorted(set(A) | set(B)):
        if key == "glyphs" or A.get(key) == B.get(key):
            continue
        if key in ("features", "classes", "featurePrefixes", "customParameters"):
            result["font"][key] = _named(A.get(key), B.get(key), "tag" if key == "features" else "name")
        elif key.startswith("kerning"):
            pairs = []
            ka, kb = A.get(key) or {}, B.get(key) or {}
            for master in sorted(set(ka) | set(kb)):
                da, db = ka.get(master, {}), kb.get(master, {})
                for left in sorted(set(da) | set(db)):
                    ra, rb = da.get(left, {}), db.get(left, {})
                    for right in sorted(set(ra) | set(rb)):
                        if ra.get(right) != rb.get(right):
                            pairs.append([master, left, right, ra.get(right), rb.get(right)])
            result["font"][key] = pairs
        else:
            result["font"][key] = "changed" if key in A and key in B else ("added" if key in B else "removed")
    GA = {g["glyphname"]: g for g in A.get("glyphs", [])}
    GB = {g["glyphname"]: g for g in B.get("glyphs", [])}
    glyphs = result["glyphs"]
    glyphs["added"] = [n for n in GB if n not in GA]
    glyphs["removed"] = [n for n in GA if n not in GB]
    commonA = [n for n in GA if n in GB]
    commonB = [n for n in GB if n in GA]
    glyphs["order changed"] = commonA != commonB
    namesB = list(GB)
    glyphs["after"] = {
        n: (namesB[namesB.index(n) - 1] if namesB.index(n) else None) for n in glyphs["added"]
    }
    changed = {}
    for name in commonA:
        ga, gb = GA[name], GB[name]
        if ga == gb:
            continue
        what = {}
        keys = sorted(k for k in set(ga) | set(gb) if k != "layers" and ga.get(k) != gb.get(k))
        if keys:
            what["keys"] = {k: [ga.get(k), gb.get(k)] for k in keys}
        la = {L.get("layerId"): L for L in ga.get("layers", [])}
        lb = {L.get("layerId"): L for L in gb.get("layers", [])}
        layers = {}
        for layerId in list(la) + [x for x in lb if x not in la]:
            if la.get(layerId) != lb.get(layerId):
                if layerId not in lb:
                    layers[layerId] = "removed"
                elif layerId not in la:
                    layers[layerId] = "added"
                else:
                    layers[layerId] = sorted(
                        k for k in set(la[layerId]) | set(lb[layerId])
                        if la[layerId].get(k) != lb[layerId].get(k)
                    )
        if layers:
            what["layers"] = layers
        orderA = [L.get("layerId") for L in ga.get("layers", [])]
        orderB = [L.get("layerId") for L in gb.get("layers", [])]
        if orderA != orderB and not layers:
            what["layer order"] = True
        changed[name] = what
    glyphs["changed"] = changed
    return result


def is_empty(result) -> bool:
    font, glyphs = result["font"], result["glyphs"]
    return not (
        font
        or glyphs["added"]
        or glyphs["removed"]
        or glyphs["changed"]
        or glyphs["order changed"]
    )


def summary(result, limit=12) -> str:
    if is_empty(result):
        return "  no difference"
    lines = []
    for key, value in result["font"].items():
        if isinstance(value, list):
            lines.append(f"  font.{key}: {len(value)} kerning values changed {value[:limit]}")
        else:
            lines.append(f"  font.{key}: {value}")
    glyphs = result["glyphs"]
    for key in ("added", "removed"):
        if glyphs[key]:
            lines.append(f"  glyphs {key}: {glyphs[key][:limit]}")
    if glyphs["after"]:
        lines.append(f"  added after: {glyphs['after']}")
    if glyphs["order changed"]:
        lines.append("  order of the glyphs changed")
    for name, what in list(glyphs["changed"].items())[:limit]:
        lines.append(f"  {name}: {json.dumps(what, ensure_ascii=False)[:400]}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(summary(diff(sys.argv[1], sys.argv[2])))
