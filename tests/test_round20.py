"""Fixes from eval round 20."""
from __future__ import annotations

import re

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv


def _job(monkeypatch, rows: list[dict], analysis: str, notes: list[str] | None = None) -> list[dict]:
    """A finished job's result pages served from rows; the params of each read are recorded."""
    reads: list[dict] = []

    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": []}, {}
        if params is None:  # round r1218, item 9: a journal's status read for its pace, not a result page
            return {"id": 1, "kind": "analysis", "analysis": analysis, "status": "done"}, {}
        reads.append(dict(params or {}))
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": analysis, "total": len(rows), "offset": at,
                "columns": [{"key": k, "label": k} for k in (list(rows[0]) if rows else [])],
                "rows": rows[at:at + limit], "summary": {"notes": list(notes or ["a note"]), "lines": 1}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    return reads


# -- 1: where past the cap goes on from next_rows_from --------------------------------------------------------

async def test_capped_where_says_where_to_go_on_and_rows_from_matches_the_rest(call, monkeypatch):
    # Round 20 (Windows 10): a journal's where read 50,000 rows, and every deletion after them was out of reach.
    rows = [{"n": i, "reason": "FILE_DELETE" if i % 10 == 0 else "DATA_EXTEND"} for i in range(350)]
    reads = _job(monkeypatch, rows, "journal")
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 100)
    monkeypatch.setattr(srv, "RESULT_MAX", 50)  # rows of one read of cdexp's: the cap is checked between reads
    where = {"reason": "delete"}
    first = await call("cdexp_job_results", job_id="1-1", where=where, limit=1000)
    assert first["capped"] is True and first["rows_read"] == 100 and first["next_rows_from"] == 100
    assert "rows_from: next_rows_from" in first["capped_note"] and [r["n"] for r in first["rows"]] == list(range(0, 100, 10))
    seen, at = [r["n"] for r in first["rows"]], first["next_rows_from"]
    while at is not None:
        page = await call("cdexp_job_results", job_id="1-1", where=where, limit=1000, rows_from=at)
        assert page["rows_from"] == at and reads[-1]["offset"] >= at
        seen += [r["n"] for r in page["rows"]]
        at = page.get("next_rows_from")
    assert seen == list(range(0, 350, 10)) and page["capped"] is False and "capped_note" not in page
    # offset counts the matching rows from rows_from on.
    second = await call("cdexp_job_results", job_id="1-1", where=where, rows_from=100, offset=2, limit=1)
    assert [r["n"] for r in second["rows"]] == [120]
    # distinct goes on the same way.
    counted = await call("cdexp_job_results", job_id="1-1", distinct="reason", rows_from=300)
    assert counted["rows_read"] == 50 and "next_rows_from" not in counted and counted["capped"] is False
    with pytest.raises(ToolFailed, match="rows_from is for where or distinct"):
        await call("cdexp_job_results", job_id="1-1", rows_from=5)


async def test_timed_out_where_says_where_to_go_on(call, monkeypatch):
    rows = [{"n": i} for i in range(600)]
    _job(monkeypatch, rows, "evtx")
    monkeypatch.setattr(srv, "JOB_WHERE_SECONDS", -1)
    out = await call("cdexp_job_results", job_id="1-1", where={"n": {"gte": 0}}, rows_from=10)
    assert out["timed_out"] and out["next_rows_from"] == 10 + out["rows_read"]
    assert "rows_from: next_rows_from" in out["capped_note"]


# -- 2: a raw search over 4 GiB is refused with an estimate unless confirmed ----------------------------------

def _sized_disk(monkeypatch, size: int, data: bytes = b"xx hello xx"):
    async def range_size(_disk, _volume, _offset, _deadline=None):
        return size

    async def raw(_disk, _volume, offset, length):
        # Past its few bytes, the disk of this size goes on: at least the byte read before start (the search's history,
        # backlog 2026-11-12) comes, so a start inside it is not taken for one past its end.
        yield data[offset:offset + length] or bytes(min(1, length))

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv, "_raw_chunks", raw)


async def _search(**kw):
    args = dict(disk="d", pattern="hello", start=0, length=None, volume="", regex=False, multiline=True,
                dotall=False, case_sensitive=False, encodings=["utf-8"], resume=None, max_matches=50, context=0,
                max_seconds=300, align=1, count_only=False, owners=None, recovered=None)
    return await srv.cdexp_search_bytes(**{**args, **kw})


