"""cdexp adoptions (2026-11-13, 3): backlog items 65, 67, 68, 69 and 70.

65. udf-history's unread_bytes (cdexp f84b8b8): a row's hash with the image's zeros in it is never the file's (a note
    first on the job and its first page, the rows on each page, a flag, match_hashes' groups marked and kept out of
    groups_across_jobs, recovered placements, hash_range and export_range of such runs); /api/info's commit (cdexp
    452ecab) in cdexp_server_info and the harness; help for cdexp 452ecab, 86b90b8 and 7e4b69f.
67. diff's sides_order.likely_older (cdexp f3a15af), shown as an inference; older_first never swaps on it.
68. prefetch list (cdexp 910128a): a boolean, not with files, exempt from the cost gate, pointed at by the refusal,
    covering no read.
69. nonzero-map live on APFS (cdexp d6f6a47): not offered there, no live bounds, and an older cdexp's 0 said.
70. cdexp_job_results pages refit to PAGE_BUDGET after their notes; lnk all's cost reads one listing."""
from __future__ import annotations

from conftest import posix_shell_only

import json
import re
from pathlib import Path

import pytest
from conftest import ToolFailed
from test_adopt1113b import MAP_ROWS, MAP_SUMMARY, _live_calls
from test_r1112 import MAP_JOB, _cdexp_jobs
from test_round22 import NEW, _runs
from test_round26 import EVIDENCE, Volume, _done, _job
from test_round28 import _generation, _real_features
from test_round29 import _hash_jobs

import clouddiskexplorer_mcp.server as srv

ROOT = Path(__file__).parent.parent
GIB = 1 << 30


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_job_options", "_flag_checked",
                 "_results_read", "_row_counts_cache", "_offers", "_job_offers", "_not_recovered_kept",
                 "_prefetch_pace", "_unread_extents", "_where_matched", "_plain_pages", "_read_as_next",
                 "_cost_tokens", "_burn_files_cache", "_burn_seen"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_paces_seen", set())


def _fs(monkeypatch, fs_type):
    async def fs(disk, volume):
        return fs_type

    monkeypatch.setattr(srv, "_fs_type", fs)


def _declares(monkeypatch, *features):
    async def has(feature):
        return feature in features

    monkeypatch.setattr(srv, "_declared", has)


def test_cdexp_declares_every_feature_adopted_and_the_readme_names_each():
    real = _real_features(burns=True)
    readme = (ROOT / "README.md").read_text()
    for feature in ("udf-history-unread-bytes", "info-commit", "diff-likely-older", "prefetch-list"):
        assert feature in real, feature
        assert f"feature `{feature}`" in readme, feature


# -- 65: udf-history's unread_bytes -----------------------------------------------------------------------------------

UDF_ROWS = [{"path": f"/{EVIDENCE}.doc", "kind": "file", "size": 10, "data_runs": "4096+2048", "unread_bytes": 512,
             "sha256": "a" * 64},
            {"path": "/b.doc", "kind": "file", "size": 10, "data_runs": "8192+2048", "unread_bytes": 0,
             "sha256": "b" * 64},
            {"path": "/c.doc", "kind": "file", "size": 10, "data_runs": "12288+2048", "unread_bytes": None,
             "sha256": "c" * 64}]


@pytest.mark.parametrize("value, n", [(512, 512), ("9007199254740993", 9007199254740993), (0, None), (None, None),
                                      (True, None), (-3, None), ("5x", None), (1.5, None)])
def test_unread_bytes_are_a_count_above_0(value, n):
    assert srv._unread_bytes(value) == n


@pytest.mark.parametrize("analysis, summary, given", [
    ("udf-history", {"rows_with_unread_bytes": 2}, True),
    ("udf-history", {"rows_with_unread_bytes": 0}, False),
    ("udf-history", {"rows_with_unread_bytes": True}, False),
    ("udf-history", {}, False),
    ("fat-orphans", {"rows_with_unread_bytes": 2}, True),  # backlog item 79 (cdexp f24224f): its summary's too
    ("journal", {"rows_with_unread_bytes": 2}, False),
])
def test_the_job_says_how_many_rows_hold_unread_sectors(analysis, summary, given):
    out = srv._unread_note(analysis, summary)
    assert out == ({"unread_bytes_rows": 2, "unread_bytes_note": srv.UNREAD_BYTES_NOTE} if given else {})


