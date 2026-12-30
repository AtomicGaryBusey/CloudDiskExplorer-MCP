"""cdexp's batch 3 adopted (ZGX, 2026-12-23): ext-deleted rows whose data is not the deleted file's."""

from __future__ import annotations

import csv
import io
import lzma
import subprocess

import pytest
from conftest import CDEXP, FIXTURES

import clouddiskexplorer_mcp.server as srv

OVER = ("overwritten: 3 of 3 blocks held other data since, though none is in use now (inode 14's, by sequence 37, "
        "committed 2026-12-23T00:00:00Z)")
ZEROS = ("only zeros: its blocks were discarded (TRIM) or never written, or the file held zeros; recoverable: the "
         "journal gives its blocks and none is in use now (they may still have been overwritten while free)")
OLDER = "an older state of the file: a later copy of its inode (sequence 9) gives 10 bytes and its data is lost; " \
        "the older one is "
GIVEN = ("overwritten: 150 of 150 blocks held other data since, though none is in use now (another file's, as the journal's block "
         "bitmaps show, by sequence 9, committed 2026-12-29T00:00:00Z)")  # cdexp 259a1160
UNSURE = ("not known to be the file's blocks: its list of blocks can be another file's by now (block 9 of it was given to another file "
          "since, as the journal's block bitmaps show); ")
CONTESTED = "; 2 of its blocks are named by another deleted inode too (14), and nothing here tells which file had them last"
UNKNOWN = "not known to be the file's blocks: the journal gives them and none is in use now (they may still have been overwritten)"
FINE = "recoverable: the journal gives its blocks and none is in use now"


@pytest.mark.parametrize("text, what", [
    (OVER, "overwritten"), (GIVEN, "overwritten"), (OLDER + GIVEN, "overwritten"), (UNSURE + OVER, "blocks_unsure"),
    (UNSURE + FINE, "blocks_unsure"), (OLDER + UNSURE + FINE, "blocks_unsure"),
    (UNKNOWN + CONTESTED, "blocks_unsure"), (FINE + CONTESTED, "blocks_unsure"), (OLDER + FINE + CONTESTED, "blocks_unsure"),
    ("partly reallocated: 1 of 3 blocks are in use now" + CONTESTED, "blocks_unsure"),
    (OVER + CONTESTED, "overwritten"), (ZEROS + CONTESTED, "only_zeros"), (ZEROS, "only_zeros"), (OLDER + OVER, "overwritten"), (OLDER + FINE, None), (FINE, None),
    ("partly reallocated: 1 of 3 blocks are in use now", None), (None, None)])
def test_a_rows_data_is_read_from_recoverys_first_words(text, what):
    assert srv._other_data({"recovery": text}) == what


async def test_the_rows_are_counted_and_the_pages_places_given():
    rows = [{"recovery": FINE}, {"recovery": OVER}, {"recovery": ZEROS}, {"recovery": OVER}]
    counts = await srv._row_counts("adopt3-1", "ext-deleted", rows, len(rows))
    assert counts["overwritten_rows"] == 2 and counts["only_zeros_rows"] == 1
    assert "never report that" in counts["overwritten_rows_note"]
    assert "not recovered" in counts["only_zeros_rows_note"]
    shown = srv._ext_data_shown("ext-deleted", rows)
    assert shown["overwritten_shown"] == [1, 3] and shown["only_zeros_shown"] == [2]
    unsure = [*rows, {"recovery": UNSURE + OVER}]
    counts = await srv._row_counts("adopt3-2", "ext-deleted", unsure, len(unsure))
    assert counts["blocks_unsure_rows"] == 1 and counts["overwritten_rows"] == 2
    assert counts["blocks_unsure_rows_note"] == srv.EXT_UNSURE_NOTE and "blocks_unsure_shown" not in shown
    more = srv._ext_data_shown("ext-deleted", unsure)
    assert more["blocks_unsure_shown"] == [4] and more["overwritten_shown"] == [1, 3]
    assert more["blocks_unsure_shown_note"] == srv.EXT_UNSURE_SHOWN_NOTE
    assert srv._ext_data_shown("mail", rows) == {} and srv._ext_data_shown("ext-deleted", rows[:1]) == {}