async def test_search_bytes_over_4_gib_is_refused_with_an_estimate(monkeypatch):
    # Round 20: count_only over a 4.9 GB volume stopped at max_seconds after 408 MB; a 32 GB one needed ~2 hours.
    _sized_disk(monkeypatch, 4_870_000_000)
    with pytest.raises(srv.ToolError, match=r"not started: the range is 4870000000 bytes \(4\.5 GiB\).*about 32 "
                                            r"minutes.*confirm_cost_token: cost-") as refused:
        await _search(count_only=True)
    out = await _search(confirm_cost=re.search(r"cost-[0-9a-f]{12}", str(refused.value))[0])
    assert [m["offset"] for m in out["matches"]] == [3]
    # The range is what start and length leave of the disk: past 4 GiB from start, or a length within it, passes
    # (round 28: with a max_seconds its estimate fits, test_round28 has the refusal by time).
    assert (await _search(start=1_000_000_000, max_seconds=3600))["bytes_scanned"] == 0
    assert (await _search(length=4 << 30, max_seconds=3600))["matches"]
    # The whole 4.0 GB Data Leakage disk was searched in one call in rounds 19 and 20: it still is, given the time.
    _sized_disk(monkeypatch, 4_004_511_744)
    assert (await _search(max_seconds=3600))["matches"]


async def test_search_bytes_preflight_is_skipped_when_the_size_is_not_known(monkeypatch):
    async def unknown(*_args):
        raise srv.CdexpApiError(400, "offset past the end", "bad_request")

    _sized_disk(monkeypatch, 0)
    monkeypatch.setattr(srv, "_range_size", unknown)
    assert (await _search())["matches"]  # the search itself then says what is wrong, as before


# -- 3: a mail job's per-store notes, once, with where or columns --------------------------------------------

STORE_NOTES = ["27 mail store(s), 2035 message(s); times are UTC"] + [
    f"/Documents and Settings/x/Outlook Express/f{i}.dbx: {i} message(s) deleted or moved from this folder, from "
    "index records still in the file (marked orphan)" for i in range(19)]


@pytest.mark.parametrize("args, left_out", [({"where": {"subject": "a"}}, True), ({"columns": ["subject"]}, True),
                                            ({}, False)])
async def test_mail_store_notes_are_left_out_with_where_or_columns(call, monkeypatch, args, left_out):
    # Round 20 (Hacking Case): 19 per-store notes of ~200 characters each came with a page of 2 messages.
    _job(monkeypatch, [{"subject": "a", "from": "b"}] * 3, "mail", notes=STORE_NOTES)
    out = await call("cdexp_job_results", job_id="1-1", limit=2, **args)
    if left_out:
        assert out["summary"]["notes"] == STORE_NOTES[:1] and out["store_notes_left_out"] == 19
        assert out["store_notes_note"] == srv.STORE_NOTES_NOTE
    else:
        assert out["summary"]["notes"] == STORE_NOTES and "store_notes_left_out" not in out
    # Only mail's: another kind's notes stay whole. (Another job: this test reuses job 1-1, and since round r1110 a
    # job's long notes are given once.)
    srv._notes_given.clear()
    _job(monkeypatch, [{"subject": "a"}], "evtx", notes=STORE_NOTES)
    assert (await call("cdexp_job_results", job_id="1-1", **args))["summary"]["notes"] == STORE_NOTES


# -- 4: cdexp_owner places offsets in a recovered job's rows -------------------------------------------------

async def test_owner_places_offsets_in_recovered_files(call, monkeypatch):
    # Round 20 (rm#3): owner said "no current entry" for each sector, and udf-history's runs were checked by hand.
    from test_tools import FAT, HELLO, RECOVERED_ROWS, _recovered_job
    label, job = await _recovered_job(call, monkeypatch, RECOVERED_ROWS)
    out = await call("cdexp_owner", disk="hidden", volume=label, offsets=[HELLO - FAT, 0], recovered=job["id"],
                     wait_seconds=60)
    by_offset = {int(r["offset"]): r for r in out["rows"]}
    assert [p["path"] for p in by_offset[HELLO - FAT]["recovered"]] == ["/lost/A.TXT", "/lost/B.DOC", "/lost/short"]
    assert by_offset[HELLO - FAT]["recovered"][0]["offset_in_file"] == 8 and by_offset[0]["recovered"] == []
    assert out["recovered"]["job"] == job["id"] and out["recovered"]["assumption"] == srv.RECOVERED_ASSUMPTIONS[
        "fat-orphans"]
    # On disk offsets too: the owner row's offset is the volume's.
    on_disk = await call("cdexp_owner", disk="hidden", volume=label, offsets=[HELLO], disk_offset=True,
                         recovered=job["id"])
    assert [p["path"] for p in on_disk["rows"][0]["recovered"]][0] == "/lost/A.TXT"
    real_job = srv._job

    async def other_volume(job_id):
        return {**await real_job(job_id), "volume": "at:2097152"}

    monkeypatch.setattr(srv, "_job", other_volume)
    with pytest.raises(ToolFailed, match="another volume than this one"):
        await call("cdexp_owner", disk="hidden", volume=label, offsets=[0], recovered=job["id"])


