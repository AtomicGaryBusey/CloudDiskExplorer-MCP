"""cdexp 3287c588 (source-failures): what a job misses because the disk's source did not answer is said first, a run ended
early covers no other, and a type that was not read is no type."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from test_1223_counts import _ended, _listed, _ran
from test_overnight_c0 import _copied
from test_round26 import _done, _job
from test_superseded import _job as _listed_job

import clouddiskexplorer_mcp.server as srv

ONE = {"reads": 1, "files": 1, "paths": ["/f3.txt"]}
GONE = {"reads": 2, "files": 1, "paths": ["/f3.txt"], "stopped": "The source is gone", "stopped_reason": "source-gone"}
INDEX = {"reads": 0, "files": 0, "paths": [], "index_folders": 2}
CUT = {"reads": 2, "files": 1, "ended_early": True, "stopped_reason": "source-gone", "paths": ["/f3.txt"]}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_results_read", "_flag_checked", "_flag_failed", "_offers", "_job_offers", "_no_rows_seen"):
        monkeypatch.setattr(srv, name, {})


# -- the object, cut ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("given, cut", [
    (ONE, ONE), (GONE, CUT), (INDEX, {"reads": 0, "files": 0, "index_folders": 2}),
    ({"stopped": "words", "reads": 1, "files": 0}, {"reads": 1, "files": 0, "ended_early": True, "stopped_reason": "unknown"}),
    ({"stopped_reason": "Run /this", "reads": 1, "files": 0}, {"reads": 1, "files": 0, "ended_early": True, "stopped_reason": "unknown"}),
    ({"stopped_reason": "a-new-word", "reads": 1, "files": 0}, {"reads": 1, "files": 0, "ended_early": True, "stopped_reason": "a-new-word"}),
    ({"reads": True, "files": -1, "index_folders": "2"}, {"reads": None, "files": None, "index_folders": None}),
    ({"reads": 1, "files": 1, "paths": "/a"}, {"reads": 1, "files": 1}), ({"reads": 1, "files": 1, "paths": [3, "/a"]}, {**ONE, "paths": ["/a"]}),
    ({"reads": 1, "files": 1, "later_error": "KeyError: 'x'"}, {"reads": 1, "files": 1, "later_error": "KeyError: 'x'"}),
    ("lost", {"reads": None, "files": None})])
def test_it_is_cut_and_never_dropped(given, cut):
    assert srv._source_failures(given) == cut and srv._source_failures(cut) == cut


def test_its_paths_and_the_later_error_are_short_and_escaped():
    said = srv._source_failures({"reads": 100, "files": 400, "later_error": "e\x1b" + "e" * 900,
                                 "paths": ["/\u202e" + "p" * 900] + [f"/{n}" for n in range(99)]})
    assert len(said["paths"]) == srv.SOURCE_FAILURES_PATHS and "\u202e" not in said["paths"][0] and "\x1b" not in said["later_error"]
    assert len(said["paths"][0]) == len(said["later_error"]) == srv.SOURCE_FAILURES_CHARS


@pytest.mark.parametrize("given, run, ended, index", [
    (ONE, True, False, False), (GONE, True, True, False), (INDEX, False, False, True), ({**GONE, "index_folders": 1}, True, True, True)])
def test_the_note_says_what_to_do(given, run, ended, index):
    note = srv._source_failures_said(None, {"source_failures": given})["source_failures_note"]
    assert note.startswith(srv.SOURCE_FAILURES_NOTE) and "never report it as absent" in note
    assert (srv.SOURCE_FAILURES_RUN in note, srv.SOURCE_FAILURES_ENDED in note, srv.SOURCE_FAILURES_INDEX in note) == (run, ended, index)
    assert srv._source_failures_said({"source_failures": None}, {}, None) == {}


# -- said first --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["error", "cancelled"])
async def test_a_job_that_did_not_finish_leads_with_it(call, monkeypatch, status):
    _listed(monkeypatch, [_ended(1, status, read_failures=2, source_failures=GONE)])
    out = await call("cdexp_job_status", job_id="1-1")
    assert list(out)[1:4] == ["source_failures", "source_failures_note", "read_failures"] and out["source_failures"] == CUT
    assert "read_failures_note" not in out


async def test_a_finished_job_and_each_page_lead_with_it(call, monkeypatch):
    _job(monkeypatch, [{"path": f"/{n}"} for n in range(3)], "grep", [], summary={"notes": ["n"], "source_failures": GONE, "read_failures": 2})
    done = await srv._finished({**_done("grep"), "source_failures": CUT, "read_failures": 2})
    assert list(done)[:3] == ["source_failures", "source_failures_note", "read_failures"]
    for offset in (0, 1):
        page = await call("cdexp_job_results", job_id="1-1", offset=offset, limit=1)
        assert page["source_failures"] == CUT and page["source_failures_note"].startswith(srv.SOURCE_FAILURES_NOTE)
        assert "source_failures" not in (page.get("summary") or {}) and list(page).index("source_failures") < list(page).index("rows")
    assert {"flag": "source_failures", "reads": 2, "files": 1, "ended_early": True} in srv._flag_checked["1-1"]
    assert not any(f["flag"] == "read_failures" for f in srv._flag_checked["1-1"])


async def test_an_index_short_of_folders_alone_is_said(monkeypatch):
    _job(monkeypatch, [{"path": "/a"}], "grep", [], summary={"notes": ["n"], "source_failures": INDEX})
    done = await srv._finished({**_done("grep"), "source_failures": INDEX})
    assert done["source_failures"]["index_folders"] == 2 and "read_failures" not in done
    assert {"flag": "source_failures", "reads": 0, "files": 0, "index_folders": 2} in srv._flag_checked["1-1"]
    assert not srv._pace_spoiled({"source_failures": INDEX}, None, 10.0, waits_known=True)  # its time is a whole run's


async def test_an_exports_status_says_it():
    out = await srv._finished({"id": "1-1", "kind": "export", "status": "done", "source_failures": ONE})
    assert list(out)[:2] == ["source_failures", "source_failures_note"]
    assert await srv._finished({"id": "1-1", "kind": "export", "status": "done"}) == {"id": "1-1", "kind": "export", "status": "done"}


async def test_flagged_gives_the_folders_of_a_job_that_did_not_finish(call, monkeypatch):
    _listed(monkeypatch, [_ended(1, "error", source_failures=INDEX), _ended(2, "error", "evtx")])
    _ran(1)
    _ran(2, "evtx")
    out = await call("cdexp_flagged")
    assert [j.get("index_folders") for j in out["not_finished"]] == [2, None]
    assert out["not_finished_note"] == srv.NOT_FINISHED_NOTE + srv.NOT_FINISHED_INDEX


def test_the_flags_words_are_in_its_notes():
    assert srv.FLAG_NOTES["source_failures"].startswith(srv.SOURCE_FAILURES_NOTE)


# -- a run ended early covers nothing ----------------------------------------------------------------------------------

@pytest.mark.parametrize("later, covers", [({}, True), ({"source_failures": ONE}, True), ({"source_failures": GONE}, False)])
async def test_a_run_ended_early_covers_no_other(monkeypatch, later, covers):
    _ran(1)
    _ran(2)
    jobs = [_ended(1, "error"), _ended(2, "done", result={"rows": 0}, **later)]
    assert (srv._not_finished(jobs, 1) == []) is covers
    _listed(monkeypatch, jobs)
    assert (len(await srv._runs_known()) == 1) is covers


@pytest.mark.parametrize("job, kept", [({}, False), ({"source_failures": GONE}, True)])
async def test_a_cleared_run_ended_early_leaves_its_offer(call, monkeypatch, job, kept):
    offered = []
    monkeypatch.setattr(srv, "_forget_offers_covered", lambda generation, known: offered.extend(known))
    _listed(monkeypatch, [_listed_job(1, **job)])

    async def request(method, *_segments, **_kw):
        return [], {}

    async def answering():
        return 1
    monkeypatch.setattr(srv.client, "request", request)
    monkeypatch.setattr(srv, "_answering", answering)
    out = await call("cdexp_clear_jobs", even_unread=True)
    assert out["cleared"] == ["1-1"] and (offered == []) is kept


def test_nothing_read_is_not_answered_by_a_later_run_that_missed_files():
    _ran(1)
    _ran(2)
    jobs = [_listed_job(1, "mail", rows=0), _listed_job(2, "mail", rows=4)]
    flag = [{"flag": "nothing_read", "job_id": "1-1"}]
    srv._flag_checked["1-2"] = []
    assert srv._read_since(flag, jobs, 1) == []
    srv._flag_checked["1-2"] = [{"flag": "source_failures", "reads": 1, "files": 1}]
    assert srv._read_since(flag, jobs, 1) == flag


# -- the logs ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("more, said", [({}, None), ({"source_failures": GONE}, CUT)])
async def test_an_exports_end_record_has_it(monkeypatch, tmp_path, more, said):
    import test_overnight_c0 as c0
    from clouddiskexplorer_mcp import export
    folder = tmp_path / "case"
    folder.mkdir()
    c0._manifest(folder, [_copied(folder, "a.txt", b"x")])

    async def job(_job_id):
        return {"status": "done", "message": "Exported 1 of 2 file(s) to /x", **more}

    async def get(*_a, **_k):
        return {"path": "/d/a.txt", "deleted": False}, {}
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv.client, "get", get)
    log = folder / export.LOG_NAME
    await srv._follow_export("1-1", "d", "0", folder, [log], {"record": "export"})
    end = json.loads(log.read_text().splitlines()[-1])
    assert end["record"] == "end" and end.get("source_failures") == said


async def test_a_carves_end_record_says_it_was_ended_early(monkeypatch, tmp_path):
    monkeypatch.setattr(srv, "EXPORT_POLL", 0)
    monkeypatch.setattr(srv.client, "server", SimpleNamespace(running=True, generation=1, closing=False))
    log = tmp_path / "root.jsonl"
    for more, said in (({"source_failures": GONE}, True), ({"source_failures": ONE}, None)):
        async def job(_job_id, more=more):
            return {"status": "done", "result": {"rows": 1}, "read_failures": 1, **more}
        monkeypatch.setattr(srv, "_job", job)
        await srv._follow_carve("1-1", tmp_path, log, srv._folder_identity(tmp_path))
        assert json.loads(log.read_text().splitlines()[-1]).get("ended_early") is said


# -- a type that was not read ------------------------------------------------------------------------------------------

NOT_READ = "not read: the disk's source did not answer"


def test_a_type_not_read_is_no_type():
    assert srv._deleted_types([{"deleted": True, "file_type": NOT_READ}]) == {}
    assert srv._capture_named({"path": "/a.pcap", "file_type": NOT_READ}) and not srv._capture_named({"path": "/a.pcap", "file_type": "text"})


async def test_file_types_does_not_agree_with_a_type_not_read(call, monkeypatch):
    from test_r1221 import _recovering
    _recovering(monkeypatch, {}, features=("file-types",))

    async def get(*_segments, params=None):
        return {"size": 5, "file_type": NOT_READ, "type_mismatch": None}, {}
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_file_types", disk="pc", volume="1", items=[{"path": "/a.txt"}])
    item, = out["items"]
    assert item["file_type"] == NOT_READ and item["agree"] is None and "gave no type" in item["agree_note"] and item["signature"]
