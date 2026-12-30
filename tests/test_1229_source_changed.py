"""cdexp 4ba7956a (feature source-reads): evidence that changed while it was examined is said first wherever a job is read, and flagged."""

from __future__ import annotations

import asyncio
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


# -- what runs no job (cdexp 245a6e63, feature disk-source-changed): asked of the disk itself -----------------------------

DISK_LEAD = {"source_changed": True, "source_changed_note": srv.DISK_CHANGED_NOTE}


@pytest.mark.parametrize("answer, said", [({"source_changed": True}, True), ({"source_changed": False}, False), ({"source_changed": None}, False),
                                          ({"source_changed": 1}, False), ({}, False), ([], False), (None, False), (RuntimeError("gone"), False)])
async def test_only_a_change_that_was_seen_is_said_of_a_disk(monkeypatch, answer, said):
    asked = []

    async def get(*segments, params=None):
        asked.append(segments)
        if isinstance(answer, Exception):
            raise answer
        return answer, {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features_seen", [])
    assert await srv._disk_changed("d") == {} and not asked  # an older cdexp is not asked
    monkeypatch.setattr(srv, "_features_seen", [srv.DISK_CHANGED_FEATURE])
    assert await srv._disk_changed("d") == (DISK_LEAD if said else {}) and asked == [("disks", "d", "source")]


@pytest.mark.parametrize("features, said", [([srv.DISK_CHANGED_FEATURE], True), ([], False), (None, False)])
async def test_cdexp_is_asked_what_it_declares_only_where_that_is_not_known(monkeypatch, features, said):
    asked = []

    async def get(*segments, params=None):
        asked.append(segments[-1])
        return {"features": features, "source_changed": True}, {}
    monkeypatch.setattr(srv.client, "get", get)
    for _ in range(2):
        assert await srv._disk_changed("d") == (DISK_LEAD if said else {})
    assert asked == (["info", "source", "source"] if said else ["info"] if features == [] else ["info", "info"])


@pytest.mark.parametrize("moved, fits", [(False, 100), (True, 99)])
async def test_a_full_page_of_hashes_gives_an_item_back_for_the_note(call, monkeypatch, moved, fits):
    async def changed(_disk):
        return DISK_LEAD if moved else {}
    monkeypatch.setattr(srv, "_disk_changed", changed)
    size = (await call("cdexp_hash_range", disk="floppy", offset=0, length=1))["size"]
    out = await call("cdexp_hash_ranges", disk="floppy", items=[{"offset": size - 100 + n, "length": 1, "label": "x" * 64} for n in range(100)])
    assert (len(out["items"]), out["next_index"], out["not_hashed"]) == ((100, None, []) if fits == 100 else (fits, fits, [fits]))
    assert srv._sent_bytes(out) <= srv.RANGES_ROOM and (out.get("stopped") == "page_budget") is moved and ("source_changed" in out) is moved


@pytest.mark.parametrize("moved", [True, False])
async def test_what_ended_a_page_of_hashes_is_still_said_beside_the_note(call, monkeypatch, moved):
    async def changed(_disk):
        return DISK_LEAD if moved else {}
    monkeypatch.setattr(srv, "_disk_changed", changed)
    asked = []

    async def one(*_a, **_k):
        asked.append(1)
        if len(asked) == 100:
            raise srv.CdexpApiError(500, next(iter(srv.FATAL)), "gone " * 400)
        return {"offset": 1474460, "length": 1, "bytes": 1, "md5": "0" * 32, "sha1": "0" * 40, "sha256": "0" * 64}
    monkeypatch.setattr(srv, "_hash_one", one)
    out = await call("cdexp_hash_ranges", disk="floppy", items=[{"offset": n, "length": 1, "label": "x" * 64} for n in range(100)])
    assert out["stopped"] == "error" and ("source_changed" in out) is moved and out["next_index"] == len(out["items"])
    assert (len(out["items"]) < 99) is moved  # without the note, nothing that was hashed is taken off


def test_a_batch_counts_its_lead_in_the_page():
    items = [{"path": f"/{n}", "bytes": 1, "sha256": "0" * 64} for n in range(2000)]
    out = srv._batch(items, [i["path"] for i in items], "not_hashed", lead=DISK_LEAD)
    assert list(out)[1:3] == list(LEAD) and 0 < len(out["items"]) < 2000 and srv._sent_bytes(out) <= srv.PAGE_BUDGET


async def test_every_call_that_reads_without_a_job_says_it(call, cdexp_env, tmp_path, export_root):  # noqa: F811
    if srv.DISK_CHANGED_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp does not say whether an open disk's source changed")
    image = tmp_path / "nojob.img"
    image.write_bytes(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "floppy-1440.img.gz").read_bytes()))
    subprocess.run([str(CDEXP), "add", "nojob", str(image)], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "nojob", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    found = (await call("cdexp_find", **on, pattern="*.*", limit=100))["entries"]
    name = next(e["path"] for e in found if e.get("size") and not e.get("deleted") and not e.get("is_dir"))
    for moved in (False, True):
        if moved:
            when = image.stat().st_mtime + 5
            os.utime(image, (when, when))
        outs = {
            "info": await call("cdexp_disk_info", disk="nojob"),
            "files": await call("cdexp_hash_files", **on, paths=[name]),
            "range": await call("cdexp_hash_range", **on, offset=0, length=512),
            "ranges": await call("cdexp_hash_ranges", **on, items=[{"offset": 0, "length": 512}]),
            "export": await call("cdexp_export_range", **on, offset=0, length=512, purpose="a test", folder=f"range-{moved}"),
            "ls": await call("cdexp_ls", **on, path="/"), "stat": await call("cdexp_stat", **on, path=name),
            "read": await call("cdexp_read_file", **on, path=name), "bytes": await call("cdexp_read_bytes", **on, offset=0, length=16),
            "search": await call("cdexp_find", **on, pattern="*"),
            "find": await call("cdexp_export_find", **on, search={"pattern": "*.*"}, purpose="a test", folder=f"find-{moved}")}
        for which, out in outs.items():
            assert ({k: v for k, v in out.items() if k in LEAD} == DISK_LEAD) is moved, (which, out)
            assert ("source_changed" in out) is moved, which
            assert not moved or [k for k in out if k not in ("_untrusted", "status")][:2] == list(LEAD), (which, list(out))
        for folder in (f"range-{moved}", f"find-{moved}"):
            records = [json.loads(line) for line in (export_root / folder / export.LOG_NAME).read_text().splitlines()]
            assert [r["record"] for r in records] == ["export", "file", "end"]
            assert [r.get("source_changed") for r in records[1:]] == [True if moved else None] * 2, folder
            assert "source_changed_note" not in records[-1]


async def test_a_range_export_that_failed_says_it_in_its_end_record(call, monkeypatch, export_root):  # noqa: F811
    async def changed(_disk):
        return DISK_LEAD

    async def fails(*_a, **_k):
        raise srv.ToolError("the read failed")
    monkeypatch.setattr(srv, "_disk_changed", changed)
    monkeypatch.setattr(srv, "_read_range", fails)
    with pytest.raises(Exception, match="the read failed"):
        await call("cdexp_export_range", disk="floppy", offset=0, length=512, purpose="a test", folder="failed")
    end = _end(export_root / "failed")
    assert end["status"] == "failed" and end["source_changed"] is True


async def test_every_tool_given_a_disk_says_it_or_is_named_as_one_that_does_not():
    given = {t.name for t in await srv.mcp.list_tools() if "disk" in t.input_schema["properties"]}
    assert srv.CHANGED_SAID_ELSEWHERE < given
    assert given - srv.CHANGED_SAID_ELSEWHERE == {
        "cdexp_ls", "cdexp_stat", "cdexp_find", "cdexp_read_file", "cdexp_read_bytes", "cdexp_read_files", "cdexp_file_types",
        "cdexp_search_file", "cdexp_search_bytes", "cdexp_search_files", "cdexp_timezone", "cdexp_volume_info", "cdexp_accounts",
        "cdexp_system", "cdexp_usb", "cdexp_network", "cdexp_registry", "cdexp_open_inner", "cdexp_triage", "cdexp_owner"}


async def test_the_disk_is_asked_once_by_the_outermost_call_and_never_twice(monkeypatch):
    asked = []

    async def changed(disk):
        asked.append(disk)
        return DISK_LEAD

    @srv.cdexp_errors
    async def cdexp_inner(disk):
        return {"_untrusted": srv.UNTRUSTED, "inner": disk}

    @srv.cdexp_errors
    async def cdexp_outer(disk=None, job_id=None):
        return await cdexp_inner(disk=disk or "x")

    @srv.cdexp_errors
    async def cdexp_zone(disk):
        return {"zone": None}

    @srv.cdexp_errors
    async def cdexp_text(disk):
        return "text"
    monkeypatch.setattr(srv, "_disk_changed", changed)
    assert list(await cdexp_outer(disk="d")) == ["_untrusted", *LEAD, "inner"] and asked == ["d"]
    assert "source_changed" not in await cdexp_outer(job_id="1-1") and "source_changed" not in await cdexp_zone(disk="d")
    assert await cdexp_text(disk="d") == "text" and asked == ["d"]


@pytest.mark.parametrize("known", [True, False])  # what cdexp declares: known, or asked for by this
async def test_a_cdexp_that_does_not_answer_holds_no_answer_back(monkeypatch, known):
    async def get(*_segments, params=None):
        await asyncio.Event().wait()
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features_seen", [srv.DISK_CHANGED_FEATURE] if known else None)
    monkeypatch.setattr(srv, "STALL_POLL_TIMEOUT", 0.05)
    async with asyncio.timeout(5):
        assert await srv._disk_changed("d") == {}
