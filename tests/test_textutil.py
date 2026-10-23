from __future__ import annotations

import base64

import pytest

from clouddiskexplorer_mcp.textutil import (GROUPS_BUDGET, GROUPS_MAX, MATCH_PREVIEW, Searcher, decode, needles,
                                            preview, strings)


@pytest.mark.parametrize("data, encoding, text", [
    ("plain ascii".encode(), "utf-8", "plain ascii"),
    ("Grüße".encode()[:-1], "utf-8", "Grüß"),                        # a character cut by max_bytes
    (b"\xef\xbb\xbfwith bom", "utf-8", "with bom"),
    (b"\xff\xfe" + "UTF-16 log".encode("utf-16-le"), "utf-16le", "UTF-16 log"),
    ("no BOM, Windows strings".encode("utf-16-le"), "utf-16le", "no BOM, Windows strings"),
    ("Copyright \u00a9 2004 Look@LAN".encode("cp1252"), "cp1252", "Copyright \u00a9 2004 Look@LAN"),
])
def test_auto_decodes_what_evidence_holds(data, encoding, text):
    out = decode(data)
    assert (out["encoding"], out["data"]) == (encoding, text)


def test_small_integers_are_not_mistaken_for_utf16():
    data = b"".join(i.to_bytes(2, "little") for i in range(1, 30)) * 4
    assert decode(data)["encoding"] == "base64"


def test_binary_stays_base64():
    data = bytes(range(256))
    out = decode(data)
    assert out["encoding"] == "base64" and base64.b64decode(out["data"]) == data


def test_strings_finds_ascii_and_utf16_with_offsets():
    data = b"\x00\x01MZ\x90" + b"hello world" + b"\x00\xff" + "wide text".encode("utf-16-le") + b"\x00\x00"
    found = {(s["encoding"], s["text"]): s["offset"] for s in strings(data)}
    assert found[("ascii", "hello world")] == 5
    assert found[("utf-16le", "wide text")] == 18
    out = decode(data, "strings", base_offset=1000)
    assert {s["offset"] for s in out["strings"]} >= {1005, 1018}


def test_search_finds_matches_across_chunk_boundaries_in_both_forms():
    body = b"x" * 9000 + b"MrEvilRulez" + b"y" * 5000 + "mrevilrulez".encode("utf-16-le") + b"z" * 100
    searcher = Searcher(needles("mrevilrulez", ["utf-8", "utf-16le"], False, False), 8, 10)
    for i in range(0, len(body), 4093):  # chunks that split both matches
        searcher.feed(body[i:i + 4093])
    searcher.feed(b"", final=True)
    assert [(m["offset"], m["encoding"], m["match"]) for m in searcher.matches] == [
        (9000, "utf-8", "MrEvilRulez"), (14011, "utf-16le", "mrevilrulez")]
    assert searcher.matches[0]["before"] == "xxxxxxxx"


def test_search_stops_at_max_matches_and_respects_case():
    searcher = Searcher(needles("ab", ["utf-8"], True, False), 0, 3)
    searcher.feed(b"ab AB ab ab ab", final=True)
    assert [m["offset"] for m in searcher.matches] == [0, 6, 9] and searcher.full


def test_regex_only_over_utf8():
    assert needles(r"\d{3}\.\d+", ["utf-8"], False, True)
    with pytest.raises(ValueError):
        needles("x", ["utf-16le"], False, True)


# -- from the review of 3f40f72 -------------------------------------------------------------------

def _search_all(body: bytes, chunk: int, pattern: str, regex: bool = False, encodings=("utf-8",), context=8,
                max_matches=10_000):
    searcher = Searcher(needles(pattern, list(encodings), True, regex), context, max_matches)
    for i in range(0, len(body), chunk):
        searcher.feed(body[i:i + chunk])
    searcher.feed(b"", final=True)
    return searcher.matches


