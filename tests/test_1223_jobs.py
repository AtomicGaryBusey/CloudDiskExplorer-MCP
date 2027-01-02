"""Hunt 4 (2026-12-23), runs, offers and unread jobs: which run covers another, cdexp's job IDs as text, the ext-deleted job
a find points at, a diff's sides, its hash estimate, runs of a disk that was closed, and options that are true or false."""
from __future__ import annotations

import http.server
import json
import re
import struct
import subprocess
import threading
import uuid
import zlib

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed, _gunzip

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_results_read", "_flag_checked", "_flag_failed", "_offers", "_job_offers"):
        monkeypatch.setattr(srv, name, {})


def _job(n, kind, disk="pc", volume="2"):
    """An analysis as cdexp's job list gives it: its ID is text (gui/jobs.py: Job(str(next(ids))))."""
    return {"id": str(n), "kind": "analysis", "analysis": kind, "status": "done", "disk": disk, "volume": volume,
            "result": {"rows": 4}}


def _superseded(kind, j_options, k_options, first=1, second=2) -> bool:
    srv._remember_run(f"1-{first}", "pc", "2", kind, j_options)
    srv._remember_run(f"1-{second}", "pc", "2", kind, k_options)
    srv._results_read[f"1-{second}"] = True
    unread, over = srv._unread_split([_job(first, kind), _job(second, kind)], 1)
    assert len(unread) + len(over) == 1
    return bool(over)


# -- 1 and 2: which run covers another; job IDs are text ----------------------------------------------------------------

OPTIONS = {**srv.ANALYSIS_OPTIONS, **srv.DISK_ANALYSES}  # a volume's kinds and the whole disk's

# Every option not in srv.COVERING_EXTRAS, reviewed against cdexp's gui/analysis.py and ops: each selects, changes what a
# row says, or reads another thing. A new option fails the test below until it is put here or there.
NOT_COVERING = {
    "check-volume": {"ram_slack", "integrity"}, "check-times": {"path", "only", "history", "also"},
    "journal": {"reason", "since", "until", "name", "ref", "under", "exclude", "rules", "summary", "closes_only",
                "lifecycles", "lifecycle_reason"},
    "logfile": {"record"}, "dedup": {"max_size"}, "mlog": set(), "index-slack": {"path", "all", "old_pages"},
    "timeline": {"deleted", "clock_corrected"}, "collect": {"targets", "deleted", "streams", "dry_run", "max_size"},
    "diff": {"other_disk", "other_volume", "only", "under", "exclude", "deleted", "hash", "noise", "root_a", "root_b",
             "folder_depth", "into_images", "hash_max_size",
             "hash_estimate", "hash_changed"},
    "mail-diff": {"other_disk", "other_volume", "path"}, "check-archive": {"path", "all"}, "fat-orphans": {"hash"},
    "udf-history": {"hash"}, "owner": {"offsets", "disk_offset", "cluster"}, "recycle-bin": {"path"},
    "evtx": {"path", "ids", "providers", "after", "before", "events", "ranges"},
    # another seed reads other chunks, so its findings do not stand for theirs
    "check-image": {"sample", "seed"}, "check-disk": set(), "pageranges": set(),
    "browser-history": {"path", "kinds", "after", "before", "no_ad_hosts"}, "lnk": {"path", "all"}, "jumplists": {"path"},
    "shellbags": {"path"}, "exif": {"path"}, "prefetch": {"path", "name", "list", "run_counts", "files_matching"},
    "execution": {"sources"}, "logins": {"path", "remote"}, "zipscan": {"path", "offset", "length", "disk_offset"},
    "mail": {"path", "message"},
    "ext-deleted": {"hash", "after", "before", "journal_volume", "name", "exclude", "earlier_files", "uid"},
    "ext-journal": {"journal_volume"},
    "text-logs": {"path", "grep", "after", "before", "collapse", "group", "no_kernel", "address"},
    "doc-meta": {"path", "by_content", "recovered", "preview"},
    "search-index": {"path", "stores", "grep", "text"}, "explorer": {"path"}, "sticky-notes": {"path"},
    "google-drive": {"path"}, "free-search": {"text", "hex", "ignore_case", "max_bytes"},
    "sqlite": {"path", "table", "state"}, "packages": set(), "pcap": {"path"},
    "hashset": {"sets", "path", "show", "deleted", "max_size"}, "clock-changes": set(),
    "f2fs-deleted": {"earlier", "hash"}, "reiserfs-deleted": {"hash"}, "burns": set(), "srum": {"path", "tables"},
    "tasks": set(), "tcc": set(), "biome": {"streams"}, "quarantine": {"all"}, "fsevents": {"path", "grep", "flags"},
    "persistence": {"all"}, "installs": {"files", "check"}, "recent": set(), "ds-store": {"under", "records"},
    "spotlight": {"deleted_only", "grep", "attributes"},
    "unified-log": {"path", "after", "before", "grep", "process", "subsystem", "kinds", "levels", "fast"},
    "xfs-deleted": {"no_hash"}, "xfs-log": {"no_hash", "log_volume"},
    "yara": {"rules", "name", "under", "exclude", "deleted", "max_size", "max_bytes", "timeout"},
    "grep": {"text", "hex", "regex", "ignore_case", "name", "under", "exclude", "deleted", "max_size", "max_bytes",
             "max_file_hits", "max_hits"},
    "launched": set(), "forte-agent": set(), "webapps": set(), "containers": set(), "ai-agents": set(), "ai-settings": set(), "linuxaudit": {"path", "kind", "records", "grep", "after", "before"}, "zfs-history": set(), "crypto-inventory": set(),
    "systemd-journal": {"path", "unit", "grep", "after", "before", "limit"},
    "ps-history": {"path"}, "nonzero-map": {"start", "min_run", "granularity", "max_runs", "live"}, "mft-search": set(),
}


