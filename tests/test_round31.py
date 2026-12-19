"""Fixes from eval round 31: the diff and journal help suggest no exclude pattern that drops the Recycle Bin; a
shadow copy's google-drive job carries its first rows; a journal that left the burn staging files out offers the
staging journal again; sticky-notes rows say they are the note's own words; clock-changes is offered from a zone
change and from evtx; XP's evtx offer names its payoff; a raw search's estimate reads the range's first bytes, or
assumes a local pace for a local source; unknown columns get their nearest names."""
from __future__ import annotations

import asyncio
import json
import re

import pytest
from conftest import ToolFailed
from test_round26 import EVIDENCE, Volume, _done, _features, _job, _kinds
from test_round27 import FsVolume
from test_round28 import _analysis, _generation, _jobs_listed, _real_features
from test_round29 import LIFECYCLES_BURN

import clouddiskexplorer_mcp.server as srv

REAL_PROBE = srv._probe_pace  # conftest stubs it in every test; the tests of item 7 put it back


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: no suggested exclude pattern drops the Recycle Bin --------------------------------------------------------------

RECYCLED = ("/$Recycle.Bin", "/$Recycle.Bin/S-1-5-21-1-2-3-1000/$RABC123.docx",
            "/$RECYCLE.BIN/S-1-5-21-1-2-3-1000/$IABC123.docx")
METADATA = ("/$MFT", "/$MFTMirr", "/$LogFile", "/$Volume", "/$AttrDef", "/$Bitmap", "/$Boot", "/$BadClus:$Bad",
            "/$Secure:$SDS", "/$UpCase", "/$UpCase:$Info", "/$Extend", "/$Extend/$UsnJrnl:$J", "/$Extend/$RmMetadata")


APPDATA_EVIDENCE = ("/Users/u/AppData/Local/Microsoft/Windows/Burn/Burn/DAT00001.tmp",
                    "/Users/u/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt",
                    "/Users/u/AppData/Local/Google/Drive/user_default/snapshot.db")


def _suggested(text: str) -> list[str]:
    """The quoted path patterns a help text suggests (its warnings against "/$*" and "*/AppData/*" taken out)."""
    return re.findall(r'"([/*][^"]*)"', text.replace(srv.APPDATA_EVIDENCE, ""))


@pytest.mark.parametrize("text", [srv.ANALYSIS_HELP["diff"], srv.DIFF_NARROW_NOTE, srv.CAPPED_JOURNAL])
def test_no_suggested_exclude_pattern_drops_the_recycle_bin(text):
    patterns = _suggested(text)
    assert patterns
    for pattern in patterns:
        rx = srv._name_pattern(pattern, ascii_case=False)  # as cdexp matches exclude: the whole path, any case
        assert not any(rx.fullmatch(path) for path in RECYCLED), pattern
        # Review of bed4218: nor AppData's evidence ("*/AppData/*" had been suggested).
        assert not any(rx.fullmatch(path) for path in APPDATA_EVIDENCE), pattern


def test_the_metadata_patterns_leave_out_ntfs_metadata_only():
    for pattern in srv.NTFS_METADATA_EXCLUDE:
        assert not any(srv._name_pattern(pattern, ascii_case=False).fullmatch(p) for p in RECYCLED), pattern
    for path in METADATA:
        assert any(srv._name_pattern(p, ascii_case=False).fullmatch(path) for p in srv.NTFS_METADATA_EXCLUDE), path
    for text in (srv.ANALYSIS_HELP["diff"], srv.DIFF_NARROW_NOTE):
        assert srv.WINDOWS_DIFF_EXCLUDE_TEXT in text and srv.APPDATA_EVIDENCE in text
        assert '"], "/' not in text  # one list (review of bed4218: the metadata list, then more patterns after it)
    assert json.loads(srv.WINDOWS_DIFF_EXCLUDE_TEXT)[:len(srv.NTFS_METADATA_EXCLUDE)] == list(srv.NTFS_METADATA_EXCLUDE)
    assert ('not "/$*", which drops /$Recycle.Bin too, nor "*/AppData/*": AppData holds evidence'
            in srv.APPDATA_EVIDENCE)


