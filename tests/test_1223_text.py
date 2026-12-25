"""Hunt 2 of 2026-12-23, items 1, 2 and 5: text read page after page keeps every byte and its encoding, and
cdexp_decode_time's local and dos."""

from __future__ import annotations

import base64
import random
import subprocess

import pytest

import conftest
from clouddiskexplorer_mcp import server as srv
from clouddiskexplorer_mcp import textutil

RUSSIAN = "Пользователь вошёл в систему с адреса десять\n"
FRENCH = "été redémarré après la mise à jour\n"
KINDS = {
    "two": ("a" + RUSSIAN * 700, "utf-8"),
    "three": ("ab" + "漢字かな交じり文、テスト。\n" * 900, "utf-8"),
    "four": ("abc" + "😀🎉é漢 x\n" * 1500, "utf-8"),
    "le": (("ab😀🎉 user logged on from the file server " * 700), "utf-16-le"),
    "be": (("ab😀🎉 user logged on from the file server " * 700), "utf-16-be"),
    "le-cyrillic": (RUSSIAN * 600, "utf-16-le"),
}


def _bytes(out: dict) -> bytes:
    """The very bytes a page gives, its parts of characters and its zeros included."""
    label = out["encoding"]
    if label == "base64":
        return base64.b64decode(out["data"])
    if label == "hex":
        return bytes.fromhex(out["data"])
    codec = {"utf-16le": "utf-16-le", "utf-16be": "utf-16-be"}.get(label, label)
    return (bytes.fromhex(out.get("leading_bytes", {}).get("hex", ""))
            + ("\ufeff".encode(codec) if out.get("bom") else b"") + out["data"].encode(codec)
            + bytes.fromhex(out.get("trailing_bytes", {}).get("hex", "") + out.get("trailing_byte", ""))
            + bytes(out.get("trailing_zero_bytes", 0)))


def _same(ours, theirs) -> bool:
    """Compared here, so that a failure is told at once: pytest's own comparison of long texts takes minutes."""
    return ours == theirs


def _pages(data: bytes, encoding: str, budget: int, size: int = 1 << 20) -> list[dict]:
    """data read page after page, as a tool reads it: at most size bytes a call, on from next_offset."""
    pages, at = [], 0
    while at < len(data):
        piece = data[at:at + size]
        page = srv._fit_bytes({}, piece, encoding, at, 4, budget, more=at + size < len(data))
        assert page["returned"] > 0
        assert page.get("next_offset", len(data)) == at + page["returned"]
        assert srv._size(page) <= budget + 40  # as cdexp_read_files measures an item
        pages.append(page)
        at += page["returned"]
    return pages


def test_only_the_last_character_may_be_cut():
    for data in (b"caf\xe9 au lait", b"\xf0\x9f\x98" * 9):  # a character cut before the end is a bad byte
        out = textutil.decode(data)
        assert out["encoding"] != "utf-8" and _bytes(out) == data and "trailing_bytes" not in out


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("explicit", [False, True])
def test_pages_of_text_joined_are_the_file_in_one_encoding(kind, explicit):
    text, codec = KINDS[kind]
    data, label = text.encode(codec), codec.replace("-16-", "-16")
    cuts = random.Random(1223)
    for budget, size in [(cuts.randrange(1500, 9000), 1 << 20) for _ in range(5)] + \
                        [(40_000, cuts.randrange(900, 9000)) for _ in range(5)]:
        pages = _pages(data, label if explicit else "auto", budget, size)
        assert len(pages) > 2 and {p["encoding"] for p in pages} == {label}
        assert _same("".join(p["data"] for p in pages), text)  # nothing half read, nothing lost
        assert _same(b"".join(map(_bytes, pages)), data)
        assert not any(k in p for p in pages for k in ("leading_bytes", "trailing_bytes", "trailing_byte", "part_note"))