@pytest.mark.parametrize("chunk", [1, 2, 3, 7, 100, 905, 4093, 4096, 5000, 9000, 70000])
@pytest.mark.parametrize("pattern, regex, body", [
    ("aa", False, b"x" + b"a" * 10000),                                       # overlapping candidates
    ("Z" * 5000, False, b"y" * 3000 + b"Z" * 5000 + b"y" * 3000),             # longer than any overlap
    ("A[^\\n]*", True, b"\n".join([b"A" + b"b" * 3000] * 3)),                 # regex matches across chunks
    ("evil", False, b"".join(b"%06d evil " % i for i in range(2000))),
])
def test_searcher_matches_finditer_over_the_whole_stream(chunk, pattern, regex, body):
    import re as _re
    expected = [m.start() for m in _re.finditer(pattern.encode() if regex else _re.escape(pattern.encode()), body)]
    found = _search_all(body, chunk, pattern, regex)
    assert [m["offset"] for m in found] == expected
    if not regex:
        assert all(m["before"] == "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in
                                          body[max(0, m["offset"] - 8):m["offset"]]) for m in found)


def test_max_matches_keeps_the_first_by_offset_across_encodings():
    body = b"x" * 10 + "evil".encode("utf-16-le") + b"y" * 100 + b"evil" + b"z" * 100
    found = _search_all(body, 1000, "evil", encodings=("utf-8", "utf-16le"), max_matches=1)
    assert [(m["offset"], m["encoding"]) for m in found] == [(10, "utf-16le")]


def test_utf16_context_stays_aligned_at_odd_offsets_and_odd_context():
    body = b"x" + "abc evil def".encode("utf-16-le")
    found = _search_all(body, 3, "evil", encodings=("utf-16le",), context=5)
    assert found[0]["offset"] == 9 and found[0]["before"] == "c " and found[0]["after"] == " d"


@pytest.mark.parametrize("data", [b"\xff", b"hello\xff", b"hello world\xc3\x28", b"text \xed\xa0\x80"])
def test_bad_utf8_bytes_are_never_dropped(data):
    out = decode(data)
    assert out["encoding"] != "utf-8"
    if out["encoding"] == "base64":
        assert base64.b64decode(out["data"]) == data


@pytest.mark.parametrize("text", ["中文的文件名和内容。这是一个测试",
                                  "Русский текст в журнале"])
def test_utf16le_outside_latin_script(text):
    out = decode(text.encode("utf-16-le"))
    assert (out["encoding"], out["data"]) == ("utf-16le", text)


def test_utf16be_without_a_bom():
    out = decode("Big endian text here".encode("utf-16-be"))
    assert (out["encoding"], out["data"]) == ("utf-16be", "Big endian text here")


def test_text_with_nbsp_and_ansi_colour_stays_utf8():
    for text in ["price   100 EUR  each", "\x1b[31mERROR\x1b[0m disk \x1b[1mfull\x1b[0m"]:
        assert decode(text.encode())["encoding"] == "utf-8"


def test_zero_fill_after_text_is_set_aside():
    out = decode(b"log line one\nlog line two\n" + b"\x00" * 400)
    assert out["encoding"] == "utf-8" and out["data"].endswith("two\n") and out["trailing_zero_bytes"] == 400
    wide = decode("wide log".encode("utf-16-le") + b"\x00" * 64)
    assert wide["encoding"] == "utf-16le" and wide["data"] == "wide log"


# -- from the review of a005ffd and 16e5419 --------------------------------------------------------

import random
import re as _re
import threading


def _within(seconds: float, work):
    """Run work in a thread; a hang fails the test instead of hanging it."""
    out: list = []
    thread = threading.Thread(target=lambda: out.append(work()), daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), "the search did not finish (an endless loop?)"
    return out[0]


@pytest.mark.parametrize("pattern", [r"^\s*$", r".*", r"$", r"a*", r"x?", r"error.*|", r"\b", r"^", r"(?<=x)a",
                                     r"(?<=xx b)a", r"\Ba"])
