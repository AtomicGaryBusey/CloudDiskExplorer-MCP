"""Every note that says to rebuild an index for its unread folders says when a rebuild does not help."""

from __future__ import annotations

import clouddiskexplorer_mcp.server as srv

UNREAD = ("INDEX_WARNING", "INDEX_WARNING_CLEARED", "NOT_FOUND_UNREAD_NOTE", "FIND_NOT_READ_NOTE", "FIND_NOT_READ_NONE",
          "UNDER_UNREAD_NOTE", "SYSTEM_UNREAD_NOTE", "SEARCH_FILES_NOT_READ", "TRIAGE_UNREAD_NOTE", "DIFF_UNREAD_NOTE")
# These have their own words for it, or a cause that a rebuild does mend: reads that failed (the source did not answer), a build beside other jobs, an
# index kept, an older cdexp's labels, a note cut short, an index made before cdexp looked (one build answers).
OTHER = {"INDEX_INCOMPLETE_NOTE", "NOTE_CUT_UNREAD", "PREFETCH_STOPPED_NOTE", "PREFETCH_STOPPED_WARNING",
         "PREFETCH_STOPPED_CLEARED", "ETC_DOUBT_NOTE", "INDEX_REUSED_NOTE", "EXFAT_RELABEL_NOTE", "INDEX_BESIDE_NOTE",
         "INDEX_BESIDE_GAPS_NOTE", "INDEX_BESIDE_FLAG_NOTE", "INDEX_BESIDE_WARNING", "SOURCE_FAILURES_INDEX", "NOT_FINISHED_INDEX",
         "KEPT_BEFORE_NOTE", "LIST_UNREAD_UNKNOWN"}


def test_the_advice_to_rebuild_ends():
    for name in UNREAD:
        assert getattr(srv, name).endswith(srv.REBUILD_AGAIN), name
    assert "do not build it again" in srv.REBUILD_AGAIN and "may be damaged" in srv.REBUILD_AGAIN
    assert "a rebuild changes nothing" in srv.INDEX_INCOMPLETE_NOTE
    assert "again once (cdexp_index_volume with rebuild: true), which settles it" in srv.LIST_UNREAD_UNKNOWN
    assert srv.ETC_DOUBT_NOTE.endswith("again, do not build it again: report that /etc may not have been read")


def test_a_new_note_that_says_rebuild_is_looked_at():
    advising = {n for n, v in vars(srv).items() if n.isupper() and isinstance(v, str) and "rebuild: true" in v}
    assert advising == {*UNREAD, *OTHER}