def test_the_note_says_the_hash_is_not_the_files_and_names_its_where():
    note = srv.UNREAD_BYTES_NOTE
    assert "never the file's own" in note and json.dumps(srv.UNREAD_BYTES_WHERE) in note and EVIDENCE not in note
    assert srv.UNREAD_BYTES_WHERE == {"unread_bytes": {"gt": 0}}
    assert set(srv.UNREAD_BYTES_TOP) == {"unread_bytes_rows", "unread_bytes_rows_at_least", "unread_bytes_note"}


async def test_a_finished_job_leads_with_the_count_and_is_flagged(monkeypatch):
    _job(monkeypatch, UDF_ROWS, "udf-history", ["udf-history", "udf-history-unread-bytes"],
         summary={"rows_with_unread_bytes": 1, "notes": []})
    out = await srv._finished(_done("udf-history"))
    assert list(out)[:2] == ["unread_bytes_rows", "unread_bytes_note"] and out["unread_bytes_rows"] == 1
    assert {"flag": "unread_bytes_rows", "count": 1} in srv._flag_checked["1-1"]
    assert srv.FLAG_NOTES["unread_bytes_rows"] == srv.UNREAD_BYTES_NOTE


async def test_the_started_result_leads_with_the_count(call, monkeypatch):
    _job(monkeypatch, UDF_ROWS, "udf-history", ["udf-history", "udf-history-unread-bytes"],
         summary={"rows_with_unread_bytes": 1, "notes": []})
    started_job = {"id": "1-1", "kind": "analysis", "status": "done", "analysis": "udf-history", "disk": "pc",
                   "volume": "2", "result": {"rows": 3}}

    async def post(*segments, body=None):
        return {"job": {**started_job, "id": 1}}

    async def with_job(started):
        return {"job": started_job}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", with_job)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="udf-history")
    assert list(out)[1:3] == ["unread_bytes_rows", "unread_bytes_note"]


async def test_each_page_names_its_rows_with_unread_sectors(call, monkeypatch):
    _job(monkeypatch, UDF_ROWS, "udf-history", ["udf-history"], summary={"rows_with_unread_bytes": 1, "notes": []})
    first = await call("cdexp_job_results", job_id="1-1")
    assert first["unread_bytes_rows"] == 1 and list(first).index("unread_bytes_rows") < list(first).index("rows")
    assert first["unread_bytes_shown"] == [0] and first["unread_bytes_shown_note"] == srv.UNREAD_SHOWN_NOTE
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert "unread_bytes_rows" not in later and "unread_bytes_shown" not in later
    # columns that leave unread_bytes out still name the rows (from the rows' every column)
    narrow = await call("cdexp_job_results", job_id="1-1", columns=["path", "sha256"])
    assert narrow["unread_bytes_shown"] == [0]
    assert srv._unread_shown("doc-meta", UDF_ROWS) == {}  # backlog item 73: every recovery kind marks them


async def test_match_hashes_marks_the_groups_and_keeps_them_out_of_the_same_file_counts(call, monkeypatch):
    a, b = "a" * 64, "b" * 64
    _hash_jobs(monkeypatch, {"1": [{"path": "/x", "size": 1, "sha256": a, "unread_bytes": 512},
                                   {"path": "/y", "size": 1, "sha256": b}],
                             "2": [{"path": "/x", "size": 1, "sha256": a},
                                   {"path": "/y", "size": 1, "sha256": b, "unread_bytes": 0}]})
    srv._runs.update({"1-1": ("pc", "1", "udf-history", {}), "1-2": ("pc", "2", "udf-history", {})})
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    by_hash = {g["sha256"]: g for g in out["groups"]}
    assert by_hash[a]["unread_rows"] == 1 and "unread_rows" not in by_hash[b]
    assert [r.get("unread_bytes") for r in by_hash[a]["rows"]] == [512, None]
    assert all("unread_bytes" not in r for r in by_hash[b]["rows"])
    assert out["groups_across_jobs"] == 1 and out["groups_with_unread_bytes"] == 1
    assert out["groups_across_jobs_with_unread_bytes"] == 1 and out["unread_bytes_note"] == srv.UNREAD_HASH_NOTE
    flag = srv._tool_flags[("match_hashes", "1-1", "1-2")]
    assert flag["count"] == 1


async def test_match_hashes_without_unread_rows_says_nothing_of_them(call, monkeypatch):
    a = "a" * 64
    _hash_jobs(monkeypatch, {"1": [{"path": "/x", "size": 1, "sha256": a}], "2": [{"path": "/x", "size": 1,
                                                                                    "sha256": a}]})
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert out["groups_across_jobs"] == 1 and "groups_with_unread_bytes" not in out and "unread_bytes_note" not in out