@pytest.mark.parametrize("chunk", [1, 3, 64, 4096, 10**6])
def test_regex_matches_finditer_even_when_it_can_match_empty(pattern, chunk):
    rng = random.Random(f"{pattern}{chunk}")
    body = bytes(rng.choice(b"ab xe\nr") for _ in range(3000))
    flags = _re.MULTILINE
    expected = [m.start() for m in _re.finditer(pattern.encode(), body, flags)]

    def run():
        searcher = Searcher(needles(pattern, ["utf-8"], True, True, multiline=True), 2, 100_000)
        for i in range(0, len(body), chunk):
            searcher.feed(body[i:i + chunk])
        searcher.feed(b"", final=True)
        return [m["offset"] for m in searcher.matches]

    assert _within(20, run) == expected


def test_overflow_says_whether_matches_were_left_out():
    exact = Searcher(needles("ab", ["utf-8"], True, False), 0, 2)
    exact.feed(b"ab ab", final=True)
    assert exact.full and not exact.overflow
    more = Searcher(needles("ab", ["utf-8"], True, False), 0, 2)
    more.feed(b"ab ab ab", final=True)
    assert more.full and more.overflow


def test_a_huge_match_is_cut_in_the_preview_with_its_length():
    searcher = Searcher(needles("a+", ["utf-8"], True, True), 0, 10)
    searcher.feed(b"b" + b"a" * 5000 + b"b", final=True)
    match = searcher.matches[0]
    assert match["length"] == 5000 and match["match_cut"] and len(match["match"]) == 1024


def test_an_odd_byte_after_utf16_text_is_reported_not_dropped():
    out = decode("C:\\Users\\bob".encode("utf-16-le") + b"X")
    assert out["encoding"] == "utf-16le" and out["data"] == "C:\\Users\\bob" and out["trailing_byte"] == "58"


def test_random_binary_is_almost_never_utf16_text():
    rng = random.Random(7)
    misread = sum(decode(bytes(rng.randrange(256) for _ in range(64)))["encoding"].startswith("utf-16")
                  for _ in range(2000))
    assert misread <= 4  # at most 0.2%


def test_a_bom_followed_by_binary_is_not_text():
    assert decode(b"\xff\xfe" + bytes(range(1, 200)))["encoding"] == "base64"


def test_cp1252_never_replaces_undefined_bytes():
    out = decode(b"plain words with one undefined byte \x81 in them, which cp1252 has no character for")
    assert out["encoding"] != "cp1252"


def test_previews_escape_controls_so_a_cr_is_not_a_dot():
    searcher = Searcher(needles("nick=", ["utf-8", "utf-16le"], True, False), 6, 10)
    searcher.feed(b"[mirc]\r\nnick=Mr\r\nalt=x\\y\x00" + "nick=Mr\r".encode("utf-16-le"), final=True)
    ascii_match, wide_match = searcher.matches
    assert ascii_match["after"] == "Mr\\r\\nal" and ascii_match["before"] == "irc]\\r\\n"
    assert wide_match["after"] == "Mr\\r"
    assert preview(b"a\\b\x01.", "utf-8") == "a\\\\b\\x01."


# -- from the review of 239c697 --------------------------------------------------------------------

EMPTY_MATCHING = [r"|b", r"b??", r"(?=b)|b", r"b*", r"a|", r"(?<=a)|b", r"\b|a", r"$|a+", r"x?", r"^|b"]


def _feed_all(searcher, body: bytes, chunk: int, at: int = 0):
    for i in range(at, len(body), chunk):
        searcher.feed(body[i:i + chunk])
    searcher.feed(b"", final=True)
    return [(m["offset"], m["length"]) for m in searcher.matches]


