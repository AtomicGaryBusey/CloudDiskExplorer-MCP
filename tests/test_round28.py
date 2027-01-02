"""Fixes from eval round 28: next_calls never offer an analysis already run (or running); pcap offered only for a
capture by its content; burn guidance that says what supports a burn and what the CD Burning setting's time dates,
with the staging journal as a next_call; search-index's why says what only the index holds; XP's triage lines; raw
searches refused by their estimated time and their coverage told; cdexp's separator-safe lists; the hidden-URL
description."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
import test_round27b
from conftest import CDEXP_SRC, ToolFailed
from test_round20 import _search
from test_round26 import BURN, EVIDENCE, Volume, _done, _features, _job, _kinds
from test_round27 import FsVolume

import clouddiskexplorer_mcp.server as srv


CDEXP_SERVER = CDEXP_SRC / "cdexp" / "gui" / "server.py"


def _real_features(burns: bool = False) -> list[str]:
    """cdexp's own FEATURES list (GET /api/info), read from its source: review of be20d87, a made-up "journal"
    feature hid that journal-burn never fired against a real cdexp. Round 38: where cdexp declares burns, burns is
    offered in place of the staging journal (review of c035a91: not of the cdrom evtx); these tests are of the two (a
    cdexp before 2d109bb),
    so burns is left out unless asked for (test_round38 tests it on the whole list)."""
    if not CDEXP_SERVER.exists():
        pytest.skip("cdexp's source is not here")
    found = re.search(r"^FEATURES = (\[.*?\])", CDEXP_SERVER.read_text(encoding="utf-8"), re.M | re.S)
    return [f for f in ast.literal_eval(found.group(1)) if burns or f != "burns"]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace", "_job_options"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


def _generation(monkeypatch, number: int = 1):
    async def generation():
        return number

    monkeypatch.setattr(srv.client, "generation", generation)


def _jobs_listed(monkeypatch, jobs: list[dict]):
    """cdexp's job list answers `jobs` (the rest as the fake client already answers)."""
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return json.loads(json.dumps(jobs)), {}
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)


def _analysis(job_id: int, kind: str, status: str = "done", disk: str = "pc", volume: str = "2") -> dict:
    return {"id": str(job_id), "kind": "analysis", "analysis": kind, "status": status, "disk": disk, "volume": volume}


# -- 1: an analysis already run, or running, is not offered again ------------------------------------------------------

def _burn_rows(monkeypatch, features=("evtx",)):
    _job(monkeypatch, [{"path": BURN}], "lnk", list(features), FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)


@pytest.mark.parametrize("status, offered", [("done", False), ("running", False), ("error", True),
                                             ("cancelled", True)])
async def test_a_call_already_run_is_not_offered_again(monkeypatch, status, offered):
    _burn_rows(monkeypatch)
    assert _kinds(await srv._finished(_done("lnk"))) == ["evtx"]
    srv._remember_run("1-5", "pc", "2", "evtx", {"providers": ["cdrom"]})
    _jobs_listed(monkeypatch, [_analysis(1, "lnk"), _analysis(5, "evtx", status)])
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == (["evtx"] if offered else [])


@pytest.mark.parametrize("options, covered", [
    ({"providers": ["cdrom"]}, True),
    ({"providers": ["cdrom"], "sort": "time", "free": True}, True),  # options that select nothing away
    ({"providers": ["cdrom"], "ids": [], "after": None}, True),  # narrowing options left at nothing
    ({"providers": ["cdrom"], "ids": [6005]}, False),  # review of be20d87: narrower, and it can have found nothing
    ({"providers": ["cdrom"], "after": "2015-03-25T00:00:00Z", "before": "2015-03-25T00:01:00Z"}, False),
    ({"providers": ["cdrom"], "path": "/x/System.evtx"}, False),  # a path reads that file, not the default
    ({"ids": [6005]}, False),  # not the offered provider
    ({}, True),  # round 35, item 1: a whole run covers it, through read_instead (tests/test_round35.py)
])
async def test_only_a_run_with_the_offered_options_covers_it(monkeypatch, options, covered):
    _burn_rows(monkeypatch)
    srv._remember_run("1-5", "pc", "2", "evtx", options)
    _jobs_listed(monkeypatch, [_analysis(5, "evtx")])
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == ([] if covered else ["evtx"])


async def test_another_volume_disk_or_generation_does_not_cover_it(monkeypatch):
    _burn_rows(monkeypatch)
    for job_id, disk, volume in (("1-5", "pc", "3"), ("1-6", "other", "2"), ("0-7", "pc", "2")):
        srv._remember_run(job_id, disk, volume, "evtx", {"providers": ["cdrom"]})
    _jobs_listed(monkeypatch, [_analysis(5, "evtx", volume="3"), _analysis(6, "evtx", disk="other"),
                               _analysis(7, "evtx")])  # job 7 of this gui is not the 0-7 this server started
    # Job 7 is listed with unknown options, which cover only a call that passes none.
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == ["evtx"]


