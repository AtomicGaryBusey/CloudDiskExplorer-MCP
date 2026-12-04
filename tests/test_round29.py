"""Fixes from eval round 29: cdexp_search_files refused by its estimated time, and its coverage told; an offer kept
after a narrower run of its kind says what that run left out; google-drive on a shadow copy and on the live volume
say to read both; a finished job of a few rows carries them; a regex's escapes of bytes above 7F are said to be the
bytes themselves."""
from __future__ import annotations

import json
import re

import pytest
from conftest import ToolFailed
from test_round26 import EVIDENCE, Volume, _done, _job, _kinds
from test_round27 import GONE, FsVolume
from test_round28 import JOURNAL_BURN, _analysis, _burn_rows, _generation, _jobs_listed, _real_features

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import textutil


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace", "_job_options",
                 "_file_seconds", "_files_run"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: cdexp_search_files refused by its estimated time ---------------------------------------------------------------

def _selection(monkeypatch, sizes: list[int], place: str | None = "remote") -> list[tuple]:
    """A selection of files of these sizes, each searched in no time, on a disk whose source is `place`; the files
    read are listed in the list returned."""
    read: list[tuple] = []
    rows = [{"path": f"/p/{EVIDENCE}{i:05}", "ref": i, "kind": "file", "size": size} for i, size in enumerate(sizes)]

    async def select(*_args, **_kwargs):
        return [dict(r) for r in rows], False, True

    async def search_stream(_disk, _volume, body, *_args, **_kw):
        read.append(body["ref"])
        return sizes[body["ref"]], True, None, [], {"utf16": False}

    async def disk_place(_disk):
        return place

    async def source_place(_disk):
        return ""

    async def logs_note(_paths):
        return {}

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_search_stream", search_stream)
    monkeypatch.setattr(srv, "_disk_place", disk_place)
    monkeypatch.setattr(srv, "_source_place", source_place)
    monkeypatch.setattr(srv, "_text_logs_note", logs_note)
    return read


async def _files(**kw):
    args = dict(disk="d", volume="1", pattern="x", name="*", under="/", deleted="include", exclude="", regex=False,
                multiline=True, dotall=False, case_sensitive=False, encodings=["utf-8"], max_files=50, offset=0,
                max_matches=20, max_total_matches=200, context=0, scan_max_bytes=64 << 20, total_max_bytes=1 << 30,
                max_seconds=300, noise="include", confirm_cost=False)
    return await srv.cdexp_search_files(**{**args, **kw})


async def test_a_browser_profiles_files_are_refused_by_their_time(monkeypatch):
    # Round 29 (W10): 2,398 files of a browser profile, max_files 500, over a network: 210 searched in 302 s.
    read = _selection(monkeypatch, [400_000] * 2398)
    with pytest.raises(srv.ToolError) as refused:
        await _files(max_files=500, regex=True, pattern="[a-z]+@[a-z]+")
    text = str(refused.value)
    assert text.startswith("not started: this call would read 500 of the selection's 2398 files from offset 0 "
                           "(200000000 bytes by find's sizes), more than 2 times what max_seconds 300 allows")
    assert "1.2 s a file" in text and "browser-history" in text and not read
    assert EVIDENCE not in text
    token = re.search(r"confirm_cost_token: (cost-[0-9a-f]{12})", text)[1]
    out = await _files(max_files=500, confirm_cost=token)
    assert out["files_scanned"] == 500 and out["next_offset"] == 500
    assert (await _files(max_files=500, offset=500, confirm_cost=token))["files_scanned"] == 500  # a chain
    with pytest.raises(srv.ToolError, match="that confirm_cost token is not for this call"):
        await _files(max_files=500, under="/Users", confirm_cost=token)  # another selection
    with pytest.raises(srv.ToolError, match="confirm_cost: true does not confirm this"):
        await _files(max_files=500, confirm_cost=True)
    # Within twice max_seconds it starts: 50 files, or 500 given the time for them.
    assert (await _files(max_files=50))["files_scanned"] == 50
    assert (await _files(max_files=500, max_seconds=600))["files_scanned"] == 500


async def test_the_estimate_counts_only_the_files_the_call_reads(monkeypatch):
    # Files over scan_max_bytes are skipped, and total_max_bytes ends the run: neither is counted.
    _selection(monkeypatch, [100 << 20] * 20 + [1000] * 10)  # the 20 alone: 863 s
    assert (await _files(max_files=500, total_max_bytes=16 << 30))["files_scanned"] == 10
    _selection(monkeypatch, [10 << 20] * 500)
    with pytest.raises(srv.ToolError, match=r"would read 102 of the selection's 500 files"):
        await _files(max_files=500, max_seconds=200)  # 102 files of 10 MiB fit 1 GiB: 428 s, with 122 s of opens


