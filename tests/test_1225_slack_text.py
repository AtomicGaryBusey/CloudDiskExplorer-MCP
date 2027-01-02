"""Text that an earlier file left in file slack: its characters lie at even places of the cluster, where the slack itself starts
at the file's end, often an odd byte, and mostly with zeros first."""

from __future__ import annotations

import gzip
import random
import struct
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

RUSSIAN = "\u041f\u0440\u0438\u0432\u0435\u0442, \u043c\u0438\u0440. \u042d\u0442\u043e \u0442\u0435\u043a\u0441\u0442.\r\n" * 12
CHINESE = "\u6570\u636e\u6062\u590d\u4e0e\u53d6\u8bc1\u5206\u6790\u62a5\u544a\u3002\r\n" * 12


def _read(data, offset=0, file_end=101, encoding="auto"):
    return srv._fit_bytes({}, data[offset:], encoding, offset, 4, file_end=file_end)


def _text_at(offset, encoding):
    return srv.TEXT_LATER_NOTE.format(offset=offset, encoding=encoding)


def test_utf16_at_an_odd_end_says_where_its_characters_start():
    data = RUSSIAN.encode("utf-16-le")[1:]  # the file ends at 101: the slack's first byte is a character's second
    first = _read(data)
    assert first["encoding"] == "utf-16le" and first["utf16_note"] == srv.ODD_SLACK_NOTE.format(offset=0, next=1)
    second = _read(data, 1)
    assert second["data"] == RUSSIAN[1:] and "utf16_note" not in second  # offset 1 is in step: no warning there
    even = _read(RUSSIAN.encode("utf-16-le"), file_end=100)
    assert even["data"] == RUSSIAN and "utf16_note" not in even
    assert _read(RUSSIAN.encode("utf-16-le"), 1, file_end=100)["utf16_note"] == srv.ODD_SLACK_NOTE.format(offset=1, next=2)


def test_utf16_that_is_no_text_at_an_odd_end_names_the_offset_that_reads_it():
    data = CHINESE.encode("utf-16-le")[1:]
    first = _read(data)
    assert first["encoding"] == "base64" and first["text_note"] == _text_at(1, "utf-16le")
    assert _read(data, 1)["data"] == CHINESE[1:]
    assert "text_note" not in _read(data, encoding="base64")  # the bytes were asked for


@pytest.mark.parametrize("file_end, zeros", [(100, 412), (101, 411)])
@pytest.mark.parametrize("text, codec", [(RUSSIAN, "utf-16-le"), (CHINESE, "utf-16-le"), (RUSSIAN, "utf-8"),
                                         ("from the file server\r\n" * 9, "ascii")])
def test_text_after_the_zeros_to_the_sectors_end_is_named(file_end, zeros, text, codec):
    data = bytes(zeros) + text.encode(codec)
    first = _read(data, file_end=file_end)
    assert first["encoding"] == "base64"
    at = int(first["text_note"].split("from offset ")[1].split()[0])
    assert at == zeros and _read(data, at, file_end)["data"] == text


def test_the_offset_named_counts_from_the_slacks_start():
    data = bytes(411) + RUSSIAN.encode("utf-16-le")
    assert _read(data, 11)["text_note"] == _text_at(411, "utf-16le") == _read(data, 12)["text_note"]


def test_text_that_is_read_with_its_zeros_gets_no_other_offset():
    out = _read(bytes(40) + ("from the file server\r\n" * 9).encode("utf-16-le"), file_end=100)
    assert out["encoding"] == "utf-16le" and "text_note" not in out and "utf16_note" not in out


def test_single_byte_text_at_an_odd_place_is_named_where_it_starts():
    data = bytes(412) + "caf\u00e9 au lait\r\n".encode("cp1252") * 9  # 101 + 412 is odd: one zero before it is in step
    assert _read(data)["text_note"] == _text_at(412, "cp1252")


def test_utf8_cut_by_the_files_end_is_not_read_in_another_code_page():
    first = _read(RUSSIAN.encode()[1:])
    assert first["encoding"] == "utf-8" and first["data"] == RUSSIAN[1:]
    assert first["leading_bytes"] == {"count": 1, "hex": "9f"} and first["part_note"] == srv.PART_NOTE
    assert srv._fit_bytes({}, RUSSIAN.encode()[1:], "auto", 0, 4)["encoding"] == "base64"  # a file's own start: as before