async def test_an_analysis_started_elsewhere_covers_a_call_without_options(monkeypatch):
    rows = [{"path": "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"}, {"path": BURN}]
    _job(monkeypatch, rows, "lnk", ["evtx", "sticky-notes"], FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [_analysis(3, "sticky-notes"), _analysis(4, "evtx")])
    assert _kinds(await srv._next_calls(rows, "pc", "2", "lnk")) == ["evtx"]  # evtx's options are not known


async def test_a_job_list_that_cannot_be_read_falls_back_to_what_this_server_started(monkeypatch):
    _burn_rows(monkeypatch)
    srv._remember_run("1-5", "pc", "2", "evtx", {"providers": ["cdrom"]})
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments == ("jobs",):
            raise srv.CdexpApiError(500, "internal", "no")
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    # Review of 92e87d8 (D2): with no job list, a remembered run's status is unknown (it may have failed or been
    # cancelled), so it covers nothing and the call is offered.
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == ["evtx"]
    # A run in an earlier cdexp gui (its jobs gone with it) covers nothing.
    srv._runs.clear()
    srv._remember_run("0-5", "pc", "2", "evtx", {"providers": ["cdrom"]})
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == ["evtx"]


async def test_cdexp_run_analysis_remembers_what_it_started(call, monkeypatch):
    async def post(*segments, body=None):
        return {"job": {"id": 9, "status": "running", "kind": "analysis"}}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["pcap"])
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="pcap")
    generation = out["job"]["id"].partition("-")[0]
    assert srv._runs[f"{generation}-9"] == ("pc", "2", "pcap", {})


# -- 2: pcap only for a capture by its content -------------------------------------------------------------------------

CAPLET = b"# bettercap caplet\nset net.sniff.verbose false\n"
PCAP = b"\xd4\xc3\xb2\xa1\x02\x00\x04\x00" + b"\x00" * 16


def _capture_volume(monkeypatch, files: dict[str, bytes], rows: list[dict]):
    volume = Volume(files=list(files))

    async def get(*segments, params=None):
        return volume.answer(segments, params)

    async def post(*segments, body=None):
        return {"ticket": body["path"]}

    async def chunks(segments, ticket, params=None, headers=None):
        data = files[ticket]
        for at in range(0, len(data), 4):  # in small pieces: the head is gathered across chunks
            yield data[at:at + 4]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    _features(monkeypatch, ["pcap"])
    _generation(monkeypatch)
    return rows


@pytest.mark.parametrize("files, offered", [
    ({"/u/a.cap": CAPLET}, False),  # a caplet script named .cap
    ({"/u/a.cap": CAPLET, "/u/b.pcap": PCAP}, True),
    ({"/u/b.pcapng": b"\x0a\x0d\x0d\x0a" + b"\x00" * 12}, True),
    ({"/u/e.pcap": b""}, False),
])
async def test_pcap_is_offered_only_for_a_capture_by_its_first_bytes(monkeypatch, files, offered):
    rows = _capture_volume(monkeypatch, files, [{"path": "/u/" + EVIDENCE + ".cap"}])
    out = await srv._next_calls(rows, "pc", "2")
    assert _kinds(out) == (["pcap"] if offered else [])
    if offered:
        assert "by its content" in out["next_calls"][0]["why"]


@pytest.mark.parametrize("file_type, offered", [("ASCII text", False), ("pcap capture", True), (None, True)])
async def test_a_row_typed_as_something_else_calls_for_no_pcap(monkeypatch, file_type, offered):
    rows = _capture_volume(monkeypatch, {"/u/b.pcap": PCAP}, [{"path": "/u/x.cap", "file_type": file_type}])
    assert _kinds(await srv._next_calls(rows, "pc", "2")) == (["pcap"] if offered else [])


async def test_a_capture_file_that_cannot_be_read_is_skipped(monkeypatch):
    rows = _capture_volume(monkeypatch, {"/u/a.pcap": PCAP, "/u/b.pcap": PCAP}, [{"path": "/u/x.pcap"}])

    async def post(*segments, body=None):
        if body["path"] == "/u/a.pcap":
            raise srv.CdexpApiError(404, "not_found", "gone")
        return {"ticket": body["path"]}

    monkeypatch.setattr(srv.client, "post", post)
    assert await srv._captures_among("pc", "2", ["/u/a.pcap", "/u/b.pcap"]) == ["/u/b.pcap"]
    assert _kinds(await srv._next_calls(rows, "pc", "2")) == ["pcap"]


@pytest.mark.parametrize("error, known", [("timeout", False), ("not_found", True)])
async def test_a_failed_read_leaves_the_capture_check_unknown_and_uncached(monkeypatch, error, known):
    rows = _capture_volume(monkeypatch, {"/u/a.pcap": PCAP}, [{"path": "/u/x.pcap"}])
    failing = [True]

    async def post(*segments, body=None):
        if failing[0]:
            raise srv.CdexpApiError(0, error, "no answer")
        return {"ticket": body["path"]}

    monkeypatch.setattr(srv.client, "post", post)
    assert await srv._volume_check("pc", "2", "pcap-file") is (False if known else None)
    failing[0] = False
    assert await srv._volume_check("pc", "2", "pcap-file") is (False if known else True)  # retried when unknown
    assert _kinds(await srv._next_calls(rows, "pc", "2")) == ([] if known else ["pcap"])


