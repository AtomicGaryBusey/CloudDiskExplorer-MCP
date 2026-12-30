"""cdexp_search_bytes' and cdexp_owner's `recovered` take a finished ext-deleted job (2026-12-30)."""

from __future__ import annotations

import asyncio
import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

PLACE = {"id": "1-1", "number": "1", "analysis": "ext-deleted", "volume": "0", "base": None}
FREE = "recoverable: the journal gives its blocks and none is in use now (they may still have been overwritten while free)"


def _row(at, recovery=FREE, **more):
    """As cdexp gives one: the inode's own size cleared, the runs' in earlier_size."""
    return {"inode": 12, "kind": "file", "size": 0, "earlier_size": 100, "likely_name": "a.txt", "parent_dir": "/d", "recovery": recovery,
            "data_runs": f"{at}+60;{at + 500}+40", "earlier_file": None, "unread_bytes": None, **more}


async def _placed(monkeypatch, rows, offsets):
    async def get(*_segments, **_kw):
        return {"rows": rows, "total": len(rows)}, {}
    monkeypatch.setattr(srv.client, "get", get)
    matches = [{"offset": at} for at in offsets]
    return await srv._recovered_in(dict(PLACE), matches, 10 ** 6), matches


async def test_a_match_is_placed_in_a_deleted_ext_file(monkeypatch):
    out, matches = await _placed(monkeypatch, [_row(1000)], [1005, 1070, 1507])
    assert matches[0]["recovered"] == [{"row": 0, "path": "/d/a.txt", "kind": "file", "offset_in_file": 5, "inode": 12,
                                        "recovery": "recoverable"}]
    assert matches[1]["recovered"] == []  # between the two runs
    assert matches[2]["recovered"][0]["offset_in_file"] == 67
    assert out["assumption"] == srv.RECOVERED_ASSUMPTIONS["ext-deleted"]
    assert out["matches_by_file"] == [{"row": 0, "path": "/d/a.txt", "matches": 2, "inode": 12, "recovery": "recoverable"}]
    assert not {"offset_in_file_note", "reused_note", "rows_without_runs", "rows_without_data"} & out.keys()


OLDER = "an older state of the file: the last one (by sequence 9) had 200 bytes and its data is lost; the older one is "


@pytest.mark.parametrize("recovery, word", [
    (FREE, "recoverable"),
    ("overwritten: 2 of 2 blocks held other data since, though none is in use now (another file's, by sequence 9)", "overwritten"),
    ("free now, but used again later in the journal (as metadata: a folder's, by sequence 9): 1 of 2 blocks", "used_again"),
    ("partly reallocated: 1 of 2 blocks are in use now", "in_use_now"),
    ("reallocated: all 2 blocks are in use now", "in_use_now"),
    ("not known to be the file's blocks: the journal gives them and none is in use now", "blocks_unsure"),
    (FREE + "; 2 of its blocks are named by another deleted inode too (inode 9), and nothing here tells which", "blocks_unsure"),
    ("only zeros: its blocks were discarded", "only_zeros"),
    ("inline data: held in the journal's copy of the inode (sequence 9)", "in_inode"),
    ("900 blocks: only the first 5 checked against the block bitmap", "not_told"),
    (None, "not_told"),
])
@pytest.mark.parametrize("older", [False, True])
async def test_a_match_carries_the_rows_word_for_whose_the_blocks_are(monkeypatch, recovery, word, older):
    if older and recovery is None:
        pytest.skip("an older state always says of what")
    out, matches = await _placed(monkeypatch, [_row(0, OLDER + recovery if older else recovery)], [5])
    found = matches[0]["recovered"][0]
    assert found["recovery"] == word and found.get("older_state") is (True if older else None)
    assert out["matches_by_file"][0]["recovery"] == word
    assert word in srv.RECOVERED_ASSUMPTIONS["ext-deleted"]


async def test_a_name_or_a_folder_that_is_not_known_is_not_made_up(monkeypatch):
    rows = [_row(0, likely_name=None, earlier_name="older.txt"), _row(1000, parent_dir=None), _row(2000, parent_dir="/"),
            _row(3000, earlier_file="an earlier file of inode 12 (generation 4)")]
    _, matches = await _placed(monkeypatch, rows, [1, 1001, 2001, 3001])
    assert [m["recovered"][0]["path"] for m in matches] == ["/d/(inode 12)", "(folder unknown)/a.txt", "/a.txt", "/d/a.txt"]
    assert [m["recovered"][0].get("earlier_file") for m in matches] == [None, None, None, True]


