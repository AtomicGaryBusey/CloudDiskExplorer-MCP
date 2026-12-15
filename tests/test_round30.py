"""Fixes from eval round 30: check-image refused on a large remote disk with an estimate; a journal lifecycle's names
cut keep the first and the last; columns that leave out a kind's substance say so; each google-drive job says what
only it holds, on its results' first page too; the sticky-notes, search-index and burn-journal whys give cost and
payoff; prefetch's refusal gives a time; XP's .evt logs and IE history offered from triage."""
from __future__ import annotations

import json

import pytest
from conftest import ToolFailed, cost_token
from test_round22 import NEW, _runs
from test_round26 import EVIDENCE, STICKY, Volume, _done, _features, _job, _kinds
from test_round27 import FsVolume
from test_round28 import _analysis, _burn_rows, _generation, _jobs_listed, _real_features

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_file_seconds", "_files_run"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: check-image on a large remote disk is refused with an estimate --------------------------------------------------

E01_IMAGE = "EnCase image (EWF-E01, 3 segment files, fixed disk)"


def _image_disk(monkeypatch, size: int, description: str, image: str | None = E01_IMAGE,
                evidence: list | None = None) -> list:
    """Disk w10 of `size` bytes whose source cdexp describes as `description`, an image cdexp names `image`; the
    analyses started are listed."""
    started: list = []

    async def post(*segments, body=None):
        started.append((segments[-1], body))
        return {"job": {"id": "7", "kind": "analysis", "status": "running", "analysis": segments[-1]}}

    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "w10", "description": description}], {}
        if segments == ("disks", "w10"):
            return {"size": size, "image": image, "evidence": evidence or [], "volumes": []}, {}
        if segments == ("info",):
            return {"features": ["check-image"]}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    return started


REMOTE = "https://example.org/images/" + EVIDENCE + ".E01"


async def test_check_image_of_a_large_remote_disk_is_refused_with_an_estimate(call, monkeypatch):
    # Round 30 (W10): a 50 GiB E01 read over a network sat at chunk 0 for 9.6 minutes.
    started = _image_disk(monkeypatch, 50 << 30, REMOTE)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="w10", kind="check-image")
    text = str(refused.value)
    assert "not started: check-image verifies the whole image" in text and not started
    assert f"The disk is {50 << 30} bytes (50.0 GiB): about 358 minutes at 2.50 MB/s, a typical pace" in text
    assert "cdexp_disk_info" in text and srv.SOURCE_PLACE_NOTE["remote"] in text and EVIDENCE not in text
    assert "Where the acquisition stored hashes" in text
    out = await call("cdexp_run_analysis", disk="w10", kind="check-image", confirm_cost=cost_token(text))
    assert out["job"]["status"] == "running" and started == [("check-image", {})]
    # A pace measured on this disk sets the estimate.
    srv._search_pace[("w10", "2")] = 50e6  # any volume of the disk (_disk_pace)
    with pytest.raises(ToolFailed, match=r"about 18 minutes at 50\.00 MB/s, the pace measured on this disk"):
        await call("cdexp_run_analysis", disk="w10", kind="check-image")


@pytest.mark.parametrize("size, description", [
    (4 << 30, REMOTE),  # not over 4 GiB
    (50 << 30, "/Volumes/case/" + EVIDENCE + ".E01"),  # a local image
    (50 << 30, "a saved chain"),  # not known where it is read from
])
async def test_check_image_starts_when_small_local_or_not_known_remote(call, monkeypatch, size, description):
    started = _image_disk(monkeypatch, size, description)
    await call("cdexp_run_analysis", disk="w10", kind="check-image")
    assert started == [("check-image", {})]


