"""The evaluation round after mcp-stable-20261224c: the match_hashes call pairs jobs that have rows, and a prefetch name
that can match no executable says so."""

import gzip
import json
import subprocess

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv
from test_round26 import _job as _rows_job


def _done(analysis: str, rows: int) -> dict:
    return {"id": "1-1", "kind": "analysis", "status": "done", "analysis": analysis, "disk": "pc", "volume": "2",
            "result": {"rows": rows}}


def _runs(monkeypatch, jobs) -> list:
    """This server's udf-history runs 1-2 and 1-3, both finished, with cdexp's job list giving `jobs`."""
    known = [(j, "pc", "3", "udf-history", {}, "done") for j in ("1-2", "1-3")]
    asked = []
    _rows_job(monkeypatch, [{"path": "/a.doc"}], "fat-orphans", ["fat-orphans"])
    page = srv.client.get

    async def get(*segments, params=None):
        if segments == ("jobs",):
            asked.append(1)
            if isinstance(jobs, Exception):
                raise jobs
            return jobs, {}
        return await page(*segments, params=params)

    async def runs_known():
        return known

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_runs", {r[0]: r[1:5] for r in known})
    monkeypatch.setattr(srv, "_runs_known", runs_known)
    return asked


def _listed(two, three) -> list:
    return [{"id": 2, "result": {"rows": two}}, {"id": 3, "result": {"rows": three}}]


@pytest.mark.parametrize("jobs, other", [
    (_listed(5, 7), "1-3"),  # the later one
    (_listed(5, 0), "1-2"),  # the later one has no rows
    (_listed(0, 0), None),
    (_listed(5, False), "1-3"),  # a boolean is no count: not known to be empty
    ([{"id": 2, "result": {"rows": 5}}, {"id": 3}], "1-3"),  # no count given
    ([None, {"id": 3, "result": None}], "1-3"),
    ({"odd": 1}, "1-3"),
    (None, "1-3"),
    (RuntimeError("no list"), "1-3"),  # a pointer never fails a call, and unknown is not empty
])
async def test_the_pair_is_a_job_with_rows(monkeypatch, jobs, other):
    _runs(monkeypatch, jobs)
    out = await srv._finished(_done("fat-orphans", 1))
    if other is None:
        assert "match_hashes_call" not in out and "match_hashes_note" not in out
    else:
        assert out["match_hashes_call"]["arguments"] == {"job_ids": ["1-1", other]}


async def test_a_job_of_no_rows_is_not_paired(monkeypatch):
    asked = _runs(monkeypatch, _listed(5, 7))
    _rows_job(monkeypatch, [], "fat-orphans", ["fat-orphans"])
    out = await srv._finished(_done("fat-orphans", 0))
    assert "match_hashes_call" not in out and not asked


@pytest.mark.parametrize("analysis, name, rows, said", [
    ("prefetch", "SDELETE", [], True),
    ("prefetch", ["CMD.EXE", "SDELETE"], [], True),
    ("prefetch", "SDELETE.EXE", [], False),
    ("prefetch", "SDELETE*", [], False),
    ("prefetch", None, [], False),
    ("prefetch", "SDELETE", [{"executable": "X"}], False),
    ("evtx", "SDELETE", [], False),
])
async def test_a_prefetch_name_without_its_ending(monkeypatch, analysis, name, rows, said):
    _rows_job(monkeypatch, rows, analysis, [analysis], summary={"no_rows": "left out"})
    monkeypatch.setattr(srv, "_job_options", {"1-1": {"name": name} if name else {}})
    out = await srv._finished(_done(analysis, len(rows)))
    assert out.get("name_note") == (srv.PREFETCH_NAME_NOTE if said else None)
    if said:  # right after why there are no rows, before the job's own fields
        assert list(out)[:3] == ["no_rows", "no_rows_note", "name_note"]


def test_the_note_is_fixed_words():
    assert "SDELETE" not in srv.PREFETCH_NAME_NOTE and "NAME.EXE" in srv.PREFETCH_NAME_NOTE


T = "2015-01-01T00:00:00Z"


