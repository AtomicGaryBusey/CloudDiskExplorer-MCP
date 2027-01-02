from __future__ import annotations

import asyncio
import base64
from collections import Counter
import io
import json
import random
import re
import threading
import time
import zipfile
from types import SimpleNamespace

import pydantic_core
import pytest
from conftest import ToolFailed
from mcp import Client

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import api_path
from clouddiskexplorer_mcp.server import PAGE_BUDGET, _fit, _ref

EXPECTED_TOOLS = {
    "cdexp_server_info", "cdexp_list_disks", "cdexp_disk_info", "cdexp_index_volume", "cdexp_ls", "cdexp_stat",
    "cdexp_find", "cdexp_read_file", "cdexp_run_analysis", "cdexp_list_jobs", "cdexp_job_status",
    "cdexp_cancel_job", "cdexp_clear_jobs", "cdexp_job_results", "cdexp_job_result_text", "cdexp_triage", "cdexp_read_files",
    "cdexp_search_file", "cdexp_search_files", "cdexp_search_bytes", "cdexp_hash_files", "cdexp_read_bytes", "cdexp_volume_info", "cdexp_zone", "cdexp_decode_time", "cdexp_timezone", "cdexp_registry",
    "cdexp_open_inner", "cdexp_close_inner", "cdexp_analysis_help", "cdexp_export", "cdexp_hash_range", "cdexp_hash_ranges", "cdexp_export_range", "cdexp_accounts", "cdexp_network", "cdexp_open_secret_disk", "cdexp_unlock",
    "cdexp_file_types", "cdexp_flagged", "cdexp_match_hashes", "cdexp_owner", "cdexp_system", "cdexp_usb", "cdexp_decode_text",
    "cdexp_case_notes", "cdexp_case_note", "cdexp_bookmark",  # owner decision, 2026-12-03: the case record
    "cdexp_carve",  # owner decision, 2026-12-15: carving under the export root
    "cdexp_export_find",  # owner decision, 2026-12-28: a find's whole list as CSV, under the export root
    "cdexp_export_results",  # owner decision, 2026-12-24: a whole result as CSV, under the export root
}


# -- no cdexp needed -----------------------------------------------------------------------------

def test_dot_segments_are_encoded_not_resolved():
    # httpx resolves a bare "." or ".." segment, which would send the request to another route.
    assert api_path("disks", "..", "volumes", ".", "ls") == "/api/disks/%2E%2E/volumes/%2E/ls"
    assert api_path("disks", "a.b", "volumes", "...", "ls") == "/api/disks/a.b/volumes/.../ls"


def test_labels_are_one_path_segment():
    assert api_path("disks", "web 01", "volumes", "1:apfs0+apfs4@snap2", "ls") == \
        "/api/disks/web%2001/volumes/1%3Aapfs0%2Bapfs4%40snap2/ls"
    assert api_path("disks", "d", "volumes", "lvm:vg/lv", "ls") == "/api/disks/d/volumes/lvm%3Avg%2Flv/ls"


def test_refs_beyond_2_53_pass_through_as_received():
    assert _ref("1152921504606846977") == "1152921504606846977"
    assert _ref(42) == 42
    for bad in ("12; DROP", "\u00b2", "-1"):
        with pytest.raises(Exception, match="whole number"):
            _ref(bad)


# -- against a real cdexp gui --------------------------------------------------------------------

async def test_only_the_expected_tools_are_offered():
    async with Client(srv.mcp) as client:
        tools = await client.list_tools()
    assert {t.name for t in tools.tools} == EXPECTED_TOOLS


async def test_disks_and_layout(call):
    disks = await call("cdexp_list_disks")
    saved = {d["name"] for d in disks["disks"] if not d.get("transient")}
    # Other test files save disks of their own in the shared config: only the shared fixtures' own are asked for.
    assert {"case", "chain", "floppy", "http", "meta", "ntfs"} <= saved
    info = await call("cdexp_disk_info", disk="ntfs")
    assert [(v["label"], v["fs_type"]) for v in info["volumes"]] == [("0", "ntfs")]
    assert "untrusted" in info["_untrusted"]


async def test_unindexed_volume_says_how_to_index(call):
    info = await call("cdexp_disk_info", disk="floppy")
    label = info["volumes"][0]["label"]
    with pytest.raises(ToolFailed, match=r"not_indexed.*cdexp_index_volume"):
        await call("cdexp_ls", disk="floppy", volume=label)


async def test_unknown_disk_error_passes_through(call):
    with pytest.raises(ToolFailed, match="no_disk"):
        await call("cdexp_disk_info", disk="nonexistent")


async def test_ls_pages_without_overlap(call, indexed_ntfs):
    root = await call("cdexp_ls", disk=indexed_ntfs, volume="0")
    assert {"big", "other"} <= {e["name"] for e in root["entries"]}
    names, offset = [], 0
    while offset is not None:
        page = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big", limit=100, offset=offset)
        names += [(e["name"], e["ref"], e["deleted"]) for e in page["entries"]]
        offset = page["next_offset"]
    assert len(names) == len(set(names)) == 295
    live = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big", deleted="exclude", limit=1000)
    assert all(not e["deleted"] for e in live["entries"]) and live["count"] < 295


async def test_find_sees_deleted_files(call, indexed_ntfs, expected):
    found = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="file-1??.txt", limit=5000)
    deleted = {e["name"] for e in found["entries"] if e["deleted"]}
    assert set(expected["deleted"]) <= deleted
    live = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="file-1??.txt", deleted="exclude")
    assert not set(expected["deleted"]) & {e["name"] for e in live["entries"]}


async def test_find_pages(call, indexed_ntfs):
    first = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="*.txt", limit=10)
    assert first["matched"] > 10 and first["next_offset"] == 10 and len(first["entries"]) == 10
    second = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="*.txt", limit=10, offset=10)
    assert not {e["path"] for e in first["entries"]} & {e["path"] for e in second["entries"]}


async def test_renamed_file_reads_back(call, indexed_ntfs, expected):
    path = f"/big/{expected['renamed']['file-201.txt']}"
    whole = await call("cdexp_read_file", disk=indexed_ntfs, volume="0", path=path)
    assert (whole["data"], whole["encoding"], whole["truncated"]) == ("file 201", "utf-8", False)
    head = await call("cdexp_read_file", disk=indexed_ntfs, volume="0", path=path, max_bytes=4)
    assert (head["data"], head["truncated"]) == ("file", True)
    tail = await call("cdexp_read_file", disk=indexed_ntfs, volume="0", path=path, offset=5)
    assert (tail["data"], tail["truncated"]) == ("201", False)


async def test_binary_comes_back_as_base64(call, indexed_ntfs):
    boot = await call("cdexp_read_file", disk=indexed_ntfs, volume="0", path="/$Boot", max_bytes=512)
    assert boot["encoding"] == "base64"
    assert base64.b64decode(boot["data"])[3:11] == b"NTFS    "


async def test_stat_and_directory_errors(call, indexed_ntfs):
    stat = await call("cdexp_stat", disk=indexed_ntfs, volume="0", path="/big/renamed-201.txt")
    assert stat["entry"]["size"] == 8 and "ntfs" in stat["entry"]
    with pytest.raises(ToolFailed, match="is_directory"):
        await call("cdexp_read_file", disk=indexed_ntfs, volume="0", path="/big")


async def test_analysis_runs_and_pages(call, indexed_ntfs):
    started = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="check-volume")
    job = await call("cdexp_job_status", job_id=started["job"]["id"], wait_seconds=60)
    assert job["status"] == "done", job
    results = await call("cdexp_job_results", job_id=job["id"])
    assert results["analysis"] == "check-volume" and results["total"] == len(results["rows"])
    report = await call("cdexp_job_result_text", job_id=job["id"], format="txt")
    assert report["bytes"] > 0 and report["encoding"] == "utf-8"
    assert job["id"] in {j["id"] for j in (await call("cdexp_list_jobs"))["jobs"]}


@pytest.mark.parametrize("kind, volume, options, message", [
    ("check-volume", "0", {"extract_bad": "/tmp/x"}, "does not take extract_bad"),
    ("dedup", "0", {"extract": "/tmp/x"}, "does not take extract"),
    ("check-disk", None, {"extract": "/tmp/x"}, "does not take extract"),
    ("collect", "0", {}, "only dry_run: true"),
    ("journal", "0", {"rules": "/etc/passwd"}, 'only "default"'),
    ("diff", "0", {"other_disk": "https://example.com/x.vhd", "other_volume": "0"}, "a saved disk, or one opened"),
    ("check-times", "0", {"history": True, "also": ["/cases/other.img"]}, "saved disk name"),
    ("pageranges", "0", {}, "disk-level"),
    ("journal", None, {}, "needs a volume"),
])
async def test_analysis_options_that_write_or_reach_out_are_refused(call, kind, volume, options, message):
    args = {"disk": "ntfs", "kind": kind, "options": options}
    if volume is not None:
        args["volume"] = volume
    with pytest.raises(ToolFailed, match=message):
        await call("cdexp_run_analysis", **args)


@pytest.mark.parametrize("item", [
    "chain:/nonexistent/unsaved.img:0",   # cdexp splits on the last colon: source "chain:/nonexistent/unsaved.img"
    "http://127.0.0.1:9/evil.vhd",        # taken whole; the saved name "http" is not a prefix licence
    "http:0",
    "ntfs/../x:0",
])
async def test_check_times_also_accepts_only_what_cdexp_would_open_as_a_saved_name(call, item):
    with pytest.raises(ToolFailed, match="saved disk name"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="check-times",
                   options={"history": True, "also": [item]})


@pytest.mark.parametrize("options", [
    {"other_disk": ["x"], "other_volume": "0"},
    {"other_disk": "ntfs", "other_volume": 0},
])
async def test_wrong_option_types_are_refused_not_crashed(call, options):
    with pytest.raises(ToolFailed, match="both strings"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="diff", options=options)
    with pytest.raises(ToolFailed, match="list of strings"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="check-times", options={"also": [1]})


async def test_dot_disk_names_reach_the_disk_route(call):
    for name in (".", ".."):
        with pytest.raises(ToolFailed, match="no_disk"):
            await call("cdexp_disk_info", disk=name)


async def test_error_text_escapes_control_characters(call, indexed_ntfs):
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_stat", disk=indexed_ntfs, volume="0", path="/\x1b[31mnope\u202e\x00")
    text = str(failed.value)
    assert "\\x1b" in text and "\\u202e" in text and "\x1b" not in text and "\x00" not in text


async def test_job_ids_from_an_earlier_cdexp_are_refused(call, cdexp_server, indexed_ntfs):
    started = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="check-volume")
    old = started["job"]["id"]
    await call("cdexp_job_status", job_id=old, wait_seconds=60)
    cdexp_server.stop()
    with pytest.raises(ToolFailed, match="earlier cdexp gui server"):
        await call("cdexp_job_results", job_id=old)
    again = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="check-volume")
    assert again["job"]["id"].split("-")[0] != old.split("-")[0]
    with pytest.raises(ToolFailed, match="not a job ID"):
        await call("cdexp_job_status", job_id="1")


async def test_saved_names_are_accepted_for_diff(call, indexed_ntfs):
    started = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="diff",
                         options={"other_disk": "ntfs", "other_volume": "0"})
    job = await call("cdexp_job_status", job_id=started["job"]["id"], wait_seconds=60)
    assert job["status"] == "done", job


def _rendered(result) -> int:
    """Bytes of a result as the SDK sends it as text."""
    return len(pydantic_core.to_json(result, indent=2, fallback=str))


@pytest.mark.parametrize("name", ["x" * 1000, "\u6587" * 400])  # ASCII, and CJK at 3 bytes a character
def test_pages_fit_the_budget_as_rendered(name):
    entries = [{"path": "/" + name, "name": name, "streams": {}}] * 100
    fitted = _fit(entries)
    assert 0 < len(fitted) < 100
    assert _rendered({"_untrusted": "x" * 200, "entries": fitted}) <= PAGE_BUDGET + 1000


def test_an_oversized_entry_becomes_its_summary_or_a_note():
    huge_streams = {f"stream-{i}-" + "s" * 200: i for i in range(2000)}
    fitted = _fit([{"path": "/a", "name": "a", "ref": 5, "streams": huge_streams}])
    assert len(fitted) == 1 and "oversized" in fitted[0] and _rendered(fitted) <= PAGE_BUDGET
    assert fitted[0]["streams_total"] == 2000
    note = _fit([{"path": "/b" + "p" * PAGE_BUDGET, "name": "b", "ref": 6}])
    assert note[0]["oversized"].startswith("too large") and set(note[0]) == {"path", "ref", "oversized"}


async def test_ls_deleted_only_lists_exactly_the_deleted_files(call, indexed_ntfs, expected):
    page = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big", deleted="only", limit=1000)
    assert {e["name"] for e in page["entries"]} == set(expected["deleted"])
    assert page["total"] == len(expected["deleted"]) and page["next_offset"] is None


async def test_ls_total_on_the_last_page(call, indexed_ntfs):
    page = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big", limit=1000)
    assert page["total"] is None and page["next_offset"]  # the size budget ended this page early
    while page["next_offset"] is not None:
        page = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big", limit=1000,
                          offset=page["next_offset"])
    assert page["total"] == 295


async def test_full_pages_stop_at_the_budget_and_continue(call, indexed_ntfs):
    seen, offset, pages = [], 0, 0
    while offset is not None:
        page = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big", limit=10000, offset=offset,
                          full=True)
        seen += [(e["name"], e["ref"]) for e in page["entries"]]
        offset, pages = page["next_offset"], pages + 1
    assert pages > 1 and len(seen) == len(set(seen)) == 295


async def test_find_deleted_only(call, indexed_ntfs, expected):
    found = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="*.txt", deleted="only", limit=5000)
    assert {e["name"] for e in found["entries"]} == set(expected["deleted"])


@pytest.mark.parametrize("filters, paths", [
    (["truncated-times"], {"/stomped.txt"}),
    (["odd-short-name"], {"/invoice.pdf"}),
    (["ea"], {"/ea.txt", "/eadir"}),
    (["object-id"], {"/objid.txt"}),
])
async def test_find_with_filters_find_the_planted_artefacts(call, indexed_meta, filters, paths):
    everything = await call("cdexp_find", disk=indexed_meta, volume="0")
    found = await call("cdexp_find", disk=indexed_meta, volume="0", with_=filters)
    found_paths = {e["path"] for e in found["entries"]}
    assert paths <= found_paths and found["matched"] < everything["matched"], found
    assert "/Long File Name.txt" not in found_paths


async def test_find_rejects_an_unknown_filter(call, indexed_meta):
    with pytest.raises(ToolFailed):
        await call("cdexp_find", disk=indexed_meta, volume="0", with_=["no-such-filter"])


def _bytes(result) -> bytes:
    return base64.b64decode(result["data"]) if result["encoding"] == "base64" else result["data"].encode()


async def test_read_file_variants_reach_slack(call, indexed_meta, expected_meta):
    size = expected_meta["slack"]["/slack.bin"]["size"]
    plain = await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/slack.bin", max_bytes=1 << 20)
    slack = await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/slack.bin", variant="slack",
                       max_bytes=1 << 20)
    assert plain["bytes"] == size and slack["variant"] == "slack"
    assert 0 < slack["bytes"] < 65536 and (size + slack["bytes"]) % 512 == 0  # to the end of the cluster
    # Record slack, checked against the entry's own record_slack summary from cdexp_stat.
    stat = (await call("cdexp_stat", disk=indexed_meta, volume="0", path="/owned.txt"))["entry"]["ntfs"]
    summary = stat["record_slack"]
    record = _bytes(await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/owned.txt",
                               variant="record-slack"))
    assert len(record) == summary["size"] and sum(1 for b in record if b) == summary["nonzero"]
    counted = await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/owned.txt", variant="record-slack")
    assert counted["nonzero"] == summary["nonzero"]


async def test_no_stream_points_at_stat_for_extended_attributes(call, indexed_meta):
    with pytest.raises(ToolFailed, match="Extended attributes are not streams"):
        await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/ea.txt", stream="PAYLOAD.BIN")


async def test_ls_total_for_a_file_and_past_the_end(call, indexed_ntfs):
    one = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big/renamed-201.txt", offset=5)
    assert (one["count"], one["total"], one["next_offset"]) == (1, 1, None)
    past = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/", offset=1000)
    assert past["count"] == 0 and past["total"] is None


async def test_a_full_page_stays_within_the_budget_as_sent(call, texts, indexed_ntfs):
    page = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big", limit=10000, full=True)
    assert page["next_offset"] and len(texts[-1].encode()) <= PAGE_BUDGET + 2000


async def test_find_under_streams_and_count_only(call, indexed_ntfs):
    other = await call("cdexp_find", disk=indexed_ntfs, volume="0", under="/other", limit=5000)
    assert other["matched"] and all(e["path"].startswith("/other/") for e in other["entries"])
    everything = await call("cdexp_find", disk=indexed_ntfs, volume="0", limit=5000)
    entries_only = await call("cdexp_find", disk=indexed_ntfs, volume="0", streams=False, limit=5000)
    assert any(e.get("stream") for e in everything["entries"])
    assert not any(e.get("stream") for e in entries_only["entries"])
    assert entries_only["matched"] < everything["matched"]
    counted = await call("cdexp_find", disk=indexed_ntfs, volume="0", count_only=True)
    assert counted["matched"] == everything["matched"] and "entries" not in counted


def _server_mode(monkeypatch, server_side: bool):
    async def answer(disk, volume):
        return server_side

    monkeypatch.setattr(srv, "_find_filters_server_side", answer)


async def test_old_cdexp_find_says_its_limit_hit_before_our_filters(call, monkeypatch):
    rows = [{"path": f"/f{i}", "name": f"f{i}", "deleted": False} for i in range(5000)]
    real_get = srv.client.get

    async def truncated(*segments, params=None):
        if segments[-1] != "find":  # the disk's layout, for its fs_type
            return await real_get(*segments, params=params)
        return rows, {"X-Cdexp-Truncated": "1"}

    _server_mode(monkeypatch, False)
    monkeypatch.setattr(srv.client, "get", truncated)
    found = await call("cdexp_find", disk="ntfs", volume="0", deleted="only")
    assert found["matched"] == 0 and found["incomplete"] and "before c5b40e0" in found["warning"]


async def test_new_cdexp_find_gets_the_filters_server_side(call, monkeypatch):
    sent = {}

    async def capture(*segments, params=None):
        sent.update(params or {})
        return [{"path": "/Users/a/x.txt", "deleted": True, "kind": "file"}], {"X-Cdexp-Truncated": "0"}

    _server_mode(monkeypatch, True)
    monkeypatch.setattr(srv.client, "get", capture)
    found = await call("cdexp_find", disk="ntfs", volume="0", deleted="only", under="Users/", kind=["file"],
                       exclude="/.Spotlight*")
    assert sent["deleted"] == "only" and sent["under"] == "/Users" and sent["kind"] == "file"
    assert sent["exclude"] == "/.Spotlight*" and found["matched"] == 1 and not found["incomplete"]


async def test_the_capability_probe_reads_the_real_cdexp(call, indexed_ntfs):
    # The cdexp in use is c5b40e0 or later, so the probe must find the server-side filters, and an
    # `under` search must be complete however many entries the volume has.
    assert await srv._find_filters_server_side("ntfs", "0") is True
    found = await call("cdexp_find", disk=indexed_ntfs, volume="0", under="/other", deleted="exclude")
    assert found["matched"] and all(e["path"].startswith("/other/") for e in found["entries"])


async def test_a_failed_job_says_why_it_has_no_results(call, indexed_ntfs):
    started = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="journal", wait_seconds=30)
    assert started["job"]["status"] == "error" and started["formats"] == ["csv", "json", "bodyfile"]
    assert "untrusted" in started["_untrusted"]
    with pytest.raises(ToolFailed, match="ended with status error: .*change journal"):
        await call("cdexp_job_results", job_id=started["job"]["id"])


async def test_wrong_result_format_lists_the_right_ones(call, indexed_ntfs):
    done = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="index-slack", wait_seconds=30)
    assert done["job"]["status"] == "done"
    with pytest.raises(ToolFailed, match="this job's formats: csv, json, bodyfile"):
        await call("cdexp_job_result_text", job_id=done["job"]["id"], format="txt")


async def test_variants_that_ignore_a_stream_refuse_one(call, indexed_ntfs):
    with pytest.raises(ToolFailed, match="leave stream empty"):
        await call("cdexp_read_file", disk=indexed_ntfs, volume="0", path="/$Secure", stream="$SDS",
                   variant="record-slack")


async def test_triage_finds_every_planted_ntfs_anomaly(call, indexed_meta):
    triage = await call("cdexp_triage", disk=indexed_meta, volume="0")
    assert triage["fs_type"] == "ntfs" and "untrusted" in triage["_untrusted"]
    found = {name: set(a["paths"]) for name, a in triage["anomalies"].items()}
    assert {"/ea.txt", "/eadir"} <= found["unusual-ea"]
    assert found["odd-short-name"] == {"/invoice.pdf"}
    assert found["truncated-times"] == {"/stomped.txt"}
    assert "/objid.txt" in found["object-id"]
    assert any("ram_slack" in s for s in triage["suggested_analyses"])


async def test_triage_counts_deleted_entries(call, indexed_ntfs, expected):
    triage = await call("cdexp_triage", disk=indexed_ntfs, volume="0")
    assert triage["deleted"]["count"] == len(expected["deleted"])
    assert len(triage["deleted"]["paths"]) == 10 and "anomalies" in triage


async def test_triage_on_fat_skips_the_ntfs_checks(call):
    # "fat", the FAT disk for tests that index: "floppy" must stay unindexed, whatever order the tests run in
    label = (await call("cdexp_disk_info", disk="fat"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="fat", volume=label, wait_seconds=30)
    triage = await call("cdexp_triage", disk="fat", volume=label)
    assert triage["fs_type"] != "ntfs" and triage["anomalies_checked"] == ["truncated-times"]
    assert "skipped on this filesystem" in triage["note"] and any("check-disk" in s for s in triage["suggested_analyses"])


async def test_read_files_reads_a_batch_with_errors_per_item(call, indexed_ntfs, expected):
    paths = [f"/big/{name}" for name in expected["deleted"]] + ["/big/no-such-file.txt"]
    batch = await call("cdexp_read_files", disk=indexed_ntfs, volume="0", paths=paths)
    by_path = {item["path"]: item for item in batch["items"]}
    assert batch["not_read"] == [] and len(by_path) == len(paths)
    for name in expected["deleted"]:
        assert by_path[f"/big/{name}"]["data"] == name.removesuffix(".txt").replace("-", " ")
    assert "not_found" in by_path["/big/no-such-file.txt"]["error"]


async def test_read_files_names_max_bytes_each_where_it_cut_an_item(call, indexed_ntfs, expected):
    # Round r1212, item 20: HC r2 took its own max_bytes_each cut for a shared budget.
    paths = [f"/big/{name}" for name in expected["deleted"]]
    whole = {i["path"]: i for i in (await call("cdexp_read_files", disk=indexed_ntfs, volume="0", paths=paths))["items"]}
    assert all(i["truncated"] is False and "truncated_by" not in i for i in whole.values())
    cut = (await call("cdexp_read_files", disk=indexed_ntfs, volume="0", paths=paths, max_bytes_each=4))["items"]
    assert cut and all(i["truncated"] is True and i["truncated_by"] == "max_bytes_each" and i["bytes"] == 4
                       for i in cut)


async def test_read_files_stops_at_the_budget(call, indexed_meta):
    batch = await call("cdexp_read_files", disk=indexed_meta, volume="0", paths=["/slack.bin"] * 100,
                       max_bytes_each=65536)
    assert batch["items"] and "budget" in batch["note"]  # each its share, 1500 bytes at least: not all fit
    assert batch["next_index"] == len(batch["items"]) < 100
    assert batch["not_read"] is None or len(batch["items"]) + len(batch["not_read"]) == 100


async def test_fields_select_what_each_entry_carries(call, indexed_ntfs):
    page = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big", fields=["ref", "deleted"], limit=5)
    assert all(set(e) == {"path", "ref", "deleted"} for e in page["entries"])
    found = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="renamed-*", fields=["size"])
    assert found["entries"] and all(set(e) == {"path", "size"} for e in found["entries"])


async def test_search_file_finds_text_with_offsets(call, indexed_meta):
    found = await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/$MFT", pattern="whose?")
    assert found["reached_end"] and found["stopped"] is None and found["matches"]
    offsets = {m["offset"] for m in found["matches"]}
    read = await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/$MFT", offset=min(offsets),
                      max_bytes=6)
    assert read["data"] == "whose?"
    wide = await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/$MFT", pattern="stomped.txt",
                      encodings=["utf-16le"])
    assert wide["matches"] and all(m["encoding"] == "utf-16le" for m in wide["matches"])


async def test_search_file_scan_cap_is_reported(call, indexed_meta):
    found = await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/$MFT", pattern="zzzz-none",
                       scan_max_bytes=4096)
    assert not found["reached_end"] and found["stopped"] == "scan_max_bytes" and found["scanned_bytes"] == 4096


async def test_hash_files_matches_hashlib_and_refuses_big_files(call, indexed_ntfs):
    import hashlib
    out = await call("cdexp_hash_files", disk=indexed_ntfs, volume="0",
                     paths=["/big/renamed-201.txt", "/$MFT", "/big/none.txt"], max_bytes=4096)
    by_path = {item["path"]: item for item in out["items"]}
    assert by_path["/big/renamed-201.txt"]["sha256"] == hashlib.sha256(b"file 201").hexdigest()
    assert "larger than max_bytes" in by_path["/$MFT"]["error"]
    assert "not_found" in by_path["/big/none.txt"]["error"]


async def test_diff_says_which_side_is_which(call, indexed_ntfs):
    started = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="diff",
                         options={"other_disk": "ntfs", "other_volume": "0"}, wait_seconds=30)
    assert started["sides"]["a"] == "ntfs / 0" and "added (+): in ntfs / 0 but not in ntfs / 0" in started["sides"]["meaning"]


async def test_triage_deleted_count_is_none_when_an_old_cdexp_cut_find_off(call, monkeypatch):
    rows = [{"path": f"/$Extend/f{i}", "name": f"f{i}", "deleted": False} for i in range(5000)]
    real_get = srv.client.get

    async def capped(*segments, params=None):
        if segments[-1] == "find" and not (params or {}).get("with"):
            return rows, {"X-Cdexp-Truncated": "1"}
        return await real_get(*segments, params=params)

    _server_mode(monkeypatch, False)
    monkeypatch.setattr(srv.client, "get", capped)
    triage = await call("cdexp_triage", disk="meta", volume="0")
    assert triage["deleted"]["count"] is None and "not countable" in triage["deleted"]["note"]


async def test_triage_counts_a_deleted_file_once_not_per_stream(call, monkeypatch):
    rows = [{"path": "/a.txt", "deleted": True}, {"path": "/a.txt", "deleted": True, "stream": "s1"},
            {"path": "/a.txt", "deleted": True, "stream": "s2"}]
    real_get = srv.client.get

    async def streams(*segments, params=None):
        if segments[-1] == "find" and not (params or {}).get("with"):
            return rows, {"X-Cdexp-Truncated": "0"}
        return await real_get(*segments, params=params)

    _server_mode(monkeypatch, True)
    monkeypatch.setattr(srv.client, "get", streams)
    triage = await call("cdexp_triage", disk="meta", volume="0")
    assert triage["deleted"]["count"] == 1


async def test_fields_keep_stream_rows_distinct(call, indexed_meta):
    found = await call("cdexp_find", disk=indexed_meta, volume="0", fields=["size"], limit=5000)
    stream_rows = [e for e in found["entries"] if "stream" in e]
    assert stream_rows and all(e["stream"] for e in stream_rows)


async def test_fields_reject_unknown_names(call, indexed_meta):
    with pytest.raises(ToolFailed):
        await call("cdexp_find", disk=indexed_meta, volume="0", fields=["sizee"])


async def test_read_files_whole_result_stays_within_the_budget(call, texts, indexed_meta):
    long_paths = ["/" + "d" * 240 + f"/missing-{i}.txt" for i in range(100)]
    out = await call("cdexp_read_files", disk=indexed_meta, volume="0", paths=long_paths)
    assert len(texts[-1].encode()) <= PAGE_BUDGET + 2000
    assert out["next_index"] == len(out["items"]) < 100
    assert out["not_read"] is None or len(out["items"]) + len(out["not_read"]) == 100
    big = await call("cdexp_read_files", disk=indexed_meta, volume="0", paths=["/$MFT", "/slack.bin"],
                     max_bytes_each=65536, encoding="base64")
    assert len(texts[-1].encode()) <= PAGE_BUDGET + 2000 and "cut_to_fit" in big["items"][0]


async def test_hash_files_lists_only_what_it_did_not_read(call, texts, indexed_ntfs, expected):
    paths = [f"/big/{name}" for name in expected["deleted"]] * 2 + ["/" + "q" * 390 + str(i) for i in range(20)]
    out = await call("cdexp_hash_files", disk=indexed_ntfs, volume="0", paths=paths)
    assert len(texts[-1].encode()) <= PAGE_BUDGET + 2000
    assert all("sha256" in item or "error" in item for item in out["items"])
    if out["next_index"] is not None:
        assert out["next_index"] == len(out["items"])


async def test_old_cdexp_fallback_matches_cdexps_own_rules(call, monkeypatch):
    rows = [{"path": "/BÜCHER/x.txt", "deleted": False, "kind": "file"},
            {"path": "/Users/a.txt", "deleted": False, "kind": "file"},
            {"path": "/users/b.txt", "deleted": False, "kind": "file"}]
    real_get = srv.client.get

    async def old_find(*segments, params=None):
        if segments[-1] == "find":
            return rows, {"X-Cdexp-Truncated": "0"}
        return await real_get(*segments, params=params)

    _server_mode(monkeypatch, False)
    monkeypatch.setattr(srv.client, "get", old_find)
    kept = await call("cdexp_find", disk="meta", volume="0", exclude="/Bücher*")
    assert "/BÜCHER/x.txt" not in {e["path"] for e in kept["entries"]}  # Unicode case, as cdexp's exclude
    ntfs = await call("cdexp_find", disk="meta", volume="0", under="/users")
    assert {e["path"] for e in ntfs["entries"]} == {"/Users/a.txt", "/users/b.txt"}  # NTFS: any case


@pytest.mark.parametrize("features, expected", [(["find-filters", "timezone"], True), (["timezone"], False)])
async def test_declared_features_decide_without_a_probe(monkeypatch, features, expected):
    calls = []

    async def info(*segments, params=None):
        calls.append(segments)
        if segments == ("info",):
            return {"version": "x", "features": features}, {}
        raise AssertionError("no probe when features are declared")

    monkeypatch.setattr(srv.client, "get", info)
    monkeypatch.setattr(srv, "_server_filters", {})
    assert await srv._find_filters_server_side("ntfs", "0") is expected and calls == [("info",)]


async def test_search_file_regex_defaults_to_utf8_and_is_multiline(call, indexed_meta):
    found = await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/$MFT", pattern=r"^.{0,3}whose\?",
                       regex=True)
    assert found["encodings"] == ["utf-8"]
    stopped = await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/$MFT", pattern="FILE",
                         max_matches=1)
    assert stopped["stopped"] == "max_matches" and not stopped["reached_end"] and len(stopped["matches"]) == 1


async def test_strings_min_length_cuts_noise(call, indexed_meta):
    short = await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/$MFT", encoding="strings",
                       max_bytes=16384)
    long = await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/$MFT", encoding="strings",
                      max_bytes=16384, strings_min_length=12)
    assert len(long["strings"]) < len(short["strings"]) and all(len(s["text"]) >= 12 for s in long["strings"])


async def test_a_read_timeout_says_cdexp_is_still_working(monkeypatch, cdexp_server):
    import httpx

    from clouddiskexplorer_mcp.client import CdexpApiError

    error = srv.client._unreachable(httpx.ReadTimeout("slow"))
    assert isinstance(error, CdexpApiError) and error.code == "timeout" and "still running" in error.message


async def test_decode_time_tool_converts_and_reports_bad_values(call):
    out = await call("cdexp_decode_time", values=["0081c262b85ecd01", "zz"], format="filetime", byte_order="le")
    assert out["items"][0]["utc"] == "2012-07-10T16:23:48.752Z" and "cannot read it" in out["items"][1]["error"]


async def _winreg(call) -> str:
    disks = {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}
    if "winreg" not in disks:
        pytest.skip("cdexp's tests/hivewriter.py is not available")
    await call("cdexp_index_volume", disk="winreg", volume="0", wait_seconds=30)
    return "winreg"


async def test_registry_reads_a_key_with_signed_dwords_and_times(call):
    disk = await _winreg(call)
    key = await call("cdexp_registry", disk=disk, volume="0", hive="/Windows/System32/config/SYSTEM",  # an archive: case matters,
                     key="ControlSet001/Control/TimeZoneInformation")
    values = {v["name"]: v for v in key["values"]}
    assert values["StandardName"]["data"] == "Central Standard Time" and values["Bias"]["data"] == 360
    assert values["DaylightBias"]["signed"] == -60 and "signed" not in values["Bias"]
    assert values["StandardStart"]["type"] == "REG_BINARY" and values["StandardStart"]["data"].startswith("00000a00")
    assert key["written_utc"].startswith("2004-08-19T17:20:02.749") and "untrusted" in key["_untrusted"]


async def test_registry_root_lists_subkeys_and_pages(call):
    disk = await _winreg(call)
    root = await call("cdexp_registry", disk=disk, volume="0", hive="/Windows/System32/config/SYSTEM")
    assert {s["name"] for s in root["subkeys"]} == {"Select", "ControlSet001"} and root["subkeys_total"] == 2
    one = await call("cdexp_registry", disk=disk, volume="0", hive="/Windows/System32/config/SYSTEM", limit=1)
    assert len(one["subkeys"]) == 1 and one["next_subkey_offset"] == 1


async def test_registry_reads_every_subkeys_values_in_one_call(call):
    disk = await _winreg(call)
    hive, key = "/Windows/System32/config/SYSTEM", "ControlSet001/Programs"
    out = await call("cdexp_registry", disk=disk, volume="0", hive=hive, key=key, subkey_values=True,
                     value_names=["DisplayName", "DisplayVersion", "InstallDate"])
    subkeys = {s["name"]: s for s in out["subkeys"]}
    alpha = {v["name"]: v for v in subkeys["Alpha"]["values"]}
    assert set(alpha) == {"DisplayName", "DisplayVersion", "InstallDate"} and alpha["DisplayVersion"]["data"] == "1.2"
    assert alpha["InstallDate"]["time_utc"] == "2004-08-19T22:48:27Z"  # decoded as the key's own values are
    assert [v["data"] for v in subkeys["Beta"]["values"]] == ["Beta Tool"]  # names compared ignoring case
    assert subkeys["Empty"]["values"] == [] and subkeys["Empty"]["values_total"] == 0
    every = await call("cdexp_registry", disk=disk, volume="0", hive=hive, key=key, subkey_values=True)
    beta = {v["name"]: v for v in next(s for s in every["subkeys"] if s["name"] == "Beta")["values"]}
    assert beta["Flags"]["signed"] == -60 and len(next(s for s in every["subkeys"] if s["name"] == "Alpha")["values"]) == 4
    plain = await call("cdexp_registry", disk=disk, volume="0", hive=hive, key=key)
    assert all("values" not in s for s in plain["subkeys"])
    assert out["values_total"] == plain["values_total"] and "values_in_key" not in out  # subkeys' values only
    # Round r1112: without subkey_values, value_names chooses among the key's own values (it was refused).
    every_own = await call("cdexp_registry", disk=disk, volume="0", hive=hive, key="Select")
    own = await call("cdexp_registry", disk=disk, volume="0", hive=hive, key="Select", value_names=["current"])
    assert [v["name"] for v in own["values"]] == ["Current"] and own["values_total"] == 1
    assert own["values_in_key"] == every_own["values_total"] > 1 and "values_in_key" not in every_own


