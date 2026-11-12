"""Review of the 2026-11-12 backlog work (ab69c53..3cd6726): the defects an adversarial review proved, each a case that
failed before its fix."""
from __future__ import annotations

import asyncio
import time

import pytest
from test_r1110b import GIB, _diff_place
from test_slack_allocated import _select_rows, _with

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

BACKUP = "/2026-10-20-165427.backup"


# -- diff rows: cdexp gives each entry's path on its volume, and a change word ----------------------------------------

def test_a_diffs_rows_go_to_their_side_at_the_paths_cdexp_gives():
    srv._job_options["9-1"] = {"other_disk": "b", "other_volume": "2"}
    rows = [{"change": "removed", "path": "/Users/v/cap.pcap", "kind": "file"},
            {"change": "added", "path": BACKUP + "/Data/Users/v/cap2.pcap", "kind": "file"},
            {"change": "deleted", "path": BACKUP + "/Data/x", "kind": "file"}]
    summary = {"roots": {"a": "/", "b": BACKUP + "/Data", "a_chosen": False, "b_chosen": False}}
    (side_a, place_a), (side_b, place_b) = srv._diff_groups(rows, "9-1", summary)
    assert [r["path"] for r in side_a] == ["/Users/v/cap.pcap"] and place_a is None
    assert [r["path"] for r in side_b] == [BACKUP + "/Data/Users/v/cap2.pcap", BACKUP + "/Data/x"]
    assert place_b == ("b", "2")


def test_the_roots_note_does_not_put_the_folder_before_a_rows_path_again():
    out = srv._roots_shown("diff", {"roots": {"a": "/", "b": BACKUP + "/Data", "a_chosen": False, "b_chosen": False}})
    assert "folder followed by the row's path" not in out["roots_note"]
    assert "its path on its volume, the folder included" in out["roots_note"]
    assert "as the rows give it" not in srv.DIFF_NARROW_ROOTED


# -- a hashed diff's excludes: hard links once, no allocated on a whole-volume find, a bound in time ------------------

async def test_a_hard_linked_excluded_file_is_taken_off_once(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    _with(monkeypatch, srv.FIND_ALLOCATED)
    _select_rows(monkeypatch, [{"path": "/vm/a.img", "kind": "file", "size": 3 * GIB, "allocated": 3 * GIB, "ref": 12},
                               {"path": "/vm/b.img", "kind": "file", "size": 3 * GIB, "allocated": 3 * GIB, "ref": 12},
                               {"path": "/vm/c.img", "kind": "file", "size": GIB, "allocated": GIB, "ref": None},
                               {"path": "/vm/d.img", "kind": "file", "size": GIB, "allocated": GIB, "ref": None}])
    assert await srv._excluded_bytes("a", "1", ["/vm/*"]) == 5 * GIB  # refs once; no ref: by path
    options = {"other_disk": "b", "other_volume": "1", "hash": True, "exclude": ["/vm/a.img", "/vm/b.img"]}
    assert await srv._too_costly("a", "1", "diff", options) is not None  # 7 GiB a side is still read


async def test_whole_volume_finds_ask_no_allocated_and_are_asked_once(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 100 * GIB, ("b", "1"): 100 * GIB})
    _with(monkeypatch, srv.FIND_ALLOCATED)
    asked = []

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *rest, extra=None, **kw):
        asked.append((disk, under, pattern, str(extra)))
        rows = [{"path": "/$MFT", "kind": "file", "size": 9 * GIB, "allocated": 9 * GIB, "ref": 1}]
        return (rows if pattern == "*" else []), False, True

    monkeypatch.setattr(srv, "_select", select)
    assert await srv._excluded_bytes("a", "1", ["/$MFT*", "/$Extend*", "/x"]) == 0  # a wide find takes nothing off
    assert ("a", "/", "*", "None") in asked and len(asked) == len(set(asked)) == 2
    asked.clear()
    options = {"other_disk": "b", "other_volume": "1", "hash": True, "exclude": list(srv.WINDOWS_DIFF_EXCLUDE)}
    assert await srv._too_costly("a", "1", "diff", options) is not None
    assert not [a for a in asked if a[1] == "/" and a[2] == "*" and a[3] != "None"]
    assert len(asked) == len(set(asked))