@pytest.mark.parametrize("place, refused", [("local", False), (None, True), ("remote", True)])
async def test_a_local_source_with_no_pace_is_not_refused(monkeypatch, place, refused):
    _selection(monkeypatch, [1000] * 500, place)
    if refused:
        with pytest.raises(srv.ToolError, match="not started"):
            await _files(max_files=500)
    else:
        assert (await _files(max_files=500))["files_scanned"] == 500


async def test_a_measured_time_a_file_sets_the_limit(monkeypatch):
    # Both parts measured: a local disk can be slow too.
    _selection(monkeypatch, [1000] * 500, "local")
    monkeypatch.setitem(srv._search_pace, ("d", "1"), 300e6)
    monkeypatch.setitem(srv._file_seconds, ("d", "1"), 1.3)
    with pytest.raises(srv.ToolError, match=r"At 300\.00 MB/s \(measured on this disk by an earlier raw search here\) "
                                            r"and 1\.3 s a file \(measured here\)") as refused:
        await _files(max_files=500)
    assert "typical" not in str(refused.value)
    monkeypatch.setitem(srv._file_seconds, ("d", "1"), 0.01)
    _selection(monkeypatch, [1000] * 500, "remote")
    assert (await _files(max_files=500))["files_scanned"] == 500


@pytest.mark.parametrize("pace, each", [(300e6, None), (None, 1.3)])
async def test_a_local_disk_with_one_part_measured_keeps_its_exemption(monkeypatch, pace, each):
    # Review of 7298a72: a raw pace measured on a local disk made the network's 1.2 s a file read as measured.
    _selection(monkeypatch, [1000] * 500, "local")
    if pace:
        monkeypatch.setitem(srv._search_pace, ("d", "1"), pace)
    if each:
        monkeypatch.setitem(srv._file_seconds, ("d", "1"), each)
    assert (await _files(max_files=500, max_seconds=200))["files_scanned"] == 500


async def test_on_a_remote_disk_only_the_measured_part_is_called_measured(monkeypatch):
    _selection(monkeypatch, [1000] * 500, "remote")
    monkeypatch.setitem(srv._search_pace, ("d", "1"), 300e6)
    with pytest.raises(srv.ToolError) as refused:
        await _files(max_files=500, max_seconds=200)
    text = str(refused.value)
    assert ("At 300.00 MB/s (measured on this disk by an earlier raw search here) and 1.2 s a file (a typical time "
            "over a network, an E01 or a cloud disk)") in text


class Clock:
    def __init__(self, step: float):
        self.now, self.step = 0.0, step

    def monotonic(self):
        self.now += self.step
        return self.now


async def test_a_local_run_with_no_raw_pace_is_kept_whole(monkeypatch):
    # Review of 7298a72: 50 files of 10 MB at 200 MB/s and 20 ms a file, then 60 such files (3.2 s) refused as minutes.
    class Manual:
        now = 0.0

        def monotonic(self):
            return Manual.now

    sizes = [10_000_000] * 60
    _selection(monkeypatch, sizes, "local")
    stream = srv._search_stream

    async def timed(disk, volume, body, *args, **_kw):
        Manual.now += sizes[body["ref"]] / 200e6 + 0.02
        return await stream(disk, volume, body, *args)

    monkeypatch.setattr(srv, "_search_stream", timed)
    monkeypatch.setattr(srv, "time", Manual())
    assert (await _files(max_files=50))["files_scanned"] == 50
    assert srv._files_run[("d", "1")] == (50, 500_000_000, pytest.approx(3.5)) and ("d", "1") not in srv._file_seconds
    assert (await _files(max_files=60, max_seconds=100))["files_scanned"] == 60
    # The same pace on a remote disk is measured whole, and sets the limit by itself.
    _selection(monkeypatch, sizes, "remote")
    monkeypatch.setattr(srv, "_search_stream", timed)
    srv._files_run[("d", "1")] = (50, 500_000_000, 350.0)
    with pytest.raises(srv.ToolError, match=r"At the pace an earlier search_files measured here \(50 files, "
                                            r"500000000 bytes in 350 s\)") as refused:
        await _files(max_files=60, max_seconds=100)
    assert "typical" not in str(refused.value)
    # With a raw pace measured, a run gives the time a file beside it, and the whole run is dropped.
    srv._search_pace[("d", "1")] = 200e6
    assert (await _files(max_files=50, max_seconds=3600))["files_scanned"] == 50
    assert srv._file_seconds[("d", "1")] == pytest.approx(0.02) and ("d", "1") not in srv._files_run


