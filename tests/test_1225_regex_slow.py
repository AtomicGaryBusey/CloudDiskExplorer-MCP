"""Patterns for cdexp's jobs, where nothing stops a match under way: repeats in a row that take the same characters are refused
(security review of 2026-12-25, acf_62c2a8d7 and acf_b0588a82)."""

from __future__ import annotations

import random
import re
import time

import pytest

from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv

SLOW = ["a*a*b", "a*a*a*a*a*b", r"\w+\s*\w+!", "a*aa*b", r"\d*\d*x", "(a*)(a*)b", "(?:x|a*)a*b", "a*(?:x|a*)b", "a*?a*?b", "a*b?a*c", "(?:a*b?){2}c",
        "[a-f]*[^x-z]*!", r"\S*[^,]*!", "a*(?i:A*)b", "ä*Ä*x", "a{0,900}a{0,900}b", "a{2,}a{2,}b", "x(?=a*a*b)", "x(?!a*a*b)", ".*a.*b.*c.*d", "a?" * 25 + "a" * 25,
        "(?>a*)a*b", "a*^a*b", r"a*\ba*b", r"\W*[ -]*x", "(?:ab*){2}b*c", "a*[ab]a*c", "ab{0}a*a*c", "(?:a*b*){9}c",
        "(?:a*a*b)?", r".*\w.*x", "(?:xa|yb)?" * 5, "(?:(a))*a*b", "(?:(?>a))*a*b", "(?:a{3})*a*b", "(a*)(?=a*b)", "(?:x*)?(?:x*)?(?:x*)?y",
        "(?:x*y?){0,4}z", "x*(?=x*(?=x*y))", "x*(?!x*y)", "(?:a|aa)" * 30 + "z", "(?:ab|[ab]b)" * 30 + "z", "(?:(?:a|aa){1,4}){4}z", "a*(?:a|aa)a*b",
        # found by random patterns run on the engine, each of which did not end in 2 s:
        "(?:a|(?:ba|b)){0,4}" * 5 + "z", "(?:(?:b?ab){0,4}){0,4}" * 5 + "z", "(?:aa|(?:ba){2}|(?:ab|ab|ab){0,4}){0,4}z", "[ab]{0,4}ab" * 12 + "z",
        "[ab]*a{1,3}ba" * 12 + "z", "(?:ba(?:a{0,4}){1,3}){0,4}" * 5 + "z", "(?:ab|ab)" * 30 + "z", "a*(?:bc?){0,2}a*b",
        # past the first form of the check, found by cdexp's session:
        r"(?:((((\b){99}){99}){99}){99})?x", r"(?:a((((\b){99}){99}){99}){99})*x", r"(?:\b)?" * 30 + "x", "(?=a)?" * 30 + "x", r"(?:\b){1,2}" * 30 + "x",
        r"\u4e00*[\u4e00-\u4e05]*z", r"\U0001f600*[\U0001f5ff-\U0001f601]*z", r"[^\u4e00]*\u4e01*z", r"(?:\u4e00*|x)(?=\u4e00*y)\u4e00*", r"(?>\u4e00*)[\u4e00]*z",
        r"(?i)\u0416*\u0436*z", r"[\u2010-\u9fff]*\w*z", r"[\u4e00-\ua48d]*\W*z", r"[\u2010-\u2fff]*\s*z", r"(?i)k*[\u2100-\u214f]*z",
        r"(?i)[\u0400-\u0450]*[\u0a7c-\u1e04]*z", r"(?i)[\u18b2-\u2112]*[\u075a-\u1503]*z",
        r"(?:a((((\b){99}){99}){99}){99})?x", r"[\u4e00-\ua4d5]*\W*z", r"[\u2010-\u2030]*[^\w\s]*z", r"[^\W\d]*[\u0660-\u0680]*z",
        r"(?:\u4e00*|b)(?:\u4e00*|c)z", r"(?>\u4e00*)(?>\u4e00*)z", r"[\u4e00-\u4e05]*[^\u4e00\u4e05]*z"]
