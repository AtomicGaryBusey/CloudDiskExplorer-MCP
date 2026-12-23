"""How cdexp_job_results' where tests match (the 2026-12-23 hunt): times with fractions, hash-like texts, backslashes in
JSON cells, Unicode forms, mail's store numbers and joined columns."""
from __future__ import annotations

import json

import pytest

import clouddiskexplorer_mcp.server as srv


def _kept(cells, test):
    tests = srv._where_tests({"c": test})
    found = srv._Matched(0, len(cells), srv.time.monotonic() + 20, tests)
    rows = [{"c": c, "n": i} for i, c in enumerate(cells)]
    try:
        assert found.feed(rows, tests) == len(rows)
    finally:
        srv._close_matcher(found)
    return [r["n"] for r in found.kept]


# -- item 1: a time bound without a fraction ----------------------------------------------------------------------------

TIMES = ["2015-03-25T10:15:32.9999999Z", "2015-03-25T10:15:33Z", "2015-03-25T10:15:33.1234567Z",
         "2015-03-25T10:15:33.5Z", "2015-03-25T10:15:34Z", "2015-03-26T00:00:00.5000000Z", None]


@pytest.mark.parametrize("test, kept", [
    ({"gte": "2015-03-25T10:15:33Z", "lt": "2015-03-26T00:00:00Z"}, [1, 2, 3, 4]),
    ({"gte": "2015-03-25T10:15:33Z", "lte": "2015-03-25T10:15:33Z"}, [1, 2, 3]),  # the whole second
    ({"gt": "2015-03-25T10:15:33Z"}, [2, 3, 4, 5]),
    ({"gt": "2015-03-25T10:15:33Z", "lte": "2015-03-25T10:15:33Z"}, [2, 3]),
    ({"lt": "2015-03-25T10:15:33Z"}, [0]),
    ({"lte": "2015-03-25T10:15:33.123456700Z"}, [0, 1, 2]),  # a fraction given: that instant, however long it is written
    ({"gte": "2015-03-25T10:15:33.12345670Z", "lt": "2015-03-25T10:15:33.50Z"}, [2]),
    ({"gte": "2015-03-26"}, [5]),  # a date alone stays text
    ({"lte": "2015-03-25T10:15:33"}, [0]),  # another form: text
])
def test_full_utc_times_order_by_instant(test, kept):
    assert _kept(TIMES, test) == kept


def test_a_cell_in_another_form_is_compared_as_text():
    assert _kept(["2015-03-25T10:15:33+00:00", "2015-03-25T10:15:33Z"], {"gte": "2015-03-25T10:15:33Z"}) == [1]


def test_distincts_first_and_last_times_are_by_instant():
    found = srv._Matched(0, 9, float("inf"), distinct="c")
    for when in ("2021-01-01T00:00:01.5Z", "2021-01-01T00:00:01Z", "2021-01-01T00:00:01.25Z"):
        found._tally({"c": "a", "time": when})
    value = found.distinct_values(0, 9)["values"][0]
    assert (value["first_time"], value["last_time"]) == ("2021-01-01T00:00:01Z", "2021-01-01T00:00:01.5Z")


def test_the_range_seen_is_by_instant():
    tests = srv._where_tests({"c": {"gte": "2022-01-01T00:00:00Z"}})
    found = srv._Matched(0, 9, float("inf"), tests)
    found.feed([{"c": "2021-01-01T00:00:01.5Z"}, {"c": "2021-01-01T00:00:01Z"}], tests)
    seen = found.report()["where_range_seen"]["c"]
    assert seen == {"least": "2021-01-01T00:00:01Z", "most": "2021-01-01T00:00:01.5Z"}


# -- item 2: hash-like texts and versions are texts -----------------------------------------------------------------------

@pytest.mark.parametrize("cells, test, kept", [
    (["52E41234", "61E41777"], {"eq": "52E41234"}, [0]),
    (["52E41234", "61E41777"], {"eq": "52e41234"}, [0]),
    (["0E123456", "0E999999"], {"in": ["0E123456"]}, [0]),
    (["52E41234", "61E41777"], {"not_in": ["52E41234"]}, [1]),
    (["0E123456", 0], {"eq": 0}, [1]),  # nor against a number
    (["1.10", "1.1"], {"eq": "1.1"}, [1]),
    (["0012", "12", 12], {"eq": "12"}, [1, 2]),
    (["0012", "12", 12], {"eq": 12}, [1, 2]),
    ([9007199254740993, "9007199254740993", "9007199254740992"], {"eq": 9007199254740993}, [0, 1]),
    ([9007199254740993, "9007199254740993", "9007199254740992"], {"eq": "9007199254740993"}, [0, 1]),
    ([1.5, "1.5"], {"eq": "1.5"}, [0, 1]),
    ([1.5], {"eq": "1.50"}, [0]), (["1.50"], {"eq": 1.5}, [0]),  # a number and a text: as numbers
    ([["52E41234"], ["61E41777"]], {"contains": "52E41234"}, [0]),
    (["52E41234", "61E41777"], {"gt": "52E41234"}, [1]),  # as text, not two infinities
    (["9", "10", 11], {"gte": "10"}, [1, 2]),  # decimal texts still order as numbers
])
def test_two_texts_are_equal_only_as_text(cells, test, kept):
    assert _kept(cells, test) == kept


