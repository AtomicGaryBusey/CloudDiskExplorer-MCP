"""Backlog 2026-11-12, small items: lnk all's cost gate (item 7), the raw read again's past-end test by cdexp's code
and size (item 16), and the doubt and cost note while cdexp waits out an outage of a disk's source (item 21)."""
from __future__ import annotations

import pytest
from conftest import ToolFailed, cost_token
from test_layout_wait import CACHED, SKIPPED, _cdexp
from test_tools import DISK_CUT, _found, _scripted_disk, _search_bytes

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_cost_tokens", "_job_options", "_file_seconds",
                 "_search_pace", "_probed_pace", "_prefetch_pace"):
        monkeypatch.setattr(srv, name, {})


# -- item 7: lnk all --------------------------------------------------------------------------------------------------

def _lnk(monkeypatch, count, place="remote"):
    async def files(disk, volume):
        return count

    async def where(disk):
        return place

    monkeypatch.setattr(srv, "_lnk_files", files)
    monkeypatch.setattr(srv, "_disk_place", where)


def test_the_threshold_is_what_a_refused_prefetch_takes_at_least():
    assert srv.LNK_ALL_LONG == srv.PREFETCH_MANY * srv.PREFETCH_FILE_SECONDS == 450
    assert srv.SEARCH_FILE_SECONDS == 1.2  # the estimate's default: 375 files is the last one that starts


@pytest.mark.parametrize("count, place, refused", [
    (376, "remote", True), (375, "remote", False), (376, None, True), (5000, "local", False), (None, "remote", False),
    (0, "remote", False)])
async def test_lnk_all_is_refused_only_past_the_threshold_on_a_source_not_known_local(monkeypatch, count, place,
                                                                                       refused):
    _lnk(monkeypatch, count, place)
    out = await srv._too_costly("pc", "1", "lnk", {"all": True})
    assert (out is not None) is refused
    if refused:
        assert out == srv.LNK_ALL_REFUSED.format(
            count=count, rate="1.2 s", pace="typical over a network, an E01 or a cloud disk; it varies with the "
            "source's pace", when=srv._minutes(count * 1.2 / 60))
        assert f"lists {count} of them" in out and "8 minutes" in out


@pytest.mark.parametrize("options, volume", [({}, "1"), ({"all": False}, "1"), ({"path": "/Users"}, "1"),
                                             ({"all": True}, "")])
async def test_lnk_without_all_or_volume_is_never_refused(monkeypatch, options, volume):
    _lnk(monkeypatch, 100000)
    assert await srv._too_costly("pc", volume, "lnk", options) is None


async def test_lnk_all_uses_the_time_a_file_search_files_measured_on_the_volume(monkeypatch):
    _lnk(monkeypatch, 300)
    srv._file_seconds[("pc", "1")] = 2.0  # 600 s: refused, though 300 files at the default would start
    out = await srv._too_costly("pc", "1", "lnk", {"all": True})
    assert "at 2.0 s a file (measured on this volume by an earlier search_files here)" in out
    assert "10 minutes" in out
    srv._file_seconds[("pc", "1")] = 0.05  # 5000 files in 250 s: starts
    _lnk(monkeypatch, 5000)
    assert await srv._too_costly("pc", "1", "lnk", {"all": True}) is None
    _lnk(monkeypatch, 10000)  # 500 s
    assert "at under 0.1 s a file (measured" in await srv._too_costly("pc", "1", "lnk", {"all": True})
    srv._file_seconds[("pc", "2")] = 0.05  # another volume's time is not this one's
    del srv._file_seconds[("pc", "1")]
    _lnk(monkeypatch, 400)
    assert "1.2 s a file (typical" in await srv._too_costly("pc", "1", "lnk", {"all": True})