def test_every_option_is_classified_once():
    covering = {(kind, option) for option, kinds in srv.COVERING_EXTRAS.items() for kind in kinds}
    not_covering = {(kind, option) for kind, options in NOT_COVERING.items() for option in options}
    offered = {(kind, option) for kind, options in OPTIONS.items() for option in options}
    assert not covering & not_covering
    assert covering | not_covering == offered
    assert set(NOT_COVERING) == set(OPTIONS)
    assert srv.DEFAULT_TRUE <= offered


@pytest.mark.parametrize("kind, option", sorted(
    (kind, option) for kind, options in NOT_COVERING.items() for option in options))
def test_an_option_not_known_to_cover_does_not(kind, option):
    # Any value but the default: a later read run with it never takes an unread run without it off the list.
    value = False if (kind, option) in srv.DEFAULT_TRUE else "x"
    assert not _superseded(kind, {}, {option: value})


@pytest.mark.parametrize("kind, option", sorted((k, o) for o, kinds in srv.COVERING_EXTRAS.items() for k in kinds))
def test_an_option_known_to_cover_does(kind, option):
    assert _superseded(kind, {}, {option: True})


@pytest.mark.parametrize("kind, j_options, k_options, superseded", [
    ("timeline", {}, {"deleted": False}, False),  # the finding: a narrow run hid the whole one
    ("timeline", {"deleted": False}, {}, True), ("timeline", {"deleted": True}, {}, True),
    ("timeline", {}, {"deleted": True}, True), ("timeline", {"deleted": False}, {"deleted": False}, True),
    ("timeline", {"deleted": False}, {"deleted": False, "fractions": True}, True),
    ("ext-deleted", {}, {"hash": False}, False), ("ext-deleted", {}, {"earlier_files": False}, False),
    ("logfile", {}, {"record": 0}, False), ("journal", {}, {"ref": 0}, False),  # 0 is a selection
    ("logfile", {"record": 0}, {"record": 0}, True), ("logfile", {"record": 0}, {}, False),
    ("diff", {}, {"hash": True}, False), ("diff", {}, {"hash": False, "deleted": False}, True),
    ("browser-history", {}, {"files": True}, False),  # an option of another kind's
    ("browser-history", {"kinds": ["search"]}, {"kinds": ["search"], "search_once": True}, False),
    ("browser-history", {"kinds": ["visit"]}, {"kinds": ["visit"], "search_once": True}, True),
    ("timeline", {"clock_corrected": False}, {}, True),
    ("evtx", {"providers": []}, {}, True),
    ("evtx", {}, {"providers": []}, True),
    ("evtx", {"providers": ["cdrom"], "free": False}, {}, True),  # an option left at nothing, and one where reads
])
def test_only_a_run_that_leaves_nothing_out_supersedes(kind, j_options, k_options, superseded):
    assert _superseded(kind, j_options, k_options) is superseded


@pytest.mark.parametrize("value, nothing", [(None, True), ("", True), ([], True), ({}, True), (False, True),
                                            (True, False), (0, False), ("x", False)])
def test_what_counts_as_an_option_left_at_nothing(value, nothing):
    assert srv._at_default("logfile", "record", value) is nothing


def test_a_wider_run_is_not_read_instead_where_it_left_something_out():
    offer = {"disk": "pc", "volume": "2", "kind": "evtx", "options": {"ids": [6005], "free": False}}
    whole, windowed = ("1-1", "pc", "2", "evtx", {}, "done"), ("1-2", "pc", "2", "evtx", {"events": ["a:1"]}, "done")
    assert srv._wider_run(offer, [windowed, whole])[0][0] == "1-1"
    assert srv._wider_run(offer, [windowed]) is None


def test_a_run_limited_by_a_default_is_named():
    call = {"disk": "pc", "volume": "2", "kind": "ext-deleted"}
    note = srv._narrower_note(call, [("pc", "2", "ext-deleted", {"hash": False, "earlier_files": True})], "")
    assert "limited by `hash` (by giving no hashes);" in note
    assert srv._narrower_note(call, [("pc", "2", "ext-deleted", {"hash": True})], "") is None


def test_job_ids_order_as_numbers():
    assert _superseded("evtx", {}, {}, first=9, second=10)
    assert sorted(["2-1", "1-10", "1-9"], key=srv._job_order) == ["1-9", "1-10", "2-1"]
    assert [srv._job_number({"id": i}) for i in ("7", 7, True, "x", "\u00b2", None)] == [7, 7, None, None, None, None]


def test_a_later_diff_is_named_by_number():
    sides = {"other_disk": "old", "other_volume": "2"}
    srv._remember_run("1-9", "pc", "2", "diff", sides)
    srv._remember_run("1-10", "pc", "2", "diff", {**sides, "deleted": True})
    srv._results_read["1-10"] = True
    listed = [_job(9, "diff"), _job(10, "diff")]
    assert srv._later_run(listed[0], "1-9", listed, 1) == {"later_run": ["1-10"]}
    srv._results_read["1-9"] = True
    assert srv._later_run(listed[1], "1-10", listed, 1) == {}