# -- item 3: a backslash or a quote in a list, an object or a JSON text ---------------------------------------------------

DATA = [json.dumps({"Image": "C:\\Users\\bob\\evil.exe", "say": 'a "b"'}, separators=(",", ":")),
        json.dumps({"Image": "C:\\Windows\\x.exe"}), json.dumps({"Image": "/usr/bin/x"}), None]
LISTS = [["C:\\Users\\bob\\evil.exe", "x"], ["C:\\Windows\\x.exe"], [], None]


@pytest.mark.parametrize("cells", [DATA, LISTS, [json.loads(c) if c else c for c in DATA],
                                   [json.dumps(c) if c is not None else c for c in LISTS]])
@pytest.mark.parametrize("positive, negative", [
    ({"any": ["zzz", "Users\\BOB"]}, {"not_any": ["zzz", "Users\\BOB"]}), ("users\\bob", {"not": ["zzz", "users\\bob"]}),
    ({"regex": r"users\\bob"}, {"not_regex": r"users\\bob"}), ({"regex": "users.bob"}, {"not_regex": "users.bob"}),
])
def test_a_path_is_found_as_it_reads_in_a_json_cell(cells, positive, negative):
    assert _kept(cells, positive) == [0]
    assert _kept(cells, negative) == [1, 2]  # the rest, but for the null cell


def test_contains_in_a_json_text_and_what_case_sensitive_keeps():
    assert _kept(DATA, {"contains": ["users\\bob", 'a "b"']}) == [0]
    assert _kept(DATA, {"not_contains": "users\\bob"}) == [1, 2]
    assert _kept(DATA, {"any": "users\\bob", "case_sensitive": True}) == []
    assert _kept(DATA, {"any": "Users\\bob", "case_sensitive": True}) == [0]
    assert _kept(DATA, "Users\\\\bob") == [0]  # written as JSON writes it: as before
    assert _kept(DATA, {"regex": r"^\{.*\}$"}) == [0, 1, 2]  # ^ and $ stay the cell's ends
    assert _kept(DATA, {"regex": "^C:"}) == []
    assert _kept(DATA, {"regex": r"Users\\\\bob"}) == [0]  # as JSON writes it: as before


def test_other_writers_escapes_are_read_and_plain_text_is_not():
    cells = ['{"n":"jos\\u00e9 \\ud83d\\ude00"}', '["a\\tb"]', "[x] C:\\\\Users\\\\bob", "C:\\\\Users", "[" * 100_000 + "\\\\"]
    assert _kept(cells, "josé 😀") == [0] and _kept(cells, "a\tb") == [1]
    assert _kept(['  {"p": "a\\\\b \\t"}'], "a\\b") == [0]
    assert _kept(cells, "s\\bob") == []  # no JSON: two backslashes are two
    assert _kept(['"C:\\\\Users\\\\bob"'], "s\\bob") == []  # nor is a quoted text a list or an object
    assert srv._column_form(cells[-1]) == "text"


def test_a_form_that_decoding_brings_back_is_scrubbed():
    tests = srv._where_tests({"c": {"any": "\\\\host\\secret"}})
    for test in (tests, srv._where_tests({"c": {"regex": r"host.secret"}}), srv._where_tests({"c": "host\\secret"})):
        found = srv._Matched(0, 9, srv.time.monotonic() + 20, test)
        found.scrub = lambda text, column=None: text.replace("host\\secret", "[hidden]")
        try:
            found.feed([{"c": '{"p":"\\\\\\\\host\\\\secret"}'}], test)
        finally:
            srv._close_matcher(found)
        assert found.count == 0


def test_the_absent_note_agrees_with_a_plain_string():
    tests = srv._where_tests({"c": {"eq": "Users\\bob"}})
    found = srv._Matched(0, 9, float("inf"), tests)
    found.feed([{"c": DATA[0]}], tests)
    out = found.report()
    assert out["where_inside_values"] == {"c": ["Users\\bob"]} and "where_absent_columns" not in out


def test_a_cell_is_decoded_once_and_only_when_a_test_needs_it(monkeypatch):
    calls = []
    real = srv._unescaped
    monkeypatch.setattr(srv, "_unescaped", lambda *a: calls.append(1) or real(*a))
    assert _kept(DATA[:1], {"any": ["zzz", "bob.exe"]}) == [] and calls == []
    assert _kept(DATA[:1], {"not_any": ["z\\z", "y\\y"], "not": "x\\x"}) == [0] and len(calls) == 1


def test_column_forms_tell_json_lists_apart():
    rows = [{"names": '["/a/bcd.txt"]', "names_json": '[{"name": "a"}]', "data": '{"k": 1}', "text": "{a}"}]
    assert srv._column_forms(rows)["column_forms"] == {
        "names": "JSON list", "names_json": "JSON list read by item", "data": "JSON object", "text": "text"}


