"""cdexp_list_disks where very many disks are saved: in pages."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize(("count", "pages"), [(0, 1), (3, 1), (900, None)])
async def test_every_disk_comes_once(call, monkeypatch, count, pages):
    async def get(*segments, params=None):
        return [{"name": f"disk{n}", "description": "a source " * 12, **({"transient": True} if n == 1 else {})} for n in range(count)], {}
    monkeypatch.setattr(srv.client, "get", get)
    names, offset, seen = [], 0, 0
    while offset is not None:
        out = await call("cdexp_list_disks", **({"offset": offset} if offset else {}))
        assert srv._sent_bytes(out) <= srv.PAGE_BUDGET and out.get("total", count) == count and ("total" in out) is (pages is None)
        names += [d["name"] for d in out["disks"]]
        offset, seen = out.get("next_offset"), seen + 1
    assert names == [f"disk{n}" for n in range(count)] and (seen == pages if pages else seen > 2)
    if count:
        with pytest.raises(Exception, match=f"offset {count} is past the end: {count} disks"):
            await call("cdexp_list_disks", offset=count)


async def test_a_very_long_source_does_not_stop_the_list(call, monkeypatch):
    async def get(*segments, params=None):
        return [{"name": "a", "description": "x" * 60_000}, {"name": "b", "description": "y"}], {}
    monkeypatch.setattr(srv.client, "get", get)
    first = await call("cdexp_list_disks")
    assert [d["name"] for d in first["disks"]] == ["a"] and first["next_offset"] == 1
    assert [d["name"] for d in (await call("cdexp_list_disks", offset=1))["disks"]] == ["b"]
