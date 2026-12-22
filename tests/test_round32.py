"""Fixes from eval round 32: the burn notes place DAT/FIL/POST#####.tmp in the user's temporary folder, not in
Burn/Burn (a factual error the round's agent found), and a journal under Burn/Burn leaves them out; a sticky-notes job
puts its count of notes and a pointer first; the search-index why no longer says its mail-only call marks files the
volume no longer holds; the shadow copy's google-drive why gives the copy's creation time from cdexp's note; the
clock-changes and XP evtx whys name their concrete gain; a long note given twice on one page is given once; find and
ls with types keep the type fields among chosen fields; search_bytes takes hex; a summary journal carries its text."""
from __future__ import annotations

import json

import pytest
from conftest import ToolFailed
from test_round26 import EVIDENCE, GONE, Volume, _done, _job
from test_round27 import FsVolume
from test_round28 import _real_features
from test_round29 import LIFECYCLES_BURN
from test_round31 import _cdrom_seen, _journal
from test_vault import features_on, prefix  # noqa: F401 - fixtures

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import vault
from clouddiskexplorer_mcp.client import CdexpApiError


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: where the burn's working files are --------------------------------------------------------------------------

def _burn_texts() -> dict[str, str]:
    return {name: getattr(srv, name) for name in (
        "BURN_NOTE", "BURN_NOTE_XP", "BURN_NOTE_AGAIN", "BURN_NOTE_AGAIN_XP", "BURN_CDROM_NOTE", "BURN_SETTING_NOTE",
        "JOURNAL_BURN_COST", "BURN_LIFECYCLES_WHY")} | {
        "why journal-burn": srv.NEXT_WHY["journal-burn"], "why evtx": srv.NEXT_WHY["evtx"],
        "tail": srv.NARROWER_TAIL["journal-burn"], "help journal": srv.ANALYSIS_HELP["journal"],
        "appdata": srv.APPDATA_EVIDENCE}


@pytest.mark.parametrize("name", list(_burn_texts()))
def test_no_text_places_the_working_files_in_burn_burn(name):
    text = _burn_texts()[name]
    for wrong in ("in that folder as DAT", "journal under that folder", "staging folder", "stages", "staging file",
                  "appear there at each mastered burn", "(under: that folder)", "Burn/Burn before each"):
        assert wrong not in text, (name, wrong)
    if "DAT" in text and name != "appdata":
        assert "AppData/Local/Temp" in text, name


@pytest.mark.parametrize("name", ["BURN_NOTE", "BURN_NOTE_XP", "BURN_CDROM_NOTE", "why journal-burn", "help journal"])
def test_burn_texts_say_what_burn_burn_holds_and_where_the_working_files_are(name):
    text = _burn_texts()[name]
    assert "Burn/Burn" in text and "waiting to be written" in text
    assert "temporary folder" in text and "AppData/Local/Temp" in text
    if name in ("BURN_NOTE", "BURN_NOTE_XP", "help journal"):
        assert "no under" in text and "under Burn/Burn leaves them out" in text


@pytest.mark.parametrize("options, leaves_out", [
    ({"under": "/Users/x/AppData/Local/Microsoft/Windows/Burn/Burn"}, True),
    ({"under": "/Users/x/AppData/Local/Microsoft/Windows"}, True),
    ({"under": "/Users/x/AppData/Local/Temp"}, False), ({"under": "/users/X/appdata/local/temp/"}, False),
    ({"under": "/Users/x/AppData/Local/Temp/sub"}, True),  # the files are made in Temp itself
    ({"under": "/Users/x/AppData"}, False), ({"under": "/Users/x"}, False),
    ({"exclude": ["*/AppData/Local/Temp/*"]}, True), ({"exclude": ["*/Burn/Burn/*"]}, False),
    ({"exclude": ["/Users/informant/AppData/Local/Temp/*"]}, True),
])
def test_a_journal_leaves_the_working_files_out_unless_it_reads_the_temporary_folder(options, leaves_out):
    assert srv._journal_leaves_out_burn(options) is leaves_out