@pytest.mark.parametrize("analysis, row, said", [
    ("mail", {"date": None, "submitted": T, "delivered": None}, True),
    ("mail", {"date": None, "submitted": None, "delivered": T}, True),
    ("mail", {"date": T, "submitted": T, "delivered": T}, False),
    ("mail", {"date": None, "submitted": None, "delivered": None}, False),  # the note would promise a time
    ("mail", {"submitted": T}, False),  # no such column
    ("evtx", {"date": None, "submitted": T}, False),
])
async def test_mail_without_a_date(monkeypatch, analysis, row, said):
    _rows_job(monkeypatch, [{"date": T, "submitted": T}, row], analysis, [analysis])
    out = await srv._finished(_done(analysis, 2))
    assert out.get("date_note") == (srv.MAIL_DATE_NOTE if said else None)


# -- cdexp 2b8c8616 (ntfs-clusters-shared): free clusters that another deleted file names too are "unknown" --------------

def test_the_recovery_note_says_what_unknown_can_be():
    assert srv._recovery({"X-Cdexp-Recovery": "unknown"}) == {"recovery": {"clusters": None, "in_use_now": None}}
    assert "another deleted file" in srv.RECOVERY_NOTE and "clusters_shared_with" in srv.RECOVERY_NOTE


@pytest.mark.parametrize("key", ["fat_recovery", "exfat_recovery"])
async def test_that_not_all_deleted_entries_were_compared_is_said(call, monkeypatch, key):
    """cdexp cddec2ca: past 2,000,000 deleted entries, a missing shared_with says nothing."""
    assert "shared_unchecked true" in srv.RECOVERY_NOTE and "no sign that there is none" in srv.RECOVERY_NOTE
    state = {"cluster": 5, "contents": "contiguous and free", "shared_unchecked": True}
    entry = {"path": "/a", "name": "a", "kind": "file", "deleted": True, "size": 3, "ref": 9, key: state}
    get = srv.client.get

    async def answer(*segments, params=None):
        return (dict(entry), {}) if segments[-1:] == ("entry",) else await get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", answer)
    out = await call("cdexp_stat", disk="pc", volume="0", path="/a")
    assert out["entry"][key]["shared_unchecked"] is True
    assert srv._brief(entry)[key]["shared_unchecked"] is True


async def test_stat_gives_the_other_file(call, monkeypatch):
    entry = {"path": "/a", "deleted": True, "clusters_shared_with": {"": "/b"}, "ntfs_recovery": {"contents": "free now"}}
    get = srv.client.get

    async def answer(*segments, params=None):
        return (dict(entry), {}) if segments[-1:] == ("entry",) else await get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", answer)
    out = await call("cdexp_stat", disk="pc", volume="0", path="/a")
    assert out["entry"]["clusters_shared_with"] == {"": "/b"}


async def test_a_real_pair_of_deleted_files(call, cdexp_env, tmp_path):
    """cdexp's own test image: two deleted files whose records name the same free clusters."""
    if "ntfs-clusters-shared" not in (await srv._features() or []):
        pytest.skip("this cdexp does not say which deleted files name the same clusters")
    image = tmp_path / "pair.img"
    image.write_bytes(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ntfs-meta.img.gz").read_bytes()))
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", "import sys; sys.path[:0] = sys.argv[2:]; import test_ntfs_shared_clusters as t; "
                    "t.two_deleted(sys.argv[1])", str(image), str(CDEXP_SRC / "tests")],
                   env=cdexp_env, check=True, capture_output=True)
    subprocess.run([str(CDEXP), "add", "pair", str(image)], env=cdexp_env, check=True, capture_output=True)
    where = {"disk": "pair", "volume": "0"}
    await call("cdexp_index_volume", **where, wait_seconds=60)
    shared = {}
    for row in (await call("cdexp_find", **where, pattern="*", deleted="only", limit=200))["entries"]:
        entry = (await call("cdexp_stat", **where, path=row["path"], ref=row["ref"], deleted=True))["entry"]
        if entry.get("clusters_shared_with"):
            shared[row["path"]] = (row["ref"], entry)
    assert len(shared) == 2
    (one, (ref, entry)), (two, (_, other)) = shared.items()
    assert entry["clusters_shared_with"] == {"": two} and other["clusters_shared_with"] == {"": one}
    assert "another deleted file" in entry["ntfs_recovery"]["contents"]
    read = await call("cdexp_read_file", **where, path=one, ref=ref, max_bytes=16)
    assert read["recovery"] == {"clusters": None, "in_use_now": None} and read["recovery_note"] == srv.RECOVERY_NOTE


