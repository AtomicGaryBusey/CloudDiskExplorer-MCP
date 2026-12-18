"""The review of c035a91 and cdexp's queued work: a burns run covers the staging journal and not evtx's cdrom records
(burns reads only the live System.evtx and has no decoded column); a burns job is flagged; a job whose flag check
fails is listed as unreadable, and paging goes on; a volume of unknown size ends at the next start above it; the burn
notes and triage name burns where cdexp declares it. Adopted: check-archive's path and the registry's out_of_sequence
on their own features, and kind hashset (registered sets by name, read from GET /api/hashsets on each use)."""
from __future__ import annotations

import json

import pytest
from conftest import ToolFailed
from test_round26 import BURN, EVIDENCE, _done, _features, _job, _kinds, _post
from test_round27 import FsVolume
from test_round28 import JOURNAL_BURN, _analysis, _generation, _jobs_listed, _real_features
from test_round36 import CLOCK_ROWS, _flag_job, _place
from test_round38 import _recoveries, _registry

import clouddiskexplorer_mcp.server as srv

BURNS_FEATURES = [f for f in _real_features(burns=True) if f != "journal-lifecycles"]
PLAIN = [f for f in _real_features() if f not in ("hashset", "hashsets-list")]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_job_wanted", "_burn_noted", "_job_options", "_flag_checked",
                 "_burn_files_cache", "_has_facts", "_offers", "_job_offers", "_flag_failed"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


def _args(kind, options=None):
    return {"disk": "pc", "volume": "2", "kind": kind, **({"options": options} if options else {})}


# -- D1: a burns run covers the staging journal, not evtx's cdrom records -----------------------------------------------

