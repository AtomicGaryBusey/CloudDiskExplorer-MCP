"""Fixes from eval round 21."""
from __future__ import annotations

from conftest import posix_shell_only

import ast
import json
import pathlib
import re
from types import ModuleType

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp
import clouddiskexplorer_mcp.server as srv

PAGE_BUDGET = srv.PAGE_BUDGET


def _job(monkeypatch, rows: list[dict], analysis: str, notes: list[str] | None = None) -> None:
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": []}, {}
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": analysis, "total": len(rows), "offset": at,
                "columns": [{"key": k, "label": k} for k in (list(rows[0]) if rows else [])],
                "rows": rows[at:at + limit], "summary": {"notes": list(notes or ["a note"]), "lines": 1}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


def _done(job_id: str, analysis: str) -> dict:
    return {"id": job_id, "kind": "analysis", "status": "done", "analysis": analysis, "result": {"rows": 0}}


# -- 1: no agent-visible text names an evaluation case ----------------------------------------------------------

# The public cases the evals run on, their answer keys, and names and labels from them (with cdexp's own list,
# AzureVhdExplorer/tests/test_no_case_names.py). Round 21: BURN_NOTE, triage and help cited "NIST's Data Leakage
# answers, Q32" and the event ID on that image, and doc-meta's note "17 of 17 in the Data Leakage PC's Recycle Bin".
CASES = re.compile(
    r"\bNIST\b|CFReDS|Data[ -]Leakage|Leakage PC|Hacking[ -]Case|Schardt|\bQ[0-9]+\b|Mr\.? ?Evil|Tracy|"
    r"Authorized USB|secret_project|\b[0-9]+ of [0-9]+ in\b|Digital Corpora|DFIR|Ali Hadi|VulnOS|IAMAN|HACKPLANET|"
    r"LG Q7|OSDFCon|usb-0716|spy\.conspirator|Cruzer Fit|LMQ725|\bM57\b|informant|whoknowsme|N-1A9ODN6ZXK4LQ|"
    r"DESKTOP-0J3S8C2|B4D8-5399|Africa|coralblue|answer key|answers print|"
    # Answer routes and examples taken from one case (round 21 review): the Hacking Case's network tools, the Windows
    # 10 case's scanner (Java writes IPScan as /I/P/Scan), the Data Leakage media's .amr documents, and its dates
    # (0x46788852 is a DOS time on 2015-03-24); and words telling an agent it is being evaluated.
    r"Look@LAN|mIRC|/I/P/Scan|\bIPScan\b|\.amr\b|0x46788852|2004-08-|20040819|2015-03-2[0-9]|\bround [0-9]+ of\b|"
    r"this server's evaluations", re.IGNORECASE)


def _walk(value, seen: set[int]):
    """Every string in a constant value: str, and str inside tuples, lists, sets and dicts (keys too)."""
    if id(value) in seen:
        return
    seen.add(id(value))
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _walk(k, seen)
            yield from _walk(v, seen)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for v in value:
            yield from _walk(v, seen)


def _modules() -> list[ModuleType]:
    import importlib
    root = pathlib.Path(clouddiskexplorer_mcp.__file__).parent
    return [importlib.import_module(f"clouddiskexplorer_mcp.{p.stem}") for p in sorted(root.glob("*.py"))
            if p.stem not in ("__init__", "__main__")]


