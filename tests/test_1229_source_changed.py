"""cdexp 4ba7956a (feature source-reads): evidence that changed while it was examined is said first wherever a job is read, and flagged."""

from __future__ import annotations

import gzip
import json
import os
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_carve import _cdexp
from test_export import export_root  # noqa: F401

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export

LEAD = {"source_changed": True, "source_changed_note": srv.SOURCE_CHANGED_NOTE}


def _job(changed, **more):
    return {"id": "7", "kind": "analysis", "status": "done", "source_reads": {"all_answered": True, "changed": changed}, **more}


@pytest.mark.parametrize("changed", [True, False, None, 1])  # null is not known: neither said as a change nor as none
def test_only_cdexp_s_own_true_is_a_change(changed):
    out = srv._job_out(_job(changed), 1)
    assert srv._source_changed("1-7") == (LEAD if changed is True else {}) and out["source_reads"]["changed"] is changed
    assert srv._read_failures(out, None) == (LEAD if changed is True else {})


def test_an_older_cdexp_s_jobs_say_nothing_of_it():
    srv._job_out({"id": "8", "status": "done"}, 1)
    srv._job_out({"id": "9", "status": "done", "source_reads": "odd"}, 1)
    assert not srv._source_moved and srv._source_changed("1-8") == {}


def test_what_is_kept_has_an_end(monkeypatch):
    monkeypatch.setattr(srv, "FLAGGED_MAX", 2)
    for n in "123":
        srv._job_out(_job(True, id=n), 1)
    assert list(srv._source_moved) == ["1-2", "1-3"]
    srv._forget_jobs({"1-2"})  # cleared
    assert list(srv._source_moved) == ["1-3"]


def test_failed_reads_keep_their_note_beside_a_change():
    srv._job_out(_job(True), 1)
    out = srv._read_failures({"id": "1-7", "read_failures": 2}, None)
    assert out["source_changed"] and out["read_failures"] == 2 and out["read_failures_note"]


@pytest.mark.parametrize("kind, status", [("index", "done"), ("export", "done"), ("analysis", "error"), ("analysis", "cancelled")])
async def test_a_job_of_every_kind_and_end_leads_with_it(kind, status):
    out = await srv._finished(srv._job_out(_job(True, kind=kind, status=status), 1))
    assert list(out)[:2] == list(LEAD) and out["kind"] == kind


@pytest.mark.parametrize("summary, said", [({"source_changed": True}, True), ({"source_changed": 1}, False), ({}, False), (None, False)])
def test_results_say_it_of_a_job_that_was_not_seen(summary, said):
    assert srv._source_changed("1-7", summary) == (LEAD if said else {})