def test_hashes_across_jobs_lists_them_in_order(monkeypatch):
    kept = []
    monkeypatch.setattr(srv, "_keep_tool_flag", lambda key, flag: kept.append(key))
    for n in (9, 10):
        srv._remember_run(f"1-{n}", "pc", "2", "evtx", {})
    srv._note_hashes_across(["1-10", "1-9"], 1)
    assert kept == [("match_hashes", "1-9", "1-10")]


@pytest.mark.parametrize("k_options, kept", [({"deleted": False}, True), ({}, False)])
async def test_clear_jobs_keeps_an_unread_run_a_narrow_one_did_not_cover(call, k_options, kept):
    await call("cdexp_index_volume", disk="ntfs", volume="0", wait_seconds=30)
    ids = []
    for options in ({}, k_options):
        started = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="timeline", options=options,
                             wait_seconds=30)
        assert started["job"]["status"] == "done"
        ids.append(started["job"]["id"])
        srv._results_read.pop(started["job"]["id"], None)
    await call("cdexp_job_results", job_id=ids[1])
    jobs, _ = await srv.client.get("jobs")
    assert all(isinstance(j["id"], str) for j in jobs)  # cdexp's form, which the fakes here take
    unread, over = srv._unread_split(jobs, await srv.client.generation())
    assert (ids[0] in [j["job_id"] for j in unread]) is kept
    assert ([(j["job_id"], j["superseded_by"]) for j in over if j["job_id"] == ids[0]] == [tuple(ids)]) is not kept
    if kept:
        with pytest.raises(Exception, match="unread|not read|nothing has read"):
            await call("cdexp_clear_jobs")


# -- 3: only a whole ext-deleted job is pointed at ----------------------------------------------------------------------

SHARED = {"path": "/tmp/a.s", "deleted": True, "ref": 7,
          "ext_recovery": {"inode": 7, "inode_names": 2, "inode_fields": {"size": 0}}}
FILTERS = [{"name": ["*.jpg"]}, {"exclude": ["/x*"]}, {"after": "2030-01-01T00:00:00Z"}, {"before": "2001-01-01T00:00:00Z"},
           {"uid": [0]}, {"uid": 0}, {"earlier_files": False}]
WHOLE = [{}, {"hash": False}, {"journal_volume": "3"}, {"name": [], "earlier_files": True}]


def _ext_runs(monkeypatch, *runs):
    for n, (options, _) in enumerate(runs, 1):
        srv._remember_run(f"1-{n}", "ntfs", "0", "ext-deleted", options)

    async def known():
        return [(f"1-{n}", "ntfs", "0", "ext-deleted", options, status) for n, (options, status) in enumerate(runs, 1)]

    async def rows(*_a, **_k):
        return []

    monkeypatch.setattr(srv, "_runs_known", known)
    monkeypatch.setattr(srv, "_joined_rows", rows)


async def _find_deleted(call, monkeypatch):
    async def select(*_a, **_k):
        return [], False, True

    async def fs_type(*_a, **_k):
        return "ext"

    async def unread(*_a, **_k):
        return False

    async def features():
        return ["ext-deleted"]

    for name, fn in [("_select", select), ("_fs_type", fs_type), ("_not_read", unread), ("_features", features)]:
        monkeypatch.setattr(srv, name, fn)
    return await call("cdexp_find", disk="ntfs", volume="0", pattern="secret*.doc", deleted="only")


@pytest.mark.parametrize("options", FILTERS)
async def test_a_filtered_ext_deleted_job_is_no_place_to_look(call, monkeypatch, options):
    _ext_runs(monkeypatch, (options, "done"))
    ls = await srv._ext_slack_pointer("ntfs", "0", "/tmp", [SHARED])
    assert "read_instead" not in ls and ls["ext_deleted_call"]["arguments"]["options"] == {}
    find = await _find_deleted(call, monkeypatch)
    assert "read_instead" not in find and find["ext_deleted_call"]["arguments"]["options"] == {}


@pytest.mark.parametrize("options", WHOLE)
async def test_a_whole_ext_deleted_job_is_pointed_at_past_a_later_filtered_one(call, monkeypatch, options):
    _ext_runs(monkeypatch, (options, "done"), ({"name": ["*.jpg"]}, "done"))
    ls = await srv._ext_slack_pointer("ntfs", "0", "/tmp", [SHARED])
    assert ls["read_instead"]["arguments"]["job_id"] == "1-1" and "ext_deleted_call" not in ls
    find = await _find_deleted(call, monkeypatch)
    assert find["read_instead"]["arguments"]["job_id"] == "1-1" and "ext_deleted_call" not in find


async def test_the_names_listed_before_wait_for_a_whole_job(monkeypatch):
    kept = {(srv.client.server.generation, "ntfs", "0", "ext-deleted"): [7]}
    monkeypatch.setattr(srv, "_listed_deleted", kept)

    async def joined(job_id, _rows):
        return {"ext_deleted_rows": {"7": [{}]}, "ext_deleted_rows_note": "n"}

    monkeypatch.setattr(srv, "_ext_slack_joined", joined)
    srv._remember_run("1-1", "ntfs", "0", "ext-deleted", {"name": ["*.jpg"]})
    srv._remember_run("1-2", "ntfs", "0", "ext-deleted", {})
    job = {"analysis": "ext-deleted", "status": "done", "disk": "ntfs", "volume": "0"}
    assert await srv._listed_join({**job, "id": "1-1"}) == {} and kept
    assert "ext_deleted_rows" in await srv._listed_join({**job, "id": "1-2"}) and not kept


