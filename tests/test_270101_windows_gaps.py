"""What cdexp's analyses leave out on Windows with no word: 0 rows, or a default place, must not read as an absence."""

from __future__ import annotations

import json

import pytest

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("kind, summary, total, said", [
    ("persistence", {}, 0, True), ("persistence", {"no_rows": "not found"}, 0, True), ("persistence", {"no_rows": "empty"}, 0, True),
    ("persistence", {"no_rows": "not read"}, 0, False),  # no_rows has its own note
    *(("persistence", {"system": s}, 0, False) for s in ("windows", "windows and linux", "linux and macos", "windows and linux and macos")),
    ("persistence", {"system": "macos"}, 0, True),
    ("persistence", {"system": "linux"}, 0, False), ("persistence", {}, 3, False), ("persistence", {}, None, False), ("persistence", {}, False, False),
    ("persistence", None, 0, False), ("tasks", {}, 0, False)])
async def test_no_row_of_persistence_is_no_absence_on_windows(call, monkeypatch, kind, summary, total, said):
    assert srv._persistence_reads(kind, summary, total) == ({"persistence_reads_note": srv.PERSISTENCE_READS_NOTE} if said else {})
    if total != 0 or isinstance(total, bool) or summary is None:
        return
    from test_r1104 import _generation, _job
    from test_round25 import _done
    _job(monkeypatch, [], kind, [], summary=summary)
    _generation(monkeypatch)
    out = await srv._finished(_done(kind))
    page = await call("cdexp_job_results", job_id="1-1")
    for answer in (out, page):
        assert ("persistence_reads_note" in answer) is said
    assert not said or list(out).index("persistence_reads_note") < list(out).index("id")
    assert "persistence_reads_note" in srv.PARTIAL_TOP and "persistence_reads_note" in srv.NO_ROWS_TOP  # what leads, however a page is built


@pytest.mark.parametrize("kind", ["shellbags", "explorer", "jumplists", "sticky-notes", "evtx", "prefetch", "srum", "search-index"])
def test_the_help_says_that_an_older_windows_is_left_out(kind):
    help_ = srv.HELP_MORE[kind] if kind == "evtx" else srv.ANALYSIS_HELP[kind]  # cdexp_analysis_help gives both
    assert "Windows.old" in help_ and "as path" in help_
    assert kind in srv.PATH_KINDS  # so the advice can be followed


def test_evtxs_help_says_what_a_time_filter_leaves_out():
    more = srv.HELP_MORE["evtx"]
    assert "after and before leave out every event whose time_created is null" in more and "ForwardedEvents" in more


def test_the_help_of_the_others_names_their_gap():
    for text in (srv.PERSISTENCE_READS_NOTE, srv.ANALYSIS_HELP["persistence"]):
        assert "in a folder" in text
    assert "a Windows installation" in srv.PERSISTENCE_READS_NOTE and "which reads one in a folder too" in srv.PERSISTENCE_READS_NOTE
    assert "nothing of a macOS or Linux in a folder" in srv.ANALYSIS_HELP["persistence"]  # cdexp 4cd64861 reads each Windows of the volume
    assert "each Windows on the volume, one in a folder or Windows.old too" in srv.ANALYSIS_HELP["persistence"]
    assert "Windows.old" in srv.ANALYSIS_HELP["tasks"] and "service account" in srv.ANALYSIS_HELP["ps-history"]
    assert "no absence" in srv.ANALYSIS_HELP["crypto-inventory"]


async def test_a_real_persistence_job_on_windows(call):
    """What cdexp itself answers on a Windows volume: 0 rows, never without one of the two notes."""
    disks = {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}
    if "winsys" not in disks:
        pytest.skip("needs cdexp's hive writer")
    volume = (await call("cdexp_disk_info", disk="winsys"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="winsys", volume=volume, wait_seconds=60)
    out = await call("cdexp_run_analysis", disk="winsys", volume=volume, kind="persistence", wait_seconds=60)
    job = out.get("job", out)
    if srv.PERSISTENCE_WINDOWS_FEATURE in (await srv._features() or []):
        assert job["status"] == "done" and "persistence_reads_note" not in json.dumps(out)
        return
    assert job["status"] == "done" and job["result"]["rows"] == 0, out
    page = await call("cdexp_job_results", job_id=job["id"])
    for answer in (out, page):
        said = json.dumps(answer)
        assert "persistence_reads_note" in said or '"no_rows": "not read"' in said