# -- an evtx page's room: the logs that gave no row are counted, not listed, beside a where ------------------------------

def _logs(count: int, shown=0) -> list[dict]:
    return [{"file": f"/Windows/System32/winevt/Logs/{n:03} {'x' * 60}.evtx", "records": 5, "shown": shown} for n in range(count)]


HIT = {"file": "/Windows/System32/winevt/Logs/System.evtx", "records": 9, "shown": 40}


def _events(monkeypatch, files, analysis="evtx"):
    rows = [{"event_id": 7045 if n % 2 else 1, "data": "d" * 700} for n in range(80)]
    _rows_job(monkeypatch, rows, analysis, [analysis], summary={"files": len(files), "per_file": files})


async def test_a_where_page_lists_the_logs_with_rows(call, monkeypatch):
    _events(monkeypatch, [*_logs(150), HIT])
    where = {"event_id": {"in": [7045]}}
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert out["summary"]["per_file"] == [HIT] and out["summary"]["files"] == 151
    assert out["per_file_left_out"] == 150 and out["per_file_note"] == srv.EVTX_FILES_NOTE
    assert out["matched"] == 40 and len(out["rows"]) > 30  # some 20 with every log listed


async def test_only_the_first_plain_page_lists_every_log(call, monkeypatch):
    _events(monkeypatch, [*_logs(150), HIT])
    first = await call("cdexp_job_results", job_id="1-1", limit=5)
    assert len(first["summary"]["per_file"]) == 151 and "per_file_left_out" not in first
    later = await call("cdexp_job_results", job_id="1-1", limit=5, offset=5)
    assert later["summary"]["per_file"] == [HIT] and later["per_file_left_out"] == 150


@pytest.mark.parametrize("files, kept", [
    (_logs(20), 20),  # a short list is whole
    (_logs(21), 0),
    (_logs(21, shown=3), 21),
    (_logs(21, shown=False), 21),  # no count
    (_logs(21, shown=None), 21),
    ([*_logs(20), "odd"], 1),
])
def test_which_logs_are_left_out(files, kept):
    summary, said = srv._evtx_files_cut("evtx", {"per_file": files}, True)
    assert len(summary["per_file"]) == kept
    assert said == ({"per_file_left_out": len(files) - kept, "per_file_note": srv.EVTX_FILES_NOTE} if kept < len(files) else {})


@pytest.mark.parametrize("analysis, summary", [("pcap", {"per_file": _logs(30)}), ("evtx", None), ("evtx", {}), ("evtx", {"per_file": 3})])
def test_nothing_else_is_cut(analysis, summary):
    assert srv._evtx_files_cut(analysis, summary, True) == (summary, {})


# -- cdexp 5409e0e7 (clock-sessions-log-order) -----------------------------------------------------------------------------

async def test_a_clock_change_is_not_called_the_error(call):
    assert "not how wrong" in srv.CLOCK_WINDOWS_NOTE and "summary.sessions" in srv.CLOCK_WINDOWS_NOTE
    assert "and the shift" not in srv.CLOCK_WINDOWS_NOTE
    told = str(await call("cdexp_analysis_help", kind="clock-changes"))
    assert "clock-sessions-log-order" in told and "until" in told and "last_logged" in told


# -- item 11: linked_logon exists: false loses both records of a logon --------------------------------------------------

def _logon(number, linked, event=4624):
    return {"event_id": event, "account": "PC\\a", "record": number, "linked_logon": linked}