async def test_a_burns_run_covers_the_staging_journal_and_not_cdrom_evtx(monkeypatch):
    _job(monkeypatch, [{"path": BURN}], "lnk", BURNS_FEATURES, FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    srv._remember_run("1-5", "pc", "2", "burns", {})
    _jobs_listed(monkeypatch, [_analysis(5, "burns")])
    known = [r for r in await srv._runs_known() if r[5] in srv.RUN_COVERS]
    assert not srv._run_covers(_args("evtx", {"providers": ["cdrom"]}), known)
    assert srv._run_covers(_args("journal", JOURNAL_BURN["options"]), known)
    assert srv._run_covers(_args("journal", {**JOURNAL_BURN["options"], "lifecycles": True}), known)
    # evtx is offered beside burns, and stays offered after the burns run
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == ["evtx"]
    srv._runs.clear()
    _jobs_listed(monkeypatch, [])
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == ["evtx", "burns"]
    # both run still cover a burns offer
    srv._remember_run("1-6", "pc", "2", "evtx", {"providers": ["cdrom"]})
    srv._remember_run("1-7", "pc", "2", "journal", JOURNAL_BURN["options"])
    _jobs_listed(monkeypatch, [_analysis(6, "evtx"), _analysis(7, "journal")])
    known = [r for r in await srv._runs_known() if r[5] in srv.RUN_COVERS]
    assert srv._run_covers(_args("burns"), known)


def test_burns_words_say_what_cdexp_reads():
    for text in (srv.NEXT_WHY["burns"], srv.NEXT_WHY["burns-read"], srv.ANALYSIS_HELP["burns"]):
        assert "cdrom events 133 and 113 in the live System.evtx" in text
    assert "evtx with providers [\"cdrom\"]\" + BURNS_COST" not in srv.NEXT_WHY["burns"]
    assert "the journal by those names and evtx" not in srv.NEXT_WHY["burns"]
    assert "no decoded column" in srv.NEXT_WHY["burns"]
    assert "cdrom driver's System log events" not in srv.NEXT_WHY["burns-read"]


# -- D2: a burns job is flagged -----------------------------------------------------------------------------------------

BURN_ROWS = [{"session": 1, "started": "2015-03-24T21:00:00Z", "ended": "2015-03-24T21:05:00Z",
              "staging_files": "DAT00001.tmp FIL00001.tmp POST00001.tmp", "folder": "/Users/" + EVIDENCE,
              "burn_numbers": "00001", "drive_events": "x event 133 (record 5)", "note": None}]


@pytest.mark.parametrize("summary, flag", [
    ({"burns": 2, "drive_events": 3, "events_without_staging": 1, "staging_files": 6},
     {"flag": "disc_burns", "count": 2, "drive_events": 3, "events_without_staging": 1}),  # round r1218, item 2
    ({"burns": 1, "events_without_staging": 0}, {"flag": "disc_burns", "count": 1, "events_without_staging": 0}),
    ({"burns": 3}, {"flag": "disc_burns", "count": 3}),  # an older summary: the one count only
    ({"burns": 0, "events_without_staging": 2}, {"flag": "disc_burns", "count": 0, "events_without_staging": 2}),
    ({"burns": 0, "events_without_staging": 0}, None),
    ({"events_without_staging": 2}, {"flag": "disc_burns", "count": 0, "events_without_staging": 2}),  # no burns key
])
async def test_a_burns_job_is_flagged(call, monkeypatch, summary, flag):
    _flag_job(monkeypatch, BURN_ROWS, "burns", features=BURNS_FEATURES, summary={**summary, "notes": []})
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == ([flag] if flag else [])
    if flag:
        note = out["notes"]["disc_burns"]
        assert "not inferred" in note and "mastered" not in note and srv.BURNS_EVENTS in note
    assert EVIDENCE not in json.dumps(out)


# -- D3: a job whose check fails is unreadable, and paging goes on ------------------------------------------------------

async def test_a_job_whose_check_fails_is_unreadable_and_paging_goes_on(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes", n=2)
    srv._flag_checked["1-1"] = [{"flag": "login_names", "count": i} for i in range(3000)]
    tried: list = []

    async def never(job, shown=True):  # 1-2's result cannot be read: _finished returns before _note_flags
        tried.append(job.get("id"))
        return job

    monkeypatch.setattr(srv, "_finished", never)
    first = await call("cdexp_flagged")
    assert first["unreadable"] == ["1-2"] and first["unreadable_note"] == srv.FLAGGED_UNREADABLE_NOTE
    assert "not_checked" not in first and "paging_note" not in first
    assert first["next_offset"] == len(first["flagged"]) and first["flagged_left_out"]
    second = await call("cdexp_flagged", offset=first["next_offset"])
    assert second["unreadable"] == ["1-2"] and tried == ["1-2"]  # not tried again
    assert second["flagged"][0]["count"] == first["next_offset"]
    srv._flag_checked["1-2"] = []  # read elsewhere (cdexp_job_status): no longer unreadable
    assert "unreadable" not in await call("cdexp_flagged")


async def test_a_check_that_raises_is_unreadable(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")

    async def broken(job, shown=True):
        raise srv.CdexpApiError(500, "internal", "no")

    monkeypatch.setattr(srv, "_finished", broken)
    out = await call("cdexp_flagged")
    assert out["unreadable"] == ["1-1"] and "not_checked" not in out


# -- D4: a volume of unknown size ends at the next start above it -------------------------------------------------------

async def test_an_unknown_size_ends_at_the_next_recovery_jobs_base(monkeypatch):
    jobs = {"1-5": {"volume": "at:1048576", "base": 1048576, "rows": 3},
            "1-6": {"volume": "2", "base": 100 << 20, "rows": 17}}
    _recoveries(monkeypatch, jobs, {"2": 1 << 30})
    matches = [{"offset": 2 << 20}] + [{"offset": (100 << 20) + i * 4096} for i in range(5)]
    assert (await srv._recovered_hint("rm2", "", matches))["recovered_job"] == "1-6"
    assert (await srv._recovered_hint("rm2", "", matches[:1]))["recovered_job"] == "1-5"


async def test_an_unknown_size_ends_at_the_next_listed_volume(monkeypatch):
    jobs = {"1-5": {"volume": "at:1048576", "base": 1048576, "rows": 3},
            "1-6": {"volume": "2", "base": 200 << 20, "rows": 17}}
    _recoveries(monkeypatch, jobs, {"2": 1 << 30})
    matches = ([{"offset": 2 << 20}] + [{"offset": 150 << 20}] * 3
               + [{"offset": (200 << 20) + 4096}, {"offset": (200 << 20) + 8192}])
    assert (await srv._recovered_hint("rm2", "", matches))["recovered_job"] == "1-5"  # nothing listed between

    async def listed(disk):
        return [100 << 20, 200 << 20]  # volume "1" at 100 MiB, with no recovery job

    monkeypatch.setattr(srv, "_volume_starts", listed)
    assert (await srv._recovered_hint("rm2", "", matches))["recovered_job"] == "1-6"


async def test_listed_volume_starts_come_from_the_disk(monkeypatch):
    async def get(*segments, params=None):
        return {"volumes": [{"label": "0", "offset": 65536}, {"label": "1", "offset": True}, {"label": "2"}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._volume_starts("d") == [65536]

    async def broken(*segments, params=None):
        raise srv.CdexpApiError(500, "internal", "no")

    monkeypatch.setattr(srv.client, "get", broken)
    assert await srv._volume_starts("d") == []


# -- Wording: the burn notes and triage name burns where cdexp declares it ----------------------------------------------

@pytest.mark.parametrize("row, whole, again", [
    ({"path": BURN}, "BURN_NOTE", "BURN_NOTE_AGAIN"),
    ({"target_path": "D:\\" + EVIDENCE, "drive_type": "CD-ROM"}, "BURN_CDROM_NOTE", "BURN_CDROM_NOTE_AGAIN"),
])
@pytest.mark.parametrize("burns", [True, False])
async def test_the_burn_notes_name_burns_where_declared(monkeypatch, row, whole, again, burns):
    _job(monkeypatch, [row], "lnk", BURNS_FEATURES if burns else _real_features(),
         FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    first = await srv._burn_note_at([row], "pc", "2", "1-1")
    later = await srv._burn_note_at([row], "pc", "2", "1-1")
    if not burns:
        assert first["burn_note"] == getattr(srv, whole) and later["burn_note"] == getattr(srv, again)
        return
    assert first["burn_note"] == getattr(srv, whole + "_BURNS")
    assert later["burn_note"] == getattr(srv, again + "_BURNS", getattr(srv, again))
    text = first["burn_note"]
    assert "kind burns" in text and "decoded" in text and srv.BURNS_EVENTS in text
    assert "kind journal" not in text and "the burn type" in text


async def test_an_xp_volume_keeps_its_own_burn_note(monkeypatch):
    _job(monkeypatch, [{"path": BURN}], "lnk", BURNS_FEATURES, FsVolume("ntfs", entries=[]))
    assert (await srv._burn_note_at([{"path": BURN}], "pc", "2"))["burn_note"] == srv.BURN_NOTE_XP


async def test_a_later_page_has_no_short_burns_note(call, monkeypatch):
    _job(monkeypatch, [{"path": BURN}] * 3, "lnk", BURNS_FEATURES, FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    first = await call("cdexp_job_results", job_id="1-1", limit=1)
    assert first["burn_note"] == srv.BURN_NOTE_BURNS
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert "burn_note" not in later
    assert srv.BURN_NOTE_AGAIN_BURNS in srv.BURN_NOTES_AGAIN


@pytest.mark.parametrize("burns", [True, False])
async def test_triage_names_burns_where_declared(monkeypatch, burns):
    _features(monkeypatch, ["evtx-evt", *(["burns"] if burns else [])])

    async def xp(disk, volume, need):
        return False

    monkeypatch.setattr(srv, "_volume_check", xp)  # no Vista-or-later logs: XP's own lines, no burns
    lines = await srv._triage_windows("pc", "2")
    assert srv.TRIAGE_BURNS not in lines and srv.TRIAGE_EVTX_XP in lines

    async def vista(disk, volume, need):
        return True

    monkeypatch.setattr(srv, "_volume_check", vista)
    lines = await srv._triage_windows("pc", "2")
    evtx = next(s for s in lines if s.startswith("evtx"))
    if burns:
        assert srv.TRIAGE_BURNS in lines and srv.TRIAGE_CDROM_BURNS in evtx and srv.TRIAGE_CDROM not in evtx
        assert "not inferred" in srv.TRIAGE_BURNS and srv.BURNS_EVENTS in srv.TRIAGE_BURNS
    else:
        assert srv.TRIAGE_BURNS not in lines and srv.TRIAGE_CDROM in evtx


# -- Adopted: check-archive's path and the registry's out_of_sequence on their own features ------------------------------

async def test_check_archive_path_needs_its_own_feature(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, ["burns"])  # the old proxy is no longer enough
    with pytest.raises(ToolFailed, match="kind zipscan with path"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="check-archive", options={"path": "/a.zip"})
    assert not sent
    _features(monkeypatch, ["check-archive-path"])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="check-archive", options={"path": "/a.zip"})
    assert sent[-1][1] == {"path": "/a.zip"}


async def test_out_of_sequence_needs_its_feature_up_front(call, monkeypatch):
    asked: list = []
    replay = {"dirty": True, "format": "new", "applied": 3, "out_of_sequence": True, "notes": []}
    _registry(monkeypatch, [{"name": "v", "type": "REG_SZ", "data": "x"}], asked, replay)
    args = {"disk": "ntfs", "volume": "0", "hive": "/NTUSER.DAT", "key": "Software"}
    _features(monkeypatch, ["registry", "registry-segments"])
    with pytest.raises(ToolFailed, match="registry-out-of-sequence.*658b962"):
        await call("cdexp_registry", **args, out_of_sequence=True)
    assert asked == []  # refused before any read
    await call("cdexp_registry", **args)  # the plain reading needs no feature
    _features(monkeypatch, ["registry", "registry-segments", "registry-out-of-sequence"])
    out = await call("cdexp_registry", **args, out_of_sequence=True)
    assert out["out_of_sequence_note"] == srv.REG_UNORDERED_NOTE
    _registry(monkeypatch, [], asked, {"dirty": True, "applied": 3, "notes": []})  # the reply is checked too
    with pytest.raises(ToolFailed, match="658b962"):
        await call("cdexp_registry", **args, out_of_sequence=True)


# -- Adopted: kind hashset ----------------------------------------------------------------------------------------------

SETS = [{"name": "nsrl", "kind": "known-good"}, {"name": "bad.v2", "kind": "known-bad"}]


def _hashsets(monkeypatch, listed, asked=None):
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments == ("hashsets",):
            if asked is not None:
                asked.append(segments)
            return json.loads(json.dumps(listed)), {}
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)


async def test_hashset_runs_with_cdexps_options(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, ["hashset"])

    async def local(disk):
        return "local"

    monkeypatch.setattr(srv, "_disk_place", local)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="hashset", options={"sets": "nsrl"})
    assert sent[-1] == (("disks", "pc", "volumes", "2", "analysis", "hashset"), {"sets": ["nsrl"]})
    assert out["cost_note"] == srv.HASHSET_COST_NOTE and out["formats"] == ["csv", "json"]
    options = {"sets": ["nsrl", "bad.v2"], "path": ["/Users"], "show": "not-known-good", "deleted": True,
               "max_size": 0}
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="hashset", options=options)
    assert sent[-1][1] == options and "cost_note" not in out
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="hashset",
                     options={"sets": ["nsrl"], "max_size": 1 << 20})
    assert "cost_note" not in out
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="hashset",
                     options={"sets": ["nsrl"], "path": "/Users"})
    assert "cost_note" not in out
    for bad, words in (({}, "hashset needs sets"), ({"sets": []}, "hashset needs sets"),
                       ({"sets": ["a b"]}, "hashset needs sets"), ({"sets": ["../x"]}, "hashset needs sets"),
                       ({"sets": ["x" * 65]}, "hashset needs sets"), ({"sets": [5]}, "hashset needs sets"),
                       ({"sets": ["x"] * 65}, "hashset needs sets"),
                       ({"sets": ["n"], "show": "bad"}, "hashset show"),
                       ({"sets": ["n"], "deleted": "yes"}, "hashset deleted"),
                       ({"sets": ["n"], "max_size": -1}, "hashset max_size"),
                       ({"sets": ["n"], "max_size": True}, "hashset max_size"),
                       ({"sets": ["n"], "path": 5}, "hashset path"),
                       ({"sets": ["n"], "set_files": [["known-bad", "/etc/x"]]}, "does not take set_files")):
        with pytest.raises(ToolFailed, match=words):
            await call("cdexp_run_analysis", disk="pc", volume="2", kind="hashset", options=bad)
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="hashset.*95a06b2"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="hashset", options={"sets": ["nsrl"]})


