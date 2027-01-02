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
    assert not textutil._big_endian((TEXTS[name] + "\r\n").encode("utf-16-le")[1:])


def test_one_rare_space_does_not_turn_the_order():
    text = TEXTS["russian"] + "\u2000"  # its bytes are a space in the other order
    assert srv._encode(text.encode("utf-16-le"))["data"] == text