# -- 4: a diff's sides follow its rows ----------------------------------------------------------------------------------

def _e01(path, data, when):
    """data as an uncompressed E01 whose header says it was acquired at `when` (Unix seconds)."""
    def adler(b):
        return struct.pack("<I", zlib.adler32(b))

    chunk = 32768
    data += bytes(-len(data) % 512)
    count = -(-len(data) // chunk)
    out = bytearray(b"EVF\x09\x0d\x0a\xff\x00" + struct.pack("<BHH", 1, 1, 0))

    def section(kind, body, last=False):
        at, size = len(out), 76 + len(body)
        head = kind.encode().ljust(16, b"\0") + struct.pack("<QQ", at if last else at + size, 0 if last else size) + bytes(40)
        out.extend(head + adler(head) + body)

    text = f"1\r\nmain\r\nc\tn\ta\te\tt\tm\tu\tp\r\n1\t1\tx\ty\tz\t{when}\t{when}\t0\r\n\r\n"
    section("header2", zlib.compress(b"\xff\xfe" + text.encode("utf-16-le")))
    volume = bytearray(1048)
    volume[0] = volume[36] = 1
    struct.pack_into("<IIIQ", volume, 4, count, 64, 512, len(data) // 512)
    volume[64:80] = uuid.uuid4().bytes
    section("volume", bytes(volume) + adler(bytes(volume)))
    offsets, body, base = [], bytearray(), len(out) + 76
    for i in range(count):
        part = data[i * chunk:(i + 1) * chunk].ljust(chunk, b"\0")
        offsets.append(base + len(body))
        body += part + adler(part)
    section("sectors", bytes(body))
    head = struct.pack("<IIQI", count, 0, 0, 0)
    table = b"".join(struct.pack("<I", o) for o in offsets)
    for kind in ("table", "table2"):
        section(kind, head + adler(head) + table + adler(table))
    section("done", b"", True)
    path.write_bytes(out)


@pytest.fixture(scope="module")
def dated(cdexp_env, tmp_path_factory):
    """enew, acquired later, has README.TXT; eold, acquired earlier, has it deleted."""
    work = tmp_path_factory.mktemp("dated")
    data = _gunzip("floppy-1440.img.gz", work).read_bytes()
    gone = bytearray(data)
    gone[data.index(b"README  TXT")] = 0xE5
    _e01(work / "enew.E01", data, 1700000000)
    _e01(work / "eold.E01", bytes(gone), 1500000000)
    for name in ("enew", "eold"):
        subprocess.run([str(CDEXP), "add", name, str(work / f"{name}.E01")], env=cdexp_env, check=True)
    yield
    for name in ("enew", "eold"):  # other files' tests count the saved disks
        subprocess.run([str(CDEXP), "remove", name], env=cdexp_env, check=True)


@pytest.mark.parametrize("disk, other, older_first, a, swapped", [
    ("enew", "eold", True, "eold", True), ("eold", "enew", True, "eold", False), ("enew", "eold", False, "enew", False)])
async def test_a_diffs_sides_are_its_rows_sides(dated, call, monkeypatch, disk, other, older_first, a, swapped):
    for name in ("enew", "eold"):
        await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=60)
    monkeypatch.setitem(srv._incomplete, ("enew", "0"), {"index_job": "1-1", "unreadable_dirs": 3, "paths": []})
    out = await call("cdexp_run_analysis", disk=disk, volume="0", kind="diff", wait_seconds=60,
                     options={"other_disk": other, "other_volume": "0", "older_first": older_first})
    b = "enew" if a == "eold" else "eold"
    page = await call("cdexp_job_results", job_id=out["job"]["id"])
    assert page["summary"]["sides_order"]["swapped"] is swapped
    assert [(r["change"], r["path"]) for r in page["rows"]] == [("added" if a == "eold" else "removed", "/README.TXT")]
    sides = out["sides"]  # README.TXT is in enew, not in eold
    assert (sides["a"], sides["b"]) == (f"{a} / 0", f"{b} / 0")
    assert f"added (+): in {b} / 0 but not in {a} / 0; removed (-): in {a} / 0 but not in {b} / 0" in sides["meaning"]
    assert ("older_first swapped them" in sides["meaning"]) is swapped
    assert ("the disk argument" in sides["meaning"]) is not swapped
    assert list(out["index_warning"]) == ["a" if a == "enew" else "b"]


@pytest.mark.parametrize("job, page, swapped", [
    ({"id": "1-1", "status": "running"}, {"summary": {"sides_order": {"swapped": True}}}, None),
    ({"id": "1-1", "status": "done"}, {"summary": {"sides_order": {"swapped": True}}}, True),
    ({"id": "1-1", "status": "done"}, {"summary": {"sides_order": {"swapped": False}}}, False),
    ({"id": "1-1", "status": "done"}, {"summary": {"sides_order": {"swapped": "yes"}}}, None),
    ({"id": "1-1", "status": "done"}, {"summary": {}}, None), ({"id": "1-1", "status": "done"}, None, None),
    (None, {}, None)])
async def test_whether_the_sides_were_swapped(monkeypatch, job, page, swapped):
    async def get(*_segments, params=None):
        return page, {}

    async def number(_job_id):
        return "1"

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_job_in", number)
    assert await srv._diff_swapped(job) is swapped


async def test_sides_not_known_yet_name_no_a_or_b(dated, call, monkeypatch):
    for name in ("enew", "eold"):
        await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=60)
    monkeypatch.setitem(srv._incomplete, ("enew", "0"), {"index_job": "1-1", "unreadable_dirs": 3, "paths": []})

    async def unknown(_job):
        return None

    monkeypatch.setattr(srv, "_diff_swapped", unknown)
    out = await call("cdexp_run_analysis", disk="enew", volume="0", kind="diff", wait_seconds=60,
                     options={"other_disk": "eold", "other_volume": "0", "older_first": "likely"})
    assert out["sides"] == {"meaning": srv.SIDES_UNDECIDED.format(first="enew / 0", second="eold / 0")}
    assert list(out["index_warning"]) == ["enew / 0"]


