"""A selection of a branch's changes (fontra_hive.mergeselect): each rule
alone and together, the exclusions, by hand, what matched nothing, what
travels together. On a catalog written by hand (tests/data), the one the
browser's port is checked against (test_merge_select_js.py)."""

import json

import pytest

from conftest import DATA_DIR
from fontra_hive import mergeselect
from fontra_hive.mergeselect import SelectionError, dependencies, describe, resolve

CATALOG = json.loads((DATA_DIR / "merge-select-catalog.json").read_text(encoding="utf-8"))
CASES = json.loads((DATA_DIR / "merge-select-cases.json").read_text(encoding="utf-8"))


def units(selection):
    return [tuple(u) for u in resolve(selection, CATALOG)["units"]]


def glyphs_of(selection):
    """The glyphs with a unit taken."""
    return sorted({u[1] for u in units(selection) if u[0] in ("glyph", "source")})


def case(name):
    return next(c["selection"] for c in CASES if c["name"] == name)


ALL = [tuple(u["key"]) for u in CATALOG["units"]]


def test_everything_and_nothing():
    assert units(case("everything")) == ALL
    assert units(case("nothing")) == []
    assert units({"include": []}) == []


def test_a_glyph_set_and_the_names_it_does_not_find():
    result = resolve(case("glyph set"), CATALOG)
    assert glyphs_of(case("glyph set")) == ["A", "uni4E00", "uni6C35"]
    assert result["unmatched"] == [
        {"count": 1, "entries": ["uni9999"], "part": "include", "index": 0}
    ]


def test_a_unicode_block_and_ranges():
    assert glyphs_of(case("block")) == ["uni4E00", "uni4E01", "uni4E01.new", "uni6C35", "uni6C38"]
    # Glyphs the branch did not change are in the selection, not in the units.
    assert "uni6771" in resolve(case("block"), CATALOG)["glyphs"]
    assert glyphs_of(case("ranges")) == ["uni1F600", "uni4E00"]
    with pytest.raises(SelectionError):
        resolve({"include": [{"type": "unicode", "block": "Klingon"}]}, CATALOG)
    with pytest.raises(SelectionError):
        resolve({"include": [{"type": "unicode", "ranges": "4E00"}]}, CATALOG)


def test_a_list_pasted():
    result = resolve(case("list"), CATALOG)
    assert glyphs_of(case("list")) == ["A", "B", "uni1F600", "uni4E00", "uni6C35", "uni6C38"]
    # "永東國": a glyph per character, by the cmap.
    assert {"uni6771", "uni570B"} <= set(result["glyphs"])
    # Comments and blank lines are not entries; what matched nothing is
    # counted and named, never left out silently.
    assert result["unmatched"] == [
        {"count": 2, "entries": ["nothing-here", "U+0000"], "part": "include", "index": 0}
    ]
    # Fontra's glyph sets: a name and its code point on one line.
    assert resolve(case("list with names and code points"), CATALOG)["glyphs"] == [
        "A",
        "a",
        "uni4E01.new",
    ]


def test_fontras_glyph_sets_names_separated_by_spaces():
    """Fontra's "glyph names" format (parse-glyphset.js): names separated by
    spaces, several on a line, each an entry of its own. A name Fontra reads
    a code point in (uniXXXX, uXXXXX) gives the glyph of that code point,
    and never its letters one by one."""
    result = resolve(case("fontra glyph set, glyph names"), CATALOG)
    assert result["glyphs"] == ["A", "B", "kana", "uni1F600", "uni4E00"]
    assert result["unmatched"] == [
        {"count": 2, "entries": ["uni9999", "missing.name"], "part": "include", "index": 0}
    ]


def test_fontras_glyph_sets_tables():
    """Fontra's "TSV/CSV" format: cells separated by tabs, commas or
    semicolons, a code point column in hex with or without U+ or 0x. The
    code point first, as Fontra does (uni4E01.new;4E01 is uni4E01, the
    font's glyph for U+4E01); a header names nothing and is counted."""
    result = resolve(case("fontra glyph set, a table"), CATALOG)
    assert result["glyphs"] == ["A", "kana", "uni4E01", "uni6C35", "uni6C38"]
    assert result["unmatched"] == [
        {"count": 2, "entries": ["name;unicode", "missing,"], "part": "include", "index": 0}
    ]
    # A column of code points alone: 0x…, or four to six hex digits.
    result = resolve(case("a column of code points"), CATALOG)
    assert result["glyphs"] == ["uni4E00", "uni6771"]
    assert result["unmatched"][0]["entries"] == ["2024", "uni9999"]


