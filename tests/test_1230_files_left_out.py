"""A grep or yara job that found something said only in its summary that it had not searched other files."""

from __future__ import annotations

import pytest
from test_1230_contents_not_known import damaged  # noqa: F401

import clouddiskexplorer_mcp.server as srv

RULE = 'rule word { strings: $a = "written.txt" condition: $a }'


@pytest.mark.parametrize("summary, said", [
    ({"unreadable": 2, "too_big": 0}, {"unreadable": 2}), ({"timed_out": 1, "over_max_bytes": 4, "too_big": 3}, {"timed_out": 1, "too_big": 3, "over_max_bytes": 4}),
    ({"unreadable": True}, {}), ({"unreadable": "2"}, {}), ({"selected": 9}, {}), (None, {}), ([], {})])
def test_the_counts_are_cdexps_summary_fields(summary, said):
    for kind in ("grep", "yara"):
        assert srv._unread_note(kind, summary) == ({"files_left_out": said, "files_left_out_note": srv.SEARCH_LEFT_OUT_NOTE} if said else {})
    assert srv._unread_note("doc-meta", summary) == {}


def test_the_flag_is_of_what_could_not_be_searched():
    left = {"unreadable": 1, "timed_out": 2, "too_big": 3, "over_max_bytes": 4}
    assert srv._flags_of({"files_left_out": left}, {}) == [{"flag": "files_not_searched", "unreadable": 1, "timed_out": 2}]
    assert srv._flags_of({"files_left_out": {"too_big": 3}}, {}) == []


@pytest.mark.parametrize("kind, options", [("grep", {"text": ["written.txt"]}), ("yara", {"rules_text": RULE})])
async def test_a_real_job_says_it_first(call, damaged, kind, options):  # noqa: F811
    where, paths = damaged
    out = await call("cdexp_run_analysis", kind=kind, options={**options, "under": "/upper"}, wait_seconds=60, **where)
    job = out["job"]["id"]
    assert kind == "grep" or list(out).index("files_left_out") < list(out).index("options_read_as")  # a finding leads
    assert out["job"]["result"]["rows"] and out["files_left_out_note"] == srv.SEARCH_LEFT_OUT_NOTE
    count = out["files_left_out"]["unreadable"]
    assert count >= len(paths) and out["files_left_out"] == {"unreadable": count}
    for again in (await call("cdexp_job_status", job_id=job), await call("cdexp_job_results", job_id=job)):
        assert again["files_left_out"] == {"unreadable": count}
    flags = [f for item in (await call("cdexp_flagged"))["flagged"] if item["job_id"] == job for f in item.get("flags", [item])]
    assert any({"flag": "files_not_searched", "unreadable": count}.items() <= f.items() for f in flags)


async def test_files_over_max_size_are_said_and_not_flagged(call, damaged):  # noqa: F811
    where, _ = damaged
    out = await call("cdexp_run_analysis", kind="grep", options={"text": ["added"], "under": "/upper", "name": "written.txt", "max_size": 1000}, wait_seconds=60, **where)
    assert out["files_left_out"] == {"too_big": 1}
    assert out["job"]["id"] not in [i["job_id"] for i in (await call("cdexp_flagged"))["flagged"]
                                    if any(f.get("flag") == "files_not_searched" for f in i.get("flags", [i]))]
