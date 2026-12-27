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


def _says(monkeypatch, known):
    """A cdexp that says "no change journal" only of a volume that has none (known), or of any failed lookup."""
    async def declared(feature):
        return known and feature == "journal-absence-known"

    monkeypatch.setattr(srv, "_declared", declared)


@pytest.mark.parametrize("known, first", [(True, "no_change_journal"), (False, "journal_not_found_or_unreadable")])
async def test_flagged_says_why_in_fixed_words(call, monkeypatch, known, first):
    _says(monkeypatch, known)
    _listed(monkeypatch, [_ended(1, "error", "journal", message=NONE),
                          _ended(2, "error", "ext-deleted", "0@replayed", message=VIEW), _ended(3, "error")])
    _ran(1, "journal")
    _ran(2, "ext-deleted", "0@replayed")
    _ran(3)
    out = await call("cdexp_flagged")
    assert [j.get("why") for j in out["not_finished"]] == [first, "not_on_replayed", None]
    assert out["not_finished_note"] == srv.NOT_FINISHED_NOTE + srv.NOT_FINISHED_WHY[first] \
        + srv.NOT_FINISHED_WHY["not_on_replayed"]
    assert "EVIDENCE" not in str(out)


@pytest.mark.parametrize("why, job", [("no_change_journal", _ended(1, "error", "journal", message=NONE)),
                                      ("not_on_replayed", _ended(1, "error", "ext-deleted", "0@replayed", message=VIEW))])
async def test_the_note_explains_only_what_is_there(call, monkeypatch, why, job):
    _says(monkeypatch, True)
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
    assert srv._refused_why(job, True) == why
    # An app that cannot tell absence from damage: the same conditions, never the word for absence.
    assert srv._refused_why(job, False) == ("journal_not_found_or_unreadable" if why else None)


# stable-20261226d's words (1a1f6942, analyses/ntfs.py run_journal), given there for a lookup that damage stopped too.
STABLE_D_SAID = ("this volume has no change journal: it was never turned on (Windows turns it on for system volumes, not always "
                 "for data volumes) or it was deleted (fsutil usn deletejournal); `journal` on an older snapshot or shadow "
                 "copy may still find one (KeyError: '$UsnJrnl')")


async def test_an_app_that_says_it_of_damage_gets_no_definite_absence(call, monkeypatch):
    _says(monkeypatch, False)
    _listed(monkeypatch, [_ended(1, "error", "journal", message=STABLE_D_SAID)])
    _ran(1, "journal")
    out = await call("cdexp_flagged")
    assert [j["why"] for j in out["not_finished"]] == ["journal_not_found_or_unreadable"]
    assert "no_change_journal" not in str(out)
    note = out["not_finished_note"]
    assert "not that the volume had none" in note and "damage" in note


def test_the_note_on_absence_does_not_say_that_nothing_happened():
    note = srv.NOT_FINISHED_WHY["no_change_journal"]
    assert "not that nothing was renamed or deleted" in note and "damage" not in note


@pytest.mark.parametrize("said", [  # cdexp 060839f8's words where the lookup failed: not known, so no why
    "whether this volume has a change journal is not known: it could not be looked up (x)",
    "this volume's change journal could not be looked up: the folder $Extend does not list it"])
def test_a_lookup_that_failed_has_no_why(said):
    assert srv._refused_why(_ended(1, "error", "journal", message=said), True) is None


def test_the_words_are_cdexps():
    text = " ".join((CDEXP_SRC / "cdexp" / "analyses" / "ntfs.py").read_text().split())
    assert srv.NO_JOURNAL_SAID in text
    assert srv.OTHER_VIEW_SAID in (CDEXP_SRC / "cdexp" / "replayed.py").read_text()
