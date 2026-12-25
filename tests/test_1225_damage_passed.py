"""cdexp 9c84d85d (damage-passed): a file whose own record on the volume is damaged says so beside its bytes, hash, type and
matches, not in cdexp_stat alone."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from test_r1221 import RECOVERY_READS, _recovering

import clouddiskexplorer_mcp.server as srv

HAS = ("deleted-clusters-in-use", srv.SECOND_FAT_FEATURE, srv.NEVER_READ_FEATURE, srv.DATA_ERRORS_FEATURE, srv.DAMAGE_PASSED_FEATURE)
HEADER = {"X-Cdexp-Damage-Passed": quote("its MFT record 41 is damaged from byte 512 on: what was read of it", safe=" (),:'")}


@pytest.mark.parametrize("told, said", [(HEADER, True), ({"x-cdexp-damage-passed": ""}, True), ({}, False)])
def test_the_header_is_never_dropped(told, said):
    assert srv._damage_passed(told) == ({"damage_passed": True} if said else {})


def _sectors(what, count="3", places="0xd05000, 0xd06000 and 1 more"):
    return f"{count} of the sectors read of this file {what} (logical address {places})"


# cdexp e9a1adac's sentences (btrfs.py, _Sectors.said)
MENDED = _sectors("are damaged in the first copy and were read from another, which is sound")
UNCHECKED = _sectors("have no checksum that could be read, so they were not checked", "at least 1", "0xd05000")
WRONG = _sectors("fail their checksum in every copy there is: the bytes there are damaged or were changed outside the file system")
# and what a later cdexp says of one sector
MENDED_1 = _sectors("is damaged in the first copy and was read from another, which is sound", "1", "0xd05000")
UNCHECKED_1 = _sectors("has no checksum that could be read, so it was not checked", "1", "0xd05000")
WRONG_1 = _sectors("fails its checksum in every copy there is: the bytes there are damaged or were changed outside the file system",
                   "1", "0xd05000")
LED = ("2 of the tree blocks that say what this file holds and where are damaged in every copy (logical address 0x1, 0x2): its "
       "size and contents can be wrong")


@pytest.mark.parametrize("words, marks", [
    (MENDED, ["second_copy_read"]), (UNCHECKED, ["sectors_unchecked"]), (WRONG, ["damage_passed"]),
    (MENDED_1, ["second_copy_read"]), (UNCHECKED_1, ["sectors_unchecked"]), (WRONG_1, ["damage_passed"]),
    (f"{MENDED}; {UNCHECKED}", ["second_copy_read", "sectors_unchecked"]),
    (f"{WRONG}; {MENDED}", ["damage_passed", "second_copy_read"]), (f"{LED}; {MENDED}", ["damage_passed", "second_copy_read"]),
    (MENDED + "; something else is wrong", ["damage_passed", "second_copy_read"]),
    (MENDED + " but not all", ["damage_passed"]), ("not " + UNCHECKED, ["damage_passed"]), ("", ["damage_passed"]),
    ("sectors of more than 9 files fail their checksum: whether this file has any is no longer known; read it again",
     ["damage_passed"])])
def test_only_cdexps_whole_sentence_of_a_sound_or_unchecked_sector_is_not_damage(words, marks):
    told = {"X-Cdexp-Damage-Passed": quote(words, safe=" (),:'")}
    assert srv._damage_passed(told) == dict.fromkeys(marks, True)


@pytest.mark.parametrize("tool, args", RECOVERY_READS)
async def test_contents_read_from_a_sound_copy_are_not_called_doubtful(call, monkeypatch, tool, args):
    _recovering(monkeypatch, {"X-Cdexp-Damage-Passed": quote(f"{MENDED}; {UNCHECKED}", safe=" (),:'")}, features=HAS)
    out = await call(tool, disk="pc", volume="1", **args)
    assert out["second_copy_read_note"] == srv.SECOND_COPY_NOTE and out["sectors_unchecked_note"] == srv.SECTORS_UNCHECKED_NOTE
    assert all(i["second_copy_read"] and i["sectors_unchecked"] for i in out.get("items", [out]))
    assert "damage_passed" not in str(out) and "0xd05000" not in str(out)


@pytest.mark.parametrize("tool, args", RECOVERY_READS)
async def test_the_bytes_the_hash_and_the_type_say_it(call, monkeypatch, tool, args):
    _recovering(monkeypatch, HEADER, features=HAS)
    out = await call(tool, disk="pc", volume="1", **args)
    assert out["damage_passed_note"] == srv.DAMAGE_PASSED_NOTE and "MFT record 41" not in str(out)
    assert [i["damage_passed"] for i in out.get("items", [out])] == [True] * len(args.get("paths") or args.get("items") or [1])
    _recovering(monkeypatch, {}, features=HAS)
    assert "damage_passed" not in str(await call(tool, disk="pc", volume="1", **args))


async def test_a_search_says_it(call, monkeypatch):
    ask = {"disk": "pc", "volume": "1", "path": "/a"}
    for pattern in ("ell", "zzz"):  # the damage can be why there is no match
        _recovering(monkeypatch, HEADER, features=HAS)
        out = await call("cdexp_search_file", **ask, pattern=pattern)
        assert out["damage_passed"] is True and out["damage_passed_note"] == srv.DAMAGE_PASSED_NOTE
    _recovering(monkeypatch, {}, features=HAS)
    assert "damage_passed" not in str(await call("cdexp_search_file", **ask, pattern="ell"))


async def test_a_file_among_those_searched_says_it(call, monkeypatch):
    async def found(*_a, **_k):
        return ([{"path": "/live", "ref": 1, "size": 5, "deleted": False, "kind": "file"}], False, True)

    for headers in (HEADER, {}):
        _recovering(monkeypatch, headers, features=HAS)
        monkeypatch.setattr(srv, "_select", found)
        out = await call("cdexp_search_files", disk="pc", volume="1", pattern="ell", name="*")
        assert out["files"][0].get("damage_passed") == (True if headers else None)
        assert (srv.DAMAGE_PASSED_NOTE in out.get("notes", [])) is bool(headers)


@pytest.mark.parametrize("has", [2, 1, 0])
async def test_the_room_kept_for_a_file_holds_its_mark_and_the_note(monkeypatch, has):
    _recovering(monkeypatch, HEADER, features=[HAS[:-1], HAS, (*HAS, srv.BTRFS_CONTENTS_FEATURE)][has])
    kept = []
    real = srv._size
    monkeypatch.setattr(srv, "_size", lambda value: kept.append(value) or real(value))
    await srv.cdexp_hash_files("pc", "1", ["/a", "/b"])
    page = next(v for v in kept if isinstance(v, dict) and v.get("note") == "x" * 200)
    assert page["items"][-1].get("damage_passed") == (True if has else None)
    assert page.get("damage_passed_note") == (srv.DAMAGE_PASSED_NOTE if has else None)
    for mark in ("second_copy_read", "sectors_unchecked", "later_damage_unknown"):
        assert page["items"][-1].get(mark) == (True if has == 2 else None)
        assert page.get(f"{mark}_note") == (srv.DAMAGE_NOTES[mark] if has == 2 else None)


async def test_a_file_searched_from_a_sound_copy_says_that_alone(call, monkeypatch):
    async def found(*_a, **_k):
        return ([{"path": "/live", "ref": 1, "size": 5, "deleted": False, "kind": "file"}], False, True)
    _recovering(monkeypatch, {"X-Cdexp-Damage-Passed": quote(MENDED, safe=" (),:'")}, features=HAS)
    monkeypatch.setattr(srv, "_select", found)
    out = await call("cdexp_search_files", disk="pc", volume="1", pattern="ell", name="*")
    assert out["files"][0]["second_copy_read"] is True and srv.SECOND_COPY_NOTE in out["notes"]
    assert srv.DAMAGE_PASSED_NOTE not in out["notes"]
    out = await call("cdexp_search_file", disk="pc", volume="1", path="/a", pattern="ell")
    assert out["second_copy_read_note"] == srv.SECOND_COPY_NOTE and "damage_passed" not in out


@pytest.mark.parametrize("tool, args", [("cdexp_hash_files", {"paths": ["/a"]}), ("cdexp_search_file", {"path": "/a", "pattern": "ell"}),
                                        ("cdexp_search_files", {"pattern": "ell", "name": "*"})])
async def test_damage_found_after_the_headers_went_is_asked_for(call, monkeypatch, tool, args):
    """cdexp reads 16 MiB before it sends the headers; what it finds later is in the entry alone, asked for again."""
    async def found(*_a, **_k):
        return ([{"path": "/a", "ref": 1, "size": 5, "deleted": False, "kind": "file"}], False, True)

    note, asked = [""], []

    async def get(*segments, params=None):
        asked.append(segments[-1])
        if isinstance(note[0], Exception):
            raise note[0]
        return {"size": 5, "entry_note": note[0]}, {}

    async def marks(words, header=None, ahead=4, features=(*HAS, srv.BTRFS_CONTENTS_FEATURE)):
        note[0] = words
        _recovering(monkeypatch, {"X-Cdexp-Damage-Passed": quote(header)} if header else {}, features=features)
        monkeypatch.setattr(srv.client, "get", get)
        monkeypatch.setattr(srv, "_select", found)
        monkeypatch.setattr(srv, "DAMAGE_READ_AHEAD", ahead)
        asked.clear()
        out = await call(tool, disk="pc", volume="1", **args)
        item = (out.get("items") or out.get("files") or [out])[0]
        assert "error" not in item
        return [m for m in srv.DAMAGE_NOTES if m in item]

    base = 1 if tool == "cdexp_hash_files" else 0  # its own question before the download
    assert await marks(WRONG) == ["damage_passed"] and asked.count("entry") == base + 1
    assert await marks(f"another thing; {MENDED}") == ["second_copy_read"]
    assert await marks(WRONG_1) == ["damage_passed"] and await marks(MENDED_1) == ["second_copy_read"]
    assert await marks(f"{WRONG}; {MENDED}", header=MENDED) == ["damage_passed", "second_copy_read"]  # more than the header said
    assert await marks("sectors of more than 9 files fail their checksum: whether this file has any is no longer known; read it again") \
        == ["damage_passed"]
    assert await marks("a link whose target could not be read") == [] == await marks(None)
    assert await marks("", header=MENDED) == ["second_copy_read"]  # kept
    assert await marks(WRONG, ahead=5) == [] and asked.count("entry") == base  # all of it was read before the headers
    assert await marks(WRONG, header=WRONG) == ["damage_passed"] and asked.count("entry") == base
    assert await marks(WRONG, features=HAS) == [] and asked.count("entry") == base
    if not base:  # the file was searched all the same
        for no in (srv.CdexpApiError(500, "internal", "no"), TimeoutError(), srv.ToolError("no")):
            assert await marks(no) == ["later_damage_unknown"]
            assert await marks(no, header=MENDED) == ["second_copy_read", "later_damage_unknown"]


async def test_only_the_files_contents_are_asked_about(monkeypatch):
    seen = []

    async def get(*segments, params=None):
        seen.append(params)
        return {"entry_note": WRONG}, {}
    _recovering(monkeypatch, {}, features=(*HAS, srv.BTRFS_CONTENTS_FEATURE))
    monkeypatch.setattr(srv.client, "get", get)
    for extra in ({"stream": "s"}, {"variant": "slack"}):
        await srv._damage_later(told := {}, 1 << 30, "pc", "1", {"path": "/a", **extra})
        assert not told and not seen
    await srv._damage_later(told := {}, 1 << 30, "pc", "1", {"path": "/a", "ref": 7, "deleted": True})
    assert seen == [{"path": "/a", "ref": 7, "deleted": "1"}] and srv._damage_passed(told) == {"damage_passed": True}


async def test_a_hash_whose_later_damage_could_not_be_asked_for_says_so(call, monkeypatch):
    answers = []

    async def get(*segments, params=None):
        if segments[-1] == "entry" and (answer := answers.pop(0)) != "fail":
            return answer, {}
        raise srv.CdexpApiError(500, "internal", "no")

    for second, marked in (("fail", True), ([], True), ({}, False), ({"entry_note": None}, False)):
        _recovering(monkeypatch, {}, features=(*HAS, srv.BTRFS_CONTENTS_FEATURE))
        monkeypatch.setattr(srv.client, "get", get)
        monkeypatch.setattr(srv, "DAMAGE_READ_AHEAD", 4)
        answers[:] = [{"size": 5}, second]
        out = await call("cdexp_hash_files", disk="pc", volume="1", paths=["/a"])
        item, = out["items"]
        assert item["sha256"] and item.get("later_damage_unknown") == (True if marked else None)
        assert out.get("later_damage_unknown_note") == (srv.LATER_DAMAGE_UNKNOWN_NOTE if marked else None)