async def test_a_results_page_says_which_rows_are_of_other_data(call, monkeypatch):
    rows = [{"inode": 1, "recovery": FINE, "sha256": "a" * 64}, {"inode": 2, "recovery": OVER, "sha256": "b" * 64}]

    async def get(*segments, **_kw):
        if segments[-1] == "result":
            return {"analysis": "ext-deleted", "columns": [{"key": k, "label": k}
                                                           for k in ("inode", "recovery", "sha256")],
                    "rows": rows, "total": 2, "summary": {}}, {}
        if segments == ("jobs",):
            return [], {}
        return {"id": "3", "kind": "analysis", "analysis": "ext-deleted", "status": "done", "disk": "d",
                "volume": "1"}, {}

    async def number(job_id):
        return "3"
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_job_in", number)
    page = await call("cdexp_job_results", job_id="adopt3-page", columns=["sha256"])
    assert page["columns_added"] == ["recovery"]
    assert page["overwritten_shown"] == [1] and "not the deleted file's" in page["overwritten_shown_note"]


async def test_the_help_says_what_each_recovery_begins_with(call):
    out = await call("cdexp_analysis_help", kind="ext-deleted")
    text = out["help"] + out.get("more", "")
    for words in ('"overwritten:"', '"an older state of the file:"', '"only zeros"', "ext-deleted-overwritten",
                  '"overwritten" or "only zeros"', '"not known to be the file\'s blocks:"'):
        assert words in text, words


def test_cdexps_own_rows_are_told(tmp_path, cdexp_env):
    """cdexp's words, not this file's copy of them: its own image of reused inodes and blocks."""
    source = FIXTURES / "kernel-ext4-reused.img.xz"
    if not source.is_file():
        pytest.skip("this cdexp has no kernel-ext4-reused fixture")
    image = tmp_path / "reused.img"
    image.write_bytes(lzma.decompress(source.read_bytes()))
    done = subprocess.run([str(CDEXP), "ext-deleted", str(image), "--format", "csv"], env=cdexp_env, text=True,
                          capture_output=True, timeout=300, check=True)
    rows = list(csv.DictReader(io.StringIO(done.stdout[done.stdout.index("inode,"):])))
    other = [r for r in rows if srv._other_data(r) == "overwritten"]
    assert other and any(r["data_runs"] for r in other)
    # cdexp a5077c8c gave a hash with such rows, of another file's data; since 767c7023 it gives none


async def test_a_match_on_other_data_or_zeros_is_not_the_same_file(call, monkeypatch):
    results = {"1": [{"path": "/a", "sha256": "a" * 64, "recovery": FINE}, {"path": "/b", "sha256": "b" * 64, "recovery": OVER},
                     {"path": "/z", "sha256": "c" * 64, "recovery": ZEROS}],
               "2": [{"path": "/2a", "sha256": "a" * 64}, {"path": "/2b", "sha256": "b" * 64}, {"path": "/2z", "sha256": "c" * 64}]}

    async def get(*segments, **_kw):
        rows = results[segments[1]]
        return {"analysis": "ext-deleted", "rows": rows, "total": len(rows)}, {}

    async def number(job_id):
        return job_id
    noted = []
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_job_in", number)
    monkeypatch.setattr(srv, "_note_hashes_across", lambda jobs, n: noted.append(n))
    out = await call("cdexp_match_hashes", job_ids=["1", "2"])
    groups = {g["sha256"][0]: g for g in out["groups"]}
    assert out["groups_total"] == 3 and out["groups_across_jobs"] == 1 and noted == [1]
    assert out["groups_with_other_data"] == 2 and out["other_data_note"] == srv.OTHER_DATA_HASH_NOTE
    assert [r.get("data_is") for r in groups["b"]["rows"]] == ["overwritten", None] and groups["b"]["other_data_rows"] == 1
    assert [r.get("data_is") for r in groups["c"]["rows"]] == ["only_zeros", None]
    assert "other_data_rows" not in groups["a"] and not any("data_is" in r for r in groups["a"]["rows"])
    results["1"][1]["recovery"] = FINE + CONTESTED  # cdexp before f9bb54f9: a hash of what can be another file's
    out = await call("cdexp_match_hashes", job_ids=["1", "2"])
    unsure = next(g for g in out["groups"] if g["sha256"][0] == "b")
    assert unsure["rows"][0]["data_is"] == "blocks_unsure" and out["groups_across_jobs"] == 1
    assert "blocks_unsure (from it too)" in out["other_data_note"]
    results["1"] = results["1"][:1]
    out = await call("cdexp_match_hashes", job_ids=["1", "2"])
    assert "groups_with_other_data" not in out and "other_data_note" not in out