NAMED = "logon ID 0x{0}, record {0} (named by this record's TargetLinkedLogonId; this one is {1}elevated)"
LOGONS = [_logon(1, NAMED.format(2, "")), _logon(2, NAMED.format(1, "not ")), _logon(3, None), _logon(4, None, 4634),
          _logon(5, NAMED.format(6, ""), 4625)]


@pytest.mark.parametrize("more", [{}, {"count_only": True}, {"distinct": "account"}])
async def test_a_filter_for_no_linked_logon_says_what_it_lost(call, monkeypatch, more):
    _rows_job(monkeypatch, LOGONS, "evtx", ["evtx"])
    out = await call("cdexp_job_results", job_id="1-1", where={"event_id": 4624, "linked_logon": {"exists": False}}, **more)
    assert out["linked_logons_dropped"] == 2 and out["linked_logons_dropped_note"] == srv.LINKED_DROPPED_NOTE
    for where in ({"event_id": 4634, "linked_logon": {"exists": False}}, {"event_id": 4624},
                  {"event_id": 4624, "linked_logon": {"exists": True}}, {"account": {"exists": False}},
                  {"event_id": 4624, "linked_logon": "zzz"}, {"event_id": 4624, "linked_logon": {"any": ["zzz"]}}):
        out = await call("cdexp_job_results", job_id="1-1", where=where, **more)
        assert "linked_logons_dropped" not in out, where


async def test_the_filter_it_names_keeps_one_of_each_pair(call, monkeypatch):
    advised = {"any": ["this one is elevated"]}
    assert json.dumps(advised) in srv.LINKED_DROPPED_NOTE
    _rows_job(monkeypatch, LOGONS, "evtx", ["evtx"])
    out = await call("cdexp_job_results", job_id="1-1", where={"event_id": 4624, "linked_logon": advised})
    assert [r["record"] for r in out["rows"]] == [1]


# -- item 9: a refused exif over a user's folder offers the folders there -----------------------------------------------

def _wide(monkeypatch, listings) -> list:
    asked = []

    async def size(_d, _v):
        return 10 << 30

    async def get(*segments, params=None):
        assert segments == ("disks", "pc", "volumes", "2", "ls")
        asked.append(params["path"])
        if isinstance(rows := listings[params["path"]], Exception):
            raise rows
        return rows, {}

    monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.setattr(srv.client, "get", get)
    return asked


def _dir(name, **more):
    return {"name": name, "kind": "dir", "deleted": False, **more}


HOME = [_dir("Desktop"), _dir("Pictures"), _dir("Downloads", deleted=True), _dir("pictures"), {"name": "Downloads", "kind": "file"},
        _dir("AppData"), "odd"]


def _offered(text):
    return json.loads(text.split("are not in it: ", 1)[1].split(". To see where", 1)[0])


async def test_a_refused_exif_over_a_user_offers_its_picture_folders(monkeypatch):
    _wide(monkeypatch, {"/Users/u/": HOME})
    text = await srv._too_costly("pc", "2", "exif", {"path": "/Users/u/"})
    offered = _offered(text)
    paths = ["/Users/u/Pictures", "/Users/u/Desktop"]
    assert offered == {"tool": "cdexp_run_analysis", "arguments": {"disk": "pc", "volume": "2", "kind": "exif",
                                                                   "options": {"path": paths}}}
    assert "find_call" in text and text.count("To run it anyway") == 1
    assert await srv._too_costly("pc", "2", "exif", offered["arguments"]["options"]) is None  # it starts


async def test_the_folders_of_several_users_are_offered_together(monkeypatch):
    asked = _wide(monkeypatch, {f"/Users/{i}": HOME for i in range(9)})
    text = await srv._too_costly("pc", "2", "exif", {"path": ["/", "/Users", *(f"/Users/{i}" for i in range(9))]})
    assert asked == [f"/Users/{i}" for i in range(srv.PICTURE_USERS)]
    assert len(_offered(text)["arguments"]["options"]["path"]) == 2 * srv.PICTURE_USERS


@pytest.mark.parametrize("listing", [[], [_dir("AppData")], srv.CdexpApiError(404, "not_found", "no"), srv.ToolError("x"),
                                     TimeoutError()])