async def test_a_journal_under_burn_burn_offers_the_working_files_journal_again(call, monkeypatch):
    await _cdrom_seen(monkeypatch)
    _journal(monkeypatch, {"under": f"/Users/{EVIDENCE}/AppData/Local/Microsoft/Windows/Burn/Burn"})
    out = await srv._finished(_done("journal"))
    offer = next(c for c in out["next_calls"] if c["arguments"]["kind"] == "journal")
    assert offer["arguments"] == LIFECYCLES_BURN and "under" not in offer["arguments"]["options"]
    assert offer["why"].endswith(srv.NARROWER_TAIL["journal-burn"]) and EVIDENCE not in json.dumps(out["next_calls"])


async def test_a_journal_under_the_temporary_folder_is_not_offered_again(call, monkeypatch):
    await _cdrom_seen(monkeypatch)
    _journal(monkeypatch, {"under": f"/Users/{EVIDENCE}/AppData/Local/Temp", "name": ["DAT*.tmp", "FIL*.tmp",
                                                                                     "POST*.tmp"]})
    out = await srv._finished(_done("journal"))
    assert not [c for c in out.get("next_calls", []) if c["arguments"]["kind"] == "journal"]


def test_the_burn_texts_are_generic():
    for text in _burn_texts().values():
        assert "informant" not in text.casefold() and "Q32" not in text and "CFReDS" not in text


# -- 2: sticky notes first ------------------------------------------------------------------------------------------

STICKY_ROW = {"path": "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt", "text": EVIDENCE,
              "id_time": "2015-03-24T18:31:17Z", "created": "2015-03-24T18:31:17Z", "source": "storage"}


async def test_a_sticky_job_puts_its_count_and_pointer_first(call, monkeypatch):
    _job(monkeypatch, [STICKY_ROW, {**STICKY_ROW, "text": ""}], "sticky-notes", ["sticky-notes"], FsVolume("ntfs"))
    out = await srv._finished(_done("sticky-notes"))
    assert list(out)[:2] == ["sticky_text_rows", "sticky_found_note"]
    assert out["sticky_text_rows"] == 1 and out["sticky_found_note"] == srv.STICKY_FOUND_NOTE
    assert out["sticky_note"] == srv.STICKY_ROWS_NOTE and out["rows_here"][0] == STICKY_ROW
    assert EVIDENCE not in srv.STICKY_FOUND_NOTE and "finding to report" in srv.STICKY_FOUND_NOTE

    async def job(_job_id):
        return _done("sticky-notes")

    monkeypatch.setattr(srv, "_job", job)
    status = await call("cdexp_job_status", job_id="1-1")
    assert list(status)[1:3] == ["sticky_text_rows", "sticky_found_note"]  # after _untrusted


async def test_a_started_sticky_job_puts_the_count_at_the_top(call, monkeypatch):
    _job(monkeypatch, [STICKY_ROW], "sticky-notes", ["sticky-notes"], FsVolume("ntfs"))

    async def post(*segments, body=None):
        return {"job": _done("sticky-notes")}

    monkeypatch.setattr(srv.client, "post", post)
    out = await srv.cdexp_run_analysis(disk="pc", kind="sticky-notes", volume="2", options={}, wait_seconds=0,
                                       confirm_cost=False)
    assert list(out)[:3] == ["_untrusted", "sticky_text_rows", "sticky_found_note"]
    assert out["sticky_text_rows"] == 1 and EVIDENCE not in json.dumps({k: out[k] for k in list(out)[1:3]})


@pytest.mark.parametrize("rows, analysis", [([{**STICKY_ROW, "text": None}], "sticky-notes"),
                                            ([{"text": EVIDENCE}], "mail")])
async def test_no_sticky_count_without_a_notes_text(monkeypatch, rows, analysis):
    _job(monkeypatch, rows, analysis, [analysis], FsVolume("ntfs"))
    out = await srv._finished(_done(analysis))
    assert "sticky_text_rows" not in out and "sticky_found_note" not in out


def test_a_count_of_rows_not_all_read_says_at_least():
    assert srv._sticky_found("sticky-notes", [STICKY_ROW] * 3, 300) == {
        "sticky_text_rows_at_least": 3, "sticky_found_note": srv.STICKY_FOUND_NOTE}


# -- 3: search-index's on_volume is said where it applies -------------------------------------------------------------