def test_a_match_placed_in_a_row_with_unread_sectors_says_so():
    rows = [{"path": "/a", "kind": "file", "size": 2048, "data_runs": "4096+2048", "contents": "recorded",
             "unread_bytes": 512},
            {"path": "/b", "kind": "file", "size": 2048, "data_runs": "8192+2048", "contents": "recorded",
             "unread_bytes": 0}]
    matches = [{"offset": 4100}, {"offset": 8200}]
    counts = srv._place_recovered({"base": None, "analysis": "udf-history"}, rows, matches, 10 ** 6)
    assert counts["unread"] == 1
    assert matches[0]["recovered"][0]["unread_bytes"] == 512 and "unread_bytes" not in matches[1]["recovered"][0]


@pytest.mark.parametrize("unread, noted", [(512, True), (0, False)])
async def test_recovered_in_gives_the_unread_note(monkeypatch, unread, noted):
    rows = [{"path": "/a", "kind": "file", "size": 2048, "data_runs": "4096+2048", "contents": "recorded",
             "unread_bytes": unread}]

    async def get(*segments, params=None):
        return {"total": 1, "rows": rows}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await srv._recovered_in({"id": "1-1", "number": "1", "analysis": "udf-history", "volume": "0",
                                   "base": None}, [{"offset": 4100}], 10 ** 6)
    assert (out.get("unread_bytes_note") == srv.RECOVERED_UNREAD_NOTE) is noted
    assert srv.UNREAD_NOTE_ROOM > len(srv.RECOVERED_UNREAD_NOTE)


UNREAD_JOBS = {"1-2": {"kind": "udf-history", "rows": [
    {"data_runs": "4096+2048;20000+100", "unread_bytes": 512}, {"data_runs": "8192+2048", "unread_bytes": 0},
    {"data_offset": 30000, "size": 100, "unread_bytes": "7"}]}}


@pytest.mark.parametrize("spans, rows, jobs", [
    ([(4096, 10)], 1, ["1-2"]),  # inside the first row's first run
    ([(20050, 10)], 1, ["1-2"]),  # its second run
    ([(6143, 1)], 1, ["1-2"]),  # the run's last byte
    ([(6144, 10)], 0, []),  # just past it
    ([(4000, 96)], 0, []),  # ends just before it
    ([(8192, 100)], 0, []),  # a row with none unread
    ([(30050, 1)], 1, ["1-2"]),  # data_offset and size, unread_bytes as decimal text
    ([(4096, 10), (30000, 1)], 2, ["1-2"]),
    ([(5000, 0)], 0, []),  # nothing read, inside a run
])
async def test_a_range_in_a_row_with_unread_sectors_says_so(monkeypatch, spans, rows, jobs):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    _cdexp_jobs(monkeypatch, UNREAD_JOBS)
    out = await srv._unread_overlap("pc", "1", spans)
    if rows:
        assert out == {"unread_rows_overlapped": rows, "unread_rows_jobs": jobs,
                       "unread_rows_note": srv.RANGE_UNREAD_NOTE}
    else:
        assert out == {}


async def test_the_range_check_needs_the_feature_a_volume_and_a_done_job_there(monkeypatch):
    _cdexp_jobs(monkeypatch, UNREAD_JOBS)
    _declares(monkeypatch)
    assert await srv._unread_overlap("pc", "1", [(4096, 10)]) == {}
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    # a disk range: the rows' volume offsets need their volume's start (tests/test_backlog7172.py); not known here
    assert await srv._unread_overlap("pc", "", [(4096, 10)]) == {
        "unread_rows_unchecked": ["1-2"], "unread_rows_unchecked_note": srv.RANGE_UNREAD_UNCHECKED}
    assert await srv._unread_overlap("pc", "2", [(4096, 10)]) == {}  # another volume
    assert await srv._unread_overlap("other", "1", [(4096, 10)]) == {}
    _cdexp_jobs(monkeypatch, {"1-2": {**UNREAD_JOBS["1-2"], "status": "running"}})
    assert await srv._unread_overlap("pc", "1", [(4096, 10)]) == {}
    _cdexp_jobs(monkeypatch, {"1-2": {**UNREAD_JOBS["1-2"], "kind": "fat-orphans"}})
    assert await srv._unread_overlap("pc", "1", [(4096, 10)]) == {}