# -- 5: a hashed diff's estimate is an upper bound -----------------------------------------------------------------------

GIB = 1 << 30
HASHED = {"hash": True, "other_disk": "b", "other_volume": "1"}


def _gate(monkeypatch, whole, total, largest, off=0, root="/", short=False, images=None):
    async def size(_d, _v):
        return whole

    async def compared_from(_d, _v, _g=None):
        return root

    async def declared(feature):
        return feature in (srv.DIFF_ROOT_BYTES, srv.DIFF_HASH_MAX_FEATURE) \
            or (images is not None and feature == srv.DIFF_ROOT_IMAGES)

    async def answer(_d, _v, _g, _r):
        return {"root": root, "bytes": total, "largest": [{"path": p, "size": n} for p, n in largest]}

    async def is_short(_a):
        return short

    async def place(_d):
        return "remote"

    async def excluded(*_a, **_k):
        return off

    async def sized(*_a, **_k):
        return (1, images, 0)

    for name, fn in [("_volume_size", size), ("_tm_root", compared_from), ("_declared", declared),
                     ("_root_answer", answer), ("_root_short", is_short), ("_disk_place", place),
                     ("_excluded_bytes", excluded), ("_images_sized", sized), ("_pace", lambda *_a: None)]:
        monkeypatch.setattr(srv, name, fn)


def _come_to(text):
    a, b = re.search(r"come to (\d+) and (\d+) bytes", text).groups()
    assert a == b
    return int(a)


@pytest.mark.parametrize("path, exclude, root", [("/VMs/a.vmdk", "/vms/*", "/"), ("/B/VMs/a.vmdk", "/VMs/*", "/B"),
                                                 ("/B/VMs/a.vmdk", "/VMs/*", "/B/")])
async def test_an_excluded_file_over_the_cap_is_taken_off_once(monkeypatch, path, exclude, root):
    _gate(monkeypatch, 40 * GIB, 20 * GIB, [(path, 8 * GIB)], off=8 * GIB, root=root)
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "exclude": [exclude], "hash_max_size": GIB})
    assert _come_to(text) == 12 * GIB
    assert '"path"' not in text  # and it is not named again as a file to leave out
    assert '"path"' not in await srv._diff_hash_refusal("a", "1", {**HASHED, "exclude": [exclude]})
    # a file the excludes do not match is still taken off for its size
    _gate(monkeypatch, 40 * GIB, 20 * GIB, [(path, 8 * GIB)], root=root)
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "exclude": ["/other/*"], "hash_max_size": GIB})
    assert _come_to(text) == 12 * GIB


async def test_one_file_under_many_names_comes_off_the_sum_of_names(monkeypatch):
    # 30 GiB volume: a 5 GiB file under 5 names and 20 GiB of small files; by name 45 GiB, which is counted.
    links = [(f"/snap/{i}/db", 5 * GIB) for i in range(5)]
    _gate(monkeypatch, 30 * GIB, 45 * GIB, links)
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "hash_max_size": GIB})
    assert _come_to(text) == 20 * GIB
    assert "is more than the volume holds" not in text and '"path"' not in text
    _gate(monkeypatch, 30 * GIB, 65 * GIB, links)  # 40 GiB of other names
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "hash_max_size": GIB})
    assert _come_to(text) == 40 * GIB
    text = await srv._diff_hash_refusal("a", "1", HASHED)
    assert _come_to(text) == 65 * GIB and "is more than the volume holds" in text


async def test_a_side_sized_by_its_volume_has_nothing_taken_off(monkeypatch):
    _gate(monkeypatch, 30 * GIB, 45 * GIB, [("/db", 25 * GIB)], short=True)
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "hash_max_size": GIB})
    assert _come_to(text) == 30 * GIB
    text = await srv._diff_hash_refusal("a", "1", HASHED)
    assert text.count("come to about 60.0 GiB") == 1 and "): about 60.0 GiB" in text  # the words for exclude and the cap


async def test_the_words_for_the_largest_files_use_the_sum_of_names(monkeypatch):
    links = [(f"/snap/{i}/db", 9 * GIB) for i in range(4)]
    _gate(monkeypatch, 30 * GIB, 40 * GIB, links)
    text = await srv._diff_hash_refusal("a", "1", HASHED)
    assert _come_to(text) == 40 * GIB
    assert "come to about 8.0 GiB" in text and "): about 8.0 GiB" in text  # 40 - 36 a side


