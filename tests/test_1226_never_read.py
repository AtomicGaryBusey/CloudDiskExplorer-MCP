"""cdexp 790f9f72 (never-read): a file partly on sectors the image's acquisition could not read says so, beside its bytes,
hash, type and matches."""

from __future__ import annotations

import subprocess
from urllib.parse import quote

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC, ToolFailed
from test_r1221 import RECOVERY_READS, _recovering

import clouddiskexplorer_mcp.server as srv

HAS = ("deleted-clusters-in-use", srv.SECOND_FAT_FEATURE, srv.NEVER_READ_FEATURE)
SAID = quote("512 of its 5000 bytes lie on sectors the acquisition could not read, so are not the evidence's: file bytes "
             "512-1023 at bytes 4096-4607 of SECRET.E01", safe=" (),:'")
HEADER = {"X-Cdexp-Never-Read": SAID}
COUNTED = {"bytes": 512}


@pytest.mark.parametrize("value, said", [
    (SAID, COUNTED), ("up to 4096 of the bytes read for it lie", {"bytes": 4096, "at_most": True}),
    ("not known without reading it: the image has sectors", {"bytes": None}), ("", {"bytes": None}),
    ("x 512 of its", {"bytes": None}), (None, None)])
def test_the_header_is_read_strictly_and_never_dropped(value, said):
    assert srv._never_read({} if value is None else {"X-Cdexp-NEVER-Read": value}) == ({"never_read": said} if said else {})


@pytest.mark.parametrize("text, past, said", [
    ("1 of the 513 bytes read lie: file bytes 512-512 at disk bytes 9-9", 512, None),  # only the byte not given
    ("9 of the 513 bytes read lie: file bytes 2-3 at disk bytes 7-8, file bytes 506-512 at disk bytes 9-15", 512, {"bytes": 8}),
    ("9 of the 513 bytes read lie: file bytes 504-512 at disk bytes 9-17", None, {"bytes": 9}),
    ("9 of the 513 bytes read lie: file bytes 503-511 at disk bytes 9-17", 512, {"bytes": 9}),
    ("1 of the 513 bytes read lie: file bytes 512-512 at disk bytes 9-9, and 3 more places", 512, None),
    ("up to 1 of the bytes read for it lie: disk bytes 512-512", 512, {"bytes": 1, "at_most": True}),
    ("9 of the bytes it is stored in lie: disk bytes 504-512", 512, {"bytes": 9}),
    ("not known", 512, {"bytes": None})])
def test_the_byte_read_to_see_whether_the_file_goes_on_is_not_counted(text, past, said):
    assert srv._never_read({"X-Cdexp-Never-Read": quote(text)}, past) == ({"never_read": said} if said else {})


@pytest.mark.parametrize("tool, args", RECOVERY_READS)
async def test_the_bytes_the_hash_and_the_type_say_it(call, monkeypatch, tool, args):
    _recovering(monkeypatch, HEADER, features=HAS)
    out = await call(tool, disk="pc", volume="1", **args)
    assert out["never_read_note"] == srv.NEVER_READ_NOTE and "SECRET" not in str(out)
    assert [i["never_read"] for i in out.get("items", [out])] == [COUNTED] * len(args.get("paths") or args.get("items") or [1])
    _recovering(monkeypatch, {}, features=HAS)
    assert "never_read" not in str(await call(tool, disk="pc", volume="1", **args))


@pytest.mark.parametrize("args", [{"max_bytes": 3}, {"max_bytes": 8, "tail": True}])
async def test_a_mark_that_ends_where_no_byte_was_left_out_is_kept(call, monkeypatch, args):
    """From byte 0 the mark is of the whole file, and a tail (here of 10 bytes, from byte 2) ends with the file."""
    end = args["max_bytes"]
    _recovering(monkeypatch, {"X-Cdexp-Never-Read": quote(f"1 of the 8 bytes read lie: file bytes {end}-{end} at disk bytes 9-9")},
                features=(*HAS, srv.DOWNLOAD_RANGE_FEATURE))

    async def get(*segments, params=None):
        return {"size": 10}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_read_file", disk="pc", volume="1", path="/a", **args)
    assert out["never_read"] == {"bytes": 1}


async def test_a_search_says_it(call, monkeypatch):
    ask = {"disk": "pc", "volume": "1", "path": "/a"}
    for pattern in ("ell", "zzz"):  # no match is what it matters for most
        _recovering(monkeypatch, HEADER, features=HAS)
        out = await call("cdexp_search_file", **ask, pattern=pattern)
        assert out["never_read"] == COUNTED and out["never_read_note"] == srv.NEVER_READ_NOTE
    _recovering(monkeypatch, {}, features=HAS)
    assert "never_read" not in str(await call("cdexp_search_file", **ask, pattern="ell"))


async def test_a_file_among_those_searched_says_it(call, monkeypatch):
    async def found(*_a, **_k):
        return ([{"path": "/live", "ref": 1, "size": 5, "deleted": False, "kind": "file"}], False, True)

    for headers in (HEADER, {}):
        _recovering(monkeypatch, headers, features=HAS)
        monkeypatch.setattr(srv, "_select", found)
        out = await call("cdexp_search_files", disk="pc", volume="1", pattern="ell", name="*")
        assert out["files"][0].get("never_read") == (COUNTED if headers else None)
        assert (srv.NEVER_READ_NOTE in out.get("notes", [])) is bool(headers)