async def _visible() -> list[tuple[str, str]]:
    """(where, text) of what agents can see: the instructions, every tool's description and input schema, and
    every module-level string constant (notes, help, triage, CLI_WORDS); then every string literal in the source,
    docstrings included (a tool's docstring is its description), which covers f-strings' fixed parts."""
    found = [("INSTRUCTIONS", srv.INSTRUCTIONS), ("ANALYSIS_HELP", json.dumps(srv.ANALYSIS_HELP))]
    for tool in await srv.mcp.list_tools():
        found.append((tool.name, tool.description or ""))
        found.append((f"{tool.name} schema", json.dumps(tool.input_schema)))
    for module in _modules():
        for name, value in vars(module).items():
            if not name.startswith("__"):
                found += [(f"{module.__name__}.{name}", s) for s in _walk(value, set())]
    for path in sorted(pathlib.Path(clouddiskexplorer_mcp.__file__).parent.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.append((f"{path.name}:{node.lineno}", node.value))
    return found


async def test_no_agent_visible_text_names_an_evaluation_case():
    visible = await _visible()
    assert len(visible) > 2000 and any(w == "BURN_NOTE" or w.endswith(".BURN_NOTE") for w, _ in visible)
    leaks = [f"{where}: {CASES.search(text)[0]!r}" for where, text in visible if CASES.search(text)]
    assert leaks == []


async def test_the_case_check_fails_when_a_name_is_put_back(monkeypatch):
    monkeypatch.setattr(srv, "BURN_NOTE", srv.BURN_NOTE + " (NIST's Data Leakage answers, Q32)")
    assert any(CASES.search(t) for w, t in await _visible() if w.endswith("BURN_NOTE"))
    for leak in ("17 of 17 in a Recycle Bin", "the Hacking Case laptop", "Q33", "CFReDS", "Mr. Evil", "(Look@LAN, mIRC)",
                 "saved as .amr", "In round 19 of this server's evaluations"):
        assert CASES.search(leak), leak
    for fine in ("17 renamed documents", "QWORD", "case-insensitive", "Equals"):
        assert not CASES.search(fine), fine


def test_burn_guidance_is_generic_and_still_says_how():
    # Round 32, item 1: "journal under that folder" (Burn/Burn) was wrong: the working files are in the user's Temp.
    for words in ("DAT#####.tmp", "FIL#####.tmp", "POST#####.tmp", "AppData/Local/Temp", "no under",
                  'providers ["cdrom"]', "not by one event ID"):
        assert words in srv.BURN_NOTE
    assert not re.search(r"\b1[13]3\b", srv.BURN_NOTE + srv.ANALYSIS_HELP["evtx"] + srv.EVTX_IDS_NOTE
                         + " ".join(srv.TRIAGE_NTFS))


# -- 2: Recycle Bin contents only in a shadow copy ----------------------------------------------------------------

SHADOW_KIND = ("not on the volume; in shadow copy 1@vss1:/$Recycle.Bin/S-1-5-21-1/$RQ7.docx (a file) (read it with "
               "-v LABEL@vssN)")
RECYCLE_NOTE = ("2 Recycle Bin record file(s) (INFO2, $I); deleted times are UTC; an item not on the volume is looked "
                "for in its shadow copies, which contents_kind names (read one as -v LABEL@vssN)")


@pytest.mark.parametrize("kind, noted", [(SHADOW_KIND, True), ("not on the volume", False), ("a file", False)])
async def test_recycle_rows_in_a_shadow_copy_point_at_its_volume_and_file_types(call, monkeypatch, kind, noted):
    rows = [{"original_path": "C:\\Users\\informant\\Desktop\\x.docx", "contents_kind": kind}]
    _job(monkeypatch, rows, "recycle-bin", [RECYCLE_NOTE])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out.get("shadow_note") == (srv.SHADOW_NOTE if noted else None)
    finished = await srv._finished(_done("1-9", "recycle-bin"))
    assert finished.get("shadow_note") == (srv.SHADOW_NOTE if noted else None)
    for words in ("LABEL@vssN", "as volume", "extension need not be its type: cdexp_file_types"):
        assert words in srv.SHADOW_NOTE
    assert not any(w in srv.SHADOW_NOTE for w in ("doc-meta", "Recycle.Bin", "Office"))  # review: no prescription
    # The CLI's "-v LABEL@vssN", in the row or the summary's note, is translated for this server's tools.
    here = [h for h in out["notes_here"] if h.startswith("\"read it with -v LABEL@vssN\"")]
    assert len(here) == 1 and "volume \"LABEL@vssN\"" in here[0] and "informant" not in json.dumps(srv.SHADOW_NOTE)


# -- 3: evtx notes said once per log file, counted -------------------------------------------------------------

def _evtx_notes(files: int) -> list[str]:
    head = (f"{files} event log file(s), 47779 record(s) read, 20 shown; times are UTC, to the microsecond (as "
            "dissect.eventlog decodes them); level 1 Critical, 2 Error, 3 Warning, 4 Information, 5 Verbose, 0 any")
    notes = [head]
    for i in range(files):
        path = f"/Windows/System32/winevt/Logs/Log{i}.evtx"
        notes.append(path + srv.EVTX_DIRTY)
        if i % 2:
            notes.append(f"{path}: {i + 40} record(s) the file header does not account for (recovered from chunks "
                         "written after it was last flushed); each says why in `recovered`")
    notes.append("/Windows/System32/winevt/Logs/Log3.evtx: chunk 7 (offset 462848): a record could not be decoded "
                 "(MalformedElfChnkException); the chunk's later records are not read")
    return notes


async def test_evtx_per_file_notes_are_counted_in_results_and_in_the_job_message(call, monkeypatch):
    # Round 21 (Windows 10): 138 per-file notes were 28 KB of a 37 KB page.
    notes = _evtx_notes(140)
    _job(monkeypatch, [{"event_id": 1, "file": "/x.evtx"}], "evtx", notes)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["dirty_headers"] == 140 and out["uncounted_records_files"] == 70
    assert out["summary"]["notes"] == [notes[0], notes[-1]] and out["evtx_notes_note"] == srv.EVTX_NOTES_NOTE
    assert srv._size(out) < 6000
    message = "1 row(s). " + "; ".join(notes)
    job = srv._job_out({"id": 3, "status": "done", "message": message}, 1)
    assert job["message"] == "1 row(s). " + notes[0] + "; " + notes[-1]
    assert job["dirty_headers"] == 140 and job["uncounted_records_files"] == 70 and job["id"] == "1-3"


async def test_cdexps_one_dirty_note_and_other_notes_pass_through(call, monkeypatch):
    # cdexp 959f94f gives one note for every dirty header: kept as it is; per-file uncounted notes still counted.
    one = ("141 file header(s) marked dirty: the logs were not closed cleanly (as a live system's are), so they may "
           "not count the newest chunks and records: /a.evtx, /b.evtx and 139 more")
    rest = [n for n in _evtx_notes(4) if srv.EVTX_DIRTY not in n]
    _job(monkeypatch, [{"event_id": 1}], "evtx", [rest[0], one, *rest[1:]])
    out = await call("cdexp_job_results", job_id="1-1")
    assert one in out["summary"]["notes"] and out["dirty_headers"] == 0 and out["uncounted_records_files"] == 2
    plain = ["a note", "/x.evtx: the file header fails its checksum"]
    _job(monkeypatch, [{"event_id": 1}], "evtx", plain)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["summary"]["notes"] == plain and "evtx_notes_note" not in out and "dirty_headers" not in out
    assert srv._job_out({"id": 1, "message": "; ".join(plain)}, 1)["message"] == "; ".join(plain)


# -- 4: doc-meta by_content that read nothing ---------------------------------------------------------------------

async def test_doc_meta_by_content_with_no_rows_says_recovered_files_are_not_indexed(monkeypatch):
    _job(monkeypatch, [], "doc-meta")
    srv._remember_options("1-81", {"path": "/", "by_content": True})
    out = await srv._finished(_done("1-81", "doc-meta"))
    assert out["doc_meta_note"] == srv.DOC_META_BY_CONTENT_EMPTY_NOTE
    assert "not indexed" in out["doc_meta_note"] and "cdexp_file_types" in out["doc_meta_note"]
    _job(monkeypatch, [{"file": "/a.doc"}], "doc-meta")
    assert "doc_meta_note" not in await srv._finished(_done("1-81", "doc-meta"))


# -- 5: escape text in a literal pattern ------------------------------------------------------------------------

def _sized_disk(monkeypatch, data: bytes):
    async def range_size(_disk, _volume, _offset, _deadline=None):
        return len(data)

    async def raw(_disk, _volume, offset, length):
        yield data[offset:offset + length]

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv, "_raw_chunks", raw)