async def test_blocks_that_were_given_to_another_file_since_are_told_on_a_real_volume(call, cdexp_env, tmp_path):
    """cdexp 259a1160: f60's blocks are free now, and only the journal's copies of the block bitmap show the file between."""
    source = FIXTURES / "ext4-given-again.img.xz"
    if not source.is_file():
        pytest.skip("this cdexp has no ext4-given-again fixture")
    image = tmp_path / "given.img"
    image.write_bytes(lzma.decompress(source.read_bytes()))
    subprocess.run([str(CDEXP), "add", "given", str(image)], env=cdexp_env, check=True, capture_output=True)
    disk = await call("cdexp_disk_info", disk="given")
    label = disk["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="given", volume=label, wait_seconds=60)
    out = await call("cdexp_run_analysis", disk="given", volume=label, kind="ext-deleted", wait_seconds=60)
    page = await call("cdexp_job_results", job_id=out["job"]["id"], limit=200)
    f60 = next(i for i, r in enumerate(page["rows"]) if r["likely_name"] == "f60")
    assert f60 in page["overwritten_shown"] and not page["rows"][f60].get("sha256"), page["rows"][f60]
    fine = [i for i, r in enumerate(page["rows"]) if str(r["recovery"]).startswith("recoverable")]
    assert fine and not set(fine) & {*page["overwritten_shown"], *page.get("blocks_unsure_shown", [])}
    assert {**out, **out["job"]}["overwritten_rows"] == len(page["overwritten_shown"])


XFS_UNSURE = ("not known to be the file's blocks: they are free now, and inode 77, a file deleted at a time not known, names some of them too")


@pytest.mark.parametrize("kind, column, unsure, fine", [
    ("xfs-deleted", "blocks_state", XFS_UNSURE, "free now (they may still have been overwritten while free)"),
    ("xfs-deleted", "blocks_state", "not known to be the file's blocks: they are free now, and were not compared with those that other "
                                    "deleted files name (too many)", "not read"),
    ("reiserfs-deleted", "reused_by", "not known: too many blocks to compare with those of the others", "the file system's own tree"),
    ("reiserfs-deleted", "reused_by", "not known: too many blocks to compare with those of the others; known: the file system's own tree", None)])
async def test_the_other_kinds_rows_whose_blocks_are_not_known_to_be_the_files(kind, column, unsure, fine):
    """The words agreed with cdexp's session on 2026-12-29, each in its kind's own column."""
    rows = [{column: fine}, {column: unsure}, {column: unsure}]
    counts = await srv._row_counts(f"adopt3-{kind}-{fine}-{len(unsure)}", kind, rows, len(rows))
    assert counts["blocks_unsure_rows"] == 2 and counts["blocks_unsure_rows_note"] == srv.EXT_UNSURE_NOTE
    assert "only_zeros_rows" not in counts
    assert srv._ext_data_shown(kind, rows)["blocks_unsure_shown"] == [1, 2]
    assert srv._ext_data_shown(kind, rows[:1]) == {}


def test_zeros_are_said_before_a_doubt_in_another_kinds_row():
    row = {"blocks_state": XFS_UNSURE, "note": "only zeros: its blocks were discarded (TRIM) or never written"}
    assert srv._other_data(row) == "only_zeros" and srv._other_data(None) is None


UNLOGGED = ("the log does not hold its list of extents: this one is as last written in the inode, which may be older than the file's end, "
            "or an earlier file's with this inode number")


async def test_a_hash_of_extents_that_the_log_does_not_hold_is_marked():
    free, logged = "free now (they may still have been overwritten while free)", "the extents are the log's last list for it"
    rows = [{"blocks_state": free, "blocks_sha256": "a" * 64, "note": logged},
            {"blocks_state": free, "blocks_sha256": "b" * 64, "note": UNLOGGED},
            {"blocks_state": free, "blocks_sha256": None, "note": UNLOGGED},           # no hash to be wrong
            {"blocks_state": XFS_UNSURE, "blocks_sha256": None, "note": UNLOGGED},
            {"blocks_state": free, "blocks_sha256": "c" * 64, "note": "a word before; " + UNLOGGED + "; one after"},
            {"blocks_state": free, "blocks_sha256": "d" * 64, "note": UNLOGGED + "; only zeros: its blocks were discarded"}]
    counts = await srv._row_counts("adopt3-unlogged", "xfs-deleted", rows, len(rows))
    assert (counts["extents_unlogged_rows"], counts["blocks_unsure_rows"], counts["only_zeros_rows"]) == (2, 1, 1)
    assert counts["extents_unlogged_rows_note"] == srv.XFS_UNLOGGED_NOTE
    for note in (srv.XFS_UNLOGGED_NOTE, srv.XFS_UNLOGGED_SHOWN_NOTE):  # both halves, as agreed with cdexp's session
        assert "bytes are there, not that they were this" in note
    shown = srv._ext_data_shown("xfs-deleted", rows)
    assert shown["extents_unlogged_shown"] == [1, 4] and shown["extents_unlogged_shown_note"] == srv.XFS_UNLOGGED_SHOWN_NOTE
    assert "extents_unlogged_shown" not in srv._ext_data_shown("xfs-deleted", rows[:1] + rows[2:4])


async def test_a_page_that_asks_for_the_hash_has_the_column_of_the_doubt():
    assert {"data", "reused_by"} <= set(srv.COLUMNS_WITH["reiserfs-deleted"]["sha256"])


async def test_blocks_that_two_deleted_xfs_files_name_are_told_on_a_real_volume(call, cdexp_env, tmp_path):
    """cdexp 72d22a68's own volume, which Linux wrote."""
    source = FIXTURES / "kernel-xfs-named-by-two.img.xz"
    if not source.is_file():
        pytest.skip("this cdexp has no kernel-xfs-named-by-two fixture")
    image = tmp_path / "two.img"
    image.write_bytes(lzma.decompress(source.read_bytes()))
    subprocess.run([str(CDEXP), "add", "bytwo", str(image)], env=cdexp_env, check=True, capture_output=True)
    label = (await call("cdexp_disk_info", disk="bytwo"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="bytwo", volume=label, wait_seconds=60)
    out = await call("cdexp_run_analysis", disk="bytwo", volume=label, kind="xfs-deleted", wait_seconds=60)
    rows, places, unlogged, offset = [], [], [], 0
    while offset is not None:
        page = await call("cdexp_job_results", job_id=out["job"]["id"], offset=offset, limit=200)
        places += [offset + i for i in page.get("blocks_unsure_shown", [])]
        unlogged += [offset + i for i in page.get("extents_unlogged_shown", [])]
        rows += page["rows"]
        offset = page.get("next_offset")
    said = [i for i, r in enumerate(rows) if "names some of them too" in str(r["blocks_state"])]
    assert said and places == said and not any(rows[i].get("blocks_sha256") for i in said)
    assert unlogged == [i for i, r in enumerate(rows) if r.get("blocks_sha256") and "the log does not hold" in str(r["note"])
                        and "only zeros" not in r["note"]]
    counts = {**out, **out["job"]}
    assert counts["blocks_unsure_rows"] == len(said) and counts.get("extents_unlogged_rows", 0) == len(unlogged)