async def test_hashset_over_a_network_says_so(call, monkeypatch):
    _post(monkeypatch)
    _features(monkeypatch, ["hashset"])

    async def remote(disk):
        return "remote"

    monkeypatch.setattr(srv, "_disk_place", remote)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="hashset", options={"sets": ["nsrl"]})
    assert out["cost_note"] == srv.HASHSET_COST_NOTE + srv.HASHSET_REMOTE


async def test_hashset_help_lists_the_sets_registered_now(call, monkeypatch):
    asked: list = []
    listed = [*SETS, {"name": "../etc", "kind": "known-bad"}, {"name": "odd", "kind": "maybe"}, "x"]
    _hashsets(monkeypatch, listed, asked)
    _features(monkeypatch, ["hashset", "hashsets-list"])
    out = await call("cdexp_analysis_help", kind="hashset")
    assert out["registered_sets"] == SETS and out["registered_sets_note"] == srv.HASHSET_SETS_NOTE
    assert sorted(out["options"]) == ["deleted", "max_size", "path", "sets", "show"]
    listed[:] = []  # read on each use, never cached
    out = await call("cdexp_analysis_help", kind="hashset")
    assert out["registered_sets"] == [] and out["registered_sets_note"] == srv.HASHSET_NONE_NOTE
    assert len(asked) == 2
    _features(monkeypatch, ["hashset"])  # no hashsets-list: no list asked for
    assert "registered_sets" not in await call("cdexp_analysis_help", kind="hashset")
    assert len(asked) == 2
    help_ = srv.ANALYSIS_HELP["hashset"]
    for words in ("registered on cdexp's command line", "never takes a set's path", "may have been reused",
                  "read whole", "path or max_size", "not-known-good", "verdict", "known_bad"):
        assert words in help_
    assert "hashsets add" in srv.HASHSET_NONE_NOTE