def test_the_search_index_why_does_not_claim_on_volume_for_its_mail_only_call():
    why = srv.SEARCH_ON_VOLUME_WHY
    assert srv.NEXT_OPTIONS["search-index"] == {"stores": ["mapi15"]}
    assert "without stores" in why and "files and mail the volume or the store no longer holds" in why


# -- 4: the shadow copy's creation time from cdexp's note --------------------------------------------------------------

MADE = {"notes": [GONE["notes"][0] + "; the volume's shadow copies may hold them live: run google-drive on "
                  "2@vss1 (made 2015-03-25T14:57:27Z), 2@vss2 (made 2015-03-26T01:02:03Z)", "x " + EVIDENCE]}


async def test_the_shadow_copys_why_gives_when_it_was_made(call, monkeypatch):
    volume = Volume(volumes=["2", "2@vss1", "2@vss2", "12@vss1"])
    _job(monkeypatch, [{"event": EVIDENCE}], "google-drive", ["google-drive"], volume, summary=MADE)
    out = await srv._finished(_done("google-drive"))
    whys = {c["arguments"]["volume"]: c["why"] for c in out["next_calls"]}
    assert whys["2@vss1"] == srv.NEXT_WHY["google-drive-shadow"] + srv.SHADOW_MADE_WHY.format(
        time="2015-03-25T14:57:27Z")
    assert whys["2@vss2"].endswith("made 2015-03-26T01:02:03Z (UTC): compare that with their deletion in this "
                                   "job's rows")
    assert EVIDENCE not in json.dumps(out["next_calls"])


@pytest.mark.parametrize("notes", [GONE["notes"], ["2@vss1 (made 2015-03-25T14:57:27Z)"],  # not the gone note
                                   [GONE["notes"][0] + "; run google-drive on 2@vss1 (made soon)"],
                                   [GONE["notes"][0] + "; run google-drive on 12@vss1 (made 2015-03-25T14:57:27Z)"]])
def test_no_time_without_cdexps_note_for_that_copy(notes):
    assert srv._shadow_made({"notes": notes}, "2@vss1") is None


REAL_HINT = "; the volume's shadow copies may hold them live: run google-drive on 2@vss1 (made 2015-03-25T10:00:00Z)"
GONE_TAIL = ": deleted, read where their data still is: snapshot.db, sync_config.db"
DRIVE = "/Users/u/AppData/Local/Google/Drive/"


@pytest.mark.parametrize("notes", [
    # Review of c89a992: an account folder's name (evidence) forging the label and a time.
    [DRIVE + "x 2@vss1 (made 2001-01-01T00:00:00Z)" + GONE_TAIL + REAL_HINT],
    [DRIVE + "q,2@vss1 (made 1999-09-09T09:09:09Z)" + GONE_TAIL + REAL_HINT, DRIVE + "u" + GONE_TAIL + REAL_HINT],
    [DRIVE + "x" + GONE_TAIL + REAL_HINT, DRIVE + "y" + GONE_TAIL + REAL_HINT],
    # A folder name holding cdexp's whole tail with a forged time, then cdexp's own.
    [DRIVE + "x" + GONE_TAIL + REAL_HINT.replace("2015-03-25T10", "2001-01-01T00") + "/u" + GONE_TAIL + REAL_HINT],
])
def test_a_forged_folder_name_never_gives_the_time(notes):
    assert srv._shadow_made({"notes": notes}, "2@vss1") == "2015-03-25T10:00:00Z"


@pytest.mark.parametrize("notes", [
    # The whole hint inside the folder's name, with cdexp's own hint absent (no shadow copy listed there).
    [DRIVE + "x" + GONE_TAIL + REAL_HINT + "/z" + GONE_TAIL],
    [DRIVE + "x" + GONE_TAIL + REAL_HINT + " and then some"],
    [DRIVE + "x: deleted, read where their data still is: evil.db" + REAL_HINT],
    # Two notes that disagree give none.
    [DRIVE + "x" + GONE_TAIL + REAL_HINT, DRIVE + "y" + GONE_TAIL + REAL_HINT.replace("10:00:00", "11:00:00")],
    [DRIVE + "x" + GONE_TAIL + REAL_HINT.replace("(made 2015-03-25T10:00:00Z)", "(made -)")],
])
def test_only_cdexps_whole_tail_gives_a_time(notes):
    assert srv._shadow_made({"notes": notes}, "2@vss1") is None


