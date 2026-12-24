"""A raw range of zeros is said to be one, where it is hashed or exported alone."""

from __future__ import annotations

import hashlib

import pytest

import clouddiskexplorer_mcp.server as srv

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
    import subprocess

    from conftest import CDEXP
    image = tmp_path / "zeros.img"
    image.write_bytes(b"data" * 1024 + bytes(1 << 16))
    subprocess.run([str(CDEXP), "add", "rangezeros", str(image)], env=cdexp_env, check=True, capture_output=True)
    one = await call("cdexp_hash_range", disk="rangezeros", offset=4096, length=1 << 16)
    assert one["data_is"] == "only_zeros" and one["sha256"] == hashlib.sha256(bytes(1 << 16)).hexdigest()
    assert "data_is" not in await call("cdexp_hash_range", disk="rangezeros", offset=4095, length=1 << 16)
    many = await call("cdexp_hash_ranges", disk="rangezeros", items=[{"offset": 4096, "length": 512}])
    assert many["items"][0]["sha256"] == hashlib.sha256(bytes(512)).hexdigest() and "data_is" not in many["items"][0]
