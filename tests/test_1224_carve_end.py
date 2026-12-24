"""How a carve ended is in the provenance logs (its request and its job were already)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export


@pytest.fixture
def carve(tmp_path, monkeypatch):
    """carve(jobs, ...): _follow_carve over these answers in turn (the last again and again); the two logs' records."""
    target, everything = tmp_path / "carve-1", tmp_path / "root.jsonl"
    target.mkdir()
    server = SimpleNamespace(running=True, generation=7, closing=False)
    looks: list[str] = []
    monkeypatch.setattr(srv, "EXPORT_POLL", 0)
    monkeypatch.setattr(srv.client, "server", server)

    def start(jobs, on_look=None):
        async def job(job_id):
            looks.append(job_id)
            if on_look:
                on_look(len(looks))
            answer = jobs[min(len(looks), len(jobs)) - 1]
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(srv, "_job", job)
        return srv._follow_carve("7-3", target, everything, srv._folder_identity(target))

    def records():
        read = [[json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
                for log in (target / export.LOG_NAME, everything)]
        return read
    return SimpleNamespace(start=start, records=records, looks=looks, server=server, target=target)


RUNNING = {"status": "running"}


@pytest.mark.parametrize("job, said", [
    ({"status": "done", "result": {"rows": 12}}, {"status": "done", "carved_files": 12}),
    ({"status": "done", "result": {"rows": 0}, "read_failures": 2}, {"status": "done", "carved_files": 0, "read_failures": 2}),
    ({"status": "done"}, {"status": "done"}),
    ({"status": "cancelled", "partial_rows": 3, "message": "/secret/path"}, {"status": "cancelled", "carved_files": 3}),
    ({"status": "error", "message": "/secret/path"}, {"status": "error"}),
    ({"status": "/secret/path"}, {"status": "unknown"})])
async def test_the_end_is_in_both_logs(carve, job, said):
    await carve.start([RUNNING, RUNNING, job])
    own, root = carve.records()
    assert own == root and len(own) == 1 and len(carve.looks) == 3
    end = own[0]
    assert end.pop("ended_at") and end == {"record": "end", "job": "7-3", "folder": str(carve.target), "files_checked": 0,
                                           "verified": 0, **said}


async def test_a_look_that_fails_is_not_the_end(carve, monkeypatch):
    monkeypatch.setattr(srv, "CARVE_LOOKS_LOST", 3)
    bad = RuntimeError("busy")
    await carve.start([bad, bad, RUNNING, bad, bad, {"status": "done", "result": {"rows": 1}}])
    assert carve.records()[0][0]["status"] == "done"


async def test_looks_that_go_on_failing_end_it_as_not_known(carve, monkeypatch):
    monkeypatch.setattr(srv, "CARVE_LOOKS_LOST", 3)
    await carve.start([RUNNING, RuntimeError("gone")])
    end, = carve.records()[1]
    assert (end["status"], end["reason"]) == ("unknown", "job_not_answered") and len(carve.looks) == 4


@pytest.mark.parametrize("change, status, reason", [
    ({"running": False}, "unknown", "cdexp_exited"), ({"generation": 8}, "unknown", "cdexp_exited"),
    ({"closing": True, "running": False}, "interrupted", "server_stopped")])
async def test_a_cdexp_that_is_gone_is_never_asked(carve, change, status, reason):
    await carve.start([RUNNING], on_look=lambda _n: vars(carve.server).update(change))
    end, = carve.records()[0]
    assert (end["status"], end["reason"]) == (status, reason) and len(carve.looks) == 1


async def test_a_stop_is_recorded(carve):
    task = asyncio.ensure_future(carve.start([RUNNING]))
    while not carve.looks:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(100):
        if carve.records()[1]:
            break
        await asyncio.sleep(0.01)
    end, = carve.records()[1]
    assert (end["status"], end["reason"]) == ("interrupted", "server_stopped")


async def test_a_folder_put_in_its_place_gets_no_record(carve):
    def swap(n):
        if n == 1:
            carve.target.rename(carve.target.with_name("moved"))
            carve.target.mkdir()
    await carve.start([{"status": "done", "result": {"rows": 1}}], on_look=swap)
    own, root = carve.records()
    assert own == [] and root[0]["folder_changed"] is True and root[0]["status"] == "done"