FINE = [r"\S+@\S+\.\S+", ".*foo.*bar", ".*=.*x", r"(\d{1,3}\.){3}\d{1,3}", r"\s*,\s*", "[^,]*,[^,]*,[^,]*,[^,]*,", r"https?://[^/\s]+/\S*",
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,6}\b", "error .*denied", "(?:x+y){4}", r"\d+-\d+-\d+", r"\s+\w+\s+\w+", r"user=(\S+)\s+pw=(\S+)",
        "a*", "", "a?a?a?a?b", "a*|a*", "(?:a|b)c", "a*ba*c", r"\d{4}-\d\d-\d\d \d\d", "a{0}a*b", "x*[^x]x*y", r"\d*\D*x", r"(?:\ba)*x*y", r"https?://[^\s]+", "password|passwd", "(?:GET|POST|PUT) /(?:api|app)/",
        "a?b?c?d?e?f?", "(?:ab?){1,3}c", r"foo(?=\s*bar)", "(?i)^(.*(server|email|user|name|from|reply|organ|signature).*)$",
        r"^(gui\.)[^#]*(file|filter|capture)[^\r\n]*",
        r"(\d{1,3}\.){3}\d{1,3}\s+->\s+(\d{1,3}\.){3}\d{1,3}", r"\d{1,2}/\d{1,2}/\d{2,4} \d{1,2}:\d{1,2}:\d{1,2}", r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}",
        r"(?:[^,]*,){4}[^,]*", "(?:a?){1,2}b", "[ab]{0,2}ab" * 7 + "z", "(?:ax|bx)" * 9 + "z", "5?(?:ab|abc|x)5?(?:de|def|y)5?(?:gh|ghi|z)5?(?:jk|jkl|w)5?(?:mn|mno|v)!", r"[^#]*(?:log|logs|x)[^\r\n]*", r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", r"^(\S+) (\S+) (\S+) \[([^\]]+)\] \"([^\"]*)\" (\d+) (\d+)"]


@pytest.mark.parametrize("pattern", SLOW)
def test_repeats_that_feed_on_one_run_are_refused(pattern):
    assert srv._regex_slow(pattern, True) in (
        "open ones", "many short ones", "turns that can take nothing", "many turns that can vary", "two alternatives that are the same")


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


def test_the_classes_and_the_cases_are_the_engines():
    """(The cases of cdexp's own test of the same rule, from its session's review.)"""
    slow = srv._regex_slow
    assert slow(r"\S*\x1c*z", False, True) and not slow(r"\S*\x1c*z", False)  # white space in text only
    assert slow(r"[^\xe0]*\xc0*z", True, True) and not slow(r"[^\xe0]*\xc0*z", True)  # bytes past ASCII have no case
    assert not slow("[^a]*A*z", True) and slow("\u0130*i*z", True) and slow("(?a)\u00c9*[^\u00e9]*z", True)
    assert slow("(?i:b)[^a]*A*z", False) and slow("(?-i:[^a]*)A*z", True) and slow("(?-i:[^a-f]*)A*z", True) and slow("(?-i:[^ab]*)A*z", True) and slow(r"(?a)\W*\u00e9*z", False)
    with pytest.raises(srv.ToolError, match="join them into one"):
        srv._check_grep_patterns({"regex": [r"\S*\x1c*z"]})  # grep's are over bytes
    srv._check_options("text-logs", {"grep": r"\S*\x1c*z"}, set())


def test_the_check_has_every_case_that_the_engine_has():
    """(cdexp's own test of the same rule.) Of all of Unicode, by the engine's tables: lower() and upper() miss twelve letters."""
    import _sre
    from re._casefix import _EXTRA_CASES

    by_lower: dict = {}
    for n in range(0x110000):
        by_lower.setdefault(_sre.unicode_tolower(n), set()).add(n)
    cases, compared = srv._cases(), 0
    for lower, group in by_lower.items():
        group = group.union({lower}, *(by_lower.get(other, {other}) for other in _EXTRA_CASES.get(lower, ())))
        if len(group) > 1:
            compared += 1
            assert all(set(map(chr, group)) <= cases.get(chr(n), set()) for n in group), group
    assert compared > 1000