async def test_the_exclude_finds_are_bounded_in_time(monkeypatch):
    monkeypatch.setattr(srv, "DIFF_EXCLUDES_SECONDS", 0.3)
    asked = []

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *rest, extra=None, **kw):
        asked.append(under)
        await asyncio.sleep(10)

    monkeypatch.setattr(srv, "_select", select)
    began = time.monotonic()
    assert await srv._excluded_bytes("a", "1", ["/a/x", "/b/x", "/c/x"]) == 0
    assert time.monotonic() - began < 2 and asked == ["/a"]


# -- at: volumes: sized for the gates; a size read too slow refuses nonzero-map ----------------------------------------

def _remote(monkeypatch, bytes_answer):
    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": n, "description": f"https://host/{n}.E01"} for n in ("a", "b")], {}
        if segments[:1] == ("disks",) and len(segments) == 2:
            return {"name": segments[1], "volumes": [{"label": "0", "size": 1 << 20}]}, {}
        if segments[-1] == "bytes":
            return await bytes_answer(params)
        raise AssertionError(segments)

    async def features():
        return list(srv.NEWER_KINDS) + ["diff"]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", features)
    for name in ("_runs", "_cost_tokens", "_search_pace", "_job_options", "_nonzero_pace"):
        monkeypatch.setattr(srv, name, {})


async def test_a_hashed_diff_and_a_whole_journal_of_at_volumes_are_gated(monkeypatch):
    async def sized(params):
        return {"size": 64 * GIB, "offset": params["offset"], "data": ""}, {}

    _remote(monkeypatch, sized)
    labelled = f"at:1048576:{64 * GIB}"
    assert await srv._volume_size("a", labelled) == 64 * GIB
    assert await srv._too_costly("a", labelled, "diff", {"other_disk": "b", "other_volume": labelled, "hash": True})
    assert await srv._volume_size("a", "at:1048576") == 64 * GIB  # no SIZE in the label: a 1-byte read
    assert await srv._volume_size("a", "0") == 1 << 20


async def test_nonzero_map_is_refused_when_the_size_read_is_too_slow(monkeypatch):
    monkeypatch.setattr(srv, "RANGE_SIZE_ESTIMATE_SECONDS", 0.2)
    monkeypatch.setattr(srv, "PRE_STREAM_MIN_SECONDS", 0.2)

    async def slow(params):
        await asyncio.sleep(30)

    _remote(monkeypatch, slow)
    refused = await srv._too_costly("a", "at:1048576", "nonzero-map", {})
    assert refused and refused.startswith("not started") and "could not be read within" in refused

    async def failed(params):
        raise CdexpApiError(400, "bad_request", "no such volume")

    _remote(monkeypatch, failed)
    assert await srv._too_costly("a", "at:1048576", "nonzero-map", {}) is None  # not known: cdexp's own error comes


# -- raw reads: a nonzero-map's share of what it read, one count of reads again a call, read_error a code only --------

MIB = 1 << 20


def test_a_cut_maps_share_not_zero_is_of_what_it_read(monkeypatch):
    monkeypatch.setattr(srv, "_nonzero_pace", {})
    job = {"status": "done", "disk": "d", "volume": "1", "started": 0.0, "finished": 100.0, "id": "1"}
    summary = {"scanned_from": 0, "scanned_to": 2 * MIB, "bytes_read": 10 * GIB, "read_ended_early": False,
               "nonzero_blocks": 512, "granularity": 4096}
    srv._keep_nonzero_pace(job, summary, bytes_known=True, waits_known=True)
    assert srv._nonzero_pace[("d", "1")][1] == pytest.approx(2 * MIB / (10 * GIB))
    assert srv._nonzero_read_pace("d", "1") is None
    srv._nonzero_pace.clear()
    srv._keep_nonzero_pace(job, {**summary, "scanned_to": 0}, bytes_known=True, waits_known=True)  # a span of 0
    assert srv._nonzero_pace[("d", "1")][1] is not None
    srv._nonzero_pace.clear()
    whole = {**summary, "scanned_to": 4 * GIB, "nonzero_blocks": 1 << 20}
    srv._keep_nonzero_pace(job, whole, bytes_known=False)  # not declared: the span, as before
    assert srv._nonzero_pace[("d", "1")][1] == 1.0