async def _search(**kw):
    args = dict(disk="d", pattern="hello", start=0, length=None, volume="", regex=False, multiline=True,
                dotall=False, case_sensitive=False, encodings=["utf-8"], resume=None, max_matches=50, context=0,
                max_seconds=300, align=1, count_only=False, owners=None, recovered=None)
    return await srv.cdexp_search_bytes(**{**args, **kw})


@pytest.mark.parametrize("pattern, regex, noted", [
    ("\u00d0\u00cf\\u0011\u00e0", False, True), ("PK\\x03\\x04", False, True), (["a", "b\\0"], False, True),
    ("PK\\x03\\x04", True, False), ("C:\\Users\\x", False, False), ("\u00d0\u00cf\u0011\u00e0", False, False),
    ("\\u00", False, False),
])
async def test_a_literal_with_escape_text_says_it_is_searched_as_written(monkeypatch, pattern, regex, noted):
    _sized_disk(monkeypatch, b"xx PK\x03\x04 xx")
    out = await _search(pattern=pattern, regex=regex)
    assert out.get("pattern_note") == (srv.ESCAPE_NOTE if noted else None)
    assert (srv._escape_note(pattern, regex) is not None) == noted


async def test_file_searches_carry_the_escape_note(call, monkeypatch):
    async def select(*_args, **_kw):
        return [], False, True

    monkeypatch.setattr(srv, "_select", select)
    out = await call("cdexp_search_files", disk="meta", volume="0", name="[DS]*", pattern="PK\\x03\\x04")
    assert srv.ESCAPE_NOTE in out["pattern_note"] and "[ and ] are literal" in out["pattern_note"]
    out = await call("cdexp_search_files", disk="meta", volume="0", name="*", pattern="PK\\x03\\x04")
    assert out["pattern_note"] == srv.ESCAPE_NOTE
    assert "pattern_note" not in await call("cdexp_search_files", disk="meta", volume="0", name="*", pattern="PK")