class Clock:
    def __init__(self, step: float):
        self.now, self.step = 0.0, step

    def monotonic(self):
        self.now += self.step
        return self.now


async def test_a_search_stopped_by_time_says_how_much_of_the_selection_it_covered(monkeypatch):
    _selection(monkeypatch, [1000] * 40, "local")
    monkeypatch.setattr(srv, "time", Clock(1.0))
    out = await _files(max_files=40, max_seconds=10)
    assert out["stopped"] == "max_seconds" and out["selection_bytes"] == 40_000
    n = out["files_scanned"]
    assert 0 < n < 40
    assert out["coverage"].startswith(f"searched {n} files ({n * 1000} bytes) of the selection's 40 files "
                                      "(40000 bytes by find's sizes), from offset 0, before max_seconds")
    assert EVIDENCE not in out["coverage"]
    # The run is kept whole for the next estimate (no raw pace here): about 1 s each (two clock reads a file).
    files, scanned, spent = srv._files_run[("d", "1")]
    assert files == n and scanned == n * 1000 and spent / files > 0.5
    out = await _files(max_files=40, max_seconds=3600)
    assert "coverage" not in out and "selection_bytes" not in out


LIFECYCLES_BURN = {**JOURNAL_BURN, "options": {**JOURNAL_BURN["options"], "lifecycles": True}}


# -- 2: an offer kept after a narrower run says what that run left out ---------------------------------------------

async def test_a_narrower_journal_is_named_in_the_staging_offers_why(monkeypatch):
    _burn_rows(monkeypatch, _real_features())
    srv._remember_run("1-19", "pc", "2", "journal", {"under": f"/Users/{EVIDENCE}/Desktop"})
    _jobs_listed(monkeypatch, [_analysis(19, "journal")])
    out = await srv._next_calls([{"path": "/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/x.jpg"}], "pc", "2",
                                "lnk")
    offer = next(c for c in out["next_calls"] if c["arguments"]["kind"] == "journal")
    assert offer["arguments"] == LIFECYCLES_BURN  # a real cdexp declares journal-lifecycles (item 7)
    assert offer["why"] == (srv.NEXT_WHY["journal-burn"] + srv.BURN_LIFECYCLES_WHY + ". An earlier journal run here was limited by `under` "
                            "(to one folder); " + srv.NARROWER_TAIL["journal-burn"])
    assert EVIDENCE not in json.dumps(out)


@pytest.mark.parametrize("options, words", [
    ({"providers": ["cdrom"], "ids": [113], "after": "2015-01-01"},
     "limited by `ids` (to some event IDs), and by `after` (to a time window); this call has no such limit"),
    ({"providers": ["disk"]}, "limited by `providers` (other than this call's); this call has no such limit"),
    ({"providers": ["cdrom"], "free": True, "path": f"/{EVIDENCE}/System.evtx"},
     "limited by `path` (to the files or folders it was given); this call has no such limit"),
])
async def test_each_narrowing_option_is_named_never_its_value(monkeypatch, options, words):
    _burn_rows(monkeypatch)
    srv._remember_run("1-5", "pc", "2", "evtx", options)
    _jobs_listed(monkeypatch, [_analysis(5, "evtx")])
    out = await srv._next_calls([{"path": "/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/x.jpg"}], "pc", "2",
                                "lnk")
    why = out["next_calls"][0]["why"]
    assert why == f"{srv.NEXT_WHY['evtx']}. An earlier evtx run here was {words}"
    assert EVIDENCE not in why and "113" not in why and "2015" not in why and "disk" not in why


async def test_no_narrower_run_leaves_the_why_as_it_is(monkeypatch):
    _burn_rows(monkeypatch)
    for job_id, disk, volume, options in (("1-5", "pc", "3", {"providers": ["cdrom"], "ids": [1]}),
                                          ("1-6", "other", "2", {"ids": [1]})):
        srv._remember_run(job_id, disk, volume, "evtx", options)
    _jobs_listed(monkeypatch, [_analysis(5, "evtx", volume="3"), _analysis(6, "evtx", disk="other"),
                               _analysis(7, "evtx")])  # 7: started elsewhere, its options unknown
    out = await srv._next_calls([{"path": "/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/x.jpg"}], "pc", "2",
                                "lnk")
    assert out["next_calls"][0]["why"] == srv.NEXT_WHY["evtx"]