async def test_a_page_of_hashes_leaves_room_for_the_notes(monkeypatch):
    _recovering(monkeypatch, {**HEADER, "X-Cdexp-Second-Fat": "999999999 999999999", "X-Cdexp-Recovery": "999999999 999999999"}, features=HAS)
    hashed = []
    real = srv._download_resumed
    monkeypatch.setattr(srv, "_download_resumed", lambda *a, **k: hashed.append(1) or real(*a, **k))
    full = set()
    for length in range(1, 600):
        hashed.clear()
        out = await srv.cdexp_hash_files("pc", "1", ["/" + "x" * length + f"{i:02}" for i in range(50)])
        assert len(hashed) == len(out["items"]), length  # none hashed and then given back
        full.add(len(out["items"]) == 50)
    assert full == {True, False}


async def test_the_room_kept_for_a_file_holds_its_marks_too(monkeypatch):
    most = "9" * 15
    _recovering(monkeypatch, {"X-Cdexp-Never-Read": f"up to {most} of the bytes", "X-Cdexp-Second-Fat": f"{most} {most}",
                              "X-Cdexp-Recovery": f"{most} {most}"}, features=HAS)
    kept = []
    real = srv._size
    monkeypatch.setattr(srv, "_size", lambda value: kept.append(value) or real(value))
    out = await srv.cdexp_hash_files("pc", "1", ["/a", "/b"])
    placeholder = next(v["items"][-1] for v in kept if isinstance(v, dict) and v.get("note") == "x" * 200)
    marks = ("recovery", "second_fat", "never_read")
    assert {k: placeholder.get(k) for k in marks} == {k: out["items"][1][k] for k in marks}
    assert real(placeholder) >= real(out["items"][1])


PLACES = "9 of its 10 bytes lie: file bytes 0-8 at bytes 512-520 of base disk.vmdk, disk bytes 7-9; the next note of it"


@pytest.mark.parametrize("hide", [True, False])
def test_an_image_files_name_is_hidden_in_a_blind_examination(monkeypatch, hide):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1" if hide else "0")
    monkeypatch.setattr(srv, "_scrubber", lambda _secrets: (None, {}))
    entry = srv._stat_never_read({"path": "/a", "never_read": [{"stream": "", "bytes": 9, "said": PLACES}]})
    said = entry["never_read"][0]["said"]
    assert said == (PLACES.replace("base disk.vmdk", srv.PARTS_HIDDEN) if hide else PLACES)


def test_an_empty_list_is_not_shown_as_all_read():
    assert srv._stat_never_read({"path": "/a", "never_read": []}) == {"path": "/a"}
    assert srv._stat_never_read({"path": "/a"}) == {"path": "/a"} and srv._stat_never_read(None) is None


async def test_a_missing_mark_is_not_called_a_proof(call):
    assert "acquisition_unread says whether this one does" in srv.NEVER_READ_NOTE
    assert "no proof of the contrary" in srv.NEVER_READ_NOTE and "cdexp_analysis_help kind hashset" in srv.NEVER_READ_NOTE
    text = str(await call("cdexp_analysis_help", kind="hashset"))
    for case in ("are not marked", "a solid 7z, a cab", "APFS", "MFT record, inode, FAT chain", "missing sectors, which are only counted"):
        assert case in text, case


def _unread(monkeypatch, answer, features=(srv.UNREAD_ROUTE_FEATURE,)):
    asked = []

    async def declared():
        return list(features)

    async def get(*segments, params=None):
        asked.append((segments, params))
        if isinstance(answer, Exception):
            raise answer
        return answer, {}

    monkeypatch.setattr(srv, "_features", declared)
    monkeypatch.setattr(srv.client, "get", get)
    return asked


@pytest.mark.parametrize("answer, said, words", [
    ({"known": False, "unread_bytes": None, "range_count": 0}, {"recorded": False}, "no record"),
    ({"known": True, "unread_bytes": 0, "range_count": 0}, {"recorded": True, "unread_bytes": 0, "range_count": 0}, "none"),
    ({"known": True, "unread_bytes": "1024", "range_count": 2}, {"recorded": True, "unread_bytes": 1024, "range_count": 2}, "some")])
async def test_a_disk_says_whether_its_image_records_what_was_not_read(monkeypatch, answer, said, words):
    asked = _unread(monkeypatch, answer)
    assert await srv._acquisition_unread("pc") == {"acquisition_unread": said,
                                                   "acquisition_unread_note": srv.ACQUISITION_NOTES[words]}
    assert asked == [(("disks", "pc", "unread"), {"offset": "0"})]  # the disk's, never a volume's


@pytest.mark.parametrize("answer", [
    {}, [], None, {"known": None}, {"known": 1, "unread_bytes": 0, "range_count": 0}, {"known": True, "unread_bytes": None, "range_count": 0},
    {"known": True, "unread_bytes": 5, "range_count": 0}, {"known": True, "unread_bytes": 0, "range_count": 1},
    {"known": True, "unread_bytes": 0, "range_count": None}, srv.CdexpApiError(500, "internal", "no"), TimeoutError()])