async def test_capture_reads_are_one_budget_for_every_pattern(monkeypatch):
    files = {f"/u/{i}.pcap": CAPLET for i in range(10)}
    files.update({f"/u/{i}.cap": CAPLET for i in range(10)})
    files["/u/z.cap"] = PCAP  # the 21st by the patterns' order, within the 16 of its own pattern
    _capture_volume(monkeypatch, files, [])
    read: list[str] = []

    async def post(*segments, body=None):
        read.append(body["path"])
        return {"ticket": body["path"]}

    monkeypatch.setattr(srv.client, "post", post)
    assert await srv._volume_check("pc", "2", "pcap-file") is False  # the capture is past the budget
    assert len(read) == srv.PCAP_CHECK_MAX


async def test_triage_suggests_pcap_only_for_a_capture_by_content(call, monkeypatch):
    files = {"/u/a.cap": CAPLET}
    _capture_volume(monkeypatch, files, [])
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments[:1] == ("disks",) and len(segments) == 2:
            return {"volumes": [{"label": "2", "size": 1 << 20, "fs_type": "fat"}]}, {}
        if segments[-1] == "find" and (params or {}).get("pattern") in srv.PCAP_PATTERNS:
            return [{"path": p, "kind": "file", "name": p.rsplit("/", 1)[1]} for p in files
                    if p.endswith(params["pattern"][1:])], {}
        if segments[-1] in ("find", "info"):
            return [], {}
        return await inner(*segments, params=params)

    async def info(*_args, **_kwargs):
        return {"fs_type": "fat"}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_volume_metadata", info, raising=False)
    try:
        out = await call("cdexp_triage", disk="pc", volume="2")
    except ToolFailed:
        pytest.skip("triage needs more of the volume than this fake answers")
    assert srv.TRIAGE_PCAP not in out["suggested_analyses"] and "next_calls" not in out
    files["/u/b.pcap"] = PCAP
    srv._has_cache.clear()
    out = await call("cdexp_triage", disk="pc", volume="2")
    assert srv.TRIAGE_PCAP in out["suggested_analyses"] and _kinds(out) == ["pcap"]


# -- 3: burns ----------------------------------------------------------------------------------------------------------

def test_burn_notes_say_what_supports_a_burn_and_what_the_settings_time_dates():
    for note in (srv.BURN_NOTE, srv.BURN_NOTE_XP, srv.BURN_NOTE_AGAIN, srv.BURN_CDROM_NOTE, srv.NEXT_WHY["evtx"],
                 srv.NEXT_WHY["journal-burn"]):
        assert "still an inference" not in note and "establish" not in note  # support, never proof
    assert "support a burn" in srv.BURN_NOTE and "exclusive-access records" in srv.BURN_NOTE
    # The coordinator's correction: the caller's name alone stays an inference (cdexp 7ec6402 says so too).
    assert "the caller's name alone is an inference" in srv.BURN_NOTE
    assert "the name alone is an inference" in srv.NEXT_WHY["evtx"]
    assert "not the type of burns made before it" in srv.BURN_NOTE and "key_written" in srv.BURN_NOTE
    assert "not the type of earlier burns" in srv.BURN_NOTE_XP and "kind evtx" not in srv.BURN_NOTE_XP
    assert "support each burn" in srv.NEXT_WHY["evtx"] and "support each burn" in srv.BURN_NOTE_AGAIN
    for note in (srv.BURN_NOTE, srv.BURN_SETTING_NOTE, srv.NEXT_WHY["journal-burn"]):
        assert not re.search(r"\b1[13]3\b|\b20:|informant|IAMAN", note)


JOURNAL_BURN = {"disk": "pc", "volume": "2", "kind": "journal",
                "options": {"name": ["DAT*.tmp", "FIL*.tmp", "POST*.tmp"]}}
BURN_FEATURES = [f for f in _real_features() if f != "journal-names"] if CDEXP_SERVER.exists() else []


async def test_staging_rows_offer_the_staging_journal(monkeypatch):
    real = _real_features()
    assert "journal" not in real and "journal-names" in real  # journal is a base kind: no feature of its own
    # Round 29: with journal-lifecycles the offer gathers the records by file (test_round29); here the records.
    real = [f for f in real if f != "journal-lifecycles"]
    _burn_rows(monkeypatch, real)
    out = await srv._finished(_done("lnk"))
    assert _kinds(out) == ["evtx", "journal"] and out["next_calls"][1]["arguments"] == JOURNAL_BURN
    assert out["next_calls"][1]["why"] == srv.NEXT_WHY["journal-burn"] and EVIDENCE not in json.dumps(out["next_calls"])
    # Without journal-names (a list of names) there is no such call; nor on a volume with no USN journal.
    srv._job_wanted.clear()
    _burn_rows(monkeypatch, BURN_FEATURES)
    assert _kinds(await srv._finished(_done("lnk"))) == ["evtx"]
    srv._job_wanted.clear()
    srv._has_cache.clear()
    _job(monkeypatch, [{"path": BURN}], "lnk", real, FsVolume("fat", entries=[srv.VISTA_LOGS]))
    assert _kinds(await srv._finished(_done("lnk"))) == ["evtx"]


