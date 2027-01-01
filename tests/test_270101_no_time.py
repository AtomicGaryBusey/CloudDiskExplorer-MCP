"""cdexp fba9bcb9 (feature left-out-no-time): how many rows a job's time filter left out because their time is not known."""

from __future__ import annotations

import io
import subprocess
import tarfile

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv

KINDS = ("evtx", "browser-history", "text-logs", "journal")
FIELDS = {"left_out_no_time", "left_out_no_time_note"}


@pytest.mark.parametrize("kind", KINDS)
def test_the_count_is_a_flag_beside_a_kinds_own(kind):
    assert srv._summary_flags(kind, {"left_out_no_time": 7}) == [{"flag": "left_out_no_time", "count": 7}]
    assert srv.FLAG_NOTES["left_out_no_time"] == srv.LEFT_OUT_NO_TIME_NOTE


def test_it_hides_no_other_flag():
    flags = srv._summary_flags("journal", {"left_out_no_time": 2, "wipe_renames": 3})
    assert [(f["flag"], f["count"]) for f in flags] == [("left_out_no_time", 2), ("wipe_renames", 3)]


@pytest.mark.parametrize(("kind", "summary"), [
    ("evtx", {}), ("evtx", None), ("evtx", {"left_out_no_time": 0}), ("evtx", {"left_out_no_time": True}),
    ("evtx", {"left_out_no_time": "7"}), ("logins", {"left_out_no_time": 7})])
def test_nothing_is_said_without_a_count(kind, summary):
    assert srv._left_out_no_time(kind, summary) == {} and srv._summary_flags(kind, summary) == []


@pytest.mark.parametrize("kind", KINDS)
async def test_it_leads_the_job_and_every_page(call, monkeypatch, kind):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    _job(monkeypatch, [], kind, [], summary={"left_out_no_time": 7})
    _generation(monkeypatch)
    out = await srv._finished(_done(kind))
    assert out["left_out_no_time"] == 7 and out["left_out_no_time_note"] == srv.LEFT_OUT_NO_TIME_NOTE
    assert list(out).index("left_out_no_time") < list(out).index("id")
    assert set(srv.ROW_COUNTS_TOP) >= FIELDS
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["left_out_no_time"] == 7 and page["left_out_no_time_note"] == srv.LEFT_OUT_NO_TIME_NOTE


def test_the_words_say_what_to_do_and_claim_no_more():
    words = srv.LEFT_OUT_NO_TIME_NOTE
    for said in ("no time known in UTC", "after and before", "since and until", "can be from the time asked for", "without the time filter"):
        assert said in words
    assert "left_out_no_time" in srv.HELP_MORE["evtx"] and "left-out-no-time" in srv.HELP_MORE["evtx"]


async def test_a_real_log_whose_lines_have_no_time(call, cdexp_env, tmp_path):
    if "left-out-no-time" not in (await srv._features() or []):
        pytest.skip("this cdexp has no left-out-no-time (before fba9bcb9)")
    log = b'worker started\nworker ready\n192.0.2.9 - - [05/Oct/2019:13:17:48 +0200] "GET / HTTP/1.1" 200 1\n'
    with tarfile.open(tmp_path / "logs.tar", "w") as tar:
        member = tarfile.TarInfo("srv/a.log")
        member.size = len(log)
        tar.addfile(member, io.BytesIO(log))
    subprocess.run([str(CDEXP), "add", "timeless", str(tmp_path / "logs.tar")], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "timeless", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)

    async def run(**options):
        return await call("cdexp_run_analysis", **on, kind="text-logs", wait_seconds=60, options={"path": "/srv/a.log", **options})
    whole = await run()
    assert whole["job"]["result"]["rows"] == 3 and "left_out_no_time" not in whole
    none = await run(before="2000-01-01T00:00:00Z")
    assert none["job"]["result"]["rows"] == 0 and none["left_out_no_time"] == 2
    page = await call("cdexp_job_results", job_id=none["job"]["id"])
    assert page["rows"] == [] and page["left_out_no_time"] == 2
    [flag] = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "left_out_no_time"]
    assert (flag["kind"], flag["count"]) == ("text-logs", 2)
