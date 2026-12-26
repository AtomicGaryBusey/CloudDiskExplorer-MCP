"""Fixes from eval round 23: cdexp's error text scrubbed of hidden and secret sources, blind check-image text, where's
notes on text columns, and smaller items."""
from __future__ import annotations

import asyncio
import json
import time

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(srv, "_saved_sources", None)
    monkeypatch.setattr(srv, "_secret_disks", {})
    monkeypatch.setattr(srv, "_secret_urls", {})
    monkeypatch.setattr(srv, "_scrub_memo", {})
    monkeypatch.setattr(srv, "_retired_secrets", {})


def _job(monkeypatch, rows: list[dict], analysis: str, notes: list[str] | None = None, disks: list | None = None):
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": []}, {}
        if segments == ("disks",):
            return list(disks or []), {}
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": analysis, "total": len(rows), "offset": at,
                "columns": [{"key": k, "label": k} for k in (list(rows[0]) if rows else [])],
                "rows": rows[at:at + limit], "summary": {"notes": list(notes or ["a note"]), "lines": 1}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


# -- 1: cdexp's error text never shows a hidden or secret source ----------------------------------------------------

HOST = "downloads.example-corpus.org"
SOURCE = f"http://{HOST}/corpora/scenarios/case-7/my%20stick-2012-07-03-initial.E01"
FILE = "my stick-2012-07-03-initial.E01"
# Every piece of the source that names the case.
PIECES = (HOST, "corpora/scenarios", "case-7", "my stick-2012", "my%20stick", "2012-07-03-initial")


def _failing_open(monkeypatch, message: str, code: str = "open_failed", disks: list | None = None) -> list:
    listed: list = []

    async def get(*segments, params=None):
        if segments == ("disks",):
            listed.append(1)
            return list(disks if disks is not None else [{"name": "usb-0703", "description": SOURCE}]), {}
        raise CdexpApiError(502, code, message)

    monkeypatch.setattr(srv.client, "get", get)
    return listed


@pytest.mark.parametrize("message", [
    # cdexp before d6b5cf2: the whole URL (as round 23 saw it), and percent-decoded
    f"cannot open disk 'usb-0703': request to {SOURCE} failed: ConnectionError: ('Connection aborted.', "
    "ConnectionResetError(54, 'Connection reset by peer'))",
    f"cannot open disk 'usb-0703': request to http://{HOST}/corpora/scenarios/case-7/{FILE} failed",
    # cdexp d6b5cf2 on: scheme, host and file name, a quoted path cut to the file name, a reset in words
    f"cannot open disk 'usb-0703': request to http://{HOST}/…/my%20stick-2012-07-03-initial.E01 failed: "
    f"{HOST} reset the connection (it will be tried again; a network or server problem)",
    f"cannot open disk 'usb-0703': request to HTTP://{HOST.upper()}/…/{FILE} failed: url: /…/{FILE}",
    # another segment of the set, by its stem
    "E01: the last segment given (my stick-2012-07-03-initial.E05) is not the end of the set: segment 6 is missing",
])
async def test_a_blind_examinations_errors_never_name_a_disks_source(call, monkeypatch, message):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    _failing_open(monkeypatch, message)
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_disk_info", disk="usb-0703")
    text = str(exc.value)
    assert not [p for p in PIECES if p.casefold() in text.casefold()], text
    assert srv.HIDDEN_SOURCE in text and srv.OPEN_FAILED_NOTE in text


async def test_without_hiding_an_error_keeps_its_source(call, monkeypatch):
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    listed = _failing_open(monkeypatch, f"cannot open disk 'usb-0703': request to {SOURCE} failed")
    with pytest.raises(ToolFailed, match="case-7"):
        await call("cdexp_disk_info", disk="usb-0703")
    assert listed == []  # nothing to scrub, so the disks are not listed


async def test_a_disk_added_after_the_list_was_learned_is_learned_again(call, monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"other": "/cases/other.E01"})
    listed = _failing_open(monkeypatch, f"request to {SOURCE} failed")
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_disk_info", disk="usb-0703")
    assert listed and HOST not in str(exc.value)