def test_the_hints_grammar_takes_several_copies_and_more():
    hint = REAL_HINT + ", 2@vss2 (made 2015-03-26T01:02:03Z) and 7 more"
    for label, made in (("2@vss1", "2015-03-25T10:00:00Z"), ("2@vss2", "2015-03-26T01:02:03Z"), ("2@vss3", None)):
        assert srv._shadow_made({"notes": [DRIVE + "x" + GONE_TAIL + hint]}, label) == made


# -- 5: concrete gains -------------------------------------------------------------------------------------------------

def test_the_clock_changes_zone_why_names_4616():
    why = srv.NEXT_WHY["clock-changes-zone"]
    assert ("a zone change does not set the clock: Security 4616 records the system clock itself being set, with "
            "old and new times and the process") in why


def test_the_xp_evtx_why_leads_with_the_address():
    why = srv.NEXT_WHY["evtx-evt"]
    assert "The System log's DHCP entries can name the address this machine was given" in why
    assert why.index("DHCP entries") < why.index("cost:")


# -- 6a: a long note given twice on one page is given once ------------------------------------------------------------

def test_a_long_note_given_twice_is_given_once():
    note = "n" * srv.ONCE_MIN
    page = {"_untrusted": "u", "items": [{"agree_note": note}, {"agree_note": note}, {"agree_note": "short"}],
            "rows": [{"x_note": note}], "rows_here": [{"x_note": note}], "burn_note": note,
            "text": note}
    out = srv._once(page)
    assert out["items"][0]["agree_note"] == note
    assert out["items"][1]["agree_note"] == "the same note as items[0].agree_note"
    assert out["burn_note"] == "the same note as items[0].agree_note"
    assert out["rows"] == page["rows"] and out["rows_here"] == page["rows_here"]  # evidence: never touched
    assert out["text"] == note and out["items"][2]["agree_note"] == "short"
    shorter = {"a_note": note[:-1], "b_note": note[:-1]}
    assert srv._once(shorter) == shorter


async def test_tools_give_a_repeated_note_once(call, monkeypatch):
    note = "m" * 300

    async def tool():
        return {"one_note": note, "job": {"two_note": note}}

    wrapped = srv.cdexp_errors(tool)
    assert await wrapped() == {"one_note": note, "job": {"two_note": "the same note as one_note"}}


# -- 6b: types with fields --------------------------------------------------------------------------------------------

def test_types_add_the_type_fields_to_chosen_fields():
    assert srv._typed_fields(["size", "ref"]) == ["size", "ref", "file_type", "type_mismatch"]
    assert srv._typed_fields(["file_type", "size"]) == ["file_type", "size", "type_mismatch"]
    assert srv._typed_fields(None) is None


async def test_find_and_ls_with_types_and_fields_give_the_types(call):
    await call("cdexp_index_volume", disk="disguised", volume="0", wait_seconds=30)
    found = await call("cdexp_find", disk="disguised", volume="0", pattern="holiday.jpg", types=True,
                       fields=["size"])
    assert found["entries"] and all(set(e) == {"path", "size", "file_type", "type_mismatch"}
                                    for e in found["entries"])
    assert found["entries"][0]["type_mismatch"]
    listed = await call("cdexp_ls", disk="disguised", volume="0", path="/photos", types=True, fields=["size"])
    assert all("file_type" in e for e in listed["entries"])
    plain = await call("cdexp_find", disk="disguised", volume="0", pattern="holiday.jpg", fields=["size"])
    assert all(set(e) == {"path", "size"} for e in plain["entries"])


# -- 6c: search_bytes hex --------------------------------------------------------------------------------------------

def _disk(monkeypatch, data: bytes):
    async def range_size(_disk, _volume, _offset, _deadline=None):
        return len(data)

    async def raw(_disk, _volume, offset, length):
        yield data[offset:offset + length]

    async def start(_disk, _volume):
        return None

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv, "_raw_chunks", raw)
    monkeypatch.setattr(srv, "_volume_start", start)


async def _search(**kw):
    args = dict(disk="d", pattern="hello", start=0, length=None, volume="", regex=False, multiline=True,
                dotall=False, case_sensitive=False, encodings=None, resume=None, max_matches=50, context=0,
                max_seconds=300, align=1, count_only=False, owners=None, recovered=None)
    return await srv.cdexp_search_bytes(**{**args, **kw})


