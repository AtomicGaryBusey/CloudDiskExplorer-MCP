"""cdexp 1e1794dc: diff as CSV, a source that does not answer said on the job, a cancel heard at once, and help that follows."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export


def _with(monkeypatch, *features):
    async def declared():
        return list(features)

    monkeypatch.setattr(srv, "_features", declared)


async def test_a_diff_has_a_csv_where_cdexp_declares_it(call, monkeypatch, tmp_path):
    monkeypatch.setenv(export.ROOT_ENV, str(tmp_path))
    _with(monkeypatch, "diff-csv")
    assert await srv._formats("diff") == ["txt", "json", "csv"] and await srv._formats("check-times") == ["txt", "json"]
    assert (await call("cdexp_analysis_help", kind="diff"))["formats"] == ["txt", "json", "csv"]
    assert await srv._save_all("diff", srv.RESULT_MAX + 1) and not await srv._save_all("diff", srv.RESULT_MAX)
    _with(monkeypatch)
    assert await srv._formats("diff") == ["txt", "json"] == srv.RESULT_FORMATS["diff"]
    assert (await call("cdexp_analysis_help", kind="diff"))["formats"] == ["txt", "json"]
    assert not await srv._save_all("diff", srv.RESULT_MAX + 1) and await srv._formats("no such kind") == []


@pytest.mark.parametrize("options", [{}, {"hash_estimate": True}])
async def test_a_whole_diff_is_saved(call, indexed_ntfs, indexed_meta, monkeypatch, tmp_path, options):
    root = tmp_path / "exports"
    root.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="diff", wait_seconds=60,
                     options={"other_disk": indexed_meta, "other_volume": "0", **options})
    job = out["job"]
    assert job["status"] == "done" and out["formats"] == job["result"]["formats"]  # what is said is what cdexp has
    save = {"job_id": job["id"], "purpose": "the whole diff, for the report", "folder": "diff"}
    if not await srv._declared("diff-csv"):
        with pytest.raises(ToolFailed, match="cdexp_job_result_text"):
            await call("cdexp_export_results", **save)
        return
    saved = await call("cdexp_export_results", **save)
    rows = list(csv.reader(io.StringIO(Path(saved["file"]).read_bytes().decode())))
    assert saved["check"] == {"verified": True} and len(rows) - 1 == saved["rows"] == job["result"]["rows"] > 0
    assert rows[0] == job["columns"]


def test_a_request_tried_again_is_said_on_the_job(monkeypatch):
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("HOST", "SCRUBBED") if isinstance(text, str) else text)
    job = {"id": "7", "kind": "analysis", "status": "running", "message": "reading",
           "source_trying": "a request to HOST timed out; tried again up to 5 times"}
    out = srv._job_out(job, 1)
    assert out["source_trying_note"] == srv.JOB_TRYING_NOTE
    assert out["source_trying"] == "a request to SCRUBBED timed out; tried again up to 5 times"
    assert "source_trying_note" not in srv._job_out({"id": "7", "kind": "analysis", "status": "running"}, 1)


@pytest.mark.parametrize("requested, note", [(True, "CANCEL_HEARD_NOTE"), (None, "CANCEL_PENDING_NOTE"), ("yes", "CANCEL_PENDING_NOTE")])
async def test_a_cancel_that_cdexp_says_it_heard(call, monkeypatch, requested, note):
    generation = await srv.client.generation()
    running = {"id": "77", "kind": "analysis", "status": "running", "cancellable": True,
               **({"cancel_requested": requested} if requested else {})}

    async def post(*_segments, body=None):
        return running

    async def job(job_id):
        return {**running, "id": job_id}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "CANCEL_WAIT", 0.2)
    assert (await call("cdexp_cancel_job", job_id=f"{generation}-77"))["note"] == getattr(srv, note)
    assert "minutes" not in srv.CANCEL_HEARD_NOTE


async def test_the_help_says_what_changed(call):
    assert "floppy-never-read" in str((await call("cdexp_analysis_help", kind="hashset"))["help"])
    mft = str((await call("cdexp_analysis_help", kind="mft-search"))["help"])
    assert "names taken from record N at byte M" in mft and "short (8.3)" in mft and "47747122" in mft
    for kind in ("xfs-log", "xfs-deleted", "ext-deleted"):
        said = str((await call("cdexp_analysis_help", kind=kind))["help"])
        assert "modified again after this copy" in said and "no match does not show" in said, kind


@pytest.mark.parametrize("words, zeros", [
    ("free now (they may still have been overwritten while free, and the file may have been changed after this copy)", False),
    ("free now, but used again since: 2 of 3 blocks are an extended attribute's value of inode 77 (the first)", False),
    ("free now (they may still have been overwritten while free, and the file may have been changed after this copy); only zeros: "
     "its blocks were discarded (TRIM) or never written, or the file held zeros", True)])
def test_the_longer_words_of_free_blocks_are_read_as_before(words, zeros):
    assert srv._ONLY_ZEROS.search(words) is not None if zeros else srv._ONLY_ZEROS.search(words) is None