# -- 6 and 7: where with a bare number, and not_in --------------------------------------------------------------

ROWS = [{"n": i, "event_id": [1, 4624, 4625, None, 1][i], "ok": [True, False, True, False, None][i]} for i in range(5)]


@pytest.mark.parametrize("where, matched", [
    ({"event_id": 1}, [0, 4]), ({"event_id": 1.0}, [0, 4]), ({"ok": True}, [0, 2]), ({"ok": False}, [1, 3]),
    ({"event_id": {"not_in": [1, 4625]}}, [1]), ({"event_id": {"not_in": ["4624"]}}, [0, 2, 4]),
    ({"event_id": {"not_in": [1], "gte": 4625}}, [2]), ({"ok": {"not_in": [True]}}, [1, 3]),
])
async def test_where_reads_a_bare_number_as_eq_and_not_in_as_none_of(call, monkeypatch, where, matched):
    _job(monkeypatch, ROWS, "evtx")
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert [r["n"] for r in out["rows"]] == matched


async def test_not_in_drops_null_cells_and_says_so(call, monkeypatch):
    _job(monkeypatch, ROWS, "evtx")
    out = await call("cdexp_job_results", job_id="1-1", where={"event_id": {"not_in": [1]}})
    assert [r["n"] for r in out["rows"]] == [1, 2] and out["dropped_null"] == {"event_id": 1}
    assert out["dropped_null_note"] == srv.DROPPED_NULL_NOTE and "not_in" in srv.DROPPED_NULL_NOTE