# -- 5: check-disk's earlier file system is indexed first -----------------------------------------------------

async def test_check_disk_says_to_index_an_earlier_file_system_first(call):
    # Round 20 (rm#2): fat-orphans on the at: volume check-disk had named failed as not indexed.
    started = await call("cdexp_run_analysis", disk="repart", kind="check-disk", wait_seconds=60)
    assert started["next"].endswith(srv.AT_INDEX_FIRST)
    assert srv.CLI_WORDS["-v at:"].endswith(srv.AT_INDEX_FIRST)
    assert "cdexp_index_volume" in srv.AT_INDEX_FIRST and "fat-orphans" in srv.AT_INDEX_FIRST


# -- 6: arguments a tool does not take are refused ------------------------------------------------------------

async def test_an_argument_a_tool_does_not_take_is_refused(call):
    # Round 20 (web server): a where_note passed to cdexp_job_results was ignored in silence.
    args = {"values": ["0x46788852"], "format": "dos", "utc_offset": "-04:00"}
    assert (await call("cdexp_decode_time", **args))["items"]
    with pytest.raises(ToolFailed, match=r"this tool takes no argument 'where_note': it takes byte_order, format, utc_offset, "
                                         r"values \[type=unknown_argument\]$"):
        await call("cdexp_decode_time", **args, where_note="x")
    # A few names, each cut and with its control characters escaped; never the values.
    bad = {"a\x1b[31m": 1, "b" * 500: 2, "c": "SECRET", "d": 4, "e": 5, "f": 6}
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_decode_time", **args, **bad)
    text = str(failed.value)
    assert "'a\\x1b[31m'" in text and "b" * 64 + "'" in text and "b" * 65 not in text and "and 2 more" in text
    assert "SECRET" not in text and "\x1b" not in text and "'e'" not in text
    # cdexp_server_info takes none; a tool's Context parameter is not an argument either.
    with pytest.raises(ToolFailed, match="it takes no arguments"):
        await call("cdexp_server_info", x=1)
    with pytest.raises(ToolFailed, match="no argument 'ctx'"):
        await call("cdexp_job_status", job_id="1-1", ctx=1)


async def test_every_tool_refuses_unknown_arguments():
    tools = srv.mcp._tool_manager._tools.values()
    assert tools and all(isinstance(t.fn_metadata, srv._StrictArgs) for t in tools)


# -- 7: doc-meta by_content ---------------------------------------------------------------------------------

def _done(job_id: str) -> dict:
    return {"id": job_id, "kind": "analysis", "status": "done", "analysis": "doc-meta", "result": {"rows": 0}}


@pytest.mark.parametrize("declared", [True, False])
async def test_doc_meta_on_a_folder_points_at_by_content_where_cdexp_has_it(monkeypatch, declared):
    # cdexp 45f7359: by_content read 17 of 17 renamed documents in the Data Leakage PC's Recycle Bin.
    _job(monkeypatch, [], "doc-meta")

    async def features():
        return [srv.DOC_META_BY_CONTENT_FEATURE] if declared else ["doc-meta"]

    monkeypatch.setattr(srv, "_features", features)
    srv._remember_options("1-71", {"path": "/$Recycle.Bin"})
    out = await srv._finished(_done("1-71"))
    assert out.get("by_content_note") == (srv.DOC_META_BY_CONTENT_NOTE if declared else None)
    assert out["doc_meta_note"] == srv.DOC_META_EMPTY_NOTE
    srv._remember_options("1-72", {"path": "/$Recycle.Bin", "by_content": True})
    out = await srv._finished(_done("1-72"))
    assert "by_content_note" not in out and out["doc_meta_note"] == srv.DOC_META_BY_CONTENT_EMPTY_NOTE  # round 21


