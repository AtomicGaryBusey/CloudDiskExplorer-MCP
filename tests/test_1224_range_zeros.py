"""A raw range of zeros is said to be one, where it is hashed or exported alone."""

from __future__ import annotations

import hashlib
import json
import subprocess

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export

BLOCK = 16


@pytest.fixture
def ranges(monkeypatch):
    """_read_range over data given as the test's own, in blocks of BLOCK bytes."""
    async def read(data: bytes, spans=None):
        async def resumed(_disk, _volume, offset, length, *_a, **_kw):
            for at in range(offset, offset + length, 5):
                yield data[at:min(at + 5, offset + length)]
        monkeypatch.setattr(srv, "RANGE_BLOCK", BLOCK)
        monkeypatch.setattr(srv, "_raw_resumed", resumed)
        spans = spans or [(0, len(data))]
        return await srv._read_range("d", "", spans, len(data), 30, {"bytes": 0}, whole=len(spans) > 1)
    return read


@pytest.mark.parametrize("at", [None, 0, 20, 49])
async def test_only_a_range_of_nothing_but_zeros_is_one(ranges, at):
    data = bytearray(50)
    if at is not None:
        data[at] = 1
    out = await ranges(bytes(data))
    assert out["bytes"] == 50 and out["sha256"] == hashlib.sha256(data).hexdigest()
    assert (out.get("data_is"), out.get("data_is_note")) == (
        ("only_zeros", srv.RANGE_ZEROS_NOTE) if at is None else (None, None))


async def test_runs_are_looked_at_together(ranges):
    data = bytes(40) + b"x" + bytes(39)
    assert (await ranges(data, [(0, 20), (60, 20)]))["data_is"] == "only_zeros"
    assert "data_is" not in await ranges(data, [(0, 20), (30, 20)])


async def test_through_cdexp(call, tmp_path, cdexp_env):
    image = tmp_path / "zeros.img"
    image.write_bytes(b"data" * 1024 + bytes(1 << 16))
    subprocess.run([str(CDEXP), "add", "rangezeros", str(image)], env=cdexp_env, check=True, capture_output=True)
    one = await call("cdexp_hash_range", disk="rangezeros", offset=4096, length=1 << 16)
    assert one["data_is"] == "only_zeros" and one["sha256"] == hashlib.sha256(bytes(1 << 16)).hexdigest()
    assert "data_is" not in await call("cdexp_hash_range", disk="rangezeros", offset=4095, length=1 << 16)
    many = await call("cdexp_hash_ranges", disk="rangezeros", items=[
        {"offset": 0, "length": 512}, {"offset": 4096, "length": 512}, {"runs": "0+8;4096+8"}, {"runs": "4096+8;8192+8"}])
    assert many["items"][1]["sha256"] == hashlib.sha256(bytes(512)).hexdigest()
    assert not any(k.startswith("data_is") for item in many["items"] for k in item)
    assert many["only_zeros_items"] == [1, 3] and many["only_zeros_note"] == srv.RANGES_ZEROS_NOTE
    assert "these items" in srv.RANGES_ZEROS_NOTE
    data = await call("cdexp_hash_ranges", disk="rangezeros", items=[{"offset": 0, "length": 512}])
    assert "only_zeros_items" not in data and "only_zeros_note" not in data


async def test_an_exports_records_say_so(call, tmp_path, monkeypatch):
    root = tmp_path / "exports"
    root.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    # The hidden image is zeros up to its file system at 1 MiB.
    for folder, given, said in (("zeros", {"offset": "0", "length": 4096}, "only_zeros"),
                                ("runs", {"runs": "0+16;4096+16"}, "only_zeros"),
                                ("data", {"offset": "0x100000", "length": 4096}, None)):
        out = await call("cdexp_export_range", disk="hidden", folder=folder, purpose="test", **given)
        assert out.get("data_is") == said
        for log in (root / folder / export.LOG_NAME, root / export.PRIVATE / export.LOG_NAME):
            records = [json.loads(line) for line in log.read_text().splitlines()][-3:]
            assert [r["record"] for r in records] == ["export", "file", "end"]
            assert [r.get("data_is") for r in records] == [None, said, None] and "data_is_note" not in records[1]


@pytest.mark.parametrize("more, least", [({}, 81), ({"short": "x" * 3000}, 5)])  # longer than planned: the last is taken off
async def test_a_page_of_blank_items_stays_within_its_budget(call, monkeypatch, more, least):
    async def size(*_a, **_kw):
        return 1 << 40

    async def one(_disk, _volume, start, length, *_a, **_kw):
        return {"offset": start, "length": length, "size": 1 << 40, "bytes": length, "md5": "0" * 32, "sha1": "0" * 40,
                "sha256": "0" * 64, "data_is": "only_zeros", "data_is_note": srv.RANGE_ZEROS_NOTE, **more}

    async def none(*_a, **_kw):
        return None
    monkeypatch.setattr(srv, "_range_size", size)
    monkeypatch.setattr(srv, "_hash_one", one)
    monkeypatch.setattr(srv, "_image_unread", none)
    items = [{"offset": i << 30, "length": 4096, "label": f"{i:064d}"} for i in range(100)]
    out = await call("cdexp_hash_ranges", disk="d", items=items)
    n = len(out["items"])
    assert out["only_zeros_items"] == list(range(n)) and out["not_hashed"] == list(range(n, 100)) and n >= least
    assert len(json.dumps(out, indent=2).encode()) <= srv.PAGE_BUDGET
