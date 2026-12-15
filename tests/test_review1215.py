"""The engineering review's MCP findings, as the independent validation confirmed them (2026-12-15), one block each."""
from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import textutil

# -- D-908: a Windows source path's file name and stem are forms to hide ------------------------------------------------


@pytest.mark.parametrize("path, name, stem", [
    (r"C:\cases\Smith-Case\SCHARDT.E01", "SCHARDT.E01", "SCHARDT"),
    ("d:/cases/x/DISK.vhdx", "DISK.vhdx", "DISK"),
    (r"\\server\share\cases\IMG.dd", "IMG.dd", "IMG"),
    ("/Users/a/cases/SCHARDT.001", "SCHARDT.001", "SCHARDT"),
])
def test_a_sources_name_and_stem_are_forms_whatever_its_separators(path, name, stem):
    assert {path, name, stem} <= srv._path_forms(path)


def test_a_posix_name_with_a_backslash_is_one_name():
    forms = srv._path_forms("/home/u/a\\b.img")
    assert "a\\b.img" in forms and "b.img" not in forms and "b" not in forms


def test_a_parents_file_name_too():
    assert srv._parent_forms(r"D:\vm\base.vmdk") == {r"D:\vm\base.vmdk", "base.vmdk"}


def test_a_windows_description_is_scrubbed_where_cdexp_names_only_the_file():
    forms = srv._description_forms(r"C:\cases\Smith-Case\SCHARDT.E01")
    assert "SCHARDT.E01" in forms and "SCHARDT" in forms


# -- D-308: grep's and unified-log's regexes get the where filter's guard ----------------------------------------------

@pytest.mark.parametrize("regex", ["(a+)+b", "(a|aa)*c", "(?P<x>a)(?P=x)", "(?P<w>\\w+)(?P=w)"])
def test_a_grep_regex_that_can_backtrack_without_end_is_refused(regex):
    with pytest.raises(srv.ToolError, match="grep regex: nested repetition"):
        srv._check_grep_patterns({"regex": [regex]})


def test_a_plain_grep_regex_passes():
    srv._check_grep_patterns({"regex": ["a+b", "x\\d{1,3}"]})


def test_unified_log_grep_too():
    with pytest.raises(srv.ToolError, match="unified-log grep: nested repetition"):
        srv._check_parity("unified-log", {"grep": "(a+)+$"})
    srv._check_parity("unified-log", {"grep": "error .*denied"})


# -- D-1005: a case-insensitive UTF-16LE literal folds characters, never bytes ------------------------------------------

@pytest.mark.parametrize("asked, other", [("乡", "乁"), ("中", "渭"), ("A乡", "a乁")])
def test_a_cjk_character_never_matches_another(asked, other):
    needle = textutil.needles(asked, ["utf-16le"], False, False)[0]
    assert needle.pattern.search(asked.encode("utf-16-le"))
    assert not needle.pattern.search(other.encode("utf-16-le"))


def test_ascii_letters_still_fold_in_utf16le():
    needle = textutil.needles("Secret Ä", ["utf-16le"], False, False)[0]
    assert needle.pattern.search("xsECRET Äx".encode("utf-16-le"))
    assert not needle.pattern.search("xsECRET äx".encode("utf-16-le"))  # ASCII only, as before


def test_a_lists_literal_is_told_by_its_characters():
    needle = textutil.needles(["乡", "乁", "Ab"], ["utf-16le"], False, False)[0]
    for text, index in (("乁", 1), ("乡", 0), ("aB", 2)):
        assert needle.which(needle.pattern.search(text.encode("utf-16-le")).group()) == index


def test_utf8_and_latin1_and_case_sensitive_are_as_before():
    assert textutil.needles("abc", ["utf-8"], False, False)[0].pattern.flags & __import__("re").IGNORECASE
    sensitive = textutil.needles("乡", ["utf-16le"], True, False)[0]
    assert sensitive.pattern.pattern == __import__("re").escape("乡".encode("utf-16-le"))


def test_the_numeric_reference_refusal_no_longer_offers_a_named_one():
    assert "refer to it as (?P=name)" not in srv.GREP_NUMERIC_REF and "by name is refused too" in srv.GREP_NUMERIC_REF


def test_a_non_ascii_letter_is_never_folded_when_telling_the_literal():
    needle = textutil.needles(["Ä", "ä"], ["utf-16le"], False, False)[0]
    assert needle.which(needle.pattern.search("ä".encode("utf-16-le")).group()) == 1


# -- D-205: a held output whose name starts with a formula character is read as cdexp wrote it -------------------------

UNCELL_CASES = ["'-dash.txt", "''quoted", "'plain", "-", "'-", "ok", "'=x", "'+y", "'@z", "'\tt", "'\rr", "", "a'-b"]


def test_uncell_undoes_cdexps_formula_quote():
    assert [srv._uncell(v) for v in UNCELL_CASES] == [
        "-dash.txt", "'quoted", "'plain", "-", "'-", "ok", "=x", "+y", "@z", "\tt", "\rr", "", "a'-b"]
    assert srv._uncell(None) is None


def test_uncell_is_cdexps_own_where_cdexp_has_it():
    import json
    import subprocess

    import conftest
    code = ("import json, sys; from cdexp import ops; "
            "print(json.dumps([ops.uncell(v) for v in json.loads(sys.stdin.read())]))")
    done = subprocess.run([str(conftest.CDEXP_PYTHON), "-c", code], input=json.dumps(UNCELL_CASES), text=True,
                          capture_output=True, timeout=60)
    if done.returncode:
        pytest.skip("this cdexp has no ops.uncell (it arrived in f1a1c650)")
    assert json.loads(done.stdout) == [srv._uncell(v) for v in UNCELL_CASES]