# -- 3: google-drive on a shadow copy and on the live volume: read both -----------------------------------------------

def test_the_shadow_copy_why_says_the_live_job_holds_what_came_after():
    why = srv.NEXT_WHY["google-drive-shadow"]
    for words in ("live volume's google-drive job", "after the copy was made", "sign-out", "deletions",
                  "read both jobs' rows"):
        assert words in why, words
    for words in ("shadow copy", "live volume", "sign-out", "deletions", "read both jobs' rows"):
        assert words in srv.DRIVE_BOTH_NOTE, words


async def test_the_live_job_offering_the_copy_says_to_read_both(monkeypatch):
    _job(monkeypatch, [{"event": EVIDENCE}], "google-drive", ["google-drive"], Volume(volumes=["2", "2@vss1"]),
         summary=GONE)
    _generation(monkeypatch)
    out = await srv._finished(_done("google-drive"))
    assert _kinds(out) == ["google-drive"] and out["drive_both_note"] == srv.DRIVE_BOTH_NOTE


@pytest.mark.parametrize("ran, noted", [("2@vss1", True), ("2@vss12", True), ("3@vss1", False), ("2", False),
                                        (None, False)])
async def test_the_live_job_says_to_read_both_once_the_copy_has_run(monkeypatch, ran, noted):
    _job(monkeypatch, [{"event": EVIDENCE}], "google-drive", ["google-drive"], Volume(volumes=["2"]))
    _generation(monkeypatch)
    if ran:
        srv._remember_run("1-9", "pc", ran, "google-drive", {})
    _jobs_listed(monkeypatch, [_analysis(1, "google-drive")] + ([_analysis(9, "google-drive", volume=ran)]
                                                                if ran else []))
    out = await srv._finished(_done("google-drive"))
    assert out.get("drive_both_note") == (srv.DRIVE_BOTH_NOTE if noted else None)


async def test_the_copys_job_says_to_read_the_live_one_too(monkeypatch):
    _job(monkeypatch, [{"event": EVIDENCE}], "google-drive", ["google-drive"], Volume(volumes=["2", "2@vss1"]),
         place=("pc", "2@vss1"))
    out = await srv._finished(_done("google-drive", volume="2@vss1"))
    assert out["drive_both_note"] == srv.DRIVE_BOTH_NOTE
    _job(monkeypatch, [{"event": EVIDENCE}], "sticky-notes", ["sticky-notes"], Volume(volumes=["2", "2@vss1"]),
         place=("pc", "2@vss1"))
    assert "drive_both_note" not in await srv._finished(_done("sticky-notes", volume="2@vss1"))


# -- 4: a finished job of a few rows carries them ---------------------------------------------------------------------

def _listed_done(monkeypatch, analysis: str = "sticky-notes"):
    """cdexp_job_status finds the job done (the fake job list of _job gives no status)."""
    async def job(_job_id):
        return _done(analysis)

    monkeypatch.setattr(srv, "_job", job)


@pytest.mark.parametrize("count", [1, 5, 6, 0])
async def test_a_job_of_a_few_rows_carries_them(call, monkeypatch, count):
    rows = [{"text": f"{EVIDENCE} {i}", "created": "2015-03-24T18:31:17Z"} for i in range(count)]
    _job(monkeypatch, rows, "sticky-notes", ["sticky-notes"], FsVolume("ntfs"))
    _listed_done(monkeypatch)
    for out in (await srv._finished(_done("sticky-notes")), await call("cdexp_job_status", job_id="1-1")):
        if 0 < count <= srv.FEW_ROWS:
            assert out["rows_here"] == rows and out["rows_here_note"] == srv.FEW_ROWS_NOTE
        else:
            assert "rows_here" not in out and "rows_here_note" not in out
    if count == 1:
        assert (await call("cdexp_job_status", job_id="1-1"))["_untrusted"]


