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
