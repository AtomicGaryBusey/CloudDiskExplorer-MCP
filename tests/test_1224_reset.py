"""A download cdexp ends with a reset (a file its archive ends inside) can lose bytes that came and were not read yet, all
of a small file's too: read again, as after a cut."""

from __future__ import annotations

import time

import pytest

import clouddiskexplorer_mcp.server as srv

SAID = "only 5 of its 9 bytes are here: the archive ends inside it"
CUT = {"X-Cdexp-Cut-Short": SAID}
RESET = srv.CdexpApiError(0, "read_failed", "the download was cut off (ReadError)")
ENDED = srv.CdexpApiError(422, "read_error", "cut short after 5 bytes")


def _downloads(monkeypatch, *answers):
    """Each download in turn: (headers, chunks, error or None); the offsets asked for."""
    left, asked = list(answers), []

    async def post(*_a, **_k):
        return {"ticket": "t"}

    async def chunks(_segments, _ticket, params=None, headers=None):
        asked.append((params or {}).get("offset"))
        told, data, error = left.pop(0)
        if headers is not None:
            headers.update(told)
        for chunk in data:
            yield chunk
        if error is not None:
            raise error

    async def declared(_feature):
        return True
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_declared", declared)
    return asked


async def _read(cut: dict, can: bool = True) -> bytes:
    async def resumable():
        return can
    return b"".join([c async for c in srv._download_resumed("d", "0", {}, "t", time.monotonic() + 60, cut, resumable)])


@pytest.mark.parametrize("first", [CUT, {}])  # the reset took the bytes, or the headers with them
async def test_a_cut_file_whose_bytes_a_reset_discarded_is_read_again(monkeypatch, first):
    asked = _downloads(monkeypatch, (first, [], RESET), (CUT, [b"abcde"], RESET), (CUT, [], ENDED))
    cut: dict = {}
    assert await _read(cut) == b"abcde"
    assert asked == [None, "0", "5"] and cut["said"] == SAID and cut["error"].code == srv.CUT_SHORT and cut["retries"] == 1


async def test_a_whole_files_failed_read_is_raised_as_before(monkeypatch):
    asked = _downloads(monkeypatch, ({"Content-Type": "x"}, [], RESET))
    with pytest.raises(srv.CdexpApiError, match="cut off"):
        await _read({})
    assert asked == [None]


@pytest.mark.parametrize("error, can", [(srv.CdexpApiError(0, "timeout", "no answer"), True), (RESET, False)])
async def test_another_error_or_no_range_is_raised_at_once(monkeypatch, error, can):
    asked = _downloads(monkeypatch, (CUT, [], error))
    with pytest.raises(srv.CdexpApiError):
        await _read({}, can)
    assert asked == [None]


async def test_where_no_byte_ever_comes_it_is_an_error_after_so_many_tries(monkeypatch):
    asked = _downloads(monkeypatch, *[(CUT, [], RESET)] * 50)
    with pytest.raises(srv.CdexpApiError, match="cut off"):
        await _read({})
    assert len(asked) == 1 + srv.RAW_RETRIES