# -- 2: a shadow copy's google-drive job carries its first rows ---------------------------------------------------------

def _drive(monkeypatch, rows, volume="2@vss1"):
    _job(monkeypatch, rows, "google-drive", ["google-drive"], Volume(volumes=["2", "2@vss1"]), place=("pc", volume))
    _generation(monkeypatch)

    async def job(_job_id):
        return _done("google-drive", volume=volume)

    monkeypatch.setattr(srv, "_job", job)


async def test_a_shadow_copys_drive_job_carries_its_first_rows(call, monkeypatch):
    rows = [{"source": "snapshot.db", "path": f"/{EVIDENCE}/{i}.docx", "removed": i % 2 == 0} for i in range(48)]
    _drive(monkeypatch, rows)
    for out in (await srv._finished(_done("google-drive", volume="2@vss1")),
                await call("cdexp_job_status", job_id="1-1")):
        assert out["rows_here"] == rows[:srv.DRIVE_ROWS_HERE] and srv.DRIVE_ROWS_HERE == 20
        assert out["rows_here_note"] == srv.DRIVE_ROWS_NOTE.format(n=20, total=48)
        assert out["drive_only_here"] == srv.DRIVE_ONLY_SHADOW
    assert "cdexp_job_results gives the rest from offset 20" in out["rows_here_note"]
    rows[:] = rows[:12]
    out = await srv._finished(_done("google-drive", volume="2@vss1"))
    assert out["rows_here"] == rows and out["rows_here_note"] == srv.DRIVE_ROWS_ALL_NOTE.format(total=12)


async def test_a_live_drive_job_of_many_rows_carries_none(monkeypatch):
    _drive(monkeypatch, [{"event": EVIDENCE}] * 30, volume="2")
    out = await srv._finished(_done("google-drive", volume="2"))
    assert "rows_here" not in out and "rows_here_note" not in out


async def test_drive_rows_are_fitted_to_the_page(call, monkeypatch):
    rows = [{"path": "x" * 4000} for _ in range(40)]
    _drive(monkeypatch, rows)
    out = await call("cdexp_job_status", job_id="1-1")
    assert 0 < len(out["rows_here"]) < 20 and srv._sent_bytes(out) <= srv.PAGE_BUDGET
    assert out["rows_here_note"] == srv.DRIVE_ROWS_NOTE.format(n=len(out["rows_here"]), total=40)
    rows[:] = [{"path": "x" * srv.PAGE_BUDGET}] * 8
    out = await srv._finished(_done("google-drive", volume="2@vss1"))
    assert "rows_here" not in out and out["rows_here_note"] == srv.FEW_ROWS_CUT_NOTE


# -- 3: a journal that left the staging files out offers the staging journal again --------------------------------------

CDROM_ROWS = [{"provider": "cdrom", "event_id": 133, "time": "2015-03-24T21:32:21Z"}]
DESKTOP = {"under": f"/Users/{EVIDENCE}/Desktop", "lifecycles": True}  # round 31's journal, as the agent ran it


