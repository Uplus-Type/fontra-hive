#!/usr/bin/env python3
"""The projects a correction of the audit of G3 says something to (audit
G3-6, G3-11, claude/audit-securite-2026-12-09-g3.md), listed from the
server's repositories, read only.

    python3 scripts/list-g3-projects.py /srv/hive/repos
    python3 scripts/list-g3-projects.py /srv/hive/repos --all-branches --json out.json

In the Hive venv of the server (fontra, fontra-hive, openstep_plist). Nothing
is written in the repositories: each is opened, its branch read at its head
(the default branch, ``main``; every branch with ``--all-branches``), closed.

- **G3-6**: a font of two axes or more whose bracket's rule is not the range
  its info keeps, the range of its layers in the .glyphs: the rule was made
  with the axes in another order by an import before 8 December 2026 when
  the rule is that range read with the axes in another order ("misread"),
  else it was changed in Hive since (G2's *Change the range*: "changed").
  A misread rule: its project is to import its .glyphs again into a branch,
  or the export now keeps the layers and says it.
- **G3-11**: a font of two axes or more whose glyph has a brace layer in its
  kept .glyphs (``hive/glyphs/``) that the import left at the default
  place: a source of that layer with no place. The export now puts it back
  at the place of the .glyphs and says it.

One line per finding, then a count; ``--json``: the same, as JSON.

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys


def _box_text(box) -> str:
    return ", ".join(f"{n} {lo}–{hi}" for n, (lo, hi) in sorted(box.items())) or "—"


def _misread(axisRules, axes, box) -> bool:
    import itertools

    from fontra_hive import bracketsync as bs

    if not isinstance(axisRules, list) or not 1 < len(axes) <= 6:
        return False
    for order in itertools.permutations(axes):
        if list(order) == list(axes):
            continue
        read = bs.info_box({"axisRules": axisRules, "axes": [n for n, _, _ in order]}, axes)
        if bs.same_box(read, box):
            return True
    return False


def g3_6(store, head, data, axes) -> list[dict]:
    from fontra.backends.filenames import stringToFileName

    from fontra_hive import bracketsync as bs

    found = []
    rules = (data.get("conditionalSubstitutions") or {}).get("rules") or []
    for (parent, name), ruleBox in sorted(bs.bracket_pairs(rules, axes).items()):
        try:
            glyph = json.loads(store.read_file(head, f"glyphs/{stringToFileName(name)}.json"))
        except (KeyError, ValueError):
            continue
        info = (glyph.get("customData") or {}).get(bs.BRACKET)
        if not isinstance(info, dict) or not isinstance(info.get("axisRules"), list) or ruleBox is None:
            continue
        infoBox = bs.info_box(info, axes)
        if bs.same_box(infoBox, ruleBox):
            continue
        kind = "misread" if _misread(info["axisRules"], axes, ruleBox) else "changed"
        found.append(
            {
                "finding": "G3-6",
                "glyph": name,
                "kind": kind,
                "rule": _box_text(ruleBox),
                "layers": _box_text(infoBox),
            }
        )
    return found


def _template(store, head):
    """The .glyphs kept at the import (raw data: font, glyphs), or None."""
    import openstep_plist

    from fontra_hive.glyphsexport import TEMPLATE_FOLDER

    path = store.glyphs_template(head)
    if path is None:
        return None
    if path.lower().endswith(".glyphs"):
        raw = openstep_plist.loads(store.read_file(head, path).decode("utf-8"), use_numbers=True)
        return raw, raw.get("glyphs") or []
    files = store.folder_files(head, path)
    raw = openstep_plist.loads(store.read_file(head, f"{path}/fontinfo.plist").decode("utf-8"), use_numbers=True)
    glyphs = [
        openstep_plist.loads(store.read_blob(sha).decode("utf-8"), use_numbers=True)
        for name, sha in sorted(files.items())
        if name.startswith(f"{path}/glyphs/") and name.endswith(".glyph")
    ]
    return raw, glyphs


def g3_11(store, head, data, axes) -> list[dict]:
    from fontra.backends.filenames import stringToFileName

    from fontra_hive import glyphsimport as gi

    template = _template(store, head)
    if template is None:
        return []
    rawFont, rawGlyphs = template
    version = gi.format_version(rawFont)
    found = []
    for raw in rawGlyphs:
        name = raw.get("glyphname")
        braceIds = {
            L.get("layerId")
            for L in raw.get("layers") or []
            if isinstance(L, dict) and gi.brace_location(L, version, [n for n, _, _ in axes] + ["_"] * 8)
        }
        if not name or not braceIds:
            continue
        try:
            glyph = json.loads(store.read_file(head, f"glyphs/{stringToFileName(name)}.json"))
        except (KeyError, ValueError):
            continue
        layers = glyph.get("layers") or {}
        for source in glyph.get("sources") or []:
            if source.get("locationBase") is None and not source.get("location"):
                layer = layers.get(source.get("layerName")) or {}
                layerId = (layer.get("customData") or {}).get(gi.GLYPHS_LAYER_ID) or source.get("layerName")
                if layerId in braceIds:
                    found.append({"finding": "G3-11", "glyph": name, "layer": layerId})
    return found


def project_findings(path: pathlib.Path, allBranches: bool) -> list[dict]:
    from fontra_hive import bracketsync as bs
    from fontra_hive.gitstore import DEFAULT_BRANCH, GitRepoStore

    store = GitRepoStore.open(path)
    try:
        branches = store.branches() if allBranches else [DEFAULT_BRANCH]
        found = []
        for branch in branches:
            head = store.head(branch)
            if head is None:
                continue
            try:
                data = json.loads(store.read_file(head, "font-data.json"))
            except (KeyError, ValueError):
                continue
            axes = bs.design_axes(((data.get("axes") or {}).get("axes")) or [])
            if len(axes) < 2:
                continue
            for finding in g3_6(store, head, data, axes) + g3_11(store, head, data, axes):
                found.append({"project": path.name[:-4], "branch": branch, **finding})
        return found
    finally:
        store.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("root", type=pathlib.Path, help="the folder of the server's repositories (<name>.git)")
    parser.add_argument("--all-branches", action="store_true", help="every branch, not only main")
    parser.add_argument("--json", type=pathlib.Path, help="write the findings as JSON here")
    args = parser.parse_args(argv)
    repos = sorted(p for p in args.root.glob("*.git") if p.is_dir() and not p.name.startswith("."))
    findings, errors = [], []
    for repo in repos:
        try:
            findings += project_findings(repo, args.all_branches)
        except Exception as error:  # one project unreadable: said, the others listed
            errors.append(f"{repo.name}: {error}")
    for f in findings:
        details = {k: v for k, v in f.items() if k not in ("project", "branch", "finding")}
        print(f"{f['finding']}\t{f['project']}@{f['branch']}\t" + "; ".join(f"{k}: {v}" for k, v in details.items()))
    for error in errors:
        print(f"unread\t{error}", file=sys.stderr)
    projects = sorted({f["project"] for f in findings})
    print(f"{len(repos)} repositories read, {len(findings)} findings in {len(projects)} projects"
          + (f", {len(errors)} unread" if errors else ""))
    if args.json:
        args.json.write_text(json.dumps({"findings": findings, "unread": errors}, indent=2, ensure_ascii=False), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
