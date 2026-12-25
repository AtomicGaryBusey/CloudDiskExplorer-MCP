"""Patterns for cdexp's jobs, where nothing stops a match under way: repeats in a row that take the same characters are refused
(security review of 2026-12-25, acf_62c2a8d7 and acf_b0588a82)."""

from __future__ import annotations

import re
import time

import pytest

import clouddiskexplorer_mcp.server as srv

SLOW = ["a*a*b", "a*a*a*a*a*b", r"\w+\s*\w+!", "a*aa*b", r"\d*\d*x", "(a*)(a*)b", "(?:x|a*)a*b", "a*(?:x|a*)b", "a*?a*?b", "a*b?a*c", "(?:a*b?){2}c",
        "[a-f]*[^x-z]*!", r"\S*[^,]*!", "a*(?i:A*)b", "ä*Ä*x", "a{0,900}a{0,900}b", "a{2,}a{2,}b", "x(?=a*a*b)", "x(?!a*a*b)", ".*a.*b.*c.*d", "a?" * 25 + "a" * 25,
        "(?>a*)a*b", "a*^a*b", r"a*\ba*b", r"\W*[ -]*x", "(?:ab*){2}b*c", "a*[ab]a*c", "ab{0}a*a*c", "(?:a*b*){9}c",
        "(?:a*a*b)?", r".*\w.*x", "(?:xa|yb)?" * 5, "(?:(a))*a*b", "(?:(?>a))*a*b", "(?:a{3})*a*b"]
FINE = [r"\S+@\S+\.\S+", ".*foo.*bar", ".*=.*x", r"(\d{1,3}\.){3}\d{1,3}", r"\s*,\s*", "[^,]*,[^,]*,[^,]*,[^,]*,", r"https?://[^/\s]+/\S*",
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,6}\b", "error .*denied", "(?:x+y){4}", r"\d+-\d+-\d+", r"\s+\w+\s+\w+", r"user=(\S+)\s+pw=(\S+)",
        "(a*)(?=a*b)", "a*", "", "a?a?a?a?b", "a*|a*", "(?:a|b)c", "a*ba*c", r"\d{4}-\d\d-\d\d \d\d", "a{0}a*b", "x*[^x]x*y", r"\d*\D*x", r"(?:\ba)*x*y"]


@pytest.mark.parametrize("pattern", SLOW)
def test_repeats_that_feed_on_one_run_are_refused(pattern):
    assert srv._regex_slow(pattern, True) in ("open ones", "many short ones")


@pytest.mark.parametrize("pattern", FINE)
def test_ordinary_patterns_pass_and_are_quick_on_a_run_of_one_character(pattern):
    assert not srv._regex_risky(pattern) and srv._regex_slow(pattern, True) == ""
    compiled = re.compile(pattern, re.IGNORECASE)
    for c in "a x,=@1.":
        began = time.process_time()
        compiled.search(c * 300)
        assert time.process_time() - began < 1, (pattern, c)


@pytest.mark.parametrize("pattern, exact, folded", [("[a-z]*[A-Z]*b", "", "open ones"), ("X*[^x]X*b", "open ones", ""),
                                                    ("[a-z]*[^a-z]*b", "", ""), ("(?i:a*A*)b", "open ones", "open ones")])
def test_the_case_counts_as_the_job_matches_it(pattern, exact, folded):
    assert (srv._regex_slow(pattern, False), srv._regex_slow(pattern, True)) == (exact, folded)
    for fold, said in ((False, exact), (True, folded)):
        if said:
            with pytest.raises(srv.ToolError, match="join them into one"):
                srv._check_grep_patterns({"regex": [pattern], "ignore_case": fold})
        else:
            srv._check_grep_patterns({"regex": [pattern], "ignore_case": fold})


def test_what_cannot_be_read_or_followed_is_refused(monkeypatch):
    assert srv._regex_slow("(", True) == "not read"
    assert srv._regex_slow("".join(f"(?:{c}*|{c}?)" for c in "abcdefghijklmnopqrstuvwxyz"), True) == ""
    monkeypatch.setattr(srv, "REGEX_PATHS_MAX", 3)
    assert srv._regex_slow("a*b*c*d*", True) == "too many to follow"
    monkeypatch.setattr(srv.re._parser, "parse", lambda *_a, **_k: [("SUBPATTERN", 7)])
    assert srv._regex_slow("abc", True) == "not read"


def test_it_is_quick_itself():
    began = time.process_time()
    for pattern in (r"\w" * 2000, "(?:" * 60 + "a" + ")" * 60, "|".join("a*b" for _ in range(1000)), "[^a]?" * 4 + "é" * 3000):
        srv._regex_slow(pattern, True)
    assert time.process_time() - began < 10


@pytest.mark.parametrize("kind, options", [("grep", {"regex": ["ok", "a*a*b"]}), ("unified-log", {"grep": "a*a*b"}), ("systemd-journal", {"grep": "a*a*b"}),
                                           ("text-logs", {"grep": "a*a*b"}), ("search-index", {"grep": "a*a*b"})])
def test_each_job_with_a_pattern_refuses_it_and_says_what_to_write(kind, options):
    with pytest.raises(srv.ToolError) as said:
        srv._check_options(kind, dict(options), set())
    assert "join them into one" in str(said.value) and "a*a*b" not in str(said.value) and str(said.value).startswith(f"{kind} ")


@pytest.mark.parametrize("kind", ["unified-log", "systemd-journal", "text-logs", "search-index"])
@pytest.mark.parametrize("pattern, words", [("(a+)+$", "nested repetition"), ("(a)\\1", "back-reference"), ("(", "not a regular expression"), ("ssh.*accepted", "")])
def test_every_job_with_one_pattern_is_checked_alike(kind, pattern, words):
    if not words:
        return srv._check_options(kind, {"grep": pattern}, set())
    with pytest.raises(srv.ToolError, match=words):
        srv._check_options(kind, {"grep": pattern}, set())


def test_a_where_runs_in_a_child_with_a_deadline_and_takes_it():
    srv._where_tests({"line": {"regex": "a*a*b"}})