@pytest.mark.parametrize("image, evidence, refused", [
    ("fixed VHD, 127 GiB", None, False),  # review of 2bad18d: an Azure snapshot, which check-image does not check
    (None, None, False),  # a raw image
    ("AFF image (12 pages of 16 MiB)", None, True),
    ("zip archive; EnCase image (EWF-E01, 1 segment file, fixed disk)", None, True),
    (None, [{"key": "stored MD5", "value": "none"}], True),  # an E01's evidence list
])
async def test_only_images_check_image_checks_are_refused(call, monkeypatch, image, evidence, refused):
    started = _image_disk(monkeypatch, 128 << 30, "https://acct.blob.core.windows.net/snap/disk.vhd", image, evidence)
    if refused:
        with pytest.raises(ToolFailed, match="not started: check-image"):
            await call("cdexp_run_analysis", disk="w10", kind="check-image")
        assert not started
        return
    await call("cdexp_run_analysis", disk="w10", kind="check-image")
    assert started == [("check-image", {})]


# -- 2: a lifecycle's names keep the first and the last ------------------------------------------------------------------

def _names(n: int) -> list[str]:
    return [f"/Users/a/{EVIDENCE}/name{i:02}.doc" for i in range(n)]


@pytest.mark.parametrize("n, most", [(12, 200), (8, 120), (20, 300), (20, 600), (40, 120)])
def test_a_cut_names_list_keeps_the_original_and_the_final_name(n, most, monkeypatch):
    monkeypatch.setattr(srv, "NAMES_KEEP_CHARS", 0)  # the cut itself (complete-lists runs, item 2: past 8000 only)
    names = _names(n)
    rows, cut = srv._cut_cells([{"file": "5-1", "names": json.dumps(names)}], most)
    kept = json.loads(rows[0]["names"])  # still JSON
    assert kept[0] == names[0] and kept[-1] == names[-1] and cut == 1
    marker = kept[1]
    left = n - (len(kept) - 1)
    assert marker == srv.LIST_LEFT_OUT.format(n=left) and "max_cell_chars" in marker and left > 0
    assert kept[2:-1] == names[n - 1 - len(kept[2:-1]):n - 1]  # the later middle names, in order, up to the last
    if len(kept) > 3 or n == 3:
        assert len(rows[0]["names"]) <= max(most, len(json.dumps([names[0], marker, names[-1]])))


@pytest.mark.parametrize("n", [1, 2])
def test_a_names_list_that_fits_or_has_two_names_is_whole(n):
    # Review of 2bad18d: one name came back as [name, "[-1 names ... left out]", name].
    value = json.dumps(_names(n) if n == 2 else ["/x/" + "a" * 300])
    assert srv._cut_cells([{"names": value}], 20) == ([{"names": value}], 0)
    names = _names(20)
    assert srv._cut_cells([{"names": json.dumps(names)}], 100_000) == ([{"names": json.dumps(names)}], 0)


@pytest.mark.parametrize("names", [
    ["/a/x1.doc", "/a/x2.doc", "/a/x3.doc"],  # the marker is longer than the name it would stand for
    ["/a/x1.doc"] + ["/a/" + "m" * 30 + f"{i}.doc" for i in range(3)] + ["/a/x9.doc"],  # and than these three
])
def test_a_cut_never_drops_names_for_a_longer_marker(names):
    value = json.dumps(names)
    assert srv._cut_cells([{"names": value}], 30) == ([{"names": value}], 0)


def test_a_cut_is_shorter_than_the_value_or_none():
    for n in range(3, 30):
        for most in range(20, 900, 37):
            value = json.dumps(_names(n))
            got = srv._cut_names_list(value, most)
            assert got == value or len(got) < len(value), (n, most)


def test_the_marker_says_this_server_cut_the_list():
    for words in ("between the first and these", "this server's max_cell_chars", "without max_cell_chars"):
        assert words in srv.LIST_LEFT_OUT, words
    assert EVIDENCE not in srv.LIST_LEFT_OUT


# -- 3: columns that leave out a kind's substance -----------------------------------------------------------------------

HTTP = json.dumps({"request": {"size": 120, "sha256": "1" * 64, "preview": "to=x&subject=" + EVIDENCE}})


