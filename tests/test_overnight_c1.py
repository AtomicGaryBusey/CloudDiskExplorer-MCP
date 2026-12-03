"""Overnight item c1 (2026-12-03, cdexp 30413110, feature download-ea): cdexp_read_file and cdexp_search_file take
variant ea, one NTFS extended attribute's whole value named in stream (cdexp_stat shows the first 4 KiB of each)."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import server as srv


async def test_reads_a_whole_extended_attribute(call, indexed_meta, expected_meta):
    want = bytes.fromhex(expected_meta["ea"]["/ea.txt"]["PAYLOAD.BIN"])
    out = await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/ea.txt", variant="ea",
                     stream="PAYLOAD.BIN", encoding="hex", max_bytes=len(want) + 16)
    assert out["bytes"] == len(want) and out["truncated"] is False
    found = await call("cdexp_search_file", disk=indexed_meta, volume="0", path="/ea.txt", variant="ea",
                       stream="PAYLOAD.BIN", pattern="hidden in an extended attribute")
    assert found["matches"], found


async def test_ea_needs_a_name(call):
    with pytest.raises(Exception, match="give its name"):
        await call("cdexp_read_file", disk="meta", volume="0", path="/ea.txt", variant="ea")
    with pytest.raises(Exception, match="give its name"):
        await call("cdexp_search_file", disk="meta", volume="0", path="/ea.txt", variant="ea", pattern="x")


@pytest.mark.parametrize("tool", ["cdexp_read_file", "cdexp_search_file"])
async def test_ea_needs_a_cdexp_that_has_it(call, monkeypatch, tool):
    async def feats():
        return ["download-range"]

    posted = []

    async def post(*segments, body=None):
        posted.append(body)
        return {"ticket": "t"}

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "post", post)
    args = {"pattern": "x"} if tool == "cdexp_search_file" else {}
    with pytest.raises(Exception, match=srv.EA_FEATURE):
        await call(tool, disk="meta", volume="0", path="/ea.txt", variant="ea", stream="PAYLOAD.BIN", **args)
    assert not posted


def test_the_pointers_name_it():
    assert srv.EA_VALUES_NOTE.endswith("variant ea and the attribute's name in stream reads a whole value")
    assert "variant ea" in srv._describe(srv.CdexpApiError(404, "no_stream", "/a has no stream 'x'"))
    assert "variant ea" in srv.cdexp_stat.__doc__
