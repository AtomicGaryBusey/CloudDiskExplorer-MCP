"""Fixes from eval round 24: search_index_note on the results page, index builds that could not read a directory,
where's any, confirm_cost as a token, a bare count_only 0 explained, and kinds explorer and sticky-notes."""
from __future__ import annotations

import asyncio
import json
import re
import time
import types

import pytest
from conftest import ToolFailed, cost_token

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(srv, "_saved_sources", None)
    monkeypatch.setattr(srv, "_index_jobs", {})
    monkeypatch.setattr(srv, "_incomplete", {})
    monkeypatch.setattr(srv, "_index_newest", {})
    monkeypatch.setattr(srv, "_index_followers", {})
    monkeypatch.setattr(srv, "_cost_tokens", {})
    monkeypatch.setattr(srv, "_search_pace", {})


def _features(monkeypatch, features: list[str]) -> None:
    async def feats():
        return features

    monkeypatch.setattr(srv, "_features", feats)


def _job(monkeypatch, rows: list[dict], analysis: str, features: list[str] | None = None):
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": analysis, "total": len(rows), "offset": at,
                "columns": [{"key": k, "label": k} for k in (list(rows[0]) if rows else [])],
                "rows": rows[at:at + limit], "summary": {"notes": ["a note"], "lines": 1}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, features or [])


# -- 1: search_index_note on the page the agent reads ----------------------------------------------------------------

MAIL = [{"store": "/Users/a/AppData/Local/Microsoft/Outlook/a@b.ost", "subject": f"s{i}", "from": "x"} for i in range(3)]


async def test_a_mail_results_page_with_an_outlook_store_points_at_the_search_index(call, monkeypatch):
    _job(monkeypatch, MAIL, "mail", ["search-index"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["search_index_note"] == srv.SEARCH_INDEX_MAIL_NOTE
    out = await call("cdexp_job_results", job_id="1-1", where={"subject": "s"}, columns=["subject"])
    # The store column left out still counts; round r1214: given whole above, so this where's first page names it.
    assert "search_index_note" in out["notes_given_on_job"]
    assert "search_index_note" not in await call("cdexp_job_results", job_id="1-1", offset=1)
    _job(monkeypatch, MAIL, "mail", [])
    assert "search_index_note" not in await call("cdexp_job_results", job_id="1-1")
    _job(monkeypatch, [{"store": "/home/a/.thunderbird/x/Mail/Inbox", "subject": "s"}], "mail", ["search-index"])
    assert "search_index_note" not in await call("cdexp_job_results", job_id="1-1")


# -- 2: an index build that could not read a directory --------------------------------------------------------------

def _index_jobs(monkeypatch, states: list[dict]) -> None:
    """GET /api/jobs answers with the next state each time (the last one from then on)."""
    async def generation():
        return 1

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [states.pop(0) if len(states) > 1 else states[0]], {}
        if segments[-1] == "ls":
            return [], {}
        if segments[:2] == ("disks", "usb"):
            return {"volumes": [{"label": "0", "fs_type": "exfat"}]}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv.client, "get", get)


def _state(status: str, message: str, number: int = 4, finished: float | None = None) -> dict:
    return {"id": number, "kind": "index", "status": status, "message": message, "disk": "usb", "volume": "0",
            "title": "Index usb / 0", "started": 100.0, "finished": finished}


TIMEOUT = "unreadable directory /NGDC things: request to (source hidden) failed: did not answer in time"


async def test_an_index_that_could_not_read_a_directory_is_incomplete_and_says_so_where_it_is_read(call, monkeypatch):
    _features(monkeypatch, [])
    _index_jobs(monkeypatch, [_state("running", TIMEOUT), _state("running", "  indexed 120 entries"),
                              _state("done", "Indexed in 186.9s (139 names)", finished=300.0)])
    running = await call("cdexp_job_status", job_id="1-4")
    assert running["incomplete"] and running["unreadable_paths"] == ["/NGDC things"]
    await call("cdexp_job_status", job_id="1-4")
    done = await call("cdexp_job_status", job_id="1-4")
    assert done["status"] == "done" and done["incomplete"] and done["unreadable_dirs"] == 1
    assert done["incomplete_note"] == srv.INDEX_INCOMPLETE_NOTE and "_untrusted" in done
    assert done["seen_note"] == srv.INDEX_SEEN_NOTE  # an older cdexp: seen in its messages only
    # Review: no version claim (cdexp 9f48f6e counts no HFS+ or APFS directory in unreadable_dirs).
    assert not re.search(r"[0-9a-f]{7}", srv.INDEX_SEEN_NOTE) and "missing from the index" in srv.INDEX_SEEN_NOTE
    for words in ("rebuild: true", "removed", "empty"):
        assert words in srv.INDEX_INCOMPLETE_NOTE
    # ls of that folder, of another, and find, while that index is current
    listed = await call("cdexp_ls", disk="usb", volume="0", path="/NGDC things/")
    assert listed["index_warning"] == srv.INDEX_WARNING and listed["not_read"] and listed["index_job"] == "1-4"
    other = await call("cdexp_ls", disk="usb", volume="0", path="/other")
    assert other["unreadable_dirs"] == 1 and "not_read" not in other

    async def select(*args, **kwargs):
        return [{"path": "/a.txt", "kind": "file"}], False, True

    monkeypatch.setattr(srv, "_select", select)
    assert (await call("cdexp_find", disk="usb", volume="0", pattern="*.txt"))["index_warning"] == srv.INDEX_WARNING
    assert "index_warning" not in await call("cdexp_find", disk="usb", volume="1", pattern="*.txt")
    # An earlier clean build listed later changes nothing; a clean rebuild since does.
    _index_jobs(monkeypatch, [_state("done", "Indexed in 9s (100 names)", number=2, finished=50.0)])
    await call("cdexp_list_jobs")
    assert "index_warning" in await call("cdexp_ls", disk="usb", volume="0", path="/")
    _index_jobs(monkeypatch, [_state("done", "Indexed in 190s (146 names)", number=7, finished=900.0)])
    rebuilt = await call("cdexp_list_jobs")
    assert "incomplete" not in rebuilt["jobs"][0]
    assert "index_warning" not in await call("cdexp_ls", disk="usb", volume="0", path="/")


async def test_cdexps_count_of_unreadable_directories_is_kept(call, monkeypatch):
    _index_jobs(monkeypatch, [_state("running", "indexed 139 entries (3 unreadable directories)"),
                              _state("done", "Indexed in 1s (139 names)", finished=1.0)])
    await call("cdexp_job_status", job_id="1-4")
    done = await call("cdexp_job_status", job_id="1-4")
    assert done["unreadable_dirs"] == 3 and done["unreadable_paths"] == []
    _index_jobs(monkeypatch, [_state("running", "indexed 139 entries (0 unreadable directories)", number=5)])
    assert "incomplete" not in await call("cdexp_job_status", job_id="1-5")


def _hidden_source(monkeypatch) -> None:
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"usb": "https://h.example.org/a/stick-0716.E01"})


