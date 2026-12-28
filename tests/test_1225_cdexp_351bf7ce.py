"""cdexp 351bf7ce: a deleted XFS file's hash given beside its blocks' own claim (eb5617a8), recovered files cut short (de498b1d),
wipe_renames where not every file was looked at (c5f06e05), and more files not read than are told apart (effbb535)."""

from __future__ import annotations

import pytest
from conftest import CDEXP_SRC

import clouddiskexplorer_mcp.server as srv


async def _help(call, kind):
    return (await call("cdexp_analysis_help", kind=kind))["help"]


@pytest.mark.parametrize("kind", ["xfs-log", "xfs-deleted"])
async def test_a_blocks_own_header_is_told_as_a_claim(call, kind):
    told = await _help(call, kind)
    assert '"by their own headers"' in told and "the hash is given with it" in told and "it has no sha256 for that" not in told
    assert "An older cdexp said" in told and "as zeros" in told


async def test_the_headers_of_xfs_are_not_told_of_ext(call):
    told = await _help(call, "ext-deleted")
    assert "own headers" not in told and '"not whole"' in told and "the hash is of what there is. " in told


async def test_a_recovered_disc_file_cut_short_and_a_null_wipe_count_are_told(call):
    told = await _help(call, "udf-history")
    assert "not whole: only N of its SIZE bytes could be read" in told and "summary.not_whole" in told
    assert "not recorded in part" in told and "data_map" in told
    assert "past the end of its extents" in told and "data_runs and sha256 include those N bytes" in told
    assert "null there: not looked for" in await _help(call, "journal")


@pytest.mark.parametrize("given, least", [(True, True), (False, False), (None, False)])
def test_more_files_than_are_told_apart_is_said(given, least):
    failed = {"reads": 3, "files": 1_000_000, **({} if given is None else {"files_at_least": given})}
    out = srv._source_failures_said({"source_failures": failed})
    assert (out["source_failures"].get("files_at_least") is True) == least
    assert (srv.SOURCE_FAILURES_LEAST in out["source_failures_note"]) == least
    assert srv._source_failures(out["source_failures"]) == out["source_failures"]


def test_the_words_are_cdexps_own():
    def text(*parts):
        return CDEXP_SRC.joinpath("cdexp", *parts).read_text(encoding="utf-8")

    if "files_at_least" not in text("account.py"):
        pytest.skip("this cdexp is older than 351bf7ce")
    assert "; by their own headers, {words}" in text("xfsdeleted.py")
    assert "not whole: only {held} of its {size} bytes could be read" in text("filetype.py")
    assert "not_whole=cut[0]" in text("analyses", "recovery.py") and " in part: " in text("udfhistory.py")
    assert 'result.summary["wipe_renames"] = wiped if wiped or renames and not unseen else None' in text("analyses", "ntfs.py")


def test_the_new_words_are_not_read_as_only_zeros():
    assert not srv._says_only_zeros({"contents": "recorded; not whole: only 9 of its 40 bytes could be read (its extents hold "
                                                 "fewer, or lie past the end of the volume)"})
    assert not srv._says_only_zeros({"blocks_state": "free now; not whole: 4096 of its 8192 bytes lie past the end of the volume, "
                                                     "and are given as zeros"})