async def test_an_inode_with_no_runs_is_counted_as_that_and_not_as_an_empty_file(monkeypatch):
    rows = [_row(0), _row(0, data_runs=None), _row(0, kind="directory", data_runs=None), _row(0, data_runs="5+x")]
    out, _ = await _placed(monkeypatch, rows, [5])
    assert (out["rows_without_runs"], out["rows_without_runs_note"]) == (3, srv.EXT_NO_RUNS_NOTE)
    assert "rows_without_data" not in out and "directories_not_placed" not in out


async def test_unread_sectors_are_said_of_an_ext_row_too(monkeypatch):
    out, matches = await _placed(monkeypatch, [_row(0, unread_bytes=512)], [5])
    assert matches[0]["recovered"][0]["unread_bytes"] == 512 and out["unread_bytes_note"] == srv.RECOVERED_UNREAD_NOTE


def test_the_kinds_are_named_where_a_job_is_asked_for():
    assert "ext-deleted" in srv.RECOVERED_HINT_NOTE
    assert srv.NOT_RECOVERED_KINDS == {"fat-orphans", "udf-history", "ext-deleted", "f2fs-deleted", "reiserfs-deleted"}


async def test_real_text_of_another_file_in_a_deleted_ones_blocks_is_called_overwritten(call, cdexp_env, tmp_path):
    fixture = CDEXP_SRC / "tests" / "fixtures" / "kernel-ext4-reused.img.xz"
    if not fixture.is_file():
        pytest.skip("this cdexp has no kernel-ext4-reused")
    image = tmp_path / "reused.img"
    image.write_bytes(lzma.decompress(fixture.read_bytes()))
    subprocess.run([str(CDEXP), "add", "extreused", str(image)], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk="extreused", volume="0", wait_seconds=60)
    ran = await call("cdexp_run_analysis", disk="extreused", volume="0", kind="ext-deleted", wait_seconds=60)
    job = ran["job"]["id"]
    rows = (await call("cdexp_job_results", job_id=job))["rows"]
    lost = next(r for r in rows if r["likely_name"] == "lost.bin")
    start, length = map(int, lost["data_runs"].split("+"))
    search = {"disk": "extreused", "volume": "0", "pattern": "taker", "start": start, "length": length, "max_matches": 3}
    assert (await call("cdexp_search_bytes", **search))["recovered_job"] == job  # offered, as the other kinds' are
    out = await call("cdexp_search_bytes", **search, recovered=job)
    first = out["matches"][0]
    held = [r for r in first["recovered"] if r["path"] == "/kept/lost.bin"]
    assert held and held[0]["offset_in_file"] == first["offset"] - start and held[0]["recovery"] == "overwritten"
    owner = await call("cdexp_owner", disk="extreused", volume="0", offsets=[start + 7], recovered=job)
    assert any(r["path"] == "/kept/lost.bin" and r["offset_in_file"] == 7 and r["recovery"] == "overwritten"
               for r in owner["rows"][0]["recovered"])


@pytest.mark.parametrize("fails", ["refused", "cannot start", "silent", "answers"])
@pytest.mark.parametrize("kind", ["ext-deleted", "fat-orphans"])
async def test_a_started_job_is_given_where_its_volumes_start_cannot_be_read(call, monkeypatch, kind, fails):
    """The start is a pointer, asked for after the job began: its failure had failed the call, and the job's ID was lost."""
    async def post(*_segments, body=None):
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    async def start(_disk, _volume):
        if fails == "refused":
            raise srv.CdexpApiError(502, "source", "no answer")
        if fails == "cannot start":
            raise srv.CdexpStartError("gone")
        if fails == "silent":
            await asyncio.sleep(60)
        return 65536

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_volume_start", start)
    monkeypatch.setattr(srv, "STALL_POLL_TIMEOUT", 0.2)

    async def features():
        return ["ext-deleted", "fat-orphans"]

    monkeypatch.setattr(srv, "_features", features)
    out = await call("cdexp_run_analysis", disk="nowhere", volume="0", kind=kind)
    assert out["job"]["id"].endswith("-1") and out.get("volume_disk_offset") == (65536 if fails == "answers" else None)