@pytest.mark.parametrize("make", [
    lambda r: r.randbytes(9000), lambda r: b"\x80" * 9000, lambda r: b"\xf0\x9f\x98" * 3000, lambda r: b"\xe9" * 9000,
    lambda r: b"\x00\xd8" * 4000 + b"\x00", lambda r: b"\x00\xdc" * 4000, lambda r: bytes(9000),
    lambda r: b"\xff\xfe" + RUSSIAN.encode("utf-16-le") * 90 + b"\x3d", lambda r: b"\xef\xbb\xbf" + RUSSIAN.encode() * 90,
    lambda r: RUSSIAN.encode() * 20 + r.randbytes(3000) + RUSSIAN.encode() * 20 + b"\xd0" + bytes(500),
    lambda r: b"caf\xe9 \x93quoted\x94 " * 700])
def test_pages_of_any_data_joined_are_the_file(make):
    cuts = random.Random(5)
    data = make(cuts)
    for encoding in ("auto", "base64", "hex", "latin-1"):
        for budget, size in [(cuts.randrange(1500, 6000), 1 << 20) for _ in range(3)] + \
                            [(40_000, cuts.choice([1, 2, 3, 5, 700, 701, 4096])) for _ in range(3)]:
            if size < 9:
                data = data[-1500:]
            assert _same(b"".join(map(_bytes, _pages(data, encoding, budget, size))), data)
    for encoding in ("utf-8", "utf-16le", "utf-16be"):  # bad bytes shown replaced: every page still goes forward
        assert sum(p["returned"] for p in _pages(data, encoding, 2000)) == len(data)


@pytest.mark.parametrize("encoding", ["auto", "utf-8"])
def test_an_offset_inside_a_utf8_character_skips_its_rest_and_says_so(encoding):
    for text in (FRENCH * 80, "漢字かな。" * 300, "😀🎉" * 300):
        data = text.encode()
        for at in range(1, 60):
            lead = 0
            while data[at + lead] & 0xC0 == 0x80:
                lead += 1
            page = srv._fit_bytes({}, data[at:], encoding, at, 4)
            assert page["encoding"] == "utf-8" and page["returned"] == len(data) - at
            assert _same(page["data"], data[at + lead:].decode())
            if lead:
                assert page["leading_bytes"] == {"count": lead, "hex": data[at:at + lead].hex()}
                assert page["part_note"] == srv.PART_NOTE
            else:
                assert "leading_bytes" not in page and "part_note" not in page


def test_what_is_not_the_rest_of_a_character_is_not_skipped():
    quoted = b"\x93Hello\x94 he said, and more of it"
    assert textutil.decode(quoted, base_offset=9)["encoding"] == "cp1252"  # a 0x94 among it: not UTF-8
    assert textutil.decode(b"\x93Hello", base_offset=0) == {"encoding": "cp1252", "data": "\u201cHello"}  # its start
    four = b"\x80\x80\x80\x80 text"  # no character has four such bytes
    assert "leading_bytes" not in textutil.decode(four, base_offset=9)
    assert textutil.decode(four, "utf-8", 9)["data"] == "\ufffd" * 4 + " text"
    assert textutil.decode(b"\x93\x94", base_offset=9)["encoding"] == "cp1252"  # and no text after them


def test_the_end_of_the_bytes_inside_a_character_is_told():
    assert textutil.decode("né".encode()[:-1]) == {"encoding": "utf-8", "data": "n",
                                                   "trailing_bytes": {"count": 1, "hex": "c3"}}
    pair = "abc🎉".encode("utf-16-le")
    for encoding in ("auto", "utf-16le"):
        assert textutil.decode(pair[:-2], encoding) == {"encoding": "utf-16le", "data": "abc",
                                                        "trailing_bytes": {"count": 2, "hex": pair[6:8].hex()}}
        assert textutil.decode(pair[:-1], encoding)["trailing_bytes"] == {"count": 3, "hex": pair[6:9].hex()}
        assert textutil.decode(pair[:7], encoding)["trailing_byte"] == pair[6:7].hex()
    page = srv._fit_bytes({}, "né".encode()[:-1], "auto", 0, 4)
    assert page["returned"] == 2 and page["part_note"] == srv.PART_NOTE and "next_offset" not in page