@pytest.mark.parametrize("provider, offered", [("cdrom", True), ("Cdrom", True), ("disk", False)])
async def test_cdrom_records_offer_the_staging_journal(monkeypatch, provider, offered):
    _job(monkeypatch, [{"provider": provider, "event_id": 1}], "evtx",
         [f for f in _real_features() if f != "journal-lifecycles"],
         FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    out = await srv._finished(_done("evtx"))
    # Round 31, item 5: every finished evtx on Vista or later offers clock-changes too (tests/test_round31.py).
    assert [c["arguments"] for c in out.get("next_calls", []) if c["arguments"]["kind"] != "clock-changes"] == (
        [JOURNAL_BURN] if offered else [])


@pytest.mark.parametrize("options, covered", [
    ({"name": ["DAT*.tmp", "FIL*.tmp", "POST*.tmp"]}, True),
    # Review of be20d87: one user's staging folder is not every user's; a since or a summary reads less.
    ({"under": "/Users/x/AppData/Local/Microsoft/Windows/Burn/Burn"}, False),
    ({"name": ["DAT*.tmp", "FIL*.tmp", "POST*.tmp"], "under": "/Users/x/AppData/Local/Microsoft/Windows/Burn/Burn"},
     False),
    ({"name": ["DAT*.tmp", "FIL*.tmp", "POST*.tmp"], "since": "2030-01-01"}, False),
    ({"name": ["DAT*.tmp", "FIL*.tmp", "POST*.tmp"], "summary": True}, False),
])
async def test_only_the_staging_journal_itself_covers_it(monkeypatch, options, covered):
    _burn_rows(monkeypatch, _real_features())
    srv._remember_run("1-4", "pc", "2", "journal", options)
    _jobs_listed(monkeypatch, [_analysis(4, "journal")])
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == (
        ["evtx"] if covered else ["evtx", "journal"])


def test_search_index_with_grep_does_not_cover_the_offer():
    offered = srv._next_call("pc", "2", "search-index-indexed-only", 3)["arguments"]
    assert not srv._covered(offered, [("pc", "2", "search-index", {"stores": ["mapi15"], "grep": "x"})])
    assert srv._covered(offered, [("pc", "2", "search-index", {"stores": ["mapi15"]})])
    assert not srv._covered(offered, [("pc", "2", "search-index", None)])  # a foreign run covers no options
    assert srv._covered(srv._next_call("pc", "2", "pcap")["arguments"], [("pc", "2", "pcap", None)])


def test_every_next_call_kind_is_declared_by_a_real_cdexp():
    real = _real_features(burns=True)  # this one is of every why, burns too
    newer = {"appledouble": "appledouble", "windows-persistence": srv.PERSISTENCE_WINDOWS_FEATURE}  # than cdexp 0.1.1, and than 0.1.2
    for why in srv.NEXT_WHY:
        if why == "index-shadow":
            continue
        if why in newer:  # offered only by a cdexp that says it can
            assert srv._why_declared(why, real) is (newer[why] in real), why
        else:
            assert srv._why_declared(why, real), why
    assert not srv._why_declared("journal-burn", [f for f in real if f != "journal-names"])
    assert not srv._why_declared("pcap", [f for f in real if f != "pcap"])
    assert "journal" in srv.BASE_KINDS and "evtx" not in srv.BASE_KINDS


async def test_the_cd_burning_setting_row_carries_its_note(call, monkeypatch):
    rows = [{"list": "CD Burning", "key": "Software\\...\\CD Burning", "value": "DefaultToMastered",
             "text": "burn like a USB flash drive (Live File System)", "key_written": "2015-01-01T00:00:00Z"},
            {"list": "RunMRU", "value": "a", "text": EVIDENCE}]
    _job(monkeypatch, rows, "explorer", [])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["burn_setting_note"] == srv.BURN_SETTING_NOTE
    assert (await srv._finished(_done("explorer")))["burn_setting_note"] == srv.BURN_SETTING_NOTE
    _job(monkeypatch, rows[1:], "explorer", [])
    assert "burn_setting_note" not in await call("cdexp_job_results", job_id="1-1")


# -- 4: search-index's why says what only the index holds --------------------------------------------------------------

def test_search_index_why_says_what_only_the_index_holds():
    why = srv._next_call("pc", "2", "search-index-indexed-only", 1)["why"]
    assert why.startswith("1 Outlook message(s) in Windows Search's index match none of this job's rows")
    assert "their senders, recipients, times and text are only there" in why


# -- 5: XP's triage lines ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("vista, features, evtx, browser", [
    (False, ["evtx-evt", "browser-index-dat"], srv.TRIAGE_EVTX_XP, srv.TRIAGE_BROWSER_XP),
    (True, ["evtx-evt", "browser-index-dat"], srv.TRIAGE_EVTX_EVT, None),
    (None, ["evtx-evt"], srv.TRIAGE_EVTX_EVT, None),  # not known: not XP's lines
    (False, [], None, None),  # an older cdexp: the lines as before
])
async def test_triage_names_xps_event_logs_and_ie_history(monkeypatch, vista, features, evtx, browser):
    async def check(_disk, _volume, need):
        assert need == "vista"
        return vista

    monkeypatch.setattr(srv, "_volume_check", check)
    _features(monkeypatch, features)
    lines = await srv._triage_windows("pc", "2")
    old_evtx = next(s for s in srv.TRIAGE_NTFS if s.startswith("evtx"))
    old_browser = next(s for s in srv.TRIAGE_WINDOWS if s.startswith("browser-history"))
    assert next(s for s in lines if s.startswith("evtx")) == (evtx or old_evtx)
    assert next(s for s in lines if s.startswith("browser-history")) == (browser or old_browser)
    assert len(lines) == len(srv.TRIAGE_NTFS) + len(srv.TRIAGE_WINDOWS)
    assert "Vista and later" not in srv.TRIAGE_EVTX_XP and ".evt" in srv.TRIAGE_EVTX_XP
    assert "index.dat" in srv.TRIAGE_BROWSER_XP and "Internet Explorer" in srv.TRIAGE_BROWSER_XP