def test_a_held_dash_output_is_joined_as_its_real_name(tmp_path):
    row = srv._absolute_output({"output": "'-dash.txt", "path": "/-dash.txt"}, tmp_path)
    assert row["output"] == str(tmp_path / "-dash.txt")
    nested = srv._absolute_output({"output": "'-a/b.txt"}, tmp_path)
    assert nested["output"] == str(tmp_path / "-a" / "b.txt")
    absolute = str(tmp_path / "abs" / "'x")  # absolute on every platform (RTX: "/abs/'x" has no drive on Windows)
    assert srv._absolute_output({"output": absolute}, tmp_path)["output"] == absolute  # absolute: as it is


# -- security review of 32cb37e: the guard fails closed, and sees the pattern cdexp runs --------------------------------

@pytest.mark.parametrize("regexes", [["a)(b+)+("], ["a+b", "x)|(y"], [")("]])
def test_a_fragment_that_only_compiles_joined_is_refused(regexes):
    with pytest.raises(srv.ToolError, match="each must be a whole regular expression"):
        srv._check_grep_patterns({"regex": regexes})


def test_the_guard_fails_closed_and_checks_the_joined_pattern(monkeypatch):
    assert srv._regex_risky("(") is True  # a pattern the parser refuses is never called safe
    seen = []
    real = srv._regex_risky

    def spy(pattern):
        seen.append(pattern)
        return real(pattern)

    monkeypatch.setattr(srv, "_regex_risky", spy)
    srv._check_grep_patterns({"regex": ["a+b", "c"]})
    assert "(?P<r0>a+b)|(?P<r1>c)" in seen  # the joined pattern, as cdexp compiles it


def test_a_bad_where_regex_still_says_what_is_wrong():
    with pytest.raises(srv.ToolError) as refused:
        srv._where_tests({"a": {"regex": "("}})
    assert "nested repetition" not in str(refused.value)


# -- D-906: the dropped-null diagnostic counts not_regex, and not a regex test's own drops ------------------------------

def _matched(where):
    return srv._Matched(0, 10, float("inf"), srv._where_tests(where))


def test_not_regex_alone_counts_its_null_rows():
    assert _matched({"a": {"not_regex": "y"}}).null_dropped == {"a": 0}


def test_a_regex_beside_not_counts_none():
    assert _matched({"a": {"not": "y", "regex": "z"}}).null_dropped == {}
    assert _matched({"a": {"not": "y"}}).null_dropped == {"a": 0}  # not alone, as before


# -- D-913: triage gives exFAT's few-names hint; the Recycle Bin's samples shrink with the rest ---------------------------

async def test_triage_on_an_exfat_index_with_few_names_gives_its_hint(call, monkeypatch):
    await call("cdexp_index_volume", disk="exfat", volume="0", wait_seconds=60)
    monkeypatch.setattr(srv, "TRIAGE_FEW_NAMES", 10 ** 6)
    out = await call("cdexp_triage", disk="exfat", volume="0")
    assert out["hint"] == srv.TRIAGE_EXFAT_HINT


# -- D-914: the Recycle Bin contents count is summed over pages ----------------------------------------------------------

def test_merged_pages_sum_the_recycle_bin_count():
    a = [([], set(), None, {"recycle-bin-contents": 0})]
    b = [(["recycle-bin-contents"], set(), None, {"recycle-bin-contents": 5})]
    assert srv._merge_wanted(a, b)[0][3]["recycle-bin-contents"] == 5
    c = [([], set(), None, {"recycle-bin-contents": 2})]
    assert srv._merge_wanted(c, b)[0][3]["recycle-bin-contents"] == 7
    assert srv._merge_wanted(c, b, same_rows=True)[0][3]["recycle-bin-contents"] == 5
    assert "recycle-bin-contents" not in srv._merge_wanted([([], set(), None, {})], [([], set(), None, {})])[0][3]


# -- D-904: a fraction is cut to nanoseconds, never rounded a second up; a one-item JSON list stays JSON ---------------

@pytest.mark.parametrize("value, utc", [("0.9999999999", "1970-01-01T00:00:00.999999999Z"),
                                        ("1.9999999999", "1970-01-01T00:00:01.999999999Z"),
                                        ("0.5", "1970-01-01T00:00:00.5Z"),
                                        ("-0.0000000001", "1969-12-31T23:59:59.999999999Z")])
def test_a_fraction_never_loses_its_second(value, utc):
    from clouddiskexplorer_mcp import timeconv
    assert timeconv.convert(timeconv.parse(value, "number"), "unix")["utc"] == utc


def test_a_json_list_of_one_long_item_stays_json():
    import json
    rows, _cut = srv._cut_cells([{"entries_json": json.dumps(["x" * 300])}], 50, [], None, [])
    assert json.loads(rows[0]["entries_json"]) == ["x" * 300]



def test_triage_shrinks_the_recycle_bins_samples_with_the_rest(monkeypatch):
    monkeypatch.setattr(srv, "PAGE_BUDGET", 10)  # nothing fits: every sample list is cut to none
    result = {"deleted": {"paths": ["/d"] * 9}, "recycle_bin": {"index_files": 9, "paths": ["/r"] * 9},
              "anomalies": {"x": {"paths": ["/a"] * 9}}}
    srv._shrink_samples(result, [result["anomalies"]["x"], result["deleted"]])
    assert result["recycle_bin"]["paths"] == [] and result["deleted"]["paths"] == []
    assert result["recycle_bin"]["index_files"] == 9  # the count stays