@pytest.mark.parametrize("analysis, rows, columns, expected", [
    ("pcap", [{"kind": "http exchange", "first": "t", "http": HTTP}, {"kind": "dns", "first": "t", "http": None},
              {"kind": "http exchange", "first": "t", "http": HTTP}], ["kind", "first"], {"http": 2}),
    ("pcap", [{"kind": "dns", "first": "t", "http": None}], ["kind", "first"], None),  # no data there
    ("pcap", [{"kind": "http exchange", "first": "t", "http": HTTP}], ["kind", "http"], None),  # shown
    # Round r1109, item 4: subject now brings body_preview (columns_added), so a column other than subject here.
    ("mail", [{"folder": "f", "subject": "s", "body_preview": EVIDENCE, "body": None}], ["folder"], {"body_preview": 1}),
    ("sticky-notes", [{"user": "a", "text": EVIDENCE}], ["user"], {"text": 1}),
    ("journal", [{"name": "a", "text": EVIDENCE}], ["name"], None),  # not this kind's substance
])
async def test_left_out_substance_is_named_with_its_count(call, monkeypatch, analysis, rows, columns, expected):
    _job(monkeypatch, rows, analysis, [analysis], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", columns=columns)
    assert out.get("substance_left_out") == expected
    if expected:
        note = out["substance_left_out_note"]
        for column, n in expected.items():
            assert f"{column} (data on {n} of the {len(rows)} rows shown)" in note and f'"{column}"' in note
        assert EVIDENCE not in note
    else:
        assert "substance_left_out_note" not in out
    assert "substance_left_out" not in await call("cdexp_job_results", job_id="1-1")  # no columns: every one shown


async def test_left_out_substance_counts_only_the_rows_shown(call, monkeypatch):
    rows = [{"kind": "http exchange", "http": HTTP if i % 2 else None} for i in range(10)]
    _job(monkeypatch, rows, "pcap", ["pcap"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", columns=["kind"], offset=2, limit=4)
    assert out["substance_left_out"] == {"http": 2}
    # Rows the page cannot hold are not counted either (_fit keeps the first).
    rows[:] = [{"kind": "x" * 2000, "http": HTTP} for _ in range(100)]
    out = await call("cdexp_job_results", job_id="1-1", columns=["kind"], limit=100)
    assert 0 < len(out["rows"]) < 100 and out["substance_left_out"] == {"http": len(out["rows"])}


# -- 4: each google-drive job says what only it holds, on its first page too -------------------------------------------

@pytest.mark.parametrize("volume, only", [("2@vss1", srv.DRIVE_ONLY_SHADOW), ("2", srv.DRIVE_ONLY_LIVE)])
async def test_drive_results_first_page_says_what_only_this_job_holds(call, monkeypatch, volume, only):
    _job(monkeypatch, [{"event": EVIDENCE}], "google-drive", ["google-drive"], Volume(volumes=["2", "2@vss1"]),
         place=("pc", volume))
    _generation(monkeypatch)
    if volume == "2":
        srv._remember_run("1-9", "pc", "2@vss1", "google-drive", {})
        _jobs_listed(monkeypatch, [_analysis(1, "google-drive"), _analysis(9, "google-drive", volume="2@vss1")])
    for n, out in enumerate((await call("cdexp_job_results", job_id="1-1"),
                             await call("cdexp_job_results", job_id="1-1", columns=["event"], where={"event": "x"}))):
        # Round r1214: a where's first page names a note the plain first page gave whole.
        assert (out["drive_both_note"] == srv.DRIVE_BOTH_NOTE) if n == 0 else ("drive_both_note" in out["notes_given_on_job"])
        assert out["drive_only_here"] == only
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert "drive_both_note" not in later and "drive_only_here" not in later
    assert (await srv._finished(_done("google-drive", volume=volume)))["drive_only_here"] == only


async def test_a_live_drive_job_with_no_copy_says_nothing_of_one(call, monkeypatch):
    _job(monkeypatch, [{"event": EVIDENCE}], "google-drive", ["google-drive"], Volume(volumes=["2"]))
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    assert "drive_both_note" not in out and "drive_only_here" not in out


def test_the_only_here_notes_name_what_each_side_holds():
    for words in ("cloud and local entry", "signed-in account", "deleted or overwrote"):
        assert words in srv.DRIVE_ONLY_SHADOW, words
    for words in ("sign-out", "deletion of its databases", "sync log"):
        assert words in srv.DRIVE_ONLY_LIVE, words


# -- 5: cost and payoff in the whys --------------------------------------------------------------------------------------

def test_the_declined_whys_give_cost_and_payoff():
    for why in ("search-index", "search-index-indexed-rows", "search-index-indexed-only", "search-index-recovered",
                "search-index-path"):
        assert srv.NEXT_WHY[why].endswith(srv.SEARCH_INDEX_COST), why
    for why in ("sticky-notes", "sticky-notes-run"):
        assert srv.NEXT_WHY[why].endswith(srv.STICKY_COST), why
    assert srv.NEXT_WHY["journal-burn"].endswith(srv.JOURNAL_BURN_COST)
    for cost in (srv.SEARCH_INDEX_COST, srv.STICKY_COST, srv.JOURNAL_BURN_COST):
        assert cost.startswith("; cost: ") and "gives" in cost


async def test_a_sticky_offer_counts_the_files_it_reads(monkeypatch):
    rows = [{"executable": "STIKYNOT.EXE", "path": "/Windows/Prefetch/STIKYNOT.EXE-1.pf"}]
    other = STICKY.replace("/a/", "/b/")
    _job(monkeypatch, rows, "prefetch", ["sticky-notes"], Volume(files=[STICKY, other]))
    out = await srv._finished(_done("prefetch"))
    assert out["next_calls"][0]["why"] == (srv.NEXT_WHY["sticky-notes-run"]
                                           + ". This volume holds 2 such file(s) where it reads them")
    # Rows naming the file itself: the same count, from the same check.
    srv._has_cache.clear()
    srv._job_wanted.clear()
    _job(monkeypatch, [{"path": STICKY}], "lnk", ["sticky-notes"], Volume(files=[STICKY]))
    out = await srv._finished(_done("lnk"))
    assert out["next_calls"][0]["why"] == (srv.NEXT_WHY["sticky-notes"]
                                           + ". This volume holds 1 such file(s) where it reads them")


async def test_a_search_index_offer_gives_the_index_size_where_find_has_it(monkeypatch):
    class Sized(Volume):
        def answer(self, segments, params):
            found, headers = super().answer(segments, params)
            if segments[-1] == "find":
                found = [{**r, "size": 25_000_000} if r["path"] == srv.SEARCH_DB_DEFAULT else r for r in found]
            return found, headers

    row = {"store": "/Users/a/" + EVIDENCE + ".pst", "subject": "s", "folder": "Inbox"}
    _job(monkeypatch, [row], "mail", ["search-index"], Sized(entries=[srv.SEARCH_DB_DEFAULT]))
    out = await srv._finished(_done("mail"))
    assert out["next_calls"][0]["why"] == (srv.NEXT_WHY["search-index"] + ". The index here is 25000000 bytes: about "
                                           "10 s to read at 2.5 MB/s over a network, quicker from a local image")
    srv._has_cache.clear()
    srv._has_facts.clear()
    srv._job_wanted.clear()
    _job(monkeypatch, [row], "mail", ["search-index"], Volume(entries=[srv.SEARCH_DB_DEFAULT]))  # no size listed
    assert (await srv._finished(_done("mail")))["next_calls"][0]["why"] == srv.NEXT_WHY["search-index"]


async def test_the_burn_journal_offer_says_what_it_costs(monkeypatch):
    _burn_rows(monkeypatch, _real_features())
    offer = next(c for c in (await srv._finished(_done("lnk")))["next_calls"] if c["arguments"]["kind"] == "journal")
    assert offer["why"] == srv.NEXT_WHY["journal-burn"] + srv.BURN_LIFECYCLES_WHY
    assert srv.JOURNAL_BURN_COST in offer["why"] and "other names" in offer["why"]


# -- 6: prefetch's refusal gives a time ----------------------------------------------------------------------------------

@pytest.mark.parametrize("measured, words", [
    # Repeated runs (2026-11-03), item 2: the default is 3 s a file, the estimate says so, and names-only follows.
    (None, "The Prefetch folder holds 300 .pf files: at 3.0 s a file (a typical time over a network, an E01 or a "
           "cloud disk; it varies with the source's pace), an estimated 15 minutes; a local image is quicker."
           + srv.PREFETCH_NAMES_ONLY + " To read them all anyway, pass confirm_cost"),
    (0.1, "The Prefetch folder holds 300 .pf files: at 0.1 s a file (measured on this disk by an earlier search_files "
          "here), an estimated under a minute; a local image is quicker."),  # review of 1085ac1: 30 s
    # Review of 2bad18d: never "0.0 s a file"; review of 1085ac1 (D1): the measured time is kept, as "under 0.1 s".
    (0.001, "at under 0.1 s a file (measured on this disk by an earlier search_files here), an estimated under a "
            "minute"),
])
async def test_the_prefetch_refusal_gives_a_time(call, monkeypatch, measured, words):
    started = _runs(monkeypatch, 64 << 30, NEW, 300)
    if measured is not None:
        srv._file_seconds[("meta", "0")] = measured
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch")
    text = str(refused.value)
    assert srv.COST_REFUSED["prefetch"] in text and words in text and not started
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", confirm_cost=cost_token(text))
    assert len(started) == 1


# -- 7: XP's .evt logs and IE history from triage ------------------------------------------------------------------------

XP_FEATURES = ["evtx", "evtx-evt", "browser-history", "browser-index-dat"]
SYSEVENT = "/WINDOWS/system32/config/SysEvent.Evt"
INDEX_DAT = "/Documents and Settings/a/Local Settings/History/History.IE5/index.dat"
EVTX = {"disk": "pc", "volume": "2", "kind": "evtx"}
BROWSER = {"disk": "pc", "volume": "2", "kind": "browser-history"}


@pytest.mark.parametrize("entries, files, features, offered", [
    ([], [SYSEVENT, INDEX_DAT], XP_FEATURES, [EVTX, BROWSER]),
    ([srv.VISTA_LOGS], [SYSEVENT, INDEX_DAT], XP_FEATURES, []),  # Vista or later: evtx reads its own logs
    ([], [INDEX_DAT], XP_FEATURES, [BROWSER]),
    ([], ["/WINDOWS/system32/config/old/SysEvent.Evt", "/x/" + EVIDENCE + "/index.dat"], XP_FEATURES, []),
    ([], [SYSEVENT, INDEX_DAT], ["evtx", "browser-history"], []),  # an older cdexp reads neither
    ([], [SYSEVENT], ["evtx-evt", "browser-index-dat"], []),  # nor the kind itself
])
async def test_xp_logs_and_ie_history_are_offered_where_they_are(monkeypatch, entries, files, features, offered):
    _features(monkeypatch, features)
    volume = Volume(entries=entries, files=files)

    async def get(*segments, params=None):
        return volume.answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])
    out = await srv._next_calls([], "pc", "2", None, also=srv.XP_WHYS)
    assert [c["arguments"] for c in out.get("next_calls", [])] == offered
    whys = {c["arguments"]["kind"]: c["why"] for c in out.get("next_calls", [])}
    assert whys.get("evtx", srv.NEXT_WHY["evtx-evt"]) == srv.NEXT_WHY["evtx-evt"]
    assert whys.get("browser-history", srv.NEXT_WHY["browser-ie"]) == srv.NEXT_WHY["browser-ie"]
    assert EVIDENCE not in json.dumps(out)


@pytest.mark.parametrize("options, offered", [({}, False), ({"providers": ["cdrom"]}, True), ({"ids": [528]}, True)])
async def test_an_xp_offer_is_not_repeated_once_it_ran(monkeypatch, options, offered):
    _features(monkeypatch, XP_FEATURES)
    volume = Volume(files=[SYSEVENT])

    async def get(*segments, params=None):
        return volume.answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    srv._remember_run("1-4", "pc", "2", "evtx", options)
    _jobs_listed(monkeypatch, [_analysis(4, "evtx")])
    out = await srv._next_calls([], "pc", "2", None, also=srv.XP_WHYS)
    assert _kinds(out) == (["evtx"] if offered else [])


async def test_triage_offers_the_xp_calls_on_ntfs(call, monkeypatch):
    asked: list = []

    async def next_calls(rows, disk, volume, analysis=None, job_id=None, summary=None, wanted=None, also=()):
        asked.append(also)
        return {}

    async def get(*segments, params=None):
        if segments == ("disks", "pc"):
            return {"volumes": [{"label": "2", "size": 1 << 20, "fs_type": fs_type}]}, {}
        if segments == ("info",):
            return {"features": []}, {}
        if segments[-1] in ("find", "entry", "ls"):
            return [], {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv, "_next_calls", next_calls)
    monkeypatch.setattr(srv.client, "get", get)
    for fs_type, also in (("ntfs", srv.XP_WHYS), ("fat", ())):
        try:
            await call("cdexp_triage", disk="pc", volume="2")
        except ToolFailed:
            pytest.skip("triage needs more of the volume than this fake answers")
        assert asked[-1] == also


# -- 8: match_hashes names one time offset shared by the matching files ------------------------------------------------

def _hash_jobs(monkeypatch, rows: dict[str, list[dict]]):
    async def job_in(job_id):
        return job_id.split("-")[1]

    async def get(*segments, params=None):
        page = rows[segments[1]][params["offset"]:]
        return {"rows": page, "total": len(rows[segments[1]])}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


def _pairs(n: int, fat_offsets: list[int]) -> dict[str, list[dict]]:
    """n files on FAT (job 1, local) and UDF (job 2, UTC), UTC = local + each offset in minutes."""
    fat, udf = [], []
    for i in range(n):
        digest = f"{i + 1:064x}"
        fat.append({"path": f"orphan@3/{EVIDENCE}{i}.doc", "size": 10, "sha256": digest,
                    "modified": f"2015-03-24 10:{i:02}:44"})
        minutes = 10 * 60 + i + fat_offsets[i]
        udf.append({"path": f"/{EVIDENCE}{i}.doc", "size": 10, "sha256": digest,
                    "modified": f"2015-03-24T{minutes // 60:02}:{minutes % 60:02}:44.000000Z"})
    return {"1": fat, "2": udf}


async def test_one_offset_in_most_groups_is_named(call, monkeypatch):
    _hash_jobs(monkeypatch, _pairs(17, [240] * 16 + [0]))
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert out["time_offset"] == {"a": "1-1", "b": "1-2", "minutes": 240, "files": 16, "of": 16, "compared": 17}
    assert out["time_offset_minutes"] == 240
    note = out["time_offset_note"]
    assert note.startswith("B's times = A's +4:00 in most matching files (16 of the 17 groups compared, of the 16 "
                           "whose modified times differ")
    assert "A is job 1-1, B is job 1-2" in note and "an inference" in note and EVIDENCE not in note
    assert "time_basis_note applies too" in note and out["time_basis_note"] == srv.TIME_BASIS_NOTE
    # The other way round: B's times are A's less 4 hours.
    out = await call("cdexp_match_hashes", job_ids=["1-2", "1-1"])
    assert out["time_offset_minutes"] == -240 and "B's times = A's -4:00" in out["time_offset_note"]


async def test_a_few_differing_groups_among_many_equal_are_not_most(call, monkeypatch):
    # Review of 2bad18d: 97 equal groups and 3 at +60 minutes read as "most matching files".
    _hash_jobs(monkeypatch, _pairs(60, [0] * 57 + [60] * 3))
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert out["time_offset"]["compared"] == 60 and out["time_offset"]["files"] == 3
    note = out["time_offset_note"]
    assert "most" not in note and "some matching files only (3 of the 60 groups compared" in note
    assert "no offset of the sides as a whole" in note


async def test_the_basis_sentence_is_for_the_reported_pair(call, monkeypatch):
    # A third job's local rows make other groups mixed; jobs 1 and 2 here are both UTC.
    rows = _pairs(4, [60] * 4)
    for row in rows["1"]:
        row["modified"] = row["modified"].replace(" ", "T") + "Z"
    rows["3"] = [{"path": f"/z{i}", "size": 10, "sha256": f"{i + 100:064x}", "modified": "2015-03-24 10:00:00"}
                 for i in range(2)]
    rows["1"] += [{"path": f"/y{i}", "size": 10, "sha256": f"{i + 100:064x}", "modified": "2015-03-24T10:00:00Z"}
                  for i in range(2)]
    _hash_jobs(monkeypatch, rows)
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2", "1-3"])
    assert out["time_basis_note"] and out["time_offset"]["b"] == "1-2"
    assert "time_basis_note applies" not in out["time_offset_note"]


@pytest.mark.parametrize("offsets, named", [
    ([240, 240, 240], True),  # three: enough
    ([240, 240], False),  # two: not
    ([240] * 8 + [60, 120], True),  # 8 of 10 is 80%
    ([240] * 7 + [60, 120, 180], False),  # 7 of 10
    ([0] * 5, False),  # no difference
    ([1] * 5, True),  # a minute is an amount
])
async def test_the_offset_needs_three_files_and_most_of_them(call, monkeypatch, offsets, named):
    _hash_jobs(monkeypatch, _pairs(len(offsets), offsets))
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert ("time_offset_note" in out) is named and ("time_offset_minutes" in out) is named


async def test_one_basis_still_gets_the_offset_without_the_basis_sentence(call, monkeypatch):
    rows = _pairs(4, [60] * 4)
    for row in rows["1"]:
        row["modified"] = row["modified"].replace(" ", "T") + "Z"
    _hash_jobs(monkeypatch, rows)
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert out["time_offset_minutes"] == 60 and "time_basis_note" not in out
    assert "time_basis_note applies" not in out["time_offset_note"]


async def test_zoned_times_are_compared_in_utc(call, monkeypatch):
    # The same instants, one side written with -04:00 and the other with Z: no offset between them.
    rows = _pairs(4, [0] * 4)
    for fat, udf in zip(rows["1"], rows["2"]):
        hour = int(udf["modified"][11:13])
        fat["modified"] = f"{udf['modified'][:11]}{hour - 4:02}{udf['modified'][13:19]}-04:00"
    _hash_jobs(monkeypatch, rows)
    assert "time_offset_note" not in await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])