@pytest.mark.parametrize("pattern", EMPTY_MATCHING)
def test_after_an_empty_match_a_non_empty_one_at_the_same_byte_is_found(pattern):
    """re.finditer allows a non-empty match where an empty one just ended: `|b` over `xbbx` finds `b` at 1 and 2."""
    rng = random.Random(pattern)
    for case in range(60):
        body = b"xbbx" if case == 0 else bytes(rng.choice(b"abx\n") for _ in range(rng.randint(0, 40)))
        expected = [(m.start(), m.end() - m.start()) for m in _re.finditer(pattern.encode(), body, _re.MULTILINE)]
        for chunk in (1, 2, 5, 64):
            searcher = Searcher(needles(pattern, ["utf-8"], True, True, multiline=True), rng.choice([0, 2]), 10_000)
            assert _within(10, lambda: _feed_all(searcher, body, chunk)) == expected, (body, chunk)


@pytest.mark.parametrize("seed", range(4))
def test_origin_search_from_and_resume_give_finditer_exactly(seed):
    """A stream that starts at origin, matches only from search_from on, and a search resumed from another's state
    (each at any split point and chunk size): the same matches as re.finditer over the whole, from that point."""
    rng = random.Random(seed)
    for _ in range(150):
        body = bytes(rng.choice(b"aAb\x00\n ") for _ in range(rng.randint(0, 60)))
        if rng.random() < 0.5:
            pattern, regex, encodings = rng.choice(EMPTY_MATCHING + [r"a+", r"\ba", r"(?<=b)a", r"a$"]), True, ["utf-8"]
        else:
            pattern, regex = "".join(rng.choice("ab") for _ in range(rng.randint(1, 3))), False
            encodings = rng.choice([["utf-8"], ["utf-16le"], ["utf-8", "utf-16le"], ["latin-1"],
                                    ["utf-16le", "latin-1"]])
        found = needles(pattern, encodings, True, regex, multiline=True)
        origin, chunk = rng.randint(0, 20), rng.randint(1, 9)
        search_from = rng.randint(0, len(body))  # (re clamps a pos past the end; cdexp refuses such a start)
        expected = sorted((m.start(), n.encoding, m.end() - m.start()) for n in found
                          for m in n.pattern.finditer(body, search_from))
        # origin: the stream holds body from origin on, so a regex can look back only that far; give it all.
        stream = Searcher(found, rng.choice([0, 3]), 10_000, origin=0, search_from=search_from)
        first = rng.randint(0, len(body))
        for i in range(0, first, chunk):
            stream.feed(body[i:min(i + chunk, first)])
        states = {n.encoding: stream.state(n.encoding) for n in found}
        kept = list(stream.matches)
        # Resume in a new searcher whose stream starts at `origin` bytes before the earliest state.
        lowest = min(pos for pos, _ in states.values())
        start = max(0, lowest - origin) if not regex else 0
        resumed = Searcher(found, rng.choice([0, 3]), 10_000, origin=start, resume=states)
        _feed_all(resumed, body, chunk, start)
        got = sorted((m["offset"], m["encoding"], m["length"]) for m in kept + resumed.matches)
        assert got == expected, (body, pattern, encodings, search_from, first, start, chunk)


@pytest.mark.parametrize("pattern", EMPTY_MATCHING)
def test_a_resumed_state_goes_on_as_finditer_does_after_each_match(pattern):
    """resume at the state after re.finditer's k-th match (its end; an empty match barred there if it was empty)
    finds exactly the matches after it: `|b` resumed after the empty match at 1 of `xbbx` finds `b` at 1 next."""
    rng = random.Random(pattern)
    found = needles(pattern, ["utf-8"], True, True, multiline=True)
    for case in range(25):
        body = b"xbbx" if case == 0 else bytes(rng.choice(b"abx\n") for _ in range(rng.randint(0, 30)))
        spans = [m.span() for m in found[0].pattern.finditer(body)]
        for k, (s, e) in enumerate(spans):
            searcher = Searcher(found, 0, 10_000, resume={"utf-8": (e, e == s)})
            got = _feed_all(searcher, body, rng.randint(1, 7))
            assert got == [(a, b - a) for a, b in spans[k + 1:]], (body, k)
        # And each match's own state (`states`, what cdexp_search_bytes resumes from for a match it leaves out)
        # finds that match first, then the rest.
        whole = Searcher(found, 0, 10_000)
        _feed_all(whole, body, rng.randint(1, 7))
        for k, state in enumerate(whole.states):
            again = Searcher(found, 0, 10_000, resume={"utf-8": state})
            assert _feed_all(again, body, rng.randint(1, 7)) == [(a, b - a) for a, b in spans[k:]], (body, k)