async def test_cdexp_9f48f6e_fields_are_the_signal(call, monkeypatch):
    # cdexp 9f48f6e: done, with incomplete, unreadable_dirs and unreadable_paths (the first 20); "with gaps".
    _hidden_source(monkeypatch)
    _index_jobs(monkeypatch, [{**_state("done", "Indexed in 190s (139 names, 25 unreadable directories), with gaps: "
                                                "25 directories could not be read (e.g. /NGDC things), so what they "
                                                "hold is missing; index again to try them again", finished=5.0),
                               "incomplete": True, "unreadable_dirs": 25,
                               "unreadable_paths": ["/NGDC things", "/x\x1b[31m", "/stick-0716.E01 copy"]}])
    done = await call("cdexp_job_status", job_id="1-4")
    assert done["incomplete"] is True and done["unreadable_dirs"] == 25 and "seen_note" not in done
    assert done["unreadable_paths"][:2] == ["/NGDC things", "/x\\x1b[31m"]  # control characters escaped
    assert "stick-0716" not in json.dumps(done)  # scrubbed: a path can quote the source's name
    assert srv._incomplete[("usb", "0")]["unreadable_dirs"] == 25
    # An index built before 9f48f6e: the count, no paths.
    _index_jobs(monkeypatch, [{**_state("done", "Indexed in 1s (9 names, 2 unreadable directories), with gaps: 2 "
                                                "directories could not be read (e.g. ?)", number=6, finished=9.0),
                               "incomplete": True, "unreadable_dirs": 2, "unreadable_paths": []}])
    old = await call("cdexp_job_status", job_id="1-6")
    assert old["unreadable_dirs"] == 2 and old["unreadable_paths"] == [] and old["incomplete_note"]


