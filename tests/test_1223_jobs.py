"""Hunt 4 (2026-12-23), runs, offers and unread jobs: which run covers another, cdexp's job IDs as text, the ext-deleted job
a find points at, a diff's sides, its hash estimate, runs of a disk that was closed, and options that are true or false."""
from __future__ import annotations

import re
import struct
import subprocess
import uuid
import zlib

import pytest
from conftest import CDEXP, _gunzip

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

# Every option not in srv.COVERING_EXTRAS, reviewed against cdexp's gui/analysis.py and ops: each selects, changes what a
# row says, or reads another thing. A new option fails the test below until it is put here or there.
NOT_COVERING = {
    "check-volume": {"ram_slack", "integrity"}, "check-times": {"path", "only", "history", "also"},
    "journal": {"reason", "since", "until", "name", "ref", "under", "exclude", "rules", "summary", "closes_only",
                "lifecycles", "lifecycle_reason"},
    "logfile": {"record"}, "dedup": {"max_size"}, "mlog": set(), "index-slack": {"path", "all", "old_pages"},
    "timeline": {"deleted", "clock_corrected"}, "collect": {"targets", "deleted", "streams", "dry_run", "max_size"},
    "diff": {"other_disk", "other_volume", "only", "under", "exclude", "deleted", "hash", "noise", "root_a", "root_b",
             "folder_depth", "into_images", "hash_max_size"},
    "mail-diff": {"other_disk", "other_volume", "path"}, "check-archive": {"path", "all"}, "fat-orphans": {"hash"},
    "udf-history": {"hash"}, "owner": {"offsets", "disk_offset", "cluster"}, "recycle-bin": {"path"},
    "evtx": {"path", "ids", "providers", "after", "before", "events"},
    "browser-history": {"path", "kinds", "after", "before"}, "lnk": {"path", "all"}, "jumplists": {"path"},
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
    "launched": set(), "forte-agent": set(), "webapps": set(), "zfs-history": set(), "crypto-inventory": set(),
    "ps-history": {"path"}, "nonzero-map": {"start", "min_run", "granularity", "max_runs", "live"},
}


def test_every_option_is_classified_once():
    covering = {(kind, option) for option, kinds in srv.COVERING_EXTRAS.items() for kind in kinds}
    not_covering = {(kind, option) for kind, options in NOT_COVERING.items() for option in options}
    offered = {(kind, option) for kind, options in srv.ANALYSIS_OPTIONS.items() for option in options}
    assert not covering & not_covering
    assert covering | not_covering == offered
    assert set(NOT_COVERING) == set(srv.ANALYSIS_OPTIONS)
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
    # 30 GiB volume: a 5 GiB file under 5 names and 20 GiB of small files; by name 45 GiB, cut to the volume's 30.
    links = [(f"/snap/{i}/db", 5 * GIB) for i in range(5)]
    _gate(monkeypatch, 30 * GIB, 45 * GIB, links)
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "hash_max_size": GIB})
    assert _come_to(text) == 20 * GIB
    assert "is more than the volume holds" not in text and '"path"' not in text
    _gate(monkeypatch, 30 * GIB, 65 * GIB, links)  # 40 GiB of other names: still more than the volume holds
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "hash_max_size": GIB})
    assert _come_to(text) == 30 * GIB and "is more than the volume holds" in text


async def test_a_side_sized_by_its_volume_has_nothing_taken_off(monkeypatch):
    _gate(monkeypatch, 30 * GIB, 45 * GIB, [("/db", 25 * GIB)], short=True)
    text = await srv._diff_hash_refusal("a", "1", {**HASHED, "hash_max_size": GIB})
    assert _come_to(text) == 30 * GIB
    text = await srv._diff_hash_refusal("a", "1", HASHED)
    assert text.count("come to about 60.0 GiB") == 1 and "): about 60.0 GiB" in text  # the words for exclude and the cap


async def test_the_words_for_the_largest_files_use_the_sum_of_names(monkeypatch):
    links = [(f"/snap/{i}/db", 7 * GIB) for i in range(5)]
    _gate(monkeypatch, 30 * GIB, 55 * GIB, links)
    text = await srv._diff_hash_refusal("a", "1", HASHED)
    assert _come_to(text) == 30 * GIB
    assert "come to about 40.0 GiB" in text and "): about 40.0 GiB" in text  # 55 - 35 a side, not 30 - 30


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