async def test_hex_finds_those_exact_bytes(monkeypatch):
    data = b"\x00" * 7 + b"\xd0\xcf\x11\xe0" + b"PK\x03\x04" + b"pk\x03\x04" + b"\xd0\xcf\x11"
    _disk(monkeypatch, data)
    out = await _search(pattern="D0 CF 11 e0", hex=True)
    assert [(m["offset"], m["encoding"]) for m in out["matches"]] == [(7, "latin-1")]
    assert [m["offset"] for m in (await _search(pattern=" d0\tcf 11e0 ", hex=True))["matches"]] == [7]
    out = await _search(pattern=["504b0304", "d0cf11e0"], hex=True)
    assert [(m["offset"], m["pattern_index"]) for m in out["matches"]] == [(7, 1), (11, 0)]  # not pk: exact bytes


@pytest.mark.parametrize("kw, words", [
    ({"pattern": "D0 C"}, "pairs of hex digits"), ({"pattern": "zz"}, "pairs of hex digits"),
    ({"pattern": "D 0CF"}, "hex: is not pairs"),  # review of c89a992: whitespace between pairs only
    ({"pattern": ["d0cf", "1 1"]}, "hex: pattern[1] is not pairs"),
    ({"pattern": "d0", "regex": True}, "not with regex"),
    ({"pattern": "d0", "encodings": ["utf-16le"]}, "leave encodings out"),
])
async def test_hex_refuses_what_is_not_hex_bytes(monkeypatch, kw, words):
    _disk(monkeypatch, b"\xd0\xcf")
    with pytest.raises(srv.ToolError) as refused:
        await _search(hex=True, **kw)
    assert words in str(refused.value)


async def test_without_hex_the_digits_are_text(monkeypatch):
    _disk(monkeypatch, b"\xd0\xcf..d0cf")
    out = await _search(pattern="d0cf")
    assert [m["offset"] for m in out["matches"]] == [4]


# -- 6d: a summary journal carries its text -----------------------------------------------------------------------------

async def test_a_summary_journal_carries_its_text(monkeypatch):
    text = "FILE_CREATE  12  /Users\n" + EVIDENCE
    _job(monkeypatch, [], "journal", _real_features(), FsVolume("ntfs"), summary={"notes": [], "text": text})
    srv._remember_options("1-1", {"summary": True})
    out = await srv._finished(_done("journal"))
    assert out["summary_text"] == text and "summary_text_cut" not in out
    long = "x" * (2 * srv.PAGE_BUDGET)
    _job(monkeypatch, [], "journal", _real_features(), FsVolume("ntfs"), summary={"notes": [], "text": long})
    out = await srv._finished(_done("journal"))
    assert long.startswith(out["summary_text"]) and len(out["summary_text"]) > srv.PAGE_BUDGET // 2
    assert out["summary_text_cut"] == srv.JOURNAL_SUMMARY_CUT_NOTE


@pytest.mark.parametrize("piece, each, message", [("\U0001F600", 1500, ""), ("日本語フォルダ", 200, ""), ("xx", 1500, ""),
                                                  ("\U0001F600", 500, ""),  # under 12,000 characters, over the budget
                                                  ("x", 500, "m" * 32_000)],  # the job's own message takes room
                         ids=["emoji", "cjk", "ascii", "emoji-short", "message"])
async def test_a_summary_text_is_cut_by_the_bytes_sent(call, monkeypatch, piece, each, message):
    # Review of c89a992: cut at 12,000 characters, emoji paths made a 47,490-byte page.
    text = "".join(f"  {9:>9}  /Users/u/{piece * each}/{i}\n" for i in range(20))
    _job(monkeypatch, [], "journal", _real_features(), FsVolume("ntfs"), summary={"notes": [], "text": text})
    srv._remember_options("1-1", {"summary": True})

    async def job(_job_id):
        return {**_done("journal"), "message": message}

    monkeypatch.setattr(srv, "_job", job)
    status = await call("cdexp_job_status", job_id="1-1")
    assert srv._sent_bytes(status) <= srv.PAGE_BUDGET and status["summary_text_cut"] == srv.JOURNAL_SUMMARY_CUT_NOTE
    assert text.startswith(status["summary_text"]) and len(status["summary_text"]) > 500

    async def post(*segments, body=None):
        return {"job": {**_done("journal"), "message": message}}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_too_costly", lambda *a: _nothing())
    started = await call("cdexp_run_analysis", disk="pc", kind="journal", volume="2", options={"summary": True})
    assert srv._sent_bytes(started) <= srv.PAGE_BUDGET and "summary_text" in started["job"]