async def test_the_words_for_the_files_under_the_cap_start_from_what_it_left(monkeypatch):
    _gate(monkeypatch, 60 * GIB, 40 * GIB, [("/big", 12 * GIB), ("/less", 8 * GIB)])
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "hash_max_size": 10 * GIB})
    assert _come_to(text) == 28 * GIB and "come to about 40.0 GiB" in text  # 40 - 12 - 8 a side
    assert '"/less"' in text and '"/big"' not in text


async def test_images_contents_stay_counted_beside_the_cap(monkeypatch):
    _gate(monkeypatch, 40 * GIB, 20 * GIB, [("/vm.vhd", 8 * GIB), ("/x", 6 * GIB)], images=30 * GIB)
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "into_images": True, "hash_max_size": 7 * GIB})
    assert _come_to(text) == 42 * GIB
    _gate(monkeypatch, 40 * GIB, 20 * GIB, [("/vm.vhd", 11 * GIB)], images=30 * GIB)
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "into_images": True})
    assert "come to about 78.0 GiB" in text


# -- 6: a disk's name given to another image -----------------------------------------------------------------------------

IMAGES: dict[str, bytes] = {}


class _Images(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self._answer(False)

    def do_GET(self):
        self._answer(True)

    def _answer(self, body):
        data = IMAGES[self.path]
        asked = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
        first, last = (int(asked[1]), min(int(asked[2] or len(data) - 1), len(data) - 1)) if asked else (0, len(data) - 1)
        self.send_response(206 if asked else 200)
        self.send_header("Content-Length", str(last - first + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", '"x"')
        if asked:
            self.send_header("Content-Range", f"bytes {first}-{last}/{len(data)}")
        self.end_headers()
        if body:
            self.wfile.write(data[first:last + 1])


async def test_a_reused_name_has_none_of_the_closed_disks_runs(call, monkeypatch, tmp_path):
    IMAGES["/one.img"] = _gunzip("floppy-1440.img.gz", tmp_path).read_bytes()
    IMAGES["/two.img"] = IMAGES["/one.img"].replace(b"README  TXT", b"\xe5EADME  TXT")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Images)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    at = "/one.img"

    async def secret(*_a):
        return f"http://127.0.0.1:{server.server_port}{at}"

    monkeypatch.setenv(srv.vault.PREFIX_ENV, "op://Agents/")

    async def opened():
        await call("cdexp_open_secret_disk", disk="s1", secret_ref="op://Agents/x/y", purpose="test")
        await call("cdexp_index_volume", disk="s1", volume="0", wait_seconds=60)

    monkeypatch.setattr(srv, "_approved_secret", secret)
    offer = {"disk": "s1", "volume": "0", "kind": "fat-orphans", "options": {}}
    try:
        await opened()
        first = (await call("cdexp_run_analysis", disk="s1", volume="0", kind="fat-orphans", wait_seconds=60))["job"]["id"]
        elsewhere = (await call("cdexp_run_analysis", disk="s1", volume="0", kind="timeline", wait_seconds=60))["job"]["id"]
        srv._runs.pop(elsewhere)  # as a job this server did not start
        assert srv._run_covers(offer, await srv._runs_known())
        mapped = (await call("cdexp_run_analysis", disk="s1", volume="0", kind="nonzero-map", wait_seconds=60))["job"]["id"]
        for tool in ("cdexp_job_results", "cdexp_job_status"):
            assert "read_first" in json.dumps(await call(tool, job_id=mapped))
        await call("cdexp_close_inner", disk="s1")
        at = "/two.img"
        await opened()
        known = await srv._runs_known()
        assert not [run for run in known if run[1] == "s1"] and not srv._run_covers(offer, known)
        assert {first, elsewhere} <= srv._closed_jobs
        assert "rows" in await call("cdexp_job_results", job_id=first)  # its rows can still be read
        for tool in ("cdexp_job_results", "cdexp_job_status"):  # but no call reads them on the name
            assert "read_first" not in json.dumps(await call(tool, job_id=mapped))
        again = await call("cdexp_run_analysis", disk="s1", volume="0", kind="fat-orphans", wait_seconds=60)
        assert [run[0] for run in await srv._runs_known() if run[1] == "s1"] == [again["job"]["id"]]
    finally:
        if "s1" in srv._secret_disks:  # other files list the open disks
            await call("cdexp_close_inner", disk="s1")
        server.shutdown()


def test_retired_runs_keep_to_their_own_opening():
    srv._remember_run("1-1", "s1", "0", "timeline", {})
    srv._remember_run("1-2", "s1", "0", "timeline", {})
    srv._remember_run("1-3", "pc", "0", "diff", {"other_disk": "s1", "other_volume": "0"})
    srv._remember_run("1-4", "pc", "0", "check-times", {"also": ["s1:0", "s1", "s10"]})
    srv._remember_run("1-5", "pc", "0", "timeline", {"other_disk": "x"})
    srv._retire_runs("s1", [_job(8, "lnk", disk="s1"), _job(9, "lnk"), "x"], 1)
    assert srv._closed_jobs == {"1-1", "1-2", "1-3", "1-4", "1-8"}
    closed = srv._runs["1-1"][0]
    assert closed != "s1" and "\0" in closed and srv._runs["1-2"][0] == closed
    assert srv._runs["1-3"][0] == "pc" and srv._runs["1-3"][3]["other_disk"] == closed
    assert srv._runs["1-4"][3]["also"] == [closed + ":0", closed, "s10"] and srv._runs["1-5"][0] == "pc"
    assert list(srv._runs) == ["1-1", "1-2", "1-3", "1-4", "1-5"]
    srv._remember_run("1-6", "s1", "0", "timeline", {})
    srv._retire_runs("s1")
    assert srv._runs["1-6"][0] not in ("s1", closed) and srv._runs["1-1"][0] == closed
    # Runs of one opening still supersede each other; another opening's run does not.
    srv._results_read["1-6"] = True
    listed = [_job(n, "timeline", disk="s1", volume="0") for n in (1, 2, 6)]
    assert srv._unread_split(listed, 1)[1] == []
    srv._results_read["1-2"] = True
    assert [j["superseded_by"] for j in srv._unread_split(listed, 1)[1]] == ["1-2"]
    srv._forget_jobs({"1-1", "1-8"})
    assert srv._closed_jobs == {"1-2", "1-3", "1-4", "1-6"}


def test_retiring_drops_the_offers_that_name_the_disk(monkeypatch):
    def offer(disk, **options):
        arguments = {"disk": disk, "volume": "0", "kind": "diff", "options": options}
        srv._offers[("1", srv._offer_key(arguments))] = arguments

    offer("s1")
    offer("pc", other_disk="s1")
    offer("pc", other_disk="x")
    monkeypatch.setattr(srv, "_offer_files", {("s1", "0", "pcap"): {}, ("pc", "0", "pcap"): {}})
    monkeypatch.setattr(srv, "_burn_seen", {("s1", "0"): True, ("pc", "0"): True})
    srv._retire_runs("s1")
    assert [(o["disk"], o["options"]) for o in srv._offers.values()] == [("pc", {"other_disk": "x"})]
    assert list(srv._offer_files) == [("pc", "0", "pcap")] and list(srv._burn_seen) == [("pc", "0")]


async def test_a_job_listed_for_a_closed_disk_is_no_known_run(monkeypatch):
    async def generation():
        return 1

    async def get(*_segments, params=None):
        return [_job(1, "lnk", disk="s1"), _job(2, "lnk", disk="s1")], {}

    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv.client, "get", get)
    srv._closed_jobs.add("1-1")
    assert [run[0] for run in await srv._runs_known()] == ["1-2"]


async def test_clearing_a_closed_disks_job_keeps_the_new_disks_offer(monkeypatch):
    """A job started elsewhere (its options unknown) on the closed disk does not take the new disk's offer away."""
    seen = []

    async def generation():
        return 1

    async def get(*_segments, params=None):
        return [_job(1, "lnk", disk="s1"), _job(2, "lnk", disk="s1")], {}

    async def request(*_a, **_k):
        return [], {}

    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "request", request)
    monkeypatch.setattr(srv, "_forget_offers_covered", lambda _g, known: seen.extend(run[0] for run in known))
    srv._closed_jobs.add("1-1")
    await srv.cdexp_clear_jobs(even_unread=True)
    assert seen == ["1-2"]