def options_case(name):
    return case(f"fontra glyph set options, {name}")


def test_a_glyph_set_with_its_comment_characters():
    """A glyph set of Fontra read with its options (R2d, correctifs 2): its
    comment characters cut each line where they appear; the "glyph names"
    format is names, never characters (永 is a name Fontra shows as a
    glyph of its own)."""
    result = resolve(options_case("glyph names and comment characters"), CATALOG)
    assert result["glyphs"] == ["A", "B", "uni1F600", "uni4E00", "uni4E01.new"]
    assert result["unmatched"][0]["count"] == 2
    assert result["unmatched"][0]["entries"] == ["notHere", "永"]
    # Without comment characters, as in Fontra: "#" is a name like another.
    result = resolve(options_case("no comment characters"), CATALOG)
    assert result["glyphs"] == ["A", "kana"]
    assert result["unmatched"][0]["entries"] == ["#", "Latin"]


def test_a_glyph_set_with_a_header_and_its_columns():
    """hasHeader: the first line names the columns and is not an entry (it
    was counted as a line without a glyph); the name and code point columns
    by their names in it. A code point the font has gives its glyph
    (uni4E01.new at U+4E01 is uni4E01); one it does not have gives none,
    even for a name of the font (V at U+0391: Fontra shows another V)."""
    result = resolve(options_case("a header and named columns"), CATALOG)
    assert result["glyphs"] == ["A", "uni4E01", "uni6C35"]
    assert result["unmatched"] == [
        {"count": 3, "entries": ["bar", "E000", "V\t0391"], "part": "include", "index": 0}
    ]
    # A column by its index, even with a header; the other by its name.
    result = resolve(options_case("a header and a column by its index"), CATALOG)
    assert result["glyphs"] == ["O", "Q", "uni4E00"]
    assert result["unmatched"] == []


def test_a_glyph_set_with_decimal_code_points():
    """codePointIsDecimal, columns by their index (a number or a string):
    65 is A; 0x3042 is still read as hex, as JavaScript's parseInt does."""
    result = resolve(options_case("decimal code points by index"), CATALOG)
    assert result["glyphs"] == ["A", "B", "kana", "uni4E00"]
    assert result["unmatched"][0]["entries"] == ["zz,99999"]


def test_a_glyph_set_table_with_prefixes_and_comments():
    """U+ and 0x before a hex code point, or neither; a comment cut off
    (here "/"); a cell that is no number gives no code point."""
    result = resolve(options_case("prefixes and comments in a table"), CATALOG)
    assert result["glyphs"] == ["uni570B", "uni6771", "uni6C38"]
    assert result["unmatched"][0]["entries"] == ["w;zz"]


@pytest.mark.parametrize(
    "options, message",
    [
        (
            {"dataFormat": "tsv/csv"},
            "Without a header, a glyph set's name and code point columns are numbers, from 0.",
        ),
        (
            {"dataFormat": "tsv/csv", "hasHeader": True, "glyphNameColumn": "glyph"},
            "The glyph set's header has no column glyph.",
        ),
        ({"dataFormat": "xml"}, "Unknown glyph set format."),
        ("tsv", "A glyph set's options are an object."),
    ],
)
def test_a_glyph_set_whose_options_cannot_be_read(options, message):
    selection = {"include": [{"type": "list", "text": "name\nA\n", "options": options}]}
    with pytest.raises(SelectionError) as error:
        resolve(selection, CATALOG)
    assert str(error.value) == message


def test_a_glyph_set_keeps_the_limits_of_a_list():
    text = "A\n" * (mergeselect.MAX_LIST_LINES + 1)
    selection = {"include": [{"type": "list", "text": text, "options": {}}]}
    with pytest.raises(SelectionError, match="100,000 lines"):
        resolve(selection, CATALOG)


def test_parse_int_as_javascript():
    parse = mergeselect.js_parse_int
    assert parse("12abc") == 12 and parse("  -7") == -7 and parse("+3") == 3
    assert parse("0x1A") == 26 and parse("0x1A", 10) == 0 and parse("0X1a", 16) == 26
    assert parse("4E00", 16) == 0x4E00 and parse("4E00") == 4
    assert parse("") is None and parse("x") is None and parse("0x", 16) is None
    assert parse(2.7) == 2 and parse(True) is None and parse(None) is None


