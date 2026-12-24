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
FINE = "recoverable: the journal gives its blocks and none is in use now"


@pytest.mark.parametrize("text, what", [
    (OVER, "overwritten"), (ZEROS, "only_zeros"), (OLDER + OVER, "overwritten"), (OLDER + FINE, None), (FINE, None),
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
    assert srv._ext_data_shown("fat-orphans", rows) == {} and srv._ext_data_shown("ext-deleted", rows[:1]) == {}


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
                  '"overwritten" or "only zeros"'):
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
    assert other and any(r["sha256"] for r in other) and any(r["data_runs"] for r in other)