async def test_registry_subkey_values_bounded_and_one_failure_is_its_own(call, monkeypatch):
    import types
    from clouddiskexplorer_mcp.client import CdexpApiError
    real_get = srv.client.get
    names = [f"App{i:03}" for i in range(60)] + ["a/b"]
    asked: list[str] = []
    gone: list[bool] = []
    await _older(monkeypatch, srv.REG_SEGMENTS_FEATURE)  # key paths: a/b cannot be named (segments: below)

    async def stub(*segments, params=None):
        if segments[-1] != "registry":
            return await real_get(*segments, params=params)
        key = (params or {}).get("key", "")
        if key == "Uninstall":
            return {"key": key, "written": None, "values": [],
                    "subkeys": [{"name": n, "written": None} for n in ["a/b", *names[:-1]]]}, {}
        asked.append(key)
        if key.endswith("App001"):
            raise CdexpApiError(500, "read_failed", "cannot read that key")
        if key.endswith("App002") and gone:
            raise CdexpApiError(0, "timeout", "cdexp gui did not answer within 600 s")
        return {"key": key, "written": None, "subkeys": [],
                "values": [{"name": "DisplayName", "type": "REG_SZ", "data": "x" * 2000}] * 4}, {}

    monkeypatch.setattr(srv.client, "get", stub)
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/x", key="Uninstall", subkey_values=True)
    first = out["subkeys"][0]
    assert "values_error" in first and "values" not in first and not any("a/b" in k for k in asked)  # never as a, b
    assert out["subkeys"][2]["values_error"].endswith("[read_failed]") and out["subkeys"][3]["values_total"] == 4
    assert len(asked) <= srv.REG_SUBKEY_VALUES_MAX and asked[0] == "Uninstall\\App000"
    assert out["next_subkey_offset"] == len(out["subkeys"]) < 50  # the page budget, then subkey_offset goes on
    assert srv._size(out) <= srv.PAGE_BUDGET
    rest = await call("cdexp_registry", disk="ntfs", volume="0", hive="/x", key="Uninstall", subkey_values=True,
                      subkey_offset=out["next_subkey_offset"])
    assert rest["subkeys"][0]["name"] == names[len(out["subkeys"]) - 1]
    gone.append(True)  # cdexp itself not answering is not one subkey's error: the call fails
    with pytest.raises(ToolFailed, match="did not answer"):
        await call("cdexp_registry", disk="ntfs", volume="0", hive="/x", key="Uninstall", subkey_values=True)
    gone.clear()

    clock = iter(range(0, 10_000, 100))
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: next(clock)))
    timed = await call("cdexp_registry", disk="ntfs", volume="0", hive="/x", key="Uninstall", subkey_values=True,
                       value_names=["Nothing"])
    assert timed["stopped"] == "max_seconds" and len(timed["subkeys"]) == 1 and timed["next_subkey_offset"] == 1


@pytest.mark.parametrize("named", [False, True])
async def test_registry_subkey_values_never_reads_another_key_for_an_empty_or_case_twin_name(call, monkeypatch, named):
    real = srv.client.get
    asked: list[str] = []
    await _older(monkeypatch, srv.REG_CASE_FEATURE)  # a cdexp before a826212: its lookup ignored case
    if not named:
        await _older(monkeypatch, srv.REG_SEGMENTS_FEATURE)

    async def get(*segments, params=None):
        if segments[-1] != "registry":
            return await real(*segments, params=params)
        # As cdexp's key_json: empty parts are dropped, and the hive's lookup ignores case.
        if "segments" in (params or {}):
            key = "\\".join(json.loads(params["segments"]))
        else:
            key = "\\".join(p for p in (params or {}).get("key", "").replace("/", "\\").split("\\") if p)
        asked.append(key)
        if key.casefold() == "uninstall":
            return {"path": key, "written": None, "values": [{"name": "ParentOnly", "type": "REG_SZ", "data": "x"}],
                    "subkeys": [{"name": n, "written": None} for n in ("", "Run", "Other", "RUN")]}, {}
        return {"path": key, "written": None, "subkeys": [], "values": [{"name": "Mine", "type": "REG_SZ", "data": key}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/x", key="Uninstall", subkey_values=True)
    empty, run, other, upper = out["subkeys"]
    assert empty["values_error"] == srv.REG_SUBKEY_NOTES["empty"] and "values" not in empty
    assert run["values_error"] == upper["values_error"] == srv.REG_SUBKEY_NOTES["case"]
    assert [v["data"] for v in other["values"]] == ["Uninstall\\Other"] and asked == ["Uninstall", "Uninstall\\Other"]
    # A twin on another page still counts.
    page = await call("cdexp_registry", disk="ntfs", volume="0", hive="/x", key="Uninstall", subkey_values=True,
                      subkey_offset=3)
    assert page["subkeys"][0]["values_error"] == srv.REG_SUBKEY_NOTES["case"]


async def test_registry_errors_pass_through(call):
    disk = await _winreg(call)
    with pytest.raises(ToolFailed, match="no_key"):
        await call("cdexp_registry", disk=disk, volume="0", hive="/Windows/System32/config/SYSTEM", key="No/Such")


async def test_timezone_finds_a_system_hive_in_an_archive(call):
    # cdexp dad5f6e and later search every volume for .../System32/config/SYSTEM, whatever its filesystem.
    disk = await _winreg(call)
    out = await call("cdexp_timezone", disk=disk, volume="0")
    windows = [f for f in out["found"] if f.get("source") == "Windows registry"]
    assert windows and windows[0]["name"] == "Central Standard Time"
    assert windows[0]["standard_offset_utc"] == "UTC-06:00" and windows[0]["active_offset_utc"] == "UTC-05:00"
    assert windows[0]["artifact"].endswith("System32/config/SYSTEM")


async def test_timezone_formats_offsets_and_times(call, monkeypatch):
    finding = {"source": "Windows registry", "name": "Central Standard Time", "standard_offset": -360,
               "daylight_offset": -300, "active_offset": -300, "written": "1093453543000000000"}
    exfat = {"source": "exFAT timestamps", "offsets": {"240": 383, "-240": 47}, "without_offset": 0}
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "timezone":
            return {"volume": "0", "fs_type": "ntfs", "found": [finding, exfat]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    out = await call("cdexp_timezone", disk="ntfs", volume="0")
    windows, offsets = out["found"]
    assert windows["standard_offset_utc"] == "UTC-06:00" and windows["active_offset_utc"] == "UTC-05:00"
    assert windows["written_utc"] == "2004-08-25T17:05:43Z"
    assert offsets["offsets_utc"] == {"UTC+04:00": 383, "UTC-04:00": 47}


async def test_new_routes_need_the_feature(call, monkeypatch):
    async def old_info(*segments, params=None):
        return {"version": "old"}, {}

    monkeypatch.setattr(srv.client, "get", old_info)
    with pytest.raises(ToolFailed, match="no registry support"):
        await call("cdexp_registry", disk="ntfs", volume="0", hive="/x")


async def test_open_inner_browses_an_image_inside_a_saved_disk_and_closes_it(call):
    await call("cdexp_index_volume", disk="case", volume="0", wait_seconds=30)
    opened = await call("cdexp_open_inner", disk="case", volume="0", path="/evidence/usb.img")
    name = opened["name"]
    assert name.startswith("inner-") and opened["transient"] and opened["volumes"]
    assert (await call("cdexp_open_inner", disk="case", volume="0", path="/evidence/usb.img"))["name"] == name
    listed = {d["name"]: d for d in (await call("cdexp_list_disks"))["disks"]}
    assert listed[name].get("transient") is True
    assert "clock" in opened["times_note"]
    label = opened["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=name, volume=label, wait_seconds=30)
    root = await call("cdexp_ls", disk=name, volume=label)
    assert "README.TXT" in {e["name"] for e in root["entries"]}
    await call("cdexp_close_inner", disk=name)
    assert name not in {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}


async def test_open_inner_warns_when_nothing_inside_is_recognised(call, monkeypatch):
    real_post = srv.client.post

    async def raw(*segments, body=None):
        if segments[-1] == "open-inner":
            return {"name": "inner-0123456789ab", "transient": True,
                    "volumes": [{"label": "0", "fs_type": None, "description": "whole disk"}]}
        return await real_post(*segments, body=body)

    async def features():
        return ["open-inner"]

    monkeypatch.setattr(srv.client, "post", raw)
    monkeypatch.setattr(srv, "_features", features)
    opened = await call("cdexp_open_inner", disk="case", volume="0", path="/VM.vmdk")
    assert "no volume has a recognised filesystem" in opened["warning"] and "locked_note" not in opened


async def test_close_inner_never_removes_a_saved_disk(call):
    with pytest.raises(ToolFailed, match="not a transient disk"):
        await call("cdexp_close_inner", disk="ntfs")
    assert "ntfs" in {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}


async def test_close_inner_refuses_a_name_a_saved_disk_shares(call, monkeypatch):
    # A saved disk can be named like a transient one (inner-<hex>): then the name is never deleted here.
    deleted = []

    async def both(*segments, params=None):
        return [{"name": "inner-3f9a1c0e2b7d", "transient": True}, {"name": "inner-3f9a1c0e2b7d"}], {}

    async def delete(*args, **kwargs):
        deleted.append(args)
        return {}, {}

    monkeypatch.setattr(srv.client, "get", both)
    monkeypatch.setattr(srv.client, "request", delete)
    with pytest.raises(ToolFailed, match="not a transient disk"):
        await call("cdexp_close_inner", disk="inner-3f9a1c0e2b7d")
    assert deleted == []


async def test_timezone_says_which_finding_to_use(call, monkeypatch):
    found = [{"source": "Windows registry", "location": "system", "artifact": "/Windows/System32/config/SYSTEM",
              "name": "Pacific Standard Time", "standard_offset": -480, "active_offset": -420},
             {"source": "Windows registry", "location": "elsewhere", "artifact": "/Users/x/SYSTEM",
              "name": "UTC", "standard_offset": 0, "active_offset": 0}]
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "timezone":
            return {"volume": "0", "fs_type": "ntfs", "found": [dict(f) for f in found]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    out = await call("cdexp_timezone", disk="ntfs", volume="0")
    assert out["use"].startswith("found[0],") and "UTC-07:00" in out["use"]
    assert "Pacific" not in out["use"] and "/Windows" not in out["use"]  # no text from the evidence
    assert "claim to corroborate" in out["caution"]


async def test_a_small_file_with_more_matches_than_asked_says_so(call, indexed_meta):
    found = await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/owned.txt", pattern=".",
                       regex=True, max_matches=2)
    assert len(found["matches"]) == 2 and found["stopped"] == "max_matches"
    exact = await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/owned.txt", pattern=".",
                       regex=True, max_matches=6)
    assert len(exact["matches"]) == 6 and exact["stopped"] is None and exact["reached_end"]


async def test_hash_files_never_hashes_what_it_then_drops(call, monkeypatch, indexed_ntfs, expected):
    tickets = []
    real_post = srv.client.post

    async def counting(*segments, body=None):
        if segments[-1] == "download-ticket":
            tickets.append(body["path"])
        return await real_post(*segments, body=body)

    monkeypatch.setattr(srv.client, "post", counting)
    paths = ["/big/" + "x" * 300 + str(i) for i in range(60)] + [f"/big/{name}" for name in expected["deleted"]]
    out = await call("cdexp_hash_files", disk=indexed_ntfs, volume="0", paths=paths)
    hashed = [item["path"] for item in out["items"] if "sha256" in item]
    assert out["next_index"] is not None  # the budget was reached
    assert len(tickets) == len(hashed)  # every file read is in the result


async def test_token_never_reaches_a_tool_result(call, cdexp_server, seen_tokens, monkeypatch):
    """conftest's `call` looks for the token in every result and error of the suite: here, that it would find one."""
    await call("cdexp_list_disks")
    token = cdexp_server.connection()[1]
    assert token in seen_tokens and len(token) > 20 and token not in repr(cdexp_server)

    async def leaky(*_a, **_k):
        return [{"name": "d", "description": f"http://127.0.0.1/#token={token}"}], {}

    async def failing(*_a, **_k):
        raise srv.CdexpApiError(500, "error", f"no answer from {token}")
    for get in (leaky, failing):
        monkeypatch.setattr(srv.client, "get", get)
        with pytest.raises(AssertionError, match="token is in the result"):
            await call("cdexp_list_disks")


# -- Windows accounts and network settings (cdexp 2f45384) -----------------------------------------

async def _winsys(call) -> str:
    disks = {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}
    if "winsys" not in disks:
        pytest.skip("cdexp's tests/test_winsys.py is not available")
    await call("cdexp_index_volume", disk="winsys", volume="0", wait_seconds=30)
    return "winsys"


async def test_accounts_decode_the_sam_and_date_it(call):
    out = await call("cdexp_accounts", disk=await _winsys(call), volume="0")
    finding, = out["found"]
    assert finding["location"] == "system" and finding["machine_sid"] == "S-1-5-21-2000478354-688789844-1708537768"
    evil = next(u for u in finding["users"] if u["name"] == "Mr. Evil")
    assert evil["logon_count"] == 15 and evil["last_logon_utc"].startswith("2004-08-27T15:08:23.")
    assert "Administrators" in evil["groups"] and "untrusted" in out["_untrusted"]
    # The SAM's V values hold a stand-in NT hash, bytes A0..AF (cdexp's test_winsys.NT_HASH): never read out.
    text = str(out).lower()
    assert bytes(range(0xA0, 0xB0)).hex() not in text and "oKGio6Sl" not in str(out)


async def test_network_gives_adapters_and_local_profile_times(call):
    out = await call("cdexp_network", disk=await _winsys(call), volume="0")
    finding, = out["found"]
    assert finding["computer_name"] == "DESKTOP-1"
    wifi = finding["adapters"][0]
    assert wifi["addresses"] == ["192.168.1.19"] and wifi["lease_obtained_utc"] == "2023-01-06T16:38:26Z"
    profile, = finding["profiles"]
    assert profile["last_connected_local"] == "2023-01-06 09:37:28" and "last_connected_local_utc" not in profile


def test_long_lists_are_trimmed_to_a_page():
    data = {"found": [{"profiles": [{"name": "x" * 200, "n": i} for i in range(1000)], "adapters": [{}]}]}
    srv._trim_lists(data, ("profiles", "adapters"))
    finding = data["found"][0]
    assert srv._size(data) <= PAGE_BUDGET and finding["profiles_total"] == 1000 and data["trimmed"]
    assert finding["profiles"] == [{"name": "x" * 200, "n": i} for i in range(len(finding["profiles"]))]


async def test_utc_offset_filter_needs_a_cdexp_that_has_it(call, indexed_ntfs, monkeypatch):
    async def none():
        return []
    monkeypatch.setattr(srv, "_features", none)
    for kwargs in ({"utc_offset": "+04:00"}, {"with_": ["mixed-utc-offsets"]}):
        with pytest.raises(ToolFailed, match="no utc-offsets support"):
            await call("cdexp_find", disk=indexed_ntfs, volume="0", **kwargs)


async def _all_found(call, **kwargs) -> list[dict]:
    rows, offset = [], 0
    while offset is not None:
        page = await call("cdexp_find", limit=5000, offset=offset, **kwargs)
        rows += page["entries"]
        offset = page["next_offset"]
    return rows


async def test_utc_offset_filter_matches_the_offsets_cdexp_shows(call):
    if "utc-offsets" not in (await srv._features() or []):
        pytest.skip("this cdexp has no utc-offsets")
    await call("cdexp_index_volume", disk="exfat", volume="0", wait_seconds=60)
    seen: dict[str, set] = {}
    for row in await _all_found(call, disk="exfat", volume="0", fields=["kind"]):
        if row["path"] == "/":  # the root has no directory entry, so no recorded times or offsets
            continue
        entry = (await call("cdexp_stat", disk="exfat", volume="0", path=row["path"]))["entry"]
        for minutes in (entry.get("utc_offsets") or {}).values():
            seen.setdefault("none" if minutes is None else f"{'+' if minutes >= 0 else '-'}"
                            f"{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}", set()).add(row["path"])
    assert seen, "the exFAT image's entries carry no utc_offsets"
    for offset, paths in seen.items():
        found = await _all_found(call, disk="exfat", volume="0", utc_offset=offset, fields=["kind"])
        assert {e["path"] for e in found} == paths, offset


async def test_timezone_of_an_android_phone(call):
    await call("cdexp_index_volume", disk="android", volume="0", wait_seconds=30)
    out = await call("cdexp_timezone", disk="android", volume="0")
    phone, = [f for f in out["found"] if f["source"] == "Android property"]
    assert phone["name"] == "America/New_York" and phone["offset_then_utc"] == "UTC-04:00"
    assert phone["written_utc"] == "2018-04-03T13:09:54Z" and phone["auto_time_zone"] is True
    assert out["use"].startswith(f"found[{out['found'].index(phone)}], the Android property setting")
    assert "UTC-04:00 when written" in out["use"] and "New_York" not in out["use"]
    assert "auto_time_zone" in out["caution"]


async def test_timezone_of_an_iphone(call):
    await call("cdexp_index_volume", disk="ios", volume="0", wait_seconds=30)
    out = await call("cdexp_timezone", disk="ios", volume="0")
    phone, = [f for f in out["found"] if f["source"] == "iOS"]
    assert phone["name"] == "Europe/Paris" and phone["settings_city"] == "Paris"
    assert phone["offset_then_utc"] == "UTC+02:00" and phone["standard_offset_utc"] == "UTC+01:00"
    assert out["use"] == f"found[{out['found'].index(phone)}], the iOS setting (UTC+02:00 when written)"
    assert "caution" not in out


async def test_zones_that_disagree_are_not_chosen_between(call, monkeypatch):
    found = [{"source": "Android property", "artifact": "/property/persist.sys.timezone", "name": "Asia/Kolkata",
              "standard_offset": 330, "offset_then": 330},
             {"source": "Unix zoneinfo", "artifact": "/etc/localtime", "name": "UTC", "standard_offset": 0},
             {"source": "iOS", "artifact": None, "error": "unreadable", "notes": []}]
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "timezone":
            return {"volume": "0", "fs_type": "ext", "found": [dict(f) for f in found]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    out = await call("cdexp_timezone", disk="ntfs", volume="0")
    assert "use" not in out and "found[0], found[1] disagree" in out["caution"] and "Asia" not in out["caution"]
    found[1]["name"] = "Asia/Kolkata"
    out = await call("cdexp_timezone", disk="ntfs", volume="0")
    assert out["use"] == "found[0], the Android property setting (UTC+05:30 when written)" and "caution" not in out
    found[1]["location"] = "elsewhere"  # a copy anywhere is no vote, for or against
    found[1]["name"] = "UTC"
    out = await call("cdexp_timezone", disk="ntfs", volume="0")
    assert out["use"].startswith("found[0],") and "disagree" not in out["caution"]


async def test_read_bytes_of_a_disk_and_a_file_system_at_an_offset(call):
    boot = await call("cdexp_read_bytes", disk="hidden", offset="0x100000", length=64)
    assert boot["read"] == 64 and boot["offset"] == 1 << 20 and boot["volume"] is None
    assert boot["hexdump"][0].startswith("000000100000") and len(boot["hexdump"]) == 4
    zeros = await call("cdexp_read_bytes", disk="hidden", offset="0", length=4096, encoding="base64")
    assert zeros["nonzero"] == 0 and zeros["read"] == 4096
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    assert "README.TXT" in {e["name"] for e in (await call("cdexp_ls", disk="hidden", volume=label))["entries"]}
    inside = await call("cdexp_read_bytes", disk="hidden", volume=label, offset="510", length=2, encoding="hex")
    assert inside["data"] == "55aa" and inside["offset"] == 510  # the boot sector's signature, from the volume's start
    size = (1 << 20) + 1474560
    assert boot["size"] == size
    end = await call("cdexp_read_bytes", disk="hidden", offset=str(size - 3), length=16, encoding="hex")
    assert end["read"] == 3 and len(end["data"]) == 6  # the read stops at the end of the disk


async def test_read_bytes_limits(call):
    with pytest.raises(ToolFailed, match="at most 4096"):
        await call("cdexp_read_bytes", disk="hidden", offset="0", length=8192)
    for offset in ("-1", "1e3", "0x", "007", "12 "):
        with pytest.raises(ToolFailed):
            await call("cdexp_read_bytes", disk="hidden", offset=offset)


async def test_hexdump_is_made_here_and_matches_cdexps(call):
    # Lines built from the bytes, not taken from cdexp; they agree with cdexp's own, a short last line included.
    for volume, offset in (("", "1048570"), ("at:1048576", "0x1f0")):
        ours = await call("cdexp_read_bytes", disk="hidden", volume=volume, offset=offset, length=40)
        params = {"offset": offset, "length": 40, **({"volume": volume} if volume else {})}
        theirs, _ = await srv.client.get("disks", "hidden", "bytes", params=params)
        assert ours["hexdump"] == theirs["hex"] and len(ours["hexdump"]) == 3
    assert ours["hexdump"][0].startswith("0000000001f0")  # counted from the volume's first byte
    assert ours["hexdump"][2].startswith("000000000210") and ours["hexdump"][2].count("|") == 2


async def test_raw_reads_are_cut_to_fit_a_page(call):
    out = await call("cdexp_read_bytes", disk="hidden", offset="0", length=65536, encoding="base64")
    assert out["read"] == 65536 and out["returned"] < 65536 and "offset" in out["cut_to_fit"]
    import base64 as b64
    assert len(b64.b64decode(out["data"])) == out["returned"]
    small = await call("cdexp_read_bytes", disk="hidden", offset="0", length=1024, encoding="hex")
    assert small["returned"] == 1024 and "cut_to_fit" not in small


async def _timezone_with(call, monkeypatch, found):
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "timezone":
            return {"volume": "0", "fs_type": "ext", "found": [dict(f) for f in found]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    return await call("cdexp_timezone", disk="ntfs", volume="0")


async def test_a_system_hive_that_other_evidence_contradicts_is_flagged(call, monkeypatch):
    planted = {"source": "Windows registry", "location": "system", "artifact": "/Windows/System32/config/SYSTEM",
               "name": "UTC", "standard_offset": 0, "active_offset": 0}
    phone = {"source": "Android property", "artifact": "/property/persist.sys.timezone", "name": "Asia/Kolkata",
             "standard_offset": 330, "offset_then": 330}
    out = await _timezone_with(call, monkeypatch, [planted, phone])
    assert out["use"].startswith("found[0],") and "found[1] disagree with found[0]" in out["caution"]
    winnt = {**planted, "artifact": "/WINNT/system32/config/SYSTEM", "standard_offset": -300, "active_offset": -300}
    out = await _timezone_with(call, monkeypatch, [planted, winnt])
    assert "found[1] disagree with found[0]" in out["caution"]
    out = await _timezone_with(call, monkeypatch, [planted, {**phone, "standard_offset": 0, "name": "UTC"}])
    assert "caution" not in out  # agreement is no cause for alarm


async def test_without_an_active_offset_use_says_standard(call, monkeypatch):
    out = await _timezone_with(call, monkeypatch, [{"source": "Windows registry", "location": "system",
                                                    "name": "Pacific Standard Time", "standard_offset": -480,
                                                    "active_offset": None}])
    assert out["use"] == "found[0], the system's own Windows setting (standard UTC-08:00)"


async def test_hexdump_never_takes_cdexps_lines(call, monkeypatch):
    async def stub(*segments, params=None):
        return {"volume": None, "offset": 0, "length": 3, "size": 3, "read": 3, "base64": "G1sx",
                "hex": ["\x1b[31m forged"]}, {}

    async def features():
        return ["raw-read"]

    monkeypatch.setattr(srv.client, "get", stub)
    monkeypatch.setattr(srv, "_features", features)
    out = await call("cdexp_read_bytes", disk="x", offset="0", length=3)
    line, = out["hexdump"]
    assert line.startswith("000000000000  1b 5b 31 ") and line.endswith("|.[1|") and "\x1b" not in line


# -- cdexp_search_files ------------------------------------------------------------------------------

BIG = {"disk": "ntfs", "volume": "0", "under": "/big"}


async def test_search_files_finds_text_across_files_selected_by_name(call, indexed_ntfs):
    found = await call("cdexp_search_files", **BIG, pattern="file 10", name="file-10?.txt")
    paths = [f["path"] for f in found["files"]]
    assert paths == [f"/big/file-10{i}.txt" for i in range(10)] and found["files_with_matches"] == 10
    assert found["files_scanned"] == found["selected"] == 10 and found["stopped"] is None
    assert all(f["matches"][0]["offset"] == 0 and f["matches"][0]["match"] == "file 10" for f in found["files"])
    assert found["_untrusted"] and found["next_offset"] is None and found["files_skipped"] == []
    deleted = await call("cdexp_search_files", **BIG, pattern="file", name="file-10?.txt", deleted="only")
    assert [f["path"] for f in deleted["files"]] == paths[1:] and all(f["deleted"] for f in deleted["files"])
    kept = await call("cdexp_search_files", **BIG, pattern="file", name="file-10?.txt", exclude="*/file-105.txt")
    assert [f["path"] for f in kept["files"]] == [p for p in paths if not p.endswith("105.txt")]
    # A file without a match is counted, not listed.
    one = await call("cdexp_search_files", **BIG, pattern="file 107", name="file-10?.txt")
    assert [f["path"] for f in one["files"]] == ["/big/file-107.txt"] and one["files_scanned"] == 10


async def test_search_files_selects_files_once_not_directories_or_streams(call, indexed_meta):
    everything = await call("cdexp_find", disk=indexed_meta, volume="0", limit=5000)
    files_only = await call("cdexp_find", disk=indexed_meta, volume="0", kind=["file"], streams=False, limit=5000)
    assert any(e["kind"] == "dir" for e in everything["entries"]) and any(e.get("stream") for e in everything["entries"])
    found = await call("cdexp_search_files", disk=indexed_meta, volume="0", pattern="zzzz-none", max_files=500)
    assert found["selected"] == files_only["matched"] and found["stopped"] is None
    assert found["files_scanned"] + len(found["files_skipped"]) == found["selected"]


async def test_search_files_caps_stop_the_run_and_say_where_to_resume(call, indexed_ntfs):
    first = await call("cdexp_search_files", **BIG, pattern="file", name="file-1*.txt", max_files=3)
    assert (first["stopped"], first["next_offset"], first["files_scanned"]) == ("max_files", 3, 3)
    after = await call("cdexp_search_files", **BIG, pattern="file", name="file-1*.txt", max_files=1, offset=3)
    assert [f["path"] for f in after["files"]] == ["/big/file-103.txt"]
    total = await call("cdexp_search_files", **BIG, pattern="file", name="file-1*.txt", max_total_matches=3)
    assert (total["stopped"], total["next_offset"], total["matches"], len(total["files"])) == ("max_total_matches", 3, 3, 3)
    assert any("max_total_matches" in n for n in total["notes"])
    # The total cuts a file short: that file says so, and the run resumes after it.
    cut = await call("cdexp_search_files", **BIG, pattern=".", regex=True, name="file-1*.txt", max_total_matches=5)
    assert cut["files"][0]["stopped"] == "max_total_matches" and len(cut["files"][0]["matches"]) == 5
    assert (cut["stopped"], cut["next_offset"]) == ("max_total_matches", 1)
    each = await call("cdexp_search_files", **BIG, pattern=".", regex=True, name="file-10?.txt", max_matches=2)
    assert all(f["stopped"] == "max_matches" and len(f["matches"]) == 2 for f in each["files"])
    assert each["stopped"] is None and any("max_matches" in n for n in each["notes"])
    budget = await call("cdexp_search_files", **BIG, pattern="file", name="file-1*.txt", total_max_bytes=20)
    assert (budget["stopped"], budget["next_offset"], budget["bytes_scanned"]) == ("total_max_bytes", 2, 16)
    big = await call("cdexp_search_files", **BIG, pattern="file", name="file-10?.txt", scan_max_bytes=7)
    assert big["files_scanned"] == 0 and {s["reason"] for s in big["files_skipped"]} == {"too_big"}
    assert len(big["files_skipped"]) == 10 and any("scan_max_bytes" in n for n in big["notes"])


async def test_search_files_caps_a_file_of_unknown_size_by_the_total(call, monkeypatch, indexed_ntfs):
    select = srv._select

    async def sizeless(*args, **kwargs):
        rows, incomplete, server_side = await select(*args, **kwargs)
        return [{**r, "size": None} for r in rows], incomplete, server_side

    monkeypatch.setattr(srv, "_select", sizeless)
    found = await call("cdexp_search_files", **BIG, pattern="1", name="file-1*.txt", total_max_bytes=12)
    assert found["bytes_scanned"] == 12 and found["files"][1]["stopped"] == "total_max_bytes"
    assert (found["stopped"], found["next_offset"]) == ("total_max_bytes", 2)


async def test_search_files_one_unreadable_file_does_not_stop_the_rest(call, monkeypatch, indexed_ntfs):
    from clouddiskexplorer_mcp.client import CdexpApiError

    post, bodies = srv.client.post, []

    async def failing(*segments, body=None):
        bodies.append(body)
        if segments[-1] == "download-ticket" and body["path"].endswith("file-103.txt"):
            raise CdexpApiError(404, "not_found", "no such entry: \x1b[31m")
        return await post(*segments, body=body)

    monkeypatch.setattr(srv.client, "post", failing)
    found = await call("cdexp_search_files", **BIG, pattern="file", name="file-10?.txt")
    assert len(found["files"]) == 9 and found["files_scanned"] == 9 and found["stopped"] is None
    [skipped] = found["files_skipped"]
    assert skipped["path"] == "/big/file-103.txt" and skipped["reason"] == "error"
    assert "not_found" in skipped["error"] and "\x1b" not in skipped["error"]
    # Each file is read by the ref find gave, so an entry sharing its path cannot stand in for it.
    listed = await call("cdexp_find", disk="ntfs", volume="0", under="/big", pattern="file-10?.txt", fields=["ref"])
    assert [b.get("ref") for b in bodies] == [e["ref"] for e in listed["entries"]]


async def test_search_files_stays_within_the_page_budget_as_sent(call, texts, indexed_ntfs, indexed_meta):
    many = await call("cdexp_search_files", **BIG, pattern=".", regex=True, name="file-1*.txt", max_matches=8,
                      context=512)
    assert len(texts[-1].encode()) <= PAGE_BUDGET
    assert many["stopped"] == "page_budget" and many["next_offset"] == len(many["files"]) == many["files_scanned"]
    # The notes and next_offset count too: at every fill of the page, the whole result is within the budget.
    for each in range(1, 9):
        filled = await call("cdexp_search_files", **BIG, pattern=".", regex=True, name="*.txt", max_files=500,
                            max_matches=each, max_total_matches=2000)
        assert filled["stopped"] == "page_budget" and srv._size(filled) <= PAGE_BUDGET, each
    more = await call("cdexp_search_files", **BIG, pattern=".", regex=True, name="file-1*.txt", max_matches=8,
                      context=512, offset=many["next_offset"], max_files=1)
    assert more["files"][0]["path"] == f"/big/file-1{many['next_offset']:02d}.txt"
    # One file with more matches than a page holds: as many as fit, and how many were left out.
    one = await call("cdexp_search_files", disk=indexed_meta, volume="0", pattern=".", regex=True, name="$MFT",
                     max_matches=500, max_total_matches=500, context=512)
    assert len(texts[-1].encode()) <= PAGE_BUDGET
    [mft] = one["files"]
    assert mft["matches"] and mft["matches_left_out"] == 500 - len(mft["matches"]) > 0
    assert any("matches_left_out" in n for n in one["notes"])


async def test_search_files_says_when_the_selection_was_cut_off(call, monkeypatch, indexed_ntfs):
    select = srv._select

    async def truncated(*args, **kwargs):
        rows, _, server_side = await select(*args, **kwargs)
        return rows, True, server_side

    monkeypatch.setattr(srv, "_select", truncated)
    # Round 26: a capped selection is refused unsearched (tests/test_round26.py), not scanned with a note.
    with pytest.raises(ToolFailed, match="5000-entry limit"):
        await call("cdexp_search_files", **BIG, pattern="file", name="file-10?.txt")



async def test_volume_info_reads_what_each_volume_records(call):
    ntfs = await call("cdexp_volume_info", disk="ntfs", volume="0")
    assert ntfs["fs_type"] == "ntfs" and ntfs["fields"]["serial"] == "36B3-54B8" and "untrusted" in ntfs["_untrusted"]
    assert ntfs["fields"]["serial_64"] == "0x19D97D7936B354B8"
    exfat = await call("cdexp_volume_info", disk="exfat", volume="0")
    assert exfat["fields"]["label"] == "AZVHDEXF" and exfat["fields"]["serial"] == "6EFD-DE01"


async def test_volume_info_says_a_file_system_was_formatted_elsewhere(call):
    # The FAT image 1 MiB into the disk still records 0 hidden sectors: formatted elsewhere, copied or moved.
    moved = await call("cdexp_volume_info", disk="hidden", volume="at:1048576")
    assert moved["fields"]["subtype"] == "FAT12" and any("formatted elsewhere" in n for n in moved["notes"])
    assert not (await call("cdexp_volume_info", disk="fat", volume="0"))["notes"]
    empty = await call("cdexp_volume_info", disk="hidden", volume="at:0")
    # No file system's fields; cdexp c3f4177e adds the listed partitions lying over an at: volume (RTX, 2026-12-20)
    assert set(empty["fields"]) <= {"listed_partitions_over_it", "bytes_under_listed_partitions"}
    assert any("no recognized file system" in n for n in empty["notes"])


async def test_volume_info_needs_the_feature(call, monkeypatch):
    async def old():
        return ["raw-read"]

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no volume-metadata support.*558571e"):
        await call("cdexp_volume_info", disk="ntfs", volume="0")


def _selection(monkeypatch, rows):
    async def select(*args, **kwargs):
        return [dict(r) for r in rows], False, True

    monkeypatch.setattr(srv, "_select", select)


async def test_search_files_moves_past_an_entry_whose_path_fills_a_page(call, monkeypatch, texts):
    # Evidence can name a file with ~96 KB of UTF-8 path: it is listed without it, and the run goes on.
    _selection(monkeypatch, [{"path": "/" + "漢" * 15000, "ref": 7, "size": 1 << 40},
                             {"path": "/b", "ref": 8, "size": 1 << 40}])
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", scan_max_bytes=1024)
    assert [s["ref"] for s in out["files_skipped"]] == [7, 8] and out["stopped"] is None
    assert out["files_skipped"][0]["path"] is None and "@REF" in out["files_skipped"][0]["path_left_out"]
    assert len(texts[-1].encode()) <= PAGE_BUDGET


async def test_search_files_stops_when_cdexp_itself_fails(call, monkeypatch):
    from clouddiskexplorer_mcp.client import CdexpApiError
    _selection(monkeypatch, [{"path": f"/f{i}", "ref": i, "size": 10} for i in range(5)])
    tried = []

    async def stuck(disk, volume, body, *args, **_kw):
        tried.append(body["path"])
        raise CdexpApiError(0, "timeout", "cdexp gui did not answer within 600 s")

    monkeypatch.setattr(srv, "_search_stream", stuck)
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x")
    assert tried == ["/f0"] and out["stopped"] == "error" and out["next_offset"] == 0
    assert "did not answer" in out["error"] and not out["files_skipped"]


async def test_search_files_starts_no_file_after_max_seconds(call, monkeypatch):
    _selection(monkeypatch, [{"path": f"/f{i}", "ref": i, "size": 10} for i in range(5)])
    # The server's own clock only: time.monotonic is also the event loop's, and any other reader's, so patched in the
    # module every read of theirs moved this call's deadline, and the loop hung once the readings ran out
    clock = iter(range(0, 1000, 2))
    monkeypatch.setattr(srv, "time", SimpleNamespace(**{**vars(time), "monotonic": lambda: next(clock)}))

    async def slow(*args, **_kw):
        return 10, True, None, [], {"utf16": False}

    monkeypatch.setattr(srv, "_search_stream", slow)
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", max_seconds=5)
    assert out["stopped"] == "max_seconds" and out["next_offset"] == out["files_scanned"] < 5


async def test_search_files_counts_only_the_matches_it_reports(call, monkeypatch):
    _selection(monkeypatch, [{"path": "/a", "ref": 1, "size": 10}, {"path": "/b", "ref": 2, "size": 10}])
    big = {"offset": 0, "encoding": "utf-8", "match": "x", "before": "y" * 6000, "after": "z" * 6000}

    async def many(disk, volume, body, patterns, context, room, cap, **_kw):
        return 10, True, None, [dict(big, offset=i) for i in range(room)], {"utf16": False}

    monkeypatch.setattr(srv, "_search_stream", many)
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", max_matches=20)
    first = out["files"][0]
    assert first["matches_left_out"] > 0 and out["matches"] == sum(len(f["matches"]) for f in out["files"])


async def test_a_file_the_total_cut_short_says_its_rest_was_not_searched(call, monkeypatch):
    _selection(monkeypatch, [{"path": "/a", "ref": 1, "size": None}, {"path": "/b", "ref": 2, "size": 10}])

    async def partial(disk, volume, body, patterns, context, room, cap, **_kw):
        return cap, False, "scan_max_bytes", [], {"utf16": False}

    monkeypatch.setattr(srv, "_search_stream", partial)
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", total_max_bytes=100)
    assert out["files"][0]["stopped"] == "total_max_bytes" and out["next_offset"] == 1
    assert any("total_max_bytes was searched only as far" in n for n in out["notes"])


async def test_read_file_is_cut_to_fit_a_page(call, indexed_ntfs, texts):
    # 64 KiB of a disk-sized read as base64 would be ~87 KB: it is cut, and says where to read on.
    out = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", max_bytes=65536, encoding="hex")
    assert len(texts[-1].encode()) <= PAGE_BUDGET and out["bytes"] == 65536
    assert out["returned"] < out["bytes"] and f"offset {out['returned']}" in out["cut_to_fit"]
    assert len(bytes.fromhex(out["data"])) == out["returned"]
    small = await call("cdexp_read_file", disk="ntfs", volume="0", path="/big/renamed-201.txt")
    assert small["returned"] == small["bytes"] == 8 and "cut_to_fit" not in small


async def test_raw_chunks_stream_a_range_of_any_length(call):
    # The shared raw-range reader: a 3 MiB range (past the bytes route's 64 KiB) ends at the end of the disk.
    size = (1 << 20) + 1474560
    data = b"".join([c async for c in srv._raw_chunks("hidden", "", 1 << 19, 3 << 20)])
    assert len(data) == size - (1 << 19)
    boot, _ = await srv.client.get("disks", "hidden", "bytes", params={"offset": 1 << 20, "length": 64})
    import base64 as b64
    assert data[(1 << 19):(1 << 19) + 64] == b64.b64decode(boot["base64"])
    inside = b"".join([c async for c in srv._raw_chunks("hidden", "at:1048576", 510, 2)])
    assert inside == b"\x55\xaa"


async def test_read_files_cuts_a_large_item_instead_of_leaving_it_out(call, indexed_ntfs, texts):
    out = await call("cdexp_read_files", disk="ntfs", volume="0", paths=["/$UpCase", "/big/renamed-201.txt"],
                     max_bytes_each=65536, encoding="hex")
    upcase, small = out["items"]
    assert 0 < upcase["returned"] < upcase["bytes"] == 65536 and "cut_to_fit" in upcase and upcase["data"]
    assert small["data"] == "66696c6520323031" and len(texts[-1].encode()) <= PAGE_BUDGET


async def test_decode_time_takes_a_packed_dos_value(call):
    out = await call("cdexp_decode_time", values=["0x46788852"], format="dos")
    assert out["items"][0]["local"] == "2015-03-24T17:02:36"


# -- raw ranges: hashes ------------------------------------------------------------------------

HIDDEN_SIZE = (1 << 20) + 1474560


async def _raw(volume: str, offset: int, length: int) -> bytes:
    return b"".join([c async for c in srv._raw_chunks("hidden", volume, offset, length)])


def _hashes(data: bytes) -> dict:
    import hashlib
    return {"bytes": len(data), "md5": hashlib.md5(data).hexdigest(), "sha1": hashlib.sha1(data).hexdigest(),
            "sha256": hashlib.sha256(data).hexdigest()}


async def test_hash_range_matches_hashlib_and_says_where_it_stops(call, monkeypatch):
    # The FAT image inside the disk: exactly the bytes of the floppy, ending at the end of the disk.
    floppy = await call("cdexp_hash_range", disk="hidden", offset="0x100000", length=1474560)
    assert {k: floppy[k] for k in ("bytes", "md5", "sha1", "sha256")} == _hashes(await _raw("", 1 << 20, 1474560))
    assert floppy["size"] == HIDDEN_SIZE and "short" not in floppy and floppy["volume"] is None
    # Past the end: what was there is hashed, and the result says so.
    tail = await call("cdexp_hash_range", disk="hidden", offset=str(1 << 19), length=3 << 20)
    assert tail["bytes"] == HIDDEN_SIZE - (1 << 19) and "stops at its end" in tail["short"]
    assert tail["sha256"] == _hashes(await _raw("", 1 << 19, 3 << 20))["sha256"]
    # Offsets in a volume count from its first byte.
    sig = await call("cdexp_hash_range", disk="hidden", volume="at:1048576", offset="510", length=2)
    assert sig["sha256"] == _hashes(b"\x55\xaa")["sha256"] and sig["volume"] == "at:1048576"
    # Many blocks, handed to the worker in order.
    monkeypatch.setattr(srv, "RANGE_BLOCK", 4096)
    again = await call("cdexp_hash_range", disk="hidden", offset=str(1 << 19), length=3 << 20)
    assert again["sha256"] == tail["sha256"]


async def test_hash_range_hashes_off_the_event_loop(call, monkeypatch):
    import threading
    loop_thread, seen = threading.get_ident(), []
    real = srv._absorb

    def absorb(*args):
        seen.append(threading.get_ident())
        return real(*args)
    monkeypatch.setattr(srv, "_absorb", absorb)
    await call("cdexp_hash_range", disk="hidden", offset="0", length=1 << 20)
    assert seen and loop_thread not in seen


def slow_chunks(pieces: list[bytes], pause: float):
    """A stand-in for srv._raw_chunks: these pieces, with a pause between them."""
    async def chunks(disk, volume, offset, length):
        import asyncio
        for i, piece in enumerate(pieces):
            if i:
                await asyncio.sleep(pause)
            yield piece
    return chunks


async def test_hash_range_never_reports_part_of_a_range(call, monkeypatch):
    # Too slow: no hash, never the hash of what had arrived.
    monkeypatch.setattr(srv, "_raw_chunks", slow_chunks([bytes(512), bytes(512)], 3))
    with pytest.raises(ToolFailed, match=r"max_seconds.*512 of 1024 bytes.*none is given"):
        await call("cdexp_hash_range", disk="hidden", offset="0", length=1024, max_seconds=1)
    # A read that ends early (before the end of the disk) is an error too.
    monkeypatch.setattr(srv, "_raw_chunks", slow_chunks([bytes(512)], 0))
    with pytest.raises(ToolFailed, match="ended after 512 of the 1024 bytes"):
        await call("cdexp_hash_range", disk="hidden", offset="0", length=1024)


async def test_hash_range_limits(call):
    with pytest.raises(ToolFailed):
        await call("cdexp_hash_range", disk="hidden", offset="0", length=srv.RANGE_MAX + 1)
    with pytest.raises(ToolFailed, match="past its end"):
        await call("cdexp_hash_range", disk="hidden", offset=str(HIDDEN_SIZE), length=1)
    with pytest.raises(ToolFailed, match="no_disk"):
        await call("cdexp_hash_range", disk="nonexistent", offset="0", length=1)


# -- raw ranges: runs (udf-history's data_runs), hashed as one file ------------------------------

FLOPPY = "at:1048576"
FLOPPY_SIZE = 1474560


async def test_hash_range_of_runs_is_the_hash_of_the_runs_joined_in_order(call, monkeypatch):
    joined = await _raw(FLOPPY, 9216, 3000) + await _raw(FLOPPY, 0, 512) + await _raw(FLOPPY, 1474000, 560)
    monkeypatch.setattr(srv, "RANGE_BLOCK", 1000)  # blocks that straddle the runs' boundaries
    out = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="9216+3000;0x0+512;1474000+560")
    assert {k: out[k] for k in ("bytes", "md5", "sha1", "sha256")} == _hashes(joined)
    assert out["runs"] == [{"offset": 9216, "length": 3000}, {"offset": 0, "length": 512},
                           {"offset": 1474000, "length": 560}]
    assert out["length"] == 4072 and out["size"] == FLOPPY_SIZE and "offset" not in out
    assert "short" not in out and "overlapping_runs" not in out
    # Order is the file's order: the same runs the other way round are another file.
    back = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="1474000+560;0+512;9216+3000")
    assert back["sha256"] != out["sha256"] and back["bytes"] == 4072


async def test_hash_range_runs_must_be_read_whole(call, monkeypatch):
    # A run past the end is refused before anything is read: never a hash of the part that is there.
    reads = []
    real = srv._raw_chunks

    def counting(*args):
        reads.append(args)
        return real(*args)
    monkeypatch.setattr(srv, "_raw_chunks", counting)
    with pytest.raises(ToolFailed, match=r"runs\[1\] \(1474000\+561\) ends at 1474561, past the end of volume "
                                         r"at:1048576 \(1474560 bytes\).*nothing was read"):
        await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="0+512;1474000+561")
    assert reads == []
    # A run that ends short while read fails, even when a later run's extra bytes make up the total.
    def uneven(disk, volume, offset, length):
        async def chunks():
            yield bytes(length - 1 if offset == 0 else length + 1)
        return chunks()
    monkeypatch.setattr(srv, "_raw_chunks", uneven)
    with pytest.raises(ToolFailed, match=r"runs\[0\] \(0\+100\) gave 99 of its 100 bytes.*no hash"):
        await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="0+100;512+100")


async def test_hash_range_max_seconds_covers_all_the_runs(call, monkeypatch):
    # Each run alone is within max_seconds; the two together are not.
    def slow(disk, volume, offset, length):
        async def chunks():
            import asyncio
            await asyncio.sleep(0.7)
            yield bytes(length)
        return chunks()
    monkeypatch.setattr(srv, "_raw_chunks", slow)
    with pytest.raises(ToolFailed, match=r"max_seconds \(1 s\) with 100 of 200 bytes read.*none is given"):
        await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="0+100;512+100", max_seconds=1)