async def test_an_error_from_a_call_naming_no_disk_learns_the_sources_again(call, monkeypatch):
    # A disk saved after the sources were learned, whose job's error comes through a tool that names no disk.
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"other": "/cases/other.E01"})
    _failing_open(monkeypatch, f"job 3 of usb-0703: request to {SOURCE} failed")
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_list_jobs")
    assert HOST not in str(exc.value) and srv.HIDDEN_SOURCE in str(exc.value)


@pytest.mark.parametrize("description, quoted, hidden", [
    ("/Users/x/cases/SCHARDT.001", "cannot read /Users/x/cases/SCHARDT.002: short read", ("SCHARDT",)),
    ("parts:/c/firstpart-img.001+/c/longname-part.002", "firstpart-img.001 is short", ("firstpart",)),
    (f"inner:{SOURCE}#/a/b.vhd", f"{HOST} refused the connection", (HOST,)),
    ("URL in /Users/x/secret-url-file.txt", "cannot read /Users/x/secret-url-file.txt", ("secret-url-file", "/Users/x")),
])
async def test_every_kind_of_source_description_is_scrubbed(call, monkeypatch, description, quoted, hidden):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    _failing_open(monkeypatch, quoted, code="no_disk", disks=[{"name": "d1", "description": description}])
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_disk_info", disk="d1")
    assert not [h for h in hidden if h in str(exc.value)] and srv.HIDDEN_SOURCE in str(exc.value)


SECRET = "https://agent:pa55word99@store.example.net/share/tok3nABCDEFGHIJ/disk.vhd?sv=2024&sig=SECRETSIG123456"


@pytest.mark.parametrize("message", [
    f"cannot open disk 'web01': request to {SECRET} failed",
    "cannot open disk 'web01': request to https://store.example.net/share/tok3nABCDEFGHIJ/disk.vhd failed",
    "cannot open disk 'web01': request to https://store.example.net/…/disk.vhd failed: url: /…/disk.vhd",
    "https://store.example.net/share/tok3nABCDEFGHIJ/disk.vhd%3Fsv%3D2024 failed: sig=SECRETSIG123456",
    "agent:pa55word99 refused; /share/tok3nABCDEFGHIJ/disk.vhd",
    "the share link's token tok3nABCDEFGHIJ has expired",
])
async def test_a_secret_disks_url_never_reaches_an_error(call, monkeypatch, message):
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    srv._secret_disks["web01"] = "op://Vault/disk1/url"
    srv._secret_urls["web01"] = SECRET
    _failing_open(monkeypatch, message, disks=[])
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_disk_info", disk="web01")
    text = str(exc.value)
    assert not [p for p in ("tok3n", "SECRETSIG", "pa55word", "disk.vhd", "/share/") if p in text], text
    assert srv.SECRET_SOURCE.format(ref="op://Vault/disk1/url") in text


async def test_opening_a_secret_disk_keeps_its_url_to_scrub_until_it_is_closed(call, monkeypatch):
    monkeypatch.setenv(srv.vault.PREFIX_ENV, "op://Vault/")
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    disks: list = []

    async def require(feature, since="ff8be84"):
        return None

    async def approved(operation, ref, purpose):
        return SECRET

    async def post(*segments, body=None):
        disks.append({"name": body["name"], "description": "URL on store.example.net (its path is not shown)",
                      "transient": True})
        return {"name": body["name"]}

    async def get(*segments, params=None):
        if segments == ("disks",):
            return list(disks), {}
        raise CdexpApiError(502, "open_failed", "request to https://store.example.net/…/disk.vhd failed")

    async def request(method, *segments, **kwargs):
        disks.clear()
        return {"removed": segments[-1]}, {}

    monkeypatch.setattr(srv, "_require", require)
    monkeypatch.setattr(srv, "_approved_secret", approved)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "request", request)
    await call("cdexp_open_secret_disk", disk="web01", secret_ref="op://Vault/disk1/url", purpose="to read it")
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_disk_info", disk="web01")
    assert "disk.vhd" not in str(exc.value) and "op://Vault/disk1/url" in str(exc.value)
    await call("cdexp_close_inner", disk="web01")
    assert srv._secret_urls == {} and srv._secret_disks == {}


