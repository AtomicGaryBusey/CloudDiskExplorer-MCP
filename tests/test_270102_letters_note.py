"""A byte search for letters outside ASCII says which of their forms it did not look for."""

from __future__ import annotations

import pytest
from test_round18 import _disk, _search_bytes

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize(("pattern", "encodings", "said"), [
    ("\u043f\u0440\u0438\u0432\u0435\u0442", ["utf-8", "utf-16le"], True), ("caf\u00e9", ["utf-8"], True), ("cafe\u0301", ["utf-8"], True),
    (["plain", "\u79d8\u5bc6"], ["utf-8"], True), ("caf\u00e9", ["utf-8", "latin-1"], True), ("\u00d0\u00cf\u0011", ["latin-1"], False),
    ("plain", ["utf-8"], False), ("\u20ac 5", ["utf-8"], False)])
def test_the_note_comes_with_letters_only(pattern, encodings, said):
    assert ("letters_note" in srv._latin1_note(pattern, encodings)) is said


def test_what_the_note_says_is_so():
    """The searches themselves: as typed is found; the capital form and the other stored form are not."""
    from clouddiskexplorer_mcp import textutil

    def found(pattern, data, encoding="utf-8"):
        return any(n.pattern.search(data) for n in textutil.needles(pattern, [encoding], False, False))
    word = "\u00e9t\u00e9"
    for encoding, codec in (("utf-8", "utf-8"), ("utf-16le", "utf-16-le")):
        assert found(word, word.encode(codec), encoding) and not found(word, word.upper().encode(codec), encoding)
        assert not found(word, "e\u0301te\u0301".encode(codec), encoding) and not found(word, word.encode("cp1252"), encoding)


async def test_the_search_gives_it(monkeypatch):
    _disk(monkeypatch, b"\x00" * 64 + "\u041f\u0420\u0418\u0412\u0415\u0422 \u043f\u0440\u0438\u0432\u0435\u0442".encode())
    out = await _search_bytes(pattern="\u043f\u0440\u0438\u0432\u0435\u0442")
    assert [m["offset"] for m in out["matches"]] == [64 + 13] and out["letters_note"] == srv.LETTERS_NOTE  # not the capitals at 64
    assert "letters_note" not in await _search_bytes(pattern="abc")