async def test_hash_range_runs_note_runs_that_share_bytes(call):
    out = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="1024+100;0+512;500+100")
    assert "runs[1] and runs[2] share bytes" in out["overlapping_runs"] and "forged" in out["overlapping_runs"]
    assert out["sha256"] == _hashes(await _raw(FLOPPY, 1024, 100) + await _raw(FLOPPY, 0, 512)
                                    + await _raw(FLOPPY, 500, 100))["sha256"]
    touching = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="0+512;512+512")
    assert "overlapping_runs" not in touching


BAD_RUNS = {
    "0+512;": r"runs\[1\] is ''",
    "0+512; 512+1": r"runs\[1\] is ' 512\+1'",
    "0-512": r"runs\[0\] is '0-512'.*OFFSET\+LENGTH",
    "0x+1": r"runs\[0\]",
    "0+0x10": r"runs\[0\]",
    "012+1": r"runs\[0\]",
    "0+512,512+1": r"runs\[0\]",
    "0+512;512+0": r"runs\[1\] \(512\+0\) is empty",
    ";".join(["0+1"] * 4097): "4097 runs: at most 4096",
    "0+34359738368;0+34359738369": "total 68719476737 bytes: at most 68719476736",
}


async def test_hash_range_refuses_bad_runs(call):
    for runs, why in BAD_RUNS.items():
        with pytest.raises(ToolFailed, match=why):
            await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs=runs)
    # The limits themselves are taken (checked by the parser: each run costs a raw ticket, ~45 ms here).
    assert srv._parse_runs(";".join(["0x10+1"] * 4096)) == [(16, 1)] * 4096
    assert srv._parse_runs("0+34359738368;0+34359738368") == [(0, 1 << 35)] * 2
    for both in ({"offset": "0"}, {"length": 1}, {"offset": "0", "length": 1}):
        with pytest.raises(ToolFailed, match="either runs, or offset and length: not both"):
            await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="0+1", **both)
    for neither in ({}, {"offset": "0"}, {"length": 1}):
        with pytest.raises(ToolFailed, match="give offset and length .* or runs"):
            await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, **neither)


# -- several raw ranges in one call (fat-orphans, udf-history) -----------------------------------

def _digests(item: dict) -> dict:
    return {k: item[k] for k in ("bytes", "md5", "sha1", "sha256")}


async def test_hash_ranges_match_hashlib_item_by_item(call, monkeypatch):
    import threading
    loop_thread, seen = threading.get_ident(), []
    real = srv._absorb

    def absorb(*args):
        seen.append(threading.get_ident())
        return real(*args)
    monkeypatch.setattr(srv, "_absorb", absorb)
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=[
        {"offset": "0", "length": 512, "label": "boot"},
        {"runs": "9216+3000;0x0+512;1474000+560", "label": "udf file"},
        {"offset": "0x2600", "length": 4096},
        {"offset": str(FLOPPY_SIZE - 100), "length": 1000, "label": "tail"},
    ])
    assert seen and loop_thread not in seen
    assert out["_untrusted"] and out["next_index"] is None and out["not_hashed"] == [] and "stopped" not in out
    assert out["size"] == FLOPPY_SIZE and all("size" not in i for i in out["items"])
    boot, runs, plain, tail = out["items"]
    assert [i["index"] for i in out["items"]] == [0, 1, 2, 3]
    assert boot["label"] == "boot" and runs["label"] == "udf file" and "label" not in plain
    assert _digests(boot) == _hashes(await _raw(FLOPPY, 0, 512)) and boot["offset"] == 0
    joined = await _raw(FLOPPY, 9216, 3000) + await _raw(FLOPPY, 0, 512) + await _raw(FLOPPY, 1474000, 560)
    assert _digests(runs) == _hashes(joined) and runs["runs"] == 3 and runs["length"] == 4072
    assert _digests(plain) == _hashes(await _raw(FLOPPY, 0x2600, 4096))
    assert tail["bytes"] == 100 and "stops at its end" in tail["short"]
    assert _digests(tail) == _hashes(await _raw(FLOPPY, FLOPPY_SIZE - 100, 100))
    # The same as cdexp_hash_range gives, one call each.
    single = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="9216+3000;0x0+512;1474000+560")
    assert _digests(single) == _digests(runs)


async def test_hash_ranges_an_item_past_the_end_fails_alone(call):
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=[
        {"offset": str(FLOPPY_SIZE), "length": 1, "label": "past"},
        {"runs": "0+512;1474000+561"},
        {"offset": "510", "length": 2},
    ])
    past, runs, sig = out["items"]
    assert "past its end" in past["error"] and past["label"] == "past" and "sha256" not in past
    assert "past the end of volume at:1048576" in runs["error"] and "sha256" not in runs and runs["runs"] == 2
    assert sig["sha256"] == _hashes(b"\x55\xaa")["sha256"] and out["not_hashed"] == []
    # A read that ends early is that item's error, never a hash of what arrived.
    real = srv._raw_chunks

    def short_at_zero(disk, volume, offset, length):
        if offset == 0:
            return slow_chunks([bytes(100)], 0)(disk, volume, offset, length)
        return real(disk, volume, offset, length)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(srv, "_raw_chunks", short_at_zero)
        out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY,
                         items=[{"offset": "0", "length": 512}, {"offset": "510", "length": 2}])
    assert "ended after 100 of the 512" in out["items"][0]["error"] and "md5" not in out["items"][0]
    assert out["items"][1]["sha256"] == sig["sha256"]


async def test_hash_ranges_max_seconds_stops_between_items(call, monkeypatch):
    import itertools
    import types
    clock = itertools.count(0, 10)
    # The server's clock alone: httpx's timeouts keep the real one.
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: next(clock)))
    sized, real_size = [], srv._range_size

    async def range_size(*args):
        sized.append(args)
        return await real_size(*args)
    monkeypatch.setattr(srv, "_range_size", range_size)
    items = [{"offset": str(n * 512), "length": 512} for n in range(3)]
    # 25 s on a clock that moves 10 a reading: the deadline is set before the disk's check (backlog items 18 and 22: its
    # size read is bounded by it), which takes one reading, and item 0 starts with 5 s left.
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=items, max_seconds=25)
    assert [i["index"] for i in out["items"]] == [0] and out["stopped"] == "max_seconds"
    assert len(sized) == 2  # the disk's check and item 0: nothing is asked of cdexp once the time is up
    assert out["next_index"] == 1 and out["not_hashed"] == [1, 2] and "not read" in out["note"]
    monkeypatch.undo()
    # An item cut short by max_seconds is not hashed (not an error, never part of a hash): it is listed to resume.
    real = srv._raw_chunks

    def slow_after_zero(disk, volume, offset, length):
        if offset:
            return slow_chunks([bytes(256), bytes(256)], 3)(disk, volume, offset, length)
        return real(disk, volume, offset, length)
    monkeypatch.setattr(srv, "_raw_chunks", slow_after_zero)
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=items, max_seconds=1)
    assert len(out["items"]) == 1 and "sha256" in out["items"][0]
    assert out["stopped"] == "max_seconds" and out["next_index"] == 1 and out["not_hashed"] == [1, 2]


async def test_hash_ranges_stop_when_cdexp_itself_fails(call, monkeypatch):
    from clouddiskexplorer_mcp.client import CdexpApiError
    real = srv._read_range

    async def read_range(disk, volume, spans, *args, **kwargs):
        if spans[0][0] == 512:
            raise CdexpApiError(0, "timeout", "cdexp gui did not answer within 600 s")
        return await real(disk, volume, spans, *args, **kwargs)
    monkeypatch.setattr(srv, "_read_range", read_range)
    items = [{"offset": str(n * 512), "length": 512} for n in range(3)]
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=items)
    assert len(out["items"]) == 1 and out["stopped"] == "error" and "did not answer" in out["error"]
    assert out["next_index"] == 1 and out["not_hashed"] == [1, 2]


BAD_ITEMS = [
    ([{"offset": "0"}], r"items\[0\]: give offset and length"),
    ([{"offset": "0", "length": 1}, {"runs": "0+1", "length": 1}], r"items\[1\]: give either runs"),
    ([{"runs": "0+512;"}], r"items\[0\]: runs\[1\] is ''"),
    ([{"runs": "0+34359738368"}, {"offset": "0", "length": 34359738369}], "total 68719476737 bytes"),
    ([{"offset": "0", "length": 1, "name": "x"}], "name"),
    ([{"offset": "0", "length": 1, "label": "x" * 65}], "label"),
    ([{"offset": "-1", "length": 1}], "offset"),
    ([], "items"),
    ([{"offset": "0", "length": 1}] * 101, "items"),
]


async def test_hash_ranges_refuse_bad_items_before_reading(call, monkeypatch):
    reads = []
    real = srv._raw_chunks

    def counting(*args):
        reads.append(args)
        return real(*args)
    monkeypatch.setattr(srv, "_raw_chunks", counting)
    for items, why in BAD_ITEMS:
        with pytest.raises(ToolFailed, match=why):
            await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=items)
    assert reads == []
    with pytest.raises(ToolFailed, match="no_disk"):
        await call("cdexp_hash_ranges", disk="nonexistent", items=[{"offset": "0", "length": 1}])
    assert srv.RangeItem(runs="0+1").runs == "0+1"  # the limits themselves are taken
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY,
                     items=[{"offset": "0", "length": 1, "label": "x" * 64}])
    assert out["items"][0]["label"] == "x" * 64


async def test_hash_ranges_stay_within_the_page_budget(call, texts):
    # 100 items with the longest labels fit in one page.
    items = [{"offset": str(FLOPPY_SIZE - 100 + n), "length": 1, "label": "x" * 64} for n in range(100)]
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=items)
    assert len(out["items"]) == 100 and out["next_index"] is None and len(texts[-1].encode()) <= PAGE_BUDGET
    # Results with notes do not: the call stops at the page budget, with nothing hashed and dropped.
    notes = [{"runs": "0+512;256+512", "label": "é" * 64} for _ in range(100)]
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=notes)
    assert out["stopped"] == "page_budget" and len(texts[-1].encode()) <= PAGE_BUDGET
    n = len(out["items"])
    assert 0 < n < 100 and out["next_index"] == n and out["not_hashed"] == list(range(n, 100))
    assert all("overlapping_runs" in i for i in out["items"])


async def test_hash_ranges_read_no_item_they_cannot_report(call, monkeypatch, texts):
    reads = []
    real = srv._raw_chunks

    def counting(*args):
        reads.append(args)
        return real(*args)
    monkeypatch.setattr(srv, "_raw_chunks", counting)
    items = [{"offset": str(n), "length": 1, "label": "é" * 64} for n in range(100)]
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=items)
    n = len(out["items"])
    assert out["stopped"] == "page_budget" and n < 100 and len(reads) == n
    assert len(texts[-1].encode()) <= PAGE_BUDGET
    # A result much longer than a hash (a long error) is given back, and the item listed again, not overflowed.
    async def failing(*args, **kwargs):
        raise srv.ToolError("e" * 30000)
    monkeypatch.setattr(srv, "_read_range", failing)
    out = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY, items=items)
    n = len(out["items"])
    assert out["stopped"] == "page_budget" and n == 1 and out["not_hashed"][0] == 1
    assert all(i["error"] == "e" * 30000 for i in out["items"]) and len(texts[-1].encode()) <= PAGE_BUDGET


async def test_deleted_fat_entries_say_how_far_they_can_be_trusted(call):
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)
    listed = await call("cdexp_ls", disk="fat", volume="0", deleted="only")
    entry = listed["entries"][0]  # the summary keeps fat_recovery: without it a guessed name reads as fact
    recovery = entry["fat_recovery"]
    assert entry["deleted"] and recovery["short_name"].startswith("?") and recovery["contents"]
    assert "long_name" in recovery and "first_char" in recovery
    only = await call("cdexp_ls", disk="fat", volume="0", deleted="only", fields=["fat_recovery"])
    assert only["entries"][0]["fat_recovery"] == recovery


async def test_fat_orphans_runs_as_an_analysis(call, monkeypatch):
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)
    out = await call("cdexp_run_analysis", disk="fat", volume="0", kind="fat-orphans", wait_seconds=30)
    assert out["job"]["status"] == "done" and "orphaned directories" in out["job"]["message"]
    # On a FAT volume the partition table does not list (cdexp b276892 and later).
    await call("cdexp_index_volume", disk="hidden", volume="at:1048576", wait_seconds=30)
    hidden = await call("cdexp_run_analysis", disk="hidden", volume="at:1048576", kind="fat-orphans", wait_seconds=30)
    assert hidden["job"]["status"] == "done"

    async def old():
        return ["raw-read"]

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no fat-orphans support.*0bed38b"):
        await call("cdexp_run_analysis", disk="fat", volume="0", kind="fat-orphans")

# -- cdexp_search_bytes ------------------------------------------------------------------------------

FAT = 1 << 20                    # where the FAT image starts on disk "hidden"
HIDDEN_SIZE = FAT + 1474560
HELLO = FAT + 43008              # README.TXT's data: "hello from a floppy\r\n"


async def _hidden_bytes() -> bytes:
    return b"".join([c async for c in srv._raw_chunks("hidden", "", 0, HIDDEN_SIZE)])


def _chunked(monkeypatch, size):
    """cdexp's raw stream cut into chunks of `size` bytes, so that matches straddle chunk boundaries."""
    real = srv._raw_chunks

    async def tiny(*args):
        stream = real(*args)
        try:
            async for chunk in stream:
                for i in range(0, len(chunk), size):
                    yield chunk[i:i + size]
        finally:
            await stream.aclose()

    monkeypatch.setattr(srv, "_raw_chunks", tiny)


def _found(out):
    return [(m["offset"], m["encoding"]) for m in out["matches"]]


async def test_search_bytes_finds_text_at_absolute_offsets(call):
    data = await _hidden_bytes()
    disk = await call("cdexp_search_bytes", disk="hidden", pattern="hello from a floppy")
    assert _found(disk) == [(HELLO, "utf-8")] and disk["matches"][0]["after"].startswith("\\r\\n")
    assert disk["reached_end"] and disk["stopped"] is None and disk["next_start"] is None
    assert disk["bytes_scanned"] == HIDDEN_SIZE and disk["nonzero_bytes"] == HIDDEN_SIZE - data.count(0)
    assert "not_seen" not in disk
    for count_only in (False, True):  # nothing found is not absence: compressed data is not searched
        none = await call("cdexp_search_bytes", disk="hidden", pattern="no such text anywhere", count_only=count_only)
        assert none["not_seen"] == srv.SEARCH_BYTES_NOT_SEEN
    some = await call("cdexp_search_bytes", disk="hidden", pattern="hello from a floppy", count_only=True)
    assert some["count"] == 1 and "not_seen" not in some
    assert "untrusted" in disk["_untrusted"]
    # On the volume, offsets count from its first byte; start takes hex as cdexp_read_bytes's offset does.
    vol = await call("cdexp_search_bytes", disk="hidden", volume="at:1048576", pattern="HELLO from")
    assert _found(vol) == [(43008, "utf-8")] and vol["volume"] == "at:1048576"
    hexed = await call("cdexp_search_bytes", disk="hidden", start="0x100000", pattern="hello from")
    assert _found(hexed) == [(HELLO, "utf-8")] and hexed["bytes_scanned"] == HIDDEN_SIZE - FAT
    # UTF-16LE, as a FAT long name holds it ("A long file name.txt").
    wide = await call("cdexp_search_bytes", disk="hidden", pattern="g file", start=FAT)
    assert _found(wide) == [(FAT + 10222, "utf-16le")]


async def test_search_bytes_counts_only_the_bytes_from_start(call):
    data = await _hidden_bytes()
    start = HELLO + 2  # the history read before start ("he", and zeros) is not counted as scanned
    out = await call("cdexp_search_bytes", disk="hidden", pattern="zzzz", start=start, length=100)
    # Nor what is read past the range to decide a match that starts in it (hold and context): the range alone.
    assert out["bytes_scanned"] == 100 and out["nonzero_bytes"] == 100 - data[start:start + 100].count(0)


async def test_search_bytes_range_end_says_length_and_where_to_go_on(call):
    zeros = await call("cdexp_search_bytes", disk="hidden", pattern="hello", length=4096)
    assert zeros["matches"] == [] and zeros["stopped"] == "length" and not zeros["reached_end"]
    assert zeros["next_start"] >= 4096 and zeros["nonzero_bytes"] == 0 and "next_start" in zeros["note"]
    # A match that starts inside the range is reported even when it ends past it.
    edge = await call("cdexp_search_bytes", disk="hidden", pattern="hello from a floppy", start=HELLO - 8, length=9)
    assert _found(edge) == [(HELLO, "utf-8")] and edge["next_start"] > HELLO


async def test_search_bytes_lookbehind_sees_before_start(call):
    out = await call("cdexp_search_bytes", disk="hidden", pattern=r"(?<=hello )from", regex=True, start=HELLO + 6)
    assert _found(out) == [(HELLO + 6, "utf-8")] and out["matches"][0]["before"].endswith("hello ")
    # The history is only looked at: a match that starts before start is not reported.
    after = await call("cdexp_search_bytes", disk="hidden", pattern="hello", start=HELLO + 1, length=64)
    assert after["matches"] == []


async def test_search_bytes_finds_matches_in_the_last_bytes(call):
    end = await call("cdexp_search_bytes", disk="hidden", pattern="\x00", encodings=["utf-8"],
                     start=HIDDEN_SIZE - 3)
    assert [m["offset"] for m in end["matches"]] == [HIDDEN_SIZE - 3, HIDDEN_SIZE - 2, HIDDEN_SIZE - 1]
    assert end["reached_end"] and end["bytes_scanned"] == 3


@pytest.mark.parametrize("max_matches", [1, 3])
async def test_search_bytes_resumes_without_missing_or_repeating(call, max_matches):
    data = await _hidden_bytes()
    lo, hi = FAT + 9700, FAT + 10500
    expected = sorted((lo + m.start(), enc) for enc, needle in (("utf-8", b"a"), ("utf-16le", b"a\x00"))
                      for m in re.finditer(needle, data[lo:hi + 2], re.IGNORECASE) if lo + m.start() < hi)
    offsets = [o for o, _ in expected]
    assert any(offsets.count(o) > 1 for o in offsets)  # UTF-8 "A" and UTF-16LE "A\0" at one byte: never split
    got, start, resume, calls = [], lo, None, 0
    while start is not None and start < hi:
        out = await call("cdexp_search_bytes", disk="hidden", pattern="a", start=start, length=hi - start,
                         resume=resume, max_matches=max_matches)
        got += _found(out)
        assert all(start <= m["offset"] < hi for m in out["matches"])  # only matches that start in the range
        assert out["stopped"] in ("max_matches", "length") and out["next_start"] > start
        start, resume, calls = out["next_start"], out["resume"], calls + 1
        assert calls <= len(expected) + 1
    assert got == expected


async def test_search_bytes_stops_reading_at_max_matches(call, monkeypatch):
    _chunked(monkeypatch, 4096)
    out = await call("cdexp_search_bytes", disk="hidden", pattern="a", start=FAT + 9700, max_matches=3)
    assert out["stopped"] == "max_matches" and len(out["matches"]) == 3 and out["bytes_scanned"] < 64 << 10


async def test_search_bytes_is_the_same_at_any_chunk_size(call, monkeypatch):
    queries = [{"pattern": "a", "start": FAT + 9700, "length": 800},
               {"pattern": r"hello \w+ a \w+", "regex": True, "start": HELLO - 40, "length": 100},
               {"pattern": "g file", "start": FAT + 10100, "length": 300}]
    whole = [await call("cdexp_search_bytes", disk="hidden", **q) for q in queries]
    assert all(w["matches"] for w in whole)
    _chunked(monkeypatch, 5)
    for query, expected in zip(queries, whole):
        assert (await call("cdexp_search_bytes", disk="hidden", **query))["matches"] == expected["matches"]


async def test_search_bytes_stops_at_max_seconds_after_progress(call, monkeypatch):
    import itertools
    import types
    _chunked(monkeypatch, 7)
    clock = itertools.count(0, 10)
    # The server's clock alone: httpx's timeouts keep the real one.
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: next(clock)))
    start = HELLO - 40
    first = await call("cdexp_search_bytes", disk="hidden", pattern="hello from a floppy", start=start, length=200,
                       max_seconds=1)
    assert first["stopped"] == "max_seconds" and start < first["next_start"] <= HELLO and not first["matches"]
    monkeypatch.undo()
    rest = await call("cdexp_search_bytes", disk="hidden", pattern="hello from a floppy",
                      start=first["next_start"], length=200)
    assert _found(rest) == [(HELLO, "utf-8")]


async def test_search_bytes_stays_within_the_page_budget(call, texts):
    out = await call("cdexp_search_bytes", disk="hidden", pattern=".", regex=True, dotall=True, start=FAT,
                     context=512, max_matches=2000)
    assert len(texts[-1].encode()) <= PAGE_BUDGET and out["stopped"] == "page_budget"
    last = out["matches"][-1]["offset"]
    assert [m["offset"] for m in out["matches"]] == list(range(FAT, last + 1)) and out["next_start"] == last + 1
    on = await call("cdexp_search_bytes", disk="hidden", pattern=".", regex=True, dotall=True,
                    start=out["next_start"], context=512, max_matches=1)
    assert on["matches"][0]["offset"] == last + 1


async def test_search_bytes_stops_reading_once_the_page_is_full(call, monkeypatch, texts):
    _chunked(monkeypatch, 64)
    out = await call("cdexp_search_bytes", disk="hidden", pattern="\x00", encodings=["utf-8"], context=512,
                     max_matches=2000)
    assert out["stopped"] == "page_budget" and out["bytes_scanned"] < 2000
    assert len(texts[-1].encode()) <= PAGE_BUDGET


async def test_search_bytes_passes_cdexps_errors_through(call):
    with pytest.raises(ToolFailed, match="past its end"):
        await call("cdexp_search_bytes", disk="hidden", pattern="x", start=HIDDEN_SIZE + 100)
    # Just past the end, the read (from the history before start) begins inside the disk: refused here.
    with pytest.raises(ToolFailed, match=f"past the end of the disk \\({HIDDEN_SIZE} bytes"):
        await call("cdexp_search_bytes", disk="hidden", pattern="x", start=HIDDEN_SIZE + 10)
    with pytest.raises(ToolFailed, match="no_disk"):
        await call("cdexp_search_bytes", disk="nonexistent", pattern="x")


async def test_diff_takes_filters_moves_and_hashes(call):
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)
    await call("cdexp_index_volume", disk="hidden", volume="at:1048576", wait_seconds=30)
    out = await call("cdexp_run_analysis", disk="fat", volume="0", kind="diff", wait_seconds=30,
                     options={"other_disk": "hidden", "other_volume": "at:1048576", "under": "/", "hash": True,
                              "exclude": ["/._*"], "deleted": True, "label_a": "card", "label_b": "copy",
                              "only": ["moved", "deleted", "modified"]})
    assert out["job"]["status"] == "done" and "moved" in out["sides"]["meaning"]
    # The two volumes hold the same FAT image, so nothing differs; cdexp's summary shows the filter reached it.
    message = out["job"]["message"]
    assert "A is card, B is copy" in message and "not matching /._*" in message and "0 deleted" in message


async def test_new_diff_options_need_the_feature(call, monkeypatch):
    async def old():
        return ["find-filters", "raw-read"]

    monkeypatch.setattr(srv, "_features", old)
    base = {"other_disk": "hidden", "other_volume": "at:1048576"}
    for extra in ({"under": "/x"}, {"exclude": ["/a*"]}, {"hash": True}, {"only": ["moved"]}):
        with pytest.raises(ToolFailed, match="no diff-filters support.*350fb7d"):
            await call("cdexp_run_analysis", disk="fat", volume="0", kind="diff", options={**base, **extra})
    for bad in ({"exclude": "/a*"}, {"hash": "yes"}, {"under": 3}):
        with pytest.raises(ToolFailed, match="diff (exclude|hash|under)"):
            await call("cdexp_run_analysis", disk="fat", volume="0", kind="diff", options={**base, **bad})


# -- from the review of 239c697: cdexp_search_bytes over bytes held here, chained with resume ------------

def _no_such_disk(monkeypatch) -> None:
    """cdexp's answer for the disk "d", which it does not have, given here and not asked for thousands of times. A slow
    machine can take over a second for one, all that a test with max_seconds 1 gives it (RTX, 2026-12-26)."""
    async def get(*segments, params=None):
        if segments[:2] == ("disks", "d"):
            raise srv.CdexpApiError(404, "unknown_disk", "no such disk")
        return await type(srv.client).get(srv.client, *segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)


def _disk_in_memory(monkeypatch, disk: bytes, chunk: int):
    """cdexp's raw stream, served from `disk` in chunks of `chunk` bytes: no cdexp needed."""
    async def raw(_disk, _volume, offset, length):
        if offset > len(disk):
            raise srv.ToolError("past its end")
        data = disk[offset:offset + length]
        for i in range(0, len(data), chunk):
            yield data[i:i + chunk]

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    _no_such_disk(monkeypatch)


CUT = "the download was cut off (ReadError)"  # client.chunks' text for a reset mid-stream