def test_text_one_word_or_several():
    """A line of one word gives a glyph per character (§3 B.2); on a line of
    several words, a word that is not ASCII too, but an ASCII one is a glyph
    name or nothing."""
    result = resolve(case("text and words"), CATALOG)
    assert result["glyphs"] == ["a", "uni570B", "uni6771", "uni6C38"]
    assert result["unmatched"][0]["entries"] == ["AV", "Hamburg"]


def test_read_line_says_each_entry():
    font = mergeselect._Font(CATALOG)
    assert mergeselect.read_line("A B", font) == [("A", ["A"]), ("B", ["B"])]
    assert mergeselect.read_line("A U+0041", font) == [("A U+0041", ["A"])]
    assert mergeselect.read_line("uni9999", font) == [("uni9999", [])]
    assert mergeselect.name_code_point("uni4e00") is None  # Fontra: upper case
    assert mergeselect.name_code_point("u1F600") == 0x1F600
    assert mergeselect.name_code_point("u110000") is None


def test_the_limits_of_a_list():
    with pytest.raises(SelectionError, match="1 MB"):
        mergeselect.list_lines("A\n" * 600_000)
    with pytest.raises(SelectionError, match="100,000"):
        mergeselect.list_lines("\n" * 100_001)
    assert mergeselect.list_lines("A\n" * 50_000)[-1] == (50_000, "A")
    # A file of 100,000 lines ends with a line break: still 100,000 lines,
    # as an editor and hive-api count them.
    assert mergeselect.count_lines("A\n" * 100_000) == 100_000
    assert mergeselect.count_lines("A\nB") == 2
    assert mergeselect.count_lines("") == 0
    assert len(mergeselect.list_lines("A\n" * 100_000)) == 100_000


def test_a_pattern_is_a_beginning_or_an_end():
    assert glyphs_of(case("pattern, a beginning")) == ["uni4E00", "uni4E01", "uni4E01.new"]
    assert glyphs_of(case("pattern, an end")) == ["A.vert"]
    # Compared as text: "?" is a character, not "any character".
    assert glyphs_of(case("pattern, a question mark is a character")) == []


@pytest.mark.parametrize(
    "pattern",
    [
        "uni4E*",
        "*.vert",
        "A*",
        "*" + "x" * 63,  # 64 characters
        "\U0002A6D6" * 63 + "*",  # 64 code points (128 in JavaScript's units)
        "?*",
        "[a-z]*",
    ],
)
def test_the_patterns_hive_reads(pattern):
    assert mergeselect.rule_problem({"type": "pattern", "pattern": pattern}) is None
    resolve({"include": [{"type": "pattern", "pattern": pattern}]}, CATALOG)


@pytest.mark.parametrize(
    "rule",
    [
        {"type": "pattern", "pattern": ""},
        {"type": "pattern", "pattern": "*"},
        {"type": "pattern", "pattern": "uni4E"},  # no star
        {"type": "pattern", "pattern": "uni*E"},  # a star inside
        {"type": "pattern", "pattern": "*a*"},  # two stars
        {"type": "pattern", "pattern": "*a*a*a*a*a*a*a*a*b"},  # the re-check's
        {"type": "pattern", "pattern": "uni4E* *.vert"},  # several patterns
        {"type": "pattern", "pattern": "*" + "x" * 64},  # 65 characters
        {"type": "pattern", "pattern": ["uni4E*"]},
        {"type": "pattern"},
        {"type": "pattern", "pattern": "uni4E*", "patterns": ["*.vert"]},
    ],
)
def test_the_patterns_hive_refuses(rule):
    assert mergeselect.rule_problem(rule) == mergeselect.PATTERN_FORM
    with pytest.raises(SelectionError, match="beginning or an end"):
        resolve({"include": [rule]}, CATALOG)