async def _nothing():
    return None


async def test_a_summary_text_is_scrubbed(monkeypatch):
    _job(monkeypatch, [], "journal", _real_features(), FsVolume("ntfs"), summary={"notes": [], "text": "abc"})
    srv._remember_options("1-1", {"summary": True})
    monkeypatch.setattr(srv, "_scrub", lambda t: t.replace("b", "?"))
    assert (await srv._finished(_done("journal")))["summary_text"] == "a?c"


async def test_no_summary_text_for_a_journal_of_records(monkeypatch):
    _job(monkeypatch, [{"path": "/a"}], "journal", _real_features(), FsVolume("ntfs"),
         summary={"notes": [], "text": "x"})
    srv._remember_options("1-1", {"name": "a"})
    assert "summary_text" not in await srv._finished(_done("journal"))


# -- 7: cdexp main's round-32 answers -----------------------------------------------------------------------------------

PASSWORD = "qcow-Secret-Passw0rd"


def _image_disk(monkeypatch, answer):
    monkeypatch.setattr(vault, "approve", lambda *_: True)
    monkeypatch.setattr(vault, "read", lambda _ref: PASSWORD.encode() + b"\n")
    posted = []

    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "vm"}], {}
        raise CdexpApiError(423, "image_locked", "vm is an encrypted qcow2 image (LUKS): enter its password to open it")

    async def post(*segments, body=None):
        posted.append((segments, body))
        return answer(body)

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    return posted


async def test_a_qcow2_luks_image_unlocks_through_unlock_image(call, outputs, prefix, features_on, monkeypatch):
    posted = _image_disk(monkeypatch, lambda body: {"unlocked": True, "encryption": "image", "saved": False})
    start = len(outputs)
    out = await call("cdexp_unlock", disk="vm", volume="image", method="image_password",
                     secret_ref="op://Vault/cdexp-image/password", purpose="test")
    assert posted == [(("disks", "vm", "unlock-image"), {"password": PASSWORD, "save": False})]
    assert out["unlocked"] and "note" in out and "warning" not in out
    assert all(PASSWORD not in text for text in outputs[start:])


async def test_a_wrong_image_password_is_redacted(call, outputs, prefix, features_on, monkeypatch):
    def wrong(body):
        raise CdexpApiError(422, "bad_key", f"the password {body['password']} does not open this image")

    _image_disk(monkeypatch, wrong)
    start = len(outputs)
    with pytest.raises(ToolFailed, match="bad_key"):
        await call("cdexp_unlock", disk="vm", volume="image", method="image_password",
                   secret_ref="op://Vault/cdexp-image/password", purpose="test")
    assert outputs[start:] and all(PASSWORD not in text for text in outputs[start:])


async def test_image_password_is_for_volume_image_only(call, prefix, features_on, monkeypatch):
    _image_disk(monkeypatch, lambda body: pytest.fail("nothing may be posted"))
    with pytest.raises(ToolFailed, match="LUKS"):
        await call("cdexp_unlock", disk="vm", volume="0", method="image_password",
                   secret_ref="op://Vault/cdexp-image/password", purpose="test")


def test_a_locked_image_points_at_cdexp_unlock():
    text = srv._describe(CdexpApiError(423, "image_locked", "vm is an encrypted qcow2 image (LUKS): enter its "
                                       "password to open it", {"unlock": "cdexp unlock vm -v image"}))
    assert text.endswith("; " + srv.IMAGE_LOCKED_NOTE)
    assert 'cdexp_unlock, volume "image" and method image_password' in srv.IMAGE_LOCKED_NOTE
    assert srv.IMAGE_LOCKED_NOTE not in srv._describe(CdexpApiError(404, "no_disk", "unknown disk 'x'"))


