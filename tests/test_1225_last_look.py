"""An export or a carve whose cdexp exits: the files that its manifest listed by then are checked and logged all the same."""

from __future__ import annotations

import hashlib
import json

import pytest
from test_1224_carve_check import COLUMNS, _carved
from test_1224_carve_end import RUNNING, carve  # noqa: F401 - the fixture
from test_export import export_root  # noqa: F401

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export


@pytest.fixture
def followed(tmp_path, monkeypatch):
    log = tmp_path / "log.jsonl"
    log.touch()
    asked = []

    async def entry(*_a):
        asked.append(1)
        return {"metadata": {}}
    monkeypatch.setattr(srv, "_entry_for", entry)
    monkeypatch.setattr(srv, "EXPORT_POLL", 0)

    async def follow(looks, identity=None):
        steps = iter(looks)

        async def job(_id):
            step = next(steps)
            step[0]()
            if isinstance(step[1], Exception):
                raise step[1]
            return step[1]
        monkeypatch.setattr(srv, "_job", job)
        out = await srv._follow_export("1-1", "d", "0", tmp_path, [log], {"record": "export"}, identity)
        return out, [json.loads(line) for line in log.read_text().splitlines()], asked
    return follow


async def test_files_copied_since_the_last_look_are_logged(followed, tmp_path):
    out, log, asked = await followed([
        (lambda: _carved(tmp_path, {"a": b"aa"}), RUNNING),
        (lambda: _carved(tmp_path, {"b": b"bb", "c": b"cc"}, wrong=["c"]), srv._job_lost("1-1"))])
    assert [r["record"] for r in log] == ["export", "file", "file", "file", "end"] and len(asked) == 1
    assert [r["check"]["verified"] for r in log[1:4]] == [True, True, False]
    assert log[2]["hashes"]["sha256"] == hashlib.sha256(b"bb").hexdigest()
    assert log[2]["metadata"] is None and log[2]["metadata_error"] == srv.METADATA_NOT_ASKED and "metadata_error" not in log[1]
    assert log[4]["files"] == out["files"] == 3 and log[4]["verified"] == out["verified"] == 2
    assert log[4]["status"] == out["status"] == "provenance_error"
    assert log[4]["message"] == out["message"] == srv.EXPORT_LOST.format(error="ToolError")


async def test_a_cdexp_that_cannot_start_again_is_the_same(followed, tmp_path):
    out, log, _ = await followed([(lambda: _carved(tmp_path, {"a": b"aa"}), srv.CdexpStartError("no"))])
    assert out["files"] == 1 and "CdexpStartError" in out["message"] and "is in this log" in log[-1]["message"]


async def test_a_manifest_that_is_not_cdexps_is_not_read_again(followed, tmp_path, monkeypatch):
    reads, read = [], export.Manifest.new_rows
    monkeypatch.setattr(export.Manifest, "new_rows", lambda self: reads.append(1) or read(self))

    def forged():
        (tmp_path / export.MANIFEST_NAME).write_text("a,b\n1,2\n")
    out, _, _ = await followed([(forged, RUNNING)])
    assert out["status"] == "provenance_error" and "later files may be missing" in out["message"] and len(reads) == 1


async def test_a_last_look_that_fails_does_not_claim_the_files(followed, tmp_path):
    out, log, _ = await followed([
        (lambda: (tmp_path / export.MANIFEST_NAME).write_text("a,b\n1,2\n"), srv._job_lost("1-1"))])
    assert out["files"] == 0 and "later files may be missing" in log[-1]["message"]


async def test_a_folder_put_in_its_place_is_not_read(followed, tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "_folder_identity", lambda _t: (2, 2))
    out, log, _ = await followed([(lambda: _carved(tmp_path, {"a": b"aa"}), srv._job_lost("1-1"))], identity=(1, 1))
    assert out["status"] == "custody_unproven" and [r["record"] for r in log] == ["export", "end"]


async def test_the_same_folder_is_read(followed, tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "_folder_identity", lambda _t: (1, 1))
    out, _, _ = await followed([(lambda: _carved(tmp_path, {"a": b"aa"}), srv._job_lost("1-1"))], identity=(1, 1))
    assert out["files"] == 1 and out["status"] == "provenance_error"


async def test_a_server_that_stops_takes_no_last_look(followed, tmp_path, monkeypatch):
    monkeypatch.setattr(srv.client.server, "closing", True, raising=False)
    out, log, _ = await followed([(lambda: _carved(tmp_path, {"a": b"aa"}), srv._job_lost("1-1"))])
    assert out["message"] == srv.EXPORT_INTERRUPTED and out["files"] == 0


@pytest.mark.parametrize("gone, reason", [(True, "cdexp_exited"), (False, "job_not_answered")])
async def test_files_carved_since_the_last_look_are_logged(carve, monkeypatch, gone, reason):  # noqa: F811
    monkeypatch.setattr(srv, "CARVE_LOOKS_LOST", 2)
    real, polls = srv.asyncio.sleep, []

    async def poll(seconds):  # the second wait: more files, then no cdexp
        polls.append(1)
        if len(polls) == 2:
            _carved(carve.target, {"b.jpg": b"bb"})
            carve.server.running = not gone
        await real(0)
    monkeypatch.setattr(srv.asyncio, "sleep", poll)
    said = await carve.start([RUNNING, RuntimeError("busy")],
                             on_look=lambda n: _carved(carve.target, {"a.jpg": b"aa"}) if n == 1 else None)
    own, root = carve.records()
    assert own == root and [r.get("name") for r in own] == ["carved:a.jpg", "carved:b.jpg", None]
    assert (own[-1]["reason"], own[-1]["files_checked"], own[-1]["verified"]) == (reason, 2, 2)
    assert said["carve_check"]["files_checked"] == 2


def test_the_made_manifest_has_the_columns_needed():
    assert not [c for c in export.MANIFEST_NEEDS if c not in COLUMNS]


async def test_a_real_cdexp_killed_before_the_first_look(call, indexed_ntfs, export_root, monkeypatch):  # noqa: F811
    real, killed = srv._job, []

    async def job(job_id):
        if not killed:
            for _ in range(600):
                if (await real(job_id))["status"] != "running":
                    break
                await srv.asyncio.sleep(0.05)
            killed.append(srv.client.server._proc)
            killed[0].kill()
            killed[0].wait()
        return await real(job_id)
    monkeypatch.setattr(srv, "_job", job)
    started = await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt", "/big/renamed-202.txt"],
                         purpose="the last look", folder="killed")
    task = srv._exports[started["job"]["id"]]
    out = await srv.asyncio.wait_for(task, 60)
    assert killed and (out["status"], out["files"], out["verified"]) == ("provenance_error", 2, 2), out
    log = [json.loads(line) for line in (export_root / "killed" / export.LOG_NAME).read_text().splitlines()]
    assert [r["record"] for r in log][-3:] == ["file", "file", "end"] and log[-1]["files"] == 2
    assert (export_root / "killed" / export.MANIFEST_NAME).is_file()