def test_a_second_half_of_a_utf16_pair_first_is_told_only_inside_a_file():
    data = "😀abc and more of the text".encode("utf-16-le")
    for encoding in ("auto", "utf-16le"):
        out = textutil.decode(data[2:], encoding, 2)
        assert out["data"] == "abc and more of the text" and out["leading_bytes"] == {"count": 2, "hex": data[2:4].hex()}
        assert "leading_bytes" not in textutil.decode(data[2:], encoding, 0)
    russian = ("😀" + RUSSIAN * 3).encode("utf-16-le")  # no zero bytes to know it by
    assert textutil.decode(russian[2:], "auto", 2) == {"encoding": "utf-16le", "data": RUSSIAN * 3,
                                                       "leading_bytes": {"count": 2, "hex": russian[2:4].hex()}}
    be = "😀abc and more of the text".encode("utf-16-be")
    assert textutil.decode(be[2:], "auto", 2)["data"] == "abc and more of the text"


def test_an_odd_offset_into_utf16_gets_a_note_not_a_guess():
    data = "from the file server".encode("utf-16-le")
    odd = srv._fit_bytes({}, data[1:], "auto", 1, 4)
    assert odd["encoding"] == "utf-16be" and odd["utf16_note"] == srv.ODD_UTF16_NOTE and odd["returned"] == len(data) - 1
    assert "utf16_note" in srv._fit_bytes({}, data[1:], "utf-16le", 1, 4)
    assert "utf16_note" not in srv._fit_bytes({}, data[2:], "auto", 2, 4)
    assert "utf16_note" not in srv._fit_bytes({}, b"\xff\xfe" + data, "auto", 7, 4)  # its own mark says it is in step
    assert "utf16_note" not in srv._fit_bytes({}, b"plain text", "auto", 1, 4)


def test_a_page_ends_where_a_character_starts():
    text = "é漢😀".encode()  # characters at 0, 2 and 5; the end is 9
    assert [textutil.boundary(text, at, "utf-8") for at in range(1, 10)] == [1, 2, 2, 2, 5, 5, 5, 5, 9]
    assert textutil.boundary(b"\xf0\x9f\x98", 3, "utf-8") == 3  # never an empty page
    assert textutil.boundary(b"abcd\xff\x80", 6, "utf-8") == 6 and textutil.boundary(b"ab" + b"\x80" * 9, 9, "utf-8") == 9
    pair = "a😀b".encode("utf-16-le")
    assert [textutil.boundary(pair, at, "utf-16le") for at in range(1, 9)] == [1, 2, 2, 2, 2, 6, 6, 8]
    assert textutil.boundary("a😀b".encode("utf-16-be"), 5, "utf-16be") == 2
    assert textutil.boundary(pair[2:], 2, "utf-16le") == 2 and textutil.boundary(pair[2:], 3, "utf-16le") == 3
    assert textutil.boundary(text, 3, "cp1252") == textutil.boundary(text, 3, "base64") == 3


def test_a_page_read_in_another_encoding_once_cut_ends_at_a_character_too():
    for before in ("", "a"):  # the whole is binary, its first three quarters are text: one of the two cuts a character
        text = (before + RUSSIAN * 500).encode()[:30_100]
        page = srv._fit_bytes({}, text + random.Random(2).randbytes(40_000 - len(text)), "auto", 0, 4)
        assert page["encoding"] == "utf-8" and 29_999 <= page["returned"] <= 30_000 and "trailing_bytes" not in page


# -- strings ------------------------------------------------------------------------------------
def _strings(rng: random.Random, long: bool = False) -> bytes:
    out = bytearray()
    for i in range(700):
        text = f"User {i} logged on from the file server"[:rng.randrange(4, 40)]
        out += text.encode("utf-16-le") if rng.random() < 0.5 else text.encode()
        out += b"\x01\xff\x00\x02"[:rng.randrange(2, 5)]
    return bytes(out)