async def test_the_range_check_reads_each_job_once_and_says_what_it_could_not_read(monkeypatch):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    asked = _cdexp_jobs(monkeypatch, UNREAD_JOBS)
    await srv._unread_overlap("pc", "1", [(4096, 10)])
    await srv._unread_overlap("pc", "1", [(4096, 10)])
    assert asked == ["2"]  # kept per job
    _cdexp_jobs(monkeypatch, {"1-3": UNREAD_JOBS["1-2"]}, total_extra=srv.RECOVERED_ROWS_MAX)  # too many rows
    out = await srv._unread_overlap("pc", "1", [(4096, 10)])
    assert out == {"unread_rows_unchecked": ["1-3"], "unread_rows_unchecked_note": srv.RANGE_UNREAD_UNCHECKED}
    _cdexp_jobs(monkeypatch, {"1-4": UNREAD_JOBS["1-2"]}, fail="4")
    assert await srv._unread_overlap("pc", "1", [(4096, 10)]) == {}  # an error: a pointer only
    srv._forget_jobs({"1-2"})
    assert "1-2" not in srv._unread_extents


async def test_the_range_check_gives_up_at_its_time(monkeypatch):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    _cdexp_jobs(monkeypatch, UNREAD_JOBS)
    monkeypatch.setattr(srv, "UNREAD_CHECK_SECONDS", -1.0)
    out = await srv._unread_overlap("pc", "1", [(4096, 10)])
    assert out == {"unread_rows_unchecked": ["1-2"], "unread_rows_unchecked_note": srv.RANGE_UNREAD_UNCHECKED}
    assert "1-2" not in srv._unread_extents  # nothing kept from a check that did not finish


async def test_hash_range_carries_the_check(call, monkeypatch):
    async def require(feature, since=""):
        return None

    async def hash_one(*args, **kwargs):
        return {"offset": 4096, "length": 10, "sha256": "x"}

    seen = []

    async def overlap(disk, volume, spans):
        seen.append((disk, volume, spans))
        return {"unread_rows_overlapped": 1}

    monkeypatch.setattr(srv, "_require", require)
    monkeypatch.setattr(srv, "_hash_one", hash_one)
    monkeypatch.setattr(srv, "_unread_overlap", overlap)
    _declares(monkeypatch)  # an older cdexp, without unread-route (backlog item 73): the rows' overlap
    out = await call("cdexp_hash_range", disk="pc", volume="1", offset="4096", length=10)
    assert out["unread_rows_overlapped"] == 1 and seen == [("pc", "1", [(4096, 10)])]
    await call("cdexp_hash_range", disk="pc", volume="1", runs="4096+10;8192+5")
    assert seen[-1] == ("pc", "1", [(4096, 10), (8192, 5)])


def test_export_range_records_the_check_in_its_logs():
    import inspect
    source = inspect.getsource(srv.cdexp_export_range)
    assert "noted.update(await _range_unread(disk, volume, spans))" in source
    # noted rides in the export record, the file record and the result
    assert source.count("**noted") == 3


def test_the_udf_help_names_unread_bytes():
    help_ = srv.ANALYSIS_HELP["udf-history"]
    for words in ("udf-history-unread-bytes", "unread_bytes", "never the file's", "rows_with_unread_bytes",
                  "groups_across_jobs"):
        assert words in help_


# -- 65: commit ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer, shown", [({"commit": "a" * 40}, "a" * 40), ({"commit": None}, None),
                                           ({"commit": "A" * 40}, None), ({"commit": "a" * 39}, None),
                                           ({"commit": EVIDENCE}, None), ({"commit": 5}, None), ({}, "absent")])
async def test_server_info_gives_cdexps_commit(call, monkeypatch, answer, shown):
    async def get(*segments, params=None):
        return {"version": "1", "find_limit": 5000, "ls_limit": 1000, "features": [], **answer}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_server_info")
    if shown == "absent":
        assert "commit" not in out
    else:
        assert out["commit"] == shown


def test_the_harness_records_cdexps_commit_beside_the_model():
    text = (ROOT / "evals/realworld/run.sh").read_text()
    assert "about.commit()" in text and '"$OUT/cdexp-commit.txt"' in text


def _harness(tmp_path, python: str):
    import subprocess
    fake = tmp_path / "bin" / "cdexp"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\nexit 3\n", newline="\n")  # fails at once past the check
    fake.chmod(0o755)
    beside = tmp_path / "bin" / "python"
    beside.write_text(python, newline="\n")
    beside.chmod(0o755)
    posix_shell_only()
    return subprocess.run(["sh", str(ROOT / "evals/realworld/run.sh"), str(tmp_path / "out")], capture_output=True,
                          text=True, timeout=60, env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
                                                      "CDEXP_MCP_CDEXP": str(fake), "CASES": "hacking-case"})


@pytest.mark.parametrize("printed, kept", [("b" * 40, "b" * 40), ("", "unknown"), ("B" * 40, "unknown"),
                                           ("b" * 41, "unknown"), ("b" * 39, "unknown"), ("x y", "unknown")])