def test_each_letter_is_compared_in_every_case():
    text = "".join(map(chr, range(0x2200)))
    for c in [*map(chr, range(0xaa, 0x100)), *"aikms", "\u0130", "\u0131", "\u017f", "\u212a", "\u0390"]:
        for other in (f"(?-i:[^{c}])", f"[^{c}]"):
            both = set(re.findall(c, text, re.I)) & set(re.findall(other, text, re.I))
            assert bool(both) == bool(srv._regex_slow(f"{c}*{other[:-1] + '*)' if other[0] == '(' else other + '*'}z", True)), (c, other)
    assert srv._regex_slow("\u1fb3*[^\u03b1]*z", True)  # alpha with an iota is no alpha to the engine
    assert srv._regex_slow("(?a)[^\u212a]*k*z", True)
    assert srv._regex_slow("(?a)k*[^k]*z", True)  # Kelvin: no k where only ASCII's cases count


def test_a_range_is_compared_by_all_that_it_holds():
    """(cdexp's own.) Ranges that begin or end at, or beside, the end of a run of a kind, with each class."""
    ends = [n for edges in srv._kind_edges() for n in edges if 0x100 < n < 0xd000]
    some, held, text = random.Random(1225), 0, "".join(map(chr, range(0xd100)))
    for _ in range(300):
        first = some.choice(ends) + some.choice((-1, 0, 1))
        one = f"[\\u{first:04x}-\\u{min(0xd0ff, some.choice([first + 3, first + 90, max(first, some.choice(ends))])):04x}]"
        other = some.choice([r"\w", r"\W", r"\s", r"\d", r"[^\w\s]", r"[^\W\d]"])
        shared = bool(set(re.findall(one, text)) & set(re.findall(other, text)))
        held += shared
        assert bool(srv._regex_slow(f"{one}*{other}*z", False)) is shared, (one, other)
    assert 50 < held < 300


def test_no_range_and_class_that_share_a_character_pass():
    pick = random.Random(1)
    every = "".join(map(chr, range(0x3000)))
    missed = []
    for _ in range(600):
        ends = sorted(pick.sample(range(0x100, 0x3000), 2)), sorted(pick.sample(range(0x100, 0x3000), 2))
        x, y = (f"[\\u{a:04x}-\\u{b:04x}]" for a, b in ends)
        y, fold = pick.choice([y, r"\w", r"\W", r"\s", r"\S", r"\d", r"\D"]), pick.random() < 0.5
        sets = [set(re.findall(one, every, re.IGNORECASE if fold else 0)) for one in (x, y)]
        if sets[0] & sets[1] and not srv._regex_slow(f"{x}*{y}*z", fold):
            missed.append((x, y, fold))
    assert not missed


@pytest.mark.parametrize("as_bytes", [False, True])
def test_no_two_repeats_that_the_engine_lets_share_a_character_pass(as_bytes):
    """X*Y*\\Z of random sets: refused wherever the engine's own matches of X and of Y share a character."""
    pick = random.Random(20261225)
    parts = ["a", "A", "k", "\u212a", "\u0130", "\u0131", "i", "s", "\u017f", r"\w", r"\W", r"\s", r"\S", r"\d", r"\D", "a-f", "X-c", "_", r"\x1c", "0-5"]
    every = [bytes([n]) for n in range(256)] if as_bytes else [chr(n) for n in (*range(0x180), 0x212A, 0x660)]
    missed = []
    for _ in range(1500):
        x, y = (f"[{'^' * pick.randint(0, 1)}{''.join(pick.sample(parts, pick.randint(1, 3)))}]" for _ in "xy")
        fold = pick.random() < 0.5
        sets = [{c for c in every if one.fullmatch(c)} for one in (
            re.compile(p.encode() if as_bytes else p, re.IGNORECASE if fold else 0) for p in (x, y))]
        if sets[0] & sets[1] and not srv._regex_slow(f"{x}*{y}*\\Z", fold, as_bytes):
            missed.append((x, y, fold))
    assert not missed