def test_strings_paged_are_the_strings_of_the_whole():
    rng = random.Random(7)
    for budget, size in [(rng.randrange(2500, 9000), 1 << 20) for _ in range(20)] + \
                        [(40_000, rng.randrange(700, 9000)) for _ in range(40)]:
        data = _strings(rng)
        pages = _pages(data, "strings", budget, size)
        assert _same([s for p in pages for s in p["strings"]], list(textutil.strings(data)))
        assert len(pages) > 2 and not any("string_note" in p for p in pages)


@pytest.mark.parametrize("codec", ["ascii", "utf-16-le"])
def test_only_a_string_that_fills_the_page_is_cut(codec):
    unit = 2 if codec == "utf-16-le" else 1
    text = "".join(f"{i:06d}" for i in range(4000))
    for before in (b"", b"\x01\x02\x03"):
        data = before + text.encode(codec) + b"\x01"
        for budget, size in ((3000, 1 << 20), (40_000, 2001), (40_000, 2000)):
            pages = _pages(data, "strings", budget, size)
            assert _same("".join(s["text"] for p in pages for s in p["strings"]), text)
            assert all(p["string_note"] == srv.STRING_CUT_NOTE for p in pages if p["strings"][-1:]
                       and p["strings"][-1]["offset"] + unit * len(p["strings"][-1]["text"]) < len(data) - 1)
            assert len(pages) < 40


def test_a_list_of_strings_that_does_not_fit_is_not_cut_silently():
    data = b"".join(b"string number %05d\x00\x00" % i for i in range(1500))
    page = srv._fit_bytes({}, data, "strings", 0, 4)
    assert page["returned"] == page["next_offset"] == page["strings"][-1]["offset"] + 21 < len(data)
    assert f"offset {page['next_offset']}" in page["cut_to_fit"] and "end_note" not in page
    whole = srv._fit_bytes({}, data[:2100], "strings", 0, 4)
    assert whole["returned"] == 2100 and len(whole["strings"]) == 100 and "next_offset" not in whole


def test_the_end_of_a_read_that_goes_on_is_a_cut_too():
    page = srv._fit_bytes({}, "né".encode()[:-1], "auto", 100, 4, more=True)
    assert (page["data"], page["returned"], page["next_offset"]) == ("n", 1, 101)
    assert "last 1 of the bytes read begin a character" in page["end_note"] and "cut_to_fit" not in page
    page = srv._fit_bytes({}, b"\x01user\x02the ser", "strings", 100, 4, more=True)
    assert [s["text"] for s in page["strings"]] == ["user"] and page["next_offset"] == 106
    assert "last 7 of the bytes read begin a string" in page["end_note"]
    page = srv._fit_bytes({}, b"\x01user\x02us", "strings", 100, 4, more=True)
    assert page["next_offset"] == 106  # too short to list so far, but it goes on
    for data in (b"plain\x01", b"\x01\x02"):  # no string open at the end
        page = srv._fit_bytes({}, data, "strings", 100, 4, more=True)
        assert page["next_offset"] == 100 + len(data) and "end_note" not in page and "string_note" not in page
    page = srv._fit_bytes({}, b"plain", "auto", 100, 4, more=True)
    assert page["next_offset"] == 105 and "end_note" not in page


def test_where_a_page_of_strings_ends():
    wide = "wide".encode("utf-16-le")
    for data, end in ((b"x", (1, True)), (b"\x01x", (1, False)), (b"text", (4, True)), (b"\x01text", (1, False)),
                      (b"text\x01", (5, False)), (wide, (8, True)), (wide[:-1], (6, True)),
                      (b"\x01\x02\x03" + wide, (3, False)), (b"\x01\x02\x03" + wide[:-1], (3, False))):
        assert textutil.strings_end(data) == end, data