@pytest.mark.parametrize("pattern", EMPTY_MATCHING)
def test_empty_matches_across_feeds_and_resumes_longer_than_the_hold(pattern):
    """Bodies longer than REGEX_SPAN, so that matches are decided feed by feed and a state (an empty match just
    accepted, barring another there) carries from one feed, or one searcher, to the next."""
    rng = random.Random(pattern)
    body = bytes(rng.choice(b"abx\n") for _ in range(9000))
    found = needles(pattern, ["utf-8"], True, True, multiline=True)
    expected = [(m.start(), m.end() - m.start()) for m in found[0].pattern.finditer(body, 0)]
    for chunk in (3, 977, 4096):
        assert _within(20, lambda: _feed_all(Searcher(found, 2, 100_000), body, chunk)) == expected, chunk
        first = Searcher(found, 2, 100_000)
        cut = rng.randint(4200, 8000)
        for i in range(0, cut, chunk):
            first.feed(body[i:min(i + chunk, cut)])
        states = {"utf-8": first.state("utf-8")}
        again = Searcher(found, 2, 100_000, origin=0, resume=states)
        got = [(m["offset"], m["length"]) for m in first.matches] + _feed_all(again, body, chunk)
        assert got == expected, (chunk, cut, states)



def test_an_irc_log_with_colour_codes_is_text():
    line = b"[10:52] <\x02mrevil\x02> \x0304,01hello\x0f there \x1funder\x1f \x16rev\x16\r\n" * 20
    out = decode(line)
    assert out["encoding"] == "utf-8" and "mrevil" in out["data"]
    cp = line.replace(b"hello", b"h\xe9llo")  # a cp1252 byte: still text, not base64
    assert decode(cp)["encoding"] == "cp1252"


# -- several literals at once (real-world eval round 7: WordDocument, Workbook and PowerPoint Document in UTF-16) --

def _alternation(literals: list[str], encoding: str, case_sensitive: bool) -> _re.Pattern:
    """The oracle, built here and not by needles: each literal's bytes escaped, in a group of its own, so that
    lastindex names the literal re's alternation chose."""
    codec = {"utf-16le": "utf-16-le"}.get(encoding, encoding)
    return _re.compile(b"|".join(b"(" + _re.escape(t.encode(codec)) + b")" for t in literals),
                       0 if case_sensitive else _re.IGNORECASE)


def _expected(literals, encodings, case_sensitive, body, search_from=0):
    return sorted((m.start(), e, m.end() - m.start(), m.lastindex - 1) for e in encodings
                  for m in _alternation(literals, e, case_sensitive).finditer(body, search_from))