async def test_doc_meta_by_content_needs_a_path_a_boolean_and_the_feature(call, monkeypatch):
    sent = []

    async def post(*segments, body=None):
        sent.append(body)
        return {"job": {"id": "998", "kind": "analysis", "status": "running", "analysis": "doc-meta"}}

    monkeypatch.setattr(srv.client, "post", post)
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta",
               options={"path": "/$Recycle.Bin", "by_content": True})
    assert sent[-1] == {"path": "/$Recycle.Bin", "by_content": True}
    with pytest.raises(ToolFailed, match="by_content reads the first bytes .* give path a folder"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options={"by_content": True})
    with pytest.raises(ToolFailed, match=r"by_content: true or false \(given a string\)"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta",
                   options={"path": "/x", "by_content": "yes"})
    assert "by_content" in srv.ANALYSIS_HELP["doc-meta"] and "45f7359" in srv.ANALYSIS_HELP["doc-meta"]

    async def old():
        return ["doc-meta"]

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no doc-meta-by-content support.*45f7359"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta",
                   options={"path": "/x", "by_content": True})
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta",
               options={"path": "/x", "by_content": False})  # false asks nothing of an older cdexp


# -- review of b5358de ----------------------------------------------------------------------------------------

async def test_distinct_first_offset_with_rows_from_reads_back_by_the_notes_recipe(call, monkeypatch):
    # D1: without where, first_offset counted from rows_from, and offset (without where) counts from row 0.
    rows = [{"n": i, "v": "early" if i < 150 else "late"} for i in range(300)]
    _job(monkeypatch, rows, "evtx")
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 100)
    monkeypatch.setattr(srv, "RESULT_MAX", 50)
    out = await call("cdexp_job_results", job_id="1-1", distinct="v", rows_from=200)
    late, = out["distinct"]["values"]
    assert late["value"] == "late" and late["first_offset"] == 200
    assert "the job's row (read it with that offset and limit 1" in srv.DISTINCT_NOTE
    back = await call("cdexp_job_results", job_id="1-1", offset=late["first_offset"], limit=1)
    assert back["rows"] == [{"n": 200, "v": "late"}]
    # With where: its place among the matching rows from rows_from, read back with the same where and rows_from.
    where = {"n": {"gte": 140}}
    out = await call("cdexp_job_results", job_id="1-1", distinct="v", where=where, rows_from=100)
    first = {v["value"]: v["first_offset"] for v in out["distinct"]["values"]}
    assert first == {"early": 0, "late": 10} and "the same where and rows_from" in srv.DISTINCT_NOTE
    back = await call("cdexp_job_results", job_id="1-1", where=where, rows_from=100, offset=first["late"], limit=1)
    assert back["rows"] == [{"n": 150, "v": "late"}]


def _owner_mocks(monkeypatch, status: str, owner_rows: list[dict] | None = None, rec_rows: list[dict] | None = None):
    async def recovered_job(disk, volume, job_id, owner=False):
        return {"id": job_id, "number": "2", "analysis": "fat-orphans", "volume": volume, "base": None}

    async def run_analysis(**kw):
        return {"job": {"id": "1-9", "status": status, "analysis": "owner"}}

    async def job_results(job_id, offset, limit):
        rows = srv._fit(owner_rows or [])
        return {"rows": rows, "total": len(owner_rows or []), "summary": {"notes": ["x" * 200], "lines": 1},
                "next_offset": len(rows) if len(rows) < len(owner_rows or []) else None}

    async def get(*segments, params=None):
        at, limit = int(params["offset"]), int(params["limit"])
        return {"total": len(rec_rows or []), "rows": (rec_rows or [])[at:at + limit]}, {}

    monkeypatch.setattr(srv, "_recovered_job", recovered_job)
    monkeypatch.setattr(srv, "cdexp_run_analysis", run_analysis)
    monkeypatch.setattr(srv, "cdexp_job_results", job_results)
    monkeypatch.setattr(srv.client, "get", get)


async def _owner(offsets: int, recovered: str | None = "1-2"):
    return await srv.cdexp_owner(disk="d", volume="0", offsets=list(range(offsets)), disk_offset=False,
                                 cluster=False, wait_seconds=1, recovered=recovered, ctx=None)


async def test_owner_recovered_says_it_waits_for_the_owner_job(monkeypatch):
    # D2: an unfinished owner job came back bare, recovered dropped in silence.
    _owner_mocks(monkeypatch, "running")
    out = await _owner(1)
    assert out["recovered_note"] == srv.OWNER_RECOVERED_LATER and out["job"]["status"] == "running"
    assert "recovered_note" not in await _owner(1, recovered=None)