async def test_ls_of_a_directory_the_index_could_not_read_gives_cdexps_note_scrubbed(call, monkeypatch):
    _hidden_source(monkeypatch)
    note = ("this directory could not be read when the index was built (request to https://h.example.org/a/"
            "stick-0716.E01 failed: did not answer in time): what it holds is missing from the index, not absent "
            "from the volume; index the volume again to try it again")

    async def get(*segments, params=None):
        assert segments[-1] == "ls"
        return [], {"X-Cdexp-Note": srv.quote(note)}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_ls", disk="usb", volume="0", path="/NGDC things")
    assert out["not_read"] is True and srv.UNREAD_NOTE_WORDS in out["note"] and "_untrusted" in out
    assert "h.example.org" not in out["note"] and "stick-0716" not in out["note"]


async def test_a_path_under_an_unread_directory_says_so_in_its_error(call, monkeypatch):
    message = ("not found: /NGDC things/a.pdf (/NGDC things could not be read when the index was built (timed out): "
               "what it holds is missing from the index, not absent from the volume; index the volume again to try "
               "it again)")

    async def get(*segments, params=None):
        raise srv.CdexpApiError(404, "not_found", message)

    monkeypatch.setattr(srv.client, "get", get)
    with pytest.raises(ToolFailed, match=re.escape(srv.UNREAD_NOTE_WORDS)):
        await call("cdexp_stat", disk="usb", volume="0", path="/NGDC things/a.pdf")


async def test_a_diff_that_left_unread_directories_out_says_so(call, monkeypatch):
    rows = [{"change": "removed", "path": "/old.txt"}]
    summary = {"notes": ["warning: 1 directories could not be read when an index was built (/NGDC things): the 4 "
                         "entries under them are not compared"], "not_compared": 4,
               "unread_directories": {"/NGDC things": ["A"]}}

    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        return {"analysis": "diff", "total": 1, "offset": 0, "columns": [{"key": "change"}, {"key": "path"}],
                "rows": rows, "summary": summary}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["summary"]["not_compared"] == 4 and out["summary"]["unread_directories"] == {"/NGDC things": ["A"]}
    assert out["not_compared_note"] == srv.DIFF_UNREAD_NOTE and "rebuild: true" in srv.DIFF_UNREAD_NOTE
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    # past offset 0 too: given whole, or (round r1215, item 2) named in notes_given_on_job
    assert later["summary"]["not_compared"] == 4 and (later.get("not_compared_note")
                                                      or "not_compared_note" in later["notes_given_on_job"])
    summary = {"notes": [], "not_compared": 0}
    assert "not_compared_note" not in await call("cdexp_job_results", job_id="1-1")
    finished = await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "diff",
                                    "result": {"rows": 1}})
    assert "not_compared_note" not in finished
    summary = {"notes": [], "not_compared": 3}
    finished = await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "diff",
                                    "result": {"rows": 1}})
    assert finished["not_compared_note"] == srv.DIFF_UNREAD_NOTE


def test_the_names_hint_reads_a_message_with_gaps():
    assert srv._INDEXED_NAMES.search("Indexed in 1.2s (12 names)")[1] == "12"
    assert srv._INDEXED_NAMES.search("Indexed in 1s (12 names, 2 unreadable directories), with gaps: 2 ...")[1] == "12"


async def test_a_running_index_is_followed_without_a_wait(call, monkeypatch):
    states = [_state("running", "starting"), _state("running", TIMEOUT), _state("running", "indexed 130 entries"),
              _state("done", "Indexed in 2s (139 names)", finished=2.0)]
    _index_jobs(monkeypatch, states)

    async def post(*segments, body=None):
        return {"job": _state("running", "starting")}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "INDEX_FOLLOW_POLL", 0.01)
    monkeypatch.setattr(srv.client, "server", _Cdexp(True, 1))
    # Directly: a call through the client ends its session, whose lifespan cancels the followers.
    await srv.cdexp_index_volume(disk="usb", volume="0")
    for _ in range(200):
        if not srv._index_followers:
            break
        await asyncio.sleep(0.01)
    assert srv._incomplete[("usb", "0")]["paths"] == ["/NGDC things"]


