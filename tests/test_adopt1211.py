"""cdexp main's work of 2026-12-11 that changes what this server says: hashset's whole-row verdicts (hashset-rows)."""
from __future__ import annotations

import clouddiskexplorer_mcp.server as srv


def test_the_hashset_help_names_the_whole_row_verdicts():
    # cdexp cb005297 (feature hashset-rows): verdicts conflict and md5-only, and known-good's stricter rule
    text = srv.ANALYSIS_HELP["hashset"]
    for words in ("hashset-rows", "conflict", "md5-only", "a lead, never set aside", "every hash agrees"):
        assert words in text, words