@pytest.mark.parametrize("where, message", [
    ({"n": {"not_in": []}}, "where n: `not_in` needs 1 to 100 values (given 0 values)"),
    ({"n": {"not_in": "SECRET"}}, "where n: `not_in` needs 1 to 100 values (given a string)"),
    ({"n": {"not_in": [{"x": "SECRET"}]}}, "where n: `not_in` takes numbers, text (at most 1024 characters), true "
                                          "or false (given a list whose item 0 is an object)"),
    ({"n": {"exists": False, "not_in": [1]}}, "where n: exists: false matches null cells only"),
    ({"n": None}, "where n: text to look for, a number or true/false (equal to it), or an object of tests"),
])
async def test_where_not_in_and_bare_value_errors(call, monkeypatch, where, message):
    _job(monkeypatch, ROWS, "evtx")
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_job_results", job_id="1-1", where=where)
    assert message in str(exc.value) and "SECRET" not in str(exc.value)


async def test_where_schema_and_description_show_bare_values_and_not_in():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_job_results")
    where = tool.input_schema["properties"]["where"]
    branches = where["anyOf"][0]["additionalProperties"]["anyOf"]
    assert {b.get("type") for b in branches} >= {"string", "boolean", "integer", "number"}
    assert "not_in" in next(b for b in branches if "properties" in b)["properties"]
    assert '{"event_id": 1}' in where["description"] and '"not_in"' in where["description"]


# -- cdexp 959f94f: usb's portable devices ----------------------------------------------------------------------

async def test_usb_portable_devices_pass_through_with_utc_times(call, monkeypatch):
    ns = 1427189999000000000
    finding = {"location": "system", "devices": [], "mounted": [], "mount_points": [],
               "volume_names": [{"label": "STICK", "written": ns, "paired_by": "EMDMgmt's key names the device",
                                 "candidates": [], "volume_guid": "{g}", "drive_letter": "E:",
                                 "disk_signature": "e221034c", "partition_offset": 65536, "mounted_by": "x"}],
               "portable_devices": [{"key": "K", "friendly_name": "Phone", "kind": "device (MTP)", "written": ns,
                                     "installed": ns, "last_arrival": None}]}
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "usb":
            return await real(*segments, params=params)
        return {"volume": "0", "found": [json.loads(json.dumps(finding))]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = (await call("cdexp_usb", disk="ntfs", volume="0"))["found"][0]
    device, = out["portable_devices"]
    assert device["written_utc"] == device["installed_utc"] == "2015-03-24T09:39:59Z"
    assert device["last_arrival_utc"] is None
    assert {k: v for k, v in out["volume_names"][0].items() if not k.endswith("_utc")} == finding["volume_names"][0]
    assert "portable_devices" in srv.USB_TIMES  # so _trim_lists halves it with a total, never drops it unsaid


async def test_a_file_search_carries_the_escape_note(call, monkeypatch):
    async def stream(*_args, **_kw):
        return 10, True, None, [], {"searcher": None, "utf16": False}

    monkeypatch.setattr(srv, "_search_stream", stream)
    out = await call("cdexp_search_file", disk="meta", volume="0", path="/x", pattern="\\u0011x")
    assert out["pattern_note"] == srv.ESCAPE_NOTE
    assert "pattern_note" not in await call("cdexp_search_file", disk="meta", volume="0", path="/x", pattern="x")


# -- round 21 review ----------------------------------------------------------------------------------------------

async def test_network_where_else_names_no_product(call, monkeypatch):
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "network":
            return await real(*segments, params=params)
        return {"volume": "0", "found": [{"location": "system", "adapters": [{"name": "a", "addresses": []}]}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_network", disk="ntfs", volume="0")
    assert "chat or FTP clients" in out["where_else"] and not CASES.search(out["where_else"])


E01_IMAGE = ("EnCase image (EWF-E01, 4 segment files; fixed disk; case number 'cfreds_2015_data_leakage_pc'; "
             "evidence number \"pc 'one'\"; examiner 'Mr. Evil'; acquired 2019-03-14 10:15:20)")
E01_EVIDENCE = [{"key": "description", "value": "cfreds_2015_data_leakage_pc"}, {"key": "case number", "value": "Q32"},
                {"key": "examiner", "value": "NIST"}, {"key": "notes", "value": "Schardt laptop"},
                {"key": "evidence number", "value": "IAMAN"}, {"key": "model", "value": "WDC WD800"},
                {"key": "stored MD5", "value": "a" * 32}]


def _disks(monkeypatch, image: str, evidence: list) -> None:
    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "pc", "description": "https://cfreds-archive.nist.gov/x/cfreds_2015_data_leakage_pc.E01"}], {}
        if segments == ("disks", "pc"):
            return {"name": "pc", "description": "https://cfreds-archive.nist.gov/x/SCHARDT.001", "size": 1 << 30,
                    "image": image, "evidence": [dict(e) for e in evidence],
                    "volumes": [{"label": "1", "fs_type": "ntfs", "offset": 0, "size": 1 << 30}]}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)


