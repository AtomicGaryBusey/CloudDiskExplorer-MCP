from __future__ import annotations

import base64

import pytest
from conftest import ToolFailed
from mcp import Client

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import api_path
from clouddiskexplorer_mcp.server import _ref

EXPECTED_TOOLS = {
    "cdexp_server_info", "cdexp_list_disks", "cdexp_disk_info", "cdexp_index_volume", "cdexp_ls", "cdexp_stat",
    "cdexp_find", "cdexp_read_file", "cdexp_run_analysis", "cdexp_list_jobs", "cdexp_job_status",
    "cdexp_cancel_job", "cdexp_job_results", "cdexp_job_result_text",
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

async def test_only_the_read_only_tools_are_offered():
    async with Client(srv.mcp) as client:
        tools = await client.list_tools()
    assert {t.name for t in tools.tools} == EXPECTED_TOOLS


async def test_disks_and_layout(call):
    disks = await call("cdexp_list_disks")
    assert {d["name"] for d in disks["disks"]} == {"chain", "floppy", "http", "ntfs"}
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
    live = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/big", include_deleted=False, limit=1000)
    assert all(not e["deleted"] for e in live["entries"]) and live["count"] < 295


async def test_find_sees_deleted_files(call, indexed_ntfs, expected):
    found = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="file-1??.txt", limit=5000)
    deleted = {e["name"] for e in found["entries"] if e["deleted"]}
    assert set(expected["deleted"]) <= deleted
    live = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="file-1??.txt", include_deleted=False)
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
    ("diff", "0", {"other_disk": "https://example.com/x.vhd", "other_volume": "0"}, "saved disk name"),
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


async def test_token_never_reaches_a_tool_result(call, cdexp_server, outputs, seen_tokens, indexed_ntfs):
    # Runs last in this file: by now `outputs` holds every result the other tests produced, under each
    # cdexp gui they ran against.
    await call("cdexp_server_info")
    assert len(outputs) > 20 and len(seen_tokens) >= 2
    assert not [o for o in outputs for token in seen_tokens if token in o]
    assert not [token for token in seen_tokens if token in repr(cdexp_server)]