async def test_a_diff_of_a_volume_with_an_incomplete_index_warns(call, monkeypatch):
    srv._incomplete[("usb", "0")] = {"index_job": "1-4", "unreadable_dirs": 1, "paths": ["/x"], "finished": 1}

    async def post(*segments, body=None):
        return {"job": {"id": 9, "kind": "analysis", "status": "running", "analysis": "diff"}}

    async def names():
        return {"usb", "usb2"}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_saved_names", names)
    _features(monkeypatch, [])
    out = await call("cdexp_run_analysis", disk="usb2", volume="0", kind="diff",
                     options={"other_disk": "usb", "other_volume": "0"})
    assert set(out["index_warning"]) == {"b"} and out["index_warning"]["b"]["index_warning"] == srv.INDEX_WARNING


# -- 3: where any, and contains of several values on a list cell ------------------------------------------------------

ROWS = [{"n": 0, "url": "https://mail.example.com/x", "reasons": ["FILE_CREATE", "CLOSE"]},
        {"n": 1, "url": "https://drive.example.com/y", "reasons": ["RENAME_NEW_NAME"]},
        {"n": 2, "url": "https://news.example.com/", "reasons": None}]


@pytest.mark.parametrize("where, matched", [
    ({"url": {"any": ["MAIL", "drive"]}}, [0, 1]),
    ({"url": {"any": "news"}}, [2]),
    ({"reasons": {"any": ["rename", "nothing"]}}, [1]),  # inside one element, ignoring case
    ({"reasons": {"any": ["create\", \"close"]}}, []),  # never across elements (a list's JSON text)
    ({"url": {"any": ["mail"], "not": "x"}}, []),
])
async def test_any_matches_a_cell_containing_one_of_the_texts(call, monkeypatch, where, matched):
    _job(monkeypatch, ROWS, "journal")
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert [r["n"] for r in out["rows"]] == matched


async def test_contains_of_several_values_on_a_list_cell_says_it_means_all(call, monkeypatch):
    _job(monkeypatch, ROWS, "journal")
    out = await call("cdexp_job_results", job_id="1-1", where={"reasons": {"contains": ["FILE_CREATE", "RENAME_NEW_NAME"]}})
    assert out["matched"] == 0 and out["where_contains_all_columns"] == ["reasons"]
    assert out["where_contains_all_note"] == srv.WHERE_CONTAINS_ALL_NOTE and '"any"' in srv.WHERE_CONTAINS_ALL_NOTE
    for where in ({"reasons": {"contains": ["FILE_CREATE", "CLOSE"]}}, {"reasons": {"contains": "FILE_DELETE"}}):
        assert "where_contains_all_note" not in await call("cdexp_job_results", job_id="1-1", where=where)


@pytest.mark.parametrize("test, message", [
    ({"any": []}, "`any` needs 1 to 100 values"),
    ({"any": [""]}, "`any` takes texts of 1 to 1024 characters"),
    ({"any": 5}, "`any` takes text of 1 to 1024 characters"),
    ({"any": "x", "exists": False}, "exists: false matches null cells only"),
])
async def test_any_is_checked(call, monkeypatch, test, message):
    _job(monkeypatch, ROWS, "journal")
    with pytest.raises(ToolFailed, match=re.escape(message)):
        await call("cdexp_job_results", job_id="1-1", where={"url": test})


# -- 5: count_only's bare 0 (round 24, HC #36) -----------------------------------------------------------------------

SENDERS = [{"from": '"Devils Advocate" <devils@example.com>', "to": "x"}, {"from": "Screamingwitch <w@example.com>",
                                                                          "to": "y"}]


async def test_an_in_whose_values_are_in_no_cell_says_so_with_count_only(call, monkeypatch):
    # The transcript's call: no value was inside any from cell, so no where_inside_values could fire; matched 0 alone.
    _job(monkeypatch, SENDERS, "mail")
    out = await call("cdexp_job_results", job_id="1-1", where={"from": {"in": ["whoknowsme", "Mr Evil"]}},
                     count_only=True)
    assert out["matched"] == 0 and out["where_absent_columns"] == ["from"]
    assert out["where_absent_note"] == srv.WHERE_ABSENT_NOTE and "where_note" not in out
    # A value inside a cell gets where_inside_values instead; numbers and a matching test get neither.
    out = await call("cdexp_job_results", job_id="1-1", where={"from": {"in": ["witch", "nobody"]}}, count_only=True)
    assert out["where_inside_values"] == {"from": ["witch"]} and "where_absent_columns" not in out
    for where in ({"from": {"in": [7]}}, {"to": {"eq": "x"}}):
        assert "where_absent_columns" not in await call("cdexp_job_results", job_id="1-1", where=where,
                                                        count_only=True)