def _disk_in_memory_cut(monkeypatch, disk: bytes, chunk: int, rng: random.Random, p: float = 0.5) -> list:
    """_disk_in_memory as cdexp serves a source that fails now and then: each stream, with probability p, is reset
    (read_failed) after 0 to 5 of its chunks, or refused before any byte (source_unreachable); an offset at or past
    the end is cdexp's 400. The streams asked for, (offset, length), are listed in the list given back."""
    asked: list = []

    async def raw(_disk, _volume, offset, length):
        asked.append((offset, length))
        if offset >= len(disk) and length:
            raise srv.CdexpApiError(400, "past_end", f"the disk has {len(disk)} bytes; offset {offset} is past "
                                    "its end", {"size": len(disk)})  # cdexp 9e0c596's form (raw-past-end)
        cut_after = rng.randint(0, 5) if rng.random() < p else None
        if cut_after == 0 and rng.random() < 0.3:
            raise srv.CdexpApiError(503, "source_unreachable", "the source did not answer")
        data = disk[offset:offset + length]
        for n, i in enumerate(range(0, len(data), chunk)):
            if n == cut_after:
                raise srv.CdexpApiError(0, "read_failed", CUT)
            yield data[i:i + chunk]
        if cut_after is not None and cut_after >= -(-len(data) // chunk) and rng.random() < 0.5:
            raise srv.CdexpApiError(0, "read_failed", CUT)  # reset after the last byte, before the final chunk

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    _no_such_disk(monkeypatch)
    return asked


async def _search_bytes(**kw):
    args = dict(disk="d", pattern="a", start=0, length=None, volume="", regex=False, multiline=True, dotall=False,
                case_sensitive=False, encodings=None, resume=None, max_matches=50, context=48, max_seconds=300,
                align=1, count_only=False)
    return await srv.cdexp_search_bytes(**{**args, **kw})


async def _again_if_cut(cut: bool, **kw):
    """_search_bytes; with cut, a call refused by an injected source failure (before the search moved past start) is
    made again, as an agent would, and None given back."""
    try:
        return await _search_bytes(**kw)
    except srv.ToolError as exc:
        if cut and ("cut off" in str(exc) or "did not answer" in str(exc)):
            return None
        raise


async def _chain(disk_size: int, cut: bool = False, **kw):
    """Every match of a search chained from offset 0 with next_start and resume, checking each call's promises. With
    cut (a source that fails now and then: _disk_in_memory_cut), a refused call is made again."""
    got, start, resume, calls = [], 0, None, 0
    length = kw.get("length")
    while start is not None:
        calls += 1
        assert calls <= (60 if cut else 3) * disk_size + 3
        out = await _again_if_cut(cut, start=start, resume=resume, **kw)
        if out is None:
            continue
        assert out["stopped"] != "read_error" or (cut and srv.RAW_RETRIES <= out["read_retries"] <= srv.RAW_CUTS_MAX)
        assert all(start <= m["offset"] and (length is None or m["offset"] < start + length) for m in out["matches"])
        assert all(m["offset"] % kw.get("align", 1) == 0 for m in out["matches"])
        assert out["bytes_scanned"] <= (length or srv.SEARCH_BYTES_MAX)
        assert out["reached_end"] == (out["next_start"] is None) == (out["stopped"] is None)
        assert not out["reached_end"] or length is None or start + length >= disk_size
        assert out["next_start"] is None or (out["next_start"], out["resume"]) != (start, resume)  # progress
        assert all(("pattern_index" in m) == isinstance(kw.get("pattern"), list) for m in out["matches"])
        got += [(m["offset"], m["encoding"], *([m["pattern_index"]] if "pattern_index" in m else []))
                for m in out["matches"]]
        start, resume = out["next_start"], out["resume"]
    return got


def _alternation(literals: list[str], encoding: str) -> re.Pattern:
    """The oracle for a list of literals, built here and not by the server: each one's bytes in that form, escaped, in
    a group of its own (lastindex names the one re chose), case ignored as the tools' default."""
    codec = "utf-16-le" if encoding == "utf-16le" else encoding
    return re.compile(b"|".join(b"(" + re.escape(t.encode(codec)) + b")" for t in literals), re.IGNORECASE)


def _finditer(disk: bytes, **kw) -> list[tuple]:
    """re.finditer over the whole disk, then only the matches at a multiple of align; for a list of literals, over
    their alternation, with the index of the literal it chose."""
    align = kw.get("align", 1)
    if isinstance(kw["pattern"], list):
        return sorted((m.start(), e, m.lastindex - 1) for e in kw.get("encodings") or ["utf-8", "utf-16le"]
                      for m in _alternation(kw["pattern"], e).finditer(disk) if m.start() % align == 0)
    _, found = srv._needles(kw["pattern"], kw.get("encodings"), False, kw.get("regex", False), True, False)
    return sorted((m.start(), n.encoding) for n in found for m in n.pattern.finditer(disk) if m.start() % align == 0)


def _literals(rng: random.Random) -> list[str]:
    """1 to 4 literals that overlap, are prefixes of each other or repeat, of mixed lengths and case; some with é,
    which is C3 A9 in UTF-8 and E9 in latin-1."""
    return [rng.choice(["aa", "aaa", "a", "ba", "ab", "A", "bab", "a a", "\xe9a", "a\xe9"])
            for _ in range(rng.randint(1, 4))]


def _cut_literals(rng: random.Random) -> list[str]:
    """A short literal listed before a longer one that starts earlier and holds it (round 22 review: ["a", "bab"]):
    where the read stops inside the longer one, only the short one has arrived, and it must not be decided."""
    pair = rng.choice([["a", "bab"], ["b", "abab"], ["a", "baab"], ["ab", "bbab"], ["a", "bbba"], ["A", "ba"]])
    return pair + rng.choice([[], [], ["b"], ["aa"]])


# The encodings the seeded searches draw (None: the default), latin-1 among them (round 18).
DRAWN_ENCODINGS = [None, None, ["utf-8"], ["utf-16le"], ["latin-1"], ["utf-8", "latin-1"], ["utf-16le", "latin-1"]]


async def _count_chain(disk_size: int, cut: bool = False, offsets: set | None = None, **kw) -> dict[str, int]:
    """count_only chained from offset 0 with next_start and resume: the counts summed per encoding. With cut, as
    _chain's. offsets: filled with every call's first_offsets, and with None where a call counted more than it lists."""
    total: dict[str, int] = {}
    start, resume, calls = 0, None, 0
    while start is not None:
        calls += 1
        assert calls <= (60 if cut else 3) * disk_size + 3
        out = await _again_if_cut(cut, start=start, resume=resume, count_only=True, **kw)
        if out is None:
            continue
        assert "matches" not in out and out["count"] == sum(out["counts"].values())
        listed = out.get("first_offsets", [])
        assert listed == sorted(set(listed)) and bool(listed) == bool(out["count"])
        if offsets is not None:
            offsets.update(listed if out["count"] <= srv.textutil.COUNT_OFFSETS else [None])
        # never max_matches nor the page
        assert out["stopped"] in (None, "length", "max_seconds") + (("read_error",) if cut else ())
        assert out["next_start"] is None or (out["next_start"], out["resume"]) != (start, resume)  # progress
        for enc, n in out["counts"].items():
            total[enc] = total.get(enc, 0) + n
        start, resume = out["next_start"], out["resume"]
    return total


async def test_search_bytes_resume_never_restarts_inside_a_reported_match(monkeypatch):
    # Both encodings and a self-overlapping literal: one next_start for both made UTF-8 "aa" restart inside a match
    # (finditer: 17 and 19; reported: 17 and 18).
    disk = b"b\x00\x00b\x00aabbb\x00b\x00bba\x00aaaabbb"
    _disk_in_memory(monkeypatch, disk, 7)
    kw = dict(pattern="aa", max_matches=2, context=0, length=1)
    assert await _chain(len(disk), **kw) == _finditer(disk, **kw)
    assert (17, "utf-8") in _finditer(disk, **kw) and (19, "utf-8") in _finditer(disk, **kw)
    # A match that starts in the range and ends past it: the next call starts after it, not at the range's end.
    disk = b"aaa b"
    _disk_in_memory(monkeypatch, disk, 2)
    kw = dict(pattern="aa", encodings=["utf-8"], length=1)
    assert await _chain(len(disk), **kw) == _finditer(disk, **kw) == [(0, "utf-8")]


async def test_search_bytes_reports_only_matches_that_start_in_the_range(monkeypatch):
    disk = b"".join(b"a" if i in (29, 34, 53) else b"\n" for i in range(60))
    _disk_in_memory(monkeypatch, disk, 7)
    out = await _search_bytes(pattern="^a", regex=True, start=0, length=2)
    assert out["matches"] == [] and not out["reached_end"] and out["stopped"] == "length"
    # The disk ended within what was read past the range: next_start is the first match left out.
    assert out["next_start"] == 29 and out["bytes_scanned"] == 2
    found = await _search_bytes(pattern="^a", regex=True, start=20, length=15)
    assert _found(found) == [(29, "utf-8"), (34, "utf-8")] and found["next_start"] == 53
    # With no match left out, next_start is the range's end (not where the search got past it).
    tail = await _search_bytes(pattern="^a", regex=True, start=54, length=3)
    assert tail["matches"] == [] and tail["next_start"] == 57 and tail["resume"] == "utf-8=57"
    # The range reaching the end of the disk is what reached_end says.
    end = await _search_bytes(pattern="^a", regex=True, start=50, length=10)
    assert _found(end) == [(53, "utf-8")] and end["reached_end"] and end["next_start"] is None


async def test_search_bytes_refuses_a_resume_it_did_not_give(monkeypatch):
    _disk_in_memory(monkeypatch, b"a" * 40, 7)
    first = await _search_bytes(pattern="aa", max_matches=2)
    # Decimal text, each encoding's own position: UTF-16LE "a\0a\0" was searched to the end, without a match.
    assert first["resume"] == "utf-8=4,utf-16le=40" and first["next_start"] == 4
    again = await _search_bytes(pattern="aa", max_matches=2, start=first["next_start"], resume=first["resume"])
    assert _found(again)[0] == (4, "utf-8")
    for start, resume, why in [(4, "utf-8=4", "other encodings"), (5, first["resume"], "another start"),
                               (4, "utf-8=4,utf-8=4", "not one this tool gave"), (4, "x", "not one this tool gave")]:
        with pytest.raises(srv.ToolError, match=why):
            await _search_bytes(pattern="aa", max_matches=2, start=start, resume=resume)


def _scripted_disk(monkeypatch, disk: bytes, chunk: int, script: list) -> list:
    """cdexp's raw stream from `disk`, each stream (in order) following one item of script: None serves it whole,
    an int N resets it (read_failed) after N chunks, a str is a code refusing it before any byte; past the script,
    each stream is served whole; a tuple is the error (status, code, message) refusing it. An offset at or past the end is cdexp's 400 past_end, with the size. Lists (offset, length) asked for."""
    asked: list = []

    async def raw(_disk, _volume, offset, length):
        asked.append((offset, length))
        if offset >= len(disk) and length:
            raise srv.CdexpApiError(400, "past_end", f"the disk has {len(disk)} bytes; offset {offset} is past "
                                    "its end", {"size": len(disk)})  # cdexp 9e0c596's form (raw-past-end)
        step = script[len(asked) - 1] if len(asked) <= len(script) else None
        if isinstance(step, str):
            raise srv.CdexpApiError(503 if step != "read_failed" else 0, step, "refused")
        if isinstance(step, tuple):
            raise srv.CdexpApiError(*step)
        data = disk[offset:offset + length]
        for n, i in enumerate(range(0, len(data), chunk)):
            if n == step:
                raise srv.CdexpApiError(0, "read_failed", CUT)
            yield data[i:i + chunk]
        if step is not None and step >= -(-len(data) // chunk):
            raise srv.CdexpApiError(0, "read_failed", CUT)  # every byte sent, then the reset

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    return asked


DISK_CUT = bytes(range(32, 127)) * 3 + b"needle" + bytes(50) + b"needle" + b"x" * 100  # 285 and 341


async def test_search_bytes_reads_again_from_the_first_byte_not_received(monkeypatch):
    # Backlog (2026-11-12): a download reset mid-way ended the call with a bare read failure. It is read again from
    # the first byte not received, with the same Searcher: the matches are those of an uncut read.
    _scripted_disk(monkeypatch, DISK_CUT, 16, [])
    want = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    asked = _scripted_disk(monkeypatch, DISK_CUT, 16, [18])  # 18 chunks of 16: 288 bytes, inside the first needle
    once = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert _found(once) == _found(want) == [(285, "utf-8"), (341, "utf-8")] and once["matches"] == want["matches"]
    assert once["reached_end"] and once["read_retries"] == 1 and "read_retries" not in want
    assert asked[1][0] == 288 and asked[0][1] - asked[1][1] == 288  # the rest, from the byte the reset stopped at
    # From start, the read begins history bytes before it: the read again goes on from where the cut was.
    asked = _scripted_disk(monkeypatch, DISK_CUT, 16, [3, 2])
    later = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, start=200)
    assert _found(later) == _found(want) and later["read_retries"] == 2
    assert [a for a, _ in asked] == [196, 196 + 48, 196 + 48 + 32] and asked[0][1] - asked[2][1] == 80
    # A read again refused before any byte (the source not answering) is one of the two: the next one goes on.
    _scripted_disk(monkeypatch, DISK_CUT, 16, [5, "source_unreachable"])
    assert _found(await _search_bytes(pattern="needle", encodings=["utf-8"])) == _found(want)
    # Only cdexp's past-the-end refusal ends a read again as the disk's end; another 400, or another code naming the
    # end, is a failed read again.
    for refusal in [(400, "bad_request", "length must be at most 1 bytes"), (0, "read_failed", "past its end")]:
        asked = _scripted_disk(monkeypatch, DISK_CUT, 16, [19, refusal, refusal])
        out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
        assert out["stopped"] == "read_error" and len(asked) == 3 and _found(out) == [(285, "utf-8")], refusal
    # The code is given only as cdexp's identifier: never other text.
    _scripted_disk(monkeypatch, DISK_CUT, 16, [19, 0, (0, "Not a code", "x")])
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["stopped"] == "read_error" and "read_error" not in out


async def test_search_bytes_still_cut_stops_with_read_error_and_goes_on_exactly(monkeypatch):
    # Cut every time, before a byte (batch B, item 15: a read again that brings bytes starts the count again): after
    # two reads again in a row with none, the call gives what it found, and next_start and resume go on exactly.
    asked = _scripted_disk(monkeypatch, DISK_CUT, 16, [19, 0, 0])
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert len(asked) == 1 + srv.RAW_RETRIES and out["stopped"] == "read_error" and not out["reached_end"]
    assert out["read_retries"] == srv.RAW_RETRIES and out["read_error"] == "read_failed"
    assert out["note"] == srv.SEARCH_BYTES_NOTES["read_error"] and "next_start" in out["note"]
    # 19 chunks: 304 bytes. The first needle is decided and reported, the second (at 341) not yet seen.
    assert _found(out) == [(285, "utf-8")] and out["bytes_scanned"] == 304
    assert out["next_start"] == 304 - len("needle") + 1 and out["resume"] == f"utf-8={out['next_start']}"
    _scripted_disk(monkeypatch, DISK_CUT, 16, [])
    rest = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, start=out["next_start"],
                               resume=out["resume"])
    assert _found(rest) == [(341, "utf-8")] and rest["reached_end"]
    # Every time, count_only too: the counts summed are the whole disk's.
    _scripted_disk(monkeypatch, DISK_CUT, 16, [19, 0, 0])
    first = await _search_bytes(pattern="needle", encodings=["utf-8"], count_only=True, context=4)
    assert first["stopped"] == "read_error" and first["counts"] == {"utf-8": 1}
    _scripted_disk(monkeypatch, DISK_CUT, 16, [])
    second = await _search_bytes(pattern="needle", encodings=["utf-8"], count_only=True, context=4,
                                 start=first["next_start"], resume=first["resume"])
    assert second["counts"] == {"utf-8": 1} and second["reached_end"]


async def test_search_bytes_read_errors_that_are_not_a_cut_mid_way_fail_as_before(monkeypatch):
    # Before any byte: cdexp's error, as before, and no read again.
    for script in (["read_failed"], [0], ["source_unreachable"]):
        asked = _scripted_disk(monkeypatch, DISK_CUT, 16, script)
        with pytest.raises(srv.ToolError):
            await _search_bytes(pattern="needle")
        assert len(asked) == 1, script
    # Bytes arrived, then a timeout (a stall past client.TIMEOUT): since the stall item (backlog 2026-11-12) a cut like
    # a reset, read again; still cut, the call stops with read_error and goes on from next_start.
    async def stalled(_disk, _volume, offset, length):
        stalled.asked += 1
        yield DISK_CUT[offset:offset + 4]  # batch B, item 15: 4 bytes a read, so RAW_CUTS_MAX ends it first
        raise srv.CdexpApiError(0, "timeout", "cdexp gui did not answer")
    stalled.asked = 0
    monkeypatch.setattr(srv, "_raw_chunks", stalled)
    out = await _search_bytes(pattern="needle")
    # Each read again brought bytes (batch B, item 15): read on until RAW_CUTS_MAX reads again in all.
    assert stalled.asked == 1 + srv.RAW_CUTS_MAX and out["read_retries"] == srv.RAW_CUTS_MAX
    assert out["stopped"] == "read_error" and out["read_error"] == "timeout"
    # Cut again and again before the search got past start (only history read): nothing to go on from, so the error.
    asked = _scripted_disk(monkeypatch, DISK_CUT, 16, [1, 0, 0])
    with pytest.raises(srv.ToolError, match="cut off"):
        await _search_bytes(pattern="needle", encodings=["utf-8"], start=200, context=48)
    assert len(asked) == 3


async def test_search_bytes_cut_at_the_disk_end_is_a_whole_read(monkeypatch):
    # Every byte sent, then the reset: the read again starts at the end, which cdexp refuses as past it. The disk
    # ended there, so the search is whole: the last matches are decided, and no read_error.
    asked = _scripted_disk(monkeypatch, b"x" * 40 + b"ab", 8, [6])
    out = await _search_bytes(pattern="ab", encodings=["utf-8"], context=0)
    assert asked[1][0] == 42 and len(asked) == 2
    assert _found(out) == [(40, "utf-8")] and out["reached_end"] and out["stopped"] is None
    # Everything asked for arrived before the reset (a range shorter than the disk): no read again, nothing lost.
    asked = _scripted_disk(monkeypatch, b"ab" * 40, 4, [10 ** 6])
    out = await _search_bytes(pattern="ab", encodings=["utf-8"], context=0, length=10)
    assert len(asked) == 1 and out["stopped"] == "length" and len(out["matches"]) == 5


async def test_search_bytes_next_start_at_the_disk_end_reads_from_the_byte_before(monkeypatch):
    # max_matches stopped with next_start the disk's end (literal, context 0: no history); cdexp refuses a read that
    # starts at the end, so the next call failed. Its read starts a byte before start, and ends at once.
    disk = b"a\x00a\x00baaaaaaa\x00a\x00"
    asked = _scripted_disk(monkeypatch, disk, 3, [])
    out = await _search_bytes(pattern="a", max_matches=1, context=0, start=13, resume="utf-16le=13,utf-8=13")
    assert out["next_start"] == len(disk) and out["stopped"] == "length"
    end = await _search_bytes(pattern="a", max_matches=1, context=0, start=out["next_start"], resume=out["resume"])
    assert end["reached_end"] and end["matches"] == [] and end["bytes_scanned"] == 0 and asked[-1][0] == 14
    with pytest.raises(srv.ToolError, match="past"):
        await _search_bytes(pattern="a", context=0, start=len(disk) + 1)


async def test_search_bytes_cut_after_max_seconds_is_not_read_again(monkeypatch):
    import types
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"]))
    asked = []

    async def raw(_disk, _volume, offset, length):
        asked.append(offset)
        for i in range(offset, offset + 19 * 16, 16):
            yield DISK_CUT[i:i + 16]
        now["t"] = 2000.0  # the reset comes after max_seconds
        raise srv.CdexpApiError(0, "read_failed", CUT)

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, max_seconds=1000)
    assert asked == [0] and out["stopped"] == "read_error" and "read_retries" not in out
    assert _found(out) == [(285, "utf-8")]


@pytest.mark.parametrize("cut", [False, True])
@pytest.mark.parametrize("seed", range(4))
async def test_search_bytes_chained_with_resume_is_finditer_over_the_disk(monkeypatch, seed, cut):
    """Seeded random disks, patterns (literals in either or both encodings, regexes that can match empty), chunk
    sizes, max_matches, context and lengths: every match once, in order, exactly as re.finditer finds them. The last
    40 cases search a list of literals: re.finditer over their escaped alternation, with the literal it chose. With
    cut (backlog 2026-11-12), the source's downloads are reset at random points, read again from the cut, and a call
    still cut stops with read_error: the chain is still re.finditer's."""
    rng = random.Random(seed)
    for case in range(140):
        # Every other disk is only a, NUL and b: UTF-8 and UTF-16LE matches of a self-overlapping literal then
        # interleave, as in the review's failing case.
        disk = bytes(rng.choice(b"a\x00b" if case % 2 else b"aAb\x00\n \xc3\xa9\xe9") for _ in range(rng.randint(1, 100)))
        if cut:
            _disk_in_memory_cut(monkeypatch, disk, rng.randint(1, 20), random.Random(rng.random()))
        else:
            _disk_in_memory(monkeypatch, disk, rng.randint(1, 20))
        if case >= 100:
            kw = dict(pattern=(_cut_literals if case % 2 else _literals)(rng), encodings=rng.choice(DRAWN_ENCODINGS))
        elif case % 2:
            kw = dict(pattern=rng.choice(["aa", "aaa", "abab", "a", "ba"]), encodings=None)
        elif rng.random() < 0.4:
            kw: dict = dict(pattern=rng.choice([r"a+", r"\ba", r"(?<=b)a", r"a$", r"^a", r"a*", r"b|", r"|b", r"b??",
                                                r"(?=b)|b", r"(?<!a)a\b", r"\x00a", r"a\x00a"]), regex=True)
        else:
            kw = dict(pattern="".join(rng.choice("ab ") for _ in range(rng.randint(1, 3))),
                      encodings=rng.choice(DRAWN_ENCODINGS))
        kw.update(max_matches=rng.randint(1, 4), context=rng.choice([0, 1, 3, 48]),
                  length=rng.choice([None, rng.randint(1, 40)]), align=rng.choice([1, 1, 2, 3, 4, 8]))
        if case >= 100 and case % 2:  # cut literals: the read's end (range + hold + context) often inside a long one
            kw.update(context=rng.choice([0, 0, 1]), length=rng.randint(1, 6))
        assert await _chain(len(disk), cut, **kw) == _finditer(disk, **kw), (disk, kw)


@pytest.mark.parametrize("cut", [False, True])
@pytest.mark.parametrize("seed", range(4))
async def test_search_bytes_count_only_chained_is_finditers_count(monkeypatch, seed, cut):
    """count_only over the same kind of seeded cases, stopped by length or (on a clock that jumps) by max_seconds:
    the counts summed across the chain are re.finditer's, per encoding, at multiples of align (the last 40 cases:
    over a list of literals' alternation)."""
    import itertools
    import types
    rng = random.Random(seed)
    for case in range(140):
        disk = bytes(rng.choice(b"a\x00b" if case % 2 else b"aAb\x00\n \xc3\xa9\xe9") for _ in range(rng.randint(1, 100)))
        if cut:
            _disk_in_memory_cut(monkeypatch, disk, rng.randint(1, 20), random.Random(rng.random()))
        else:
            _disk_in_memory(monkeypatch, disk, rng.randint(1, 20))
        if case >= 100:
            kw = dict(pattern=(_cut_literals if case % 2 else _literals)(rng), encodings=rng.choice(DRAWN_ENCODINGS))
        elif case % 2:
            kw = dict(pattern=rng.choice(["aa", "aaa", "abab", "a", "ba"]), encodings=None)
        elif rng.random() < 0.4:
            kw = dict(pattern=rng.choice([r"a+", r"\ba", r"(?<=b)a", r"a$", r"^a", r"a*", r"b|", r"|b", r"b??",
                                          r"(?=b)|b", r"(?<!a)a\b", r"\x00a", r"a\x00a"]), regex=True)
        else:
            kw = dict(pattern="".join(rng.choice("ab ") for _ in range(rng.randint(1, 3))),
                      encodings=rng.choice(DRAWN_ENCODINGS))
        kw.update(max_matches=1, context=rng.choice([0, 1, 3, 48]), length=rng.choice([None, rng.randint(1, 40)]),
                  align=rng.choice([1, 1, 2, 3, 4, 8]), max_seconds=1)
        if case >= 100 and case % 2:  # cut literals: the read's end (range + hold + context) often inside a long one
            kw.update(context=rng.choice([0, 0, 1]), length=rng.randint(1, 6))
        clock = itertools.count(0, rng.choice([0, 10]))  # 10: every chunk after the first is past max_seconds
        with monkeypatch.context() as m:
            m.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: next(clock)))
            # The jumping clock drives the stop rule only; a regex's child keeps real time (textutil's clock): its
            # hard deadline, on this test's count, would have passed before any match (security review V1's fix).
            real_matcher = srv._matcher
            m.setattr(srv, "_matcher", lambda patterns, deadline: real_matcher(
                patterns, None if deadline is None else time.monotonic() + 60))
            offsets: set = set()
            got = await _count_chain(len(disk), cut, offsets, **kw)
        want: dict[str, int] = {}
        for _, enc, *_ in _finditer(disk, **kw):
            want[enc] = want.get(enc, 0) + 1
        if None not in offsets:  # round r1224, item 7: first_offsets are re.finditer's too
            assert offsets == {m[0] for m in _finditer(disk, **kw)}, (disk, kw)
        assert {e: n for e, n in got.items() if n} == want, (disk, kw)


def _files_in_memory(monkeypatch, files: dict[str, bytes], chunk: int):
    """cdexp's ticketed downloads, served from `files` (by path) in chunks of `chunk` bytes: no cdexp needed."""
    async def post(*segments, body=None):
        assert segments[-1] == "download-ticket"
        return {"ticket": body["path"]}

    async def chunks(segments, ticket, **_):
        data = files[ticket]
        for i in range(0, len(data), chunk):
            yield data[i:i + chunk]

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)


SEARCH_ARGS = dict(regex=False, multiline=True, dotall=False, case_sensitive=False, encodings=None, context=48)


@pytest.mark.parametrize("seed", range(4))
async def test_file_searches_of_several_literals_are_finditer_over_their_alternation(monkeypatch, seed):
    """cdexp_search_file and cdexp_search_files, over seeded files, lists of literals, encodings, chunk sizes and
    contexts: every match, in order, as re.finditer finds it over the escaped alternation, with the literal it chose
    (and with max_matches reached, the first max_matches of them)."""
    rng = random.Random(seed)
    for case in range(60):
        files = {f"/f{i}": bytes(rng.choice(b"a\x00b" if case % 2 else b"aAb\x00\n \xc3\xa9\xe9") for _ in range(rng.randint(0, 120)))
                 for i in range(3)}
        _files_in_memory(monkeypatch, files, rng.randint(1, 20))
        _selection(monkeypatch, [{"path": p, "ref": i, "size": len(d)} for i, (p, d) in enumerate(files.items())])
        kw = dict(pattern=_literals(rng), encodings=rng.choice(DRAWN_ENCODINGS))
        cap = rng.choice([3, 500])
        args = {**SEARCH_ARGS, **kw, "context": rng.choice([0, 1, 3, 48])}
        want = {p: [(s, e, i) for s, e, i in _finditer(d, **kw)] for p, d in files.items()}
        for path, data in files.items():
            out = await srv.cdexp_search_file(disk="d", volume="0", path=path, ref=None, stream="", variant="",
                                              max_matches=cap, scan_max_bytes=1 << 20, **args)
            got = [(m["offset"], m["encoding"], m["pattern_index"]) for m in out["matches"]]
            assert got == want[path][:cap], (data, kw)
            # Exactly cap matches: max_matches if they filled up before the file's end was read.
            assert out["stopped"] in (("max_matches",) if len(want[path]) > cap else (None,) if len(want[path]) < cap
                                      else ("max_matches", None))
        many = await srv.cdexp_search_files(disk="d", volume="0", name="*", under="/", deleted="include", exclude="",
                                            max_files=50, offset=0, max_matches=cap, max_total_matches=2000,
                                            scan_max_bytes=1 << 20, total_max_bytes=1 << 30, max_seconds=300, **args)
        # The page can stop the run, or leave matches out of a file: what is reported is then the start of it.
        searched = list(files)[:many["next_offset"]]
        assert [f["path"] for f in many["files"]] == [p for p in searched if want[p]], (files, kw)
        for f in many["files"]:
            got = [(m["offset"], m["encoding"], m["pattern_index"]) for m in f["matches"]]
            assert got == want[f["path"]][:cap][:len(got)] and (got or "matches_left_out" in f), (files, kw)
            assert "matches_left_out" in f or len(got) == len(want[f["path"]][:cap]), (files, kw)


async def test_search_tools_take_a_list_of_literals_and_refuse_bad_ones(call, indexed_meta):
    both = await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/$MFT",
                      pattern=["whose?", "stomped.txt"])
    alone = [await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/$MFT", pattern=p)
             for p in ("whose?", "stomped.txt")]
    assert both["matches"] and {(m["offset"], m["encoding"], m["pattern_index"]) for m in both["matches"]} == {
        (m["offset"], m["encoding"], i) for i, one in enumerate(alone) for m in one["matches"]}
    for bad, why in [(dict(pattern=["a", "b"], regex=True), "for literals"), (dict(pattern=[]), "pattern"),
                     (dict(pattern=["a", ""]), "pattern"), (dict(pattern=["a"] * 65), "pattern")]:
        for tool in ("cdexp_search_file", "cdexp_search_files", "cdexp_search_bytes"):
            where = {"path": "/$MFT"} if tool == "cdexp_search_file" else {}
            with pytest.raises(ToolFailed, match=why):
                await call(tool, disk=indexed_meta, volume="0", **where, **bad)


async def test_search_bytes_align_resumes_after_a_match_left_out_across_the_range_end(monkeypatch):
    # "aa" at 1 (not a multiple of 2) runs past the range's end, 2: re.finditer goes on at 3, so the "aa" at 2 is
    # no match, and neither a chain of calls nor a count may find it.
    disk = b"baaab"
    _disk_in_memory(monkeypatch, disk, 2)
    kw = dict(pattern="aa", encodings=["utf-8"], align=2, length=2, context=0)
    assert _finditer(disk, **kw) == [] and await _chain(len(disk), **kw) == []
    assert await _count_chain(len(disk), **kw) == {"utf-8": 0}
    first = await _search_bytes(start=0, **kw)
    assert first["resume"] == "utf-8=3" and first["next_start"] == 3


async def test_search_bytes_align_and_count_only_cut_the_flood(monkeypatch):
    # The real-world eval's case: a ZIP signature at every 512-byte sector start, and many more inside the data.
    sector = b"PK\x03\x04" + b"xPK\x03\x04" * 20 + b"\x00" * (512 - 4 - 5 * 20)
    disk = sector * 8
    _disk_in_memory(monkeypatch, disk, 100)
    every = await _search_bytes(pattern="PK\x03\x04", encodings=["utf-8"], max_matches=2000, context=0)
    assert len(every["matches"]) == 8 * 21
    out = await _search_bytes(pattern="PK\x03\x04", encodings=["utf-8"], align=512, max_matches=3)
    assert [m["offset"] for m in out["matches"]] == [0, 512, 1024] and out["next_start"] == 1536
    assert out["align"] == 512 and out["stopped"] == "max_matches"
    counted = await _search_bytes(pattern="PK\x03\x04", encodings=["utf-8"], count_only=True, max_matches=1)
    assert counted["count"] == 8 * 21 and counted["counts"] == {"utf-8": 8 * 21} and counted["reached_end"]
    assert "matches" not in counted and counted["next_start"] is None
    sectors = await _search_bytes(pattern="PK\x03\x04", encodings=["utf-8"], count_only=True, align=512)
    assert sectors["count"] == 8
    # round r1224, item 7: a count says where its first matches start
    assert counted["first_offsets"] == [m["offset"] for m in every["matches"]][:20] and len(counted["first_offsets"]) == 20
    assert counted["first_offsets_note"] == srv.FIRST_OFFSETS_NOTE
    assert sectors["first_offsets"] == [512 * i for i in range(8)]
    assert "first_offsets" not in every


async def test_a_counts_first_offsets_are_the_lowest_of_every_encoding(monkeypatch):
    disk = b"\x00" * 7 + b"ab" * 30 + b"\x00" * 5 + b"a\x00b\x00" * 30 + b"\x00" * 40
    _disk_in_memory(monkeypatch, disk, 1000)
    wide = await _search_bytes(pattern="ab", encodings=["utf-16le", "utf-8"], count_only=True)
    assert wide["counts"] == {"utf-16le": 30, "utf-8": 30}
    assert wide["first_offsets"] == [7 + 2 * i for i in range(20)]
    none = await _search_bytes(pattern="zz", encodings=["utf-8"], count_only=True)
    assert none["count"] == 0 and "first_offsets" not in none
    past = await _search_bytes(pattern="ab", encodings=["utf-8"], count_only=True, length=10)
    assert past["first_offsets"] == [7, 9]  # a match past the range is the next call's


async def test_udf_history_is_an_analysis_without_extract(call, monkeypatch):
    with pytest.raises(ToolFailed, match="extract"):
        await call("cdexp_run_analysis", disk="fat", volume="0", kind="udf-history", options={"extract": "/tmp/x"})

    async def old():
        return ["fat-orphans"]

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no udf-history support.*1cd8cf0"):
        await call("cdexp_run_analysis", disk="fat", volume="0", kind="udf-history")


async def test_ls_passes_cdexps_note_on(call, monkeypatch):
    import httpx
    real_get = srv.client.get

    async def noted(*segments, params=None):
        if segments[-1] == "ls":
            return [], httpx.Headers({"X-Cdexp-Note": "a%20deleted%20directory%20whose%20first%20cluster%20is%20in"
                                                       "%20use%20again%1b"})
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", noted)
    out = await call("cdexp_ls", disk="fat", volume="0", path="@3245600")
    assert out["note"].startswith("a deleted directory whose first cluster") and "\x1b" not in out["note"]


async def test_deleted_exfat_entries_say_whether_their_bytes_were_read(call):
    await call("cdexp_index_volume", disk="exfat", volume="0", wait_seconds=30)
    found = await call("cdexp_find", disk="exfat", volume="0", deleted="only")
    contents = {e["path"]: e["exfat_recovery"]["contents"] for e in found["entries"]}
    # A deleted file whose clusters were reused is not read as its own (cdexp 1cd8cf0 and later).
    assert contents["/staging/stale.bin"] == "clusters in use again"
    assert contents["/trash/deleted.bin"] == "contiguous and free"


async def test_registry_shows_times_windows_writes_as_numbers(call, monkeypatch):
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "registry":
            return {"key": "x", "written": None, "subkeys": [], "values": [
                {"name": "InstallDate", "type": "REG_DWORD", "data": 1092955707},
                {"name": "ShutdownTime", "type": "REG_BINARY", "data": "a0b1c5f4e98cc401"},
                {"name": "InstallDate", "type": "REG_SZ", "data": "20040819"},
                {"name": "Other", "type": "REG_DWORD", "data": 1092955707},
                {"name": "ShutdownTime", "type": "REG_BINARY", "data": "ff" * 8}]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    values = (await call("cdexp_registry", disk="ntfs", volume="0", hive="/x"))["values"]
    assert values[0]["time_utc"] == "2004-08-19T22:48:27Z" and values[0]["time_format"] == "unix"
    assert values[1]["time_format"] == "filetime" and values[1]["time_utc"].startswith("2004-")
    assert "time_utc" not in values[2] and "time_utc" not in values[3]  # a date string, and an unknown name
    assert "time_utc" not in values[4] and values[4]["data"] == "ff" * 8  # past year 9999: shown, not decoded


async def test_triage_suggests_the_recovery_analyses_and_shows_volume_notes(call):
    await call("cdexp_index_volume", disk="hidden", volume="at:1048576", wait_seconds=30)
    out = await call("cdexp_triage", disk="hidden", volume="at:1048576")
    assert out["fs_type"] == "fat"  # from the volume itself: the layout does not list at: volumes
    assert any(s.startswith("fat-orphans") for s in out["suggested_analyses"])
    assert any("formatted elsewhere" in n for n in out["volume_notes"])


async def test_fat_times_are_marked_local_in_every_view(call, indexed_ntfs):
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)
    brief = (await call("cdexp_ls", disk="fat", volume="0"))["entries"]
    assert brief and all(e.get("local_times") is True for e in brief)  # a summary without it reads as UTC
    found = (await call("cdexp_find", disk="fat", volume="0", pattern="README.TXT"))["entries"]
    assert found[0]["local_times"] is True
    assert not any("local_times" in e for e in (await call("cdexp_ls", disk="ntfs", volume="0"))["entries"])