def test_a_status_takes_sources_not_glyphs():
    assert units(case("status")) == [
        ("source", "A", "Light/foreground"),
        ("source", "A.vert", "Light/foreground"),
        ("source", "B", "Light/foreground"),
        ("source", "B", "Bold/foreground"),
        ("source", "uni1F600", "Light/foreground"),
    ]
    # Not A's own keys, nor its Bold (status 1).
    assert ("glyph", "A") not in units(case("status"))
    assert units(case("status 2")) == [
        ("source", "uni6C35", "Light/foreground"),
        ("source", "uni6C38", "Light/foreground"),
    ]
    # 4.0 is 4 (JSON does not tell them apart in the browser).
    assert units({"include": [{"type": "status", "status": 4.0}]}) == units(case("status"))


def test_a_source_by_name():
    assert units(case("source by its font source's name")) == [
        ("source", "A", "Bold/foreground"),
        ("source", "B", "Bold/foreground"),
    ]
    assert units(case("source by its own name")) == [("source", "B", "B-local")]
    assert ("source", "A", "Light/foreground") in units(case("source by its identifier"))
    # A source the font does not have takes nothing.
    assert units({"include": [{"type": "source", "source": "Heavy"}]}) == []


def test_an_author_and_a_period():
    assert glyphs_of(case("author")) == ["A", "B"]
    assert glyphs_of({"include": [{"type": "author", "author": "Nobody"}]}) == []
    assert glyphs_of(case("period")) == ["B", "uni4E01", "uni4E01.new", "uni6C35", "uni6C38"]


def test_the_kerning_whole_or_of_the_glyphs_chosen():
    assert units(case("kerning whole")) == [u for u in ALL if u[0] in ("pair", "group")]
    # Both sides in the selection, a group when all its glyphs are.
    assert [u for u in units(case("kerning of selected glyphs")) if u[0] in ("pair", "group")] == [
        ("pair", "kern", "A", "V"),
        ("pair", "kern", "@O", "A"),
        ("pair", "kern", "@O", "V"),
        ("group", "kern", "1", "O"),
    ]
    assert [
        u for u in units(case("kerning of selected glyphs, a group not whole")) if u[0] == "pair"
    ] == [("pair", "kern", "A", "V")]
    # A glyph excluded takes its pairs out with it.
    assert [
        u
        for u in units(case("kerning of selected glyphs, then excluded"))
        if u[0] in ("pair", "group")
    ] == [("pair", "kern", "@O", "A"), ("group", "kern", "1", "O")]


def test_a_kerning_group_is_at_name_as_in_fontra():
    """Fontra writes a group "@name" in a pair (core/kernutils.py); a side
    without "@" is a glyph, even when a group has that name."""
    taken = units(case("kerning of selected glyphs, a name that is also a group's"))
    assert ("pair", "kern", "round", "V") not in taken
    assert ("pair", "kern", "@O", "V") in taken
    catalog = json.loads(json.dumps(CATALOG))
    for unit in catalog["units"]:
        if unit["key"] == ["pair", "kern", "round", "V"]:
            unit["key"] = ["pair", "kern", "@round", "V"]
    selection = case("kerning of selected glyphs, a name that is also a group's")
    assert ["pair", "kern", "@round", "V"] in resolve(selection, catalog)["units"]


def test_the_glyph_info_of_the_glyphs_chosen():
    assert [u for u in units(case("glyph info of selected glyphs")) if u[0] == "info"] == [
        ("info", "uni4E00"),
        ("info", "uni4E01"),
        ("info", "uni4E01.new"),
    ]
    with pytest.raises(SelectionError):
        resolve(
            {"include": [{"type": "area", "area": "fontInfo", "of": "selectedGlyphs"}]}, CATALOG
        )


def test_exclusions_and_areas():
    taken = units(case("everything except font settings"))
    assert [u for u in taken if u[0] == "fontData"] == [
        ("fontData", "customData", "fontra.projectGlyphSets")
    ]
    assert ("file", "features.txt") not in taken
    assert ("file", "notes/readme.txt") in taken
    assert glyphs_of(case("glyphs except a pattern")) == ["A", "A.vert", "B"]
    assert units(case("approved sources except A")) == [
        ("source", "A.vert", "Light/foreground"),
        ("source", "B", "Light/foreground"),
        ("source", "B", "Bold/foreground"),
        ("source", "uni1F600", "Light/foreground"),
    ]
    assert units(case("font info and plug-in data")) == [
        ("fontData", "fontInfo"),
        ("fontData", "customData", "fontra.projectGlyphSets"),
        ("file", "notes/readme.txt"),
    ]