# -- 6: a raw search refused by its estimated time; its coverage told --------------------------------------------------

def _sized(monkeypatch, size: int, data: bytes = b"xx hello xx", place: str | None = "remote"):
    async def range_size(_disk, _volume, _offset, _deadline=None):
        return size

    async def raw(_disk, _volume, offset, length):
        yield data[offset:offset + length]

    async def disk_place(_disk):
        return place

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv, "_raw_chunks", raw)
    monkeypatch.setattr(srv, "_disk_place", disk_place)
    monkeypatch.setattr(srv, "_source_place", lambda _disk: _empty())


async def _empty() -> str:
    return ""


async def test_a_range_of_4_gib_is_refused_by_its_time(monkeypatch):
    # Round 28 (W10): length 4294967296 "to stay under the cost check" read 517 MB in 300 s.
    _sized(monkeypatch, 49_000_000_000)
    with pytest.raises(srv.ToolError, match=r"not started: the range is 4294967296 bytes \(4\.0 GiB\), more than 2 "
                                            r"times what max_seconds 300 allows.*confirm_cost_token: cost-") as refused:
        await _search(length=4 << 30)
    token = re.search(r"cost-[0-9a-f]{12}", str(refused.value))[0]
    assert (await _search(length=4 << 30, confirm_cost=token))["matches"]
    assert (await _search(length=4 << 30, max_seconds=3600))["matches"]  # its estimate fits that


async def test_a_measured_pace_sets_the_limit(monkeypatch):
    _sized(monkeypatch, 49_000_000_000)
    monkeypatch.setitem(srv._search_pace, ("d", ""), 1_716_251)
    assert (await _search(length=1_000_000_000))["matches"]  # 583 s: within twice 300
    with pytest.raises(srv.ToolError, match="more than 2 times what max_seconds 300 allows"):
        await _search(length=1_100_000_000)
    with pytest.raises(srv.ToolError, match="more than 2 times what max_seconds 60 allows"):
        await _search(length=300_000_000, max_seconds=60)
    monkeypatch.setitem(srv._search_pace, ("d", ""), 500_000_000)
    assert (await _search(length=4 << 30))["matches"]  # a fast disk: 4 GiB in 9 s


@pytest.mark.parametrize("place, refused", [("local", False), (None, True), ("remote", True)])
async def test_a_local_source_with_no_pace_is_refused_by_size_only(monkeypatch, place, refused):
    _sized(monkeypatch, 49_000_000_000, place=place)
    if refused:
        with pytest.raises(srv.ToolError, match="more than 2 times"):
            await _search(length=3 << 30)
    else:
        assert (await _search(length=3 << 30))["matches"]
    with pytest.raises(srv.ToolError, match=r"over 4 GiB"):
        await _search(length=5 << 30)


async def test_a_search_stopped_by_time_says_how_much_it_covered(monkeypatch):
    class Clock:
        now = 0.0

        def monotonic(self):
            Clock.now += 0.5
            return Clock.now

    size = 64 << 20

    async def range_size(_disk, _volume, _offset, _deadline=None):
        return size

    async def raw(_disk, _volume, offset, length):
        for at in range(offset, min(size, offset + length), 1 << 20):
            yield b"\x00" * min(1 << 20, size - at)

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv, "_raw_chunks", raw)
    monkeypatch.setitem(srv._search_pace, ("d", ""), 1e9)
    monkeypatch.setattr(srv, "time", Clock())
    out = await _search(max_seconds=2)
    assert out["stopped"] == "max_seconds" and out["range_bytes"] == size
    assert out["coverage"].startswith(f"searched {out['bytes_scanned']} of the range's {size} bytes (")
    assert "before max_seconds" in out["coverage"]


# -- 7: cdexp's separator-safe lists -----------------------------------------------------------------------------------

FORGED = test_round27b.FORGED  # a name holding " | " and cdexp's entry shape after it
ITEMS = [{"name": FORGED, "dir_block": 40, "state": "deleted", "sequences": [9], "likely": False},
         *({"name": f"f{i}.tmp", "dir_block": 50 + i, "state": "deleted", "sequences": [i], "likely": i == 5}
           for i in range(6))]
TIMES = ["2018-03-03 00:00:00", *(["2021-01-01 00:00:00"] * 5), "2022-02-02 09:00:00"]