async def test_an_answer_not_to_be_relied_on_says_nothing(monkeypatch, answer):
    _unread(monkeypatch, answer)
    assert await srv._acquisition_unread("pc") == {}


async def test_a_cdexp_without_the_route_is_not_asked(monkeypatch):
    asked = _unread(monkeypatch, {"known": False}, features=())
    assert await srv._acquisition_unread("pc") == {} and not asked


@pytest.mark.parametrize("waiting", [None, {"seconds": 5}])
async def test_the_disk_is_not_asked_while_its_source_waits(call, monkeypatch, waiting):
    asked = []

    async def told(disk):
        asked.append(disk)
        return {"acquisition_unread": {"recorded": False}}

    async def get(*segments, params=None):
        return {"name": "pc", "size": 512, "volumes": [], **({"source_waiting": waiting} if waiting else {})}, {}

    monkeypatch.setattr(srv, "_acquisition_unread", told)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_disk_info", disk="pc")
    assert ("acquisition_unread" in out) is (waiting is None) and asked == ([] if waiting else ["pc"])


async def test_undetermined_needs_the_feature(call, monkeypatch):
    async def features():
        return ["diff-filters", srv.DIFF_FEATURE]

    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(ToolFailed, match="never-read"):
        await call("cdexp_run_analysis", disk="fat", volume="0", kind="diff",
                   options={"other_disk": "fat", "other_volume": "0", "only": ["undetermined"]})


async def test_a_real_image_with_a_sector_nobody_read(call, cdexp_env, tmp_path):
    """cdexp's own test image: an E01 whose error table names a sector of /DOCS/NOTES.TXT, and the same image whole."""
    if srv.NEVER_READ_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp does not say which files lie on sectors that were never read")
    make = ("import sys; from pathlib import Path; sys.path[:0] = [sys.argv[2]]; import test_never_read as t; "
            "whole = t.EWF / 'encase6-best.E01'; at = t.FLOPPY.index(bytes.fromhex(sys.argv[3])); "
            "t.with_errors(whole, Path(sys.argv[1]), [(at // 512 + 1, 1)])")
    whole = CDEXP_SRC / "tests" / "fixtures" / "ewf" / "encase6-best.E01"
    subprocess.run([str(CDEXP), "add", "wholeimage", str(whole)], env=cdexp_env, check=True, capture_output=True)
    where, path = {"disk": "wholeimage", "volume": "0"}, "/DOCS/NOTES.TXT"
    await call("cdexp_index_volume", **where, wait_seconds=60)
    start = await call("cdexp_read_file", **where, path=path, max_bytes=512, encoding="hex")
    assert "never_read" not in start
    image = tmp_path / "bad.E01"
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", make, str(image), str(CDEXP_SRC / "tests"), start["data"]],
                   env=cdexp_env, check=True, capture_output=True)
    subprocess.run([str(CDEXP), "add", "badimage", str(image)], env=cdexp_env, check=True, capture_output=True)
    bad = {"disk": "badimage", "volume": "0"}
    await call("cdexp_index_volume", **bad, wait_seconds=60)
    told = {disk: (await call("cdexp_disk_info", disk=disk)).get("acquisition_unread") for disk in ("badimage", "wholeimage", "fat")}
    assert told == {"badimage": {"recorded": True, "unread_bytes": 512, "range_count": 1},
                    "wholeimage": {"recorded": True, "unread_bytes": 0, "range_count": 0}, "fat": {"recorded": False}}
    hashed = await call("cdexp_hash_files", **bad, paths=[path])
    assert hashed["items"][0]["never_read"] == COUNTED and hashed["never_read_note"] == srv.NEVER_READ_NOTE
    assert (await call("cdexp_read_file", **bad, path=path, max_bytes=8))["never_read"] == COUNTED  # from 0: the whole file's
    assert "never_read" not in await call("cdexp_read_file", **bad, path=path, offset=12, max_bytes=500)  # to its edge
    assert (await call("cdexp_read_file", **bad, path=path, offset=500, max_bytes=20))["never_read"] == {"bytes": 8}
    assert (await call("cdexp_read_file", **bad, path=path, max_bytes=8, tail=True)).get("never_read") is None
    stat = (await call("cdexp_stat", **bad, path=path))["entry"]["never_read"]
    assert [s["bytes"] for s in stat] == [512] and "file bytes 512-1023" in stat[0]["said"]
    assert "never_read" not in (await call("cdexp_stat", **where, path=path))["entry"]
    job = await call("cdexp_run_analysis", **bad, kind="diff", wait_seconds=60, options={
        "other_disk": "wholeimage", "other_volume": "0", "hash": True, "only": ["undetermined"]})
    page = await call("cdexp_job_results", job_id=job["job"]["id"] if "job" in job else job["id"])
    assert [(r["change"], r["path"]) for r in page["rows"]] == [("undetermined", path)]
    assert page["summary"]["never_read"] == 1
