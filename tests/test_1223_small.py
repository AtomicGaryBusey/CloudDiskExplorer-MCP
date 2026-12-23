"""Backlog of 2026-12-23: small findings (diff help, find by_folder, secret inner disks, nonzero-map paging,
check-archive's encrypted members, search_bytes page room, names_outside_bin)."""
from __future__ import annotations

import clouddiskexplorer_mcp.server as srv


def test_diff_help_says_rows_hold_volume_paths():
    words = srv.ANALYSIS_HELP["diff"]
    assert "before a row's path" not in words and "rows' paths, under and exclude are relative" not in words
    assert "A row's path is its whole path on its volume, that folder included" in words
    assert "under and exclude are relative to the side's folder" in words
    assert "the row's path less the folder" in words


async def test_by_folder_counts_the_entries_with_no_size(call, indexed_ntfs, monkeypatch):
    """A cleared size had been added as 0 bytes, with no word: the folder's total read as complete."""
    rows = [{"path": "/a/x", "size": 10}, {"path": "/a/y", "size": None}, {"path": "/a/z"},
            {"path": "/a/w", "size": "9007199254740993"}, {"path": "/b/x", "size": 0}]

    async def select(*args, **kwargs):
        return [dict(r) for r in rows], False, True

    monkeypatch.setattr(srv, "_select", select)
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", by_folder=True)
    assert out["by_folder"]["/a"] == {"entries": 4, "bytes": "9007199254741003", "unsized": 2} or \
        out["by_folder"]["/a"] == {"entries": 4, "bytes": 9007199254741003, "unsized": 2}
    assert out["by_folder"]["/b"] == {"entries": 1, "bytes": 0}
    assert out["by_folder_note"].endswith(srv.FIND_UNSIZED_NOTE)
    rows[:] = rows[-1:]
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", by_folder=True)
    assert "unsized" not in out["by_folder_note"]