async def test_rows_too_long_for_a_page_are_cut_with_their_own_note(call, monkeypatch):
    rows = [{"text": "x" * (srv.PAGE_BUDGET // 3)} for _ in range(4)]
    _job(monkeypatch, rows, "sticky-notes", ["sticky-notes"], FsVolume("ntfs"))
    _listed_done(monkeypatch)
    out = await call("cdexp_job_status", job_id="1-1")
    assert 0 < len(out["rows_here"]) < 4 and out["rows_here_note"] == srv.FEW_ROWS_CUT_NOTE
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET
    rows[:] = [{"text": "x" * srv.PAGE_BUDGET}]
    out = await srv._finished(_done("sticky-notes"))
    assert "rows_here" not in out and out["rows_here_note"] == srv.FEW_ROWS_CUT_NOTE


# -- 5: a regex's escapes of bytes above 7F are the bytes ---------------------------------------------------------------

@pytest.mark.parametrize("pattern, regex, noted", [
    (r"[^\xcc3]", True, True), (r"[\x80-\xff]{4}", True, True), (r"\xD0\xCF\x11\xE0", True, True),
    (r"\x41\x7f", True, False),  # ASCII bytes: UTF-8 and the byte agree
    (r"\\xcc", True, False),  # an escaped backslash, then the text xcc
    (r"\\\xcc", True, True),
    ("Ì", True, False),  # the character itself: latin1_note's case
    (r"\xcc", False, False),  # a literal: ESCAPE_NOTE's case
])
def test_a_regex_high_byte_escape_gets_the_bytes_note(pattern, regex, noted):
    assert (srv._escape_note(pattern, regex) == srv.REGEX_BYTES_NOTE) is noted
    assert srv._escape_pattern_note(pattern, regex) == ({"pattern_note": srv.REGEX_BYTES_NOTE} if noted else
                                                        srv._escape_pattern_note(pattern, regex))


def test_the_bytes_note_is_true_of_the_searcher():
    # What the note says, checked: \xcc is the byte CC, a typed character its UTF-8, and latin-1 refused with a regex.
    needle = textutil.needles(r"[^\xcc3]", ["utf-8"], False, True)[0]
    assert needle.pattern.findall(b"\xcc3" * 8) == [] and len(needle.pattern.findall(b"cc33" * 8)) == 16
    typed = textutil.needles("Ì", ["utf-8"], True, True)[0]
    assert typed.pattern.findall(b"\xcc\xc3\x8c") == [b"\xc3\x8c"]
    with pytest.raises(ValueError):
        textutil.needles(r"\xcc", ["latin-1"], False, True)
    assert "the one byte NN, never a character's UTF-8" in srv.REGEX_BYTES_NOTE


async def test_search_bytes_and_search_files_carry_the_bytes_note(monkeypatch):
    from test_round20 import _search, _sized_disk
    _sized_disk(monkeypatch, 1 << 20)
    out = await _search(pattern=r"[^\xcc3]", regex=True, count_only=True)
    assert out["pattern_note"] == srv.REGEX_BYTES_NOTE
    assert "pattern_note" not in await _search(pattern="[a-z]", regex=True, count_only=True)
    _selection(monkeypatch, [10], "local")
    assert (await _files(pattern=r"\xd0\xcf", regex=True))["pattern_note"] == srv.REGEX_BYTES_NOTE


# -- 6: match_hashes says when a group's times are on different bases -------------------------------------------------

def _hash_jobs(monkeypatch, rows: dict[str, list[dict]]):
    async def job_in(job_id):
        return job_id.split("-")[1]

    async def get(*segments, params=None):
        page = rows[segments[1]][params["offset"]:]
        return {"rows": page, "total": len(rows[segments[1]])}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


FAT_ROW = {"path": f"orphan@3/{EVIDENCE}.doc", "size": 10, "created": "2015-03-24 10:12:07.180",
           "modified": "2015-03-24 10:13:44"}
UDF_ROW = {"path": f"/{EVIDENCE}.doc", "size": 10, "created": "2015-03-24T19:12:07.180000Z",
           "modified": "2015-03-24T19:13:44.000000Z"}


async def test_a_group_of_fat_and_udf_times_says_they_are_on_different_bases(call, monkeypatch):
    a, b, c = "a" * 64, "b" * 64, "c" * 64
    _hash_jobs(monkeypatch, {"1": [{**FAT_ROW, "sha256": a}, {**FAT_ROW, "sha256": b}, {**FAT_ROW, "sha256": c}],
                             "2": [{**UDF_ROW, "sha256": a}, {**FAT_ROW, "sha256": b, "local_times": True},
                                   {**UDF_ROW, "sha256": c, "created": "2015-03-24T15:12:07-04:00",
                                    "modified": None}]})
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    by_hash = {g["sha256"]: g for g in out["groups"]}
    assert by_hash[a]["time_bases"] == ["local", "utc"] and by_hash[c]["time_bases"] == ["local", "utc"]
    assert "time_bases" not in by_hash[b]  # both FAT: one basis
    assert sorted(out["time_basis_groups"]) == sorted(i for i, g in enumerate(out["groups"]) if g["sha256"] != b)
    assert out["time_basis_note"] == srv.TIME_BASIS_NOTE and EVIDENCE not in srv.TIME_BASIS_NOTE
    assert by_hash[b]["rows"][1]["local_times"] is True
    assert all("_basis" not in r for g in out["groups"] for r in g["rows"])
    # cdexp's local_times marks a FAT entry whose times it writes with a Z: still the writer's wall clock.
    d = "d" * 64
    _hash_jobs(monkeypatch, {"1": [{**UDF_ROW, "sha256": d, "local_times": True}], "2": [{**UDF_ROW, "sha256": d}]})
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert out["groups"][0]["time_bases"] == ["local", "utc"] and out["time_basis_groups"] == [0]


async def test_one_basis_gives_no_note_and_cdexps_bases_pass_through(call, monkeypatch):
    a = "a" * 64
    basis = {"modified": {"utc": "x", "basis": "the writer's wall clock recorded, no zone: UTC unknown"}}
    _hash_jobs(monkeypatch, {"1": [{**UDF_ROW, "sha256": a, "times": basis}], "2": [{**UDF_ROW, "sha256": a}]})
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert "time_basis_note" not in out and "time_bases" not in out["groups"][0]
    assert out["groups"][0]["rows"][0]["time_basis"] == {"modified": basis["modified"]["basis"]}


# -- 7: cdexp's pcap-http and journal-lifecycles ------------------------------------------------------------------------

@pytest.mark.parametrize("features, offered", [
    (None, LIFECYCLES_BURN),  # the real cdexp's
    (["journal-names", "evtx"], JOURNAL_BURN),  # no lifecycles: the records
])
async def test_the_staging_offer_gathers_by_file_where_cdexp_can(monkeypatch, features, offered):
    _burn_rows(monkeypatch, features or _real_features())
    out = await srv._finished(_done("lnk"))
    offer = next(c for c in out["next_calls"] if c["arguments"]["kind"] == "journal")
    assert offer["arguments"] == offered
    assert offer["why"].endswith(srv.BURN_LIFECYCLES_WHY) is (offered is LIFECYCLES_BURN)


@pytest.mark.parametrize("options, covered", [
    (JOURNAL_BURN["options"], True),  # the same names' records: the same times, not offered again
    (LIFECYCLES_BURN["options"], True),
    ({**LIFECYCLES_BURN["options"], "since": "2030-01-01"}, False),
    ({"lifecycles": True}, False),  # every file's lifecycle is not the staging names'
])
async def test_a_records_or_lifecycles_run_of_the_names_covers_the_offer(monkeypatch, options, covered):
    _burn_rows(monkeypatch, _real_features())
    srv._remember_run("1-4", "pc", "2", "journal", options)
    _jobs_listed(monkeypatch, [_analysis(4, "journal")])
    kinds = _kinds(await srv._next_calls([{"path": "/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/x.jpg"}],
                                         "pc", "2", "lnk"))
    assert kinds == (["evtx"] if covered else ["evtx", "journal"])


def test_lifecycles_and_records_cover_each_other_only_by_their_own_options():
    # _covered itself matches options exactly: a lifecycles run is other rows than a records offer, and back.
    records = {"disk": "pc", "volume": "2", "kind": "journal", "options": {"under": "/x"}}
    lifecycles = {**records, "options": {"under": "/x", "lifecycles": True}}
    assert not srv._covered(records, [("pc", "2", "journal", lifecycles["options"])])
    assert not srv._covered(lifecycles, [("pc", "2", "journal", records["options"])])
    assert srv._covered(lifecycles, [("pc", "2", "journal", lifecycles["options"])])
    assert srv._records_view(records) is records  # only the offer's own view drops lifecycles


async def test_lifecycles_needs_cdexp_to_declare_it(call, monkeypatch):
    async def features():
        return ["journal-under"]

    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(ToolFailed, match="1b5213f"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="journal", options={"lifecycles": True})
    assert "lifecycles" in srv.ANALYSIS_OPTIONS["journal"] and "lifecycles" in srv.NOT_NARROWING
    for words in ("lifecycles", "took_name_of", "name_taken_by", "one row per file"):
        assert words in srv.ANALYSIS_HELP["journal"], words


HTTP = {"request": {"size": 120, "sha256": "1" * 64, "type": "application/x-www-form-urlencoded",
                    "preview": "to=" + EVIDENCE + "&body=" + "x" * 280},
        "response": {"size": 5000, "sha256": "2" * 64, "type": "text/html", "status": "HTTP/1.1 200 OK",
                     "preview": "<html>" + "y" * 294}}


@pytest.mark.parametrize("most", [16, 120, 300, 520])
def test_an_http_cell_is_cut_as_json(most):
    value = json.dumps(HTTP, separators=(",", ":"))
    rows, cut = srv._cut_cells([{"kind": "http exchange", "http": value}], most)
    kept = json.loads(rows[0]["http"])  # still JSON
    assert cut == 1
    for side in ("request", "response"):
        assert {k: kept[side][k] for k in ("size", "sha256", "type")} == {k: HTTP[side][k] for k in
                                                                          ("size", "sha256", "type")}
        assert kept[side].get("preview_cut") is True or kept[side].get("preview") == HTTP[side]["preview"]
        assert HTTP[side]["preview"].startswith(kept[side].get("preview", ""))
    shortest = json.dumps({s: {k: v for k, v in HTTP[s].items() if k != "preview"} | {"preview_cut": True}
                           for s in HTTP}, separators=(",", ":"))
    assert len(rows[0]["http"]) <= max(most, len(shortest))
    if most >= 520:  # room past the hashes for a preview
        assert "preview" in kept["request"] or "preview" in kept["response"]


def test_an_http_cell_that_fits_or_is_no_object_is_as_before():
    value = json.dumps(HTTP, separators=(",", ":"))
    assert srv._cut_cells([{"http": value}], 100_000) == ([{"http": value}], 0)
    rows, cut = srv._cut_cells([{"http": "[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]"}], 16)
    assert rows[0]["http"].endswith(srv.CELL_CUT_MARK) and cut == 1


async def test_job_results_say_an_http_cell_was_cut_as_json(call, monkeypatch):
    rows = [{"kind": "http exchange", "http": json.dumps(HTTP, separators=(",", ":"))}]
    _job(monkeypatch, rows, "pcap", ["pcap", "pcap-http"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=200)
    assert out["http_cut_note"] == srv.HTTP_CUT_NOTE and json.loads(out["rows"][0]["http"])
    assert "http_cut_note" not in await call("cdexp_job_results", job_id="1-1")


def test_pcap_help_names_http_exchanges_and_their_previews_as_evidence():
    text = srv.ANALYSIS_HELP["pcap"]
    for words in ("pcap-http", "http exchange", "sha256", "preview", "complete", "preview_cut",
                  "every preview, is evidence"):
        assert words in text, words


# -- Review of 7298a72 ----------------------------------------------------------------------------------------------

EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


async def test_a_large_mixed_group_keeps_its_sha256_and_the_groups_after_it(monkeypatch):
    # D2: 2,000 empty files on each side, FAT and UDF: time_bases listed every row and the group became "oversized".
    fat = [{"path": f"orphan@3/f{i}.tmp", "size": 0, "sha256": EMPTY_SHA, "created": "2015-03-24 10:12:07"}
           for i in range(2000)]
    udf = [{"path": f"/u{i}.tmp", "size": 0, "sha256": EMPTY_SHA, "created": "2015-03-24T19:12:07Z"}
           for i in range(2000)]
    other = [{"path": f"/o{i}", "size": 5, "sha256": f"{i:064x}", "created": "2015-03-24T19:12:07Z"} for i in range(1, 6)]
    _hash_jobs(monkeypatch, {"1": fat + other, "2": udf + other})
    out = await srv.cdexp_match_hashes(job_ids=["1-1", "1-2"], hashes=None, group_offset=0)
    first = out["groups"][0]
    assert out["groups_shown"] == 6 and first["sha256"] == EMPTY_SHA and "oversized" not in first
    assert 0 < len(first["rows"]) == len(first["time_bases"]) < 4000 and first["rows_total"] == 4000
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET


async def test_one_large_mixed_group_alone_is_fitted_with_its_bases(monkeypatch):
    # A group alone has the whole room for its rows: their bases are counted in it, or the group overruns the page.
    fat = [{"path": f"orphan@3/f{i}.tmp", "size": 0, "sha256": EMPTY_SHA, "created": "2015-03-24 10:12:07"}
           for i in range(2000)]
    udf = [{"path": f"/u{i}.tmp", "size": 0, "sha256": EMPTY_SHA, "created": "2015-03-24T19:12:07Z"}
           for i in range(2000)]
    _hash_jobs(monkeypatch, {"1": fat, "2": udf})
    out = await srv.cdexp_match_hashes(job_ids=["1-1", "1-2"], hashes=None, group_offset=0)
    group = out["groups"][0]
    assert out["groups_shown"] == 1 and group["sha256"] == EMPTY_SHA and "oversized" not in group
    assert 0 < len(group["rows"]) == len(group["time_bases"]) and out["time_basis_groups"] == [0]
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET


@pytest.mark.parametrize("options", [{"lifecycles": 1}, {"lifecycles": "true"}, {"lifecycles": True, "summary": True}])
async def test_lifecycles_is_a_bool_and_not_with_summary(call, monkeypatch, options):
    # D3: cdexp reads lifecycles `is True`: 1 or "true" gave records, and with summary the summary.
    async def features():
        return ["journal-lifecycles"]

    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(ToolFailed, match="true or false|pass one or the other"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="journal", options=options)


async def test_an_output_only_option_is_no_limit(monkeypatch):
    # D4: search-index's text: true adds each item's text; summary changes what a row says. Neither narrows.
    run = ("pc", "2", "search-index", {"stores": ["mapi15"], "text": True, "grep": "x"})
    note = srv._narrower_note(srv._next_call("pc", "2", "search-index")["arguments"], [run], "w")
    assert note == ("An earlier search-index run here was limited by `grep` (to rows matching a text); this call has "
                    "no such limit")
    for options in ({"stores": ["mapi15"], "text": True}, {"stores": ["mapi15"], "summary": True}):
        assert srv._narrower_note(srv._next_call("pc", "2", "search-index")["arguments"],
                                  [("pc", "2", "search-index", options)], "w") is None


@pytest.mark.parametrize("analysis, features", [("evtx", ["evtx", "clock-changes", "evtx-sort"]),
                                                 ("sticky-notes", ["sticky-notes"])])
async def test_few_rows_are_fitted_with_every_note(monkeypatch, analysis, features):
    # D5: rows_here was fitted before evtx's notes were added: 1-row evtx pages reached 40,276 bytes.
    shown = 0
    for width in range(34000, 40000, 50):  # round r1203: EVTX_IDS_NOTE names events too
        _job(monkeypatch, [{"text": "x" * width}], analysis, features,
             FsVolume("ntfs", present=[srv.VISTA_LOGS], dirs=[srv.VISTA_LOGS]))
        job = await srv._finished(_done(analysis))
        if "rows_here" in job:
            shown += 1
            assert srv._sent_bytes({"_untrusted": srv.UNTRUSTED, **job, **srv._wait_report(job, 0)}) <= srv.PAGE_BUDGET
    assert shown


def test_lifecycles_names_are_cut_to_whole_names_still_json(monkeypatch):
    monkeypatch.setattr(srv, "NAMES_KEEP_CHARS", 0)  # the cut itself (complete-lists runs, item 2: past 8000 only)
    # D6: lifecycles' names is a JSON list with no names_json beside it: a text cut broke it.
    names = [f"/Users/a/{EVIDENCE}/step{i:02}/" + "n" * 40 for i in range(20)]
    value = json.dumps(names)
    rows, cut = srv._cut_cells([{"file": "5-1", "names": value}], 300)
    kept = json.loads(rows[0]["names"])
    # Round 30, item 2: the first name too, the marker in the place of those left out (tests/test_round30.py).
    assert cut == 1 and kept[0] == names[0] and kept[1] == srv.LIST_LEFT_OUT.format(n=len(names) - len(kept) + 1)
    assert kept[-1] == names[-1] and all(n in names for n in kept[2:]) and len(rows[0]["names"]) <= 300
    # An ext-deleted names cell (joined text) is cut as before.
    joined = " | ".join(names)
    assert srv._cut_cells([{"names": joined}], 300)[0][0]["names"] != value
    assert srv._cut_names_list(joined, 300) is None and srv._cut_names_list("[1, 2]", 3) is None


def test_an_http_cell_with_no_preview_is_not_counted_as_cut():
    bare = json.dumps({side: {k: v for k, v in HTTP[side].items() if k != "preview"} for side in HTTP},
                      separators=(",", ":"))
    rows, cut = srv._cut_cells([{"http": bare}], 16)
    assert cut == 0 and json.loads(rows[0]["http"]) == json.loads(bare)