async def test_job_messages_and_summary_notes_are_scrubbed(call, monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    disks = [{"name": "usb-0703", "description": SOURCE}]
    _job(monkeypatch, [{"n": 1}], "check-disk", notes=[f"read from http://{HOST}/…/{FILE}"], disks=disks)
    out = await call("cdexp_job_results", job_id="1-1")
    assert HOST not in json.dumps(out) and srv.HIDDEN_SOURCE in out["summary"]["notes"][0]

    async def get(*segments, params=None):
        if segments == ("disks",):
            return disks, {}
        assert segments == ("jobs",)
        return [{"id": 3, "status": "error", "message": f"cannot open disk: {SOURCE} failed",
                 "errors": [f"{HOST} reset the connection"]}], {}

    monkeypatch.setattr(srv.client, "get", get)
    jobs = await call("cdexp_list_jobs")
    assert HOST not in json.dumps(jobs) and "case-7" not in json.dumps(jobs)
    assert jobs["jobs"][0]["errors"] == [f"{srv.HIDDEN_SOURCE} reset the connection"]


def test_a_disks_own_name_is_never_scrubbed(monkeypatch):
    # A local source /x/usb-0703 has the file name usb-0703, which is also the disk's name: the name stays readable.
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"usb-0703": "/cases/usb-0703"})
    assert srv._scrub("cannot open disk 'usb-0703': /cases/usb-0703 is gone") == \
        f"cannot open disk 'usb-0703': {srv.HIDDEN_SOURCE} is gone"
    # The same in another case: the file name is no form to scrub, so the name ahead of it stays too.
    monkeypatch.setattr(srv, "_saved_sources", {"USB-0703": "/cases/usb-0703"})
    assert srv._scrub("disk 'USB-0703' is gone") == "disk 'USB-0703' is gone"


@pytest.mark.parametrize("code, message, noted", [
    ("open_failed", "cannot open disk 'a': x reset the connection", True),
    ("no_disk", "E01: segment 6 is missing", True),
    ("no_disk", "unknown disk 'b'", False),
    ("not_found", "not found: /x", False),
])
async def test_a_failed_open_says_to_call_again(call, monkeypatch, code, message, noted):
    # Round 23: a reset and a missing segment both opened on the next call; cdexp keeps no disk whose open failed.
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    _failing_open(monkeypatch, message, code=code)
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_disk_info", disk="a")
    assert (srv.OPEN_FAILED_NOTE in str(exc.value)) == noted


# -- 2: a blind check-image report, as text, hides the E01's labels -------------------------------------------------

# A description longer than a 37-byte page, so that pages begin inside it.
DESCRIPTION = "public_case_2015_rm#2 made for the training exercise of the acquiring team in spring"
LABELS = ("public_case_2015_rm#2", "training", "exercise", "spring", "the_case_notes", "Team_Examiner", "CN-4471",
          "EV-9")
TXT = ("image: EnCase image (EWF-E01, 1 segment file; media type 0x11; case number \"O'Brien-CN-4471\"; evidence number "
       "'EV-9'; "
       "examiner 'Team_Examiner'; acquired 2015-03-27 19:21:33 UTC)\nsegments: 1\nmedia: 4004511744 bytes\n"
       f"description: {DESCRIPTION}\ncase number: CN-4471\nevidence number: EV-9\nexaminer: Team_Examiner\n"
       "notes: the_case_notes\nmodel: Cruzer\nserial number: 4C53\nmd5: b464\nverified: True\n"
       + "".join(f"!           {657408 + i * 2048} +2048         sectors {i}-{i} could not be read\n" for i in range(40)))
# ewf.describe quotes with !r: a value holding ' is printed in double quotes, escaped in the json report.
JSON = json.dumps({"image": "EnCase image (EWF-E01; case number \"O'Brien-CN-4471\"; examiner 'Team_Examiner')",
                   "description": DESCRIPTION,
                   "case number": "CN-4471", "evidence number": "EV-9", "examiner": "Team_Examiner",
                   "notes": "the_case_notes", "model": "Cruzer", "findings": [{"offset": 1, "what": "x"}] * 30},
                  indent=2) + "\n"


def _report(monkeypatch, text: str, analysis: str = "check-image") -> None:
    data = text.encode()

    async def job_in(job_id):
        return "1"

    async def job(job_id):
        return {"id": job_id, "analysis": analysis}

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def download(segments, ticket, offset, max_bytes):
        return data[offset:offset + max_bytes], offset + max_bytes < len(data)

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)