def test_the_harness_writes_the_commit_cdexps_python_gives(tmp_path, printed, kept):
    # A python beside cdexp that holds every reader, and prints this for about.commit()
    script = f"#!/bin/sh\ncase \"$*\" in *about*) printf '%s\\n' '{printed}' ;; esac\nexit 0\n"
    run = _harness(tmp_path, script)
    assert run.returncode == 3, run.stderr
    assert (tmp_path / "out" / "cdexp-commit.txt").read_text() == kept + "\n"
    assert (tmp_path / "out" / "model.txt").exists()


def test_the_harness_writes_unknown_when_the_commit_cannot_be_read(tmp_path):
    script = "#!/bin/sh\ncase \"$*\" in *about*) exit 1 ;; esac\nexit 0\n"
    run = _harness(tmp_path, script)
    assert run.returncode == 3 and (tmp_path / "out" / "cdexp-commit.txt").read_text() == "unknown\n"


# -- 65: help for cdexp's new wording ------------------------------------------------------------------------------------

def test_the_help_names_cdexps_newer_words():
    assert "negative" in srv.ANALYSIS_HELP["doc-meta"] and "452ecab" in srv.ANALYSIS_HELP["doc-meta"]
    assert "counts Word last stored" in srv.ANALYSIS_HELP["doc-meta"]
    assert "86b90b8" in srv.ANALYSIS_HELP["browser-history"] and "its UTC" in srv.ANALYSIS_HELP["browser-history"]
    for text in (srv.XP_DHCP_1007_WHY, srv.EVTX_IDS_NOTE):
        assert "names no adapter" in text and "match the MAC to an adapter" in text
    assert len(srv.ANALYSIS_HELP["evtx"]) < 1300


# -- 67: likely_older ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("order, likely", [
    ({"older": None, "likely_older": "A"}, "A"),
    ({"older": None, "likely_older": "B", "images_older": "A"}, "B"),
    ({"older": "A", "likely_older": "B"}, None),  # cdexp gives it only beside older null
    ({"older": None, "likely_older": "C"}, None),
    ({"older": None, "likely_older": EVIDENCE}, None),
    ({"older": None}, None),
])
def test_likely_older_is_shown_as_an_inference(order, likely):
    out = srv._images_older("diff", {"sides_order": order})
    if likely:
        assert out["likely_older"] == likely
        assert out["likely_older_note"] == srv.LIKELY_OLDER_NOTE.format(side=likely)
        assert "inference" in out["likely_older_note"] and "swaps nothing" in out["likely_older_note"]
    else:
        assert "likely_older" not in out and "likely_older_note" not in out
    assert ("images_older_note" in out) is (order.get("images_older") in ("A", "B") and order["older"] is None)
    assert srv._images_older("mail-diff", {"sides_order": order}) == {}


def test_older_first_never_swaps_on_likely_older():
    srv._job_options["1-1"] = {"older_first": True, "other_disk": "b", "other_volume": "9"}
    srv._runs["1-1"] = ("a", "1", "diff", srv._job_options["1-1"])
    rows = [{"path": "/x", "change": "removed"}, {"path": "/y", "change": "added"}]
    summary = {"sides_order": {"older": None, "likely_older": "B", "swapped": False}}
    groups = srv._diff_groups(rows, "1-1", summary)
    assert [place for _, place in groups] == [None, ("b", "9")]
    assert srv._diff_roots(summary, {"older_first": True, "root_a": "/r", "root_b": "/s"}) == ("/r", "/s")
    # and where swapped is not said, nothing is placed, likely_older or not
    assert srv._diff_groups(rows, "1-1", {"sides_order": {"older": None, "likely_older": "B"}}) is None


def test_the_diff_help_names_likely_older():
    help_ = srv.ANALYSIS_HELP["diff"]
    assert "diff-likely-older" in help_ and "likely_older" in help_ and "older_first: true does not swap on it" in help_  # cdexp 09c4ece8: "likely" does


# -- 68: prefetch list --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("options, refused", [
    ({"list": True}, None), ({"list": False, "files": True}, None), ({"list": True, "files": False}, None),
    ({"list": "true"}, "prefetch list: true or false"), ({"list": 1}, "prefetch list: true or false"),
    ({"list": True, "files": True}, "cannot give files"),
])
def test_prefetch_list_is_a_boolean_and_not_with_files(options, refused):
    if refused:
        with pytest.raises(srv.ToolError, match=refused):
            srv._check_options("prefetch", options, set())
    else:
        srv._check_options("prefetch", options, set())
    assert "list" in srv.ANALYSIS_OPTIONS["prefetch"]


