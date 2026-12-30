"""UTF-16 text whose bytes look like something else: Korean (a space between words), kana (its high byte is "0"), and short notes."""

from __future__ import annotations

import random

import pytest

from clouddiskexplorer_mcp import filetypes
from clouddiskexplorer_mcp.textutil import decode

KOREAN = "내일 회의 자료를 보내 드립니다. 확인 부탁드립니다."
KANA = "これはとてもたのしいいちにちでした。あしたもまたいっしょにあそびにいきたいとおもいます。"
MARKS = {"utf-16-le": b"\xff\xfe", "utf-16-be": b"\xfe\xff"}


@pytest.mark.parametrize("codec", MARKS)
@pytest.mark.parametrize("text", [
    KOREAN, KANA, "ぱすわーどはつくえのなかにあります", "ファイルサーバーのバックアップをコピーしました。",
    "明日の会議の資料をお送りします。よろしくお願いいたします。", "请把文件发给我,明天下午三点在老地方见面。",
    "请谢谢 Room 这里 12 问题错误 report 那边说话", "部長の返事は Room 12 で電話を待つ,15:30 に", "バックアップサーバー" * 3,
    "안녕하세요 여러분", "ありがとうございました。", "Привет", "パスワード"])  # the last four: shorter than the bar for text without a mark
def test_a_marked_file_is_read_as_its_mark_says(text, codec):
    raw = MARKS[codec] + text.encode(codec)
    out = decode(raw)
    assert (out["data"], out["encoding"], out["bom"]) == (text, codec.replace("-16-", "-16"), True)
    kind = filetypes.identify(raw)
    assert kind["type"] == "text" and filetypes.compare(kind, "note.txt")["mismatch"] is False


@pytest.mark.parametrize("text", [KOREAN, KANA])
def test_without_a_mark_too(text):
    assert decode(text.encode("utf-16-le")) == {"encoding": "utf-16le", "data": text}


@pytest.mark.parametrize("raw", [
    "Привет".encode("utf-16-le"),                                     # short, and nothing says what it is
    b"\xff\xfe" + "한é".encode("utf-16-le"), b"\xff\xfe" + "你好".encode("utf-16-le"),  # too few characters to tell from chance
    b"\xff\xfe" + "é".encode("utf-16-le"), b"\xff\xfe" + "あい".encode("utf-16-le"), b"\xff\xfe",
])
def test_a_few_characters_prove_nothing(raw):
    assert decode(raw)["encoding"] != "utf-16le"


@pytest.mark.parametrize("raw", [
    b"\xff\xfe" + b"plain words after a mark, all in single bytes.",
    b"\xff\xfe" + b"A0B0C1D2 E0F3 a4b5c6d0 9f8e7d6c 5b4a3928 1706f5e4 0x40",
])
def test_single_byte_text_after_a_mark_is_not_made_chinese(raw):
    assert decode(raw)["encoding"] == "cp1252"


def test_what_is_not_ascii_has_to_be_mostly_east_asian():
    few = "status: ok, value 12 / " * 3 + "한국어"                 # Latin with a word of Korean keeps its own way
    assert decode(b"\xff\xfe" + few.encode("utf-16-le"))["data"] == few
    other = "한글" * 8 + "\u0531\u1200\u2d30\u10a0" * 3              # a fifth and more of other scripts, far apart
    assert decode(b"\xff\xfe" + other.encode("utf-16-le"))["encoding"] == "base64"


def test_random_bytes_after_a_mark_are_seldom_text():
    made = random.Random(20261230)
    taken = sum(decode(b"\xff\xfe" + made.randbytes(made.choice([8, 10, 16, 24, 40, 80, 200])))["encoding"].startswith("utf-16")
                for _ in range(20000))
    assert taken < 20