@pytest.mark.parametrize("image", [E01_IMAGE, "split into 8 parts (SCHARDT.001 ...)",
                                   "split into 3 parts (cfreds (copy).001 ...); " + E01_IMAGE])
async def test_a_blind_examination_hides_image_part_names_and_acquirer_labels(call, monkeypatch, image):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    _disks(monkeypatch, image, E01_EVIDENCE)
    info = await call("cdexp_disk_info", disk="pc")
    disks = await call("cdexp_list_disks")
    for out in (info, disks):
        text = json.dumps(out)
        assert not CASES.search(text) and "SCHARDT" not in text and "cfreds" not in text, text
    if image.startswith("split"):
        assert re.match(r"split into [0-9]+ parts \(part names hidden by this server's configuration\)", info["image"])
    if "EWF-E01" in image:
        assert "EnCase image (EWF-E01, 4 segment files; fixed disk; case number (hidden" in info["image"]
        assert "acquired 2019-03-14 10:15:20)" in info["image"]  # the acquisition's time is evidence: kept
        assert info["image"].count(srv.HIDDEN_LABEL) == 3
    assert info["description"] == srv.HIDDEN_SOURCE  # the source's own placeholder, not an E01 label's
    values = {e["key"]: e["value"] for e in info["evidence"]}
    assert {k for k, v in values.items() if v == srv.HIDDEN_LABEL} == srv.EVIDENCE_LABELS - {"command", "case"}  # an AFF's (round 26), an AFF4's (round 31)
    assert values["model"] == "WDC WD800" and values["stored MD5"] == "a" * 32


async def test_without_hide_sources_disk_info_is_unchanged(call, monkeypatch):
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    _disks(monkeypatch, E01_IMAGE, E01_EVIDENCE)
    info = await call("cdexp_disk_info", disk="pc")
    assert info["image"] == E01_IMAGE and info["evidence"] == E01_EVIDENCE


async def test_a_blind_check_image_summary_hides_the_labels(call, monkeypatch):
    async def job_in(job_id):
        return "1"

    summary = {"image": E01_IMAGE, "case number": "cfreds_2015", "examiner": "x", "model": "WDC",
               "text": "image: " + E01_IMAGE + "\ncase number: cfreds_2015\nmodel: WDC\n", "notes": ["1 image checked"]}

    async def get(*segments, params=None):
        if segments == ("disks",):
            return [], {}
        return {"analysis": "check-image", "total": 1, "offset": 0, "columns": [{"key": "what", "label": "what"}],
                "rows": [{"what": "x"}], "summary": json.loads(json.dumps(summary))}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    out = (await call("cdexp_job_results", job_id="1-1"))["summary"]
    assert "cfreds" not in json.dumps(out) and out["model"] == "WDC" and out["notes"] == ["1 image checked"]
    assert out["case number"] == out["examiner"] == srv.HIDDEN_LABEL and "model: WDC" in out["text"]
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV)
    assert (await call("cdexp_job_results", job_id="1-1"))["summary"]["case number"] == "cfreds_2015"