def test_by_hand():
    assert units(case("by hand")) == [
        ("glyph", "A"),
        ("source", "A", "Light/foreground"),
        ("source", "B", "Light/foreground"),
        ("source", "B", "Bold/foreground"),
        ("source", "B", "B-local"),
        ("pair", "kern", "A", "V"),
    ]
    assert units(case("removed beats added")) == [
        ("source", "B", "Light/foreground"),
        ("source", "B", "Bold/foreground"),
    ]


@pytest.mark.parametrize(
    "rule, sentence",
    [
        ({"type": "status", "statuses": [4]}, mergeselect.STATUS_FORM),
        ({"type": "status", "statuses": [4] * 75_488}, mergeselect.STATUS_FORM),
        ({"type": "status", "status": [4]}, mergeselect.STATUS_FORM),
        ({"type": "status", "status": "4"}, mergeselect.STATUS_FORM),
        ({"type": "status", "status": 4.5}, mergeselect.STATUS_FORM),
        ({"type": "status", "status": True}, mergeselect.STATUS_FORM),
        ({"type": "status", "status": -1}, mergeselect.STATUS_FORM),
        ({"type": "status", "status": 10**9}, mergeselect.STATUS_FORM),
        ({"type": "status", "status": 4, "labels": ["Approved"]}, mergeselect.STATUS_FORM),
        ({"type": "status"}, mergeselect.STATUS_FORM),
        ({"type": "source", "names": ["Bold", "Black"]}, mergeselect.SOURCE_FORM),
        ({"type": "source", "axis": "wght", "value": 700}, mergeselect.SOURCE_FORM),
        ({"type": "source", "source": ""}, mergeselect.SOURCE_FORM),
        ({"type": "source", "source": "x" * 257}, mergeselect.SOURCE_FORM),
        ({"type": "source", "source": ["Bold"]}, mergeselect.SOURCE_FORM),
        ({"type": "author", "authors": ["ana"]}, mergeselect.AUTHOR_FORM),
        ({"type": "author", "author": ""}, mergeselect.AUTHOR_FORM),
        ({"type": "author", "author": 3}, mergeselect.AUTHOR_FORM),
        ({"type": "author", "author": "ana", "authors": ["leo"]}, mergeselect.AUTHOR_FORM),
    ],
)
def test_a_status_a_source_an_author_take_one(rule, sentence):
    """RV-R2D-2: one status, one source, one author, in one form; any other
    is refused, before anything is resolved (422 on the server)."""
    assert mergeselect.rule_problem(rule) == sentence
    with pytest.raises(SelectionError) as error:
        resolve({"include": [rule]}, CATALOG)
    assert str(error.value) == sentence


@pytest.mark.parametrize(
    "rule",
    [
        {"type": "status", "status": 0},
        {"type": "status", "status": 4},
        {"type": "source", "source": "Bold"},
        {"type": "author", "author": "Ana López"},
        {"type": "author", "author": "x" * 256},
    ],
)
def test_the_one_value_forms_hive_reads(rule):
    assert mergeselect.rule_problem(rule) is None
    resolve({"include": [rule]}, CATALOG)


def test_twenty_rules_at_most():
    """At most MAX_RULES rules, "include" and "except" together."""
    rule = {"type": "pattern", "pattern": "A*"}
    resolve({"include": [rule] * 12, "exclude": [rule] * 8}, CATALOG)
    for include, exclude in ((21, 0), (11, 10), (0, 21)):
        selection = {"include": [rule] * include, "exclude": [rule] * exclude}
        with pytest.raises(mergeselect.SelectionTooLarge) as error:
            mergeselect.check_size(selection)
        assert str(error.value) == (
            "This selection has too many rules: 21 (20 at most)."
            " Use a list or a glyph set for many names."
        )
        with pytest.raises(mergeselect.SelectionTooLarge):
            resolve(selection, CATALOG)
    # Counted before the forms are read: 100,000 rules cost nothing more.
    with pytest.raises(mergeselect.SelectionTooLarge, match="100,000"):
        resolve({"include": [{"type": "magic"}] * 100_000}, CATALOG)


def test_nothing_of_the_old_matching_is_left():
    """The patterns are compared as text: no regular expression is built
    from what a person typed, and the old matcher is gone."""
    assert not hasattr(mergeselect, "_glob")
    assert not hasattr(mergeselect, "MAX_PATTERNS")
    with open(mergeselect.__file__, encoding="utf-8") as file:
        assert "re.escape" not in file.read()