async def test_an_image_written_to_while_it_was_examined(call, cdexp_env, tmp_path):
    if "source-reads" not in (await srv._features() or []):
        pytest.skip("this cdexp does not say how a job's reads went")
    image = tmp_path / "moved.img"
    image.write_bytes(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "floppy-1440.img.gz").read_bytes()))
    subprocess.run([str(CDEXP), "add", "moved", str(image)], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "moved", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    before = await call("cdexp_run_analysis", **on, kind="timeline", wait_seconds=30)
    assert "source_changed" not in json.dumps(before) and before["job"]["source_reads"]["changed"] is False
    when = image.stat().st_mtime + 5
    os.utime(image, (when, when))
    after = await call("cdexp_run_analysis", **on, kind="timeline", options={"fractions": True}, wait_seconds=30)
    job = after["job"]["id"]
    assert after["source_changed"] is True and list(after).index("source_changed") < list(after).index("job")
    for seen in (True, False) if "result-source-changed" in await srv._features() else (True,):
        if not seen:
            srv._source_moved.clear()
        for page in ({}, {"offset": 1}, {"count_only": True}):
            out = await call("cdexp_job_results", job_id=job, **page)
            assert out["source_changed"] is True and out["source_changed_note"] == srv.SOURCE_CHANGED_NOTE, (seen, page)
    aliased = list(await call("cdexp_run_analysis", **on, kind="evtx", options={"event_ids": "4624"}, wait_seconds=30))
    assert aliased.index("source_changed") < aliased.index("options_read_as")
    status = await call("cdexp_job_status", job_id=job)
    assert list(status)[1:3] == list(LEAD)
    assert (await call("cdexp_job_results", job_id=before["job"]["id"])).get("source_changed") is None
    listed = {j["id"]: j for j in (await call("cdexp_list_jobs"))["jobs"]}
    assert listed[job]["source_reads"]["changed"] is True and "source_reads" not in listed[before["job"]["id"]]
    flagged = await call("cdexp_flagged")
    assert [f["job_id"] for f in flagged["flagged"] if f["flag"] == "source_changed"][0] == job
    assert flagged["notes"]["source_changed"] == srv.SOURCE_CHANGED_NOTE


async def test_a_job_on_a_changed_image_still_reads_its_index(call, cdexp_env, tmp_path):
    """cdexp before the feature named an index by the image's time: jobs then read an empty one, and said 0 rows where there were 637."""
    if "result-source-changed" not in (await srv._features() or []):
        pytest.skip("with this cdexp a job on a changed image reads an empty index (docs/stable-builds.md, mcp-stable-20261229b)")
    image = tmp_path / "kept.img"
    image.write_bytes(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ntfs-slack.img.gz").read_bytes()))
    subprocess.run([str(CDEXP), "add", "kept", str(image)], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "kept", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    runs = [("grep", {"text": "a"}), ("timeline", {})]
    before = [(await call("cdexp_run_analysis", **on, kind=k, options=o, wait_seconds=30))["job"]["result"]["rows"] for k, o in runs]
    when = image.stat().st_mtime + 5
    os.utime(image, (when, when))
    after = [await call("cdexp_run_analysis", **on, kind=k, options=o, wait_seconds=30) for k, o in runs]
    assert min(before) > 0 and [out["job"]["result"]["rows"] for out in after] == before
    assert all(out["source_changed"] is True for out in after)


# -- what an export and a carve write into the case ----------------------------------------------------------------------

def _end(folder):
    end = json.loads((folder / export.LOG_NAME).read_text().splitlines()[-1])
    assert end["record"] == "end" and "source_changed_note" not in end
    return end


@pytest.mark.parametrize("changed", [True, False, None])
async def test_a_carves_end_record_and_answer_say_it(call, monkeypatch, export_root, changed):  # noqa: F811
    monkeypatch.setenv(srv.CARVE_ENV, "1")
    await call("cdexp_list_disks")  # cdexp runs: its server is asked whether it does
    _cdexp(monkeypatch)
    monkeypatch.setattr(srv, "EXPORT_POLL", 0)

    async def job(job_id):
        generation, number = job_id.split("-")
        return srv._job_out({**_job(changed, id=number), "result": {"rows": 0}}, generation)
    monkeypatch.setattr(srv, "_job", job)
    out = await call("cdexp_carve", disk="pc", volume="1", purpose="a test", folder="carved", wait_seconds=30)
    assert out["job"]["status"] == "done" and (list(out)[1:3] == list(LEAD)) is (changed is True)
    end = _end(export_root / "carved")
    assert end.get("source_changed") is (changed or None)


async def test_an_export_from_a_changed_image_says_so_in_its_log_and_first(call, cdexp_env, tmp_path, export_root):  # noqa: F811
    if "source-reads" not in (await srv._features() or []):
        pytest.skip("this cdexp does not say how a job's reads went")
    image = tmp_path / "out.img"
    image.write_bytes(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "floppy-1440.img.gz").read_bytes()))
    subprocess.run([str(CDEXP), "add", "out", str(image)], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "out", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    found = (await call("cdexp_find", **on, pattern="*.*", limit=100))["entries"]
    name = next(e["path"] for e in found if e.get("size") and not e.get("deleted") and not e.get("is_dir"))
    for folder, moved in (("still", False), ("moved", True)):
        if moved:
            when = image.stat().st_mtime + 5
            os.utime(image, (when, when))
        out = await call("cdexp_export", **on, paths=[name], purpose="a test", folder=folder, wait_seconds=60)
        assert out["job"]["status"] == "done" and out["export"]["files"] == 1, out
        assert (list(out)[1:3] == list(LEAD)) is moved and ("source_changed" in out) is moved
        assert _end(export_root / folder).get("source_changed") is (True if moved else None)
