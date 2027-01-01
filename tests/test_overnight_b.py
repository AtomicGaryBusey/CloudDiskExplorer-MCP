"""Overnight item b (2026-12-03): cdexp's dedup status "in delete log" (TODO item 14) and 409 known_bad (item 15)."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import server as srv


def test_dedup_help_names_the_new_status():
    help_ = srv.ANALYSIS_HELP["dedup"]
    assert "in delete log" in help_ and "dedup-in-delete-log" in help_ and "deleted or rewritten" in help_


def _known_bad_error():
    return srv.CdexpApiError(409, "known_bad", "/x/evil.exe matched a known-bad hash set (malware-2026); confirm to "
                             "download it (confirm_known_bad)", {"sets": "malware-2026"})


def test_the_refusal_says_what_it_means():
    text = srv._describe(_known_bad_error())
    assert text.endswith(srv.KNOWN_BAD_NOTE) and "[known_bad]" in text
    assert "does not confirm" in srv.KNOWN_BAD_NOTE
    other = srv._describe(srv.CdexpApiError(409, "not_indexed", "no index"))
    assert srv.KNOWN_BAD_NOTE not in other


@pytest.mark.parametrize("extra, unread", [({"marks_unread": True}, True), ({"marks_unread": False, "sets": "s"}, False),
                                           ({"marks_unread": 1}, False), ({"sets": "s"}, False), ({}, False)])
def test_marks_that_could_not_be_read_are_no_match(extra, unread):
    text = srv._describe(srv.CdexpApiError(409, "known_bad", "confirm to download it", extra))
    assert text.endswith(srv.MARKS_UNREAD_NOTE if unread else srv.KNOWN_BAD_NOTE)
    assert "matched this file" not in srv.MARKS_UNREAD_NOTE and "does not confirm" in srv.MARKS_UNREAD_NOTE


async def test_read_file_passes_the_note_on(call, monkeypatch):
    async def feats():
        return ["known-bad-confirm"]

    async def post(*segments, body=None):
        assert "confirm_known_bad" not in (body or {})  # this server never confirms
        raise _known_bad_error()

    async def get(*segments, params=None, **_kw):
        if segments == ("disks",):
            return [{"name": "d", "description": "/images/d.dd"}], {}
        return {}, {}

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    with pytest.raises(Exception) as failed:
        await call("cdexp_read_file", disk="d", volume="1", path="/x/evil.exe")
    assert srv.KNOWN_BAD_NOTE in str(failed.value)


def test_rows_marked_known_bad_are_counted_and_kept():
    rows = [{"path": "/x/evil.exe", "known_bad": "malware-2026"}, {"path": "/x/ok.txt"},
            {"path": "/x/b", "known_bad": ""}]
    out = srv._shared_inodes(rows)
    assert out["known_bad_rows"] == 1 and out["known_bad_note"] == srv.KNOWN_BAD_ROWS_NOTE
    assert "known_bad_rows" not in srv._shared_inodes([{"path": "/x/ok.txt"}])
    # the mark is kept in the summary and when only some fields are asked for
    assert srv._brief(rows[0])["known_bad"] == "malware-2026"
    assert srv._shape(rows[0], False, ["size"]) == {"path": "/x/evil.exe", "known_bad": "malware-2026", "size": None}
    assert "known_bad" not in srv._shape(rows[1], False, ["size"])