@pytest.mark.parametrize("fmt, text", [("txt", TXT), ("json", JSON)], ids=["txt", "json"])
@pytest.mark.parametrize("step", [None, 37, 64, 90, 100, 200])
async def test_a_blind_check_image_report_hides_the_labels_on_every_page(call, monkeypatch, fmt, text, step):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    _report(monkeypatch, text)
    shown, offset = [], 0
    while offset is not None:
        out = await call("cdexp_job_result_text", job_id="1-1", format=fmt, offset=offset,
                         **({"max_bytes": step} if step else {}))
        assert out["offset"] == offset
        shown.append(out["data"])
        offset = out["next_offset"]
    whole = "".join(shown)
    assert not [label for label in LABELS if label in whole], whole[:600]
    assert "Cruzer" in whole and srv.HIDDEN_LABEL in whole
    # A page that starts inside a label's line shows the placeholder alone, never that line again from its start.
    assert whole.count("description") <= 1 and whole.count("examiner") <= 2
    if step is None:
        assert out["bytes"] == len(text.encode())  # offsets and bytes are cdexp's, not the blinded text's


async def test_check_image_text_is_unchanged_when_not_blind_or_not_check_image(call, monkeypatch):
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    _report(monkeypatch, TXT)
    assert (await call("cdexp_job_result_text", job_id="1-1", format="txt"))["data"] == TXT
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    _report(monkeypatch, TXT, analysis="check-volume")
    assert (await call("cdexp_job_result_text", job_id="1-1", format="txt"))["data"] == TXT


# -- 3 and 8: where on a text column -------------------------------------------------------------------------------

URLS = [{"n": i, "url": u, "reasons": r} for i, (u, r) in enumerate([
    ("https://mail.example.com/inbox", ["FILE_CREATE"]), ("https://drive.example.com/x", ["CLOSE"]),
    ("https://news.example.com/", None)])]


async def test_contains_on_a_text_column_looks_inside_it(call, monkeypatch):
    # Round 23 explained, in a note, that contains compared a text cell whole; round 33 made it look inside the text.
    _job(monkeypatch, URLS, "browser-history")
    out = await call("cdexp_job_results", job_id="1-1", where={"url": {"contains": "MAIL"}})
    assert [r["n"] for r in out["rows"]] == [0] and "where_contains_note" not in out
    out = await call("cdexp_job_results", job_id="1-1", where={"url": {"contains": ["mail", "drive"]}})
    assert out["matched"] == 0 and out["where_contains_all_columns"] == ["url"]  # each one, as on a list cell
    counted = await call("cdexp_job_results", job_id="1-1", where={"url": {"not_contains": "x"}, "n": 7},
                         count_only=True)
    assert counted["matched"] == 0 and "where_contains_note" not in counted
    for where in ({"reasons": {"contains": "FILE_DELETE"}}, {"url": {"contains": "https://news.example.com/"}}):
        assert "where_contains_note" not in await call("cdexp_job_results", job_id="1-1", where=where), where


PROGRAMS = [{"executable": e} for e in ("MONITOR.EXE", "CHROME.EXE", "EXPLORER.EXE")]


async def test_in_names_only_the_values_found_inside_cells(call, monkeypatch):
    # Round 23: of five in values, only TOR.EXE was inside a cell (another program's name); the note read as if
    # FIREFOX.EXE were too.
    _job(monkeypatch, PROGRAMS, "prefetch")
    out = await call("cdexp_job_results", job_id="1-1", count_only=True,
                     where={"executable": {"in": ["FIREFOX.EXE", "TOR.EXE", "ZENMAP.EXE", "R.EXE"]}})
    assert out["matched"] == 0 and out["where_note"] == srv.WHERE_WHOLE_NOTE  # count_only keeps the notes
    assert out["where_inside_values"] == {"executable": ["TOR.EXE", "R.EXE"]}
    assert "only those" in srv.WHERE_WHOLE_NOTE
    out = await call("cdexp_job_results", job_id="1-1", where={"executable": {"in": [f"{'X' * 99}{i}" for i in
                                                                                       range(12)] + ["EXE"]}})
    assert out["where_inside_values"] == {"executable": ["EXE"]}
    letters = list("MONITREXCHPL")  # every one inside a cell: the first ten are named
    out = await call("cdexp_job_results", job_id="1-1", where={"executable": {"in": letters}})
    assert out["where_inside_values"] == {"executable": letters[:srv.INSIDE_VALUES_SHOWN]}


