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
