"""cdexp adoptions of 2026-11-04 (cdexp 4b84a02..21acf2e): ext-deleted's likely_basis and its "none:" reasons, evtx's
decoded Security logons and XP's W32Time 35, Workstation 3260 and EventLog 6011, mail's from_owner, empty stores and
other programs' mail not read (counted first and flagged), browser-history's host, search_from and same_as (each visit
once), exif's videos (those not read counted first and flagged), and the journal lifecycles' deleted_as with its
caveat."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from conftest import CDEXP_SRC
from test_round26 import EVIDENCE, Volume, _done, _job
from test_round28 import _generation, _real_features
from test_round30 import SYSEVENT
from test_round36 import XP_FEATURES, _flag_job

import clouddiskexplorer_mcp.server as srv

CDEXP_OPS = CDEXP_SRC / "cdexp" / "ops.py"
NEW_FEATURES = ("ext-likely-basis", "evtx-decoded-logons", "mail-owner", "browser-host-same-as", "exif-video",
                "journal-deleted-as")


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_job_options", "_burn_seen",
                 "_burn_files_cache", "_flag_checked", "_results_read", "_row_counts_cache", "_offers", "_job_offers"):
        monkeypatch.setattr(srv, name, {})
    # 2026-12-03: client.generation() starts the cdexp gui; run alone, this file had none started (row counts gave {})
    _generation(monkeypatch)


def test_cdexp_declares_every_feature_adopted_and_the_readme_names_each():
    real = _real_features(burns=True)
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    for feature in NEW_FEATURES:
        assert feature in real
        assert f"feature `{feature}`" in readme


# -- 1: ext-deleted likely_basis ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("column", ["likely_basis", "deleted_as", "likely_from"])
def test_max_cell_chars_never_cuts_likely_basis_or_deleted_as(column):
    value = "replaced: its name was taken by 1234-5, 3 s after this was deleted " * 20
    assert srv._keep_cell(column, value)
    rows, _ = srv._cut_cells([{column: value, "other": value}], 40)[:2]
    assert rows[0][column] == value and rows[0]["other"] != value


def test_the_ext_deleted_help_names_likely_basis_and_its_codes():
    help_ = srv.ANALYSIS_HELP["ext-deleted"]
    for words in ("likely_basis (", "ext-likely-basis", "live-before-deletion", "only-name-after-creation",
                  "only-name-after-deletion", '"none:"', "always holds the likely one", "against likely_name"):
        assert words in help_


def test_the_codes_are_cdexps():
    source = __import__("conftest").cdexp_ops_text() if CDEXP_OPS.exists() else pytest.skip("cdexp's source is not here")
    for code in ("live-before-deletion", "only-name-after-creation", "only-name-after-deletion"):
        assert f'likely_basis = "{code}"' in source


# -- 2: evtx decoded logons -----------------------------------------------------------------------------------------------

def test_the_evtx_note_names_the_logons_decoded_and_a_where_that_reads_them():
    note = srv.EVTX_IDS_NOTE
    assert "evtx-decoded-logons" in note and json.dumps(srv.LOGONS_WHERE) in note
    for words in ("4624", "4625", "4634", "4647", "4648", "W32Time 35", "Workstation 3260", "EventLog 6011",
                  "TargetLogonId"):
        assert words in note
    help_ = srv.ANALYSIS_HELP["evtx"]
    assert "evtx-decoded-logons" in help_ and len(help_) < 1300


@pytest.mark.parametrize("row, kept", [
    ({"provider": "Microsoft-Windows-Security-Auditing", "event_id": 4624}, True),
    ({"provider": "Microsoft-Windows-Security-Auditing", "event_id": 4648}, True),
    ({"provider": "Microsoft-Windows-Security-Auditing", "event_id": 4672}, False),  # special privileges: no logon
    ({"provider": "Microsoft-Windows-Eventlog", "event_id": 4624}, False),  # the ID means nothing without the provider
])
def test_the_logons_where_is_valid_and_keeps_only_the_logons(row, kept):
    tests = srv._where_tests(srv.LOGONS_WHERE)
    assert all(srv._passes(row.get(k), t) for k, t in tests.items()) == kept
    assert srv.LOGON_IDS == [4624, 4625, 4634, 4647, 4648]


def test_the_xp_whys_say_the_events_are_decoded():
    for why in ("evtx-evt", "evtx-dhcp"):
        assert srv.XP_DECODED_WHY in srv.NEXT_WHY[why]
    assert json.dumps(srv.XP_DECODED_WHERE) in srv.XP_DECODED_WHY
    srv._where_tests(srv.XP_DECODED_WHERE)
    assert srv.XP_DECODED_WHERE == {"decoded": {"exists": True}}


@pytest.mark.parametrize("declared", [True, False])
async def test_a_whole_xp_evtx_job_also_reads_every_decoded_record_where_cdexp_decodes_them(call, monkeypatch,
                                                                                            declared):
    features = XP_FEATURES + (["evtx-decoded-logons"] if declared else [])
    _flag_job(monkeypatch, [{"provider": "Dhcp", "data": EVIDENCE}], "evtx", features, files=[SYSEVENT])
    out = await call("cdexp_job_status", job_id="1-1")
    assert out["read_with"]["arguments"]["where"] == srv.XP_WHERE
    if declared:
        assert out["read_also"] == {"tool": "cdexp_job_results",
                                    "arguments": {"job_id": "1-1", "where": srv.XP_DECODED_WHERE},
                                    "why": srv.XP_READ_ALSO_WHY}
    else:
        assert "read_also" not in out
    assert EVIDENCE not in json.dumps(out.get("read_also"))


async def test_no_read_also_without_the_read_with(call, monkeypatch):
    _flag_job(monkeypatch, [{"provider": "Dhcp"}], "evtx", XP_FEATURES + ["evtx-decoded-logons"], files=[],
              entries=[srv.VISTA_LOGS])
    out = await call("cdexp_job_status", job_id="1-1")
    assert "read_with" not in out and "read_also" not in out


# -- 3: mail's other programs not read ----------------------------------------------------------------------------------

def test_the_mail_clients_are_cdexps_fixed_names():
    if not CDEXP_OPS.exists():
        pytest.skip("cdexp's source is not here")
    tree = __import__("conftest").cdexp_ops_tree()
    value = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                 and any(getattr(t, "id", None) == "UNREAD_MAIL" for t in node.targets))
    theirs = [what for what, _ in ast.literal_eval(value)]  # fewer as cdexp learns to read them: an older one still gives the others
    assert theirs and set(theirs) <= set(srv.MAIL_CLIENTS)


CLIENTS = {srv.MAIL_CLIENTS[0]: 3, srv.MAIL_CLIENTS[3]: 2, EVIDENCE + " (.x)": 4, srv.MAIL_CLIENTS[1]: 0,
           srv.MAIL_CLIENTS[2]: True}
MAIL_SUMMARY = {"stores": 1, "messages": 2, "stores_not_read": 0, "empty_stores": 1, "clients_not_read": CLIENTS,
                "notes": ["a note"]}


async def test_other_mail_programs_files_lead_the_mail_job_and_are_flagged(call, monkeypatch):
    _job(monkeypatch, [{"store": "/x.dbx", "subject": EVIDENCE}], "mail", ["mail", "mail-owner"], summary=MAIL_SUMMARY)
    out = await srv._finished(_done("mail"))
    assert list(out)[:3] == ["clients_not_read", "clients_not_read_by", "clients_not_read_note"]
    assert out["clients_not_read"] == 9  # the unknown kind counted, never named; zero and true not counted
    assert out["clients_not_read_by"] == {srv.MAIL_CLIENTS[0]: 3, srv.MAIL_CLIENTS[3]: 2}
    assert EVIDENCE not in json.dumps({k: out[k] for k in srv.CLIENTS_TOP})
    assert {"flag": "clients_not_read", "count": 9, "by": out["clients_not_read_by"]} in srv._flag_checked["1-1"]
    assert srv.FLAG_NOTES["clients_not_read"] == srv.CLIENTS_NOT_READ_NOTE


@pytest.mark.parametrize("listed", [{}, {srv.MAIL_CLIENTS[0]: 0}, [3], None, {EVIDENCE: 2}])
def test_no_count_where_cdexp_gives_none(listed):
    out = srv._unread_note("mail", {"clients_not_read": listed})
    if listed == {EVIDENCE: 2}:
        assert out == {"clients_not_read": 2, "clients_not_read_note": srv.CLIENTS_NOT_READ_NOTE}
    else:
        assert out == {}
    assert srv._unread_note("exif", {"clients_not_read": {srv.MAIL_CLIENTS[0]: 1}}) == {}


async def test_the_first_results_page_carries_the_count(call, monkeypatch):
    _job(monkeypatch, [{"store": "/x.dbx", "subject": "s"}] * 3, "mail", ["mail"], summary=MAIL_SUMMARY)
    first = await call("cdexp_job_results", job_id="1-1", limit=1)
    assert first["clients_not_read"] == 9 and list(first).index("clients_not_read") < list(first).index("rows")
    assert "clients_not_read" not in await call("cdexp_job_results", job_id="1-1", offset=1)


async def test_the_counts_ride_on_the_started_result(call, monkeypatch):
    _job(monkeypatch, [{"file": "/a.jpg"}], "exif", ["exif", "exif-video"],
         summary={"files": 1, "videos": 0, "videos_not_read": 2, "notes": []})
    started_job = {"id": "1-1", "kind": "analysis", "status": "done", "analysis": "exif", "disk": "pc",
                   "volume": "2", "result": {"rows": 1}}

    async def post(*segments, body=None):
        return {"job": {**started_job, "id": 1}}

    async def with_job(started):
        return {"job": started_job}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", with_job)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="exif", options={"path": "/DCIM"})
    assert list(out)[1:3] == ["videos_not_read", "videos_not_read_note"] and out["videos_not_read"] == 2


def test_the_mail_help_names_from_owner_and_the_counts():
    help_ = srv.ANALYSIS_HELP["mail"]
    for words in ("from_owner", "mail-owner", "summary.empty_stores", "summary.clients_not_read", "an inference"):
        assert words in help_


# -- 4: browser-history same_as -----------------------------------------------------------------------------------------

VISIT = "http://example.test/login.php"
BROWSER_ROWS = [{"kind": "visit", "url": VISIT, "same_as": None},
                {"kind": "visit", "url": VISIT, "same_as": "/Documents and Settings/a/MSHist01/index.dat"},
                {"kind": "visit", "url": "http://example.test/" + EVIDENCE, "same_as": None}]


@pytest.mark.parametrize("declared, copies", [(True, {"visit": 1}), (False, {"visit": 1}), (True, {}),
                                              (True, {"visit": 0}), (True, None)])
async def test_a_browser_job_with_copies_reads_each_visit_once(monkeypatch, declared, copies):
    summary = {"notes": [], **({"same_as": copies} if copies is not None else {})}
    _job(monkeypatch, BROWSER_ROWS, "browser-history",
         ["browser-history"] + (["browser-host-same-as"] if declared else []), summary=summary)
    out = await srv._finished(_done("browser-history"))
    assert out["login_names"] == 1  # the copy is not counted
    if declared and copies and copies["visit"]:
        assert out["same_as_copies"] == 1 and out["same_as_note"] == srv.SAME_AS_NOTE
        assert out["read_with"] == {"tool": "cdexp_job_results",
                                    "arguments": {"job_id": "1-1", "where": {"same_as": {"exists": False},
                                                                             "kind": "visit"}},
                                    "why": srv.SAME_AS_WHY}
        assert out["login_names_note"] == srv.LOGIN_NAMES_ONCE_NOTE
        assert json.dumps(srv.LOGIN_ONCE_WHERE) in out["login_names_note"]
    else:
        assert "same_as_copies" not in out and "read_with" not in out
        assert out["login_names_note"] == srv.LOGIN_NAMES_NOTE
    assert EVIDENCE not in json.dumps(out.get("read_with"))


@pytest.mark.parametrize("cell, kept", [(None, True), ("/a/index.dat", False)])
def test_the_same_as_where_keeps_the_first_listing(cell, kept):
    test = srv._where_tests(srv.SAME_AS_WHERE)["same_as"]
    assert srv._passes(cell, test) == kept
    tests = srv._where_tests(srv.LOGIN_ONCE_WHERE)
    assert all(srv._passes({"url": VISIT, "same_as": cell, "kind": "visit"}.get(k), t)
               for k, t in tests.items()) == kept


@pytest.mark.parametrize("kind, kept", [("visit", True), ("host", False), ("search", False)])
def test_the_visit_where_leaves_out_ies_host_records(kind, kept):
    # cdexp 65e4ae39: IE's ":Host:" records (a site's day record) are kind host, not visits
    tests = srv._where_tests(srv.SAME_AS_WHERE)
    assert all(srv._passes({"same_as": None, "kind": kind}.get(k), t) for k, t in tests.items()) == kept


def test_the_browser_help_names_host_search_from_and_same_as():
    help_ = srv.ANALYSIS_HELP["browser-history"]
    for words in ("host (", "search_from", "same_as", "browser-host-same-as", "summary.same_as",
                  json.dumps(srv.SAME_AS_WHERE)):
        assert words in help_


# -- 5: exif videos -----------------------------------------------------------------------------------------------------

async def test_videos_not_read_lead_the_exif_job_and_are_flagged(monkeypatch):
    _job(monkeypatch, [{"file": "/a.mp4", "media": "video"}], "exif", ["exif", "exif-video"],
         summary={"files": 1, "videos": 1, "videos_not_read": 3, "notes": [f"not read: 3 video file(s) {EVIDENCE}"]})
    out = await srv._finished(_done("exif"))
    assert list(out)[:2] == ["videos_not_read", "videos_not_read_note"] and out["videos_not_read"] == 3
    assert {"flag": "videos_not_read", "count": 3} in srv._flag_checked["1-1"]
    assert srv.FLAG_NOTES["videos_not_read"] == srv.VIDEOS_NOT_READ_NOTE and EVIDENCE not in srv.VIDEOS_NOT_READ_NOTE


@pytest.mark.parametrize("summary", [{"videos_not_read": 0}, {"videos_not_read": True}, {"videos_not_read": "3"}, {}])
def test_no_video_count_where_none_is_given(summary):
    assert srv._unread_note("exif", summary) == {}


def test_the_exif_help_names_media_duration_and_the_videos_not_read():
    help_ = srv.ANALYSIS_HELP["exif"]
    for words in ("media", "duration", "exif-video", "summary.videos_not_read", "MP4 and QuickTime"):
        assert words in help_


# -- 6: journal deleted_as ----------------------------------------------------------------------------------------------

async def test_a_journal_with_deleted_as_counts_carries_the_caveat(monkeypatch):
    summary = {"lifecycles": 9, "deleted_as": {"deleted": 5, "download placeholder": 2, "replaced": 0,
                                               EVIDENCE: 1}, "notes": []}
    _job(monkeypatch, [{"file": "1-1", "path": "/x", "deleted_as": "deleted"}], "journal", ["journal"],
         summary=summary)
    out = await srv._finished(_done("journal"))
    assert out["deleted_as_counts"] == {"download placeholder": 2, "deleted": 5}
    assert out["deleted_as_note"] == srv.DELETED_AS_NOTE and EVIDENCE not in json.dumps(out["deleted_as_counts"])
    assert list(out["deleted_as_counts"]) == ["download placeholder", "deleted"]


@pytest.mark.parametrize("counts", [None, {}, {"deleted": 0}, ["deleted"], {EVIDENCE: 3},
                                    {"replaced": True, "deleted": "3"}])
def test_no_deleted_as_counts_where_none_is_given(counts):
    assert srv._deleted_as_counts({"deleted_as": counts}) == {}


def test_the_deleted_as_caveat_is_cdexps():
    for text in (srv.DELETED_AS_NOTE, srv.ANALYSIS_HELP["journal"]):
        assert '"deleted" is not "deleted by the user"' in text and "any program can choose" in text
        assert "does not record who or what deleted a file" in text
    help_ = srv.ANALYSIS_HELP["journal"]
    assert "deleted_as" in help_ and "journal-deleted-as" in help_ and ".crdownload" in help_
    if CDEXP_OPS.exists():
        source = __import__("conftest").cdexp_ops_text()
        assert all(re.search(rf'"{kind}[:"]|f"{kind}:', source) for kind in srv.DELETED_AS_KINDS)


# -- the rules every agent-visible string keeps -----------------------------------------------------------------------

def test_the_new_notes_are_fixed_words():
    for text in (srv.CLIENTS_NOT_READ_NOTE, srv.VIDEOS_NOT_READ_NOTE, srv.SAME_AS_NOTE, srv.DELETED_AS_NOTE,
                 srv.XP_DECODED_WHY, srv.XP_READ_ALSO_WHY, srv.EVTX_LOGONS_SENTENCE, srv.LOGIN_NAMES_ONCE_NOTE):
        assert "{" not in text.replace(json.dumps(srv.LOGIN_ONCE_WHERE), "").replace(
            json.dumps(srv.LOGONS_WHERE), "").replace(json.dumps(srv.XP_DECODED_WHERE), "")