# -- 7: count_only with columns ------------------------------------------------------------------------------------

async def test_count_only_leaves_columns_and_max_cell_chars_aside(call, monkeypatch):
    _job(monkeypatch, URLS, "browser-history")
    out = await call("cdexp_job_results", job_id="1-1", where={"url": "mail"}, count_only=True,
                     columns=["url", "no_such_column"], max_cell_chars=20)
    assert out["matched"] == 1 and out["ignored"] == ["columns", "max_cell_chars"] and "rows" not in out
    assert out["ignored_note"] == srv.COUNT_IGNORED_NOTE
    plain = await call("cdexp_job_results", job_id="1-1", count_only=True, columns=["url"])
    assert plain["matched"] == 3 and plain["ignored"] == ["columns"]
    assert "ignored" not in await call("cdexp_job_results", job_id="1-1", count_only=True)


# -- 4, 5, 6, 11, 12 -----------------------------------------------------------------------------------------------

def test_triage_names_internet_explorer_for_browser_history():
    line, = [t for t in srv.TRIAGE_WINDOWS if t.startswith("browser-history")]
    assert "Internet Explorer" in line and "index.dat" in line and "WebCacheV01.dat" in line


async def test_evtx_takes_since_and_until_as_after_and_before(call, monkeypatch):
    sent: list = []

    async def post(*segments, body=None):
        sent.append(body)
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    monkeypatch.setattr(srv.client, "post", post)
    out = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="evtx",
                     options={"since": "2015-03-25T00:00:00Z", "until": "2015-03-26T00:00:00Z", "ids": [133]})
    assert sent[-1] == {"after": "2015-03-25T00:00:00Z", "before": "2015-03-26T00:00:00Z", "ids": [133]}
    assert out["options_read_as"] == ["since was read as after", "until was read as before"]
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="browser-history", options={"since": "2015-01-01"})
    assert sent[-1] == {"after": "2015-01-01"}
    with pytest.raises(ToolFailed, match="since is another name for after"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="evtx",
                   options={"since": "2015-01-01", "after": "2015-01-02"})


def test_a_capped_journal_points_at_its_own_exclude_and_reason():
    note = srv._capped_note("journal")
    for words in ("exclude", "reason", "under", "cdexp_analysis_help journal"):
        assert words in note


async def test_file_types_gives_cdexps_verdict_when_ours_is_undetermined(call, monkeypatch):
    async def features():
        return ["file-types"]

    async def get(*segments, params=None):
        assert segments[-1] == "entry"
        return {"file_type": "doc", "type_mismatch": "named .xls, content doc"}, {}

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def chunks(segments, ticket, **_):
        yield b""

    async def sniff(stream):
        return {"type": "ole", "description": "OLE2 compound file", "undetermined": "directory past 1 MiB"}, 1 << 20

    monkeypatch.setattr(srv, "_features", features)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_sniff", sniff)
    item, = (await call("cdexp_file_types", disk="meta", volume="0", items=[{"path": "/budget.xls"}]))["items"]
    assert item["verdict"] == {"by": "cdexp", "file_type": "doc", "mismatch": True} and item["agree"] is None
    assert "verdict" in srv.UNDETERMINED_AGREE_NOTE


def test_doc_meta_help_says_pdfs_are_read():
    help_ = srv.ANALYSIS_HELP["doc-meta"]
    for words in ("PDF", "doc-meta-pdf", "producer", "revision", "pages"):
        assert words in help_


# -- review of round 23 ----------------------------------------------------------------------------------------------

def _hidden(monkeypatch, sources: dict[str, str]) -> None:
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", sources)


@pytest.mark.parametrize("source, text, gone", [
    # U+0130 matches i under IGNORECASE, but folds to two characters: a lookup by casefold missed it (KeyError).
    ("https://h.example.org/corpora/case/stick-image.E01", "cannot read STİCK-IMAGE.E05", "IMAGE"),
    # ß folds to ss: a pattern of folded forms alone missed the original spelling.
    ("/Volumes/ev/Straße-Laptop.dd", "cannot open /Volumes/ev/Straße-Laptop.dd: EIO", "Laptop"),
    ("/Volumes/ev/Straße-Laptop.dd", "segment STRASSE-LAPTOP.E02 missing", "LAPTOP"),
])
def test_the_scrub_holds_outside_ascii(monkeypatch, source, text, gone):
    _hidden(monkeypatch, {"usb": source})
    scrubbed = srv._scrub(text)
    assert gone not in scrubbed and srv.HIDDEN_SOURCE in scrubbed


