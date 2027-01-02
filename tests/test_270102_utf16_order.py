"""UTF-16 with no byte order mark outside the Latin letters: read as before, and said to be a guess."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv

RUSSIAN = "\u042d\u0442\u043e \u0437\u0430\u043f\u0438\u0441\u044c \u0441\u0435\u043a\u0440\u0435\u0442\u043d\u043e\u0439 \u0432\u0441\u0442\u0440\u0435\u0447\u0438"
CHINESE = "\u8fd9\u662f\u79d8\u5bc6\u4f1a\u8bae\u7684\u8bb0\u5f55\uff0c\u8bf7\u660e\u5929\u65e9\u4e0a\u53d1\u9001\u3002" * 3


@pytest.mark.parametrize("text", [RUSSIAN, CHINESE, RUSSIAN.replace(" ", "0")])
@pytest.mark.parametrize("padding", [0, 100])
def test_text_read_by_its_characters_alone_is_a_guess(text, padding):
    out = srv._encode(text.encode("utf-16-le") + bytes(padding))
    assert (out["encoding"], out["data"]) == ("utf-16le", text)
    assert (out["encoding_basis"], out["encoding_note"]) == ("guessed", srv.UTF16_GUESSED_NOTE)


def test_the_other_order_is_not_found_out_and_the_note_says_so():
    """A known limit: two rules for the order (2027-01-02) each read other texts wrong, and were taken out."""
    out = srv._encode(RUSSIAN.encode("utf-16-be"))
    assert out["encoding"] == "base64" or out["encoding_basis"] == "guessed"
    assert "the other order was not tried" in srv.UTF16_GUESSED_NOTE
    assert srv._encode(RUSSIAN.encode("utf-16-be"), "utf-16be") == {"encoding": "utf-16be", "data": RUSSIAN}


@pytest.mark.parametrize("data", [("\ufeff" + RUSSIAN).encode("utf-16-le"), ("\ufeff" + RUSSIAN).encode("utf-16-be"), "plain words".encode("utf-16-le"),
                                  "plain words".encode("utf-16-be"), "plain words".encode("utf-16-le") + bytes(99), "caf\u00e9 \u20ac 5".encode("utf-16-le")])
def test_a_mark_or_latin_text_is_no_guess(data):
    out = srv._encode(data)
    assert out["encoding"].startswith("utf-16") and "encoding_basis" not in out