def test_the_eval_harnesses_load_no_claude_md_and_refuse_an_outdir_in_the_repository(tmp_path):
    import subprocess
    root = pathlib.Path(__file__).parent.parent
    for script in ("evals/realworld/run.sh", "evals/run.sh"):
        text = (root / script).read_text()
        assert text.count("claude -p") == text.count('claude -p "$(cat "$HERE/task-$task.txt")" --setting-sources ""')
    posix_shell_only()
    inside = subprocess.run(["sh", str(root / "evals/realworld/run.sh"), str(root / "tests")], capture_output=True,
                            text=True, env={"PATH": "/usr/bin:/bin", "CASES": " ", "HOME": str(tmp_path)})
    assert inside.returncode == 2 and "OUTDIR must be outside" in inside.stderr
    outside = subprocess.run(["sh", str(root / "evals/realworld/run.sh"), str(tmp_path / "out")], capture_output=True,
                             text=True, env={"PATH": "/usr/bin:/bin", "CASES": " ", "HOME": str(tmp_path)})
    assert outside.returncode == 0, outside.stderr


@pytest.mark.parametrize("rows, where, noted", [
    ([{"recovered": "chunk 3: past the header's count"}, {"recovered": None}], {"recovered": True}, True),
    ([{"recovered": "chunk 3"}], {"recovered": {"eq": False}}, True),
    ([{"recovered": False}, {"recovered": "x"}], {"recovered": True}, False),  # booleans are there: no hint
    ([{"recovered": None}], {"recovered": True}, False),  # nothing set to judge by
    ([{"recovered": "x"}], {"recovered": "chunk"}, False),
])
async def test_true_or_false_against_cells_that_are_not_says_so(call, monkeypatch, rows, where, noted):
    _job(monkeypatch, rows, "evtx")
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert out.get("where_bool_note") == (srv.WHERE_BOOL_NOTE if noted else None)
    assert out.get("where_bool_columns") == (["recovered"] if noted else None)
    assert '{"exists": true}' in srv.WHERE_BOOL_NOTE and '{"recovered": {"exists": true}}' in srv.EVTX_NOTES_NOTE


async def test_evtx_counts_agree_between_the_summary_and_the_message(call, monkeypatch):
    def unc(path, n):
        return (f"{path}: {n} record(s) the file header does not account for (recovered from chunks written after "
                "it was last flushed); each says why in `recovered`")

    notes = ["3 event log file(s)", unc("/A.evtx", 2), "/B.evtx" + srv.EVTX_DIRTY, unc("/weird; path/C.evtx", 1),
             unc("relative/E.evtx", 4), unc("/F\nnewline.evtx", 4), "/weird;x.evtx" + srv.EVTX_DIRTY]
    _job(monkeypatch, [{"file": "/a", "recovered": None}], "evtx", notes)
    out = await call("cdexp_job_results", job_id="1-1")
    job = srv._job_out({"id": 1, "message": "1 row(s). " + "; ".join(notes)}, 1)
    assert (out["dirty_headers"], out["uncounted_records_files"]) == (job["dirty_headers"],
                                                                      job["uncounted_records_files"]) == (1, 2)
    assert out["summary"]["notes"] == [notes[0], notes[3], notes[4], notes[6]]
    assert job["message"] == "1 row(s). " + "; ".join([notes[0], notes[3], notes[4], notes[6]])