def test_what_cannot_be_read_or_followed_is_refused(monkeypatch):
    assert srv._regex_slow("(", True) == "not read"
    assert srv._regex_slow("".join(f"(?:{c}*|{c}?)" for c in "abcdefghijklmnopqrstuvwxyz"), True) == ""
    monkeypatch.setattr(srv, "REGEX_PATHS_MAX", 3)
    assert srv._regex_slow("a*b*c*d*", True) == "too many to follow"
    monkeypatch.setattr(srv.re._parser, "parse", lambda *_a, **_k: [("SUBPATTERN", 7)])
    assert srv._regex_slow("abc", True) == srv._regex_slow("abc", True, True) == "not read"


NESTED = {"exact": "(" * 40 + "a" + "{5})" * 40, "ranges": "[" + "".join(f"{chr(300 + 3 * i)}-{chr(302 + 3 * i)}" for i in range(1300)) + "]*x",
          "groups": "(?:" * 300 + "a" + ")?" * 300}


@pytest.mark.parametrize("name, said", [("exact", "too many to follow"), ("ranges", ""), ("groups", "")])
def test_a_pattern_cannot_hold_the_check_itself(name, said):
    began = time.process_time()
    assert srv._regex_slow(NESTED[name], True) == said
    assert time.process_time() - began < 3


@pytest.mark.parametrize("pattern", ["((a?){5}){5}x", r"(\b){9}", "(a?){2,}b", "(a?){2}b"])
def test_a_repeat_whose_turns_can_take_nothing_is_refused(pattern):
    assert srv._regex_slow(pattern, True) in ("turns that can take nothing", "many turns that can vary")
    with pytest.raises(srv.ToolError):
        srv._check_options("text-logs", {"grep": pattern}, set())


@pytest.mark.parametrize("pattern", ["(" * 2000 + "a" + ")" * 2000, "a{99999999999999999999}"])
def test_what_the_parser_itself_cannot_read_is_a_refusal(pattern):
    assert srv._regex_risky(pattern) is True and srv._regex_slow(pattern, True) == "not read"
    for kind in ("text-logs", "grep") if len(pattern) < 500 else ("grep",):
        with pytest.raises(srv.ToolError, match="not a regular expression"):
            srv._check_options(kind, {"grep": pattern} if kind == "text-logs" else {"regex": [pattern]}, set())
    with pytest.raises(srv.ToolError):
        srv._where_tests({"line": {"regex": pattern}})
    with pytest.raises(srv.re.error):
        srv._where_regex(pattern, True)


@pytest.mark.parametrize("pattern", ["(" * 900 + "a" + ")" * 900, "a{99999999999999999999}"])
async def test_a_search_of_files_refuses_it_too(call, indexed_ntfs, pattern):
    with pytest.raises(ToolFailed, match="bad pattern"):
        await call("cdexp_search_files", disk="ntfs", volume="0", pattern=pattern, regex=True)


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


@pytest.mark.parametrize("kind", ["unified-log", "systemd-journal", "text-logs", "search-index", "linuxaudit"])
@pytest.mark.parametrize("pattern, words", [("(a+)+$", "nested repetition"), ("(a)\\1", "back-reference"), ("(", "not a regular expression"), ("ssh.*accepted", "")])
def test_every_job_with_one_pattern_is_checked_alike(kind, pattern, words):
    if not words:
        return srv._check_options(kind, {"grep": pattern}, set())
    with pytest.raises(srv.ToolError, match=words):
        srv._check_options(kind, {"grep": pattern}, set())


def test_a_where_runs_in_a_child_with_a_deadline_and_takes_it():
    srv._where_tests({"line": {"regex": "a*a*b"}})
