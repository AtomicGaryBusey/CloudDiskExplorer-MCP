"""A job of 0 rows on a volume whose journal was not replayed says so first: what it looks for can be missing there."""

from __future__ import annotations

import pytest
from test_1224_journal import saved  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv


async def _nothing(call, disk):
    """The status and the results of a job that finds nothing on the disk's volume 0."""
    where = {"disk": disk, "volume": "0"}
    await call("cdexp_index_volume", **where, wait_seconds=60)
    for name in ("_journal_behind", "_journal_unknown", "_journal_clean", "_journal_looked", "_replayed_views"):
        getattr(srv, name).clear()  # as in a session that goes straight to the analysis
    status = await call("cdexp_run_analysis", **where, kind="mail", wait_seconds=60)
    assert status["job"]["status"] == "done" and status["job"]["result"]["rows"] == 0
    return status["job"], await call("cdexp_job_results", job_id=status["job"]["id"])


@pytest.mark.parametrize("name", ["xfs-cut", "ext4-cut"])
async def test_a_job_of_no_rows_says_that_the_journal_was_not_replayed(call, saved, name):  # noqa: F811
    status, page = await _nothing(call, saved(name))
    for answer in (status, page):
        assert answer["journal_warning"] == srv.JOURNAL_WARNING
    assert next(k for k in page if k != "_untrusted") == "journal_warning"
    await call("cdexp_clear_jobs")


@pytest.mark.parametrize("name", ["xfs-v5", "ext4-metadata"])
async def test_one_on_a_clean_volume_says_nothing_of_it(call, saved, name):  # noqa: F811
    for answer in await _nothing(call, saved(name)):
        assert "journal_warning" not in answer and "journal_unknown" not in answer


@pytest.mark.parametrize("state, total, volume, said", [
    ("_journal_behind", 0, "0", "journal_warning"), ("_journal_unknown", 0, "0", "journal_unknown"),
    ("_journal_clean", 0, "0", None), ("_journal_behind", 3, "0", None), ("_journal_behind", None, "0", None),
    ("_journal_behind", False, "0", None), ("_journal_behind", 0, "", None), ("_journal_behind", 0, None, None)])
async def test_when_it_is_said(monkeypatch, state, total, volume, said):
    monkeypatch.setattr(srv, state, {("d", volume)})
    monkeypatch.setattr(srv, "_journal_looked", {("d", volume)})
    assert list(await srv._journal_no_rows("d", volume, total)) == ([said] if said else [])


async def test_a_replayed_view_alone_is_no_warning(monkeypatch):
    monkeypatch.setattr(srv, "_journal_looked", {("d", "0@replayed")})
    assert await srv._journal_no_rows("d", "0@replayed", 0) == {}
    assert await srv._journal_no_rows(None, "0", 0) == {}