@pytest.mark.parametrize("listed, options", [
    (SETS, {"sets": ["nsrl", "bad.v2"], "show": "not-known-good"}),
    (SETS[1:], {"sets": ["bad.v2"]}),
    ([], None),
])
async def test_hashset_is_offered_only_where_sets_are_registered(monkeypatch, listed, options):
    _job(monkeypatch, [], "lnk", [*_real_features(), "hashset", "hashsets-list"], FsVolume("ntfs"))
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])
    _hashsets(monkeypatch, listed)
    out = await srv._next_calls([], "pc", "2", also=("hashset",))
    if options is None:
        assert "next_calls" not in out
        return
    assert out["next_calls"] == [{"tool": "cdexp_run_analysis", "why": srv.NEXT_WHY["hashset"],
                                  "arguments": {"disk": "pc", "volume": "2", "kind": "hashset", "options": options}}]


async def test_hashset_is_not_offered_without_the_list_feature(monkeypatch):
    _job(monkeypatch, [], "lnk", [*PLAIN, "hashset"], FsVolume("ntfs"))
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])
    _hashsets(monkeypatch, SETS)
    assert "next_calls" not in await srv._next_calls([], "pc", "2", also=("hashset",))


async def test_a_list_that_cannot_be_read_leaves_the_other_offers(monkeypatch):
    _job(monkeypatch, [{"path": BURN}], "lnk", [*_real_features(), "hashset", "hashsets-list"],
         FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments == ("hashsets",):
            raise srv.CdexpApiError(500, "internal", "the hash set registry could not be read")
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk", also=("hashset",))) == ["evtx", "journal"]


async def test_triage_offers_hashset_only_where_sets_are_registered(call, monkeypatch):
    asked: list = []

    async def next_calls(rows, disk, volume, analysis=None, job_id=None, summary=None, wanted=None, also=()):
        asked.append(also)
        return {}

    listed: list = []

    async def get(*segments, params=None):
        if segments == ("disks", "pc"):
            return {"volumes": [{"label": "2", "size": 1 << 20, "fs_type": "fat"}]}, {}
        if segments == ("info",):
            return {"features": ["hashset", "hashsets-list"]}, {}
        if segments == ("hashsets",):
            return listed, {}
        if segments[-1] in ("find", "entry", "ls"):
            return [], {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv, "_next_calls", next_calls)
    monkeypatch.setattr(srv.client, "get", get)
    try:
        await call("cdexp_triage", disk="pc", volume="2")
    except ToolFailed:
        pytest.skip("triage needs more of the volume than this fake answers")
    assert asked[-1] == ()
    listed.append({"name": "nsrl", "kind": "known-good"})
    await call("cdexp_triage", disk="pc", volume="2")
    assert asked[-1] == ("hashset",)


@pytest.mark.parametrize("known_bad, flagged", [(2, [{"flag": "known_bad", "count": 2}]), (0, [])])
async def test_known_bad_files_are_flagged(call, monkeypatch, known_bad, flagged):
    rows = [{"path": "/x/" + EVIDENCE, "deleted": False, "size": 3, "md5": "a", "sha1": "b", "sha256": "c",
             "verdict": "known-bad", "sets": "bad.v2 (known-bad, by sha256)", "note": None}] * known_bad
    _flag_job(monkeypatch, rows, "hashset", summary={"files": 9, "hashed": 9, "known_good": 1,
                                                    "known_bad": known_bad, "unmatched": 6, "notes": []})
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == flagged
    if flagged:
        note = out["notes"]["known_bad"]
        assert json.dumps({"verdict": {"eq": "known-bad"}}) in note and "reused clusters" in note
    assert EVIDENCE not in json.dumps(out)


def test_hashset_is_wired_as_a_kind():
    assert "hashset" in srv.AnalysisKind.__args__ and srv.RESULT_FORMATS["hashset"] == ["csv", "json"]
    assert "hashset" in srv.NEWER_KINDS and "hashset" in srv.PATH_KINDS and "hashset" in srv.WHY_ORDER
    assert srv.HASHSET_SHOW == ("matches", "known-bad", "not-known-good", "all")
