"""The Codex review of 7254ac5: a controlled response loss against the real cdexp gui (synthetic data: cdexp's NTFS
fixture). The export request reaches cdexp, which starts the job and answers; the answer is then dropped as a read
timeout would drop it. It shows the premise the `unconfirmed` record rests on: the scheduled job outlives the lost
answer and writes into the folder. And the adapter records `unconfirmed` in the root's log only, never appending to
the folder's log by its path. It runs in every host's suite (a Windows and a POSIX host among them)."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
from test_export import export_root  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import client as client_module
from clouddiskexplorer_mcp import export


class _LoseExportAnswer(httpx.AsyncBaseTransport):
    """Sends every request to cdexp as usual; for the export POST, reads cdexp's whole answer and then drops it."""

    def __init__(self) -> None:
        self.real = httpx.AsyncHTTPTransport()
        self.answered: list[dict] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self.real.handle_async_request(request)
        if request.method == "POST" and request.url.path.endswith("/export"):
            body = await response.aread()
            self.answered.append(json.loads(body))  # what cdexp said: the job it started
            raise httpx.ReadTimeout("the answer was lost", request=request)
        return response

    async def aclose(self) -> None:
        await self.real.aclose()


async def test_a_lost_answer_leaves_a_running_export_recorded_as_unconfirmed(call, indexed_ntfs, export_root,
                                                                            monkeypatch):  # noqa: F811
    transport = _LoseExportAnswer()
    real_http = client_module._http

    def http(base: str) -> httpx.AsyncClient:
        made = real_http(base)
        return httpx.AsyncClient(base_url=base, timeout=made.timeout, transport=transport)
    monkeypatch.setattr(client_module, "_http", http)

    with pytest.raises(Exception, match="not known: it may be running") as raised:
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="the response-loss check", folder="lost")
    assert "nothing was written" not in str(raised.value)
    monkeypatch.setattr(client_module, "_http", real_http)

    # cdexp did start the job before its answer was lost, and the job runs on without the adapter.
    (answer,) = transport.answered
    job_id = answer["job"]["id"]
    deadline = time.monotonic() + 60
    while True:
        jobs, _ = await srv.client.get("jobs")
        (job,) = [j for j in jobs if str(j.get("id")) == str(job_id)]
        if job.get("status") not in ("running", "queued") or time.monotonic() > deadline:
            break
        await asyncio.sleep(0.2)
    folder = export_root / "lost"
    assert job["status"] == "done", job
    written = [p for p in folder.rglob("*") if p.is_file() and p.name != export.LOG_NAME]
    assert any(p.read_bytes() == b"file 201" for p in written), written  # the export wrote despite the lost answer

    # The adapter's account: unconfirmed in the root's log, nothing appended to the folder's log by its path.
    root_log = export_root / export.PRIVATE / export.LOG_NAME
    (asked, record) = [json.loads(line) for line in root_log.read_text().splitlines()]
    assert asked["record"] == "export_request" and record["record"] == "unconfirmed" and record["write_state"] == "unknown"
    assert record["export_may_be_running"] is True and record["reason"] == "timeout"
    assert "no_export_bytes_written" not in record
    assert (folder / export.LOG_NAME).read_bytes() == b""