# -- item 8: an accented letter in either Unicode form ----------------------------------------------------------------------

APART, ONE = "/Users/JOSE\u0301/a", "/users/jos\u00e9/a"


@pytest.mark.parametrize("name", ["jos\u00e9", "jose\u0301"])
def test_an_accented_name_matches_in_either_unicode_form(name):
    cells = [APART, ONE, "/users/jan/a", json.dumps({"p": ONE})]
    whole = f"/users/{name}/a"
    for test in (name, {"any": name}, {"contains": name}, {"regex": name + "/"}):
        assert _kept(cells, test) == [0, 1, 3], test
    for test in ({"not": name}, {"not_any": name}, {"not_contains": name}, {"not_regex": name + "/"}):
        assert _kept(cells, test) == [2], test
    assert _kept(cells, {"eq": whole}) == _kept(cells, {"in": [whole]}) == _kept(cells, {"prefix": whole}) == [0, 1]
    assert _kept(cells, {"not_in": [whole]}) == _kept(cells, {"not_prefix": whole}) == [2, 3]
    assert _kept([[APART], [ONE]], {"contains": whole}) == [0, 1]


def test_only_the_same_character_in_another_form_matches():
    assert _kept(["x\u00b2", "x2"], "x\u00b2") == [0]  # a superscript is no digit


def test_case_sensitive_keeps_the_forms_apart():
    for test in ({"any": "jos\u00e9"}, {"regex": "jos\u00e9"}, {"eq": ONE}, {"prefix": ONE}):
        assert _kept([APART.lower(), ONE], {**test, "case_sensitive": True}) == [1], test
    assert _kept([APART.lower(), ONE], {"regex": "jose\u0301", "case_sensitive": True}) == [0]


# -- item 11: mail's store numbers in every whole-value test ----------------------------------------------------------------

STORES = {"per_store": [{"store": f"/oe/{n}.dbx", "index": i} for i, n in enumerate("abc", 1)]}


@pytest.mark.parametrize("test, matched, read_as", [
    ({"not_in": ["1"]}, ["b", "c"], ["1"]), ({"not_in": [1, "2"]}, ["c"], ["1", "2"]), ({"eq": "1"}, ["a"], ["1"]),
    ({"eq": 1, "in": ["2"]}, [], ["1", "2"]), ({"in": ["1", "2"], "not_in": ["2"]}, ["a"], ["1", "2"]),
    ({"in": ["1", "2"], "not_in": ["/oe/b.dbx"]}, ["a"], ["1", "2"]),  # each test by itself
    ({"not_in": ["1", "9"]}, ["a", "b", "c"], None), ({"eq": True}, [], None), ({"any": "1"}, [], None),
])
async def test_store_numbers_are_read_in_eq_in_and_not_in(call, monkeypatch, test, matched, read_as):
    from test_round26 import _job
    from test_r1203 import FsVolume
    rows = [{"store": f"/oe/{n}.dbx", "subject": n} for n in "abc"]
    _job(monkeypatch, rows, "mail", ["mail"], FsVolume("ntfs"), summary=STORES)
    out = await call("cdexp_job_results", job_id="1-1", where={"store": test})
    assert [r["subject"] for r in out["rows"]] == matched
    assert sorted(out.get("store_read_as", {})) == (read_as or [])


# -- a prefix test on a joined column reads its first value only --------------------------------------------------------------

@pytest.mark.parametrize("test, matched, notes", [
    ({"not_prefix": "C:\\Windows\\"}, ["b.exe"], ["JOINED_PREFIX_NOTE"]),
    ({"prefix": "C:\\"}, ["a.exe", "b.exe"], ["JOINED_PREFIX_NOTE"]),  # it left no row out
    ({"not_prefix": "D:\\", "not_any": "\\users\\"}, [], ["JOINED_WHERE_NOTE", "JOINED_PREFIX_NOTE"]),
    ({"not_any": "zzz"}, ["a.exe", "b.exe"], []), ({"any": "\\users\\"}, ["a.exe", "b.exe"], []),
    ("\\users\\", ["a.exe", "b.exe"], []),  # plain text
])
async def test_a_prefix_on_joined_paths_says_it_tests_the_first(call, monkeypatch, test, matched, notes):
    from test_r1110 import _job
    rows = [{"program": "a.exe", "paths": "C:\\Windows\\a.exe | C:\\Users\\a\\a.exe"},
            {"program": "b.exe", "paths": "C:\\Users\\a\\b.exe | C:\\Windows\\b.exe"}]
    _job(monkeypatch, rows, "launched", ["launched"])
    out = await call("cdexp_job_results", job_id="1-1", where={"paths": test})
    assert [r["program"] for r in out["rows"]] == matched
    assert out.get("where_joined_note", "") == ". ".join(getattr(srv, n).format(columns="paths") for n in notes)
    _job(monkeypatch, rows, "execution", ["execution"])  # another kind's text is no list
    assert "where_joined_note" not in await call("cdexp_job_results", job_id="1-1", where={"paths": test})