async def test_hash_ranges_reads_again_are_counted_for_the_whole_call(monkeypatch):
    from test_batchB import _features, _raw_script, _sized
    disk = bytes(range(256)) * 64
    _features(monkeypatch)
    _sized(monkeypatch, len(disk))
    asked = _raw_script(monkeypatch, disk, 16, [1] * 10000)  # every stream: one 16-byte chunk, then a reset
    items = [srv.RangeItem(offset=str(i * 4096), length=4096) for i in range(3)]
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=60)
    assert len(asked) - len(items) <= srv.RAW_CUTS_MAX
    assert all("sha256" not in item for item in out["items"])


async def test_hash_ranges_items_say_their_own_reads_again(monkeypatch):
    from test_batchB import _features, _raw_script, _sized
    disk = bytes(range(256)) * 64
    _features(monkeypatch)
    _sized(monkeypatch, len(disk))
    _raw_script(monkeypatch, disk, 1024, [3, None, 3, None])  # each item's stream: cut once after 3 chunks
    items = [srv.RangeItem(offset=str(i * 4096), length=4096) for i in range(2)]
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=60)
    assert [item.get("read_retries") for item in out["items"]] == [1, 1]


def test_a_partial_reads_read_error_is_cdexps_code_only():
    exc = CdexpApiError(502, "Not A Code: /Users/x/secret path", "cut")
    assert srv._partial_read({"error": exc}, 0, b"abc", srv.PARTIAL_READ_NOTE)["read_error"] == "unknown"
    exc = CdexpApiError(502, "read_failed", "cut")
    assert srv._partial_read({"error": exc}, 0, b"abc", srv.PARTIAL_READ_NOTE)["read_error"] == "read_failed"


# -- ls totals that are not exact; an export's image record keeps no outage state --------------------------------------

async def test_deleted_only_with_capped_slack_names_is_at_least(call, monkeypatch):
    from test_unread_slack import _counts, _ls
    rows = [{"path": "/tmp/d", "name": "d", "kind": "file", "ref": 9, "deleted": True}]
    _ls(monkeypatch, {**_counts(state="capped"), "X-Cdexp-Truncated": "0"}, [srv.LS_SLACK_COUNTS], rows=rows)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", deleted="only")
    assert out["total"] == 1 and out["total_at_least"] is True
    _ls(monkeypatch, {**_counts(state="read"), "X-Cdexp-Truncated": "0"}, [srv.LS_SLACK_COUNTS], rows=rows)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", deleted="only")
    assert out["total"] == 1 and "total_at_least" not in out


def test_an_exports_image_record_leaves_the_outages_retry_after_out():
    info = {"name": "d", "description": "x", "image": "raw", "size": 10, "volumes": [], "source_waiting": "w",
            "retry_after": 42}
    assert "retry_after" not in srv._image_header("d", info)


# -- shadow copies' hold-back by record ranges: burns kept, one wait a job, retryable answers asked again --------------

async def test_a_shadow_copys_burns_offer_is_never_held_back_by_its_logs(monkeypatch):
    from test_ranges1112 import BURNS, CDROM, COPY, GROWN, Place
    place = Place(monkeypatch, {"1@vss1": COPY, "1": COPY})
    assert await place.held(BURNS) is False  # the same logs, and still: the copy's journal is not the live one's
    assert await place.held(CDROM) is True
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN})
    srv._ranges.clear()
    assert await place.held(BURNS) is False


async def test_the_ranges_wait_is_one_jobs_not_each_decisions(monkeypatch):
    from test_ranges1112 import CDROM, CLOCK, COPY, GROWN, Place
    monkeypatch.setattr(srv, "RANGES_WAIT_SECONDS", 0.4)
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, status="running")
    place.runs = [("1-3", "pc", "1", "clock-changes", {}, "done"),
                  ("1-5", "pc", "1", "evtx", {"providers": ["cdrom"]}, "done")]
    monkeypatch.setattr(srv, "_offers", {})
    for call in (CLOCK, CDROM):
        srv._offers[("1", srv._offer_key(call))] = {"kind": call["kind"], "disk": "pc", "volume": "1@vss1"}
    began = time.monotonic()
    assert len(await srv._offered_not_run()) == 2
    assert time.monotonic() - began < 0.7  # one wait for the jobs (0.4 s), not one an offer (0.8 s)
    place.status = "done"
    assert await place.held(CLOCK) is True  # a job that ended is read by the next decision


@pytest.mark.parametrize("error", [CdexpApiError(503, "source_waiting", "waiting out an outage"),
                                   CdexpApiError(0, "timeout", "no answer")])
