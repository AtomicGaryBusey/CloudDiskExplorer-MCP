"""cdexp_flagged's not_finished says where a job would end the same way again (rounds r1226 and r1230)."""

import pytest
from conftest import CDEXP_SRC
from test_1223_counts import _ended, _listed, _ran

import clouddiskexplorer_mcp.server as srv

NONE = srv.NO_JOURNAL_SAID + "it was never turned on"
VIEW = "ext-deleted" + srv.OTHER_VIEW_SAID + "EVIDENCE, not on EVIDENCE@replayed"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_flag_checked", "_flag_failed"):
        monkeypatch.setattr(srv, name, {})


async def test_flagged_says_why_in_fixed_words(call, monkeypatch):
    _listed(monkeypatch, [_ended(1, "error", "journal", message=NONE),
                          _ended(2, "error", "ext-deleted", "0@replayed", message=VIEW), _ended(3, "error")])
    _ran(1, "journal")
    _ran(2, "ext-deleted", "0@replayed")
    _ran(3)
    out = await call("cdexp_flagged")
    assert [j.get("why") for j in out["not_finished"]] == ["no_change_journal", "not_on_replayed", None]
    assert out["not_finished_note"] == srv.NOT_FINISHED_NOTE + "".join(srv.NOT_FINISHED_WHY.values())
    assert "EVIDENCE" not in str(out)


@pytest.mark.parametrize("why, job", [("no_change_journal", _ended(1, "error", "journal", message=NONE)),
                                      ("not_on_replayed", _ended(1, "error", "ext-deleted", "0@replayed", message=VIEW))])
async def test_the_note_explains_only_what_is_there(call, monkeypatch, why, job):
    _listed(monkeypatch, [job])
    _ran(1, job["analysis"], job["volume"])
    assert (await call("cdexp_flagged"))["not_finished_note"] == srv.NOT_FINISHED_NOTE + srv.NOT_FINISHED_WHY[why]


@pytest.mark.parametrize("job, why", [
    (_ended(1, "error", "journal", message=NONE, read_failures=0), "no_change_journal"),
    (_ended(1, "error", "journal", message=NONE, read_failures=2), None),  # the journal may be there
    (_ended(1, "error", "journal", message=NONE, read_failures="2"), None),
    (_ended(1, "error", "journal", message=NONE, source_failures={"index_folders": 1}), None),
    (_ended(1, "error", "mail", message=NONE), None), (_ended(1, "error", "journal", message="x: " + NONE), None),
    (_ended(1, "cancelled", "journal", message=NONE), None), (_ended(1, "error", "journal", message=None), None),
    (_ended(1, "error", "ext-deleted", "0", message=VIEW), None), (_ended(1, "error", "ext-deleted", "0@replayed"), None)])
def test_a_reason_is_given_only_where_it_is_sure(job, why):
    assert srv._refused_why(job) == why


def test_no_journal_found_is_never_said_to_be_none():
    note = srv.NOT_FINISHED_WHY["no_change_journal"]
    assert "none was found to read, not that the volume had none" in note and "damage" in note


@pytest.mark.parametrize("said", [  # cdexp 060839f8's words where the lookup failed: not known, so no why
    "whether this volume has a change journal is not known: it could not be looked up (x)",
    "this volume's change journal could not be looked up: the folder $Extend does not list it"])
def test_a_lookup_that_failed_has_no_why(said):
    assert srv._refused_why(_ended(1, "error", "journal", message=said)) is None


def test_the_words_are_cdexps():
    text = " ".join((CDEXP_SRC / "cdexp" / "analyses" / "ntfs.py").read_text().split())
    assert srv.NO_JOURNAL_SAID in text
    assert srv.OTHER_VIEW_SAID in (CDEXP_SRC / "cdexp" / "replayed.py").read_text()