async def test_disk_info_counts_what_lies_outside_every_volume(call, monkeypatch):
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments == ("disks", "stick"):
            return {"name": "stick", "size": 4_004_511_744, "volumes": [
                {"label": "0", "offset": 65536, "size": 1 << 30}, {"label": "0@vss1", "offset": 65536, "size": 1 << 30}]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    out = await call("cdexp_disk_info", disk="stick")
    assert out["outside_volumes_bytes"] == 4_004_511_744 - (1 << 30)  # a shadow copy over its partition counts once
    assert "check-disk" in out["outside_volumes_note"]
    whole = await call("cdexp_disk_info", disk="hidden")
    assert whole["outside_volumes_bytes"] == 0 and "outside_volumes_note" not in whole


async def test_volume_offsets_say_where_the_volume_starts_on_the_disk(call, indexed_ntfs):
    read = await call("cdexp_read_bytes", disk="hidden", volume="at:1048576", offset="0", length=16, encoding="hex")
    assert read["volume_disk_offset"] == 1048576
    assert "volume_disk_offset" not in await call("cdexp_read_bytes", disk="hidden", offset="0", length=16)
    found = await call("cdexp_search_bytes", disk="hidden", volume="at:1048576", pattern="README")
    assert found["volume_disk_offset"] == 1048576
    assert (await call("cdexp_search_bytes", disk="ntfs", volume="0", pattern="NTFS", length=512))["volume_disk_offset"] == 0
    await call("cdexp_index_volume", disk="hidden", volume="at:1048576", wait_seconds=30)
    out = await call("cdexp_run_analysis", disk="hidden", volume="at:1048576", kind="fat-orphans", wait_seconds=30)
    assert out["volume_disk_offset"] == 1048576


async def test_check_disk_names_the_tool_its_advice_means(call):
    out = await call("cdexp_run_analysis", disk="hidden", kind="check-disk", wait_seconds=30)
    assert "cdexp_export_range" in out["next"]


async def test_an_empty_index_carries_the_volumes_notes(call, monkeypatch):
    real_post, real_get = srv.client.post, srv.client.get

    async def post(*segments, body=None):
        if segments[-1] == "index":
            return {"job": {"id": 7, "kind": "index", "status": "done", "message": "Indexed in 0.0s (0 names)"}}
        return await real_post(*segments, body=body)

    async def get(*segments, params=None):
        if segments[-1] == "metadata":
            return {"fs_type": "fat", "fields": {}, "notes": ["FSInfo says 261119 of 261120 clusters are free"]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_index_volume", disk="fat", volume="0")
    assert out["volume_notes"] == ["FSInfo says 261119 of 261120 clusters are free"]


async def test_timezone_reports_the_offsets_a_disc_recorded(call, monkeypatch):
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] == "timezone":
            return {"volume": "0", "fs_type": "udf", "found": []}, {}
        if segments[-1] == "metadata":
            return {"fs_type": "udf", "fields": {"recorded": "2015-03-24T20:53:17Z", "recorded_utc_offset": "-04:00",
                                                 "integrity_recorded_utc_offset": None,
                                                 "created_utc_offset": "\x1b[31m"}, "notes": []}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_timezone", disk="ntfs", volume="0")
    assert out["volume_recorded_offsets"] == {"recorded_utc_offset": "-04:00"}  # malformed and null ones left out



DESCRIPTION_MAX = 2048  # Claude Code cut a tool's description there before v2.1.296 (4096 since): the rest is unseen
INSTRUCTIONS_MAX = 4096  # the server's instructions are cut there too


async def test_every_tool_description_is_read_whole():
    for tool in await srv.mcp.list_tools():
        assert len(tool.description or "") <= DESCRIPTION_MAX - 200, (tool.name, len(tool.description or ""))
    assert len(srv.INSTRUCTIONS) <= INSTRUCTIONS_MAX - 200


async def test_analysis_help_gives_each_kinds_options(call):
    newer = {"diff": ["csv"]} if await srv._declared(srv.DIFF_CSV_FEATURE) else {}  # test_1224_candidate.py has both cases
    for kind in srv.ANALYSIS_HELP:
        out = await call("cdexp_analysis_help", kind=kind)
        assert kind in out["help"] and out["formats"] == [*srv.RESULT_FORMATS.get(kind, []), *newer.get(kind, [])], kind
    diff = await call("cdexp_analysis_help", kind="diff")
    assert "other_disk" in diff["help"] and "under" in diff["options"] and not diff["disk_level"]
    assert (await call("cdexp_analysis_help", kind="check-disk"))["disk_level"]
    assert set(srv.ANALYSIS_HELP) == set(srv.AnalysisKind.__args__)


def test_evtx_help_names_the_system_log_ids_round_13_missed():
    # Burns (provider cdrom, no event ID: round 21), devices and shutdowns.
    help_ = srv.ANALYSIS_HELP["evtx"]
    assert all(re.search(rf"\b{i}\b", help_) for i in (20001, 20003, 6005, 6006, 6008))
    assert "cdrom" in help_ and "UserPnp" in help_ and len(help_) < 1400


async def test_decode_time_gives_utc_for_a_local_time_and_its_offset(call):
    out = await call("cdexp_decode_time", values=["0x46788852"], format="dos", utc_offset="-04:00")
    assert out["items"][0]["local"] == "2015-03-24T17:02:36" and out["items"][0]["utc"] == "2015-03-24T21:02:36Z"
    log = await call("cdexp_decode_time", values=["2004-08-20T10:52:00"], format="local", utc_offset="-05:00")
    assert log["items"][0]["utc"] == "2004-08-20T15:52:00Z"
    with pytest.raises(ToolFailed, match="needs utc_offset"):
        await call("cdexp_decode_time", values=["2004-08-20T10:52:00"], format="local")
    plain = await call("cdexp_decode_time", values=["0x46788852"], format="dos")
    assert "utc" not in plain["items"][0]


async def test_registry_previews_utf16_text_in_binary_values(call, monkeypatch):
    real_get = srv.client.get
    text = "secret".encode("utf-16-le") + b"\x00\x00\x9a\x01"

    async def stub(*segments, params=None):
        if segments[-1] == "registry":
            return {"key": "x", "written": None, "subkeys": [], "values": [
                {"name": "POP3 Password2", "type": "REG_BINARY", "data": text.hex()},
                {"name": "Blob", "type": "REG_BINARY", "data": "00ff1b5b33316d00"},
                {"name": "Esc", "type": "REG_BINARY", "data": ("abcd\x1b[31m".encode("utf-16-le")).hex()},
                {"name": "Header", "type": "REG_BINARY",
                 "data": (b"\x01\x02" + "pop.sbcglobal.net".encode("utf-16-le") + b"\x00\x00\xbf\xed").hex()}]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    values = (await call("cdexp_registry", disk="ntfs", volume="0", hive="/x"))["values"]
    assert values[0]["utf16_text"] == "secret" and "utf16_text" not in values[1]
    assert values[2]["utf16_text"] == "abcd"  # the text stops at a control character, never carries it
    assert values[0]["utf16_text_at"] == 0
    assert values[3]["utf16_text"] == "pop.sbcglobal.net" and values[3]["utf16_text_at"] == 2  # past its header


async def test_triage_groups_its_findings_by_top_folder(call, indexed_ntfs, monkeypatch):
    import httpx
    real_get = srv.client.get
    rows = [{"path": f"/WIN98/f{i}"} for i in range(30)] + [{"path": "/Users/x/a"}, {"path": "/Users/x/b"}]

    async def stub(*segments, params=None):
        if segments[-1] == "find" and (params or {}).get("with") == "truncated-times":
            return rows, httpx.Headers()
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    out = await call("cdexp_triage", disk="ntfs", volume="0")
    assert out["anomalies"]["truncated-times"]["by_top_folder"] == {"/WIN98": 30, "/Users": 2}


async def test_a_search_cut_at_scan_max_bytes_sees_no_false_end(call, indexed_ntfs):
    # "file 201" read to 4 bytes is "file": e$ must not match at 3, as if the file ended there.
    cut = await call("cdexp_search_file", disk="ntfs", volume="0", path="/big/renamed-201.txt", pattern="e$",
                     regex=True, scan_max_bytes=4)
    assert cut["matches"] == [] and cut["stopped"] == "scan_max_bytes"
    # A match the cut cannot change is still reported, though its after-context runs past the cut.
    early = await call("cdexp_search_file", disk="ntfs", volume="0", path="/big/renamed-201.txt", pattern="f",
                       context=512, scan_max_bytes=4)
    assert [m["offset"] for m in early["matches"]] == [0] and early["stopped"] == "scan_max_bytes"
    whole = await call("cdexp_search_file", disk="ntfs", volume="0", path="/big/renamed-201.txt", pattern="1$",
                       regex=True)
    assert [m["offset"] for m in whole["matches"]] == [7]  # at the real end, $ still matches


async def test_times_show_both_clocks_where_the_raw_one_misleads(call, indexed_ntfs, monkeypatch):
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)
    fat = (await call("cdexp_ls", disk="fat", volume="0"))["entries"][0]
    assert fat["times"]["mtime"]["utc"] is None and "no zone" in fat["times"]["mtime"]["basis"]
    ntfs = (await call("cdexp_ls", disk="ntfs", volume="0"))["entries"]
    assert not any("times" in e for e in ntfs)  # UTC recorded: the summary stays small
    assert "times" in (await call("cdexp_ls", disk="ntfs", volume="0", full=True))["entries"][0]
    none = await call("cdexp_zone", disk="fat", volume="0")
    assert none["zone"] is None and none["zone_none_note"] == srv.ZONE_NONE_NOTE  # round r1224, item 9
    assert "cdexp_match_hashes" in srv.ZONE_NONE_NOTE and "time_offset" in srv.ZONE_NONE_NOTE

    async def old():
        return ["raw-read"]

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no times-local support.*0af98af"):
        await call("cdexp_zone", disk="fat", volume="0")


async def test_read_files_reads_one_stream_of_every_path(call, indexed_ntfs):
    batch = await call("cdexp_read_files", disk=indexed_ntfs, volume="0", paths=["/$Secure"], stream="$SDS",
                       max_bytes_each=64, encoding="hex")
    one = await call("cdexp_read_file", disk=indexed_ntfs, volume="0", path="/$Secure", stream="$SDS",
                     max_bytes=64, encoding="hex")
    item, = batch["items"]
    assert item["stream"] == "$SDS" and item["data"] == one["data"] and item["bytes"] == 64


async def test_find_says_its_patterns_are_not_regexes(call, indexed_ntfs):
    out = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="*", exclude="/(big|x)*")
    assert "literal characters" in out["pattern_note"]
    assert "pattern_note" not in await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="*.txt")


async def test_find_can_return_each_exfat_times_offset(call):
    await call("cdexp_index_volume", disk="exfat", volume="0", wait_seconds=30)
    out = await call("cdexp_find", disk="exfat", volume="0", pattern="*", kind=["file"], fields=["utc_offsets"])
    assert any(isinstance(e.get("utc_offsets"), dict) for e in out["entries"])


async def test_triage_points_to_the_recycle_bin(call, indexed_ntfs, monkeypatch):
    import httpx
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "find" and (params or {}).get("pattern") in ("INFO2", "$I*"):
            rows = {"INFO2": [{"path": "/RECYCLER/S-1-5-21-1003/INFO2", "kind": "file"}],
                    "$I*": [{"path": "/$Recycle.Bin/S-1-5-21-1001/$IAB12CD.doc", "kind": "file"},
                            {"path": "/Users/x/$Iother", "kind": "file"}]}[params["pattern"]]
            return rows, httpx.Headers()
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    out = await call("cdexp_triage", disk="ntfs", volume="0")
    assert out["recycle_bin"]["index_files"] == 2 and "/Users/x/$Iother" not in out["recycle_bin"]["paths"]


async def test_cut_reads_give_the_offset_to_go_on_from(call, indexed_ntfs):
    out = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", max_bytes=65536, encoding="hex")
    assert out["next_offset"] == out["returned"]
    raw = await call("cdexp_read_bytes", disk="hidden", offset="0x100", length=65536, encoding="hex")
    assert raw["next_offset"] == 0x100 + raw["returned"]


async def test_a_byte_search_cut_by_time_says_how_long_the_rest_would_take(call, monkeypatch):
    class Clock:
        now = 0.0

        def monotonic(self):
            Clock.now += 0.5
            return Clock.now

    monkeypatch.setattr(srv, "time", Clock())
    out = await call("cdexp_search_bytes", disk="hidden", pattern="README", max_seconds=1)
    assert out["stopped"] == "max_seconds" and out["bytes_per_second"] > 0
    assert out["estimated_seconds_left"] >= 0


# -- cdexp_file_types ------------------------------------------------------------------------------

def _serve(monkeypatch, data: bytes, chunk: int = 1000) -> dict:
    """srv._raw_chunks replaced by a stream of `data` in small chunks; counts what was pulled and whether the
    stream was closed."""
    seen: dict = {"pulled": 0, "closed": 0, "calls": []}

    async def fake(disk, volume, offset, length):
        seen["calls"].append((disk, volume, offset, length))
        seen.setdefault("closed_before", []).append(seen["closed"])
        try:
            for at in range(0, len(data), chunk):
                seen["pulled"] += len(data[at:at + chunk])
                yield data[at:at + chunk]
        finally:
            seen["closed"] += 1

    monkeypatch.setattr(srv, "_raw_chunks", fake)
    return seen


async def test_file_types_of_indexed_and_raw_items(call):
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    out = await call("cdexp_file_types", disk="hidden", volume=label, items=[
        {"path": "/README.TXT"}, {"path": "/no-such-file.doc"}, {"offset": "0x100000", "volume": "", "name": "x.img"},
        {"offset": "0"}, {"offset": str(HELLO), "volume": "", "name": "hello.pdf", "length": 21},
        {"offset": str(HELLO), "volume": "", "length": 5}])
    readme, missing, boot, volstart, hello, hel = out["items"]
    assert hel["bytes_read"] == 5 and hel["type"] == "text" and hel["length"] == 5
    assert "untrusted" in out["_untrusted"] and out["next_index"] is None
    # cdexp a21ac27+ types indexed files itself: its verdict, with ours beside it as a cross-check.
    assert readme["file_type"] == "text" and readme["type_mismatch"] is None and readme["agree"] is True
    ours = readme["signature"]
    assert (ours["type"], ours["encoding"], ours["extension"], ours["mismatch"]) == ("text", "utf-8", "TXT", False)
    assert ours["bytes_read"] == len(b"hello from a floppy\r\n") and ours["matched"] is None
    assert "error" in missing and missing["path"] == "/no-such-file.doc"
    assert boot["type"] == "fat-boot-sector" and boot["offset"] == 1 << 20 and boot["mismatch"] is None
    assert volstart["type"] == "fat-boot-sector" and "extension" not in volstart  # the volume's own first byte
    # With length (fat-orphans' size), the read stops at the file's end: text, and not the PDF its name claims.
    assert hello["type"] == "text" and hello["mismatch"] is True and hello["expected_types"] == ["pdf"]
    no_volume, = (await call("cdexp_file_types", disk="hidden", volume="", items=[{"path": "/README.TXT"}]))["items"]
    assert no_volume["error"] == "a path item needs a volume"
    with pytest.raises(ToolFailed, match="exactly one"):
        await call("cdexp_file_types", disk="hidden", volume=label, items=[{"path": "/a", "offset": "0"}])
    with pytest.raises(ToolFailed, match="ref goes with path"):
        await call("cdexp_file_types", disk="hidden", volume=label, items=[{"offset": "0", "ref": 3}])


async def test_file_types_finds_an_office_document_under_another_name(call, monkeypatch):
    from test_filetypes import SAMPLES, ole
    seen = _serve(monkeypatch, SAMPLES["docx"] + bytes(1 << 20))
    out = await call("cdexp_file_types", disk="hidden", volume="", items=[
        {"offset": "4096", "name": "Recordings/voice.AMR"}, {"offset": "0x10", "volume": "at:1048576"}])
    amr, other = out["items"]
    assert (amr["type"], amr["extension"], amr["expected_types"], amr["mismatch"]) == ("docx", "AMR", ["amr"], True)
    assert amr["matched"] == {"offset": 0, "hex": "504b0304"} and amr["detail"].startswith("[Content_Types]")
    limit = srv.filetypes.OLE_LIMIT
    assert seen["calls"] == [("hidden", "", 4096, limit), ("hidden", "at:1048576", 16, limit)]
    assert seen["pulled"] <= 2 * (srv.filetypes.HEAD + 1000) and seen["closed"] == 2  # the head only
    assert seen["closed_before"] == [0, 1]  # each stream closed as soon as its type is known
    # An OLE2 directory 51 KB in: read on to it, and no further.
    far = ole(["WordDocument", "1Table"], pad_sectors=100)
    seen = _serve(monkeypatch, far + bytes(1 << 20))
    doc, = (await call("cdexp_file_types", disk="hidden", volume="", items=[{"offset": "0", "name": "a.db"}]))["items"]
    assert doc["type"] == "doc" and doc["mismatch"] is True and doc["expected_types"] == ["ole", "sqlite"]
    assert len(far) <= doc["bytes_read"] < len(far) + 1000 and seen["pulled"] == doc["bytes_read"]


async def test_file_types_reads_an_indexed_file_through_its_download(call, monkeypatch):
    from test_filetypes import SAMPLES
    await call("cdexp_index_volume", disk="hidden", volume="at:1048576", wait_seconds=30)
    routes = []

    async def chunks(segments, ticket, **_):
        routes.append(segments[-1])
        yield SAMPLES["xls"]

    monkeypatch.setattr(srv.client, "chunks", chunks)
    item, = (await call("cdexp_file_types", disk="hidden", volume="at:1048576",
                        items=[{"path": "/README.TXT"}]))["items"]
    # cdexp read the real bytes (text); ours were served an xls: the cross-check says they disagree.
    assert routes == ["download"] and item["file_type"] == "text" and item["type_mismatch"] is None
    assert item["signature"]["type"] == "xls" and item["signature"]["mismatch"] is True and item["agree"] is False

    real_features = srv._features

    async def older():  # a cdexp before file-types: ours alone, flat, and the entry route is not asked
        return [f for f in (await real_features()) or [] if f != "file-types"]

    real_get = srv.client.get

    async def get(*segments, params=None):
        assert segments[-1] != "entry"
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv, "_features", older)
    monkeypatch.setattr(srv.client, "get", get)
    item, = (await call("cdexp_file_types", disk="hidden", volume="at:1048576",
                        items=[{"path": "/README.TXT"}]))["items"]
    assert "file_type" not in item and "signature" not in item
    assert item["type"] == "xls" and item["mismatch"] is True and item["matched"]["hex"] == "d0cf11e0a1b11ae1"


async def test_file_types_passes_cdexps_mismatch_text_as_data(call, monkeypatch, texts):
    await call("cdexp_index_volume", disk="hidden", volume="at:1048576", wait_seconds=30)
    real_get = srv.client.get

    async def get(*segments, params=None):
        got, extra = await real_get(*segments, params=params)
        if segments[-1] == "entry":
            got = {**got, "file_type": "Word document (Office Open XML)",
                   "type_mismatch": "named .‮TXT\u001b[31m but its contents are a Word document"}
        return got, extra

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_file_types", disk="hidden", volume="at:1048576", items=[{"path": "/README.TXT"}])
    item, = out["items"]
    assert item["type_mismatch"].startswith("named .‮TXT") and item["agree"] is False  # as cdexp gave it
    assert "untrusted" in out["_untrusted"] and "note" not in out
    assert srv._typed_under("hidden", "at:1048576", "/") == 1  # round r1212, item 14: kept for doc-meta's by_content


async def test_file_types_stays_within_the_page_budget(call, monkeypatch, texts):
    seen = _serve(monkeypatch, b"plain text\n")
    items = [{"offset": str(i), "name": f"{'n' * 900}{i}.txt"} for i in range(100)]
    out = await call("cdexp_file_types", disk="hidden", volume="", items=items)
    assert 0 < out["next_index"] < 100 and len(out["items"]) == out["next_index"]
    assert out["next_index"] < len(seen["calls"]) < out["next_index"] + 5  # reading stops once the page is full
    assert out["not_read"] is None or out["not_read"][0] == items[out["next_index"]]
    assert f"items[{out['next_index']}:]" in out["note"]
    assert len(texts[-1].encode()) <= PAGE_BUDGET



async def test_find_keeps_only_files_whose_contents_do_not_fit_their_name(call, monkeypatch):
    await call("cdexp_index_volume", disk="disguised", volume="0", wait_seconds=30)
    odd = await call("cdexp_find", disk="disguised", volume="0", pattern="*", type_mismatch=True)
    assert [e["path"] for e in odd["entries"]] == ["/photos/holiday.jpg"]
    assert odd["entries"][0]["type_mismatch"] and odd["entries"][0]["file_type"]  # kept in the summary
    listed = {e["name"]: e for e in (await call("cdexp_ls", disk="disguised", volume="0", path="/photos",
                                                types=True))["entries"]}
    assert listed["holiday.jpg"]["type_mismatch"] and not listed["notes.txt"].get("type_mismatch")
    plain = (await call("cdexp_ls", disk="disguised", volume="0", path="/photos"))["entries"]
    assert not any("file_type" in e for e in plain)

    async def old():
        return ["raw-read"]

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no file-types support.*a21ac27"):
        await call("cdexp_find", disk="disguised", volume="0", type_mismatch=True)


async def test_find_maps_a_tree_by_folder(call, indexed_ntfs):
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", by_folder=True)
    assert "entries" not in out and out["by_folder"]["/big"]["entries"] > 1
    assert sum(g["entries"] for g in out["by_folder"].values()) == out["matched"]
    inside = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", under="/big", by_folder=True)
    assert list(inside["by_folder"]) == ["/big/"]  # files directly in /big


async def test_find_says_when_its_folder_does_not_exist(call, indexed_ntfs):
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", under="/no/such/place")
    assert out["matched"] == 0 and "no such folder" in out["under_note"]
    empty = await call("cdexp_find", disk="ntfs", volume="0", pattern="*.nothing", under="/big")
    assert empty["under_note"] == "the folder exists; nothing in it matches"


async def test_timezone_points_elsewhere_when_nothing_is_found(call, monkeypatch):
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] == "timezone":
            return {"volume": "0", "fs_type": "fat", "found": []}, {}
        if segments[-1] == "metadata":
            return {"fs_type": "fat", "fields": {}, "notes": []}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_timezone", disk="ntfs", volume="0")
    assert "removable media" in out["none_found_note"]


async def test_sources_can_be_hidden_for_a_blind_examination(call, monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    assert all(d["description"] == srv.HIDDEN_SOURCE for d in (await call("cdexp_list_disks"))["disks"])
    assert (await call("cdexp_disk_info", disk="ntfs"))["description"] == srv.HIDDEN_SOURCE
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV)
    assert (await call("cdexp_disk_info", disk="ntfs"))["description"] != srv.HIDDEN_SOURCE


async def test_match_hashes_one_large_group_keeps_its_sha256_and_the_groups_after_it(call, monkeypatch):
    runs = ";".join(f"{1_000_000 + 8192 * i}+4096" for i in range(60))[:1000]
    rows = {"1": [{"path": f"/v{i}/DOC.DOC", "size": 123456, "sha256": "a" * 64, "data_runs": runs,
                   "modified": "2004-08-19T22:48:27Z", "created": "2004-08-19T22:48:27Z"} for i in range(40)]
            + [{"path": f"/b{i}", "size": 1, "sha256": "b" * 64} for i in range(2)]}

    async def job_in(job_id):
        return job_id.split("-")[1]

    async def get(*segments, params=None):
        return {"rows": rows[segments[1]][params["offset"]:], "total": len(rows[segments[1]])}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_match_hashes", job_ids=["1-1"], hashes=[c * 64 for c in "0123456789cdef"] + ["a" * 64])
    big, small = out["groups"]
    assert big["sha256"] == "a" * 64 and big["rows_total"] == 40 and 0 < len(big["rows"]) < 40
    assert big["rows_left_out"] == srv.MATCH_ROWS_LEFT_OUT and big["given"] and big["jobs"] == 1
    assert small["sha256"] == "b" * 64 and len(small["rows"]) == 2 and "rows_left_out" not in small
    assert srv._size(out) <= PAGE_BUDGET and "note" not in out


async def test_match_hashes_finds_the_same_file_in_two_jobs(call, monkeypatch):
    rows = {"1": [{"directory": "/design", "name": "winter_storm.amr", "size": 9, "sha256": "a" * 64},
                  {"directory": "/x", "name": "only-here", "size": 1, "sha256": "b" * 64}],
            "2": [{"path": "/de/winter_storm.amr", "size": 9, "sha256": "A" * 64},
                  {"path": "/dir", "size": 0, "sha256": None}]}

    async def job_in(job_id):
        return job_id.split("-")[1]

    async def get(*segments, params=None):
        if segments[0] == "jobs":
            page = rows[segments[1]][params["offset"]:]
            return {"rows": page, "total": len(rows[segments[1]])}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"], hashes=["c" * 64])
    group, = out["groups"]
    assert group["jobs"] == 2 and [r["path"] for r in group["rows"]] == ["/design/winter_storm.amr", "/de/winter_storm.amr"]
    assert out["not_found"] == ["c" * 64] and out["hashed_rows"] == 3
    assert "given" not in group and "single_row_groups" not in out
    # A given hash found once is a group of one row, and says why it is there.
    given = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"], hashes=["b" * 64])
    assert given["single_row_groups"] == 1 and "given" in given["single_row_note"]
    assert [g.get("given") for g in given["groups"]] == [None, True]
    with pytest.raises(ToolFailed, match="64 hex"):
        await call("cdexp_match_hashes", job_ids=["1-1"], hashes=["xyz"])


async def test_owner_names_the_file_a_byte_belongs_to(call, monkeypatch):
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    text = (await call("cdexp_read_file", disk="hidden", volume=label, path="/README.TXT", max_bytes=24,
                       encoding="latin-1"))["data"]
    hit = (await call("cdexp_search_bytes", disk="hidden", volume=label, pattern=text, encodings=["utf-8"],
                      case_sensitive=True, max_matches=1))["matches"][0]["offset"]
    out = await call("cdexp_owner", disk="hidden", volume=label, offsets=[hit, "0x0"], wait_seconds=60)
    by_offset = {}
    for row in out["rows"]:
        by_offset.setdefault(int(row["offset"]), []).append(row)
    assert by_offset[hit][0]["path"] == "/README.TXT" and int(by_offset[hit][0]["offset_in_file"]) == 0
    assert by_offset[0][0].get("note") and not by_offset[0][0].get("path")  # the boot sector: no file's data
    on_disk = await call("cdexp_owner", disk="hidden", volume=label, offsets=[hit + (1 << 20)], disk_offset=True)
    assert on_disk["rows"][0]["path"] == "/README.TXT"
    with pytest.raises(ToolFailed, match="owner needs offsets"):
        await call("cdexp_run_analysis", disk="hidden", volume=label, kind="owner", options={"offsets": ["x"]})

    async def old():
        return ["raw-read"]

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no owner support.*7c35fa8"):
        await call("cdexp_owner", disk="hidden", volume=label, offsets=[0])


async def test_owner_by_cluster_number_only_where_cdexp_declares_it(call, monkeypatch):
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    text = (await call("cdexp_read_file", disk="hidden", volume=label, path="/README.TXT", max_bytes=24,
                       encoding="latin-1"))["data"]
    hit = (await call("cdexp_search_bytes", disk="hidden", volume=label, pattern=text, encodings=["utf-8"],
                      case_sensitive=True, max_matches=1))["matches"][0]["offset"]
    fields = (await call("cdexp_volume_info", disk="hidden", volume=label))["fields"]
    number = (hit - fields["data_area_offset"]) // fields["bytes_per_cluster"] + 2
    out = await call("cdexp_owner", disk="hidden", volume=label, offsets=[number], cluster=True, wait_seconds=60)
    row, = out["rows"]
    assert row["path"] == "/README.TXT" and int(row["cluster"]) == number
    with pytest.raises(ToolFailed, match="leave disk_offset out"):
        await call("cdexp_owner", disk="hidden", volume=label, offsets=[number], cluster=True, disk_offset=True)
    # An older cdexp (1ffcf63 before cda2cb9 declared it) would read the cluster number as a byte offset: refused.
    older = [f for f in await srv._features() or [] if f != srv.OWNER_CLUSTER_FEATURE]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no owner-cluster support.*1ffcf63"):
        await call("cdexp_owner", disk="hidden", volume=label, offsets=[number], cluster=True)


async def test_search_bytes_names_the_file_each_hit_falls_in(call):
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    text = (await call("cdexp_read_file", disk="hidden", volume=label, path="/README.TXT", max_bytes=24,
                       encoding="latin-1"))["data"]
    on_volume = await call("cdexp_search_bytes", disk="hidden", volume=label, pattern=text, encodings=["utf-8"],
                           case_sensitive=True, owners=label)
    assert on_volume["matches"][0]["owner"][0]["path"] == "/README.TXT" and on_volume["owners"]["job"]
    on_disk = await call("cdexp_search_bytes", disk="hidden", pattern=text, encodings=["utf-8"],
                         case_sensitive=True, owners=label)  # disk offsets, placed in the volume
    assert on_disk["matches"][0]["owner"][0]["path"] == "/README.TXT"
    with pytest.raises(ToolFailed, match="owners must be the volume searched"):
        await call("cdexp_search_bytes", disk="hidden", volume=label, pattern=text, owners="0")
    # Round r1226, item 6: a count places its first matches (tests/test_1226_round.py).
    counted = await call("cdexp_search_bytes", disk="hidden", volume=label, pattern=text, owners=label,
                         count_only=True)
    assert counted["count"] >= 1 and counted["owners"]["job"] and "ignored" not in counted
    assert [m["offset"] for m in counted["first_matches"]] == counted["first_offsets"]
    assert counted["first_matches"][0]["owner"][0]["path"] == "/README.TXT"


RECOVERED_ROWS = [
    {"directory": "orphan@5", "name": "", "kind": "directory", "contents": "directory"},  # no data to place
    {"path": "/lost/A.TXT", "kind": "file", "size": 100, "data_offset": 43000, "contents": "contiguous and free"},
    {"path": "/lost/B.DOC", "kind": "file", "size": 4608, "data_runs": "1000+512;42496+4096", "contents": "recorded"},
    {"path": "/lost/after", "kind": "file", "size": 10, "data_offset": 43009},
    {"path": "/lost/before", "kind": "file", "size": 3008, "data_offset": 40000},  # ends just before the match
    {"path": "/lost/short", "kind": "file", "size": 4, "data_runs": "43000+4096"},
    {"path": "/lost/late", "kind": "file", "size": 50, "data_offset": 43000},
]


async def _recovered_job(call, monkeypatch, rows):
    """A real fat-orphans job on the hidden FAT volume, its rows replaced by `rows`."""
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    job = (await call("cdexp_run_analysis", disk="hidden", volume=label, kind="fat-orphans", wait_seconds=30))["job"]
    number = job["id"].split("-")[1]
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments[:3] == ("jobs", number, "result"):
            at, limit = params["offset"], params["limit"]
            return {"analysis": "fat-orphans", "total": len(rows), "offset": at, "rows": rows[at:at + limit]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    return label, job


async def test_search_bytes_places_matches_in_recovered_files(call, monkeypatch):
    label, job = await _recovered_job(call, monkeypatch, RECOVERED_ROWS)
    args = {"pattern": "hello from a floppy", "encodings": ["utf-8"], "case_sensitive": True, "recovered": job["id"]}
    on_volume = await call("cdexp_search_bytes", disk="hidden", volume=label, **args)
    match = next(m for m in on_volume["matches"] if m["offset"] == HELLO - FAT)
    placed = {r["path"]: r for r in match["recovered"]}
    assert set(placed) == {"/lost/A.TXT", "/lost/B.DOC", "/lost/short"} and match["recovered_more"] == 1
    assert placed["/lost/A.TXT"]["offset_in_file"] == 8 and placed["/lost/A.TXT"]["contents"] == "contiguous and free"
    assert placed["/lost/B.DOC"]["offset_in_file"] == 512 + (HELLO - FAT - 42496) and placed["/lost/B.DOC"]["row"] == 2
    assert placed["/lost/short"]["past_size"] and "past_size" not in placed["/lost/A.TXT"]
    summary = on_volume["recovered"]
    assert summary["rows_read"] == len(RECOVERED_ROWS) and summary["rows_without_data"] == 1
    assert summary["assumption"] == srv.RECOVERED_ASSUMPTIONS["fat-orphans"] and "contiguous" in summary["assumption"]
    # A disk-wide search: the disk offsets are placed in the job's volume, by where it starts.
    on_disk = await call("cdexp_search_bytes", disk="hidden", **args)
    match = next(m for m in on_disk["matches"] if m["offset"] == HELLO)
    assert [r["path"] for r in match["recovered"]] == ["/lost/A.TXT", "/lost/B.DOC", "/lost/short"]
    assert on_disk["recovered"]["volume_disk_offset"] == FAT
    # Round r1224, item 9: the two offset frames said, and the match's offset in the job's volume given.
    assert on_disk["recovered"]["volume_disk_offset_note"] == srv.RECOVERED_FRAME_NOTE
    assert match["recovered_volume_offset"] == HELLO - FAT
    assert not any("recovered_volume_offset" in m for m in on_disk["matches"] if not m.get("recovered"))
    assert "volume_disk_offset_note" not in summary
    assert not any("recovered_volume_offset" in m for m in on_volume["matches"])
    # Only so many rows are read.
    monkeypatch.setattr(srv, "RECOVERED_ROWS_MAX", 2)
    capped = await call("cdexp_search_bytes", disk="hidden", volume=label, **args)
    match = next(m for m in capped["matches"] if m["offset"] == HELLO - FAT)
    assert [r["path"] for r in match["recovered"]] == ["/lost/A.TXT"] and "rows_capped" in capped["recovered"]


async def test_search_bytes_recovered_rows_stay_within_the_page(call, monkeypatch):
    whole = {"path": "/lost/" + "x" * 3000, "kind": "file", "size": 1474560, "data_offset": 0}
    label, job = await _recovered_job(call, monkeypatch, [whole])
    out = await call("cdexp_search_bytes", disk="hidden", volume=label, pattern="e", encodings=["utf-8"],
                     max_matches=20, context=0, recovered=job["id"])
    assert out["recovered"]["placements_not_shown"] > 0 and any("recovered" in m for m in out["matches"])
    # round r1223, item 4: the count says what it is, and that every match is listed
    assert out["recovered"]["placements_not_shown_note"] == srv.PLACEMENTS_NOT_SHOWN_NOTE
    assert "not_shown" not in out["recovered"]
    assert srv._size(out) <= srv.PAGE_BUDGET


async def test_search_bytes_recovered_refuses_another_disk_volume_or_an_unfinished_job(call, monkeypatch):
    label, job = await _recovered_job(call, monkeypatch, RECOVERED_ROWS)
    args = {"pattern": "hello", "encodings": ["utf-8"], "recovered": job["id"]}
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)
    other = (await call("cdexp_run_analysis", disk="fat", volume="0", kind="fat-orphans", wait_seconds=30))["job"]
    with pytest.raises(ToolFailed, match="another disk"):
        await call("cdexp_search_bytes", disk="hidden", **{**args, "recovered": other["id"]})
    # A job of its own: an index another test built before cdexp restarted is kept, with no job in the list.
    index = (await call("cdexp_index_volume", disk="hidden", volume=label, rebuild=True, wait_seconds=30))["job"]
    with pytest.raises(ToolFailed, match="not another kind"):
        await call("cdexp_search_bytes", disk="hidden", **{**args, "recovered": index["id"]})
    real_job = srv._job

    async def job_as(**changes):
        async def fake(job_id):
            return {**await real_job(job_id), **changes}
        monkeypatch.setattr(srv, "_job", fake)

    await job_as(status="running")
    with pytest.raises(ToolFailed, match="has not finished"):
        await call("cdexp_search_bytes", disk="hidden", volume=label, **args)
    await job_as(volume="at:2097152")
    with pytest.raises(ToolFailed, match="another volume"):
        await call("cdexp_search_bytes", disk="hidden", volume=label, **args)
    await job_as(volume="no such volume")
    with pytest.raises(ToolFailed, match="starts on the disk is not known"):
        await call("cdexp_search_bytes", disk="hidden", **args)
    with pytest.raises(ToolFailed, match="starts on the disk is not known"):  # a count's is refused before the search too
        await call("cdexp_search_bytes", disk="hidden", count_only=True, **args)


async def test_search_bytes_recovered_gives_no_offset_in_a_udf_file_not_recorded(call, monkeypatch):
    rows = [{"path": "/old/A.DOC", "kind": "file", "size": 9000, "data_runs": "42496+4096", "contents": "not recorded"},
            {"path": "/old/B.DOC", "kind": "file", "size": 4096, "data_runs": "42496+4096",
             "contents": "recorded; a live file's data is in the same place: it may have been overwritten"}]
    label, job = await _recovered_job(call, monkeypatch, rows)
    real_job = srv._job

    async def udf(job_id):
        return {**await real_job(job_id), "analysis": "udf-history"}

    monkeypatch.setattr(srv, "_job", udf)
    out = await call("cdexp_search_bytes", disk="hidden", volume=label, pattern="hello from a floppy",
                     encodings=["utf-8"], case_sensitive=True, recovered=job["id"])
    match = next(m for m in out["matches"] if m["offset"] == HELLO - FAT)
    lost, kept = match["recovered"]
    assert lost["path"] == "/old/A.DOC" and lost["offset_in_file"] is None and "past_size" not in lost
    assert kept["offset_in_file"] == HELLO - FAT - 42496
    assert out["recovered"]["offset_in_file_note"] == srv.RECOVERED_OFFSET_NOTE


async def test_search_bytes_recovered_counts_folders_and_rows_of_too_many_runs_apart(call, monkeypatch):
    # cdexp's fat-orphans row for an orphaned folder: its first cluster as data_offset, no size, no data_runs.
    folder = {"directory": "orphan@5", "name": "", "path": "/orphan@5", "kind": "dir", "size": None,
              "data_offset": 43000, "data_runs": None, "contents": "directory"}
    many = {"path": "/lost/many", "kind": "file", "size": 4097, "contents": "recorded",
            "data_runs": ";".join(f"{43000 - 2 * srv.RECOVERED_RUNS_MAX + 2 * i}+1"  # apart: round 26 joins touching
                                  for i in range(srv.RECOVERED_RUNS_MAX + 1))}
    empty = {"path": "/lost/empty", "kind": "file", "size": 0, "contents": "readable"}
    label, job = await _recovered_job(call, monkeypatch, [folder, many, empty, RECOVERED_ROWS[1]])
    out = await call("cdexp_search_bytes", disk="hidden", volume=label, pattern="hello from a floppy",
                     encodings=["utf-8"], case_sensitive=True, recovered=job["id"])
    match = next(m for m in out["matches"] if m["offset"] == HELLO - FAT)
    assert [r["path"] for r in match["recovered"]] == ["/lost/A.TXT"]
    summary = out["recovered"]
    assert summary["directories_not_placed"] == 1 and summary["directories_note"] == srv.RECOVERED_DIRS_NOTE
    assert summary["rows_with_too_many_runs"] == 1 and summary["too_many_runs_note"] == srv.RECOVERED_RUNS_NOTE
    assert summary["rows_without_data"] == 1


