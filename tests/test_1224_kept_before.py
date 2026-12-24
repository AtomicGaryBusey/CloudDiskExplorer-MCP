"""An index build that cdexp did not use, since the index made before lacks less (its index-kept-before): the job is done,
its fields are of the index that stays, and its messages were of the build not used."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv

GAPS = {"id": "1-4", "kind": "index", "status": "done", "disk": "pc", "volume": "1", "finished": 5.0, "incomplete": True,
        "unreadable_dirs": 1, "unreadable_paths": ["/a"], "unanswered_dirs": 1}
KEPT = {"id": "1-5", "kind": "index", "status": "done", "disk": "pc", "volume": "1", "finished": 9.0, "kept_before": True,
        "message": "Not replaced: the index made before is kept, as it lacks less than the one made now, which misses 3 folders "
                   "the disk's source did not give. Index the volume again when the source answers"}


RUNNING = {**KEPT, "status": "running", "kept_before": None, "message": "unreadable directory /b: gone"}


def test_the_gaps_are_those_of_the_index_in_use():
    srv._index_seen(RUNNING)
    said = srv._index_seen({**KEPT, "incomplete": True, "unreadable_dirs": 1, "unreadable_paths": ["/a"], "unanswered_dirs": 1})
    assert said["kept_before_note"] == srv.KEPT_BEFORE_NOTE and said["unreadable_dirs"] == 1 and said["unreadable_paths"] == ["/a"]
    assert said["incomplete_note"] == srv.INDEX_INCOMPLETE_NOTE and "seen_note" not in said
    warned = srv._index_gaps_warning("pc", "1", "/a")
    assert warned["unreadable_dirs"] == 1 and warned["index_job"] == "1-5"


def test_a_whole_index_that_stays_gets_no_gaps_from_the_build_not_used():
    srv._index_seen(GAPS)
    srv._index_seen(RUNNING)
    assert srv._index_seen(KEPT) == {"kept_before_note": srv.KEPT_BEFORE_NOTE}
    assert ("pc", "1") not in srv._incomplete


@pytest.mark.parametrize("value", [None, False, "true", 1])
def test_only_true_is_a_build_not_used(value):
    srv._index_seen(GAPS)
    assert "kept_before_note" not in srv._index_seen({**KEPT, "kept_before": value})
    assert ("pc", "1") not in srv._incomplete  # a clean build seen since


async def test_the_status_leads_with_it(call, monkeypatch):
    async def job(job_id):
        return srv._job_out({**KEPT, "id": "5", "message": KEPT["message"]}, 1)
    monkeypatch.setattr(srv, "_job", job)
    said = await call("cdexp_job_status", job_id="1-5")
    keys = list(said)
    assert said["kept_before"] is True and said["kept_before_note"] == srv.KEPT_BEFORE_NOTE
    assert keys.index("kept_before_note") < keys.index("status")