COPIES = [{"same_as": "/a", "search_terms": "x", "message": "m", "earlier_file": True, "inode": 1}] * 40


@pytest.mark.parametrize("kind, build, key", [
    ("text-logs", lambda: srv._collapse_call("1-1", COPIES), "group_call"),
    ("ext-deleted", lambda: srv._earlier_files_call("1-1", COPIES), "earlier_files_call"),
    ("browser-history", lambda: srv._visits_once_call("1-1", COPIES), "visits_once_call"),
    ("browser-history", lambda: srv._search_once_call("1-1", COPIES, {"search_terms"}), "search_once_call"),
    ("diff", lambda: srv._diff_rerun("1-1", "diff", {"sides_order": {"older": "B"}}), "older_first_call"),
])
async def test_a_closed_disks_job_offers_no_run_again(monkeypatch, kind, build, key):
    async def declared(_feature):
        return True

    monkeypatch.setattr(srv, "_declared", declared)
    srv._remember_run("1-1", "s1", "0", kind, {})
    assert key in await build()
    srv._retire_runs("s1")
    assert key not in await build()


async def test_a_closed_disks_mail_and_journal_jobs_offer_none(monkeypatch):
    async def features():
        return ["mail-message"]

    monkeypatch.setattr(srv, "_features", features)
    options = {"lifecycles": True, "under": "/Users"}
    monkeypatch.setattr(srv, "_job_options", {"1-2": options})
    srv._remember_run("1-1", "s1", "0", "mail", {})
    srv._remember_run("1-2", "s1", "0", "journal", options)
    assert await srv._bodies_ready("1-1") and "without_under_call" in srv._journal_under("journal", "1-2")
    srv._retire_runs("s1")
    assert await srv._bodies_ready("1-1") is None and "without_under_call" not in srv._journal_under("journal", "1-2")