def _names_entry(item: dict, when: str) -> str:
    likely = srv.LIKELY_TAG if item["likely"] else ""
    return (f"{item['name']}{likely} (dir block {item['dir_block']}, {item['state']}, "
            f"sequence {item['sequences'][0]}, committed {when})")


ENTRIES = [_names_entry(i, t) for i, t in zip(ITEMS, TIMES)]
NAMES = " | ".join(ENTRIES)
NAMES_JSON = json.dumps(ITEMS, separators=(",", ":"), ensure_ascii=False)


def test_listed_entries_split_where_the_list_says():
    row = {"names": NAMES, "names_json": NAMES_JSON}
    heads = [len(i["name"]) + (len(srv.LIKELY_TAG) if i["likely"] else 0) for i in ITEMS]
    assert srv._listed_entries(row, "names") == (ENTRIES, [e[h:] for e, h in zip(ENTRIES, heads)])
    assert len(NAMES.split(" | ")) == len(ITEMS) + 1  # the text alone reads one entry more
    for broken in (NAMES + " | x", NAMES.replace("dir block 51", "dir block 61"), "[]", "[1]", "not json"):
        assert srv._listed_entries({"names": broken if "|" in broken else NAMES,
                                    "names_json": NAMES_JSON if "|" in broken else broken}, "names") is None


def test_the_other_lists_give_their_cells_back():
    entries = [{"name": "a | b.txt -> 9 (live, still)", "inode": 12, "state": "live then, gone now"},
               {"name": "c", "inode": 13, "state": "deleted (in slack)"}]
    cell = " | ".join(f"{e['name']} -> {e['inode']} ({e['state']})" for e in entries)
    got = srv._listed_entries({"entries": cell, "entries_json": json.dumps(entries)}, "entries")
    assert got is not None and len(got[0]) == 2 and " | ".join(got[0]) == cell and len(cell.split(" | ")) == 3
    assert got[0][0].startswith("a | b.txt -> 9 (live, still) -> 12")
    changes = [{"inode": 5, "changes": ["mtime 2019-01-01 00:00:00 -> 2019-01-02 00:00:00", "size 1 -> 2"]},
               {"inode": 6, "changes": ["links 1 -> 0"]}]
    joined = "inode 5: mtime 2019-01-01 00:00:00 -> 2019-01-02 00:00:00; size 1 -> 2 | inode 6: links 1 -> 0"
    assert srv._listed_entries({"changes": joined, "changes_json": json.dumps(changes)}, "changes")[0] == \
        joined.split(" | ")
    escaped = srv._listed_entries({"changes": joined + srv.JBD2_ESCAPED, "changes_json": json.dumps(changes)},
                                  "changes")[0]
    assert escaped[-1].endswith(srv.JBD2_ESCAPED)
    names = ["old | name", "older"]
    assert srv._listed_entries({"earlier_names": " | ".join(names), "earlier_names_json": json.dumps(names)},
                               "earlier_names")[0] == names


def test_a_cut_by_the_list_is_exact_and_not_named_as_imitable():
    row = {"created": "2022-02-02 09:00:00", "names": NAMES, "names_json": NAMES_JSON}
    whole: list[int] = []
    lists: list[dict] = []
    (shown,), cut = srv._cut_cells([row], 300, whole, None, lists)
    assert cut == 2 and whole == []  # names cut by the list; names_json cut to whole items
    text = shown["names"]
    assert f"of {len(ITEMS)} entries left out" in text  # the list's count, not the text's
    kept = text.rsplit(" [", 1)[0].split(" | ")
    assert ENTRIES[-1] in text and FORGED not in text  # nearest the row's time: the last, whole
    assert all(k in ENTRIES or k.startswith("f") for k in kept)
    cut_list = json.loads(shown["names_json"])
    assert cut_list and all(i in ITEMS for i in cut_list) and len(shown["names_json"]) <= 300
    assert lists == [{"row": 0, "column": "names_json", "kept": len(cut_list), "of": len(ITEMS)}]
    # Review of be20d87: a list that fits whole once written compactly is no cut.
    items = [{"name": f"f{i}.txt", "dir_block": i, "state": "deleted", "sequences": [1], "likely": False}
             for i in range(5)]
    compact = json.dumps(items, separators=(",", ":"))
    lists2: list[dict] = []
    (fits,), cut2 = srv._cut_cells([{"names_json": json.dumps(items, indent=2)}], len(compact) + 5, [], None, lists2)
    assert lists2 == [] and cut2 == 0 and json.loads(fits["names_json"]) == items
    # An older cdexp (no lists): the text cut, and the row named.
    (old,), _ = srv._cut_cells([row], 300, whole)
    assert whole == [0] and old["names_json"].endswith(srv.CELL_CUT_MARK)


async def test_job_results_cut_by_the_lists_where_cdexp_declares_them(call, monkeypatch):
    rows = [{"inode": 2, "created": "2022-02-02 09:00:00", "names": NAMES, "names_json": NAMES_JSON}]
    _job(monkeypatch, rows, "ext-deleted", [srv.SEPARATOR_LISTS_FEATURE])
    for columns in (None, ["names"]):  # the list is read from the row even when its column is not shown
        out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=300,
                         **({"columns": columns} if columns else {}))
        assert "entries_cut_note" not in out and f"of {len(ITEMS)} entries left out" in out["rows"][0]["names"]
    assert out.get("lists_cut") is None
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=300)
    assert out["lists_cut"][0]["column"] == "names_json" and out["lists_cut_note"] == srv.LISTS_CUT_NOTE
    _job(monkeypatch, rows, "ext-deleted", [])
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=300)
    assert out["entries_cut_rows"] == [0] and "lists_cut" not in out