async def test_recovered_placement_runs_in_a_thread_and_stops_once_nothing_fits(call, monkeypatch):
    rows = [{"path": f"/lost/{i:05}", "kind": "file", "size": 10 ** 6, "data_offset": 0} for i in range(50_000)]
    matches = [{"offset": 1000 + i} for i in range(1000)]
    place = {"id": "1-1", "analysis": "fat-orphans", "volume": "0", "base": None}
    started = time.monotonic()
    counts = srv._place_recovered(place, rows, matches, PAGE_BUDGET // 2)
    assert time.monotonic() - started < 2  # sorting every hit of every match took 3.65 s
    shown = [m for m in matches if "recovered" in m]
    assert 0 < len(shown) < 1000 and counts["left"] == 1000 - len(shown) and "recovered" not in matches[len(shown)]
    assert [r["path"] for r in shown[0]["recovered"]] == ["/lost/00000", "/lost/00001", "/lost/00002"]
    assert shown[0]["recovered_more"] == 50_000 - 3
    threaded: list[str] = []
    real_to_thread = srv.asyncio.to_thread

    async def to_thread(func, *args, **kwargs):
        threaded.append(getattr(func, "__name__", ""))
        return await real_to_thread(func, *args, **kwargs)

    label, job = await _recovered_job(call, monkeypatch, RECOVERED_ROWS)
    monkeypatch.setattr(srv.asyncio, "to_thread", to_thread)
    await call("cdexp_search_bytes", disk="hidden", volume=label, pattern="hello from a floppy", encodings=["utf-8"],
               recovered=job["id"])
    assert "_place_recovered" in threaded


async def test_find_notes_noise_and_an_existing_empty_folder(call, monkeypatch, indexed_ntfs):
    import httpx
    empty = await call("cdexp_find", disk="ntfs", volume="0", pattern="*.nothing", under="/big")
    assert empty["under_note"] == "the folder exists; nothing in it matches"
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "find":
            rows = [{"path": f"/.Spotlight-V100/Store-V2/f{i}", "kind": "file"} for i in range(9)]
            rows += [{"path": "/design", "kind": "dir", "deleted": True, "mtime": None}]
            return rows, httpx.Headers()
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*")
    assert "9 of 10" in out["noise_note"] and "udf-history" in out["deleted_dirs_note"]
    quiet = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", exclude="/.Spotlight-V100*")
    assert "noise_note" not in quiet


async def test_recycle_bin_is_an_analysis(call, indexed_ntfs, monkeypatch):
    out = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="recycle-bin", wait_seconds=30)
    assert out["job"]["status"] == "done" and out["formats"] == ["csv", "json"]
    assert "original_path" in (await call("cdexp_analysis_help", kind="recycle-bin"))["help"]

    async def old():
        return ["raw-read"]

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no recycle-bin support.*6eef35f"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="recycle-bin")


async def test_network_says_where_else_an_address_is_kept(call, monkeypatch):
    real_get = srv.client.get
    found = [{"location": "system", "adapters": [{"name": "Wireless", "addresses": []}], "profiles": []}]

    async def get(*segments, params=None):
        if segments[-1] == "network":
            return {"volume": "0", "found": [dict(f) for f in found]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_network", disk="ntfs", volume="0")
    assert "WZCSVC" in out["where_else"] and "chat or FTP clients" in out["where_else"]
    found[0]["adapters"][0]["addresses"] = ["192.168.1.111"]
    assert "where_else" not in await call("cdexp_network", disk="ntfs", volume="0")


async def test_check_disk_names_an_earlier_file_system_and_its_label_opens_it(call):
    # cdexp 438705b: a boot sector outside the partitions is named with the at:OFFSET:SIZE label that opens it.
    started = await call("cdexp_run_analysis", disk="repart", kind="check-disk", wait_seconds=60)
    assert "at:OFFSET:SIZE" in started["next"] and "cdexp_volume_info" in started["next"]
    rows = await call("cdexp_job_results", job_id=started["job"]["id"], offset=0, limit=50)
    [earlier] = rows["summary"]["file systems not listed"]
    # cdexp's notes name its CLI's options; each one gets this server's tool, in fixed text.
    assert rows["notes_here"] == [srv.CLI_WORDS["--extract"], srv.CLI_WORDS["-v at:"]]
    assert "notes_here" not in await call("cdexp_job_results", job_id=(await call(
        "cdexp_run_analysis", disk="hidden", kind="check-disk", wait_seconds=60))["job"]["id"])
    assert earlier["offset"] == 32768 and earlier["fs"] == "FAT12" and earlier["volume"] == "at:32768:1474560"
    assert earlier["later"] == []  # cdexp fc6840f: it overlaps no partition, so none was written over it
    assert any(r["offset"] == 32768 and earlier["volume"] in r["what"] for r in rows["rows"])
    info = await call("cdexp_volume_info", disk="repart", volume=earlier["volume"])
    assert info["fields"]["subtype"] == "FAT12"
    await call("cdexp_index_volume", disk="repart", volume=earlier["volume"], wait_seconds=30)
    names = {e["name"] for e in (await call("cdexp_ls", disk="repart", volume=earlier["volume"]))["entries"]}
    assert "README.TXT" in names


def test_cli_words_name_this_servers_tools_for_cdexps_read_pointers():
    # fat-orphans and udf-history point at the GUI API's bytes route and `cdexp read` (cdexp/rawread.py how_to_read).
    summary = {"notes": ["its data_runs are volume byte OFFSET+LENGTH ranges, read with the GUI API's GET "
                         "/api/disks/DISK/bytes?volume=LABEL&offset=OFFSET&length=LENGTH (64 KiB at a time), or "
                         "`cdexp read -v LABEL OFFSET LENGTH`"]}
    assert srv._cli_words(summary) == [srv.CLI_WORDS["/api/disks/"]]
    assert srv._cli_words({"notes": ["nothing to point at"]}) == [] and srv._cli_words(None) == []


def test_cli_words_cover_diffs_inner_image_hint_in_rows():
    # cdexp 1c76709: a modified disk image's diff detail names inner:DISK_A#PATH, in the row, not the summary.
    page = {"summary": {"notes": []}, "rows": [{"change": "M", "path": "/VM.vmdk", "detail": (
        "size 1 -> 2; a disk image: diff what is inside it with inner:DISK_A#/VM.vmdk inner:DISK_B#/VM.vmdk")}]}
    assert srv._cli_words(page) == [srv.CLI_WORDS["inner:DISK_A#"]]
    assert "cdexp_open_inner" in srv.CLI_WORDS["inner:DISK_A#"]


async def test_job_results_translate_cli_words_found_in_rows(call, monkeypatch):
    row = {"change": "M", "path": "/VM.vmdk", "detail": "a disk image: diff what is inside it with "
                                                         "inner:DISK_A#/VM.vmdk inner:DISK_B#/VM.vmdk"}

    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        return {"rows": [row], "total": 1, "summary": {"notes": []}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["notes_here"] == [srv.CLI_WORDS["inner:DISK_A#"]]


# -- real-world round 11 friction ------------------------------------------------------------------

async def test_exclude_by_name_at_any_depth_is_star_slash_name(call):
    # The descriptions' advice: exclude matches the whole path, and */NAME leaves a name out at any depth.
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)
    every = {e["path"] for e in (await call("cdexp_find", disk="fat", volume="0", pattern="*", limit=500))["entries"]}
    assert "/README.TXT" in every
    left = {e["path"] for e in (await call("cdexp_find", disk="fat", volume="0", pattern="*", limit=500,
                                           exclude="*/readme.txt"))["entries"]}
    assert left == every - {"/README.TXT"}
    searched = await call("cdexp_search_files", disk="fat", volume="0", pattern="hello", exclude="*/README.TXT")
    assert not any(f["path"] == "/README.TXT" for f in searched["files"])
    tools = {t.name: t for t in await srv.mcp.list_tools()}
    for name in ("cdexp_find", "cdexp_search_files"):
        assert "*/NAME" in tools[name].input_schema["properties"]["exclude"]["description"]


async def test_crlf_hint_in_the_multiline_descriptions_holds(call):
    # README.TXT is "hello from a floppy\r\n": .*$ keeps the \r, [^\r\n]* and (?=\r?$) leave it out.
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)

    async def lengths(pattern: str) -> list[int]:
        out = await call("cdexp_search_file", disk="fat", volume="0", path="/README.TXT", pattern=pattern,
                         regex=True, context=0)
        return [m["length"] for m in out["matches"]]

    assert await lengths("floppy$") == [] and await lengths("floppy.*$") == [len("floppy\r")]
    assert await lengths(r"floppy[^\r\n]*") == await lengths(r"floppy(?=\r?$)") == [len("floppy")]
    tools = {t.name: t for t in await srv.mcp.list_tools()}
    for name in ("cdexp_search_file", "cdexp_search_files", "cdexp_search_bytes"):
        described = tools[name].input_schema["properties"]["multiline"]["description"]
        assert r"[^\r\n]*" in described and r"(?=\r?$)" in described


async def test_read_file_with_an_offset_says_it_was_read_through(call, indexed_ntfs, monkeypatch):
    older = [f for f in await srv._features() or [] if f != srv.DOWNLOAD_RANGE_FEATURE]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)  # a cdexp before 1f42e31: no ranged download
    at = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=4096, max_bytes=16)
    assert at["offset_note"] == srv.OFFSET_NOTE and at["bytes"] == 16
    assert "offset_note" not in await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", max_bytes=16)


async def test_index_volume_says_when_it_kept_an_existing_index(call, indexed_ntfs):
    kept = await call("cdexp_index_volume", disk="ntfs", volume="0")
    assert kept["job"] is None and kept["indexed"] is True
    assert kept["reused"] is True and kept["reused_note"] == srv.INDEX_REUSED_NOTE
    built = await call("cdexp_index_volume", disk="ntfs", volume="0", rebuild=True, wait_seconds=60)
    assert built["job"]["status"] == "done" and "reused" not in built


async def test_triage_on_a_fat_index_with_few_names_points_to_fat_orphans_first(call, indexed_ntfs, monkeypatch):
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)
    assert "hint" not in await call("cdexp_triage", disk="fat", volume="0")  # the floppy has enough names
    monkeypatch.setattr(srv, "TRIAGE_FEW_NAMES", 10 ** 6)
    out = await call("cdexp_triage", disk="fat", volume="0")
    assert out["hint"] == srv.TRIAGE_FAT_HINT + srv.FAT_LOST_SENTENCE and "fat-orphans" in out["hint"]
    keys = [k for k in out if k != "_untrusted"]
    assert keys.index("hint") == keys.index("fs_type") + 1  # seen before the counts and the suggestions
    assert "hint" not in await call("cdexp_triage", disk="ntfs", volume="0")


async def test_system_gives_the_windows_installation_and_its_programs(call, monkeypatch):
    assert (await call("cdexp_system", disk=await _winsys(call), volume="0"))["found"][0]["control_set"] == 1
    # gui-api.md's own example (the Hacking Case): ns times get *_utc, at any depth.
    finding = {"location": "system", "product_name": "Microsoft Windows XP", "install_date": 1092955707000000000,
               "install_time": None, "shutdown_time": 1093621593109216400,
               "programs": [{"name": "WinPcap 3.01 alpha", "install_date": "08/27/2004",
                             "written": 1093619719121321000}]}

    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "system":
            return await real(*segments, params=params)
        return {"volume": "0", "found": [dict(finding, programs=[dict(finding["programs"][0])])]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = (await call("cdexp_system", disk="winsys", volume="0"))["found"][0]
    assert out["install_date_utc"] == "2004-08-19T22:48:27Z" and out["shutdown_time_utc"].startswith("2004-08-27T15:46:33")
    program, = out["programs"]
    assert program["written_utc"].startswith("2004-08-27T15:15:19") and program["install_date"] == "08/27/2004"
    assert "install_date_utc" not in program  # the installer's own string, not a time this server converts


async def test_system_program_install_date_of_digits_is_not_an_ns_time(call, monkeypatch):
    # The usual Uninstall InstallDate is a REG_SZ "YYYYMMDD", which cdexp passes as written: never 1970 plus 20 ms.
    finding = {"location": "system", "install_date": 1092955707000000000,
               "programs": [{"name": "WinPcap", "install_date": "20040819", "written": "1093619719121321000"},
                            {"name": "Tool", "install_date": 20040819}]}  # an installer that wrote a REG_DWORD
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "system":
            return await real(*segments, params=params)
        return {"volume": "0", "found": [dict(finding, programs=[dict(p) for p in finding["programs"]])]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = (await call("cdexp_system", disk="ntfs", volume="0"))["found"][0]
    program, dword = out["programs"]
    assert "install_date_utc" not in program and program["install_date"] == "20040819"
    assert "install_date_utc" not in dword and dword["install_date"] == 20040819
    assert program["written_utc"].startswith("2004-08-27T15:15:19")  # an ns time sent as a string still is one
    assert out["install_date_utc"] == "2004-08-19T22:48:27Z"


async def test_usb_dates_only_its_ns_times(call, monkeypatch):
    # gui-api.md's shape: ns times in devices, volume_names and mount_points get *_utc; setupapi's local text and
    # mounted's numbers (a disk signature, a partition offset) do not.
    ns = 1427190000000000000
    # "written" at the finding's own level is not cdexp's: it shows only the lists' own keys are dated.
    finding = {"location": "system", "artifact": "/Windows/System32/config/SYSTEM", "control_set": 1, "notes": [],
               "written": ns,
               "devices": [{"serial": "AA", "key_written": ns, "installed": ns, "first_installed": str(ns),
                            "last_arrival": None, "last_removal": ns, "setupapi_first_install_local":
                            "2015-03-24 09:58:32.859", "pid": "5567"}],
               "mounted": [{"name": "\\DosDevices\\E:", "kind": "mbr", "disk_signature": "1a2b3c4d",
                            "partition_offset": ns, "written": ns}],
               "volume_names": [{"label": "STICK", "volume_serial": "1234-ABCD", "written": ns}],
               "mount_points": [{"user": "x", "volume_guid": "{g}", "written": ns}]}
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "usb":
            return await real(*segments, params=params)
        return {"volume": "0", "fs_type": "ntfs", "found": [{k: [dict(i) for i in v] if isinstance(v, list) else v
                                                              for k, v in finding.items()}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = (await call("cdexp_usb", disk="ntfs", volume="0"))["found"][0]
    device, = out["devices"]
    assert {k for k in device if k.endswith("_utc")} == {"key_written_utc", "installed_utc", "first_installed_utc",
                                                         "last_arrival_utc", "last_removal_utc"}
    assert device["installed_utc"] == "2015-03-24T09:40:00Z" and device["last_arrival_utc"] is None
    assert not any(k.endswith("_utc") for k in out["mounted"][0])
    assert out["volume_names"][0]["written_utc"] == out["mount_points"][0]["written_utc"] == "2015-03-24T09:40:00Z"
    assert not any(k.endswith("_utc") for k in out)
    tools = {t.name: t.description for t in await srv.mcp.list_tools()}
    assert "Windows 7 records no last arrival or removal" in " ".join(tools["cdexp_usb"].split())


async def test_usb_is_refused_where_cdexp_does_not_declare_it(call, monkeypatch):
    older = [f for f in await srv._features() or [] if f != "usb"]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no usb support.*40edaca"):
        await call("cdexp_usb", disk="ntfs", volume="0")


async def test_usb_lists_are_trimmed_to_a_page(call, monkeypatch):
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "usb":
            return await real(*segments, params=params)
        return {"volume": "0", "found": [{"location": "system", **{key: [{"key": "K" * 2000}] * 40
                                                                   for key in srv.USB_TIMES}}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_usb", disk="ntfs", volume="0")
    assert srv._size(out) <= PAGE_BUDGET and out["trimmed"] == srv.TRIM_NOTES["lists"]
    assert {f"{key}_total" for key in srv.USB_TIMES} <= set(out["found"][0])


def test_ns_times_sent_as_strings_are_converted_and_text_is_not():
    data = [{"written": "-1000000000000000000", "last_logon": "1093619719121321000", "lease_obtained": 1673023106000000000,
             "account_expires": None, "password_last_set": "20040819", "last_failed_logon": "１" * 19,
             "names_key_written": True}]
    srv._utc_times(data, srv.ACCOUNT_TIMES | srv.NETWORK_TIMES)
    item, = data
    assert item["written_utc"].startswith("1938-04-24T22:13:20") and item["last_logon_utc"].startswith("2004-08-27")
    assert item["lease_obtained_utc"] == "2023-01-06T16:38:26Z" and item["account_expires_utc"] is None
    # Text as written, full-width digits (which int() would take) and a boolean are not ns times.
    assert not {"password_last_set_utc", "last_failed_logon_utc", "names_key_written_utc"} & set(item)


async def test_system_page_stays_within_budget_with_one_huge_program_name(call, monkeypatch):
    finding = {"location": "system", "product_name": "B" * 50_000, "programs": [{"name": "A" * 100_000,
                                                                                "install_date": None}]}
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] not in ("system", "accounts", "network"):
            return await real(*segments, params=params)
        return {"volume": "0", "found": [dict(finding, programs=[dict(finding["programs"][0])],
                                              users=[{"name": "C" * 100_000}], adapters=[{"name": "D" * 100_000}])]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    for tool in ("cdexp_system", "cdexp_accounts", "cdexp_network"):
        out = await call(tool, disk="ntfs", volume="0")
        assert srv._size(out) <= PAGE_BUDGET, (tool, srv._size(out))
        found, = out["found"]
        assert found["product_name"].startswith("B" * 64) and found["product_name"].endswith(srv.TRIM_CUT)
        assert out["text_cut"] == srv.TRIM_NOTES["text"]
    assert "where_else" in out  # added after the trim, still within the page


async def test_network_trimmed_to_leave_room_for_what_is_added_after(call, monkeypatch):
    # 40 adapters fill a page all but a few hundred bytes, so where_else and _untrusted would push it over.
    length = 900
    while srv._size({"found": [{"adapters": [{"name": "D" * (length + 1)}] * 40}]}) <= PAGE_BUDGET - 300:
        length += 1
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "network":
            return await real(*segments, params=params)
        return {"volume": "0", "found": [{"location": "system", "adapters": [{"name": "D" * length}] * 80}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_network", disk="ntfs", volume="0")
    assert "where_else" in out and out["found"][0]["adapters_total"] == 80
    assert srv._size(out) <= PAGE_BUDGET, srv._size(out)


def test_trim_lists_puts_a_note_in_place_of_a_finding_still_too_large():
    data = {"found": [{"location": "system", **{f"k{n}": "y" * 60 for n in range(1_000)}}, {"location": "elsewhere"}]}
    srv._trim_lists(data, ("users",))
    assert srv._size(data) <= PAGE_BUDGET
    assert data["found"] == [{"oversized": srv.TRIM_NOTES["oversized"]}, {"location": "elsewhere"}]


async def test_evtx_reads_event_logs_and_checks_its_options(call):
    disk = await _winsys(call)
    started = await call("cdexp_run_analysis", disk=disk, volume="0", kind="evtx", wait_seconds=60)
    assert started["job"]["status"] == "done" and started["formats"] == ["csv", "json"]
    rows = await call("cdexp_job_results", job_id=started["job"]["id"], limit=5)
    assert rows["total"] > 0 and {"event_id", "provider", "time_created"} <= set(rows["rows"][0])
    for bad, why in (({"ids": [70000]}, "0 to 65535"), ({"ids": "46x24"}, "0 to 65535"),
                     ({"providers": "x"}, "provider names"), ({"path": 3}, "a path"), ({"after": 1}, "ISO 8601")):
        with pytest.raises(ToolFailed, match=why):
            await call("cdexp_run_analysis", disk=disk, volume="0", kind="evtx", options=bad)


async def test_journal_under_only_where_cdexp_declares_it(call, monkeypatch):
    # An older cdexp ignores under and returns the whole journal, which would read as the folder's records.
    older = [f for f in await srv._features() or [] if f != srv.JOURNAL_UNDER_FEATURE]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no journal-under support.*48c5a0d"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="journal", options={"under": "/Users"})
# -- real-world round 12 friction ------------------------------------------------------------------

async def test_noise_exclude_leaves_the_os_bookkeeping_trees_out(call, indexed_ntfs):
    async def paths(**options) -> tuple[set[str], dict]:
        out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", limit=5000, streams=False,
                         fields=["kind"], **options)
        assert out["next_offset"] is None  # every entry on one page
        return {e["path"] for e in out["entries"]}, out

    every, out = await paths()
    assert "noise_excluded" not in out
    noise = {p for p in every if p == "/$Extend" or p.startswith("/$Extend/")}
    assert "/$Extend/$ObjId" in noise and len(noise) > 1
    quiet, out = await paths(noise="exclude")
    assert quiet == every - noise and out["noise_excluded"] == len(noise) and out["matched"] == len(quiet)
    # Together with the caller's exclude (cdexp's, before its limit): both apply.
    both, _ = await paths(noise="exclude", exclude="/big*")
    assert both == every - noise - {p for p in every if p.startswith("/big")} and both
    # cdexp_search_files selects the same way.
    kept = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="zzz-not-there", max_files=1)
    left = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="zzz-not-there", max_files=1,
                      noise="exclude")
    assert left["noise_excluded"] > 0 and left["selected"] == kept["selected"] - left["noise_excluded"]
    assert "noise_excluded" not in kept


async def test_noise_exclude_under_a_noise_tree_says_its_matches_were_left_out(call, indexed_ntfs):
    plain = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", under="/$Extend")
    assert plain["matched"] > 0 and "under_note" not in plain
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", under="/$Extend", noise="exclude")
    assert out["matched"] == 0 and out["noise_excluded"] == plain["matched"]
    assert out["under_note"] == srv.NOISE_UNDER_NOTE


async def test_noise_exclude_says_when_the_limit_was_hit_before_it(call, monkeypatch, indexed_ntfs):
    import httpx
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "find":
            rows = [{"path": f"/.fseventsd/{i:04x}", "kind": "file"} for i in range(9)] + [{"path": "/a", "kind": "file"}]
            return rows, httpx.Headers({"X-Cdexp-Truncated": "1"})
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", noise="exclude")
    assert out["noise_limit_note"] == srv.NOISE_LIMIT_NOTE and [e["path"] for e in out["entries"]] == ["/a"]
    assert "noise_limit_note" not in await call("cdexp_find", disk="ntfs", volume="0", pattern="*")
    with pytest.raises(ToolFailed, match="5000-entry limit"):  # round 26: refused, not searched with the note
        await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", noise="exclude", max_files=1)
    # Included, the noise note names the option.
    assert 'noise="exclude"' in (await call("cdexp_find", disk="ntfs", volume="0", pattern="*"))["noise_note"]


async def test_brackets_in_a_name_pattern_are_said_to_be_literal(call, indexed_ntfs):
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="[$B]*")
    assert out["matched"] == 0 and "[ and ] are literal" in out["pattern_note"]
    both = await call("cdexp_find", disk="ntfs", volume="0", pattern="[$B]*", exclude="(x|y)")
    assert "[ and ] are literal" in both["pattern_note"] and "|, ( and )" in both["pattern_note"]
    searched = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", name="[ab]*.txt")
    assert searched["pattern_note"].startswith("name and exclude") and "[ and ] are literal" in searched["pattern_note"]
    assert "pattern_note" not in await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x",
                                            name="*.txt", max_files=1)


def _match_job_rows(groups: int) -> dict[str, list[dict]]:
    """fat-orphans and udf-history rows (as cdexp writes them) of `groups` documents found on both."""
    fat, udf = [], []
    for i in range(groups):
        digest, name = f"{i:064x}", f"Quarterly report draft {i:02d} (final, reviewed).docx"
        fat.append({"directory": f"orphan@{1200 + i}", "parent": "orphan@3", "name": name,
                    "path": f"orphan@3/orphan@{1200 + i}/{name}", "kind": "file", "size": 123456 + i,
                    "file_type": "docx", "type_mismatch": None, "sha256": digest, "first_cluster": 1200 + i,
                    "data_offset": 4_915_200 + 65536 * i, "data_runs": f"{4_915_200 + 65536 * i}+{123456 + i}",
                    "contents": "readable", "name_from": "its entry", "created": "2015-03-24 10:12:07.180",
                    "modified": "2015-03-24 10:13:44", "accessed": "2015-03-24", "entry_offset": 1_048_576 + 32 * i})
        udf.append({"path": f"/Secret Project Data/design/{name}", "kind": "file", "size": 123456 + i, "sha256": digest,
                    "data_runs": f"{2_000_000 + 4096 * i}+65536;{9_000_000 + 4096 * i}+{57920 + i}",
                    "modified": "2015-03-24T19:13:44.000000Z", "created": "2015-03-24T19:12:07.180000Z",
                    "changed": "2015-03-24T19:13:44.000000Z", "versions": 2, "unique_id": 40 + i})
    return {"1": fat, "2": udf}


async def test_match_hashes_rows_carry_what_reads_and_times_them(call, monkeypatch):
    rows = _match_job_rows(17)
    rows["2"][0]["data_runs"] = ";".join(f"{1_000_000 * k}+4096" for k in range(1, 400))  # very fragmented
    rows["2"][1]["ref"] = "4611686018427387905"  # a ref as cdexp gives one, a decimal string past 2^53

    async def job_in(job_id):
        return job_id.split("-")[1]

    async def get(*segments, params=None):
        page = rows[segments[1]][params["offset"]:]
        return {"rows": page, "total": len(rows[segments[1]])}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert out["groups_total"] == 17 and len(out["groups"]) == 17 and "note" not in out  # all fit one page
    assert srv._size(out) < srv.PAGE_BUDGET
    by_hash = {g["sha256"]: g["rows"] for g in out["groups"]}
    fat, udf = by_hash[f"{3:064x}"]
    assert fat == {"job": "1-1", "path": rows["1"][3]["path"], "size": 123459, "data_offset": 4_915_200 + 65536 * 3,
                   "data_runs": rows["1"][3]["data_runs"], "created": "2015-03-24 10:12:07.180",
                   "modified": "2015-03-24 10:13:44"}
    assert udf["data_runs"] == rows["2"][3]["data_runs"] and udf["modified"].endswith("Z") and "ref" not in udf
    assert by_hash[f"{1:064x}"][1]["ref"] == "4611686018427387905"
    long = by_hash[f"{0:064x}"][1]
    assert "data_runs" not in long and long["data_runs_left_out"].startswith("399 runs")


async def test_find_by_time_range_only_where_cdexp_declares_it(call, indexed_ntfs, monkeypatch):
    every = await call("cdexp_find", disk=indexed_ntfs, volume="0", full=True, limit=5000)
    times = sorted({e["mtime"] for e in every["entries"] if isinstance(e.get("mtime"), str)})
    middle = times[len(times) // 2]
    later = await call("cdexp_find", disk=indexed_ntfs, volume="0", modified_after=middle, full=True, limit=5000)
    assert 0 < len(later["entries"]) < len(every["entries"]) and all(e["mtime"] >= middle for e in later["entries"])
    # An older cdexp ignores the times and lists every entry, which would read as the range's.
    older = [f for f in await srv._features() or [] if f != "find-times"]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no find-times support.*aebe4e8"):
        await call("cdexp_find", disk=indexed_ntfs, volume="0", created_before="2020-01-01")


def test_subkey_name_twins_are_found_in_every_case_folding():
    # casefold alone misses what lower() (dissect.regf's lookup) or upper() (Windows') joins, and the reverse.
    def twins(a, b):
        folded = Counter(f for n in (a, b) for f in srv._name_folds(n))
        return any(folded[f] > 1 for f in srv._name_folds(a))

    assert twins("Run", "RUN") and twins("STRASSE", "straße") and twins("ﬁle", "FILE")  # casefold, upper
    assert twins("K", "K")  # KELVIN SIGN: lower() gives "k", which casefold also gives
    assert twins("İ", "i̇")  # lower() of DOTTED CAPITAL I is "i" plus a combining dot
    # Only upper() (Windows' own comparison) joins DOTLESS i with i: casefold and lower keep them apart.
    assert twins("Rin", "Rın") and "Rın".casefold() != "rin" and "Rın".lower() != "rin"
    assert not twins("Run", "RunOnce")
# -- round 13: counts, distinct texts, and why a regex finds nothing in UTF-16 ----------------------------

NOTES_TXT = b"plain notes, nothing hidden\n" * 30  # the disguised disk's /photos/notes.txt


async def test_search_file_count_only_and_distinct_are_finditers(call):
    await call("cdexp_index_volume", disk="disguised", volume="0", wait_seconds=30)
    args = {"disk": "disguised", "volume": "0", "path": "/photos/notes.txt", "pattern": r"\w+", "regex": True}
    counted = await call("cdexp_search_file", **args, count_only=True)
    words = [m.group() for m in re.finditer(rb"\w+", NOTES_TXT)]
    assert counted["count"] == counted["counts"]["utf-8"] == len(words) == 120 and "matches" not in counted
    assert counted["reached_end"] and "distinct" not in counted
    starts = [m.start() for m in re.finditer(rb"\w+", NOTES_TXT)]  # round r1224, item 7, for one file too
    assert counted["first_offsets"] == starts[:20] and counted["first_offsets_note"] == srv.FILE_OFFSETS_NOTE
    top = await call("cdexp_search_file", **args, distinct=True, max_matches=2)
    assert top["count"] == 120 and top["distinct_texts"] == 4 and top["other"] == 0
    assert [(d["match"], d["count"], d["first_offset"]) for d in top["distinct"]] == [("plain", 30, 0),
                                                                                  ("notes", 30, 6)]
    assert "first_offsets" not in top  # each distinct text has its own first_offset
    # Cut by scan_max_bytes: exactly the matches that start before counted_before, never one the cut could change.
    cut = await call("cdexp_search_file", **args, count_only=True, scan_max_bytes=100)
    assert cut["stopped"] == "scan_max_bytes" and "counted_before" in cut
    assert cut["count"] == sum(1 for m in re.finditer(rb"\w+", NOTES_TXT) if m.start() < cut["counted_before"])
    assert cut["count"] == 0 and "first_offsets" not in cut
    # Byte 100 falls inside the fourth "nothing" (at 97): the cut must neither count a part of it as a text of its
    # own, nor claim to have counted to the cut when it could not decide that match.
    split = await call("cdexp_search_file", **args, distinct=True, scan_max_bytes=100)
    assert {d["match"] for d in split["distinct"]} <= {"plain", "notes", "nothing", "hidden"}
    literal = await call("cdexp_search_file", **{**args, "regex": False, "pattern": "nothing"}, count_only=True,
                         scan_max_bytes=100)
    assert literal["count"] == sum(1 for m in re.finditer(rb"nothing", NOTES_TXT)
                                   if m.start() < literal["counted_before"])
    assert literal["count"] and literal["first_offsets"] == [
        m.start() for m in re.finditer(rb"nothing", NOTES_TXT) if m.start() < literal["counted_before"]]


async def test_search_file_distinct_counts_texts_past_its_key_limit_as_other(call, monkeypatch):
    monkeypatch.setattr(srv.textutil, "DISTINCT_KEYS", 2)
    await call("cdexp_index_volume", disk="disguised", volume="0", wait_seconds=30)
    top = await call("cdexp_search_file", disk="disguised", volume="0", path="/photos/notes.txt", pattern=r"\w+",
                     regex=True, distinct=True)
    assert top["distinct_texts"] == 2 and top["other"] == 60 and sum(d["count"] for d in top["distinct"]) == 60
    assert top["distinct_notes"] == [srv.DISTINCT_OTHER_NOTE]


async def test_search_file_groups_are_each_matchs_captures(call):
    await call("cdexp_index_volume", disk="disguised", volume="0", wait_seconds=30)
    args = {"disk": "disguised", "volume": "0", "path": "/photos/notes.txt", "pattern": r"(pl)(ai)(x)?n", "regex": True}
    found = await call("cdexp_search_file", **args, groups=True, max_matches=3)
    assert [m["groups"] for m in found["matches"]] == [["pl", "ai", None]] * 3
    assert "groups" not in (await call("cdexp_search_file", **args, max_matches=1))["matches"][0]
    with pytest.raises(ToolFailed, match="groups is for a regex"):
        await call("cdexp_search_file", **{**args, "regex": False}, groups=True)


def test_utf16_is_told_by_signature_or_zero_odd_bytes():
    assert srv._looks_utf16(b"regf" + bytes(4000)) and srv._looks_utf16(b"ElfFile\x00" + bytes(100))
    ese = bytes.fromhex("a1b2c3d4") + bytes.fromhex("efcdab89") + bytes(4088)  # an ESE header: checksum, signature
    assert srv._looks_utf16(ese) and not srv._looks_utf16(bytes.fromhex("efcdab89") + bytes(4092))
    assert "WebCacheV01.dat" in srv.REGEX_UTF16_NOTE
    assert srv._looks_utf16("Central Standard Time, Administrator".encode("utf-16-le") * 4)
    assert not srv._looks_utf16(b"Central Standard Time, Administrator" * 4)
    assert not srv._looks_utf16(bytes(4096))  # zero fill is not text
    assert not srv._looks_utf16("short".encode("utf-16-le"))


async def test_a_regex_that_finds_nothing_in_a_hive_says_why(call):
    disk = await _winreg(call)
    args = {"disk": disk, "volume": "0", "pattern": "Central Standard"}
    found = await call("cdexp_search_file", **args, path="/Windows/System32/config/SYSTEM", regex=True)
    assert not found["matches"] and found["utf16_note"] == srv.REGEX_UTF16_NOTE
    literal = await call("cdexp_search_file", **args, path="/Windows/System32/config/SYSTEM")
    assert literal["matches"] and "utf16_note" not in literal
    counted = await call("cdexp_search_file", **args, path="/Windows/System32/config/SYSTEM", regex=True,
                         count_only=True)
    assert counted["count"] == 0 and counted["utf16_note"] == srv.REGEX_UTF16_NOTE
    many = await call("cdexp_search_files", **args, regex=True, name="SYSTEM")
    assert many["matches"] == 0 and many["utf16_files_without_matches"] == 1
    assert srv.REGEX_UTF16_FILES_NOTE in many["notes"]
    plain = await call("cdexp_search_files", **args, name="SYSTEM")
    assert plain["matches"] and "utf16_files_without_matches" not in plain


async def test_journal_summary_says_where_its_totals_are(call, indexed_ntfs):
    help_ = srv.ANALYSIS_HELP["journal"]
    assert "any sequence" in help_ and "N-S" in help_ and "renamed_from" in help_
    assert "summary.text" in help_
    summary = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="journal",
                         options={"summary": True})
    assert summary["note"] == srv.JOURNAL_SUMMARY_NOTE and summary["formats"] == ["txt", "json"]
    records = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="journal")
    assert "note" not in records


@pytest.mark.parametrize("fs_type, noted", [("ext", True), ("apfs", True), ("ntfs", False), ("fat", False),
                                            ("udf", False)])
async def test_find_deleted_only_says_when_the_index_lists_no_deleted_entries(call, indexed_ntfs, monkeypatch,
                                                                              fs_type, noted):
    real = srv._fs_type
    assert await real(indexed_ntfs, "0") == "ntfs"

    async def fs(disk, volume):
        return fs_type

    monkeypatch.setattr(srv, "_fs_type", fs)
    none = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such-name*", deleted="only")
    expected = (srv.NO_DELETED_EXT_NOTE if fs_type == "ext" else srv.NO_DELETED_NOTE) if noted else None
    if fs_type == "ntfs":  # round 16: a deleted file's MFT record is often reused; the journal still names it
        expected = srv.NO_DELETED_NTFS_NOTE
        assert "journal" in expected and "index-slack" in expected
    assert none["matched"] == 0 and none.get("deleted_note") == expected  # ext's points to ext-deleted
    some = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="*", deleted="only")
    assert some["matched"] and "deleted_note" not in some
    live = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such-name*")
    assert "deleted_note" not in live


async def test_job_result_text_continues_from_next_offset_at_whole_lines(call, indexed_ntfs):
    done = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="index-slack", wait_seconds=30)
    whole = await call("cdexp_job_result_text", job_id=done["job"]["id"], format="csv", max_bytes=1 << 20)
    assert not whole["truncated"] and whole["next_offset"] is None and whole["data"].count("\n") > 5
    pieces, offset = [], 0
    while offset is not None:
        assert len(pieces) < len(whole["data"]) // 100  # each call moves on, so this ends
        part = await call("cdexp_job_result_text", job_id=done["job"]["id"], format="csv", max_bytes=600,
                          offset=offset)
        assert part["offset"] == offset and ("offset_note" in part) == (offset > 0)
        if part["truncated"]:
            assert part["data"].endswith("\n") and part["bytes"] <= 600
        pieces.append(part["data"])
        offset = part["next_offset"]
    assert "".join(pieces) == whole["data"] and len(pieces) > 2
    json_whole = await call("cdexp_job_result_text", job_id=done["job"]["id"], format="json", max_bytes=1 << 20)
    assert "\n" in json_whole["data"][:-1]
    cut = json_whole["data"].index("\n") + 5  # past a line's end, so a cut at whole lines would end before it
    raw = await call("cdexp_job_result_text", job_id=done["job"]["id"], format="json", max_bytes=cut)
    assert raw["bytes"] == cut and raw["next_offset"] == cut  # json is cut where max_bytes falls


@pytest.mark.parametrize("later, noted", [("running", True), ("cancelled", False)])
async def test_cancel_job_waits_and_says_when_the_job_still_runs(call, monkeypatch, later, noted):
    generation = await srv.client.generation()
    running = {"id": "77", "kind": "analysis", "status": "running", "cancellable": True}
    real_post = srv.client.post
    polled = []

    async def post(*segments, body=None):
        if segments[-1] == "cancel":
            return running
        return await real_post(*segments, body=body)

    async def job(job_id):
        polled.append(job_id)
        return {**running, "id": job_id, "status": later}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "CANCEL_WAIT", 0.2)
    out = await call("cdexp_cancel_job", job_id=f"{generation}-77")
    assert polled and out["status"] == later and out.get("note") == (srv.CANCEL_PENDING_NOTE if noted else None)