async def test_no_folder_found_offers_none_and_still_refuses(monkeypatch, listing):
    _wide(monkeypatch, {"/Users/u": listing})
    text = await srv._too_costly("pc", "2", "exif", {"path": "/Users/u"})
    assert text.startswith("not started: exif") and "next_call" not in text and "find_call" in text


@pytest.mark.parametrize("kind, options", [("exif", {}), ("exif", {"path": "/Users"}), ("exif", {"path": "/"}),
                                           ("exif", {"path": ["/Users/u", "/DCIM/a"]}),
                                           ("doc-meta", {"by_content": True, "path": ["/Users/u", "/DCIM/a"]})])
async def test_nothing_is_listed_for_other_refusals(monkeypatch, kind, options):
    asked = _wide(monkeypatch, {"/Users/u": HOME})
    assert "are not in it" not in await srv._too_costly("pc", "2", kind, options) and asked == []


XP = "/Documents and Settings/u"


async def test_windows_xps_folders_are_offered(monkeypatch):
    asked = _wide(monkeypatch, {XP: [_dir("Desktop"), _dir("My Documents")],
                                XP + "/My Documents": [_dir("My Pictures"), _dir("Downloads", deleted=True), _dir("Old")]})
    offered = _offered(await srv._too_costly("pc", "2", "exif", {"path": XP}))["arguments"]["options"]
    assert offered == {"path": [XP + "/Desktop", XP + "/My Documents/My Pictures"]}
    assert asked == [XP, XP + "/My Documents"]
    assert await srv._too_costly("pc", "2", "exif", offered) is None


async def test_what_was_found_before_a_folder_that_cannot_be_listed_is_offered(monkeypatch):
    _wide(monkeypatch, {"/Users/a": HOME, XP: [_dir("My Documents")], XP + "/My Documents": srv.ToolError("x")})
    text = await srv._too_costly("pc", "2", "exif", {"path": ["/Users/a", XP]})
    assert _offered(text)["arguments"]["options"]["path"] == ["/Users/a/Pictures", "/Users/a/Desktop"]


async def test_a_refused_doc_meta_by_content_offers_its_document_folders(monkeypatch):
    asked = _wide(monkeypatch, {"/Users/u": [*HOME, _dir("Documents")], XP: [_dir("My Documents")]})
    options = {"by_content": True, "path": ["/Users/u", XP]}
    text = await srv._too_costly("pc", "2", "doc-meta", options)
    offered = json.loads(text.split("are not in it: ", 1)[1].split(". To run it anyway", 1)[0])["arguments"]
    assert offered == {"disk": "pc", "volume": "2", "kind": "doc-meta", "options": {
        "by_content": True, "path": ["/Users/u/Documents", "/Users/u/Desktop", XP + "/My Documents"]}}
    assert asked == ["/Users/u", XP] and "find_call" not in text and "documents kept anywhere else" in text
    assert await srv._too_costly("pc", "2", "doc-meta", offered["options"]) is None


# -- item 6: a count with owners names the files of its first matches ---------------------------------------------------

async def _count(monkeypatch, owners_of, **more):
    from test_lists1 import _search, _sized
    _sized(monkeypatch, 64)
    monkeypatch.setattr(srv, "_owners_of", owners_of)
    return await _search(count_only=True, volume="0", **more)


async def test_a_count_names_the_files_of_its_first_matches(monkeypatch):
    asked = []

    async def owners_of(disk, volume, owners, matches, room):
        asked.append((volume, owners, [dict(m) for m in matches], 0 < room < srv.PAGE_BUDGET - srv.COUNT_ROOM))
        for match in matches:
            match["owner"] = [{"path": "/a"}]
        return {"job": "1-9"}

    out = await _count(monkeypatch, owners_of, owners="0")
    first = out["first_offsets"]
    assert asked == [("0", "0", [{"offset": at} for at in first], True)] and first
    assert out["owners"] == {"job": "1-9"} and out["first_matches_note"] == srv.FIRST_MATCHES_NOTE
    assert out["first_matches"] == [{"offset": at, "owner": [{"path": "/a"}]} for at in first] and "ignored" not in out
    asked.clear()
    out = await _count(monkeypatch, owners_of)  # not asked for
    assert not asked and "owners" not in out and "first_matches" not in out
    out = await _count(monkeypatch, owners_of, owners="0", pattern="nowhere to be found")
    assert out["count"] == 0 and not asked and "owners" not in out