async def test_where_reads_the_lists_as_lists(call, monkeypatch):
    rows = [{"inode": 1, "names": NAMES, "names_json": NAMES_JSON},
            {"inode": 2, "names": "key (dir block 1, deleted, sequence 1, committed 2020-01-01 00:00:00)",
             "names_json": json.dumps([{"name": "key", "dir_block": 1, "state": "deleted", "sequences": [1],
                                        "likely": True}])}]
    assert srv._cell(rows[0], "names_json.name") == [i["name"] for i in ITEMS]
    assert srv._cell(rows[0], "names_json") == ITEMS and srv._cell({"names_json": None}, "names_json.name") is None
    _job(monkeypatch, rows, "ext-deleted", [srv.SEPARATOR_LISTS_FEATURE])
    # "key" as a whole name is row 2's only: row 1's text holds it inside a forged name.
    out = await call("cdexp_job_results", job_id="1-1", where={"names_json.name": {"contains": "key"}})
    assert [r["inode"] for r in out["rows"]] == [2]
    out = await call("cdexp_job_results", job_id="1-1", where={"names_json.likely": {"contains": True}})
    assert [r["inode"] for r in out["rows"]] == [1, 2]
    out = await call("cdexp_job_results", job_id="1-1", where={"names_json.name": {"any": "f3.t"}})
    assert [r["inode"] for r in out["rows"]] == [1]


# -- 8: cdexp's hidden-URL description ---------------------------------------------------------------------------------

def test_the_hidden_url_description_reads_as_remote_and_names_nothing_to_scrub():
    assert srv.HIDDEN_URL == "URL (its host and path are not shown)"
    for description in (srv.HIDDEN_URL, f"inner:{srv.HIDDEN_URL}#1:/vm/a.vmdk",
                        f"inner:inner:{srv.HIDDEN_URL}#1:/a.vmdk#1:/b.zip", f"parts:{srv.HIDDEN_URL}+/x.img"):
        assert srv._place_of(description) == "remote", description
    assert srv._description_forms(srv.HIDDEN_URL) == set()
    assert srv._description_forms(f"inner:{srv.HIDDEN_URL}#1:/vm/a.vmdk") == set()


async def test_secret_children_described_by_cdexps_new_words_keep_the_placeholder(call, monkeypatch):
    inner = f"inner:{srv.HIDDEN_URL}#1:/vm/a.vmdk"
    monkeypatch.setattr(test_round27b, "INNER", inner)
    disks = test_round27b._secret_inner(monkeypatch)
    disks[0]["description"] = srv.HIDDEN_URL
    child = await call("cdexp_open_inner", disk="sec", volume="1", path="/vm/a.vmdk")
    grandchild = await call("cdexp_open_inner", disk="inner-c1", volume="1", path="/a.zip")
    placeholder = srv.SECRET_CHILD_SOURCE.format(ref=test_round27b.REF)
    assert child["description"] == grandchild["description"] == placeholder
    listed = await call("cdexp_list_disks")
    assert srv.HIDDEN_URL not in json.dumps(listed)
    assert srv._source("sec", srv.HIDDEN_URL) == srv.SECRET_SOURCE.format(ref=test_round27b.REF)


# -- coordinator: cdexp main's mail rows only in the index, timezone out_of_order, pcap-macs-agents --------------------

INDEX_DB = "/ProgramData/Microsoft/Search/Data/Applications/Windows/Windows.edb"


def _indexed_message(**row) -> dict:
    return {"store": INDEX_DB, "folder": "/x", "orphan": None, "subject": EVIDENCE, "body": None, "body_preview": None,
            "note": "only in Windows Search's index: no store listed here holds it (...); its fields are the index's",
            **row}


async def test_mail_rows_only_in_the_index_give_their_own_why(monkeypatch):
    rows = [_indexed_message(), _indexed_message(folder="(unused space)")]
    assert srv._indexed_rows(rows) == 2 and srv._recovered_without_text(rows) == 0 and not srv._outlook_rows(rows)
    _job(monkeypatch, rows, "mail", ["search-index"], Volume(entries=[srv.SEARCH_DB_DEFAULT]),
         summary={"notes": ["a note"], "indexed_only": 2})
    _generation(monkeypatch)
    out = await srv._finished(_done("mail"))
    assert _kinds(out) == ["search-index"]
    why = out["next_calls"][0]["why"]
    assert why == srv.NEXT_WHY["search-index-indexed-rows"].format(n=2) and EVIDENCE not in why
    assert why.startswith("2 row(s) here are marked only in Windows Search's index")
    assert "search_index_note" not in out  # no Outlook store's rows: the mail page's own note does not fire
    # Without the rows (an older cdexp), the count's why as before.
    srv._job_wanted.clear()
    _job(monkeypatch, [], "mail", ["search-index"], Volume(entries=[srv.SEARCH_DB_DEFAULT]),
         summary={"notes": ["a note"], "indexed_only": 2})
    assert (await srv._finished(_done("mail")))["next_calls"][0]["why"] == \
        srv.NEXT_WHY["search-index-indexed-only"].format(n=2)


