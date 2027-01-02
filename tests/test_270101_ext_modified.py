"""ext-deleted's modified time: Linux sets it to the deletion's as it deletes a file (cdexp 23d9e4d2 gives the one from before, or none)."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_r1104 import _job

import clouddiskexplorer_mcp.server as srv

GONE, BEFORE = "2026-12-01T10:00:00.123456789Z", "2026-11-01T09:00:00.000000000Z"
ROW = {"inode": 12, "likely_name": "a.txt", "deleted": "2026-12-01T10:00:00.000000000Z", "changed": GONE, "modified": GONE}
UNKNOWN, DELETION = srv.EXT_MODIFIED_UNKNOWN_NOTE, srv.EXT_MODIFIED_DELETION_NOTE


@pytest.mark.parametrize("row, columns, note", [
    ({"modified": None, "modified_from": "not known: why"}, None, UNKNOWN), ({"modified": None, "modified_from": "x"}, ["inode", "modified"], UNKNOWN),
    ({"modified": None, "modified_from": "x"}, ["inode", "likely_name"], None), ({"modified": BEFORE, "modified_from": "the journal's copy"}, None, None),
    ({"modified_from": None}, None, None), ({"modified": None, "modified_from": None, "deleted": None}, None, None),
    ({}, None, DELETION), ({}, ["modified"], DELETION), ({}, ["inode"], None), ({"modified": BEFORE}, None, None),
    ({"deleted": None}, None, None), ({"modified": None, "changed": None}, None, None)])
async def test_a_page_says_what_its_modified_times_are(call, monkeypatch, row, columns, note):
    _job(monkeypatch, [{**ROW, **row}], "ext-deleted", ["ext-deleted"])
    out = await call("cdexp_job_results", job_id="1-1", **({"columns": columns} if columns else {}))
    assert out.get("modified_note") == note


async def test_another_kind_has_no_such_note(call, monkeypatch):
    _job(monkeypatch, [ROW], "xfs-deleted", ["xfs-deleted"])
    assert "modified_note" not in await call("cdexp_job_results", job_id="1-1")


def test_the_help_says_where_the_time_is_from_and_what_tells_two_files_apart():
    text = srv.ANALYSIS_HELP["ext-deleted"]
    assert all(word in text for word in ("modified_from", "file_key", "file_key_note", "file_copies", "journal_copies", "never \"not modified\""))


async def test_a_real_disk_from_linux(call, cdexp_env, tmp_path):
    fixture = CDEXP_SRC / "tests" / "fixtures" / "kernel-ext4-reused.img.xz"
    if not fixture.is_file():
        pytest.skip("this cdexp has no kernel-ext4-reused")
    image = tmp_path / "reused.img"
    image.write_bytes(lzma.decompress(fixture.read_bytes()))
    subprocess.run([str(CDEXP), "add", "extmod", str(image)], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk="extmod", volume="0", wait_seconds=60)
    ran = await call("cdexp_run_analysis", disk="extmod", volume="0", kind="ext-deleted", wait_seconds=60)
    page = await call("cdexp_job_results", job_id=ran["job"]["id"])
    gone = [r for r in page["rows"] if r["deleted"]]
    assert gone and all(r["modified"] != r["changed"] for r in gone)
    assert ("modified_note" in page) is any(r["modified"] is None for r in gone)
