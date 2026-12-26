"""cdexp_export_results (owner decision, 2026-12-24): a finished job's rows as one CSV under the export root, never elsewhere."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json

import pytest
from conftest import ToolFailed
from mcp.server.mcpserver.exceptions import ToolError

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export


@pytest.fixture
def root(tmp_path, monkeypatch):
    base = tmp_path / "exports"
    base.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(base))
    return base.resolve()


async def _job(call, disk, kind="index-slack", **more):
    out = await call("cdexp_run_analysis", disk=disk, volume="0", kind=kind, wait_seconds=60, **more)
    assert out["job"]["status"] == "done", out
    return out["job"]


def _records(log):
    return [json.loads(line) for line in log.read_text().splitlines()]


async def test_every_row_is_saved_and_logged(call, indexed_ntfs, root):
    job = await _job(call, indexed_ntfs)
    out = await call("cdexp_export_results", job_id=job["id"], purpose="the whole list, for the report", folder="lists/one")
    file = root / "lists" / "one" / f"index-slack-{indexed_ntfs}-0.csv"
    data = file.read_bytes()
    rows = list(csv.reader(io.StringIO(data.decode())))
    assert out["status"] == "done" and out["file"] == str(file) and out["check"] == {"verified": True}
    assert len(rows) - 1 == out["rows"] == out["csv_rows"] == job["result"]["rows"] > 0 and "rows_note" not in out
    assert out["sha256"] == hashlib.sha256(data).hexdigest() and out["bytes"] == len(data)
    text = await call("cdexp_job_result_text", job_id=job["id"], format="csv", max_bytes=2000)
    assert data.decode().startswith(text["data"])
    for log in (file.parent / export.LOG_NAME, root / export.PRIVATE / export.LOG_NAME):
        start, record, end = _records(log)
        assert [r["record"] for r in (start, record, end)] == ["export", "file", "end"]
        assert start["kind"] == "results" and start["purpose"] == "the whole list, for the report"
        assert start["requested"] == {k: v for k, v in record["source"].items() if k != "disk_source"}
        assert start["requested"]["analysis"] == "index-slack" and start["requested"]["rows"] == out["rows"]
        assert start["requested"]["job_id"] == job["id"] and start["requested"]["options"] is not None
        assert start["image"] and start["cdexp_version"] and start["examiner"]["account"]
        assert record["hashes"] == {k: out[k] for k in ("md5", "sha1", "sha256", "sha384")} and record["check"]["verified"]
        assert (end["status"], end["error"], end["bytes_written"]) == ("done", None, len(data))


async def test_it_is_off_until_a_person_sets_the_root(call, indexed_ntfs, monkeypatch):
    monkeypatch.delenv(export.ROOT_ENV, raising=False)
    with pytest.raises(ToolFailed, match="export is off.*CDEXP_MCP_EXPORT_ROOT"):
        await call("cdexp_export_results", job_id="1-1", purpose="test")


async def test_what_is_refused_makes_nothing(call, indexed_ntfs, root, monkeypatch):
    job = (await _job(call, indexed_ntfs))["id"]
    checked = (await _job(call, indexed_ntfs, "check-volume"))["id"]
    for arguments, why in (({"job_id": job, "name": "list.txt"}, "end in .csv"), ({"job_id": job, "name": "../a.csv"}, "plain file name"),
                           ({"job_id": job, "folder": "../out"}, "folder"), ({"job_id": checked}, "formats: txt, json"),
                           ({"job_id": job[:-1] + "9999"}, "no job|not found|no_job")):
        with pytest.raises(ToolFailed, match=why):
            await call("cdexp_export_results", purpose="test", **arguments)
    monkeypatch.setattr(export, "free_space", lambda where: export.FREE_RESERVE - 1)
    with pytest.raises(ToolFailed, match="free"):
        await call("cdexp_export_results", purpose="test", job_id=job)
    assert not [p for p in root.rglob("*") if p.is_file()]


async def test_a_job_with_no_csv_names_the_call_that_reads_it_whole(call, indexed_ntfs, root):
    job_id = (await _job(call, indexed_ntfs, "check-volume"))["id"]
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_export_results", job_id=f" {job_id} ", purpose="test")
    said = str(failed.value)
    arguments = json.loads(said[said.index("cdexp_job_result_text ") + 22:said.index(", then again")])
    assert arguments == {"job_id": job_id, "format": "txt"} and "next_offset" in said
    text = await call("cdexp_job_result_text", **arguments)
    assert text["bytes"] > 0 and text["truncated"] is False


@pytest.mark.parametrize("formats, first", [
    (["json", "txt"], "txt"), (["json"], "json"), (["bodyfile"], "bodyfile"), (["html"], None), ([], None), (None, None), ("txt", None), (7, None)])
def test_the_format_named_is_one_that_the_job_has(formats, first):
    said = srv._whole_as_text("1-2", {"result": {"formats": formats}})
    assert (f'"format": "{first}"' in said) if first else said == ""
    assert srv._whole_as_text("1-2", {"result": None}) == srv._whole_as_text("1-2", {}) == ""


async def test_another_refusal_names_no_such_call(call, indexed_ntfs, root, monkeypatch):
    checked = (await _job(call, indexed_ntfs, "check-volume"))["id"]

    async def refused(*args, **kwargs):
        raise srv.CdexpApiError(409, "not_ready", "the job has no result yet")
    monkeypatch.setattr(srv.client, "post", refused)
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_export_results", job_id=checked, purpose="test")
    assert "no result yet" in str(failed.value) and "cdexp_job_result_text" not in str(failed.value)


async def test_nothing_is_overwritten(call, indexed_ntfs, root):
    job = (await _job(call, indexed_ntfs))["id"]
    first = await call("cdexp_export_results", job_id=job, purpose="test", folder="same", name="all.csv")
    kept = (root / "same" / "all.csv").read_bytes()
    with pytest.raises(ToolFailed, match="exist"):
        await call("cdexp_export_results", job_id=job, purpose="test", folder="same", name="all.csv")
    assert (root / "same" / "all.csv").read_bytes() == kept and first["status"] == "done"
    a, b = [await call("cdexp_export_results", job_id=job, purpose="test") for _ in range(2)]
    assert a["folder"] != b["folder"] and a["sha256"] == b["sha256"]


def _served(monkeypatch, pieces, error=None):
    """The job's download, in the test's own pieces."""
    async def chunks(segments, ticket, params=None, headers=None):
        assert segments[0] == "jobs" and segments[2:] == ("result", "download")
        for piece in pieces:
            yield piece
        if error:
            raise error
    monkeypatch.setattr(srv.client, "chunks", chunks)


async def test_a_download_cut_off_is_never_a_whole_file(call, indexed_ntfs, root, monkeypatch):
    job = (await _job(call, indexed_ntfs))["id"]
    monkeypatch.setattr(srv, "RANGE_BLOCK", 8)
    _served(monkeypatch, [b"a,b\r\n1,2\r\n3"], srv.CdexpApiError(0, "read_failed", "the download was cut off"))
    with pytest.raises(ToolFailed, match="cut off.*left in place, incomplete.*end record says so"):
        await call("cdexp_export_results", job_id=job, purpose="test", folder="cut")
    records = _records(root / "cut" / export.LOG_NAME)
    assert [r["record"] for r in records] == ["export", "end"] and records[1]["status"] == "failed"
    assert "cut off" in records[1]["error"] and records[1]["bytes_written"] == 8


async def test_a_failure_whose_end_record_cannot_be_written_says_so(call, indexed_ntfs, root, monkeypatch):
    job, real = (await _job(call, indexed_ntfs))["id"], export.append

    def append(logs, records):
        if records[0]["record"] == "end":
            raise OSError(28, "No space left on device")
        real(logs, records)
    monkeypatch.setattr(export, "append", append)
    _served(monkeypatch, [b"a\r\n"], srv.CdexpApiError(0, "read_failed", "the download was cut off"))
    with pytest.raises(ToolFailed, match="cut off.*end record could not be written to every log .*ENOSPC"):
        await call("cdexp_export_results", job_id=job, purpose="test", folder="unlogged")


async def test_a_job_that_is_not_an_analysis_has_nothing_to_save(root, monkeypatch):
    async def job(job_id):
        return {"id": job_id, "kind": "index", "disk": "ntfs", "volume": "0", "status": "done"}

    async def post(*_a, **_kw):
        raise AssertionError("asked cdexp for a ticket")
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_job_in", lambda job_id: asyncio.sleep(0, "1"))
    monkeypatch.setattr(srv.client, "post", post)
    with pytest.raises(ToolError, match="not an analysis of a disk"):
        await srv.cdexp_export_results(job_id="1-1", purpose="test")
    assert not list(root.iterdir())


async def test_the_time_runs_out(call, indexed_ntfs, root, monkeypatch):
    job = (await _job(call, indexed_ntfs))["id"]

    async def slow(*_a, **_kw):
        yield b"a\r\n"
        await asyncio.sleep(30)
    monkeypatch.setattr(srv.client, "chunks", slow)
    with pytest.raises(ToolFailed, match="max_seconds.*before all rows"):
        await call("cdexp_export_results", job_id=job, purpose="test", folder="slow", max_seconds=2)
    assert _records(root / "slow" / export.LOG_NAME)[-1]["status"] == "failed"


async def test_a_full_disk_stops_the_write(call, indexed_ntfs, root, monkeypatch):
    job = (await _job(call, indexed_ntfs))["id"]
    room = iter([export.FREE_RESERVE + 100])
    monkeypatch.setattr(export, "free_space", lambda where: next(room, export.FREE_RESERVE - 1))
    with pytest.raises(ToolFailed, match="ENOSPC|No space|free"):
        await call("cdexp_export_results", job_id=job, purpose="test", folder="full")


@pytest.mark.parametrize("size", [1, 3, 7, 64])
async def test_hidden_text_is_replaced_wherever_the_pieces_are_cut(call, indexed_ntfs, root, monkeypatch, size):
    job = (await _job(call, indexed_ntfs))["id"]
    secret = "hunter2-hunter2"
    whole = f'name,note\r\nx,"{secret}, twice {secret}"\r\n{"y" * 40},{secret}\r\n'.encode()
    monkeypatch.setattr(srv, "RANGE_BLOCK", size)
    _served(monkeypatch, [whole[i:i + 5] for i in range(0, len(whole), 5)])

    def window(before, data, after, _quoted):
        text, at = before + data + after, len(before)
        shown = bytearray()
        i = 0
        while i < len(text):
            if text.startswith(secret.encode(), i):
                if at <= i < at + len(data):
                    shown += b"[hidden]"
                i += len(secret)
                continue
            if at <= i < at + len(data):
                shown.append(text[i])
            i += 1
        return bytes(shown)
    monkeypatch.setattr(srv, "_window_scrubber", lambda: (window, 64))
    out = await call("cdexp_export_results", job_id=job, purpose="test", folder=f"s{size}")
    written = (root / f"s{size}" / out["file"].rsplit("/", 1)[-1]).read_bytes()
    assert written == whole.replace(secret.encode(), b"[hidden]") and out["bytes"] == len(written)
    assert out["scrub_note"] == srv.RESULTS_SCRUBBED_NOTE and out["csv_rows"] == 2
    assert out["sha256"] == hashlib.sha256(written).hexdigest() and out["rows_note"] == srv.RESULTS_ROWS_NOTE
    assert _records(root / f"s{size}" / export.LOG_NAME)[1]["csv_rows"] == 2


async def test_a_failed_check_writes_nothing_more(call, indexed_ntfs, root, monkeypatch):
    job = (await _job(call, indexed_ntfs))["id"]
    monkeypatch.setattr(srv, "_window_scrubber", lambda: ((lambda _b, _d, _a, _q: srv.SCRUB_FAILED.encode()), 0))
    with pytest.raises(ToolFailed, match="must not be shown failed.*0 bytes"):
        await call("cdexp_export_results", job_id=job, purpose="test", folder="unchecked")


async def test_a_blind_check_image_report_is_not_saved(call, root, monkeypatch):
    async def job(job_id):
        return {"id": job_id, "kind": "analysis", "analysis": "check-image", "disk": "e01", "status": "done"}
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_job_in", lambda job_id: asyncio.sleep(0, "1"))
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    with pytest.raises(ToolFailed, match="names the disk's source"):
        await call("cdexp_export_results", job_id="1-1", purpose="test")


@pytest.mark.parametrize("ended, words", [({"status": "cancelled"}, "was cancelled"),
                                          ({"status": "error", "error_code": "pattern_timeout"}, "did not end")])
async def test_a_partial_jobs_rows_and_failed_reads_are_said(call, indexed_ntfs, root, monkeypatch, ended, words):
    real, job_id = srv._job, (await _job(call, indexed_ntfs))["id"]

    async def job(which):
        return {**await real(which), **ended, "partial_rows": 3, "read_failures": 2}
    monkeypatch.setattr(srv, "_job", job)
    out = await call("cdexp_export_results", job_id=job_id, purpose="test", folder="part")
    assert out["partial_rows"] == 3 and words in out["partial_note"] and out["read_failures"] == 2
    start, record, _ = _records(root / "part" / export.LOG_NAME)
    assert start["partial_rows"] == record["partial_rows"] == 3 and start["read_failures"] == record["read_failures"] == 2


@pytest.mark.parametrize("rows, end", [([], "\r\n"), ([["a", "b"]], "\r\n"), ([['q"uo"te', "two\nlines"], ["", '""'], ['"', ","]], "\r\n"),
                                       ([["last", "open"]], "")])
@pytest.mark.parametrize("size", [1, 2, 1000])
def test_the_rows_are_counted_however_they_come(rows, end, size):
    buffer = io.StringIO()
    csv.writer(buffer).writerows([["one", "two"], *rows])
    data = buffer.getvalue().encode()
    data = data if end else data[:-2]
    counter = srv._CsvRows()
    for i in range(0, len(data), size):
        counter.feed(data[i:i + size])
    assert counter.rows() == len(rows)
    assert srv._CsvRows().rows() == 0


async def test_a_long_results_first_page_names_the_tool_where_export_is_on(call, indexed_ntfs, root, monkeypatch):
    job = (await _job(call, indexed_ntfs))["id"]
    page = await call("cdexp_job_results", job_id=job)
    total = page["total"]
    assert total > 1 and "save_all_note" not in page
    monkeypatch.setattr(srv, "RESULT_MAX", total)
    assert "save_all_note" not in await call("cdexp_job_results", job_id=job, limit=1)  # one page can take them all
    monkeypatch.setattr(srv, "RESULT_MAX", total - 1)
    assert (await call("cdexp_job_results", job_id=job, limit=1))["save_all_note"] == srv.SAVE_ALL_NOTE
    for other in ({"offset": 1}, {"where": {"path": {"exists": True}}}, {"count_only": True}):
        page = await call("cdexp_job_results", job_id=job, limit=1, **other)
        assert "save_all_note" not in page and "save_all_note" not in page.get("notes_given_on_job", []), other
    monkeypatch.delenv(export.ROOT_ENV)
    assert "save_all_note" not in await call("cdexp_job_results", job_id=job, limit=1)


async def test_a_kind_with_no_csv_is_not_offered_it(root):
    assert await srv._save_all("journal", srv.RESULT_MAX + 1) and not await srv._save_all("check-volume", srv.RESULT_MAX + 1)
    assert not await srv._save_all("journal", None) and not await srv._save_all(None, srv.RESULT_MAX + 1)