async def test_a_closed_disks_rows_offer_nothing_on_the_name(monkeypatch):
    asked = []

    async def offer_on(*args):
        asked.append(args)
        return {}

    async def features():
        asked.append("features")
        return []

    monkeypatch.setattr(srv, "_offer_on", offer_on)
    monkeypatch.setattr(srv, "_features", features)
    monkeypatch.setattr(srv, "_burn_seen", {("s1", "0"): True})
    monkeypatch.setattr(srv, "_job_options", {"1-1": {"under": "/x"}})
    wanted = [(["evtx-read"], set(), None, {})]
    await srv._next_calls([], "s1", "0", "lnk", job_id="1-1", wanted=wanted)
    await srv._journal_burn_again("1-1", "s1", "0", {})
    assert asked and asked[-1] == ("s1", "0", "journal-burn")
    asked.clear()
    srv._closed_jobs.add("1-1")
    assert await srv._next_calls([], "s1", "0", "lnk", job_id="1-1", wanted=wanted) == {}
    await srv._journal_burn_again("1-1", "s1", "0", {})
    assert asked == []


async def test_a_closed_disks_map_is_not_compared_with_the_new_disks_jobs(monkeypatch):
    asked = []

    async def known():
        asked.append(1)
        return []

    monkeypatch.setattr(srv, "_runs_known", known)
    job = {"id": "1-1", "disk": "s1", "volume": "0"}
    await srv._not_recovered(job, {})
    assert asked == [1]
    srv._closed_jobs.add("1-1")
    assert await srv._not_recovered(job, {}) == {} and asked == [1]


async def test_a_search_index_that_failed_on_the_closed_disk_is_offered_on_the_new_one(monkeypatch):
    async def generation():
        return 1

    async def get(*_segments, params=None):
        return [{**_job(1, "search-index", disk="s1", volume="0"), "status": "error"}], {}

    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv.client, "get", get)
    srv._remember_run("1-1", "s1", "0", "search-index", {})
    call = {"disk": "s1", "volume": "0", "kind": "search-index", "options": {}}
    assert await srv._not_worth_offering(call) is True
    srv._retire_runs("s1")
    assert await srv._not_worth_offering(call) is False


@pytest.mark.parametrize("name, secret, retired", [("s1", True, True), ("s1", False, True),
                                                   ("inner-0123456789ab", False, False),
                                                   ("inner-0123456789ab", True, True)])
async def test_closing_retires_all_but_an_inner_image(call, monkeypatch, name, secret, retired):
    """An inner image's name comes from its source: opened again it is the same disk, and its runs stand."""
    order = []

    async def get(*segments, params=None):
        if segments == ("jobs",):
            order.append("jobs")
            raise srv.CdexpApiError(500, "x", "x")  # the runs this server started are known without the list
        return [{"name": name, "transient": True}], {}

    async def request(*_a, **_k):
        order.append("DELETE")
        return {}, {}

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "request", request)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_secret_disks", {name: "op://Agents/x/y"} if secret else {})
    srv._remember_run("1-1", name, "0", "timeline", {})
    await call("cdexp_close_inner", disk=name)
    assert ("1-1" in srv._closed_jobs) is retired and order == (["jobs", "DELETE"] if retired else ["DELETE"])


# -- 7: an option that is true or false takes nothing else ---------------------------------------------------------------

# Options here with a name that cdexp reads as true or false for some kind, and that are something else for this one.
NOT_BOOLEAN = {("yara", "deleted"), ("grep", "deleted"), ("installs", "files"), ("biome", "streams"), ("grep", "text"),
               ("zipscan", "disk_offset"), ("free-search", "text"), ("collect", "dry_run"), ("diff", "older_first")}


def test_every_boolean_option_is_checked():
    source = (CDEXP_SRC / "src" / "cdexp" / "gui" / "analysis.py")
    source = (source if source.is_file() else CDEXP_SRC / "cdexp" / "gui" / "analysis.py").read_text()
    read = set(re.findall(r'(?:bool\(|not )body\.get\("(\w+)"', source)) \
        | set(re.findall(r'body\.get\("(\w+)"(?:, (?:True|False))?\) is (?:True|False)', source)) \
        | set(re.findall(r'isinstance\(body\.get\("(\w+)", (?:True|False)\), bool\)', source))
    assert {"summary", "all", "old_pages", "streams", "hash", "ignore_case"} <= read
    offered = {(kind, option) for kind, options in OPTIONS.items() for option in options}
    checked = {(kind, option) for kind, options in srv.BOOLEAN_OPTIONS.items() for option in options}
    assert {(kind, option) for kind, option in offered if option in read} - NOT_BOOLEAN <= checked
    assert checked <= offered and not checked & NOT_BOOLEAN and srv.DEFAULT_TRUE <= checked


@pytest.mark.parametrize("kind, option", sorted((k, o) for k, options in srv.BOOLEAN_OPTIONS.items() for o in options))
def test_a_boolean_option_takes_true_or_false_alone(kind, option):
    for value in ("false", "true", 0, 1, None, []):
        with pytest.raises(srv.ToolError, match=f"^{kind} {option}: true or false.*\\(given "):
            srv._check_options(kind, {option: value}, set())
    for value in (True, False):
        srv._check_booleans(kind, {option: value})


@pytest.mark.parametrize("kind, option, said", [("check-archive", "all", "do not check out"),
                                                ("doc-meta", "recovered", "not a job ID")])
def test_a_boolean_option_that_can_be_misread_says_more(kind, option, said):
    with pytest.raises(srv.ToolError, match=said):
        srv._check_booleans(kind, {option: "x"})


@pytest.mark.parametrize("kind, options", [("journal", {"summary": "false"}), ("index-slack", {"all": "false"})])
async def test_false_as_text_never_reaches_cdexp(call, kind, options):
    with pytest.raises(ToolFailed, match="true or false"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind, options=options)