def test_a_scrub_that_fails_hides_the_whole_text(monkeypatch):
    _hidden(monkeypatch, {"usb": "/cases/stick.E01"})

    def broken(secrets):
        raise RuntimeError("boom")

    monkeypatch.setattr(srv, "_scrubber", broken)
    assert srv._scrub("cannot read /cases/stick.E01") == srv.SCRUB_FAILED


def test_a_disks_name_holding_a_sources_stem_is_left_whole(monkeypatch):
    _hidden(monkeypatch, {"schardt-laptop": "https://h.example.org/x/y/SCHARDT.001"})
    assert srv._scrub("unknown volume 'C' on disk 'schardt-laptop'") == "unknown volume 'C' on disk 'schardt-laptop'"
    assert srv._scrub("SCHARDT.002 is short") == f"{srv.HIDDEN_SOURCE}.002 is short"


@pytest.mark.parametrize("text", ["h.example.org reset the connection", "cannot resolve host h.example.org",
                                  "h.example.org:8080 refused the connection", "h.example.org did not answer in time"])
def test_a_host_is_hidden_with_and_without_its_port(monkeypatch, text):
    _hidden(monkeypatch, {"usb": "http://h.example.org:8080/a/b/x.E01"})
    assert "h.example.org" not in srv._scrub(text)


def test_a_secrets_dates_and_versions_are_left_but_its_signature_is_not(monkeypatch):
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    srv._secret_disks["sec"] = "op://Vault/x/url"
    srv._secret_urls["sec"] = ("https://acct.blob.core.windows.net/c/disk.vhd?sv=2021-08-06&se=2026-10-24T00:00:00Z"
                               "&sig=abcdefghijklmnop&X-Amz-Credential=AKIAEXAMPLE1234")
    text = "record written 2026-10-24T00:00:00Z, version 2021-08-06"
    assert srv._scrub(text) == text
    assert "abcdefghijklmnop" not in srv._scrub("sig abcdefghijklmnop refused")
    assert "AKIAEXAMPLE1234" not in srv._scrub("credential AKIAEXAMPLE1234 refused")


def test_a_secrets_query_values_are_hidden_as_written_and_under_any_parameter_name(monkeypatch):
    # A credential quoted raw (+ and %2F as written) must be hidden as well as decoded, and a parameter this server
    # has no name for is hidden by default: only known version, date and permission parameters are left.
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    srv._secret_disks["sec"] = "op://Vault/x/url"
    srv._secret_urls["sec"] = ("https://acct.blob.core.windows.net/c/disk.vhd?sv=2021-08-06"
                               "&sig=ab+cd%2Fefgh%3D1234&vendorauth=ZYXWVUTSRQ9876")
    for text in ("refused sig=ab+cd%2Fefgh%3D1234", "refused ab cd/efgh=1234", "refused ZYXWVUTSRQ9876"):
        out = srv._scrub(text)
        assert "efgh" not in out and "ZYXWVUTSRQ" not in out, out
    assert srv._scrub("version 2021-08-06") == "version 2021-08-06"


async def test_a_closed_secret_disks_jobs_stay_scrubbed_while_its_cdexp_runs(call, monkeypatch):
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    url = "https://share.example.net/s/AbCdEfGhIjKlMn/disk.img"
    srv._secret_disks["sec"] = "op://Vault/x/url"
    srv._secret_urls["sec"] = url

    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "sec", "transient": True}], {}
        return [{"id": 3, "status": "error", "message": f"read failed: {url}"}], {}

    async def request(method, *segments, **kwargs):
        return {"removed": segments[-1]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "request", request)
    monkeypatch.setattr(srv.client.server, "generation", 7)
    await call("cdexp_close_inner", disk="sec")
    jobs = await call("cdexp_list_jobs")
    assert "AbCdEfGhIjKlMn" not in json.dumps(jobs) and "op://Vault/x/url" in jobs["jobs"][0]["message"]
    monkeypatch.setattr(srv.client.server, "generation", 8)  # that cdexp exited, and its jobs with it
    assert srv._scrub(f"read failed: {url}") == f"read failed: {url}"