async def test_differences_of_seconds_are_no_offset(call, monkeypatch):
    # B 10 s after A in every file: past FAT's 2 s, but 0 minutes, which names nothing.
    rows = _pairs(5, [0] * 5)
    for udf in rows["2"]:
        udf["modified"] = udf["modified"].replace(":44.000000Z", ":54.000000Z")
    _hash_jobs(monkeypatch, rows)
    assert "time_offset_note" not in await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])


# -- cdexp main's round-30 items, adopted -----------------------------------------------------------------------------

async def test_the_http_note_points_at_cdexps_requests_with_bodies(call, monkeypatch):
    rows = [{"kind": "http exchange", "first": "t", "http": HTTP}]
    summary = {"notes": ["1 request(s) carry a body, which their http exchange row's `http` column gives"]}
    _job(monkeypatch, rows, "pcap", ["pcap"], FsVolume("ntfs"), summary=summary)
    out = await call("cdexp_job_results", job_id="1-1", columns=["kind"])
    assert out["substance_left_out_note"].endswith(srv.PCAP_BODIES_POINTER)
    _job(monkeypatch, rows, "pcap", ["pcap"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", columns=["kind"])
    assert not out["substance_left_out_note"].endswith(srv.PCAP_BODIES_POINTER)


def test_cdexps_round_30_outputs_are_named_in_help():
    assert "only from the Eventlog provider" in srv.EVTX_IDS_NOTE and "summary.events" in srv.EVTX_IDS_NOTE
    assert len(srv.ANALYSIS_HELP["evtx"]) < 1300  # the help stays short: the note rides on every finished evtx job
    assert "time_offset_minutes" in srv.ANALYSIS_HELP["diff"]
    assert "last_logon" in srv.cdexp_system.__doc__ and "unpaired" in srv.cdexp_usb.__doc__


async def test_the_check_image_refusal_says_a_cancel_takes_effect(call, monkeypatch):
    _image_disk(monkeypatch, 50 << 30, REMOTE)
    with pytest.raises(ToolFailed, match="cdexp_cancel_job takes effect at each report"):
        await call("cdexp_run_analysis", disk="w10", kind="check-image")