async def _cdrom_seen(monkeypatch):
    """The cdrom evtx job's status was read (it offers the staging journal); job 1-1's rows' cache is cleared."""
    srv._job_wanted.clear()
    _job(monkeypatch, CDROM_ROWS, "evtx", _real_features(), FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    out = await srv._finished(_done("evtx"))
    assert LIFECYCLES_BURN in [c["arguments"] for c in out["next_calls"]]
    srv._job_wanted.clear()


def _journal(monkeypatch, options, rows=None):
    """Job 1-1 is a journal this server started with `options`, done (and listed so) on pc 2."""
    _job(monkeypatch, rows or [{"path": f"/Users/{EVIDENCE}/Desktop/a.docx", "name": "a.docx"}], "journal",
         _real_features(), FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    srv._remember_run("1-1", "pc", "2", "journal", options)
    srv._remember_options("1-1", options)
    _jobs_listed(monkeypatch, [_analysis(1, "journal")])


async def test_a_journal_under_another_folder_offers_the_staging_journal_again(call, monkeypatch):
    await _cdrom_seen(monkeypatch)
    _journal(monkeypatch, DESKTOP)
    for out in (await srv._finished(_done("journal")), await call("cdexp_job_results", job_id="1-1"),
                await call("cdexp_job_results", job_id="1-1", columns=["name"])):
        offer = next(c for c in out["next_calls"] if c["arguments"]["kind"] == "journal")
        assert offer["arguments"] == LIFECYCLES_BURN
        assert offer["why"].startswith(srv.NEXT_WHY["journal-burn"] + srv.BURN_LIFECYCLES_WHY)
        assert offer["why"].endswith(". An earlier journal run here was limited by `under` (to one folder); "
                                     + srv.NARROWER_TAIL["journal-burn"])
        assert out["next_calls_note"] == srv.NEXT_CALLS_NOTE and EVIDENCE not in json.dumps(out["next_calls"])
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert "next_calls" not in later


async def test_the_staging_journal_is_not_offered_again_without_cause(call, monkeypatch):
    # No cdrom records or staging folder seen on the volume: nothing.
    _journal(monkeypatch, DESKTOP)
    assert "next_calls" not in await srv._finished(_done("journal"))
    # Seen, but the journal ran with the staging names: covered.
    await _cdrom_seen(monkeypatch)
    _journal(monkeypatch, LIFECYCLES_BURN["options"])
    assert "next_calls" not in await srv._finished(_done("journal"))
    # Seen, and a journal over the whole volume (or one whose options this server does not know): not offered.
    srv._job_wanted.clear()
    _journal(monkeypatch, {"lifecycles": True, "under": "/Users"})
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")
    srv._job_options.clear()
    srv._job_wanted.clear()
    _journal(monkeypatch, DESKTOP)
    srv._job_options.clear()
    assert "next_calls" not in await srv._finished(_done("journal"))


async def test_the_burn_seen_is_per_volume(monkeypatch):
    await _cdrom_seen(monkeypatch)
    assert srv._burn_seen == {("pc", "2"): True}
    _journal(monkeypatch, DESKTOP)
    out = await srv._finished(_done("journal", volume="3"))  # another volume's journal: the job's own disk and volume
    assert "next_calls" not in out


@pytest.mark.parametrize("options, leaves_out", [
    (DESKTOP, True),
    ({"under": "/Windows"}, True),
    ({"under": "/"}, False), ({}, False), ({"under": "/Users"}, False), ({"under": "Users/x"}, False),
    ({"under": "\\Users\\x\\AppData\\Local"}, True),  # review of bed4218: cdexp keeps a backslash in a name
    # Round 32, item 1: the working files are made in the user's AppData/Local/Temp, not in Burn/Burn.
    ({"under": "/Users/x/AppData/Local/Microsoft/Windows/Burn/Burn"}, True),
    ({"under": "/Users/x/AppData/Local/Microsoft/Windows/Burn/Burn/sub"}, True),
    ({"under": "/Users/x/AppData/Local/Temp"}, False), ({"under": "/Users/x/AppData/Local"}, False),
    ({"under": "/Users/x/AppData/Local/Microsoft/Windows/Burnt"}, True),
    ({"under": "/Documents and Settings/x"}, False),
    ({"name": "DAT*.tmp"}, True), ({"name": ["*.TMP"]}, False), ({"name": ["dat*.tmp", "fil*", "POST?????.tmp"]}, False),
    ({"name": ["DAT*.tmp", "FIL*.tmp"]}, True), ({"name": "*.docx"}, True),
    ({"exclude": ["*/AppData/*"]}, True), ({"exclude": ["*/Desktop/*"]}, False), ({"exclude": ["*.TMP"]}, True),
    ({"exclude": ["/Users/informant/*"]}, True), ({"exclude": ["/USERS/Informant/AppData/Local/*"]}, True),
    ({"exclude": ["/Users/informant/Desktop/*"]}, False), ({"name": ""}, False), ({"name": ["", "*.tmp"]}, False),
    ({"ref": "5-1"}, True), ({"since": "2015-03-24T00:00:00Z", "reason": ["FILE_DELETE"]}, False),
])
def test_which_journal_options_leave_the_staging_files_out(options, leaves_out):
    assert srv._journal_leaves_out_burn(options) is leaves_out


# -- 4: sticky-notes rows are the note's own words -----------------------------------------------------------------------

STICKY_ROW = {"path": "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt", "text": EVIDENCE,
              "id_time": "2015-03-24T18:31:17Z", "created": "2015-03-24T18:31:17Z", "source": "storage"}


async def test_sticky_rows_say_they_are_the_notes_own_words(call, monkeypatch):
    _job(monkeypatch, [STICKY_ROW], "sticky-notes", ["sticky-notes"], FsVolume("ntfs"))
    out = await srv._finished(_done("sticky-notes"))
    assert out["rows_here"] == [STICKY_ROW] and out["sticky_note"] == srv.STICKY_ROWS_NOTE
    for kwargs in ({}, {"columns": ["text", "created"]}):
        assert (await call("cdexp_job_results", job_id="1-1", **kwargs))["sticky_note"] == srv.STICKY_ROWS_NOTE
    # Round r1214: a where's first page names it once a page gave it whole.
    where = await call("cdexp_job_results", job_id="1-1", offset=0, where={"text": EVIDENCE})
    assert "sticky_note" in where["notes_given_on_job"]
    for words in ("own content", "as its user wrote it", "id_time", "a finding to report, with its times"):
        assert words in srv.STICKY_ROWS_NOTE, words
    assert EVIDENCE not in srv.STICKY_ROWS_NOTE


@pytest.mark.parametrize("analysis, row", [("sticky-notes", {**STICKY_ROW, "text": ""}),
                                           ("sticky-notes", {**STICKY_ROW, "text": None}),
                                           ("mail", {"text": EVIDENCE})])
async def test_no_sticky_note_without_a_notes_text(call, monkeypatch, analysis, row):
    _job(monkeypatch, [row], analysis, [analysis], FsVolume("ntfs"))
    assert "sticky_note" not in await srv._finished(_done(analysis))
    assert "sticky_note" not in await call("cdexp_job_results", job_id="1-1")


# -- 5: clock-changes offered from a zone change and from evtx ----------------------------------------------------------

def _zone(monkeypatch, found, vista=True, features=("timezone", "clock-changes")):
    _features(monkeypatch, list(features))
    volume = FsVolume("ntfs", entries=[srv.VISTA_LOGS] if vista else [])

    async def get(*segments, params=None):
        if segments[-1] == "timezone":
            return {"found": json.loads(json.dumps(found))}, {}
        if segments == ("jobs",):
            return [], {}
        return volume.answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)


CLOCK_CALL = {"disk": "pc", "volume": "2", "kind": "clock-changes"}
RUN_A = {"zone": EVIDENCE + " A", "offset": -480, "first": "1426982400000000000", "last": "1426982400000000000",
         "first_record": 521, "last_record": 521, "events": 1}
RUN_B = {**RUN_A, "zone": EVIDENCE + " B", "offset": 0, "first_record": 646, "last_record": 1464}
CHANGED = {"last_seen": "1426982400000000000", "last_record": 521, "first_after": "1427068800000000000",
           "first_record_after": 646}


@pytest.mark.parametrize("finding, offered", [
    ({"history": [RUN_A, RUN_B]}, True),
    ({"history": [RUN_B]}, False),
    ({"history": [RUN_B, RUN_B]}, False),
    ({"history": [{**RUN_B, "out_of_order": 646}]}, True),
    ({"earlier": [{"remains": "x", "changed": CHANGED}]}, True),
    ({"earlier": [{"remains": "x", "candidates": [{"name": "y"}]}]}, False),
    ({}, False),
])
async def test_a_zone_change_offers_clock_changes(call, monkeypatch, finding, offered):
    found = [{"source": "Windows registry", "location": "system", "name": EVIDENCE, "standard_offset": 0, **finding}]
    _zone(monkeypatch, found)
    out = await call("cdexp_timezone", disk="pc", volume="2")
    assert ([c["arguments"] for c in out.get("next_calls", [])] == [CLOCK_CALL]) is offered
    if offered:
        why = out["next_calls"][0]["why"]
        assert why == srv.NEXT_WHY["clock-changes-zone"] and EVIDENCE not in why
        assert out["clock_note"] == srv.CLOCK_NOTE  # the note stays beside the call
    # Round r1212, item 20: the change flagged first, by index, whatever the offer.
    assert (list(out)[1:3] == ["zone_changed", "zone_changed_note"] and out["zone_changed"] == [0]) is offered
    assert ("zone_changed" in out) is offered


@pytest.mark.parametrize("vista, features", [(False, ("timezone", "clock-changes")), (True, ("timezone",))])
async def test_no_clock_changes_offer_without_the_logs_or_the_feature(call, monkeypatch, vista, features):
    found = [{"source": "Windows registry", "location": "elsewhere", "name": EVIDENCE},
             {"source": "Windows registry", "location": "system", "name": EVIDENCE, "history": [RUN_A, RUN_B]}]
    _zone(monkeypatch, found, vista=vista, features=features)
    out = await call("cdexp_timezone", disk="pc", volume="2")
    assert "next_calls" not in out
    assert out["zone_changed"] == [1]  # round r1212, item 20: flagged with no offer, by its index


async def test_a_finished_evtx_offers_clock_changes_once(monkeypatch):
    _job(monkeypatch, [{"provider": "Microsoft-Windows-Kernel-General", "event_id": 12}], "evtx",
         ["evtx", "clock-changes"], FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    out = await srv._finished(_done("evtx"))
    assert [c["arguments"] for c in out["next_calls"]] == [CLOCK_CALL]
    assert out["next_calls"][0]["why"] == srv.NEXT_WHY["clock-changes"] and out["clock_note"] == srv.CLOCK_NOTE
    for words in ("4616", "the process and account", "cost: one pass over the System and Security logs"):
        assert words in out["next_calls"][0]["why"], words
    # Not repeated once it has run (or runs).
    srv._remember_run("1-4", "pc", "2", "clock-changes", {})
    _jobs_listed(monkeypatch, [_analysis(1, "evtx"), _analysis(4, "clock-changes", "running")])
    assert "next_calls" not in await srv._finished(_done("evtx"))


@pytest.mark.parametrize("vista, features", [(False, ["evtx", "clock-changes"]), (True, ["evtx"])])
async def test_an_evtx_offers_no_clock_changes_on_xp_or_without_the_feature(monkeypatch, vista, features):
    _job(monkeypatch, [{"provider": "x"}], "evtx", features, FsVolume("ntfs", entries=[srv.VISTA_LOGS] if vista else []))
    _generation(monkeypatch)
    assert "clock-changes" not in _kinds(await srv._finished(_done("evtx")))


async def test_a_cdrom_evtx_offers_the_staging_journal_and_clock_changes(monkeypatch):
    _job(monkeypatch, CDROM_ROWS, "evtx", _real_features(), FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    assert _kinds(await srv._finished(_done("evtx"))) == ["journal", "clock-changes"]


# -- 6: XP's evtx offer names its payoff ---------------------------------------------------------------------------------

def test_the_xp_evtx_why_names_what_the_logs_answer():
    why = srv.NEXT_WHY["evtx-evt"]
    assert ("XP's System log can name the machine's network configuration (DHCP leases with IP addresses) and "
            "services; its Security log logons") in why
    assert "cost:" in why


# -- 7: a raw search's estimate --------------------------------------------------------------------------------------------

def _disk(monkeypatch, description: str, chunks, pause: float = 0.0):
    """Disk d of 64 GiB whose source cdexp describes as `description`; its raw reads give `chunks` (bytes), each
    after `pause` seconds; the probes made are listed."""
    probes: list = []

    async def range_size(_disk, _volume, _offset, _deadline=None):
        return 64 << 30

    async def raw(_disk, _volume, offset, length):
        probes.append((offset, length))
        for chunk in chunks:
            if isinstance(chunk, Exception):
                raise chunk
            await asyncio.sleep(pause)
            yield chunk

    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "d", "description": description}], {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv, "_raw_chunks", raw)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_probe_pace", REAL_PROBE)
    return probes


REMOTE = "https://example.org/images/" + EVIDENCE + ".E01"
LOCAL = "/Volumes/case/" + EVIDENCE + ".E01"


async def test_a_quick_probe_lets_a_search_start(monkeypatch):
    # Round 31: 2.7 GiB refused at "about 20 minutes"; confirmed, it took 71 s.
    probes = _disk(monkeypatch, REMOTE, [b"\0" * (4 << 20)] * 4)
    assert await srv._search_too_costly("d", "0", 1 << 30, 2_930_704_384, 300) is None
    assert probes == [(1 << 30, srv.PROBE_BYTES)]  # the range's own first bytes


async def test_a_slow_probe_gives_its_pace_as_an_estimate(monkeypatch):
    monkeypatch.setattr(srv, "PROBE_SECONDS", 1.0)
    _disk(monkeypatch, REMOTE, [b"x" * (1 << 20)] * 16, pause=0.25)
    text = await srv._search_too_costly("d", "0", 0, 2_930_704_384, 300)
    found = re.search(r"At about ([0-9.]+) MB/s, estimated from reading ([0-9.]+) MiB of the range just now \(the "
                      r"pace can differ across a range: an E01's zero-filled or compressible areas read faster than "
                      r"its data\), it takes about \d+ minutes\. At that pace", text)
    assert found, text
    assert 2 <= float(found[1]) <= 6 and float(found[2]) in (3.0, 4.0)
    assert "a local image is quicker" not in text and srv.SEARCH_TOKEN_BINDS in text
    assert not any(s in text for s in srv.SOURCE_PLACE_NOTE.values()) and EVIDENCE not in text


@pytest.mark.parametrize("chunks", [[srv.CdexpApiError(500, "internal", "no")], [b"x" * 1000]])
async def test_without_a_probe_the_pace_is_by_the_sources_place(monkeypatch, chunks):
    probes = _disk(monkeypatch, REMOTE, chunks)
    text = await srv._search_too_costly("d", "0", 0, 4 << 30, 300)
    assert probes and ("d", "0") not in srv._probed_pace  # a failed probe is not kept
    assert "about 2.5 MB/s, a typical pace over a network" in text and "a local image is quicker" in text
    assert text.endswith(srv.SEARCH_TOKEN_BINDS + ". " + srv.SOURCE_PLACE_NOTE["remote"])
    probes = _disk(monkeypatch, LOCAL, chunks)
    text = await srv._search_too_costly("d", "0", 0, 5 << 30, 300)
    assert not probes  # over 4 GiB: refused whatever the pace, so not probed
    assert "At about 40 MB/s, estimated for a local source with no pace measured here, it takes about 2 minutes" in text
    assert "a local image is quicker" not in text and text.endswith(srv.SEARCH_TOKEN_BINDS)
    assert srv.SEARCH_LOCAL_RATE == 40_000_000  # round 31: 2,930,704,384 bytes in 71 s


async def test_a_measured_pace_or_a_token_needs_no_probe(monkeypatch):
    probes = _disk(monkeypatch, REMOTE, [b"\0" * (16 << 20)])
    srv._search_pace[("d", "0")] = 1e6
    text = await srv._search_too_costly("d", "0", 0, 5 << 30, 300)
    assert "the pace measured on this disk" in text and not probes
    del srv._search_pace[("d", "0")]
    token = re.search(r"confirm_cost_token: (cost-[0-9a-f]{12})", text)[1]
    assert await srv._search_too_costly("d", "0", 0, 5 << 30, 300, token) is None and not probes


def test_the_token_is_said_to_bind_the_range_not_the_pattern():
    assert "not the pattern" in srv.SEARCH_TOKEN_BINDS and "disk, volume and range" in srv.SEARCH_TOKEN_BINDS


# -- 8: unknown columns get the nearest names ------------------------------------------------------------------------------

LNK_COLUMNS = ["arguments", "deleted", "drive_type", "id_list_path", "lnk", "lnk_accessed", "lnk_created",
               "lnk_modified", "network_share", "relative_path", "target_created", "target_modified", "target_path"]


async def test_unknown_columns_name_the_nearest(call, monkeypatch):
    _job(monkeypatch, [dict.fromkeys(LNK_COLUMNS, EVIDENCE)], "lnk", ["lnk"], FsVolume("ntfs"))
    # Round r1219, item 12: lnk_btime, lnk_mtime and target_mtime are read as lnk's columns now (COLUMN_ALIASES).
    read = await call("cdexp_job_results", job_id="1-1", columns=["lnk_btime", "lnk_mtime", "target_mtime"])
    assert read["columns_read_as"] == {"lnk_btime": "lnk_created", "lnk_mtime": "lnk_modified",
                                       "target_mtime": "target_modified"}
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_job_results", job_id="1-1", where={"lnk_ctme": "x", "zzzz": "y"})
    text = str(refused.value)
    assert "nearest columns" in text and "'zzzz'" in text and EVIDENCE not in text
    with pytest.raises(ToolFailed, match=r"nearest columns: 'network_path': network_share"):
        await call("cdexp_job_results", job_id="1-1", where={"network_path": "x"})
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_job_results", job_id="1-1", columns=["qqqq"])
    assert "nearest" not in str(refused.value)


def test_nearest_reads_a_json_keys_column():
    assert srv._nearest_columns(["dta.Name"], {"data", "time"}) == "; nearest columns: 'dta.Name': data"


# -- review of bed4218: the probe is bounded, kept, and held to the search's own pace -----------------------------------

async def test_a_probe_reads_no_more_than_the_span_or_max_seconds(monkeypatch):
    monkeypatch.setattr(srv, "PROBE_SECONDS", 30.0)
    probes = _disk(monkeypatch, REMOTE, [b"x" * (1 << 20)] * 16, pause=0.3)
    loop = asyncio.get_running_loop()
    began = loop.time()
    text = await srv._search_too_costly("d", "0", 0, 3 << 30, 1)  # max_seconds 1: the probe stops after 1 s
    assert loop.time() - began < 3 and "estimated from reading" in text
    assert probes == [(0, srv.PROBE_BYTES)]
    seen = []

    async def raw(_d, _v, offset, length):
        seen.append(length)
        yield b"x" * length

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    assert (await srv._probe_pace("d", "0", 0, 500_000))[1] == 500_000 and seen == [500_000]  # a span under 16 MiB


async def test_a_probed_pace_is_kept_for_the_disk(monkeypatch):
    monkeypatch.setattr(srv, "PROBE_SECONDS", 1.0)
    probes = _disk(monkeypatch, REMOTE, [b"x" * (1 << 20)] * 16, pause=0.25)
    first = await srv._search_too_costly("d", "0", 0, 2_930_704_384, 300)
    assert "of the range just now" in first and len(probes) == 1 and srv._probed_pace[("d", "0")][1] >= 3 << 20
    again = await srv._search_too_costly("d", "0", 1 << 20, 2_930_704_384, 300)
    assert len(probes) == 1 and "this volume in an earlier probe here" in again
    assert ("d", "0") not in srv._search_pace  # a probe is not a search's measured pace


async def test_a_probed_pace_is_held_to_the_searchs_own(monkeypatch):
    # Review of bed4218: 16 MiB read in 0.08 s (200 MB/s) let 4 GiB start with max_seconds 60; the Searcher alone
    # scans at about 70-120 MB/s.
    _disk(monkeypatch, REMOTE, [b"\0" * (1 << 20)] * 16)
    text = await srv._search_too_costly("d", "0", 0, 4 << 30, 30)
    assert text and f"At about {srv.SEARCH_SCAN_RATE / 1e6:.2f} MB/s" in text
    assert f"(held to {srv.SEARCH_SCAN_RATE / 1e6:.0f} MB/s, about what the search itself scans)" in text
    srv._probed_pace.clear()
    assert await srv._search_too_costly("d", "0", 0, 4 << 30, 60) is None  # 107 s at 40 MB/s, within 2 x 60


# -- item 5: cdexp main's round 31 adoptions ------------------------------------------------------------------------------

AFF4_IMAGE = "AFF4 image (deflate/snappy, 2 files of a striped set, by Evimetry 3.0; serial 'S1'; acquired '2020-01-01')"
AFF4_EVIDENCE = [{"key": "make", "value": "ATA"}, {"key": "serial number", "value": "S1"},
                 {"key": "case", "value": EVIDENCE + " case"}, {"key": "case number", "value": EVIDENCE + "-7"},
                 {"key": "evidence number", "value": EVIDENCE + "-E1"}, {"key": "examiner", "value": EVIDENCE + " X"},
                 {"key": "made by", "value": "Evimetry 3.0"},
                 {"key": "stream", "value": "aff4://s: 1024 bytes, 32768-byte chunks, deflate; SHA1 aa (of the stream)"}]


@pytest.mark.parametrize("evidence", [None, AFF4_EVIDENCE])
async def test_check_image_of_a_large_remote_aff4_is_refused(call, monkeypatch, evidence):
    from test_round30 import _image_disk
    started = _image_disk(monkeypatch, 50 << 30, "https://example.org/x.aff4", AFF4_IMAGE, evidence)
    with pytest.raises(ToolFailed, match="not started: check-image"):
        await call("cdexp_run_analysis", disk="w10", kind="check-image")
    assert not started
    assert srv._checked_image({"image": AFF4_IMAGE}) and not srv._checked_image({"image": "fixed VHD, 1 GiB"})


def test_a_blind_aff4_hides_its_case_labels(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    info = srv._blind_info({"image": AFF4_IMAGE, "evidence": [dict(e) for e in AFF4_EVIDENCE]})
    values = {e["key"]: e["value"] for e in info["evidence"]}
    for key in ("case", "case number", "evidence number", "examiner"):
        assert values[key] == srv.HIDDEN_LABEL, key
    assert values["serial number"] == "S1" and values["made by"] == "Evimetry 3.0" and EVIDENCE not in json.dumps(info)
    # A check-image report's case line, as text and as JSON.
    assert EVIDENCE not in srv._TEXT_LABELS.sub(lambda m: m[1] + ": x", f"case: {EVIDENCE} case\n")
    assert srv._JSON_LABELS.match(f'  "case": "{EVIDENCE}",') and srv._LABEL_START.match("case: x")


def test_cdexps_round_31_columns_are_in_the_help():
    h = srv.ANALYSIS_HELP
    for kind, words in (
            ("pcap", ("pcap-request-status", "request (METHOD path)", "status (the response's status line")),
            ("journal", ("journal-replacements", "on the records too", "file_now")),
            ("text-logs", ("kind continuation", "summary.continued")),
            ("browser-history", ('"UTC-05:00 then"', "summary.local_offsets")),
            ("exif", ("latitude_dms, longitude_dms", "evidence: untrusted text")),
            ("ext-deleted", ("link_target", "untrusted")),
            ("search-index", ("on_volume (feature search-index-on-volume", "yes", "deleted", "no longer holds"))):
        for w in words:
            assert w in h[kind], (kind, w)
    assert "summary.clearings_checked" in srv.EVTX_IDS_NOTE and len(h["evtx"]) < 1300
    assert "879340b" in srv.cdexp_system.__doc__ and "sam_user" in srv.cdexp_system.__doc__
    assert "volume-metadata-local" in srv.cdexp_volume_info.__doc__ and "KEY_local" in srv.cdexp_volume_info.__doc__
    assert srv.SUBSTANCE_COLUMNS["pcap"] == ("http", "request", "status")


@pytest.mark.parametrize("declared", [True, False])
async def test_the_search_index_offer_says_what_on_volume_adds_where_declared(monkeypatch, declared):
    from test_round26 import OST, _mail
    features = ["search-index"] + (["search-index-on-volume"] if declared else [])
    _job(monkeypatch, [_mail(OST)], "mail", features, Volume(entries=[srv.SEARCH_DB_DEFAULT]))
    _generation(monkeypatch)
    why = (await srv._finished(_done("mail")))["next_calls"][0]["why"]
    assert why.endswith(srv.SEARCH_ON_VOLUME_WHY) is declared
    # Round 32, item 3: the offered call passes stores ["mapi15"], whose rows carry no on_volume (file items only).
    assert "without stores" in srv.SEARCH_ON_VOLUME_WHY and "no longer holds" in srv.SEARCH_ON_VOLUME_WHY