@pytest.mark.parametrize("n_offsets, path_len", [(20, 40), (60, 100), (120, 200), (200, 60), (400, 30)])
async def test_owner_recovered_stays_within_the_page(monkeypatch, n_offsets, path_len):
    # D4: 200 to 400 offsets with recovered gave 41,055 bytes; the rows alone overran by ~318.
    owner_rows = [{"offset": i * 4096, "disk_offset": i * 4096 + 1048576, "cluster": None, "path": None,
                   "stream": None, "deleted": None, "offset_in_file": None, "extent": None,
                   "note": "no current entry: cluster free"} for i in range(n_offsets)]
    rec_rows = [{"path": "/lost/" + "p" * path_len + str(k), "kind": "file", "data_offset": 0,
                 "size": n_offsets * 4096 + 10, "contents": "contiguous and free"} for k in range(4)]
    _owner_mocks(monkeypatch, "done", owner_rows, rec_rows)
    out = await _owner(n_offsets)
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET
    shown = len(out["rows"])
    assert out["next_offset"] == (shown if shown < n_offsets else None)
    summary = out["recovered"]
    placed = sum("recovered" in r for r in out["rows"])
    if "assumption" not in summary:  # no room for the placement at all
        assert summary == {"job": "1-2", "note": srv.OWNER_RECOVERED_NO_ROOM} and placed == 0
    else:
        assert placed + summary.get("not_shown", 0) == shown and placed
        assert summary.get("not_shown_note", srv.OWNER_NOT_SHOWN) == srv.OWNER_NOT_SHOWN
    if n_offsets == 20:
        assert placed == 20 and "not_shown" not in summary
    # Without recovered too: the rows cdexp_job_results fitted, wrapped here, passed the page by ~300 bytes.
    bare = await _owner(n_offsets, recovered=None)
    assert srv._sent_bytes(bare) <= srv.PAGE_BUDGET and "recovered" not in bare
    assert bare["next_offset"] == (len(bare["rows"]) if len(bare["rows"]) < n_offsets else None)


@pytest.mark.parametrize("n_offsets, path_len, files", [(n, p, f) for n in (200, 1000) for p in (1, 10) for f in (1, 4)])
async def test_owner_recovered_of_many_small_rows_stays_within_the_page(monkeypatch, n_offsets, path_len, files):
    # Placement adds each list's size as it goes: up to 1,000 tiny rows, each given a list, still fit.
    rec_rows = [{"path": "/" + "p" * path_len + str(k), "kind": "f", "data_offset": 0, "size": n_offsets + 10,
                 "contents": "c"} for k in range(files)]
    _owner_mocks(monkeypatch, "done", [{"offset": i} for i in range(n_offsets)], rec_rows)
    out = await _owner(n_offsets)
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET
    placed = sum("recovered" in r for r in out["rows"])
    assert placed and placed + out["recovered"].get("not_shown", 0) == len(out["rows"])


async def test_mail_store_notes_not_read_or_read_in_part_are_kept(call, monkeypatch):
    # D3: "PATH: not read: ..." and libpff's cap and time-limit notes were hidden with the message counts.
    kept = ["/x/Outlook.pst: not read: 3000000000 bytes, larger than 2147483648",
            "/x/big.pst: libpff took more than 600 s: stopped after what it had listed",
            "/x/Inbox: 9000000 bytes: only the first 4194304 read",
            "/x/Offline.dbx: an Outlook Express .dbx file of an unknown kind (not a message folder)"]
    dropped = ["/x/Inbox.dbx: 3 message(s) deleted or moved from this folder, from index records still in the file "
               "(marked orphan)", "/x/a.dbx: 1 message text(s) no index record points to (marked orphan)",
               "/x/b.dbx: 2 text(s) in freed blocks that no index record points to: messages deleted from this folder, or what is "
               "left of them (marked orphan)",  # cdexp e5d64d8d
               "/x/Trash: deleted (X-Mozilla-Status 0x0008): still in the file, as the folder was not compacted since"]
    notes = ["2 mail store(s), 5 message(s); times are UTC"] + kept + dropped
    _job(monkeypatch, [{"subject": "a"}], "mail", notes=notes)
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject"])
    assert out["summary"]["notes"] == notes[:1] + kept and out["store_notes_left_out"] == 4
    assert "not read, or read only in part, are kept" in srv.STORE_NOTES_NOTE


async def test_search_bytes_refusal_over_an_hour_says_to_chain(monkeypatch):
    # D5: max_seconds is at most 3600, so "a max_seconds that allows for it" was impossible past an hour.
    _sized_disk(monkeypatch, 32 << 30)  # 16 GiB a call at most
    with pytest.raises(srv.ToolError, match=r"about 115 minutes.*chain of calls: max_seconds is at most 3600 s.*"
                                            r"start=next_start and resume=resume"):
        await _search()
    _sized_disk(monkeypatch, 5 << 30)
    # Round 31, item 7: what the token binds follows.
    with pytest.raises(srv.ToolError, match=r"with a max_seconds that allows for it\. " + re.escape(srv.SEARCH_TOKEN_BINDS)
                       + "$"):
        await _search()
