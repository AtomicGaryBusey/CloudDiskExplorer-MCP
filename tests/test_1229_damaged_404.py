"""A path not found under a folder that is damaged on the disk, and a diff that left such a folder out: cdexp says that indexing again would not bring it back, and the notes here said
to rebuild the index (2026-12-29)."""

from __future__ import annotations

import pytest
from test_1223_system import disk_of  # noqa: F401
from test_unread_slack import CdexpApiError

import clouddiskexplorer_mcp.server as srv

DAMAGED = "/gone could not be read when the index was built (x): ...; indexing again would not bring it back: it is damaged or overwritten on the disk"
AGAIN = "/gone could not be read when the index was built (x): ...; index the volume again to try it again"


@pytest.mark.parametrize("why, damaged", [(DAMAGED, True), (AGAIN, False), (f"{DAMAGED}) could not be read; index the volume again", False)])
async def test_a_path_not_found_there_sends_to_no_rebuild(monkeypatch, why, damaged):
    exc = CdexpApiError(404, "not_found", f"not found: /gone/x ({why})", {"unread": True})
    said = srv._describe(exc)
    assert (srv.NOT_FOUND_DAMAGED_NOTE in said, srv.NOT_FOUND_UNREAD_NOTE in said) == (damaged, not damaged)

    async def get(*_a, **_k):
        raise exc
    monkeypatch.setattr(srv.client, "get", get)
    assert (await srv._empty_under("d", "0", "/gone/x"))["under_note"] == (srv.UNDER_DAMAGED_NOTE if damaged else srv.UNDER_UNREAD_NOTE)


def test_the_notes_keep_what_is_missing_and_drop_the_rebuild():
    for note, kept in [(srv.NOT_FOUND_DAMAGED_NOTE, "not known to be absent from the volume, only from the index."),
                       (srv.UNDER_DAMAGED_NOTE, "so nothing was searched."), (srv.FIND_DAMAGED_NONE, "not an absence from the volume.")]:
        assert kept in note and "ebuild" not in note and note.endswith("changes nothing: the damage is on the volume. Report that it could not be read")


UNREAD = "warning: {} could not be read, or not whole, when an index was built (/a (not read in A)): the 4 entries under them are not compared; "
END = "indexing again would not bring them back: they are damaged or overwritten on the disk"


@pytest.mark.parametrize("notes, damaged", [
    ([UNREAD.format("1 directory") + END], True), (["A is x", None, UNREAD.format("12 directories") + END], True),
    ([UNREAD.format("1 directory") + "index the volume again to try them again"], False),
    (["another note; " + END], False), ([UNREAD.format("1 directory") + END + " ..."], False), ([], False), (None, False), ("x", False)])
def test_a_diff_sends_to_no_rebuild_of_a_damaged_folder(notes, damaged):
    said = srv._diff_unread("diff", {"not_compared": 4, "notes": notes})["not_compared_note"]
    assert said == (srv._no_rebuild(srv.DIFF_UNREAD_NOTE) if damaged else srv.DIFF_UNREAD_NOTE)
    assert "ebuild" not in srv._no_rebuild(srv.DIFF_UNREAD_NOTE) and "nor the same. Building" in srv._no_rebuild(srv.DIFF_UNREAD_NOTE)


async def test_a_real_diff_s_words_are_read(call, disk_of):  # noqa: F811
    whole, _ = await disk_of("diffwhole", {"DOCS/A.TXT": b"a", "B.TXT": b"b"}, None)
    label, _ = await disk_of("diffgap", {"DOCS/A.TXT": b"a", "B.TXT": b"b"}, "DOCS")
    job = (await call("cdexp_run_analysis", disk="diffwhole", volume=whole, kind="diff",
                      options={"other_disk": "diffgap", "other_volume": label}, wait_seconds=60))
    out = await call("cdexp_job_results", job_id=(job.get("job") or job)["id"])
    assert out["summary"]["unread_directories"] and out["not_compared_note"] == srv._no_rebuild(srv.DIFF_UNREAD_NOTE)