async def test_prefetch_list_needs_the_feature_and_starts_on_a_large_volume(call, monkeypatch):
    started = _runs(monkeypatch, 64 << 30, [*NEW, "prefetch-list"], 300)
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", options={"list": True})
    assert started == [{"list": True}] and "cost_note" not in out
    _runs(monkeypatch, 64 << 30, NEW, 300)
    with pytest.raises(ToolFailed, match="no prefetch-list support .*910128a"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", options={"list": True})
    started = _runs(monkeypatch, 64 << 30, NEW, 300)
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", options={"list": False, "name": "a*"})
    assert started == [{"list": False, "name": ["a*"]}]  # false needs no feature


@pytest.mark.parametrize("declared", [True, False])
async def test_the_refusal_points_at_the_list_where_cdexp_declares_it(call, monkeypatch, declared):
    started = _runs(monkeypatch, 64 << 30, [*NEW, *(["prefetch-list"] if declared else [])], 300)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch")
    text = str(refused.value)
    assert not started
    assert (srv.PREFETCH_LIST_ONLY in text) is declared and (srv.PREFETCH_NAMES_ONLY in text) is not declared
    assert text.index(srv.PREFETCH_LIST_ONLY if declared else srv.PREFETCH_NAMES_ONLY) < text.index(
        srv.PREFETCH_ANYWAY)
    assert '{"list": true}' in srv.PREFETCH_LIST_ONLY and "cdexp_find" not in srv.PREFETCH_LIST_ONLY


@pytest.mark.parametrize("declared", [True, False])
async def test_the_cost_note_points_at_the_list_where_declared(monkeypatch, declared):
    _declares(monkeypatch, *(["prefetch-list"] if declared else []))
    note = await srv._cost_note("meta", "0", "prefetch", {})
    assert note.startswith(srv.COST_NOTES["prefetch"]) and (srv.PREFETCH_LIST_COST in note) is declared
    assert await srv._cost_note("meta", "0", "prefetch", {"list": True}) is None


async def test_a_list_job_gets_no_files_or_rows_note_while_it_runs(call, monkeypatch):
    features = [*NEW, "prefetch-list", "prefetch-files", "prefetch-only-here"]
    _runs(monkeypatch, 1 << 30, features)
    listed = await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", options={"list": True})
    assert "files_note" not in listed and "rows_note" not in listed
    read = await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", options={"path": "/a.pf"})
    assert read["files_note"] == srv.PREFETCH_FILES_STARTED_NOTE and read["rows_note"] == srv.PREFETCH_ROWS_LATE_NOTE


@pytest.mark.parametrize("options, summary, kept", [({}, {"files": 100}, True), ({"list": True}, {"files": 100}, False),
                                                    ({}, {"files": 100, "listed_only": True}, False),
                                                    ({"list": False}, {"files": 100}, True)])
def test_a_list_job_keeps_no_prefetch_pace(options, summary, kept):
    srv._job_options["1-5"] = options
    srv._keep_prefetch_pace({"id": "1-5", "disk": "pc", "started": 100.0, "finished": 400.0}, 100, summary)
    assert ("pc" in srv._prefetch_pace) is kept


def test_a_list_run_covers_no_read_and_says_what_it_was_limited_by():
    offered = {"disk": "pc", "volume": "1", "kind": "prefetch"}
    assert not srv._covered(offered, [("pc", "1", "prefetch", {"list": True})])
    assert srv._covered(offered, [("pc", "1", "prefetch", {"list": False})])
    assert srv._covered({**offered, "options": {"list": True}}, [("pc", "1", "prefetch", {"list": True})])
    note = srv._narrower_note(offered, [("pc", "1", "prefetch", {"list": True})], "x")
    assert "by `list` (to only the file list, reading no file)" in note
    assert "list" not in srv.NOT_NARROWING and "list" not in srv.COVERING_EXTRAS


def test_the_prefetch_help_names_the_lists_columns_and_its_times_as_a_guide():
    help_ = srv.ANALYSIS_HELP["prefetch"]
    for words in ("prefetch-list", "910128a", "file_created", "file_modified", "a guide", "not run times",
                  "not with files", "never refused for its cost"):
        assert words in help_, words


# -- 69: nonzero-map live on APFS ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("summary, numbers", [
    (MAP_SUMMARY, True), ({**MAP_SUMMARY, "live_not_available": "apfs"}, False),
    ({**MAP_SUMMARY, "live_not_available": "no file system"}, False), ({**MAP_SUMMARY, "live": False}, True),
])
def test_a_map_saying_live_is_not_available_offers_no_live(summary, numbers):
    assert (srv._nonzero_live_numbers(summary) is not None) is numbers