# -- 4: confirm_cost is a token ------------------------------------------------------------------------------------

def _sized(monkeypatch, size: int, data: bytes = b"xx hello xx"):
    async def range_size(_disk, _volume, _offset, _deadline=None):
        return size

    async def raw(_disk, _volume, offset, length):
        # Past its few bytes, the disk of this size goes on: at least the byte read before start (the search's history,
        # backlog 2026-11-12) comes, so a start inside it is not taken for one past its end.
        yield data[offset:offset + length] or bytes(min(1, length))

    async def start(_disk, _volume):
        return None

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv, "_raw_chunks", raw)
    monkeypatch.setattr(srv, "_volume_start", start)


async def _search(**kw):
    args = dict(disk="d", pattern="hello", start=0, length=None, volume="", regex=False, multiline=True,
                dotall=False, case_sensitive=False, encodings=["utf-8"], resume=None, max_matches=50, context=0,
                max_seconds=600, align=1, count_only=False, owners=None, recovered=None)
    return await srv.cdexp_search_bytes(**{**args, **kw})


async def test_a_large_search_is_confirmed_only_by_its_token(monkeypatch):
    # Round 24: confirm_cost: true and max_seconds 600 on the first call; 32.8 GB at 0.93 MB/s, 1.7% covered.
    _sized(monkeypatch, 32_800_000_000)
    with pytest.raises(srv.ToolError) as refused:
        await _search(confirm_cost=True)
    text = str(refused.value)
    assert "true is not enough" in text and "with max_seconds 600, would cover about 8.7% of the range" in text
    assert "The rest of the disk from start, 32800000000 bytes, takes about 219 minutes" in text
    token = cost_token(text)
    assert re.fullmatch(srv.COST_TOKEN_PATTERN, token)
    assert (await _search(confirm_cost=token))["matches"][0]["offset"] == 3
    # A chain from next_start on, within the disk, takes the same token; another disk or a range before start do not.
    assert (await _search(confirm_cost=token, start=8 << 30))["bytes_scanned"] == 0
    with pytest.raises(srv.ToolError, match="not for this call"):
        await _search(confirm_cost=token, disk="other")
    with pytest.raises(srv.ToolError, match="not for this call"):
        await _search(confirm_cost=cost_token(str((await _refusal(start=1 << 30)).value)), start=0)


async def _refusal(**kw):
    with pytest.raises(srv.ToolError) as refused:
        await _search(**kw)
    return refused


async def test_the_estimate_uses_this_disks_measured_pace(monkeypatch):
    _sized(monkeypatch, 32_800_000_000)
    srv._search_pace[("d", "")] = 930_000.0
    text = str((await _refusal(max_seconds=600)).value)
    assert "0.93 MB/s, the pace measured on this disk" in text and "about 3.2% of the range" in text
    assert "takes about 588 minutes" in text  # 32.8 GB at 0.93 MB/s: the 4.9 hours round 24 met only after 600 s
    assert "about 2.5 MB/s" in str((await _refusal(disk="e")).value)


async def test_a_long_enough_search_records_its_pace(monkeypatch):
    _sized(monkeypatch, 64 << 20, b"x" * (64 << 20))  # data: a zero range keeps no pace (complete-lists, item 3)
    clock = iter(range(0, 1000, 5))
    # srv's own clock alone: time.monotonic is the event loop's clock too, and a jump of it ends every connection being made.
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(**{**vars(time), "monotonic": lambda: float(next(clock))}))
    await _search()
    assert srv._search_pace[("d", "")] > 0


async def test_a_slow_analysis_is_confirmed_only_by_its_token_for_those_options(call, monkeypatch):
    started = []

    async def post(*segments, body=None):
        started.append(body)
        return {"job": {"id": 5, "kind": "analysis", "status": "running", "analysis": "journal"}}

    async def get(*segments, params=None):
        assert segments == ("disks", "meta")
        return {"volumes": [{"label": "0", "size": 64 << 30}]}, {}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="journal", confirm_cost=True)
    assert "true is not enough" in str(refused.value) and not started
    token = cost_token(str(refused.value))
    with pytest.raises(ToolFailed, match="not for this call"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="journal", options={"reason": ["rename"]},
                   confirm_cost=token)
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="journal", confirm_cost=token)
    assert started == [{}]