async def test_no_learning_after_cdexp_failed_to_answer_and_a_bounded_one_otherwise(call, monkeypatch):
    _hidden(monkeypatch, {"usb": "https://h.example.org/a/b/x.E01"})
    listed: list = []
    code = "timeout"

    async def get(*segments, params=None):
        if segments == ("disks",):
            listed.append(1)
            await asyncio.sleep(2)
            return [{"name": "usb", "description": "https://h.example.org/a/b/x.E01"}], {}
        raise CdexpApiError(0 if code == "timeout" else 502, code, "request to https://h.example.org/a/b/x.E01 failed")

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "LEARN_SECONDS", 0.2)
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_disk_info", disk="usb")
    assert listed == [] and "x.E01" not in str(exc.value)
    code = "open_failed"
    started = time.monotonic()
    with pytest.raises(ToolFailed):
        await call("cdexp_disk_info", disk="usb")
    assert listed == [1] and time.monotonic() - started < 1.5


# -- 13: search-index -----------------------------------------------------------------------------------------------

def _started(monkeypatch, features: list[str]) -> list:
    sent: list = []

    async def post(*segments, body=None):
        sent.append((segments, body))
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    async def feats():
        return features

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_features", feats)
    return sent


async def test_search_index_runs_where_cdexp_declares_it(call, monkeypatch):
    sent = _started(monkeypatch, ["search-index", "pattern-timeout"])
    out = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="search-index",
                     options={"stores": ["mapi15", "StickyNotes"], "grep": "invoice", "text": True})
    assert sent[-1][0][-1] == "search-index"
    assert sent[-1][1] == {"stores": ["mapi15", "StickyNotes"], "grep": "invoice", "text": True}
    assert "cost_note" not in out
    whole = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="search-index", options={"text": True})
    assert whole["cost_note"] == srv.SEARCH_INDEX_TEXT_COST_NOTE
    for narrowed in ({"text": True, "grep": "invoice"}, {"text": True, "stores": ["file"]}):
        assert "cost_note" not in await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="search-index",
                                             options=narrowed), narrowed
    _started(monkeypatch, [])
    with pytest.raises(ToolFailed, match="no search-index support"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="search-index")


@pytest.mark.parametrize("options, message", [
    ({"stores": ["outlook"]}, "search-index stores: a list of"),
    ({"stores": "mapi15"}, "search-index stores: a list of"),
    ({"grep": ""}, "search-index grep"),
    ({"text": "yes"}, "search-index text: true or false"),
    ({"path": 5}, "search-index path"),
    ({"output": "/tmp/x"}, "search-index does not take output"),
])
async def test_search_index_options_are_checked(call, monkeypatch, options, message):
    _started(monkeypatch, ["search-index"])
    with pytest.raises(ToolFailed, match=message):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="search-index", options=options)


def test_search_index_is_described_and_triaged():
    help_ = srv.ANALYSIS_HELP["search-index"]
    for words in ("Windows.edb", "deleted", "mapi15", "StickyNotes", "grep", "text_preview", "untrusted"):
        assert words in help_
    assert any(t.startswith("search-index") for t in srv.TRIAGE_WINDOWS)
    assert srv.RESULT_FORMATS["search-index"] == ["csv", "json"] and "search-index" in srv.PATH_KINDS


@pytest.mark.parametrize("store, features, noted", [
    ("/Users/a/AppData/Local/Microsoft/Outlook/a@b.ost", ["search-index"], True),
    ("/Users/a/Documents/Outlook Files/archive.PST", ["search-index"], True),
    ("/Users/a/AppData/Local/Microsoft/Outlook/a@b.ost", [], False),
    ("/Users/a/AppData/Roaming/Thunderbird/Profiles/x/Mail/Inbox", ["search-index"], False),
])
async def test_a_finished_outlook_mail_job_points_at_the_search_index(monkeypatch, store, features, noted):
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        return {"columns": [{"key": "store"}], "rows": [{"store": store}], "total": 1}, {}

    async def feats():
        return features

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", feats)
    out = await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "mail",
                               "result": {"rows": 1}})
    assert (out.get("search_index_note") == srv.SEARCH_INDEX_MAIL_NOTE) == noted