@pytest.mark.parametrize("fs_type, has", [("apfs", False), ("ntfs", True), ("xfs", True), (None, True)])
async def test_the_locatable_need_is_every_file_system_but_apfs(monkeypatch, fs_type, has):
    _declares(monkeypatch)  # a cdexp that does not declare apfs-extents (backlog item 77: with it, APFS too)
    _generation(monkeypatch)
    _fs(monkeypatch, fs_type)
    assert await srv._volume_check("pc", "1", "locatable") is has
    assert ((await srv.client.generation(), "pc", "1", "locatable") in srv._has_cache) is (fs_type is not None)
    assert srv.NEEDS["nonzero-live"] == ("indexed", "locatable")


@pytest.mark.parametrize("fs_type, offered", [("apfs", 0), ("ext4", 1)])
async def test_no_live_offer_on_apfs(monkeypatch, fs_type, offered):
    _job(monkeypatch, MAP_ROWS, "nonzero-map", ["nonzero-map", "nonzero-live"], Volume(), summary=MAP_SUMMARY)
    _generation(monkeypatch)
    _fs(monkeypatch, fs_type)
    srv._job_options["1-1"] = {}
    assert len(_live_calls(await srv._finished(_done("nonzero-map")))) == offered


LIVE_ROWS = [{"offset": 0, "length": 100, "live_bytes": 0}]


@pytest.mark.parametrize("summary, fs_type, bounds", [
    ({}, "ntfs", True), ({"live_not_available": "apfs"}, "ntfs", False), ({"live": False}, "ntfs", False),
    ({}, "apfs", False), ({"live": True}, None, True),
])
async def test_not_recovered_gives_no_live_bounds_where_no_file_is_placed(monkeypatch, summary, fs_type, bounds):
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": LIVE_ROWS},
                              "1-2": {"kind": "udf-history", "rows": [{"data_runs": "0+40"}]}})
    _fs(monkeypatch, fs_type)
    out = await srv._not_recovered(MAP_JOB, summary)
    assert out["not_recovered"]["bytes"] == 60
    assert ("not_live" in out["not_recovered"]) is bounds and ("not_live_note" in out) is bounds


async def test_a_broken_file_system_lookup_keeps_the_bounds(monkeypatch):
    async def broken(disk, volume):
        raise RuntimeError("x")

    monkeypatch.setattr(srv, "_fs_type", broken)
    assert await srv._live_unplaced("pc", "1", {}) is False
    assert await srv._live_unplaced("pc", "1", {"live_not_available": "apfs"}) is True
    assert await srv._live_unplaced_note("pc", "1", {"live_bytes": 0}) == {}


@pytest.mark.parametrize("summary, fs_type, noted", [
    ({"live_bytes": 0, "not_live_bytes": 10}, "apfs", True),
    ({"live_bytes": 0, "live_not_available": "apfs"}, "apfs", False),  # d6f6a47 says so itself
    ({"live_bytes": 0}, "ntfs", False),
    ({"scanned_from": 0}, "apfs", False),  # a map without live
    (None, "apfs", False),
])
async def test_an_older_cdexps_live_0_on_apfs_is_said_to_be_no_finding(monkeypatch, summary, fs_type, noted):
    _declares(monkeypatch)  # no apfs-extents (backlog item 77)
    _fs(monkeypatch, fs_type)
    out = await srv._live_unplaced_note("pc", "1", summary)
    assert out == ({"live_note": srv.NONZERO_LIVE_UNPLACED_NOTE} if noted else {})


async def test_the_note_rides_on_the_finished_map_and_its_first_page(call, monkeypatch):
    summary = {**MAP_SUMMARY, "live_bytes": 0, "not_live_bytes": 8192}
    _job(monkeypatch, [{**MAP_ROWS[0], "live_bytes": 0}], "nonzero-map", ["nonzero-map", "nonzero-live"], Volume(),
         summary=summary)
    _generation(monkeypatch)
    _fs(monkeypatch, "apfs")
    assert (await srv._finished(_done("nonzero-map")))["live_note"] == srv.NONZERO_LIVE_UNPLACED_NOTE
    srv._runs["1-1"] = ("pc", "2", "nonzero-map", {})
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["live_note"] == srv.NONZERO_LIVE_UNPLACED_NOTE
    assert "live_note" not in await call("cdexp_job_results", job_id="1-1", offset=1)


def test_the_map_help_says_where_folders_count_live():
    help_ = srv.ANALYSIS_HELP["nonzero-map"]
    assert "NTFS, UDF, ext and XFS" in help_ and "without it only files' count there" in help_  # item 77: FAT, exFAT
    assert "live_not_available" in help_ and "no live is offered on APFS" in help_