def test_strings_keep_their_notes_and_their_count():
    elf = b"\x7fELF\x02\x01\x01" + bytes(9) + b"\xff\xfe\x90" * 50 + b"a string in it\x00"
    page = srv._fit_bytes({}, elf, "auto", 0, 4, start=True)
    assert page["encoding"] == "strings" and page["encoding_note"] == srv.EXECUTABLE_NOTE
    assert [s["text"] for s in page["strings"]] == ["a string in it"] and page["returned"] == len(elf)
    many = b"string\x00" * (textutil.STRINGS_MAX + 1)
    assert srv._fit_bytes({}, many, "strings", 0, 4)["strings_total"] == textutil.STRINGS_MAX + 1
    assert "strings_total" not in srv._fit_bytes({}, many[7:], "strings", 0, 4)


# -- through the tools ----------------------------------------------------------------------------
U8 = ("a" + RUSSIAN * 3000).encode()
U16 = ("User logged on from the file server\r\n" * 2000).encode("utf-16-le")[:98306]
CYRILLIC16 = (RUSSIAN * 900).encode("utf-16-le")
FR = (FRENCH * 300).encode()


@pytest.fixture(scope="session")
def text_disk(cdexp_env, tmp_path_factory):
    tar = conftest._archive(tmp_path_factory.mktemp("text1223") / "text.tar", {
        name: (data, 1.3e9) for name, data in {"u8": U8, "u16": U16, "ru16": CYRILLIC16, "fr": FR,
                                               "strings": _strings(random.Random(3)) * 4,
                                               "sparse": b"\x01one string alone" + bytes(80_000)}.items()})
    subprocess.run([str(conftest.CDEXP), "add", "text1223", str(tar)], env=cdexp_env, check=True, capture_output=True)
    yield "text1223"
    subprocess.run([str(conftest.CDEXP), "remove", "text1223"], env=cdexp_env, capture_output=True)


async def _read_whole(call, disk, path, size, **more):
    pages, at = [], 0
    while at is not None:
        pages.append(await call("cdexp_read_file", disk=disk, volume="0", path=path, offset=at, max_bytes=size, **more))
        at = pages[-1].get("next_offset")
    return pages


async def test_a_file_read_page_after_page_is_itself(call, text_disk):
    await conftest._indexed(call, text_disk)
    for path, data, label in (("/u8", U8, "utf-8"), ("/u16", U16, "utf-16le")):
        for size in (65536, 262144):
            for encoding in ("auto", label):
                pages = await _read_whole(call, text_disk, path, size, encoding=encoding)
                assert {p["encoding"] for p in pages} == {label} and _same(b"".join(map(_bytes, pages)), data)
                assert sum(p["returned"] for p in pages) == len(data) and pages[-1]["truncated"] is False
    data = _strings(random.Random(3)) * 4
    pages = await _read_whole(call, text_disk, "/strings", 20001, encoding="strings")
    assert _same([s for p in pages for s in p["strings"]], list(textutil.strings(data)))


async def test_a_tail_starts_at_a_character(call, text_disk):
    await conftest._indexed(call, text_disk)
    for path, data, label in (("/u8", U8, "utf-8"), ("/fr", FR, "utf-8"), ("/u16", U16, "utf-16le"),
                              ("/ru16", CYRILLIC16, "utf-16le")):
        for encoding in ("auto", label):
            for size in (1000, 1001, 1002, 1003):
                out = await call("cdexp_read_file", disk=text_disk, volume="0", path=path, tail=True, max_bytes=size,
                                 encoding=encoding)
                assert out["encoding"] == label and "leading_bytes" not in out and "utf16_note" not in out
                assert size - 3 <= out["bytes"] <= size and out["offset"] == len(data) - out["bytes"]
                assert out["data"] == data[out["offset"]:].decode(label)  # strict: it starts and ends at a character
    raw = await call("cdexp_read_file", disk=text_disk, volume="0", path="/u8", tail=True, max_bytes=1000,
                     encoding="base64")
    assert raw["bytes"] == 1000 and _bytes(raw) == U8[-1000:]