# -- 8 (and 6): kinds explorer and sticky-notes; Explorer's keys in the registry ---------------------------------------

@pytest.mark.parametrize("kind, since", [("explorer", "92f3e86"), ("sticky-notes", "23b0a1d")])
async def test_explorer_and_sticky_notes_run_where_cdexp_declares_them(call, monkeypatch, kind, since):
    sent: list = []

    async def post(*segments, body=None):
        sent.append((segments, body))
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, [kind])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind, options={"path": "/Users/a"})
    assert sent[-1] == (("disks", "ntfs", "volumes", "0", "analysis", kind), {"path": "/Users/a"})
    with pytest.raises(ToolFailed, match="does not take"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind, options={"grep": "x"})
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match=since):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind)
    assert srv.RESULT_FORMATS[kind] == ["csv", "json"] and kind in srv.PATH_KINDS


def test_explorer_and_sticky_notes_help_say_their_limits():
    explorer = srv.ANALYSIS_HELP["explorer"]
    for words in ("WordWheelQuery", "TypedPaths", "RunMRU", "RecentDocs", "OpenSavePidlMRU", "LastVisitedPidlMRU",
                  "DefaultToMastered", "dates position 0 only", "untrusted"):
        assert words in explorer
    sticky = srv.ANALYSIS_HELP["sticky-notes"]
    for words in ("StickyNotes.snt", "plum.sqlite", "does not read", "id_time", "Metafile", "free space"):
        assert words in sticky


@pytest.mark.parametrize("features, explorer, sticky", [
    (["explorer", "sticky-notes"], True, True), ([], False, False), (["sticky-notes"], False, True)])
async def test_triage_names_explorer_where_declared_and_the_keys_otherwise(monkeypatch, features, explorer, sticky):
    _features(monkeypatch, features)
    newer = await srv._triage_newer()
    assert (srv.TRIAGE_EXPLORER in newer) == explorer and (srv.EXPLORER_KEYS_TRIAGE in newer) != explorer
    assert (srv.TRIAGE_STICKY in newer) == sticky
    assert "WordWheelQuery" in srv.EXPLORER_KEYS_TRIAGE and "UTF-16LE" in srv.EXPLORER_KEYS_NOTE
    assert "MRUListEx" in srv.EXPLORER_KEYS_NOTE


@pytest.mark.parametrize("key, segments, noted", [
    ("Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\WordWheelQuery", None, True),
    ("software/microsoft/windows/currentversion/explorer/RecentDocs/.docx", None, True),
    ("", ["Software", "Microsoft", "Windows", "CurrentVersion", "Explorer", "RunMRU"], True),
    ("Software\\Microsoft\\Windows\\CurrentVersion\\Explorer", None, False),
    ("Software\\Microsoft\\Windows\\CurrentVersion\\Run", None, False),
])
@pytest.mark.parametrize("declared", [True, False])
async def test_registry_on_an_explorer_list_says_how_it_reads(call, monkeypatch, key, segments, noted, declared):
    async def require(feature, since="ff8be84"):
        return None

    async def get(*segs, params=None):
        return {"written": None, "subkeys": [], "values": []}, {}

    monkeypatch.setattr(srv, "_require", require)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry-segments", *(["explorer"] if declared else [])])
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/Users/a/NTUSER.DAT", key=key,
                     **({"segments": segments} if segments else {}))
    assert ("explorer_note" in out) == noted
    if noted:
        assert (srv.EXPLORER_KIND_NOTE in out["explorer_note"]) == declared
        assert srv.EXPLORER_KEYS_NOTE in out["explorer_note"]


def test_no_new_text_names_an_eval_case():
    words = json.dumps([srv.ANALYSIS_HELP["explorer"], srv.ANALYSIS_HELP["sticky-notes"], srv.EXPLORER_KEYS_NOTE,
                        srv.INDEX_INCOMPLETE_NOTE, srv.INDEX_WARNING, srv.WHERE_ABSENT_NOTE,
                        srv.WHERE_CONTAINS_ALL_NOTE]).casefold()
    for name in ("leakage", "hacking", "schardt", "cfreds", "nist", "ngdc", "informant", "iaman", "m57", "corpora"):
        assert name not in words


# -- review of round 24 ---------------------------------------------------------------------------------------------

class _Cdexp:
    def __init__(self, running: bool, generation: int):
        self.running, self.generation = running, generation