def test_what_is_no_text_gets_no_note():
    noise = random.Random(25).randbytes(600)
    for data in (noise, bytes(412) + noise, bytes(411) + noise, bytes(600)):
        out = _read(data)
        assert out["encoding"] == "base64" and "text_note" not in out and "utf16_note" not in out


async def test_a_real_files_slack(call, cdexp_env, tmp_path):
    raw = bytearray(gzip.open(CDEXP_SRC / "tests" / "fixtures" / "ntfs-meta.img.gz").read())
    sizes = struct.pack("<QQQ", 8192, 5000, 5000)  # /slack.bin's $DATA: allocated, size and valid length
    assert raw.count(sizes) == 1
    at = raw.find(sizes)
    raw[at:at + 24] = struct.pack("<QQQ", 8192, 5001, 5001)
    held = raw.find(b"S" * 8192)  # the file as it was written, before it was cut short
    assert held > 0 and raw.find(b"S" * 8192, held + 1) < 0
    raw[held + 5001:held + 8192] = (bytes(119) + CHINESE.encode("utf-16-le")).ljust(3191, b"\0")
    (tmp_path / "s.img").write_bytes(raw)
    subprocess.run([str(CDEXP), "add", "odd-slack", str(tmp_path / "s.img")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk="odd-slack", volume="0", wait_seconds=120)
    out = await call("cdexp_read_file", disk="odd-slack", volume="0", path="/slack.bin", variant="slack")
    assert out["slack"]["file_end"] == 5001 and out["text_note"] == _text_at(119, "utf-16le")
    assert (await call("cdexp_read_file", disk="odd-slack", volume="0", path="/slack.bin", variant="slack",
                       offset=119))["data"] == CHINESE


@pytest.mark.parametrize("text, codec", [(RUSSIAN, "utf-16-le"), (CHINESE, "utf-16-le"), (RUSSIAN, "utf-8"),
                                         ("from the file server\r\n" * 9, "ascii")])
def test_text_after_zeros_is_named_in_any_read(text, codec):
    data = bytes(512) + text.encode(codec)
    out = srv._fit_bytes({}, data, "auto", 1024, 4)
    assert out["encoding"] == "base64" and out["text_note"].startswith("not read as text from here, but from offset 1536 ")
    assert srv._fit_bytes({}, data[512:], "auto", 1536, 4)["data"] == text
    odd = srv._fit_bytes({}, data[1:], "auto", 1025, 4)
    assert odd["text_note"] == out["text_note"] and "utf16_note" not in odd
    joined = srv._fit_bytes({}, data, "auto", 0, 4, joined=True)["text_note"]
    assert joined.startswith("not read as text from the first run's start, but from 512 bytes in ")


def test_a_read_that_starts_with_no_zero_is_left_as_it_was():
    noise = b"\x01" + random.Random(25).randbytes(600)
    assert "text_note" not in srv._fit_bytes({}, noise, "auto", 0, 4)
    assert "text_note" not in srv._fit_bytes({}, bytes(512) + noise, "auto", 0, 4)
    assert "text_note" not in srv._fit_bytes({}, b"\x81" + b"from the file server\r\n" * 9 + b"\x81", "auto", 0, 4)
    assert "text_note" not in srv._fit_bytes({}, bytes(512) + b"from the file server\r\n" * 9, "base64", 0, 4)


async def test_joined_runs_do_not_name_an_offset(call, cdexp_env, tmp_path):
    (tmp_path / "raw.img").write_bytes(b"\xeb" * 512 + bytes(512) + b"x" * 512 + b"from the file server\r\n" * 24)
    subprocess.run([str(CDEXP), "add", "raw-runs", str(tmp_path / "raw.img")], env=cdexp_env, check=True, capture_output=True)
    out = await call("cdexp_read_bytes", disk="raw-runs", runs="512+512;1536+504", encoding="auto")
    assert out["encoding"] == "base64" and out["text_note"] == srv.RUNS_TEXT_LATER_NOTE.format(offset=512, encoding="utf-8")
    later = await call("cdexp_read_bytes", disk="raw-runs", offset="512", length=512 + 512, encoding="auto")
    assert later["text_note"] == _text_at(1024, "utf-8")