def test_a_tails_start_keeps_what_has_no_characters():
    ru = CYRILLIC16[:400]
    assert textutil.tail_skip(ru[1:], "auto", 1) == 1 and textutil.tail_skip(ru[1:], "auto", 0) == 0
    assert textutil.tail_skip(ru[1:], "hex", 1) == textutil.tail_skip(b"\x00", "utf-16le", 1) == 0
    assert textutil.tail_skip(random.Random(1).randbytes(999), "auto", 1) == 0  # binary
    pair = "😀 and more text after it".encode("utf-16-le")
    assert textutil.tail_skip(pair[1:], "auto", 1) == textutil.tail_skip(pair[1:], "utf-16le", 1) == 3
    assert textutil.tail_skip(pair[2:], "auto", 2) == 2


async def test_read_files_items_are_cut_between_characters(call, text_disk):
    await conftest._indexed(call, text_disk)
    out = await call("cdexp_read_files", disk=text_disk, volume="0", paths=["/u8", "/fr", "/u16"], max_bytes_each=1002)
    for item, data in zip(out["items"], (U8, FR, U16)):
        assert _bytes(item) == data[:item["returned"]] and item["next_offset"] == item["returned"] >= 1000
        assert "trailing_bytes" not in item


async def test_read_bytes_and_decode_text_are_cut_between_characters(call, text_disk):
    whole = b""
    for name in ("u8", "strings"):
        found = await call("cdexp_search_bytes", disk=text_disk, pattern=U8[:60].decode() if name == "u8" else "User 0 ")
        assert found["matches"]
        start = found["matches"][0]["offset"]
        if name == "u8":
            at = start
            while at < start + 150_000:
                page = await call("cdexp_read_bytes", disk=text_disk, offset=str(at), length=70_000, encoding="auto")
                assert page["encoding"] == "utf-8" and page["length_cut"]
                whole += _bytes(page)
                at = page["next_offset"]
            assert _same(whole, U8[:len(whole)]) and at == start + len(whole)
    found = await call("cdexp_search_bytes", disk=text_disk, pattern="one string alone")
    at = found["matches"][0]["offset"]
    page = await call("cdexp_read_bytes", disk=text_disk, offset=str(at), length=70_000, encoding="strings")
    assert len(page["strings"]) == 1 and page["next_offset"] == at + 65536  # it fits a page: the 64 KiB cut it
    size = (await call("cdexp_read_bytes", disk=text_disk, offset="0", length=1))["size"]
    end = await call("cdexp_read_bytes", disk=text_disk, offset=str(int(size) - 100), length=70_000, encoding="hex")
    assert end["read"] == 100 and "next_offset" not in end  # the disk ends there
    text = base64.b64encode(U8[:47_313]).decode()
    first = await call("cdexp_decode_text", as_="base64", text=text)
    second = await call("cdexp_decode_text", as_="base64", text=text, offset=first["next_offset"])
    assert second["encoding"] == "utf-8" and _same(first["data"].encode() + _bytes(second), U8[:47_313])


async def test_a_jobs_json_is_cut_between_characters(call, monkeypatch):
    data = ('{"name": "' + "é漢😀" * 9000 + '"}').encode()

    async def job(job_id):
        return {"status": "done", "analysis": "prefetch"}

    async def number(job_id):
        return "1"

    async def post(*segments, body=None):
        return {"ticket": "t"}, 200

    async def download(segments, ticket, skip, most):
        return data[skip:skip + most], skip + most < len(data)

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_job_in", number)
    monkeypatch.setattr(srv, "_window_scrubber", lambda: None)
    monkeypatch.setattr(srv, "_ticket", lambda answer: "t")
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)
    for size in (None, 1001, 1002, 1003, 1004):
        at, pages = 0, []
        while at is not None and len(pages) < 6:
            pages.append(await call("cdexp_job_result_text", job_id="1-1", format="json", offset=at,
                                    **({"max_bytes": size} if size else {})))
            at = pages[-1]["next_offset"]
        assert {p["encoding"] for p in pages} == {"utf-8"} and not any("trailing_bytes" in p for p in pages)
        joined = b"".join(map(_bytes, pages))
        assert _same(joined, data[:len(joined)]) and len(pages) > 1
    inside = await call("cdexp_job_result_text", job_id="1-1", format="json", offset=11)
    assert inside["leading_bytes"] == {"count": 1, "hex": data[11:12].hex()}
    data = "né".encode()[:-1]  # the result's own end inside a character: nothing to read on for
    last = await call("cdexp_job_result_text", job_id="1-1", format="json")
    assert last["trailing_bytes"] == {"count": 1, "hex": "c3"} and last["next_offset"] is None and last["bytes"] == 2