@pytest.mark.parametrize("running, generation", [(False, 1), (True, 2)])
async def test_the_index_follower_never_starts_cdexp(monkeypatch, running, generation):
    # probe3: after the lifespan stopped cdexp, the follower's _job started it again (generation 2).
    polled: list = []

    async def job(job_id):
        polled.append(job_id)
        return {"status": "running"}

    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "INDEX_FOLLOW_POLL", 0.01)
    monkeypatch.setattr(srv.client, "server", _Cdexp(running, generation))
    await asyncio.wait_for(srv._follow_index("1-4"), 2)
    assert polled == []


async def test_the_lifespan_cancels_the_index_followers_before_cdexp_stops(monkeypatch):
    order: list = []
    task = asyncio.create_task(asyncio.sleep(60))
    srv._index_followers["1-4"] = task

    def stop():
        order.append(task.cancelling() or task.cancelled())

    monkeypatch.setattr(srv.server_process, "stop", stop)
    async with srv.lifespan(srv.mcp):
        pass
    assert order == [True]
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_an_older_incomplete_build_read_again_does_not_bring_the_warning_back(call, monkeypatch):
    # probe1: job 4 incomplete, job 7 a clean rebuild, then job 4 read again.
    _features(monkeypatch, [])
    old = {**_state("done", "Indexed (139 names), with gaps", finished=300.0), "incomplete": True,
           "unreadable_dirs": 1, "unreadable_paths": ["/NGDC things"]}
    _index_jobs(monkeypatch, [old])
    await call("cdexp_job_status", job_id="1-4")
    assert ("usb", "0") in srv._incomplete
    _index_jobs(monkeypatch, [_state("done", "Indexed in 190s (146 names)", number=7, finished=900.0)])
    await call("cdexp_job_status", job_id="1-7")
    _index_jobs(monkeypatch, [old])
    again = await call("cdexp_job_status", job_id="1-4")
    assert again["incomplete"] and ("usb", "0") not in srv._incomplete  # the job says so; the volume is clean
    assert "index_warning" not in await call("cdexp_ls", disk="usb", volume="0", path="/")
    # A newer incomplete build does set it.
    _index_jobs(monkeypatch, [{**old, "id": 8, "finished": 950.0}])
    await call("cdexp_job_status", job_id="1-8")
    assert srv._incomplete[("usb", "0")]["index_job"] == "1-8"


async def test_a_diffs_unread_directories_are_cut_to_fit_a_page(call, monkeypatch):
    # probe2: 1,000 long paths were 241,698 bytes on every page.
    unread = {("/Users/someone/AppData/Local/Packages/" + "x" * 600 + f"/{i}"): ["A", "B"] for i in range(1000)}
    summary = {"notes": ["warning: ..."], "not_compared": 5000, "unread_directories": unread}
    rows = [{"change": "removed", "path": f"/f{i}"} for i in range(50)]

    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": "diff", "total": 50, "offset": at, "columns": [{"key": "change"}, {"key": "path"}],
                "rows": rows[at:at + limit], "summary": summary}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    first = await call("cdexp_job_results", job_id="1-1")
    listed = first["summary"]["unread_directories"]
    assert len(listed) == srv.UNREAD_SHOWN and all(len(k) <= srv.UNREAD_KEY_CHARS for k in listed)
    assert first["unread_directories_count"] == 1000 and first["unread_directories_cut"] is True
    assert len(srv.pydantic_core.to_json(first, indent=2)) < srv.PAGE_BUDGET + 4000
    later = await call("cdexp_job_results", job_id="1-1", offset=10)
    assert "unread_directories" not in later["summary"] and later["unread_directories_count"] == 1000
    # round r1212, item 1b: given whole at offset 0, named on the later page (the key stays: the warning is still said)
    assert first["not_compared_note"] == srv.DIFF_UNREAD_NOTE and "not_compared_note" in later["notes_given_on_job"]
    summary["unread_directories"] = {"/a": ["A"]}
    whole = await call("cdexp_job_results", job_id="1-1")
    assert whole["summary"]["unread_directories"] == {"/a": ["A"]} and "unread_directories_cut" not in whole


def test_mail_help_says_a_null_attachment_count_is_not_zero():
    assert "attachment_count (null: not known" in srv.ANALYSIS_HELP["mail"] and "not zero" in srv.ANALYSIS_HELP["mail"]