async def test_lnk_files_counts_live_and_deleted_lnk_files_anywhere(monkeypatch):
    asked = []

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *args, **kw):
        asked.append((disk, volume, pattern, deleted, under, kind, exclude))
        return [{"path": f"/a/{i}.lnk"} for i in range(7)], False, True

    async def server_side(disk, volume):
        return True

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_find_filters_server_side", server_side)
    assert await srv._lnk_files("pc", "1") == 7
    assert asked == [("pc", "1", "*.lnk", "include", "", ["file"], "")]

    async def older(disk, volume):
        return False

    monkeypatch.setattr(srv, "_find_filters_server_side", older)
    assert await srv._lnk_files("pc", "1") is None  # an older cdexp's find: its limit before the filters

    async def failing(*args, **kw):
        raise CdexpApiError(409, "not_indexed", "no index")

    monkeypatch.setattr(srv, "_find_filters_server_side", server_side)
    monkeypatch.setattr(srv, "_select", failing)
    assert await srv._lnk_files("pc", "1") is None


async def test_lnk_all_is_refused_with_a_token_and_starts_with_it(call, monkeypatch):
    _lnk(monkeypatch, 900)
    started = []

    async def post(*segments, body=None):
        started.append(body)
        return {"job": {"id": "995", "kind": "analysis", "status": "running", "analysis": "lnk"}}

    async def require(feature, since="ff8be84"):
        return None

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_require", require)
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="lnk", options={"all": True})
    assert "lnk with all reads every .lnk" in str(failed.value) and not started
    await call("cdexp_run_analysis", disk="pc", volume="1", kind="lnk", options={"all": True},
               confirm_cost=cost_token(str(failed.value)))
    assert started == [{"all": True}]


# -- item 16: the read again's past-end test ----------------------------------------------------------------------------

def _declares(monkeypatch, declared):
    async def has(feature):
        return declared and feature == srv.RAW_PAST_END_FEATURE

    monkeypatch.setattr(srv, "_declared", has)


@pytest.mark.parametrize("code, message, extra, at, declared, end", [
    ("past_end", "the disk has 10 bytes; offset 10 is past its end", {"size": 10}, 10, True, True),
    ("past_end", "x", {"size": "10"}, 10, True, True),  # a decimal string, as cdexp sends integers above 2^53
    ("past_end", "the disk has 9 bytes; offset 10 is past its end", {"size": 9}, 10, True, False),  # this server's bug
    ("past_end", "the disk has 10 bytes", {}, 10, True, False),  # no size: not shown to be the end
    ("past_end", "x", {"size": True}, 1, True, False),
    ("past_end", "x", {"size": "1e1"}, 10, True, False),
    ("bad_request", "the disk has 10 bytes; offset 10 is past its end", {}, 10, True, False),
    ("bad_request", "the disk has 10 bytes; offset 10 is past its end", {"size": 10}, 10, True, False),
    ("read_failed", "past its end", {"size": 10}, 10, True, False),
    ("past_end", "x", {}, 10, False, True),
    # Features not read (an /api/info that failed): a past_end carrying its size is still held to it.
    ("past_end", "the disk has 9 bytes; offset 10 is past its end", {"size": 9}, 10, False, False),
    ("past_end", "x", {"size": "10"}, 10, False, True),
    ("bad_request", "the disk has 10 bytes; offset 10 is past its end", {"size": 10}, 10, False, True),  # older text
    ("bad_request", "the disk has 10 bytes; offset 10 is past its end", {}, 10, False, True),
    ("bad_request", "length must be at most 1 bytes", {}, 10, False, False),
    ("read_failed", "past its end", {}, 10, False, False),
])
async def test_past_end_by_code_and_size_where_declared(monkeypatch, code, message, extra, at, declared, end):
    _declares(monkeypatch, declared)
    assert await srv._past_end(CdexpApiError(400, code, message, extra), at) is end


async def test_a_read_again_refused_past_the_size_is_a_read_error_not_the_end(monkeypatch):
    _declares(monkeypatch, True)
    # 304 bytes arrive, then a reset; cdexp refuses the read again at 304 as past an end it puts at 300.
    asked = _scripted_disk(monkeypatch, DISK_CUT, 16, [19, (400, "past_end", "offset 304 is past its end",
                                                            {"size": 300})])
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["stopped"] == "read_error" and out["read_error"] == "past_end" and not out["reached_end"]
    assert len(asked) == 2 and out["read_retries"] == 1  # not read again: it would be refused the same way
    assert _found(out) == [(285, "utf-8")]
    # The size equal to the offset read again: the cut stream had served the disk whole.
    asked = _ending(monkeypatch, len(DISK_CUT))
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["reached_end"] and out["stopped"] is None and _found(out) == [(285, "utf-8"), (341, "utf-8")]
    assert len(asked) == 2 and asked[1][0] == len(DISK_CUT)
    # cdexp's old refusal (bad_request, the text) is no longer the end where the feature is declared.
    _ending(monkeypatch, len(DISK_CUT), old=True)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["stopped"] == "read_error" and out["read_error"] == "bad_request"