async def test_an_owner_lookup_still_running_gives_its_job(monkeypatch):
    async def owners_of(*_a):
        return {"job": {"id": "1-9", "status": "running"}, "note": "still running"}

    out = await _count(monkeypatch, owners_of, owners="0")
    assert out["owners"]["note"] == "still running" and out["count"] == 1 and "first_matches" not in out


@pytest.mark.parametrize("error", [srv.ToolError("no"), srv.CdexpApiError(409, "not_indexed", "no"), srv.CdexpStartError("no")])
async def test_a_failed_owner_lookup_keeps_the_count(monkeypatch, error):
    async def owners_of(*_a):
        raise error

    out = await _count(monkeypatch, owners_of, owners="0")
    assert out["count"] == 1 and out["first_offsets"] and out["ignored"] == ["owners"] and "no" in out["owners_error"]


async def test_the_words_of_a_failed_owner_lookup_are_scrubbed(monkeypatch):
    async def owners_of(*_a):
        raise srv.ToolError("SECRET is not there")

    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("SECRET", "(hidden)"))
    assert (await _count(monkeypatch, owners_of, owners="0"))["owners_error"] == "(hidden) is not there"


# -- item 8: a page does not stop for the few bytes that end the list --------------------------------------------------

@pytest.mark.parametrize("table", [False, True])
def test_a_page_takes_the_entries_its_stop_note_would_displace(table):
    def rows(n, last):
        return [{"path": f"/{i:04}", "name": "x" * 100} for i in range(n - 1)] + [{"path": "/last", "name": "y" * last}]

    def used(entries):  # as _table_fit and _fit count them
        if table:
            return srv._sent_bytes({"table_columns": ["path", "name"]}) + sum(
                srv._sent_bytes({"r": list(e.values())}) - 8 for e in entries)
        return sum(srv._size(e) for e in entries)

    n = next(n for n in range(50, 900) if used(rows(n, 100)) > srv.PAGE_BUDGET)  # n - 1 rows of 100 fit
    most = 100 + srv.PAGE_BUDGET + srv.PAGE_END_ROOM - used(rows(n, 100))
    assert most > 100 and used(rows(n, most)) == srv.PAGE_BUDGET + srv.PAGE_END_ROOM
    assert srv._fit_entries(rows(n, most), table) == rows(n, most)
    stopped = srv._fit_entries(rows(n, most + 1), table)
    assert stopped == rows(n, 100)[:n - 1] and used(stopped) <= srv.PAGE_BUDGET
    many = srv._fit_entries(rows(3 * n, 100), table)  # many left: the budget itself
    assert many == rows(3 * n, 100)[:n - 1]
    assert srv._fit_entries(rows(5, 100), table) == rows(5, 100) and srv._fit_entries([], table) == []


def test_the_room_at_a_pages_end_is_no_more_than_a_stop_takes():
    stop = srv._budget_stop(300, 301)
    assert 0 < srv.PAGE_END_ROOM <= srv._size({**stop, "next_offset": 300})


async def test_a_find_that_ends_so_says_it_is_whole(call, monkeypatch):
    from test_unread_slack import _ls
    row = {"kind": "file", "deleted": False, "size": 1}
    rows = [{**row, "path": f"/{i:04}", "name": f"{i:04}", "ref": i} for i in range(1000)]
    sizes = [srv._size(srv._shape(r, False, None)) for r in rows]
    n = next(n for n in range(1, 1000) if sum(sizes[:n]) > srv.PAGE_BUDGET)
    _ls(monkeypatch, {}, [], rows=rows[:n])
    out = await call("cdexp_ls", disk="ntfs", volume="0", path="/", limit=1000)
    assert len(out["entries"]) == n and out["next_offset"] is None and "stopped" not in out
