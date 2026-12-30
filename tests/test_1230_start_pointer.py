"""Where a volume starts is a pointer: failing to read it never costs the result it goes with (2026-12-30)."""

from __future__ import annotations

import asyncio

import pytest

import clouddiskexplorer_mcp.server as srv

FAILS = ["refused", "cannot start", "silent"]


def _start(monkeypatch, fails):
    async def start(_disk, _volume):
        if fails == "refused":
            raise srv.CdexpApiError(502, "source", "no answer")
        if fails == "cannot start":
            raise srv.CdexpStartError("gone")
        if fails == "silent":
            await asyncio.sleep(20)
        return None if fails == "not listed" else 65536

    monkeypatch.setattr(srv, "_volume_start", start)
    monkeypatch.setattr(srv, "START_POINTER_TIMEOUT", 0.2)


def _pointer(out):
    return {k: v for k, v in out.items() if k.startswith("volume_disk_offset")}


def _expected(fails):
    return ({"volume_disk_offset_unknown": srv.START_UNKNOWN_NOTE} if fails in FAILS else
            {} if fails == "not listed" else {"volume_disk_offset": 65536})


@pytest.mark.parametrize("fails", [*FAILS, "not listed", "answers"])
@pytest.mark.parametrize("kind", ["ext-deleted", "fat-orphans"])
async def test_a_started_job_is_given(call, monkeypatch, kind, fails):
    async def post(*_segments, body=None):
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    async def features():
        return ["ext-deleted", "fat-orphans"]

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_features", features)
    _start(monkeypatch, fails)
    out = await call("cdexp_run_analysis", disk="nowhere", volume="0", kind=kind)
    assert out["job"]["id"].endswith("-1") and _pointer(out) == _expected(fails)


@pytest.mark.parametrize("fails", [*FAILS, "not listed", "answers"])
async def test_a_finished_search_and_a_finished_read_are_given(call, monkeypatch, fails):
    """The search had read its whole range, and lost its matches."""
    _start(monkeypatch, fails)
    found = await call("cdexp_search_bytes", disk="ntfs", volume="0", pattern="NTFS", length=512)
    assert found["matches"][0]["offset"] == 3 and found["bytes_scanned"] == 512 and _pointer(found) == _expected(fails)
    for read in ({"offset": "0", "length": 16}, {"runs": "0+8;16+8"}):
        out = await call("cdexp_read_bytes", disk="ntfs", volume="0", **read)
        assert out["read"] == 16 and out["hexdump"] and _pointer(out) == _expected(fails)


@pytest.mark.parametrize("fails", [*FAILS, "answers"])
async def test_decoded_directory_entries_are_given(call, monkeypatch, fails):
    _start(monkeypatch, fails)
    out = await call("cdexp_read_bytes", disk="fat", volume="0", offset="9728", length=512, decode="fat")
    assert out["read"] == 512 and "fat_entries" in out and _pointer(out) == _expected(fails)


async def test_a_fault_of_this_servers_own_is_not_hidden(monkeypatch):
    async def start(_disk, _volume):
        raise KeyError("a bug")

    monkeypatch.setattr(srv, "_volume_start", start)
    with pytest.raises(KeyError):
        await srv._start_pointer("any", "0")