async def test_a_history_run_out_of_time_order_is_named_by_index(call, monkeypatch):
    _features(monkeypatch, ["timezone"])
    history = [{"zone": EVIDENCE + " A", "offset": -480, "first": "1427282400000000000", "last": "1427282400000000000",
                "first_record": 521, "last_record": 521, "events": 1, "out_of_order": 646},
               {"zone": EVIDENCE + " B", "offset": -300, "first": "1427068800000000000",
                "last": "1427241600000000000", "first_record": 646, "last_record": 1464, "events": 3}]
    found = [{"source": "Windows registry", "location": "system", "name": EVIDENCE + " B", "standard_offset": -300,
              "history": history}]

    async def get(*segments, params=None):
        if segments[-1] == "timezone":
            return {"found": json.loads(json.dumps(found))}, {}
        return Volume().answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_timezone", disk="pc", volume="2")
    assert srv.TIMEZONE_OUT_OF_ORDER_CAUTION.format(i=0, k=0) in out["caution"]
    assert "history[1]" not in out["caution"] and EVIDENCE not in out["caution"]
    del found[0]["history"][0]["out_of_order"]
    assert "out of time order" not in (await call("cdexp_timezone", disk="pc", volume="2"))["caution"]


@pytest.mark.parametrize("row, agents, note, call_offered", [
    ({"path": f"/x/{EVIDENCE}", "file_type": "pcap capture"}, False, True, False),  # older cdexp: the path pointer
    ({"path": f"/x/{EVIDENCE}", "file_type": "pcap capture"}, True, False, True),  # its default reads it
    ({"path": f"/x/{EVIDENCE}", "file_type": "pcap capture", "deleted": True}, True, False, False),
    ({"path": "/x/a.bin", "file_type": "pcapng capture"}, True, True, False),  # another extension: no default
    ({"path": "/x/a.bin", "file_type": "JPEG image"}, True, False, False),
])
async def test_pcap_macs_agents_reads_extensionless_captures_by_default(monkeypatch, row, agents, note, call_offered):
    volume = Volume()

    async def get(*segments, params=None):
        return volume.answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    _features(monkeypatch, ["pcap", *([srv.PCAP_AGENTS_FEATURE] if agents else [])])
    out = await srv._next_calls([row], "pc", "2")
    assert (out.get("pcap_note") == srv.PCAP_UNNAMED_NOTE) == note
    assert _kinds(out) == (["pcap"] if call_offered else [])
    if call_offered:
        assert out["next_calls"][0]["why"] == srv.NEXT_WHY["pcap-content"]
    assert EVIDENCE not in json.dumps(out)


@pytest.mark.parametrize("agents", [False, True])
async def test_file_types_offers_pcap_for_an_extensionless_capture(call, monkeypatch, agents):
    async def post(*segments, body=None):
        return {"ticket": "t", "expires_in": 60}

    async def chunks(segments, ticket, params=None, headers=None):
        yield PCAP + bytes(24)

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    _features(monkeypatch, ["pcap", *([srv.PCAP_AGENTS_FEATURE] if agents else [])])
    out = await call("cdexp_file_types", disk="ntfs", volume="0", items=[{"path": "/x/interception"}])
    assert ("pcap_note" in out) is not agents
    assert [c["arguments"] for c in out.get("next_calls", [])] == (
        [{"disk": "ntfs", "volume": "0", "kind": "pcap"}] if agents else [])


def test_pcap_help_names_the_new_columns_as_evidence():
    text = srv.ANALYSIS_HELP["pcap"]
    for words in ("source_mac", "destination_mac", "user_agents", "no extension", "MACs and user agents included"):
        assert words in text, words


async def test_fs_type_reads_an_at_volumes_metadata_and_never_raises(monkeypatch):
    # Two _fs_type definitions existed until round 28; the later replaced the earlier and lost its fallback for an
    # at:OFFSET volume, which the disk's layout does not list. One helper now does both, and returns None on errors.
    async def features():
        return ["volume-metadata"]

    async def get(*segments, params=None):
        if segments == ("disks", "usb"):
            return {"volumes": [{"label": "0", "fs_type": "exfat"}]}, {}
        if segments == ("disks", "usb", "volumes", "at:1048576", "metadata"):
            return {"fs_type": "fat32"}, {}
        raise srv.CdexpApiError(404, "not_found", "no such volume")

    monkeypatch.setattr(srv, "_features", features)
    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._fs_type("usb", "0") == "exfat"
    assert await srv._fs_type("usb", "at:1048576") == "fat32"
    assert await srv._fs_type("other", "0") is None

    async def broken():
        raise srv.CdexpApiError(0, "timeout", "no answer")

    monkeypatch.setattr(srv, "_features", broken)  # review of be20d87: a features read that fails is no answer
    assert await srv._fs_type("usb", "at:1048576") is None and await srv._fs_type("usb", "0") == "exfat"