@pytest.mark.parametrize("seed", range(4))
def test_several_literals_are_finditer_over_their_alternation(seed):
    """Seeded lists of literals (overlapping, prefixes of each other, repeated, of mixed lengths and case), in either
    or both encodings, at any chunk size and split, resumed from a state: exactly re.finditer over the escaped
    alternation, with pattern_index the alternative re chose (at one offset the first in the list, not the
    longest)."""
    rng = random.Random(seed)
    for _ in range(150):
        # Half of the bodies and lists only a and b, so that long literals match often, and across feeds.
        # The others hold \xc3, \xa9 and \xe9 too, and é in the literals: UTF-8's C3 A9 and latin-1's E9 (round 18).
        narrow = rng.random() < 0.5
        body = bytes(rng.choice(b"ab" if narrow else b"aAbB\x00\n \xc3\xa9\xe9") for _ in range(rng.randint(0, 80)))
        literals = ["".join(rng.choice("ab" if narrow else "aAbB \xe9") for _ in range(rng.randint(1, 4)))
                    for _ in range(rng.randint(1, 5))]
        encodings = rng.choice([["utf-8"], ["utf-16le"], ["utf-8", "utf-16le"], ["latin-1"],
                                ["utf-16le", "latin-1"], ["utf-8", "utf-16le", "latin-1"]])
        case_sensitive = rng.random() < 0.5
        found = needles(literals, encodings, case_sensitive, False)
        search_from, chunk, context = rng.randint(0, len(body)), rng.randint(1, 9), rng.choice([0, 3])
        stream = Searcher(found, context, 10_000, search_from=search_from)
        first = rng.randint(0, len(body))
        for i in range(0, first, chunk):
            stream.feed(body[i:min(i + chunk, first)])
        states = {n.encoding: stream.state(n.encoding) for n in found}
        lowest = min(pos for pos, _ in states.values())
        start = max(0, lowest - rng.randint(0, 20))
        resumed = Searcher(found, context, 10_000, origin=start, resume=states)
        _feed_all(resumed, body, chunk, start)
        got = sorted((m["offset"], m["encoding"], m["length"], m["pattern_index"])
                     for m in stream.matches + resumed.matches)
        assert got == _expected(literals, encodings, case_sensitive, body, search_from), \
            (body, literals, encodings, case_sensitive, search_from, first, start, chunk)


def _found_in(literals, body: bytes, chunk: int, encodings=("utf-8", "utf-16le"), case_sensitive=False):
    searcher = Searcher(needles(literals, list(encodings), case_sensitive, False), 0, 100)
    _feed_all(searcher, body, chunk)
    return searcher.matches


def test_the_round_7_case_three_utf16_names_in_one_search():
    body = (b"\x00" * 7 + "WORKBOOK".encode("utf-16-le") + b"junk" + "PowerPoint Document".encode("utf-16-le")
            + b"WordDocument")
    found = _found_in(["WordDocument", "Workbook", "PowerPoint Document"], body, 5)
    assert [(m["offset"], m["encoding"], m["pattern_index"]) for m in found] == [
        (7, "utf-16le", 1), (27, "utf-16le", 2), (65, "utf-8", 0)]
    # A single pattern, as before: no pattern_index.
    one = _found_in("Workbook", body, 5, ["utf-16le"])
    assert [m["offset"] for m in one] == [7] and "pattern_index" not in one[0]


def test_a_short_literal_found_waits_for_a_longer_one_that_can_still_start_before_it():
    # The seeded case that failed: with "bab" at 7 not yet all arrived, "a" at 8 was found and the search went on
    # from 8, so "bab" was never seen, and "a" at 8 (inside it) was reported.
    body = b"bbbb\x00abbaba\x00"
    want = _expected(["A", "bab"], ["utf-8"], False, body)
    assert [(m[0], m[3]) for m in want] == [(5, 0), (7, 1), (10, 0)]
    for chunk in (1, 2, 3, 4):
        found = _found_in(["A", "bab"], body, chunk, ["utf-8"])
        assert [(m["offset"], m["pattern_index"]) for m in found] == [(5, 0), (7, 1), (10, 0)], chunk


def test_the_first_literal_in_the_list_wins_at_one_offset_not_the_longest():
    body = b"xabcd"
    assert [(m["length"], m["pattern_index"]) for m in _found_in(["ab", "abcd"], body, 1, ["utf-8"], True)] \
        == [(2, 0)]
    assert [(m["length"], m["pattern_index"]) for m in _found_in(["abcd", "ab"], body, 1, ["utf-8"], True)] \
        == [(4, 0)]
    # A repeat (or a case variant, case ignored) never matches: the first one does.
    assert [m["pattern_index"] for m in _found_in(["AB", "ab"], body, 2, ["utf-8"])] == [0]