@pytest.mark.parametrize(
    "selection",
    [
        [],
        {"version": 2},
        {"include": "everything"},
        {"include": [{"type": "magic"}]},
        {"include": [{"type": "area", "area": "kerning", "of": "everything"}]},
        {"include": [{"type": "glyphSet", "name": "JIS 1"}]},
        {"add": [3]},
        {"include": [{"type": "list", "text": 3}]},
    ],
)
def test_what_is_not_a_selection(selection):
    with pytest.raises(SelectionError):
        resolve(selection, CATALOG)


def test_a_catalog_from_another_version():
    with pytest.raises(SelectionError):
        resolve({"include": [{"type": "everything"}]}, dict(CATALOG, version=2))


def deps(*keys):
    return dependencies([list(k) for k in keys], CATALOG)


def test_a_glyph_made_travels_whole_with_its_row():
    found = deps(("source", "uni4E00", "Light/foreground"))
    assert sorted(map(tuple, found["added"])) == [("glyph", "uni4E00"), ("info", "uni4E00")]
    # Its row alone brings the glyph too.
    assert sorted(map(tuple, deps(("info", "uni4E00"))["added"])) == [
        ("glyph", "uni4E00"),
        ("source", "uni4E00", "Light/foreground"),
    ]


def test_a_renamed_glyph_travels_with_its_other_name():
    found = deps(("glyph", "uni4E01"))
    assert sorted(map(tuple, found["added"])) == [
        ("glyph", "uni4E01.new"),
        ("info", "uni4E01"),
        ("info", "uni4E01.new"),
        ("source", "uni4E01", "Light/foreground"),
        ("source", "uni4E01.new", "Light/foreground"),
    ]


def test_a_glyph_with_its_background_image():
    assert deps(("source", "B", "Light/foreground"))["added"] == [
        ["file", "background-images/img-b.png"]
    ]
    assert deps(("source", "A", "Light/foreground"))["added"] == []


def test_what_is_signalled():
    found = deps(("source", "uni4E00", "Light/foreground"))["signalled"]
    assert found["components"] == {
        "glyphs": ["uni4E00"],
        "components": ["uni6C35", "uni6C38"],
    }
    found = deps(
        ("source", "uni6C35", "Light/foreground"), ("source", "uni6C38", "Light/foreground")
    )
    assert found["signalled"]["usedOnTarget"] == [
        {"glyph": "uni6C35", "count": 486},
        {"glyph": "uni6C38", "count": 12},
    ]
    assert found["signalled"]["components"] == {"glyphs": [], "components": []}
    # features.txt naming glyphs the target will not have.
    assert deps(("file", "features.txt"))["signalled"]["features"] == [
        "uni4E00",
        "uni4E01.new",
        "uni570B",
    ]
    assert deps(("file", "features.txt"), ("glyph", "uni4E00"))["signalled"]["features"] == [
        "uni4E01.new",
        "uni570B",
    ]


def test_counts():
    taken = units(case("status"))
    assert mergeselect.counts([list(u) for u in taken], CATALOG) == {
        "glyphs": 4,
        "changedGlyphs": 9,
        "areas": {"glyphs": 5},
    }


def test_in_words():
    assert describe(case("everything except font settings")) == (
        "everything; except font info, axes and sources, features, development status"
    )
    assert describe(case("kerning of selected glyphs")) == (
        "a list of 4 lines, kerning of these glyphs"
    )
    assert describe(case("by hand")) == "names beginning with A; 2 added and 2 removed by hand"
    assert describe(case("pattern, an end")) == "names ending with .vert"
    assert describe(case("status")) == "sources with status 4"
    assert describe(case("source by its font source's name")) == "sources Bold"
    assert describe(case("author")) == "changed by ana lópez"
    assert describe({}) == "nothing"


def test_the_lists_fingerprints():
    found = mergeselect.list_fingerprints(case("list"))
    assert found[0]["part"] == "include" and found[0]["entries"] == 7
    assert len(found[0]["sha256"]) == 64


def test_the_unicode_blocks_are_fonttools():
    unicodedata = pytest.importorskip("fontTools.unicodedata")
    for first, last, name in mergeselect.unicode_blocks():
        assert unicodedata.block(chr(first)) == name
        assert unicodedata.block(chr(last)) == name