def test_the_sams_last_logons_get_utc_times():
    found = [{"last_logon": {"user": "u", "sam": {"user_last_logon": 1427208359000000000,
                                                    "latest_last_logon": 1427208359000000000, "latest_user": "u"}}}]
    srv._utc_times(found, srv.SYSTEM_TIMES)
    sam = found[0]["last_logon"]["sam"]
    assert sam["user_last_logon_utc"].startswith("2015-03-24T14:45:59") and "latest_last_logon_utc" in sam


@pytest.mark.parametrize("where, words", [
    (lambda: srv.ANALYSIS_HELP["pcap"], ("b9b2a9d", "left out, and a note counts them", "not reassembled")),
    (lambda: srv.ANALYSIS_HELP["browser-history"], ("af0e322", "fragment first", "says so in state")),
    (lambda: srv.ANALYSIS_HELP["recycle-bin"], ("4590ad8", "purged is inferred", "INFO2's purged is as recorded")),
    (lambda: srv.ANALYSIS_HELP["logins"], ("edbae19", "summary.failed_logins")),
    (lambda: srv.ANALYSIS_HELP["doc-meta"], ("836f279", "summary.created_after_last_save")),
    (lambda: srv.cdexp_system.__doc__, ("24ad4e0", "last_logon.sam")),
    (lambda: srv.cdexp_usb.__doc__, ("c604f63", "label_shared_with")),
    (lambda: srv.cdexp_owner.__doc__, ("3761d95", "named by its tag", "earlier session")),
    (lambda: srv.cdexp_stat.__doc__, ("bf303af", "MS-DOS time", "0x5855")),
    (lambda: srv.cdexp_unlock.__doc__, ("LUKS qcow2",)),
])
def test_cdexps_round_32_answers_are_described(where, words):
    for w in words:
        assert w in where(), w



# -- the owner's backlog pick (2026-12-11): a certificate's private key for a whole image --------------------------------

async def test_an_image_keyfile_goes_to_unlock_image_as_keyfile_base64(call, outputs, prefix, features_on, monkeypatch):
    posted = _image_disk(monkeypatch, lambda body: {"unlocked": True, "encryption": "image", "saved": False})
    monkeypatch.setattr(vault, "read", lambda ref: b"S0VZ\n")
    start = len(outputs)
    out = await call("cdexp_unlock", disk="vm", volume="image", method="image_keyfile",
                     secret_ref="op://Vault/cdexp-image/key", purpose="test")
    assert posted == [(("disks", "vm", "unlock-image"), {"keyfile_base64": "S0VZ", "save": False})]
    assert out["unlocked"] and "note" in out
    assert all("S0VZ" not in text for text in outputs[start:])


async def test_an_image_keyfile_must_be_base64_and_for_volume_image(call, prefix, features_on, monkeypatch):
    _image_disk(monkeypatch, lambda body: pytest.fail("nothing may be posted"))
    monkeypatch.setattr(vault, "read", lambda ref: b"-----BEGIN PRIVATE KEY-----")
    with pytest.raises(ToolFailed, match="not base64"):
        await call("cdexp_unlock", disk="vm", volume="image", method="image_keyfile",
                   secret_ref="op://Vault/cdexp-image/key", purpose="test")
    with pytest.raises(ToolFailed, match="image_keyfile unlock volume"):
        await call("cdexp_unlock", disk="vm", volume="0", method="image_keyfile",
                   secret_ref="op://Vault/cdexp-image/key", purpose="test")


@pytest.mark.parametrize("stored", [b"S0VZ\nS0VZ", b"S0V", b"S0VZ=", b"S0 VZ"])
async def test_a_key_cdexp_would_not_decode_is_refused_before_any_post(call, prefix, features_on, monkeypatch, stored):
    # Codex's verdict on adc7737: the check is cdexp's own strict decode (no whitespace inside, padded, nothing stray)
    _image_disk(monkeypatch, lambda body: pytest.fail("nothing may be posted"))
    monkeypatch.setattr(vault, "read", lambda ref: stored)
    with pytest.raises(ToolFailed, match="not base64 on one line") as refused:
        await call("cdexp_unlock", disk="vm", volume="image", method="image_keyfile",
                   secret_ref="op://Vault/cdexp-image/key", purpose="test")
    assert stored.decode() not in str(refused.value)