async def test_a_long_diff_points_to_under_and_exclude(call, indexed_ntfs, monkeypatch):
    options = {"other_disk": "ntfs", "other_volume": "0"}
    started = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="diff", options=options,
                         wait_seconds=30)
    assert started["job"]["status"] == "done" and "narrow_note" not in started
    short = await call("cdexp_job_results", job_id=started["job"]["id"])
    assert short["analysis"] == "diff" and "narrow_note" not in short
    real_get, real_wait = srv.client.get, srv._waited

    async def long(*segments, params=None):
        page, headers = await real_get(*segments, params=params)
        return ({**page, "total": srv.DIFF_NARROW_ROWS} if segments[-1] == "result" else page), headers

    async def long_wait(job, wait_seconds, ctx=None):
        job, waited = await real_wait(job, wait_seconds, ctx)
        return {**job, "result": {**job["result"], "rows": srv.DIFF_NARROW_ROWS}}, waited

    monkeypatch.setattr(srv.client, "get", long)
    monkeypatch.setattr(srv, "_waited", long_wait)
    many = await call("cdexp_job_results", job_id=started["job"]["id"])
    assert many["narrow_note"] == srv.DIFF_NARROW_NOTE and "under" in many["narrow_note"]
    again = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="diff", options=options,
                       wait_seconds=30)
    assert again["narrow_note"] == srv.DIFF_NARROW_NOTE
    other = await call("cdexp_job_results", job_id=(await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0",
                                                               kind="index-slack", wait_seconds=30))["job"]["id"])
    assert "narrow_note" not in other


async def test_accounts_without_a_sam_point_to_the_linux_files(call, monkeypatch):
    # A cdexp that reads Linux accounts itself found no /etc/passwd: reading it by hand is no advice then.
    out = await call("cdexp_accounts", disk=await _winreg(call), volume="0")
    assert out["found"] == [] and out["note"] == srv.NO_ACCOUNTS_NOTE
    assert "note" not in await call("cdexp_accounts", disk=await _winsys(call), volume="0")
    older = [f for f in await srv._features() or [] if f != srv.LINUX_ACCOUNTS_FEATURE]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    out = await call("cdexp_accounts", disk="winreg", volume="0")
    assert out["note"] == srv.NO_SAM_NOTE and "/etc/shadow-" in out["note"]


# -- cdexp df770cd's analyses: browser history, shortcuts, photos, execution, Linux ---------------------------

NEW_KINDS = ("browser-history", "lnk", "jumplists", "shellbags", "exif", "prefetch", "execution", "logins", "mail",
             "doc-meta")


async def _artifacts(call) -> str:
    disks = {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}
    if "artifacts" not in disks:
        pytest.skip("cdexp's tests (test_shortcuts.py, test_execution.py, ...) are not available")
    await call("cdexp_index_volume", disk="artifacts", volume="0", wait_seconds=30)
    return "artifacts"


async def _linux(call) -> str:
    disks = {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}
    if "linux" not in disks:
        pytest.skip("cdexp's tests/fixtures/linux-ext4.img.gz is not available")
    await call("cdexp_index_volume", disk="linux", volume="0", wait_seconds=30)
    return "linux"


@pytest.mark.parametrize("kind", NEW_KINDS)
async def test_new_kinds_are_refused_where_cdexp_does_not_declare_them(call, monkeypatch, kind):
    older = [f for f in await srv._features() or [] if f != kind]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match=f"no {kind} support.*{srv.NEWER_KINDS[kind]}"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind,
                   options={"path": "/DCIM"} if kind == "exif" else None)
    help_ = await call("cdexp_analysis_help", kind=kind)
    assert srv.NEWER_KINDS[kind] in help_["help"] and help_["formats"] == ["csv", "json"]


@pytest.mark.parametrize("kind, bad, why", [
    *[(kind, {"path": 3}, "a path or a list") for kind in NEW_KINDS if kind != "execution"],
    *[(kind, {"path": ["/x", 3]}, "a path or a list") for kind in NEW_KINDS if kind != "execution"],
    ("browser-history", {"kinds": "visit"}, "kinds: a list of visit, search, download"),
    ("browser-history", {"kinds": ["visit", "bookmark"]}, "kinds: a list"),
    ("browser-history", {"after": 1709294400}, "after: an ISO 8601"),
    ("browser-history", {"before": ["2024"]}, "before: an ISO 8601"),
    # exif with no path: allowed where cdexp declares exif-default-path (f0b1ecb), refused before (test_round22).
    ("execution", {"sources": "amcache"}, "sources: a list of userassist, shimcache, amcache"),
    ("execution", {"sources": ["prefetch"]}, "sources: a list"),
    ("execution", {"path": "/Windows"}, "does not take path"),
    ("lnk", {"kinds": ["visit"]}, "does not take kinds"),
])
async def test_new_kinds_check_their_options(call, kind, bad, why):
    with pytest.raises(ToolFailed, match=re.escape(why)):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind, options=bad)


async def _rows(call, disk: str, kind: str, options: dict | None = None) -> list[dict]:
    started = await call("cdexp_run_analysis", disk=disk, volume="0", kind=kind, options=options, wait_seconds=60)
    assert started["job"]["status"] == "done", started["job"]
    assert started["formats"] == ["csv", "json"]
    return (await call("cdexp_job_results", job_id=started["job"]["id"], limit=100))["rows"]


async def test_browser_history_reads_chrome(call):
    disk = await _artifacts(call)
    rows = await _rows(call, disk, "browser-history")
    assert {(r["browser"], r["user"], r["kind"]) for r in rows} >= {("Chrome", "alice", "visit"),
                                                                     ("Chrome", "alice", "search")}
    assert all(r["kind"] == "download" for r in await _rows(call, disk, "browser-history", {"kinds": ["download"]}))
    assert await _rows(call, disk, "browser-history", {"before": "2000-01-01T00:00:00Z"}) == []
    help_ = srv.ANALYSIS_HELP["browser-history"]  # cdexp 593f0bd reads IE's WebCacheV01.dat, its logs not replayed
    assert "Internet Explorer" in help_ and "WebCacheV01.dat" in help_ and "not replayed" in help_
    assert "index.dat" in help_ and "LOCAL time" in help_ and "search_terms from the URL" in help_  # cdexp browser-index-dat
    assert "Not read: Internet Explorer" not in help_


async def test_shortcuts_jump_lists_and_shellbags(call):
    disk = await _artifacts(call)
    lnk = await _rows(call, disk, "lnk")
    assert [(r["user"], r["target_path"], r["volume_serial"]) for r in lnk] == [("x", "C:\\Users\\x\\secret.docx",
                                                                                  "1234-ABCD")]
    jump = await _rows(call, disk, "jumplists")
    assert [(r["application"], r["target_path"]) for r in jump] == [("Google Chrome", "C:\\Users\\x\\secret.docx")]
    bags = await _rows(call, disk, "shellbags", {"path": "/Users/x/NTUSER.DAT"})
    assert "My Computer\\C:\\Secret Plans" in [b["path"] for b in bags]


async def test_exif_reads_a_photo_and_needs_a_path(call):
    disk = await _artifacts(call)
    rows = await _rows(call, disk, "exif", {"path": "/DCIM"})
    assert [(r["model"], r["datetime_original"], r["map_datum"]) for r in rows] == [
        ("Canon EOS 80D", "2024-05-01T09:59:58.25+02:00", "WGS-84")]
    assert rows[0]["latitude"] == pytest.approx(-15.425075) and not rows[0]["datetime"].endswith("Z")
    assert "local clock" in srv.ANALYSIS_HELP["exif"] and "OffsetTime" in srv.ANALYSIS_HELP["exif"]


async def test_prefetch_and_execution(call):
    disk = await _artifacts(call)
    pf = await _rows(call, disk, "prefetch")
    assert [(r["executable"], r["version"], r["run_count"]) for r in pf] == [("NC.EXE", 17, 7)]
    rows = await _rows(call, disk, "execution")
    assert all("time_is" not in r for r in rows)  # backlog 2026-11-12: left out of the defaults, fixed by source
    started = await call("cdexp_run_analysis", disk=disk, volume="0", kind="execution", wait_seconds=60)
    rows = (await call("cdexp_job_results", job_id=started["job"]["id"], columns=["source", "time_is"]))["rows"]
    assert {r["source"]: r["time_is"] for r in rows} == {"userassist": "last run", "shimcache": "file last modified",
                                                         "amcache": "key written"}
    assert all(srv.EXECUTION_TIME_IS[r["source"]] == r["time_is"] for r in rows)  # the note's words are cdexp's
    assert {r["source"] for r in await _rows(call, disk, "execution", {"sources": ["amcache"]})} == {"amcache"}
    assert all(meaning in srv.ANALYSIS_HELP["execution"] for meaning in ("time_is", "last run", "file last modified",
                                                                         "key written"))


async def test_logins_read_wtmp(call):
    rows = await _rows(call, await _artifacts(call), "logins")
    assert [(r["file"], r["type"], r["user"], r["address"]) for r in rows] == [
        ("/var/log/wtmp", "USER_PROCESS", "alice", "203.0.113.9")]


async def test_linux_accounts_are_a_finding_with_no_hash_and_no_note(call):
    out = await call("cdexp_accounts", disk=await _linux(call), volume="0")
    linux = [f for f in out["found"] if f.get("system") == "linux"]
    assert len(linux) == 1 and "note" not in out
    users = {u["name"]: u for u in linux[0]["users"]}
    assert users["alice"]["uid"] == 501 and users["alice"]["groups"] == ["staff", "sudo"]
    # Its day counts and YYYY-MM-DD dates are not ns: nothing is added beside them.
    assert not any(key.endswith("_utc") for u in linux[0]["users"] for key in {**u, **(u.get("password") or {})})
    # On an archive holding /etc/passwd too.
    assert any(f.get("system") == "linux" for f in (await call("cdexp_accounts", disk=await _artifacts(call),
                                                               volume="0"))["found"])


async def test_a_linux_finding_cdexp_could_not_read_points_to_the_files(call, monkeypatch):
    real_get = srv.client.get

    async def failed(*segments, params=None):
        if segments[-1] == "accounts":
            return {"volume": "0", "found": [{"system": "linux", "artifact": "/etc/passwd", "location": None,
                                              "error": "/etc/passwd: ValueError: x"}]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", failed)
    out = await call("cdexp_accounts", disk="ntfs", volume="0")
    assert out["note"] == srv.LINUX_UNREAD_NOTE and "cdexp_read_file" in out["note"]


async def test_ext_owner_is_in_stat_and_kept_compact_in_summaries(call):
    entry = (await call("cdexp_stat", disk=await _linux(call), volume="0", path="/home/alice/notes.txt"))["entry"]
    assert entry["owner"] | {} == {**entry["owner"], "uid": 501, "user": "alice", "permissions": "-rwsr-x---",
                                   "mode": "4750"}
    brief = srv._brief(entry)
    assert brief["owner"] == {"uid": 501, "gid": 0, "user": "alice", "group": "root", "permissions": "-rwsr-x---"}
    assert "owner" not in srv._brief({**entry, "owner": None})
    assert "owner" in srv.EntryField.__args__


async def test_triage_suggests_the_windows_and_linux_artifacts(call, indexed_ntfs, monkeypatch):
    ntfs = (await call("cdexp_triage", disk=indexed_ntfs, volume="0"))["suggested_analyses"]
    # The kinds before each "(", in each part of a line (prefetch (...); execution (...))
    named = " ".join(p.split(" (")[0] for s in ntfs for p in s.split("; ")).replace(",", " ").split()
    assert {"prefetch", "execution", "lnk", "jumplists", "shellbags", "browser-history", "recycle-bin",
            "evtx", "mail"} <= set(named) and "logins" not in named
    linux = (await call("cdexp_triage", disk=await _linux(call), volume="0"))["suggested_analyses"]
    assert linux[1:4] == srv.TRIAGE_LINUX and linux[0].startswith("ext-deleted")  # ext first, then any Linux root
    assert not any(s.startswith("prefetch") for s in linux)
    # A Linux root on a file system that is not ext or XFS: found by its /etc/passwd.
    archive = (await call("cdexp_triage", disk=await _artifacts(call), volume="0"))["suggested_analyses"]
    assert srv.TRIAGE_LINUX[0] in archive
    winsys = (await call("cdexp_triage", disk=await _winsys(call), volume="0"))["suggested_analyses"]
    assert srv.TRIAGE_LINUX[0] not in winsys

    async def no_etc(segments):
        return False

    monkeypatch.setattr(srv, "_has_linux_root", no_etc)  # an ext volume without /etc (a separate /home, say)
    assert srv.TRIAGE_LINUX[0] in (await call("cdexp_triage", disk="linux", volume="0"))["suggested_analyses"]


# -- cdexp 26fbabd, 1f42e31, f4d8fc2: journal filters, ranged downloads, zipscan ------------------------------

async def _without(feature: str) -> list[str]:
    return [f for f in await srv._features() or [] if f != feature]


async def _journal(call, options: dict) -> list[dict]:
    disks = {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}
    if "timecheck" not in disks:
        pytest.skip("cdexp's tests/fixtures/timecheck.vhd.gz is not available")
    await call("cdexp_index_volume", disk="timecheck", volume="0", wait_seconds=30)
    started = await call("cdexp_run_analysis", disk="timecheck", volume="0", kind="journal", options=options,
                         wait_seconds=60)
    assert started["job"]["status"] == "done", started["job"]
    rows, offset = [], 0
    while offset is not None:  # pages stop at the budget (cdexp 0f1c65c's file_now made rows longer)
        page = await call("cdexp_job_results", job_id=started["job"]["id"], offset=offset, limit=5000)
        rows += page["rows"]
        offset = page["next_offset"]
    return rows


async def test_journal_filters_reach_cdexp(call):
    every = await _journal(call, {})
    assert len(every) > 100 and all("renamed_from" in r for r in every)
    one = await _journal(call, {"ref": "38-1"})
    assert one and {r["path"] for r in one} == {"/target.txt"}
    assert await _journal(call, {"ref": "38-2"}) == []  # another sequence: another file
    assert {r["usn"] for r in await _journal(call, {"ref": 38})} == {r["usn"] for r in one}
    left = await _journal(call, {"exclude": ["/MANY/*"]})
    assert left and len(left) < len(every) and not any(r["path"].startswith("/many/") for r in left)
    under = await _journal(call, {"under": "/many"})
    assert under and all(r["path"].startswith("/many") for r in under)
    assert len(await _journal(call, {"under": "/many", "keep_unresolved": True})) >= len(under)


@pytest.mark.parametrize("options", [{"ref": "5-1"}, {"exclude": []}, {"under": "/", "keep_unresolved": False}])
async def test_journal_filters_only_where_cdexp_declares_them(call, monkeypatch, options):
    older = await _without(srv.JOURNAL_FILTERS_FEATURE)

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)  # an older cdexp ignores exclude and keep_unresolved
    with pytest.raises(ToolFailed, match="no journal-filters support.*26fbabd"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="journal", options=options)


@pytest.mark.parametrize("bad, why", [
    ({"ref": "5"}, "journal ref:"), ({"ref": "5-"}, "journal ref:"), ({"ref": "a-1"}, "journal ref:"),
    ({"ref": " 5-1"}, "journal ref:"), ({"ref": True}, "journal ref:"), ({"ref": -1}, "journal ref:"),
    ({"ref": 1.5}, "journal ref:"), ({"exclude": "*/~$*"}, "journal exclude: a list"),
    ({"exclude": ["*", 3]}, "journal exclude: a list"), ({"under": "/", "keep_unresolved": "yes"}, "true or false"),
    # keep_unresolved: true without under is left aside now (complete-lists runs, item 5: tests/test_lists1.py).
])
async def test_journal_checks_its_new_options(call, bad, why):
    with pytest.raises(ToolFailed, match=re.escape(why)):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="journal", options=bad)


def test_journal_help_gives_both_ref_forms_and_the_new_options():
    help_ = srv.ANALYSIS_HELP["journal"]
    assert all(word in help_ for word in ("SEGMENT-SEQUENCE", "223154-6", "in any sequence", "keep_unresolved",
                                          "exclude", "renamed_from", "<parent N-S>", "26fbabd"))
    assert "follow the file by ref" not in help_  # obsolete: renamed_from names the old path


async def _upcase(call, monkeypatch) -> bytes:
    """$UpCase read the old way, from its start in pages that fit (reference bytes for the ranged reads)."""
    older = await _without(srv.DOWNLOAD_RANGE_FEATURE)
    features = srv._features

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    data = b""
    for offset in range(0, 128 * 1024, 16 * 1024):
        part = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=offset,
                          max_bytes=16 * 1024, encoding="base64")
        assert "cut_to_fit" not in part
        data += base64.b64decode(part["data"])
    assert not part["truncated"] and len(data) == 128 * 1024
    monkeypatch.setattr(srv, "_features", features)
    return data


async def test_read_file_reads_a_range_from_where_it_starts(call, indexed_ntfs, monkeypatch):
    upcase = await _upcase(call, monkeypatch)
    sent = []
    chunks = srv.client.chunks

    def spy(segments, ticket, params=None, headers=None):  # headers: cdexp 3570b56's kind (download-kind-header)
        sent.append(params)
        return chunks(segments, ticket, params, headers=headers)

    monkeypatch.setattr(srv.client, "chunks", spy)
    at = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=4096, max_bytes=16,
                    encoding="base64")
    assert base64.b64decode(at["data"]) == upcase[4096:4112] and at["truncated"] and "offset_note" not in at
    assert sent == [{"offset": 4096, "length": 17}]  # cdexp starts there: nothing before it is read
    end = len(upcase) - 16
    last = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=end, max_bytes=16,
                      encoding="base64")
    assert base64.b64decode(last["data"]) == upcase[end:] and not last["truncated"]
    cut = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=end, max_bytes=15)
    assert cut["bytes"] == 15 and cut["truncated"]
    past = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=srv.OFFSET_MAX + 1)
    assert past["bytes"] == 0 and not past["truncated"]
    raw = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=4096, max_bytes=16,
                     variant="raw", encoding="base64")  # a range with a variant is cdexp's 400: read through
    assert base64.b64decode(raw["data"]) == upcase[4096:4112] and raw["offset_note"] == srv.OFFSET_NOTE
    assert sent[-1] is None
    with pytest.raises(ToolFailed, match="offset past 268435456 bytes needs cdexp's ranged download"):
        await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=srv.OFFSET_MAX + 1,
                   variant="raw")
    older = await _without(srv.DOWNLOAD_RANGE_FEATURE)

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    through = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=4096, max_bytes=16,
                         encoding="base64")
    assert base64.b64decode(through["data"]) == upcase[4096:4112] and through["offset_note"] == srv.OFFSET_NOTE
    assert sent[-1] is None  # an older cdexp would ignore the range and send from byte 0
    with pytest.raises(ToolFailed, match="offset past 268435456 bytes needs cdexp's ranged download"):
        await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", offset=srv.OFFSET_MAX + 1)


async def test_read_file_tail_reads_the_end(call, indexed_ntfs, monkeypatch):
    upcase = await _upcase(call, monkeypatch)
    end = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", tail=True, max_bytes=16,
                     encoding="base64")
    assert end["offset"] == len(upcase) - 16 and end["bytes"] == 16 and end["tail"] and not end["truncated"]
    assert base64.b64decode(end["data"]) == upcase[-16:] and "offset_note" not in end
    whole = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", tail=True, max_bytes=1 << 20,
                       encoding="base64")
    assert whole["offset"] == 0 and whole["bytes"] == len(upcase) and not whole["truncated"]
    sds = (await call("cdexp_stat", disk="ntfs", volume="0", path="/$Secure"))["entry"]["streams"]["$SDS"]
    stream_end = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$Secure", stream="$SDS", tail=True,
                            max_bytes=16, encoding="base64")
    assert stream_end["offset"] == int(sds) - 16 and stream_end["bytes"] == 16  # the stream's size, not the file's
    at = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$Secure", stream="$SDS", offset=int(sds) - 16,
                    max_bytes=16, encoding="base64")
    assert at["data"] == stream_end["data"]
    for bad in ({"offset": 1}, {"variant": "raw"}):
        with pytest.raises(ToolFailed, match="tail reads the end of a file's contents"):
            await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", tail=True, **bad)
    older = await _without(srv.DOWNLOAD_RANGE_FEATURE)

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no download-range support.*1f42e31"):
        await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", tail=True)


async def _album_rows(call, options: dict) -> list[dict]:
    await call("cdexp_index_volume", disk="disguised", volume="0", wait_seconds=30)
    return await _rows(call, "disguised", "zipscan", options)


async def test_zipscan_decodes_a_zip_in_a_file_and_on_the_disk(call):
    from conftest import ZIP_BYTES

    infos = zipfile.ZipFile(io.BytesIO(ZIP_BYTES)).infolist()
    rows = await _album_rows(call, {"path": "/photos/album.zip"})
    members = [r for r in rows if r["record"] == "both"]
    assert [r["name"] for r in members] == ["readme.txt", "list.txt"]
    assert [(r["offset"], r["compressed_size"]) for r in members] == [(i.header_offset, i.compress_size)
                                                                       for i in infos]
    assert any(r["record"] == "eocd" for r in rows)
    tail = await _album_rows(call, {"path": "/photos/album.zip", "offset": len(ZIP_BYTES) - 22})
    assert [r["record"] for r in tail] == ["eocd"] and tail[0]["offset"] == len(ZIP_BYTES) - 22
    disk = await _album_rows(call, {"disk_offset": 0, "length": "0x10000"})
    found = [r for r in disk if r["record"] == "both"]
    assert [r["name"] for r in found] == ["readme.txt", "list.txt"]
    start = found[0]["offset"] - infos[0].header_offset  # the file's place on the disk
    assert start >= 512 and [r["offset"] - start for r in found] == [i.header_offset for i in infos]
    help_ = srv.ANALYSIS_HELP["zipscan"]
    assert "f4d8fc2" in help_ and "does not decompress" in help_ and "CRC" in help_


@pytest.mark.parametrize("bad, why", [
    ({}, "zipscan needs path"), ({"path": "/a.zip", "disk_offset": 0}, "zipscan needs path"),
    ({"length": 10}, "zipscan needs path"), ({"disk_offset": 0, "offset": 4}, "offset is into path"),
    ({"offset": 4, "path": "/a.zip", "disk_offset": 0}, "zipscan needs path"),
    ({"path": 3}, "zipscan path: one file"), ({"path": " "}, "zipscan path: one file"),
    ({"path": "/a.zip", "offset": -1}, "zipscan offset: a number"),
    ({"path": "/a.zip", "length": "ten"}, "zipscan length: a number"),
    ({"disk_offset": True}, "zipscan disk_offset: a number"), ({"path": "/a.zip", "name": "x"}, "does not take name"),
])
async def test_zipscan_checks_its_options(call, bad, why):
    with pytest.raises(ToolFailed, match=re.escape(why)):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="zipscan", options=bad)


async def test_zipscan_only_where_cdexp_declares_it(call, monkeypatch):
    older = await _without("zipscan")

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no zipscan support.*f4d8fc2"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="zipscan", options={"path": "/a.zip"})
    help_ = await call("cdexp_analysis_help", kind="zipscan")
    assert help_["formats"] == ["csv", "json"] and help_["options"] == ["disk_offset", "length", "offset", "path"]


# -- eval round 14 -------------------------------------------------------------------------------------------------

EWF_HEAD = b"EVF\x09\x0d\x0a\xff\x00\x01\x01\x00" + b"\x00" * 501


def _bytes_at_start(monkeypatch, disk: str, head: bytes | None = None, tail: bytes | None = None, layout=None):
    """The disk's first bytes (and last 512) as `head` (and `tail`), its layout as `layout` changes it: a container
    cdexp opened as raw, which a real cdexp opens only when a read fails during the open."""
    real_get = srv.client.get

    async def get(*segments, params=None):
        data, headers = await real_get(*segments, params=params)
        if segments == ("disks", disk, "bytes") and not params.get("volume"):
            at = int(params["offset"])
            if head is not None and at == 0:
                data = {**data, "base64": base64.b64encode(head).decode()}
            elif tail is not None and at == data["size"] - 512:
                data = {**data, "base64": base64.b64encode(tail).decode()}
        elif segments == ("disks", disk) and layout:
            data = layout(data)
        return data, headers

    monkeypatch.setattr(srv.client, "get", get)


async def test_disk_info_names_a_container_opened_as_raw(call, monkeypatch):
    info = await call("cdexp_disk_info", disk="hidden")
    assert info.get("image") is None and len(info["volumes"]) == 1 and info["volumes"][0]["fs_type"] is None
    assert "container_note" not in info  # zeros: a raw disk with no partition table, not a container
    _bytes_at_start(monkeypatch, "hidden", EWF_HEAD)
    info = await call("cdexp_disk_info", disk="hidden")
    assert info["container_type"] == "e01" and info["container_note"] == srv.CONTAINER_NOTE
    assert "refresh does not reopen it" in srv.CONTAINER_NOTE and "re-adding" in srv.CONTAINER_NOTE
    for layout in (lambda d: {**d, "image": "EnCase (E01) image"},
                   lambda d: {**d, "volumes": [{**d["volumes"][0], "fs_type": "fat"}]},
                   lambda d: {**d, "volumes": d["volumes"] * 2}):
        monkeypatch.undo()
        _bytes_at_start(monkeypatch, "hidden", EWF_HEAD, layout=layout)
        assert "container_note" not in await call("cdexp_disk_info", disk="hidden")
    monkeypatch.undo()
    _bytes_at_start(monkeypatch, "hidden", tail=b"koly" + bytes(508))  # a DMG's trailer, at the end
    assert (await call("cdexp_disk_info", disk="hidden"))["container_type"] == "dmg"


async def test_index_and_check_image_name_a_container_opened_as_raw(call, monkeypatch):
    label = (await call("cdexp_disk_info", disk="hidden"))["volumes"][0]["label"]
    plain = await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    assert plain["job"]["status"] == "error" and "no recognized filesystem" in plain["job"]["message"]
    assert "container_note" not in plain
    image = await call("cdexp_run_analysis", disk="hidden", kind="check-image", wait_seconds=30)
    assert image["job"]["status"] == "error" and "this source is not one" in image["job"]["message"]
    assert "container_note" not in image
    _bytes_at_start(monkeypatch, "hidden", EWF_HEAD)
    index = await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    assert index["job"]["status"] == "error" and index["container_note"] == srv.CONTAINER_NOTE
    image = await call("cdexp_run_analysis", disk="hidden", kind="check-image", wait_seconds=30)
    assert image["container_note"] == srv.CONTAINER_NOTE


async def test_mail_runs_and_reads_outlook_stores(call, indexed_ntfs):
    rows = await _rows(call, "ntfs", "mail")  # no .pst or .ost on this volume: done, with no rows
    assert rows == []
    help_ = await call("cdexp_analysis_help", kind="mail")
    assert help_["options"] == ["bodies", "message", "path"] and help_["formats"] == ["csv", "json"]  # message: 53a88fd0
    assert all(word in help_["help"] for word in ("fe31f69", ".pst", ".ost", "orphan", "body_preview", "untrusted", "mbox", ".dbx"))
    with pytest.raises(ToolFailed, match="mail does not take kinds"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="mail", options={"kinds": ["visit"]})


def _fake_job(monkeypatch, rows: list[dict], sent: list | None = None, analysis: str = "browser-history") -> None:
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if sent is not None:
            sent.append(dict(params or {}))
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": analysis, "total": len(rows), "offset": at,
                "columns": [{"key": k, "label": k} for k in rows[0]], "rows": rows[at:at + limit],
                "summary": {"notes": []}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


VISITS = [{"n": i, "kind": "search" if i % 1000 == 7 else "visit", "url": f"https://www.Bing.com/search?q={i}",
           "files": [f"/WINDOWS/SYSTEM32/F{j}.DLL" for j in range(30)]} for i in range(12_000)]


async def test_job_results_where_pages_the_matching_rows(call, monkeypatch):
    sent: list = []
    _fake_job(monkeypatch, VISITS, sent)
    out = await call("cdexp_job_results", job_id="1-1", where={"kind": "SEARCH"})
    assert [r["n"] for r in out["rows"]] == [i for i in range(12_000) if i % 1000 == 7]
    assert out["matched"] == 12 and out["rows_read"] == 12_000 and out["capped"] is False
    assert out["next_offset"] is None and out["total"] == 12_000 and "capped_note" not in out
    assert [p["offset"] for p in sent] == [0, 5000, 10_000]  # read in pages, from the start
    first = await call("cdexp_job_results", job_id="1-1", where={"kind": "search"}, limit=5)
    assert [r["n"] for r in first["rows"]] == [7, 1007, 2007, 3007, 4007] and first["next_offset"] == 5
    rest = await call("cdexp_job_results", job_id="1-1", where={"kind": "search"}, offset=10, limit=5)
    assert [r["n"] for r in rest["rows"]] == [10_007, 11_007] and rest["next_offset"] is None and rest["offset"] == 10
    both = await call("cdexp_job_results", job_id="1-1", where={"kind": "search", "url": "BING.com/search?q=7"})
    assert [r["n"] for r in both["rows"]] == [7, 7007] and both["matched"] == 2  # every column must match
    listed = await call("cdexp_job_results", job_id="1-1", where={"files": "system32/f29.dll", "n": "11999"})
    assert [r["n"] for r in listed["rows"]] == [11_999]  # a list is matched as its JSON text
    quoted = await call("cdexp_job_results", job_id="1-1", where={"files": '["/windows/system32/f0.dll"', "n": "11999"})
    assert [r["n"] for r in quoted["rows"]] == [11_999]
    none = await call("cdexp_job_results", job_id="1-1", where={"url": "google"})
    assert none["rows"] == [] and none["matched"] == 0 and none["next_offset"] is None


EVENTS = [{"n": i, "event_id": [1102, "1102", 11020, "4624", None, True][i % 6],
           "time": f"2008-05-{1 + i % 20:02d}T{i % 24:02d}:00:00Z" if i % 7 else None,
           "size": str(2 ** 60 + i) if i % 2 else i, "channel": ["Security", "System"][i % 2]} for i in range(600)]


async def _where(call, where):
    out = await call("cdexp_job_results", job_id="1-1", where=where, limit=5000, columns=["n"])
    return [r["n"] for r in out["rows"]]


async def test_job_results_where_tests_exactly_and_by_range(call, monkeypatch):
    # Round 15: event_id "1102" matched only as a substring (11020 too), and times only by their prefix.
    _fake_job(monkeypatch, EVENTS)
    ids = [e["event_id"] for e in EVENTS]
    exact = [i for i, v in enumerate(ids) if v in (1102, "1102") and v is not True]
    assert await _where(call, {"event_id": {"eq": 1102}}) == exact  # a number and its decimal text alike
    assert await _where(call, {"event_id": {"eq": "1102"}}) == exact
    assert len(await _where(call, {"event_id": "1102"})) > len(exact)  # a plain string is still a substring
    assert await _where(call, {"event_id": {"in": [4624, 11020]}}) == [i for i, v in enumerate(ids)
                                                                       if v in ("4624", 11020)]
    assert await _where(call, {"event_id": {"eq": True}}) == [i for i, v in enumerate(ids) if v is True]
    assert await _where(call, {"n": {"eq": 3.0}}) == [3] and await _where(call, {"n": {"in": ["3", 5]}}) == [3, 5]
    assert await _where(call, {"n": {"eq": True}}) == []  # true is not 1
    assert await _where(call, {"channel": {"eq": "SECURITY"}}) == list(range(0, 600, 2))  # text ignoring case
    assert await _where(call, {"channel": {"eq": "Secur"}}) == []
    times = [e["time"] for e in EVENTS]
    day = [i for i, t in enumerate(times) if t and "2008-05-03T00:00:00Z" <= t < "2008-05-05T00:00:00Z"]
    assert day and await _where(call, {"time": {"gte": "2008-05-03T00:00:00Z", "lt": "2008-05-05T00:00:00Z"}}) == day
    assert await _where(call, {"time": {"gt": "2008-05-19T23:00:00Z"}}) == [
        i for i, t in enumerate(times) if t and t > "2008-05-19T23:00:00Z"]
    assert await _where(call, {"time": {"lte": "2008-05-01T00:00:00Z"}}) == [
        i for i, t in enumerate(times) if t and t <= "2008-05-01T00:00:00Z"]  # a null time is in no range
    big = 2 ** 60 + 100
    assert await _where(call, {"size": {"gte": big}, "n": {"lt": 300}}) == [i for i in range(101, 300, 2)]
    assert await _where(call, {"size": {"gt": 590}}) == [i for i in range(600) if i % 2 or i > 590]
    assert await _where(call, {"size": {"gte": "1", "lte": "9"}}) == [2, 4, 6, 8]  # numeric text, as numbers
    assert await _where(call, {"n": {"gte": "2008"}}) == []  # a number against text is no match
    assert await _where(call, {"channel": {"not": "secur"}}) == list(range(1, 600, 2))
    assert await _where(call, {"time": {"not": "2008-05"}}) == []  # a null cell passes no not (round 16)
    assert await _where(call, {"event_id": {"eq": 1102, "not": "x"}, "channel": "system"}) == [
        i for i in exact if i % 2]  # every test, and every column, must hold
    for bad in ({}, {"eq": 1, "glob": "x"}, {"gte": True}, {"in": []}, {"in": list(range(101))}):
        with pytest.raises(ToolFailed):
            await call("cdexp_job_results", job_id="1-1", where={"n": bad})


async def test_a_long_wait_sends_progress(monkeypatch):
    # Round 15: ext-deleted took 97 s, past the 60 s cap, and needed a second call. A wait past 60 s now sends
    # progress, so that a client that resets its timeout on progress keeps waiting.
    polls = {"n": 0}

    async def job(job_id):
        polls["n"] += 1
        return {"id": job_id, "status": "running" if polls["n"] < 4 else "done", "message": "evidence\x1b[2J"}

    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "PROGRESS_EVERY", 0.5)
    seen: list = []

    async def progress(value, total, message):
        seen.append((value, total, message))

    async with Client(srv.mcp) as client:
        result = await client.call_tool("cdexp_job_status", {"job_id": "1-1", "wait_seconds": 240},
                                        progress_callback=progress)
        assert not result.is_error and result.structured_content["status"] == "done"
        assert len(seen) >= 2 and all(t == 240 and m == "waiting for the job to finish" for _, t, m in seen)
        assert [v for v, _, _ in seen] == sorted(v for v, _, _ in seen) and seen[0][0] > 0
        polls["n"] = 0
        quiet = await client.call_tool("cdexp_job_status", {"job_id": "1-1", "wait_seconds": 300})  # no token
        assert not quiet.is_error and quiet.structured_content["status"] == "done"
        too_long = await client.call_tool("cdexp_job_status", {"job_id": "1-1", "wait_seconds": 301})
        assert too_long.is_error


async def test_job_results_where_reads_a_bounded_number_of_rows(call, monkeypatch):
    _fake_job(monkeypatch, VISITS)
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 5000)
    out = await call("cdexp_job_results", job_id="1-1", where={"kind": "search"})
    assert out["rows_read"] == 5000 and out["capped"] is True and out["matched"] == 5
    assert "5000" in out["capped_note"]


async def test_job_results_columns_keep_only_those(call, monkeypatch):
    sent: list = []
    _fake_job(monkeypatch, VISITS, sent)
    wide = await call("cdexp_job_results", job_id="1-1", limit=100)
    assert len(wide["rows"]) < 100  # the files lists fill the page
    narrow = await call("cdexp_job_results", job_id="1-1", limit=100, offset=200, columns=["n", "kind"])
    assert narrow["rows"] == [{"n": i, "kind": "visit"} for i in range(200, 300)]
    assert [c["key"] for c in narrow["columns"]] == ["n", "kind"] and narrow["next_offset"] == 300
    assert sent[-1] == {"offset": 200, "limit": 100}  # without where, cdexp pages
    picked = await call("cdexp_job_results", job_id="1-1", columns=["url"], where={"kind": "search"}, limit=2)
    assert picked["rows"] == [{"url": "https://www.Bing.com/search?q=7"}, {"url": "https://www.Bing.com/search?q=1007"}]
    for bad in ({"columns": ["title"]}, {"where": {"title": "x"}}):  # round 38: ["n", "title"] shows n, with a note
        with pytest.raises(ToolFailed, match="no column 'title'"):
            await call("cdexp_job_results", job_id="1-1", **bad)


def _fake_result_file(monkeypatch, content: bytes, asked: list) -> None:
    async def job_in(job_id):
        return "1"

    async def post(*segments, body=None):
        return {"ticket": "t", "expires_in": 60}

    async def download(segments, ticket, offset, max_bytes):
        asked.append(max_bytes)
        part = content[offset:offset + max_bytes]
        return part, offset + len(part) < len(content)

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)