async def test_a_retryable_answer_leaves_the_ranges_to_ask_again(monkeypatch, error):
    from test_ranges1112 import CLOCK, COPY, GROWN, Place
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, post_error=error)
    assert await place.held(CLOCK) is False
    place.post_error = None
    assert await place.held(CLOCK) is True
    srv._ranges.clear()
    place = Place(monkeypatch, {"1@vss1": error, "1": GROWN})
    assert await place.held(CLOCK) is False
    place.rows["1@vss1"] = COPY
    assert await place.held(CLOCK) is True
    srv._ranges.clear()
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, post_error=CdexpApiError(400, "bad_request", "no"))
    assert await place.held(CLOCK) is False
    place.post_error = None
    assert await place.held(CLOCK) is False  # a refusal is kept: not asked again this generation


async def test_this_servers_own_ranges_job_gets_no_evtx_runs_notes(monkeypatch):
    from test_ranges1112 import COPY
    monkeypatch.setattr(srv, "_ranges_jobs", {"1-7"})
    asked = []

    async def get(*segments, params=None):
        asked.append(segments)
        return {"analysis": "evtx", "total": 2, "rows": COPY, "summary": {"ranges": True}}, {}

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    job = srv._job_out({"id": 7, "kind": "analysis", "analysis": "evtx", "disk": "pc", "volume": "1@vss1",
                        "status": "done", "result": {"rows": 2}}, 1)
    out = await srv._finished(job)
    assert out["server_check"] == srv.RANGES_JOB_NOTE and "rows_here" not in out and "next_calls" not in out
    assert not asked


def test_a_shadow_only_folder_contents_info_typed_is_not_counted_again():
    kind = "not on the volume; in shadow copy 1@vss1 (read it with -v LABEL@vssN)"
    assert srv.SHADOW_MARK in kind
    typed = {"contents_kind": kind, "contents_type": "folder", "contents_sha256": None, "contents_read_from": "1@vss1"}
    untouched = {"contents_kind": kind}
    assert srv._shadow_only_items([typed]) == 0 and srv._shadow_only_items([typed, untouched]) == 1
    assert "recycle-bin-contents" not in srv._wanted_kinds([typed], "recycle-bin", {})[0]


# -- cdexp_accounts' flags count the whole answer, not the page it was cut to ------------------------------------------

async def test_an_account_past_the_pages_cut_is_flagged(call, monkeypatch):
    import json

    from test_round28 import _generation, _jobs_listed
    users = [{"name": f"user{i:04d}", "uid": 1000 + i, "gid": 1000 + i, "home": f"/home/user{i:04d}",
              "shell": "/bin/bash", "gecos": "x" * 60, "since_backup": None} for i in range(600)]
    users[500] = {**users[500], "line_moved": {"backup_line": 29, "line": 501}, "sudo": [{"rule": "ALL"}]}
    finding = {"system": "linux", "users": users, "backup": {"moved": 1, "removed": [], "group_changes": []}}

    async def get(*segments, params=None):
        if segments[-1] == "accounts":
            return {"found": [json.loads(json.dumps(finding))]}, {}
        if segments == ("info",):
            return {"features": ["accounts", "linux-accounts", "accounts-line-moved"]}, {}
        raise AssertionError(segments)

    async def ok(*args, **kwargs):
        return None

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_require", ok)
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])
    out = await call("cdexp_accounts", disk="srv", volume="1")
    assert len(out["found"][0]["users"]) < 500  # cut to a page
    flags = {item["flag"]: item["count"] for item in (await call("cdexp_flagged"))["flagged"]}
    assert flags == {"accounts_line_moved": 1, "sudo_accounts": 1}


async def test_a_still_cut_items_error_counts_its_own_reads_again(monkeypatch):
    from test_batchB import _features, _raw_script, _sized
    disk = bytes(range(256)) * 64
    _features(monkeypatch)
    _sized(monkeypatch, len(disk))
    _raw_script(monkeypatch, disk, 1024, [3, None, 1, 0, 0])  # the first item read on once; the second stays cut
    items = [srv.RangeItem(offset=str(i * 4096), length=4096) for i in range(2)]
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=60)
    first, second = out["items"]
    assert first["read_retries"] == 1 and "sha256" not in second
    assert "read again from where it was cut 2 times" in second["error"]
