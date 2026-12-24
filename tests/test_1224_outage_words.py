"""What a running job says while its disk's source does not answer: how long that can take, and that it is not stuck."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("left, now", [(1, True), (5, True), (6, False), (60, False)])
def test_a_try_that_is_going_on_is_not_said_to_come_in_seconds(left, now):
    job = srv._job_out({"id": 3, "status": "running", "source_waiting": "x", "source_waiting_left": left}, 1)
    said = job["source_waiting_note"]
    assert said == srv.JOB_WAITING_NOTE + (srv.JOB_WAITING_NOW if now else srv.JOB_WAITING_LEFT.format(n=left))
    assert ("about 5 s" in said) is False and ("not stuck" in said) is now


def test_a_wait_not_given_is_not_guessed():
    job = srv._job_out({"id": 3, "status": "running", "source_waiting": "x"}, 1)
    assert job["source_waiting_note"] == srv.JOB_WAITING_NOTE


@pytest.mark.parametrize("note", ["JOB_WAITING_NOTE", "DISK_WAITING_NOTE", "SOURCE_WAITING_NOTE", "STALL_WAITING_NOTE", "READ_WAITED_NOTE"])
def test_every_note_gives_the_same_length_of_an_outage(note):
    assert srv.OUTAGE_LASTS in getattr(srv, note) and "4 minutes" not in getattr(srv, note)


def test_a_cancel_that_waits_on_the_source_is_said():
    assert "can take minutes" in srv.CANCEL_PENDING_NOTE and "end as done" in srv.CANCEL_PENDING_NOTE
