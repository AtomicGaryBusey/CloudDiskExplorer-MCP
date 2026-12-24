"""An exported file of nothing but zeros is said to be one, in the result and in the provenance log."""

from __future__ import annotations

import hashlib
import json
import subprocess

import pytest
from conftest import CDEXP, _archive

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export

SIZE = 3 << 20  # more than one piece of the re-hash
FILES = {"z/blank.bin": bytes(SIZE), "z/first.bin": b"x" + bytes(SIZE), "z/last.bin": bytes(SIZE) + b"x", "z/empty.bin": b"",
         "z/small.bin": bytes(7), "z/text.txt": b"some words\n"}


@pytest.fixture
def root(tmp_path, monkeypatch):
    base = tmp_path / "exports"
    base.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(base))
    return base.resolve()


async def test_only_the_files_of_zeros_are_said_to_be(call, root, tmp_path, cdexp_env):
    image = _archive(tmp_path / "zeros.tar", {k: (v, 1339009491) for k, v in FILES.items()})
    subprocess.run([str(CDEXP), "add", "exportzeros", str(image)], env=cdexp_env, check=True, capture_output=True)
    where = {"disk": "exportzeros", "volume": "0"}
    await call("cdexp_index_volume", **where, wait_seconds=60)
    out = await call("cdexp_export", **where, paths=["/z"], purpose="test", folder="all", wait_seconds=60)
    out = out.get("export", out)
    assert out["files"] == out["verified"] == len(FILES), out
    assert out["only_zeros_files"] == 2 and out["only_zeros_note"] == srv.EXPORT_ZEROS_NOTE
    assert {f["path"] for f in out["exported"] if f.get("data_is") == "only_zeros"} == {"/z/blank.bin", "/z/small.bin"}
    for log in (root / "all" / export.LOG_NAME, root / export.PRIVATE / export.LOG_NAME):
        files = [r for r in map(json.loads, log.read_text().splitlines()) if r["record"] == "file"]
        assert {r["source"]["path"]: r.get("data_is") for r in files} == {
            f"/{name}": "only_zeros" if name in ("z/blank.bin", "z/small.bin") else None for name in FILES}
        assert all(r["check"] == {"verified": True} for r in files)
    out = await call("cdexp_export", **where, paths=["/z/text.txt"], purpose="test", folder="one", wait_seconds=60)
    out = out.get("export", out)
    assert out["files"] == 1 and "only_zeros_files" not in out and "only_zeros_note" not in out


def test_a_copy_that_does_not_match_is_not_verified_whatever_it_holds(tmp_path):
    copy = tmp_path / "copy"
    copy.write_bytes(bytes(9))
    row = {"output": str(copy), "size": "9", **{k: getattr(hashlib, k)(bytes(9)).hexdigest() for k in ("md5", "sha1", "sha256")}}
    assert export.verify(row, tmp_path) == {"verified": True, "only_zeros": True}
    bad = export.verify({**row, "md5": "0" * 32}, tmp_path)
    assert bad["verified"] is False and bad["found"]["bytes"] == 9 and "only_zeros" not in bad
