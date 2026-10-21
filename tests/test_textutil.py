from __future__ import annotations

import base64

import pytest

from clouddiskexplorer_mcp.textutil import Searcher, decode, needles, strings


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
