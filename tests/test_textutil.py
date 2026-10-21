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