# -- cdexp_decode_time ----------------------------------------------------------------------------
async def test_a_local_time_with_its_own_zone_is_an_error_of_its_own(call):
    out = await call("cdexp_decode_time", format="local", utc_offset="-05:00", values=[
        "2019-03-14T09:30:00Z", "2019-03-14T09:30:00+02:00", "2019-03-14T09:30:00+00:00", "2019-03-14T09:30:00"])
    for item in out["items"][:3]:
        assert "carries its own zone" in item["error"] and set(item) == {"value", "error"}
    assert out["items"][3]["local"] == "2019-03-14T09:30:00" and out["items"][3]["utc"] == "2019-03-14T14:30:00Z"


async def test_dos_takes_no_more_than_32_bits(call):
    for order, bad, good in (("number", ["0x14E6E4BC0", "0x100000000", "-0x1FFB3B440"], "0x4E6E4BC0"),
                             ("le", ["c04b6e4e01000000"], "c04b6e4e"), ("be", ["000000014e6e4bc0"], "4e6e4bc0")):
        out = await call("cdexp_decode_time", format="dos", byte_order=order, values=[*bad, good])
        assert all("one 32-bit value" in item["error"] and "local" not in item for item in out["items"][:-1])
        assert out["items"][-1]["local"] == "2019-03-14T09:30:00"
    last = await call("cdexp_decode_time", format="dos", values=["0xFF9FBF7D"])  # the last one FAT can hold
    assert last["items"][0]["local"] == "2107-12-31T23:59:58"
    full = await call("cdexp_decode_time", format="dos", values=["0xFFFFFFFF"])  # 32 bits, but no date
    assert "one 32-bit value" not in full["items"][0]["error"]


@pytest.mark.parametrize("line", ["\u6570\u636e\u6062\u590d\u4e0e\u53d6\u8bc1\u5206\u6790\u62a5\u544a\u3002\r\n",
                                  "\u3053\u308c\u306f\u30c6\u30b9\u30c8\u3067\u3059\u3002\u30c7\u30fc\u30bf\r\n"])
def test_utf16_that_is_no_text_at_an_odd_offset_names_the_offset_that_reads_it(line):
    data = (line * 40).encode("utf-16-le")
    odd = srv._fit_bytes({}, data[41:441], "auto", 41, 4)
    assert odd["encoding"] == "base64"
    assert odd["utf16_note"] == srv.ODD_UTF16_BYTES_NOTE.format(encoding="utf-16le", offset=42)
    assert srv._fit_bytes({}, data[42:442], "auto", 42, 4)["data"] == data[42:442].decode("utf-16-le")
    assert "utf16_note" not in srv._fit_bytes({}, data[41:441], "base64", 41, 4)  # the bytes were asked for
    assert "utf16_note" not in srv._fit_bytes({}, data[41:441], "auto", 40, 4)  # no odd offset: nothing to compare it with
    noise = bytes((i * 167 + i * i * 13) % 256 for i in range(400))
    assert srv._fit_bytes({}, noise, "auto", 41, 4)["encoding"] == "base64"
    assert "utf16_note" not in srv._fit_bytes({}, noise, "auto", 41, 4)
    page = srv._fit_bytes({}, (line * 4000).encode("utf-16-le")[1:], "auto", 1, 4)  # cut to a page, the note in its size
    assert page["utf16_note"].endswith("read from offset 2 for the text") and srv._size(page) <= srv.PAGE_BUDGET
