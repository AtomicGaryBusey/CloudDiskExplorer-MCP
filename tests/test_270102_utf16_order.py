"""UTF-16 with no byte order mark: both orders are read, and the answer says that it is a guess."""

from __future__ import annotations

import random

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import textutil

TEXTS = {"russian": "\u042d\u0442\u043e \u0437\u0430\u043f\u0438\u0441\u044c \u0441\u0435\u043a\u0440\u0435\u0442\u043d\u043e\u0439 \u0432\u0441\u0442\u0440\u0435\u0447\u0438",
         "greek": "\u0391\u03c5\u03c4\u03ac \u03b5\u03af\u03bd\u03b1\u03b9 \u03c4\u03b1 \u03c0\u03c1\u03b1\u03ba\u03c4\u03b9\u03ba\u03ac",
         "arabic": "\u0647\u0630\u0627 \u0647\u0648 \u0645\u062d\u0636\u0631 \u0627\u0644\u0627\u062c\u062a\u0645\u0627\u0639 \u0627\u0644\u0633\u0631\u064a",
         "lines": "\u0417\u0430\u043f\u0438\u0441\u044c\r\n\u0412\u0441\u0442\u0440\u0435\u0447\u0430\r\n\u0417\u0430\u0432\u0442\u0440\u0430\r\n",
         "chinese": "\u8fd9\u662f\u79d8\u5bc6\u4f1a\u8bae\u7684\u8bb0\u5f55\uff0c\u8bf7\u660e\u5929\u65e9\u4e0a\u53d1\u9001\u3002" * 3}


@pytest.mark.parametrize("name", TEXTS)
@pytest.mark.parametrize(("codec", "said"), [("utf-16-le", "utf-16le"), ("utf-16-be", "utf-16be")])
def test_each_order_is_read(name, codec, said):
    out = srv._encode(TEXTS[name].encode(codec))
    assert (out["encoding"], out["data"], out.get("encoding_basis")) == (said, TEXTS[name], "guessed")
    assert out["encoding_note"] == srv.UTF16_GUESSED_NOTE


@pytest.mark.parametrize("data", ["\ufeff" + TEXTS["greek"], "plain words", "\ufeffplain words"])
@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
def test_a_mark_or_the_shape_of_latin_text_is_no_guess(data, codec):
    out = srv._encode(data.encode(codec))
    assert out["data"] == data.lstrip("\ufeff") and "encoding_basis" not in out


def test_the_order_that_the_agent_names_is_no_guess_of_ours():
    assert "encoding_basis" not in srv._encode(TEXTS["greek"].encode("utf-16-be"), "utf-16be")


def test_random_bytes_are_seldom_made_text():
    """24 of 20,000 before the order was looked at, and after."""
    rng = random.Random(7)
    assert sum(textutil.decode(rng.randbytes(64))["encoding"] != "base64" for _ in range(3000)) <= 10


@pytest.mark.parametrize("name", TEXTS)
def test_little_endian_text_one_byte_out_of_step_is_not_big_endian(name):
    assert textutil._utf16_order((TEXTS[name] + "\r\n").encode("utf-16-le")[1:]) != "utf-16-be"


def test_one_rare_space_does_not_turn_the_order():
    text = TEXTS["russian"] + "\u2000"  # its bytes are a space in the other order
    assert srv._encode(text.encode("utf-16-le"))["data"] == text


ORDER_TEXTS = ["\u042d\u0442\u043e\u0437\u0430\u043f\u0438\u0441\u044c0\u0432\u0441\u0442\u0440\u0435\u0447\u0438", "\u042d\u0442\u043e \u0437\u0430\u043f\u0438\u0441\u044c00\u0432\u0441\u0442\u0440\u0435\u0447\u0438", "\u0417\u0430\u043f\u0438\u0441\u044c0001\u041f\u0440\u0438\u0432\u0435\u0442",
               "\u0130l\u0130\u015fk\u0130d\u0130m\u0130y\u0130s\u0130\u015f\u0130\u015f", "\u042d\u0442\u043e 000 \u0437\u0430\u043f\u0438\u0441\u044c \u0432\u0441\u0442\u0440\u0435\u0447\u0438", "\u0414\u043e\u0433\u043e\u0432\u043e\u0440 \u21162026 \u043e\u0442 30.10.2026",
               "\u0412\u0441\u0442\u0440\u0435\u0447\u0430 \u0432 10:00 \u0443 \u0432\u0445\u043e\u0434\u0430", "\u0417\u0430\u043f\u0438\u0441\u044c\u0412\u0441\u0442\u0440\u0435\u0447\u0438\u0417\u0430\u0432\u0442\u0440\u0430", "\u8bf7\u660e\u5929\u65e9\u4e0a\u53d1\u90012026\u5e7410\u670830\u65e5\u7684\u62a5\u544a\u3002", "\u65e5\u672c\u8a9e\u306e\u6587\u7ae0\u3001\u96fb\u8a71\u306f00-0000\u3067\u3059\u3002",
               "\ud68c\uc758 \uae30\ub85d\uc740 2026\ub144 10\uc6d4 30\uc77c\uc5d0 \ubcf4\ub0b4\uc8fc\uc138\uc694", "\u0e23\u0e32\u0e22\u0e07\u0e32\u0e19\u0e01\u0e32\u0e23\u0e1b\u0e23\u0e30\u0e0a\u0e38\u0e21 2000", "\u05d4\u05e4\u05d2\u05d9\u05e9\u05d4 \u05de\u05d7\u05e8 \u05d1-10:00"]


@pytest.mark.parametrize("text", ORDER_TEXTS)
@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
def test_digits_and_texts_without_spaces_do_not_turn_the_order(text, codec):
    """The outside review of 25b37084: a "0", a dotted I and a text without spaces gave the other order, and wrong letters."""
    assert textutil._utf16_order(text.encode(codec)) == codec
    out = srv._encode(text.encode(codec))
    assert out["encoding"] in (codec.replace("-16-", "-16"), "base64") and (out["encoding"] == "base64" or out["data"] == text)


@pytest.mark.parametrize("text", ["\u4f1a\u8bae\u8bb0\u5f55\u8bf7\u660e\u5929\u53d1\u9001", "\ud68c\uc758\uae30\ub85d\ubcf4\ub0b4\uc8fc\uc138\uc694"])
@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
def test_short_chinese_and_korean_go_by_their_characters(text, codec):
    assert textutil._utf16_order(text.encode(codec)) == codec


def test_text_one_byte_out_of_step_is_not_given_as_wrong_letters():
    """Russian was given with other letters before, where its words have spaces."""
    data = ((TEXTS["russian"] + "\r\n") * 4).encode("utf-16-le")[1:]
    assert textutil._utf16_order(data) is None and srv._encode(data)["encoding"] == "base64"


def test_where_nothing_tells_the_order_it_is_little_endian():
    assert textutil._utf16_order(("\u0430" * 20).encode("utf-16-le")) == "utf-16-le"