def _ending(monkeypatch, size, old=False):
    """cdexp 9e0c596's raw stream from DISK_CUT: every byte, then a reset; a read at or past the end is 400 past_end
    with the size (with old, an older cdexp's bad_request naming the end in its text only)."""
    asked: list = []

    async def raw(_disk, _volume, offset, length):
        asked.append((offset, length))
        if offset >= len(DISK_CUT) and length:
            message = f"the disk has {size} bytes; offset {offset} is past its end"
            if old:
                raise CdexpApiError(400, "bad_request", message)
            raise CdexpApiError(400, "past_end", message, {"size": size})
        data = DISK_CUT[offset:offset + length]
        for i in range(0, len(data), 16):
            yield data[i:i + 16]
        raise CdexpApiError(0, "read_failed", "the download was cut off (ReadError)")

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    return asked


async def test_without_the_feature_the_text_still_ends_a_read_again(monkeypatch):
    _declares(monkeypatch, False)
    for old in (True, False):  # an older cdexp's text, or the code (a cdexp declaring no features)
        _ending(monkeypatch, len(DISK_CUT), old=old)
        out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
        assert out["reached_end"] and out["stopped"] is None and out["read_retries"] == 1


# -- item 21: while the source waits ------------------------------------------------------------------------------------

async def test_etc_note_says_the_source_waits_while_the_layout_is_skipped(monkeypatch):
    asked = _cdexp(monkeypatch, SKIPPED, ["volume-metadata"], {"metadata": {"fs_type": "ext"}})
    assert await srv._etc_doubt("pc", "1") == {"etc_note": srv.ETC_WAITING_NOTE}
    assert not [s for s in asked if len(s) > 2 and s[2] == "volumes"]  # no volume route, which would wait
    asked = _cdexp(monkeypatch, CACHED)  # a cached layout: the file system is known, and NTFS has no /etc to doubt
    assert await srv._etc_doubt("pc", "1") == {}
    assert asked.count(("disks", "pc")) == 1  # the layout is asked about again only where the file system is unknown
    _cdexp(monkeypatch, {"name": "pc", "volumes": []})  # not listed, and no outage: nothing known, nothing said
    assert await srv._etc_doubt("pc", "1") == {}


async def test_accounts_with_none_found_say_the_source_waits(monkeypatch):
    async def findings(*args, **kw):
        return {"found": []}

    _cdexp(monkeypatch, SKIPPED)
    monkeypatch.setattr(srv, "_windows_findings", findings)
    accounts = await srv.cdexp_accounts(disk="pc", volume="1")
    assert accounts["etc_note"] == srv.ETC_WAITING_NOTE


async def test_exif_confirmed_while_the_source_waits_carries_its_cost_note(monkeypatch):
    _cdexp(monkeypatch, SKIPPED)
    refused = await srv._too_costly("pc", "1", "exif", {})
    assert refused == srv.COST_WAITING["exif"]
    assert await srv._cost_note("pc", "1", "exif", {}) == srv.COST_NOTES["exif"]
    assert await srv._cost_note("pc", "1", "exif", {"path": "/Users/a/Pictures"}) is None  # narrow: none
    _cdexp(monkeypatch, {"name": "pc", "volumes": []})  # size not known, no outage: none, as before
    assert await srv._cost_note("pc", "1", "exif", {}) is None
    _cdexp(monkeypatch, {**CACHED, "volumes": [{"label": "1", "size": 1 << 30}]})  # small: none
    assert await srv._cost_note("pc", "1", "exif", {}) is None
    _cdexp(monkeypatch, CACHED)  # large, cached while waiting: the note, as before
    assert await srv._cost_note("pc", "1", "exif", {}) == srv.COST_NOTES["exif"]