async def test_job_result_text_default_fits_one_page(call, monkeypatch):
    # A CSV of quoted fields: each quote is sent as \", so 32 KiB of it is more than a page.
    line = b'"2008-01-01T00:00:00Z","""a"" ""b""","""c""","""d"" ""e"""\n'
    content = line * 2000
    asked: list = []
    _fake_result_file(monkeypatch, content, asked)
    # The reads widen by the scrub's margin where anything is hidden, as after a test that kept a secret: this is of the
    # page's size alone
    monkeypatch.setattr(srv, "_window_scrubber", lambda: None)
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv")
    assert asked == [srv.RESULT_TEXT_DEFAULT] == [32 * 1024]
    sent = pydantic_core.to_json(out, indent=2)
    assert len(sent) <= PAGE_BUDGET and out["truncated"] and out["bytes"] % len(line) == 0
    assert out["next_offset"] == out["bytes"] and out["data"].encode() == content[:out["bytes"]]
    plain = b"a,b,c\n" * 20_000  # no growth: the 32 KiB read fits, cut to its last whole line
    asked.clear()
    _fake_result_file(monkeypatch, plain, asked)
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv")
    assert out["bytes"] == 32 * 1024 // 6 * 6 and out["truncated"]
    chosen = await call("cdexp_job_result_text", job_id="1-1", format="csv", max_bytes=60_000)
    assert asked[-1] == 60_000 and chosen["bytes"] == 60_000 // 6 * 6  # an explicit max_bytes is the agent's choice


async def test_read_bytes_joins_runs(call, monkeypatch):
    disk = (1 << 20) + 1474560
    whole = await call("cdexp_read_bytes", disk="hidden", offset=str(1 << 20), length=4096, encoding="base64")
    boot = base64.b64decode(whole["data"])
    two = await call("cdexp_read_bytes", disk="hidden", runs="1049088+16;0x100000+16", encoding="base64")
    assert base64.b64decode(two["data"]) == boot[512:528] + boot[:16] and two["read"] == two["length"] == 32
    assert two["runs"] == [{"offset": 1049088, "length": 16}, {"offset": 1 << 20, "length": 16}]
    assert two["size"] == disk and "overlapping_runs" not in two
    dump = await call("cdexp_read_bytes", disk="hidden", volume="at:1048576", runs="510+2;0+3")
    assert dump["hexdump"] == srv._hexdump(boot[510:512] + boot[:3], 0) and dump["volume"] == "at:1048576"
    assert dump["volume_disk_offset"] == 1 << 20
    shared = await call("cdexp_read_bytes", disk="hidden", runs="1048576+8;1048580+8", encoding="hex")
    assert shared["data"] == (boot[:8] + boot[4:12]).hex() and "overlapping_runs" in shared
    with pytest.raises(ToolFailed, match="at most 65536"):
        await call("cdexp_read_bytes", disk="hidden", runs="0+40000;40000+40000", encoding="base64")
    with pytest.raises(ToolFailed, match="a hexdump holds at most 4096"):
        await call("cdexp_read_bytes", disk="hidden", runs="0+4000;4000+200")
    with pytest.raises(ToolFailed, match=r"runs\[1\].*past the end of the disk"):
        await call("cdexp_read_bytes", disk="hidden", runs=f"0+16;{disk - 8}+16")
    for both in ({"offset": "0"}, {"length": 16}):
        with pytest.raises(ToolFailed, match="not both"):
            await call("cdexp_read_bytes", disk="hidden", runs="0+16", **both)
    with pytest.raises(ToolFailed, match="each run is OFFSET\\+LENGTH"):
        await call("cdexp_read_bytes", disk="hidden", runs="0+16; 32+16")
    with pytest.raises(ToolFailed, match="give offset"):
        await call("cdexp_read_bytes", disk="hidden")
    big = await call("cdexp_read_bytes", disk="hidden", runs="1048576+32768;1081344+32768", encoding="hex")
    assert big["returned"] < 65536 and "next_offset" not in big and "runs again" in big["cut_to_fit"]
    assert (await call("cdexp_read_bytes", disk="hidden", offset="0x100000"))["length"] == 512  # the default

    async def unknown_size(disk, volume, offset, deadline=None):
        return None

    monkeypatch.setattr(srv, "_range_size", unknown_size)  # no size to check against: a short run still fails
    with pytest.raises(ToolFailed, match=r"runs\[1\] .* gave 8 of its 16 bytes"):
        await call("cdexp_read_bytes", disk="hidden", runs=f"0+16;{disk - 8}+16")


async def test_ls_of_an_empty_fat_root_points_to_fat_orphans(call, indexed_ntfs, monkeypatch):
    for disk in ("fat", "exfat"):
        await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=30)
    assert "empty_root_note" not in await call("cdexp_ls", disk="fat", volume="0")  # a root with entries
    real_get = srv.client.get

    async def emptied(*segments, params=None):
        if segments[-1] == "ls":
            return [], {}
        if segments[-1] == "metadata":
            data, headers = await real_get(*segments, params=params)
            return {**data, "notes": ["formatted again after it was used: try fat-orphans"]}, headers
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", emptied)
    out = await call("cdexp_ls", disk="fat", volume="0")
    assert out["entries"] == [] and out["empty_root_note"] == srv.EMPTY_ROOT_NOTE + srv.FAT_LOST_SENTENCE
    assert "fat-orphans" in srv.EMPTY_ROOT_NOTE and "check-disk" in srv.EMPTY_ROOT_NOTE
    assert out["volume_notes"] == ["formatted again after it was used: try fat-orphans"]
    # fat-orphans is FAT only: cdexp refuses it on exFAT, so the exFAT note does not send the agent there.
    assert (await call("cdexp_ls", disk="exfat", volume="0"))["empty_root_note"] == srv.EXFAT_EMPTY_ROOT_NOTE
    assert "FAT only" in srv.EXFAT_EMPTY_ROOT_NOTE and "kind fat-orphans" not in srv.EXFAT_EMPTY_ROOT_NOTE
    for other in ({"disk": "fat", "path": "/SUB"}, {"disk": "fat", "deleted": "exclude"}, {"disk": "fat", "offset": 5},
                  {"disk": "ntfs"}):
        assert "empty_root_note" not in await call("cdexp_ls", volume="0", **other)
    older = await _without("volume-metadata")

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    out = await call("cdexp_ls", disk="fat", volume="0")
    assert out["empty_root_note"] == srv.EMPTY_ROOT_NOTE + srv.FAT_LOST_SENTENCE and "volume_notes" not in out


# -- cdexp a91f4c8: deleted ext inodes and the jbd2 journal --------------------------------------------------------

@pytest.mark.parametrize("kind", ["ext-deleted", "ext-journal"])
async def test_ext_deleted_and_journal_run_on_ext_and_need_their_feature(call, monkeypatch, kind):
    disk = await _linux(call)
    started = await call("cdexp_run_analysis", disk=disk, volume="0", kind=kind, wait_seconds=60)
    assert started["job"]["status"] == "done" and started["formats"] == ["csv", "json"]
    rows = await call("cdexp_job_results", job_id=started["job"]["id"], limit=5)
    assert isinstance(rows["total"], int) and "summary" in rows
    help_ = await call("cdexp_analysis_help", kind=kind)
    assert "a91f4c8" in help_["help"] and help_["options"] == (["after", "before", "earlier_files", "exclude", "hash", "journal_volume", "name", "uid"]
                                                       if kind == "ext-deleted"
                                                       else ["journal_volume"])
    older = [f for f in await srv._features() or [] if f != kind]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match=f"no {kind} support.*a91f4c8"):
        await call("cdexp_run_analysis", disk=disk, volume="0", kind=kind)


async def test_ext_deleted_checks_hash_and_triage_suggests_both(call):
    disk = await _linux(call)
    with pytest.raises(ToolFailed, match="ext-deleted hash: true or false"):
        await call("cdexp_run_analysis", disk=disk, volume="0", kind="ext-deleted", options={"hash": "no"})
    with pytest.raises(ToolFailed, match="does not take output"):
        await call("cdexp_run_analysis", disk=disk, volume="0", kind="ext-deleted", options={"output": "/tmp/x"})
    triage = await call("cdexp_triage", disk=disk, volume="0")
    assert any(s.startswith("ext-deleted") for s in triage["suggested_analyses"])


async def test_mail_bodies_is_checked_and_needs_its_feature(call, monkeypatch):
    # cdexp c54081b: bodies adds each message's whole text; an older cdexp ignores it and gives previews only.
    with pytest.raises(ToolFailed, match="mail bodies: true or false"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="mail", options={"bodies": "yes"})
    assert "bodies" in (await call("cdexp_analysis_help", kind="mail"))["options"]
    older = [f for f in await srv._features() or [] if f != "mail-bodies"]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no mail-bodies support.*c54081b"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="mail", options={"bodies": True})


# -- review 16 -----------------------------------------------------------------------------------

async def test_search_file_groups_have_a_budget_and_a_cap(call, texts):
    # Review 16: 60 groups each capturing 800 bytes made one match of about 50 KB, which _fit replaced with a note
    # that lost its offset. Now at most 32 groups, with 4096 characters of them in all.
    await call("cdexp_index_volume", disk="disguised", volume="0", wait_seconds=30)
    args = {"disk": "disguised", "volume": "0", "path": "/photos/notes.txt", "regex": True, "groups": True,
            "max_matches": 1}
    out = await call("cdexp_search_file", **args, pattern=r"(?=([\s\S]{800}))" * 32 + "plain")
    match, = out["matches"]
    assert match["offset"] == 0 and match["length"] == 5 and match["groups_cut"] is True
    assert sum(len(g) for g in match["groups"]) == srv.textutil.GROUPS_BUDGET
    assert len(texts[-1].encode()) <= PAGE_BUDGET
    with pytest.raises(ToolFailed, match="33 capture groups: groups gives at most 32"):
        await call("cdexp_search_file", **args, pattern="(p)" * 33)
    assert (await call("cdexp_search_file", **{**args, "groups": False}, pattern="(p)" * 33))["matches"] == []


def test_a_match_too_large_for_a_page_keeps_where_it_is():
    match = {"offset": 123, "encoding": "utf-16le", "length": 10, "match": "x" * 50_000, "before": "", "after": "",
             "pattern_index": 2}
    assert _fit([match], 10_000) == [{"offset": 123, "encoding": "utf-16le", "length": 10, "pattern_index": 2,
                                      "oversized": srv.MATCH_OVERSIZED}]
    assert "cdexp_read_file" in srv.MATCH_OVERSIZED and "cdexp_read_bytes" in srv.MATCH_OVERSIZED


async def test_read_bytes_runs_fit_a_page(call, texts):
    # Review 16: 1000 runs of 4 bytes as a hexdump sent 78,784 bytes, the runs list alone over a page.
    runs = ";".join(f"{(1 << 20) + 32 * i}+16" for i in range(srv.READ_RUNS_MAX))
    out = await call("cdexp_read_bytes", disk="hidden", runs=runs)
    assert len(texts[-1].encode()) <= PAGE_BUDGET
    assert out["runs_total"] == 256 and "runs" not in out and out["runs_left_out"] == srv.RUNS_LEFT_OUT
    assert len(out["hexdump"]) == 256 and out["read"] == 4096
    wide = ";".join(f"{(1 << 20) + 128 * i}+64" for i in range(srv.READ_RUNS_MAX))
    out = await call("cdexp_read_bytes", disk="hidden", runs=wide, encoding="base64")
    assert len(texts[-1].encode()) <= PAGE_BUDGET and out["runs_total"] == 256 and out["read"] == 16384
    few = await call("cdexp_read_bytes", disk="hidden", runs="1048576+4;1048584+4")
    assert few["runs"] == [{"offset": 1048576, "length": 4}, {"offset": 1048584, "length": 4}]
    assert few["runs_total"] == 2 and "runs_left_out" not in few
    with pytest.raises(ToolFailed, match="runs has 257 runs: cdexp_read_bytes reads at most 256"):
        await call("cdexp_read_bytes", disk="hidden", runs=runs + ";1048576+1")


async def test_read_bytes_runs_are_bounded_in_time(call, monkeypatch):
    real = srv.client.get

    async def slow(*segments, params=None):
        if segments[-1] == "bytes" and params and params.get("length") == 4:
            await asyncio.sleep(0.4)
        return await real(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", slow)
    with pytest.raises(ToolFailed, match=r"[23] of the 4 runs were read within max_seconds \(1 s\): nothing"):
        await call("cdexp_read_bytes", disk="hidden", runs=";".join(f"{(1 << 20) + 8 * i}+4" for i in range(4)),
                   max_seconds=1)


LINUX_USERS = [{"name": f"u{i}", "uid": 1000 + i, "gid": 100, "groups": [], "home": "/home/x", "shell": "/bin/sh",
                "login_shell": True, "notes": [], "sudo": []} for i in range(5)]


def _fake_accounts(monkeypatch, finding: dict) -> None:
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] == "accounts":
            return {"volume": "0", "found": [finding]}, {}
        return await real(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)


async def test_a_linux_accounts_finding_is_trimmed_not_lost(call, monkeypatch):
    # Review 16: a shadow file naming 50,000 accounts that passwd does not gave 50,000 notes; only users and groups
    # were trimmed, so the whole finding became a note pointing to cdexp_registry.
    _fake_accounts(monkeypatch, {"system": "linux", "artifact": "/etc/passwd", "location": None,
                                 "sudoers": [f"/etc/sudoers.d/f{i}" for i in range(5000)], "users": LINUX_USERS,
                                 "groups": [], "sudo_rules": 0,
                                 "notes": [f"shadow names ghost{i}, which passwd does not" for i in range(50_000)]})
    out = await call("cdexp_accounts", disk="ntfs", volume="0")
    found, = out["found"]
    assert found["users"] == LINUX_USERS and found["notes_total"] == 50_000 and 0 < len(found["notes"]) < 50_000
    assert srv._size(out) <= PAGE_BUDGET and out["trimmed"] == srv.TRIM_NOTES["lists"]


async def test_a_linux_accounts_finding_too_large_points_to_the_files(call, monkeypatch):
    _fake_accounts(monkeypatch, {"system": "linux", "users": [{f"field{i}": i for i in range(5000)}]})
    out = await call("cdexp_accounts", disk="ntfs", volume="0")
    assert out["found"] == [{"system": "linux", "oversized": srv.LINUX_OVERSIZED_NOTE}]
    assert "/etc/passwd" in srv.LINUX_OVERSIZED_NOTE and "cdexp_read_file" in srv.LINUX_OVERSIZED_NOTE
    _fake_accounts(monkeypatch, {"location": "system", "users": [{f"field{i}": i for i in range(5000)}]})
    out = await call("cdexp_accounts", disk="ntfs", volume="0")  # a SAM's finding: its keys are read with cdexp_registry
    assert out["found"] == [{"oversized": srv.TRIM_NOTES["oversized"]}]


async def test_findings_are_trimmed_off_the_event_loop(call, monkeypatch):
    # Review 16: 100,000 accounts with 10 sudo rules each took seconds of serialising, on the event loop.
    threads = []
    real = srv._trim_lists

    def trim(*args, **kwargs):
        threads.append(threading.current_thread() is threading.main_thread())
        return real(*args, **kwargs)

    monkeypatch.setattr(srv, "_trim_lists", trim)
    _fake_accounts(monkeypatch, {"system": "linux", "users": LINUX_USERS})
    await call("cdexp_accounts", disk="ntfs", volume="0")
    assert threads == [False]


def test_job_results_where_keeps_only_the_page():
    found = srv._Matched(3, 5, time.monotonic() + 60)
    assert found.feed(VISITS, {"kind": "search"}) == len(VISITS)
    assert [r["n"] for r in found.kept] == [3007, 4007] and found.count == 12 and not found.timed_out


async def test_job_results_where_is_matched_in_a_thread_within_a_time_bound(call, monkeypatch):
    _fake_job(monkeypatch, VISITS)
    threads = []
    real = srv._passes

    def passes(cell, test, *scrub):
        threads.append(threading.current_thread() is threading.main_thread())
        return real(cell, test, *scrub)

    monkeypatch.setattr(srv, "_passes", passes)
    out = await call("cdexp_job_results", job_id="1-1", where={"kind": "search"}, limit=3)
    assert [r["n"] for r in out["rows"]] == [7, 1007, 2007] and out["matched"] == 12 and out["next_offset"] == 3
    assert threads and not any(threads)
    monkeypatch.setattr(srv, "JOB_WHERE_SECONDS", -1)
    out = await call("cdexp_job_results", job_id="1-1", where={"kind": "search"})
    assert out["timed_out"] is True and out["rows_read"] == 0 and out["matched"] == 0 and out["capped"] is True
    assert out["capped_note"].startswith("matching stopped after -1 s")


async def _older(monkeypatch, feature: str) -> None:
    older = [f for f in await srv._features() or [] if f != feature]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)


async def test_journal_closes_only_is_checked_needs_its_feature_and_gives_one_row_per_change(call, monkeypatch):
    # cdexp ab2a9d3: only the CLOSE record that ends each change. An older cdexp ignores it and lists every record.
    with pytest.raises(ToolFailed, match="journal closes_only: true or false"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="journal", options={"closes_only": 1})
    assert "closes_only" in (await call("cdexp_analysis_help", kind="journal"))["options"]
    help_ = srv.ANALYSIS_HELP["journal"]
    assert all(words in help_ for words in ("closes_only", "journal-closes", "still open", "journal-renames",
                                            "renamed_from ends in a matching name"))
    if srv.JOURNAL_CLOSES_FEATURE in (await srv._features() or []):
        every, closes = await _journal(call, {}), await _journal(call, {"closes_only": True})
        assert closes and len(closes) < len(every) and all("CLOSE" in str(r["reasons"]) for r in closes)
    await _older(monkeypatch, srv.JOURNAL_CLOSES_FEATURE)
    with pytest.raises(ToolFailed, match="no journal-closes support.*ab2a9d3"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="journal", options={"closes_only": True})


async def test_evtx_sort_is_checked_and_needs_its_feature(call, monkeypatch):
    # cdexp a632beb: sort "time" orders every file's rows by time_created. An older cdexp ignores it.
    with pytest.raises(ToolFailed, match='evtx sort: "record"'):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="evtx", options={"sort": "newest"})
    assert "sort" in (await call("cdexp_analysis_help", kind="evtx"))["options"]
    help_ = srv.ANALYSIS_HELP["evtx"]
    assert all(words in help_ for words in ("evtx-sort", '"time"', "a million rows or 512 MiB")) and len(help_) < 1300
    await _older(monkeypatch, srv.EVTX_SORT_FEATURE)
    with pytest.raises(ToolFailed, match="no evtx-sort support.*a632beb"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="evtx", options={"sort": "time"})
    with pytest.raises(ToolFailed, match="no evtx-sort support"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="evtx", options={"sort": "record"})


def test_ext_deleted_help_gives_likely_name():
    # cdexp 32be2af: names in journal order, and likely_name, the name live in the last directory copy before deletion.
    help_ = srv.ANALYSIS_HELP["ext-deleted"]
    assert all(words in help_ for words in ("likely_name", "ext-likely-name", "journal order",
                                            "made and removed between two commits"))


async def test_prefetch_files_is_checked_and_needs_its_feature(call, monkeypatch):
    # cdexp 0ee1a64: files is null unless asked for (14 Hacking Case rows had come to 40 KB of files lists).
    with pytest.raises(ToolFailed, match="prefetch files: true or false"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="prefetch", options={"files": 1})
    help_ = await call("cdexp_analysis_help", kind="prefetch")
    assert "files" in help_["options"] and "files: true" in help_["help"]
    older = [f for f in await srv._features() or [] if f != "prefetch-files"]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no prefetch-files support.*0ee1a64"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="prefetch", options={"files": True})
    assert "mail-mbox" in srv.ANALYSIS_HELP["mail"] and "jumplist-appids" in srv.ANALYSIS_HELP["jumplists"]


# -- eval round 16 ----------------------------------------------------------------------------

MESSAGES = [{"n": 0, "subject": "a", "body_length": 0, "body_preview": "", "body": None},
            {"n": 1, "subject": "b", "body_length": 900, "body_preview": "Dear", "body": None},
            {"n": 2, "subject": "c", "body_length": 5, "body_preview": "hello", "body": "hello"}]


async def test_mail_rows_without_their_bodies_say_how_to_read_them(call, monkeypatch):
    # The Data Leakage agent: "body is null while body_preview is set, with no note... I could not get the full
    # text by any route."
    _fake_job(monkeypatch, MESSAGES, analysis="mail")
    assert srv.MAIL_BODIES_NOTE == ('run mail again with options {"bodies": true} for each message\'s whole text '
                                    '(personal data: only as the question needs)')
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["bodies_note"] == srv.MAIL_BODIES_NOTE
    narrow = await call("cdexp_job_results", job_id="1-1", columns=["subject"])  # body left out: still noted
    assert narrow["bodies_note"] == srv.MAIL_BODIES_NOTE
    for rows in ([MESSAGES[0]], [MESSAGES[2]]):  # no text left out: an empty message, or one read whole
        _fake_job(monkeypatch, rows, analysis="mail")
        assert "bodies_note" not in await call("cdexp_job_results", job_id="1-1")
    _fake_job(monkeypatch, MESSAGES)  # not mail
    assert "bodies_note" not in await call("cdexp_job_results", job_id="1-1")
    assert any("bodies: true" in s for s in srv.TRIAGE_WINDOWS if s.startswith("mail"))


async def test_a_finished_job_lists_its_column_keys(call, monkeypatch):
    # Round 16: agents guessed lnk_path, time for time_created, dtime for deleted, before reading any row.
    _fake_job(monkeypatch, MESSAGES[1:], analysis="mail")
    state = {"status": "done", "kind": "analysis"}

    async def job(job_id):
        return {"id": job_id, "analysis": "mail", "result": {"rows": 2, "formats": ["csv", "json"]}, **state}

    monkeypatch.setattr(srv, "_job", job)
    done = await call("cdexp_job_status", job_id="1-1")
    assert done["columns"] == ["n", "subject", "body_length", "body_preview", "body"]
    assert done["bodies_note"] == srv.MAIL_BODIES_NOTE
    for other in ({"status": "running"}, {"kind": "index"}, {"status": "error"}):
        state.update({"status": "done", "kind": "analysis", **other})
        assert "columns" not in await call("cdexp_job_status", job_id="1-1")


async def test_run_analysis_gives_the_columns_of_a_finished_job(call, indexed_ntfs):
    started = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="index-slack", wait_seconds=30)
    assert started["job"]["status"] == "done"
    rows = await call("cdexp_job_results", job_id=started["job"]["id"], limit=1)
    assert started["job"]["columns"] == [c["key"] for c in rows["columns"]] and started["job"]["columns"]
    assert "bodies_note" not in started["job"]
    status = await call("cdexp_job_status", job_id=started["job"]["id"])
    assert status["columns"] == started["job"]["columns"]


def test_journal_and_burn_hints():
    assert any(s.startswith("journal") and "closes_only: true" in s and "name or under" in s
               for s in srv.TRIAGE_WINDOWS)
    assert "AppData/Local/Microsoft/Windows/Burn/Burn" in srv.ANALYSIS_HELP["journal"]
    assert 'providers ["cdrom"]' in srv.ANALYSIS_HELP["evtx"] and "not by one event ID" in srv.ANALYSIS_HELP["evtx"]


def _posted(monkeypatch) -> list:
    sent: list = []

    async def post(*segments, body=None):
        sent.append(body)
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    monkeypatch.setattr(srv.client, "post", post)
    return sent


async def test_option_aliases_are_read_as_their_options(call, monkeypatch):
    sent = _posted(monkeypatch)
    out = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="lnk", options={"under": "/Users/x"})
    assert sent[-1] == {"path": "/Users/x"} and out["options_read_as"] == ["under was read as path"]
    out = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="evtx",
                     options={"event_ids": [4624], "after": "2008-01-01"})
    assert sent[-1] == {"ids": [4624], "after": "2008-01-01"} and out["options_read_as"] == ["event_ids was read as ids"]
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="evtx", options={"ids": " 4624, 4625,1102"})
    assert sent[-1] == {"ids": [4624, 4625, 1102]}
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="evtx", options={"event_ids": "7045"})
    assert sent[-1] == {"ids": [7045]}
    plain = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="mail", options={"path": "/Users"})
    assert sent[-1] == {"path": "/Users"} and "options_read_as" not in plain
    for kind, options, error in (
            ("lnk", {"under": "/a", "path": "/b"}, "under is another name for path"),
            ("lnk", {"under": ["/a", "/b"]}, r"lnk under: one folder .*\(given a list\)"),
            ("evtx", {"event_ids": [1], "ids": [2]}, "event_ids is another name for ids"),
            ("evtx", {"ids": "4624;4625"}, "separated by commas"),
            ("evtx", {"ids": "99999999"}, "separated by commas"),
            ("journal", {"event_ids": [1]}, "journal does not take event_ids")):
        with pytest.raises(ToolFailed, match=error):
            await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind, options=options)
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="journal", options={"under": "/Users"})
    assert sent[-1] == {"under": "/Users"}  # journal's own under stays its own


def test_given_names_a_type_never_the_value():
    assert [srv._given(v) for v in (None, True, 3, 2.5, "x", [], {})] == [
        "null", "a boolean", "an integer", "a number", "a string", "a list", "an object"]
    assert srv._given([1, "secret"], lambda i: isinstance(i, int)) == "a list whose item 1 is a string"
    assert srv._given(["a", "b"], srv._is_str) == "a list"


@pytest.mark.parametrize("kind, options, given", [
    ("owner", {"offsets": [1, None]}, "a list whose item 1 is null"),
    ("owner", {"offsets": [1], "disk_offset": "yes"}, "a string"),
    ("owner", {"offsets": [1], "cluster": 1}, "an integer"),
    ("journal", {"ref": 1.5}, "a number"),
    ("journal", {"exclude": "SECRET"}, "a string"),
    ("journal", {"keep_unresolved": "SECRET"}, "a string"),
    ("journal", {"closes_only": 1}, "an integer"),
    ("diff", {"other_disk": 1, "other_volume": "0"}, "an integer"),
    ("diff", {"other_disk": "ntfs", "other_volume": "0", "under": ["SECRET"]}, "a list"),
    ("diff", {"other_disk": "ntfs", "other_volume": "0", "hash": "SECRET"}, "a string"),
    ("diff", {"other_disk": "ntfs", "other_volume": "0", "exclude": ["a", 2]}, "a list whose item 1 is an integer"),
    ("lnk", {"path": {"a": "SECRET"}}, "an object"),
    ("browser-history", {"kinds": "SECRET"}, "a string"),
    ("browser-history", {"after": 2008}, "an integer"),
    ("zipscan", {"path": 7}, "an integer"),
    ("zipscan", {"disk_offset": True, "length": 1}, "a boolean"),
    ("execution", {"sources": [None]}, "a list whose item 0 is null"),
    ("prefetch", {"files": "SECRET"}, "a string"),
    ("mail", {"bodies": "SECRET"}, "a string"),
    ("ext-deleted", {"hash": 0}, "an integer"),
    ("evtx", {"ids": [4624, "SECRET"]}, "a list whose item 1 is a string"),
    ("evtx", {"providers": "SECRET"}, "a string"),
    ("evtx", {"before": True}, "a boolean"),
    ("evtx", {"sort": 1}, "an integer"),
    ("check-times", {"also": "SECRET"}, "a string"),
])
async def test_option_type_errors_name_the_type_taken_and_the_type_given(call, kind, options, given):
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind, options=options)
    message = str(failed.value)
    assert message.endswith(f"(given {given})") and "SECRET" not in message


def test_where_null_cells_pass_only_exists_false():
    # Round 16: {"not": "x"} passed every null cell, so a not-filter on a column null in every row kept them all.
    test = srv.WhereTest.model_validate
    assert not srv._passes(None, test({"not": "x"})) and not srv._passes(None, test({"not_prefix": "x"}))
    assert srv._passes(None, test({"exists": False})) and not srv._passes(None, test({"exists": True}))
    assert srv._passes("", test({"exists": True})) and not srv._passes(0, test({"exists": False}))
    with pytest.raises(ValueError, match="give it alone"):
        test({"exists": False, "not": "x"})
    with pytest.raises(ValueError):
        test({"exists": 1})


PATHS = [{"n": 0, "path": "/Windows/System32/cmd.exe"}, {"n": 1, "path": "/Users/x/AppData/Local/Microsoft/Windows/a"},
         {"n": 2, "path": "/WINDOWS/notepad.exe"}, {"n": 3, "path": None}, {"n": 4}]


async def test_job_results_where_prefix_and_exists(call, monkeypatch):
    # Round 16: {"not": "/Windows/"} also dropped /Users/x/AppData/.../Windows/...
    _fake_job(monkeypatch, PATHS)
    assert await _where(call, {"path": {"prefix": "/windows/"}}) == [0, 2]  # ignoring case
    assert await _where(call, {"path": {"not_prefix": "/windows/"}}) == [1]  # null and absent cells: out
    assert await _where(call, {"path": {"not": "/windows/"}}) == []
    assert await _where(call, {"path": {"prefix": "/users/", "not": "system32"}}) == [1]
    assert await _where(call, {"path": {"exists": True}}) == [0, 1, 2]
    assert await _where(call, {"path": {"exists": False}}) == [3, 4]


def test_ls_and_find_fields_say_owner_comes_from_stat():
    import typing
    # cdexp 26779b6 (2026-11-12 adoptions): owner is read on ls and find rows where declared; stat on an older cdexp.
    text = typing.get_args(srv.Fields)[1].description
    assert "with an older cdexp it is null here and cdexp_stat gives it" in text and "ext-deleted-entries" in text


ELF = b"\x7fELF\x02\x01\x01" + b"\x00" * 9 + b"\x02\x00\x3e\x00" + b"\x00" * 3000 + b"GLIBC_2.2.5\x00" + b"\x00" * 3000
PE = b"MZ" + b"\x00" * 58 + b"\x80\x00\x00\x00" + b"\x00" * 64 + b"PE\x00\x00" + b"\x00" * 2000 + b"KERNEL32.dll\x00"


def test_an_executable_start_comes_back_as_strings():
    for data, name in ((ELF, "GLIBC_2.2.5"), (PE, "KERNEL32.dll")):
        out = srv._fit_bytes({}, data, "auto", 0, 4, start=True)
        assert out["encoding"] == "strings" and out["encoding_note"] == srv.EXECUTABLE_NOTE and name in str(out)
        assert srv._fit_bytes({}, data, "auto", 0, 4)["encoding"] == "base64"  # not a file's start
        assert srv._fit_bytes({}, data, "base64", 0, 4, start=True)["encoding"] == "base64"  # asked for
    other = bytes(range(256)) * 8
    assert srv._fit_bytes({}, other, "auto", 0, 4, start=True)["encoding"] == "base64"


def _downloads(monkeypatch, files: dict[str, bytes]) -> None:
    async def post(*segments, body=None):
        return {"ticket": body["path"], "expires_in": 60}

    async def chunks(segments, ticket, params=None, headers=None):  # cdexp's download, ranged with params
        data = files[ticket]
        if params:
            start = int(params["offset"])
            data = data[start:start + int(params["length"])] if "length" in params else data[start:]
        yield data

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)


async def test_read_file_and_read_files_give_an_executable_as_strings(call, monkeypatch):
    _downloads(monkeypatch, {"/bin/ls": ELF, "/a.exe": PE, "/inside": b"\x01" * 16 + ELF})
    whole = await call("cdexp_read_file", disk="ntfs", volume="0", path="/bin/ls")
    assert whole["encoding"] == "strings" and whole["encoding_note"] == srv.EXECUTABLE_NOTE
    later = await call("cdexp_read_file", disk="ntfs", volume="0", path="/inside", offset=16)
    assert later["encoding"] == "base64"  # an ELF header past a file's start says nothing of the file
    slack = await call("cdexp_read_file", disk="ntfs", volume="0", path="/bin/ls", variant="slack")
    assert slack["encoding"] == "base64"  # slack is not the file's start
    batch = await call("cdexp_read_files", disk="ntfs", volume="0", paths=["/bin/ls", "/a.exe"])
    assert [i["encoding"] for i in batch["items"]] == ["strings", "strings"]


async def test_read_files_gives_each_file_its_share_of_the_page(call, monkeypatch, texts):
    # Round 16: one 64 KB PDF pushed the other files out of the batch.
    noise = bytes(random.Random(16).getrandbits(8) for _ in range(65536))
    files = {f"/{c}.pdf": b"%PDF-1.4\n" + noise for c in "abc"}
    files.update({f"/{n}.txt": f"note {n}".encode() for n in range(5)})
    _downloads(monkeypatch, files)
    out = await call("cdexp_read_files", disk="ntfs", volume="0", paths=list(files), max_bytes_each=65536)
    assert out["not_read"] == [] and [i["path"] for i in out["items"]] == list(files)
    assert all("cut_to_fit" in i and i["data"] for i in out["items"][:3])
    assert [i["data"] for i in out["items"][3:]] == [f"note {n}" for n in range(5)]
    assert len(texts[-1].encode()) <= PAGE_BUDGET


async def test_registry_segments_name_a_key_holding_a_slash(call, monkeypatch):
    # Java's preferences write "Scan" as "/I/P/Scan": a key path splits that name, segments do not.
    disk = await _winreg(call)
    hive = "/Windows/System32/config/SYSTEM"
    one = await call("cdexp_registry", disk=disk, volume="0", hive=hive, segments=["ControlSet001", "Prefs", "/I/P/Scan"])
    assert one["values"][0]["data"] == "scan-1" and one["segments"] == ["ControlSet001", "Prefs", "/I/P/Scan"]
    for where in ({"key": "ControlSet001/Prefs"}, {"segments": ["ControlSet001", "Prefs"]}):
        out = await call("cdexp_registry", disk=disk, volume="0", hive=hive, subkey_values=True, **where)
        got = {s["name"]: [v["data"] for v in s.get("values", [])] for s in out["subkeys"]}
        assert got == {"/I/P/Scan": ["scan-1"], "Plain": ["plain-1"]}
        assert not any("values_error" in s for s in out["subkeys"])
    with pytest.raises(ToolFailed, match="key and segments both name the key"):
        await call("cdexp_registry", disk=disk, volume="0", hive=hive, key="ControlSet001", segments=["Prefs"])
    await _older(monkeypatch, srv.REG_SEGMENTS_FEATURE)
    with pytest.raises(ToolFailed, match="no registry-segments support.*ca96bd0"):
        await call("cdexp_registry", disk=disk, volume="0", hive=hive, segments=["ControlSet001"])
    old = await call("cdexp_registry", disk=disk, volume="0", hive=hive, key="ControlSet001/Prefs", subkey_values=True)
    slash = next(s for s in old["subkeys"] if s["name"] == "/I/P/Scan")
    assert slash["values_error"] == srv.REG_SUBKEY_NOTES["slash"] and "values" not in slash


async def test_text_logs_run_on_a_linux_root_and_need_their_feature(call, monkeypatch):
    # cdexp 1781389: syslog, auth.log and Apache lines in UTC, each syslog line's year with year_from.
    disk = await _linux(call)
    started = await call("cdexp_run_analysis", disk=disk, volume="0", kind="text-logs", wait_seconds=60)
    assert started["job"]["status"] == "done" and started["formats"] == ["csv", "json"]
    assert "year_from" in srv.ANALYSIS_HELP["text-logs"] and any("text-logs" in s for s in srv.TRIAGE_LINUX)
    for bad, why in (({"grep": ""}, "1 to 500 characters"), ({"grep": "x" * 501}, "1 to 500 characters"),
                     ({"grep": 3}, "1 to 500 characters"), ({"after": 1}, "ISO 8601"), ({"path": 3}, "a path")):
        with pytest.raises(ToolFailed, match=why):
            await call("cdexp_run_analysis", disk=disk, volume="0", kind="text-logs", options=bad)
    older = [f for f in await srv._features() or [] if f != "text-logs"]

    async def old():
        return older

    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="no text-logs support.*1781389"):
        await call("cdexp_run_analysis", disk=disk, volume="0", kind="text-logs")


async def test_read_files_says_how_a_stream_is_read(call, indexed_ntfs, expected):
    # round r1205, item 18: a path with ":stream" is not a stream
    name = expected["deleted"][0]
    batch = await call("cdexp_read_files", disk=indexed_ntfs, volume="0",
                       paths=[f"/big/{name}:Zone.Identifier", "/big/no-such-file.txt"])
    by_path = {item["path"]: item for item in batch["items"]}
    assert by_path[f"/big/{name}:Zone.Identifier"]["stream_note"] == srv.STREAM_IN_PATH_NOTE
    assert "stream_note" not in by_path["/big/no-such-file.txt"]


async def test_read_files_gives_no_stream_note_when_a_stream_is_given(call, indexed_ntfs, expected):
    name = expected["deleted"][0]
    batch = await call("cdexp_read_files", disk=indexed_ntfs, volume="0",
                       paths=[f"/big/{name}:x"], stream="Zone.Identifier")
    item = batch["items"][0]
    assert "error" in item and "stream_note" not in item