def test_a_list_is_for_literals_and_holds_1_to_64_non_empty_texts():
    for bad, why in [((["a|b"], ["utf-8"], False, True), "for literals"), (([], ["utf-8"], False, False), "1 to 64"),
                     ((["a", ""], ["utf-8"], False, False), "1 to 64"),
                     ((["a"] * 65, ["utf-8"], False, False), "1 to 64"),
                     (("a", ["utf-16le"], False, True), "list of literals")]:
        with pytest.raises(ValueError, match=why):
            needles(*bad)
    assert len(needles(["a"] * 64, ["utf-8", "utf-16le"], False, False)) == 2


# -- capture groups (review 16) --------------------------------------------------------------------

def test_groups_copy_bytes_only_for_kept_matches():
    # Review 16: every match decided in a feed kept a copy of its groups' bytes, max_matches=1 or not: lookaheads
    # capturing 1000 bytes each held 4 KB per byte of input (6.5 GiB measured on the review's larger probe).
    import tracemalloc
    searcher = Searcher(needles(r"(?=([\s\S]{1000}))" * 4, ["utf-8"], True, True), 48, 1, groups=True)
    data = b"A" * (16 << 10)
    tracemalloc.start()
    try:
        searcher.feed(data, final=True)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(searcher.matches) == 1 and searcher.overflow and searcher.lost == {"utf-8": (1, False)}
    assert searcher.matches[0]["groups"] == ["A" * 1000] * 4 and "groups_cut" not in searcher.matches[0]
    assert peak < 1 << 20, peak  # the buffer and one match's groups, not thousands of matches' groups


def test_groups_of_one_match_have_a_budget():
    searcher = Searcher(needles(r"(?=(A{1000}))" * 6 + r"(B)?", ["utf-8"], True, True), 0, 1, groups=True)
    searcher.feed(b"A" * 2000, final=True)
    match, = searcher.matches
    assert match["groups_cut"] is True and match["groups"][-1] is None  # a group that did not take part
    assert [len(g) for g in match["groups"][:-1]] == [1000, 1000, 1000, 1000, 96, 0]
    assert sum(map(len, match["groups"][:-1])) == GROUPS_BUDGET
    long = Searcher(needles(r"(A{2000})", ["utf-8"], True, True), 0, 1, groups=True)
    long.feed(b"A" * 2000, final=True)
    assert long.matches[0]["groups"] == ["A" * MATCH_PREVIEW] and long.matches[0]["groups_cut"] is True


def test_groups_are_capped():
    with pytest.raises(ValueError, match=f"at most {GROUPS_MAX} capture groups"):
        Searcher(needles("(a)" * (GROUPS_MAX + 1), ["utf-8"], True, True), 0, 1, groups=True)
    Searcher(needles("(a)" * (GROUPS_MAX + 1), ["utf-8"], True, True), 0, 1)  # without groups, any number
    Searcher(needles("(a)" * GROUPS_MAX, ["utf-8"], True, True), 0, 1, groups=True)


def test_groups_matches_and_lost_are_as_when_every_match_was_held():
    # Only max_matches (and one more) of a needle's matches in a feed are held: the kept ones and `lost` are
    # unchanged, over any chunking.
    rng = random.Random(16)
    for _ in range(300):
        data = bytes(rng.choice(b"ab\x00") for _ in range(rng.randrange(0, 300)))
        top = rng.randrange(1, 6)
        searcher = Searcher(needles(r"(a)(b)?", ["utf-8"], True, True), 2, top, groups=True)
        at = 0
        while at < len(data):
            step = rng.randrange(1, 64)
            searcher.feed(data[at:at + step])
            at += step
        searcher.feed(b"", final=True)
        truth = list(_re.finditer(rb"(a)(b)?", data))
        assert [m["offset"] for m in searcher.matches] == [m.start() for m in truth[:top]]
        assert [m["groups"] for m in searcher.matches] == [[g.decode() if g else None for g in m.groups()]
                                                           for m in truth[:top]]
        assert searcher.lost == ({"utf-8": (truth[top].start(), False)} if len(truth) > top else {})