# -- 70: pages within the budget; one .lnk listing ------------------------------------------------------------------------

async def test_a_page_whose_notes_pass_the_budget_gives_rows_back(call, monkeypatch):
    rows = [{"n": i, "t": "y" * 300} for i in range(400)]
    _job(monkeypatch, rows, "evtx", ["evtx"])
    _generation(monkeypatch)
    where = {"t": {"any": ["y" * 60 + str(i) for i in range(99)] + ["y"]}}
    out = await call("cdexp_job_results", job_id="1-1", where=where, limit=400)
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET
    assert out["stopped"] == "page_budget" and out["next_offset"] == len(out["rows"])
    assert out["next_page"]["offset"] == len(out["rows"]) and out["next_page"]["where"] == where
    assert f"holds {len(out['rows'])} of the 400" in out["stopped_note"]


async def test_the_refit_says_again_what_it_says_of_the_rows_kept(call, monkeypatch):
    rows = [{"path": f"/{i}.doc", "kind": "file", "size": 1, "unread_bytes": 1, "t": "y" * 300} for i in range(300)]
    _job(monkeypatch, rows, "udf-history", ["udf-history"])
    _generation(monkeypatch)
    kept_notes = {}

    real = srv._unread_shown

    def unread_shown(analysis, shown):
        kept_notes[len(shown)] = True
        return real(analysis, shown)

    monkeypatch.setattr(srv, "_unread_shown", unread_shown)
    # A large fixed note added after the fit, which takes the page past the budget unless rows are given back
    monkeypatch.setattr(srv, "_journal_listed", lambda *a: {"big_note": "z" * 3000})
    out = await call("cdexp_job_results", job_id="1-1", limit=300)
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET and out["big_note"] == "z" * 3000
    assert out["unread_bytes_shown"] == list(range(len(out["rows"])))
    assert len(kept_notes) == 2  # said of the first fit, then again of the rows kept
    assert out["next_offset"] == len(out["rows"]) and out["next_page"]["offset"] == len(out["rows"])
    assert out["stopped"] == "page_budget"
    # the plain page's next_offset recorded is the one given
    assert srv._plain_pages["1-1"] == {len(out["rows"])}


async def test_a_page_within_the_budget_is_left_as_it_is(call, monkeypatch):
    rows = [{"n": i} for i in range(10)]
    _job(monkeypatch, rows, "evtx", ["evtx"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", limit=5)
    assert len(out["rows"]) == 5 and out["next_offset"] == 5 and "stopped" not in out


async def test_one_row_too_large_with_its_notes_is_kept(call, monkeypatch):
    _job(monkeypatch, [{"n": 0, "t": "y" * 30000}, {"n": 1}], "evtx", ["evtx"])
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "_journal_listed", lambda *a: {"big_note": "z" * 20000})
    out = await call("cdexp_job_results", job_id="1-1", limit=2)
    assert len(out["rows"]) == 1 and out["big_note"] == "z" * 20000  # never a note given back


async def test_lnk_alls_cost_reads_the_listing_once(monkeypatch):
    calls = []

    async def listing(disk, volume):
        calls.append((disk, volume))
        return ["/Users/a/Desktop/a.lnk", "/Windows/b.lnk"]

    async def place(disk):
        return "remote"

    async def never(*args):
        raise AssertionError("a second find")

    monkeypatch.setattr(srv, "_lnk_listing", listing)
    monkeypatch.setattr(srv, "_lnk_files", never)
    monkeypatch.setattr(srv, "_disk_place", place)
    words = await srv._lnk_all_cost("pc", "1", 1)
    assert calls == [("pc", "1")] and "Desktop 1, Windows' own folders 1" in words  # r1212: /Windows is its own kind and "cost: 2 .lnk file(s)" in words


def test_no_new_text_names_an_evaluation_case():
    for text in (srv.UNREAD_BYTES_NOTE, srv.UNREAD_HASH_NOTE, srv.RECOVERED_UNREAD_NOTE, srv.RANGE_UNREAD_NOTE,
                 srv.LIKELY_OLDER_NOTE, srv.PREFETCH_LIST_ONLY, srv.PREFETCH_LIST_COST, srv.PREFETCH_LIST_FILES,
                 srv.NONZERO_LIVE_UNPLACED_NOTE, srv.UNREAD_SHOWN_NOTE, srv.RANGE_UNREAD_UNCHECKED):
        assert not re.search(r"rm3|rm#|USB|leakage|r1113|round", text, re.IGNORECASE), text
