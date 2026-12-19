"""Round r1112 (2026-11-12): the server fixes from its friction.

1. lnk-all's cost: a finished job's own pace is kept before its next_calls are built, and offered_not_run builds the
   cost words again when it lists an offer.
2. nonzero-map beside recovery jobs: the non-zero bytes no recovered row places a file in (not_recovered).
3. A where eq or in that matched nothing gives the column's text values seen (where_values_seen, under _untrusted).
4. where tests take case_sensitive.
5. explorer: value brings text, and text is its substance.
6. evtx and clock-changes notes saying a record could not be decoded: chunks_not_decoded, its note and a flag.
8. cdexp_registry's value_names without subkey_values chooses among the key's own values."""
from __future__ import annotations

import random

import pytest
from conftest import ToolFailed
from test_batchC import _lnk_place
from test_r1110c import LNK_ROWS
from test_round26 import _done, _job
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_search_pace", "_files_run", "_file_seconds", "_lnk_pace", "_nonzero_pace",
                 "_probed_pace", "_has_cache", "_has_facts", "_cost_tokens", "_probe_failed", "_offers", "_job_offers",
                 "_job_wanted", "_flag_checked", "_results_read", "_row_counts_cache", "_not_recovered_kept",
                 "_where_matched", "_plain_pages", "_read_as_next", "_prefetch_pace"):
        monkeypatch.setattr(srv, name, {})


# -- 1: lnk-all's cost ------------------------------------------------------------------------------------------------

def _lnk_why(out: dict) -> str:
    return next(c["why"] for c in out["next_calls"] if c["arguments"].get("kind") == "lnk")


async def test_a_finished_lnk_jobs_first_offer_is_priced_at_its_own_pace(monkeypatch):
    _job(monkeypatch, LNK_ROWS, "lnk", ["lnk", "lnk-coverage"], place=("pc", "1"), summary={"files": 10, "elsewhere": 13})
    _generation(monkeypatch)
    _lnk_place(monkeypatch, 300)
    srv._job_options["1-1"] = {}
    out = await srv._finished({**_done("lnk", volume="1"), "started": 100.0, "finished": 101.0})
    why = _lnk_why(out)
    assert "at 0.1 s a file (measured on this volume by an earlier lnk job here): an estimated under a minute" in why
    assert "typical over a network" not in why and srv.LNK_ALL_COST_LONG not in why


@pytest.mark.parametrize("analysis, keeper", [("lnk", "_keep_lnk_pace"), ("prefetch", "_keep_prefetch_pace"),
                                              ("nonzero-map", "_keep_nonzero_pace")])
async def test_each_pace_is_kept_before_the_jobs_next_calls_are_built(monkeypatch, analysis, keeper):
    _job(monkeypatch, [{"offset": 0, "length": 1}], analysis, [analysis], place=("pc", "1"), summary={"files": 10})
    _generation(monkeypatch)
    order: list[str] = []

    def keep(*args, **kwargs):
        order.append("pace")

    async def calls(*args, **kwargs):
        order.append("calls")
        return {}

    monkeypatch.setattr(srv, keeper, keep)
    monkeypatch.setattr(srv, "_job_next_calls", calls)
    await srv._finished(_done(analysis, volume="1"))
    assert order == ["pace", "calls"]


def _listing(monkeypatch):
    _generation(monkeypatch)

    async def none():
        return []

    async def never(arguments):
        return False

    monkeypatch.setattr(srv, "_runs_known", none)
    monkeypatch.setattr(srv, "_not_worth_offering", never)


LNK_ALL = {"disk": "pc", "volume": "1", "kind": "lnk", "options": {"all": True}}


async def _offer(why_tail: str = "") -> str:
    prefix = srv.NEXT_WHY["lnk-all"].format(n=13)
    cost = await srv._cost_words("lnk-all", "pc", "1", 13)
    call = {"tool": "cdexp_run_analysis", "arguments": LNK_ALL, "why": prefix + cost + why_tail}
    await srv._remember_offers([call], "1-1", {srv._offer_key(LNK_ALL): ("lnk-all", 13, prefix, cost)})
    return cost


async def test_offered_not_run_builds_lnk_alls_cost_again_at_the_pace_known_now(monkeypatch):
    _listing(monkeypatch)
    _lnk_place(monkeypatch, 300)
    old = await _offer(". a narrower run's words")
    assert "1.2 s a file" in old and "6 minutes" in old
    listed = await srv._offered_not_run()
    assert listed[0]["why"] == srv.NEXT_WHY["lnk-all"].format(n=13) + old + ". a narrower run's words"
    srv._lnk_pace[("pc", "1")] = (0.2, 1.0)
    listed = await srv._offered_not_run()
    assert listed == [{**{k: v for k, v in LNK_ALL.items()}, "why": srv.NEXT_WHY["lnk-all"].format(n=13)
                       + await srv._cost_words("lnk-all", "pc", "1", 13) + ". a narrower run's words"}]
    assert "at 0.2 s a file (measured on this volume" in listed[0]["why"] and "1 minute" in listed[0]["why"]
    assert srv.OFFER_COST not in listed[0] and srv.OFFER_COST in next(iter(srv._offers.values()))


async def test_an_offer_whose_cost_cannot_be_built_again_keeps_its_words(monkeypatch):
    _listing(monkeypatch)
    _lnk_place(monkeypatch, 300)
    old = await _offer()

    async def broken(*args):
        raise RuntimeError("x")

    monkeypatch.setattr(srv, "_cost_words", broken)
    assert old in (await srv._offered_not_run())[0]["why"]

    async def empty(*args):
        return ""

    monkeypatch.setattr(srv, "_cost_words", empty)
    assert old in (await srv._offered_not_run())[0]["why"]


async def test_a_why_that_does_not_hold_its_cost_words_is_listed_as_offered(monkeypatch):
    _listing(monkeypatch)
    _lnk_place(monkeypatch, 300)
    call = {"tool": "cdexp_run_analysis", "arguments": LNK_ALL, "why": "other words"}
    await srv._remember_offers([call], None, {srv._offer_key(LNK_ALL): ("lnk-all", 13, "x", "; cost: y")})
    srv._lnk_pace[("pc", "1")] = (0.2, 1.0)
    assert (await srv._offered_not_run())[0]["why"] == "other words"
    assert srv.OFFER_COST not in next(iter(srv._offers.values()))


async def test_the_first_offer_is_kept_and_only_whys_with_paces_are_rebuilt(monkeypatch):
    _listing(monkeypatch)
    evtx = {"disk": "pc", "volume": "1", "kind": "evtx"}
    await srv._remember_offers([{"tool": "cdexp_run_analysis", "arguments": evtx, "why": "first"}], None)
    await srv._remember_offers([{"tool": "cdexp_run_analysis", "arguments": evtx, "why": "second"}], None)
    assert await srv._offered_not_run() == [{**evtx, "why": "first"}]
    assert srv.REBUILT_COSTS == frozenset({"lnk-all"})


async def test_the_offered_call_remembers_its_cost_words(call, monkeypatch):
    _job(monkeypatch, LNK_ROWS, "lnk", ["lnk", "lnk-coverage"], place=("pc", "1"), summary={"elsewhere": 13})
    _generation(monkeypatch)
    _lnk_place(monkeypatch, 300)
    out = await call("cdexp_job_results", job_id="1-1")
    why = _lnk_why(out)
    kept = next(iter(srv._offers.values()))
    assert kept["why"] == why and kept[srv.OFFER_COST][0] == "lnk-all" and kept[srv.OFFER_COST][1] == 13
    assert why == kept[srv.OFFER_COST][2] + kept[srv.OFFER_COST][3]
    assert srv.OFFER_COST not in out["next_calls"][0]


# -- 2: nonzero-map beside recovery jobs ------------------------------------------------------------------------------

def _brute(runs, covered):
    held = {b for s, e in covered for b in range(s, e)}
    left = sorted({b for s, e in runs for b in range(s, e)} - held)
    out = []
    for b in left:
        if out and out[-1][1] == b:
            out[-1] = (out[-1][0], b + 1)
        else:
            out.append((b, b + 1))
    return out


def test_uncovered_is_the_runs_less_the_covered_ranges():
    rng = random.Random(1112)
    for _ in range(600):
        runs = []
        at = rng.randrange(5)
        for _ in range(rng.randrange(6)):
            length = rng.randrange(1, 12)
            runs.append((at, at + length))
            at += length + rng.randrange(1, 6)  # map runs never touch
        rows = []
        for _ in range(rng.randrange(7)):
            start = rng.randrange(60)
            rows.append({"data_runs": f"{start}+{rng.randrange(0, 15)}", "size": 1})
        covered = srv._covered_runs(rows)
        pieces = [(int(r["data_runs"].split("+")[0]), sum(map(int, r["data_runs"].split("+")))) for r in rows]
        assert srv._uncovered(runs, covered) == _brute(runs, pieces), (runs, rows)
        assert covered == sorted(covered) and all(a[1] < b[0] for a, b in zip(covered, covered[1:]))


def test_covered_runs_read_each_rows_data():
    rows = [{"data_map": "0@100+10;10@200+5", "data_runs": "0+1"}, {"data_runs": "300+10;0x150+4"},
            {"data_offset": 500, "size": 20}, {"data_offset": 600}, {"kind": "dir", "data_offset": 700}, "x",
            {"data_runs": "bad"}, {"data_runs": "800+0"}]
    assert srv._covered_runs(rows) == [(100, 110), (200, 205), (300, 310), (336, 340), (500, 520)]


MAP = [{"offset": 0, "length": 100, "end": 100}, {"offset": 1000, "length": 500, "end": 1500},
       {"offset": "4000", "length": 50, "end": 4050}]


def _cdexp_jobs(monkeypatch, jobs: dict, total_extra: int = 0, fail: str | None = None):
    """cdexp's results: each tagged job's rows; the runs known are done jobs on pc/1 unless given otherwise."""
    asked: list[str] = []

    async def job_in(job_id):
        return job_id.split("-")[1]

    async def get(*segments, params=None):
        number = segments[1]
        asked.append(number)
        if fail == number:
            raise srv.CdexpApiError(500, "x", "x")
        rows = jobs[f"1-{number}"]["rows"]
        at, limit = int(params["offset"]), int(params["limit"])
        return {"rows": rows[at:at + limit], "total": len(rows) + total_extra}, {}

    async def known():
        return [(job_id, j.get("disk", "pc"), j.get("volume", "1"), j["kind"], None, j.get("status", "done"))
                for job_id, j in jobs.items()]

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_runs_known", known)
    return asked


MAP_JOB = {"id": "1-1", "disk": "pc", "volume": "1"}


async def test_the_bytes_no_recovered_row_holds_are_given_with_what_was_compared(monkeypatch):
    asked = _cdexp_jobs(monkeypatch, {
        "1-1": {"kind": "nonzero-map", "rows": MAP},
        "1-2": {"kind": "fat-orphans", "rows": [{"data_offset": 0, "size": 40}, {"kind": "dir", "data_offset": 50}]},
        "1-3": {"kind": "udf-history", "rows": [{"data_runs": "1000+100;1200+300"}]},
        "1-4": {"kind": "ext-deleted", "rows": [], "volume": "2"},  # another volume's
        "1-7": {"kind": "ext-deleted", "rows": [{"data_runs": "1500+1"}]},  # outside the map: no bytes taken off
        "1-5": {"kind": "doc-meta", "rows": []},  # not a recovery
        "1-6": {"kind": "fat-orphans", "rows": [], "status": "running"}})
    out = await srv._not_recovered(MAP_JOB, {"scanned_from": 0, "scanned_to": "8192"})
    assert out == {"not_recovered": {
        "bytes": 60 + 100 + 50, "runs_count": 3,
        # round r1220, item 7: the largest first
        "runs": [{"offset": 1100, "length": 100}, {"offset": 40, "length": 60}, {"offset": 4000, "length": 50}],
        "map_bytes": 650, "compared": {"map_runs": 3, "jobs": [{"job_id": "1-2", "kind": "fat-orphans", "rows": 2},
                                                              {"job_id": "1-3", "kind": "udf-history", "rows": 1},
                                                              {"job_id": "1-7", "kind": "ext-deleted", "rows": 1}],
                                       "scanned_from": 0, "scanned_to": 8192}},
        "not_recovered_note": srv.NOT_RECOVERED_NOTE}
    before = len(asked)
    assert await srv._not_recovered(MAP_JOB, None) == out  # kept: nothing read again
    assert len(asked) == before
    for words in ("live files", "assumed contiguous", "min_run", "cdexp_read_bytes"):
        assert words in srv.NOT_RECOVERED_NOTE


async def test_at_most_twenty_runs_are_listed_with_their_count(monkeypatch):
    rows = [{"offset": i * 10, "length": 5} for i in range(30)]
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": rows},
                              "1-2": {"kind": "reiserfs-deleted", "rows": [{"data_runs": "0+5"}]}})
    found = (await srv._not_recovered(MAP_JOB, {}))["not_recovered"]
    assert found["runs_count"] == 29 and len(found["runs"]) == 20 and found["bytes"] == 145
    assert found["runs"][0] == {"offset": 10, "length": 5} and "scanned_from" not in found["compared"]


@pytest.mark.parametrize("job", [{"id": "1-1", "disk": "pc", "volume": ""}, {"id": "1-1", "disk": None, "volume": "1"}])
async def test_nothing_without_a_volume_or_without_a_recovery_job(monkeypatch, job):
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": MAP},
                              "1-2": {"kind": "fat-orphans", "rows": []}})
    assert await srv._not_recovered(job, {}) == {}
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": MAP}})
    assert await srv._not_recovered(MAP_JOB, {}) == {}
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": MAP, "volume": ""},
                              "1-2": {"kind": "fat-orphans", "rows": [], "volume": ""}})
    assert await srv._not_recovered({**MAP_JOB, "volume": ""}, {}) == {}  # a disk-wide map's offsets are the disk's


async def test_rows_too_many_are_said_and_kept_a_failure_is_nothing_and_not_kept(monkeypatch):
    jobs = {"1-1": {"kind": "nonzero-map", "rows": MAP}, "1-2": {"kind": "fat-orphans", "rows": []}}
    _cdexp_jobs(monkeypatch, jobs, total_extra=srv.RECOVERED_ROWS_MAX)
    out = await srv._not_recovered(MAP_JOB, {})
    assert out == {"recovery_jobs": ["1-2"], "not_recovered_note": srv.NOT_RECOVERED_UNREAD}
    assert srv._not_recovered_kept
    srv._not_recovered_kept.clear()
    _cdexp_jobs(monkeypatch, jobs, fail="2")
    assert await srv._not_recovered(MAP_JOB, {}) == {} and not srv._not_recovered_kept
    _cdexp_jobs(monkeypatch, {**jobs, "1-1": {"kind": "nonzero-map", "rows": [{"offset": -1, "length": 3}]}})
    assert await srv._not_recovered(MAP_JOB, {}) == {}


async def test_out_of_time_is_said_and_not_kept(monkeypatch):
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": MAP}, "1-2": {"kind": "fat-orphans", "rows": []}})
    monkeypatch.setattr(srv, "NOT_RECOVERED_SECONDS", -1.0)
    out = await srv._not_recovered(MAP_JOB, {})
    assert out == {"recovery_jobs": ["1-2"], "not_recovered_note": srv.NOT_RECOVERED_UNREAD}
    assert not srv._not_recovered_kept


async def test_rows_whole_pages_until_the_total(monkeypatch):
    rows = [{"offset": i * 10, "length": 5} for i in range(7)]
    asked = _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": rows}})
    monkeypatch.setattr(srv, "RESULT_MAX", 3)
    assert await srv._rows_whole("1-1", float("inf")) == rows and asked == ["1", "1", "1"]
    monkeypatch.setattr(srv, "RECOVERED_ROWS_MAX", 5)
    with pytest.raises(srv._RowsCapped):
        await srv._rows_whole("1-1", float("inf"))


async def test_a_finished_map_and_its_first_page_carry_it(call, monkeypatch):
    _job(monkeypatch, MAP, "nonzero-map", ["nonzero-map"], place=("pc", "1"), summary={})
    _generation(monkeypatch)
    seen: list[dict] = []

    async def compared(job, summary):
        seen.append(job)
        return {"not_recovered": {"bytes": 1}}

    monkeypatch.setattr(srv, "_not_recovered", compared)
    assert (await srv._finished(_done("nonzero-map", volume="1")))["not_recovered"] == {"bytes": 1}
    srv._runs["1-1"] = ("pc", "1", "nonzero-map", {})
    first = await call("cdexp_job_results", job_id="1-1")
    assert first["not_recovered"] == {"bytes": 1} and seen[-1] == {"id": "1-1", "disk": "pc", "volume": "1"}
    assert "not_recovered" not in await call("cdexp_job_results", job_id="1-1", offset=1)


# -- 3: the values seen -----------------------------------------------------------------------------------------------

ROWS = [{"kind": "cron job", "path": "/etc/crontab"}, {"kind": "systemd unit", "path": "/lib/a.service"},
        {"kind": "cron job", "path": "/etc/cron.d/x"}, {"kind": None, "path": "/x"}, {"kind": 7, "path": "/y"}]


async def test_an_in_that_matched_nothing_shows_the_columns_values_nearest_first(call, monkeypatch):
    _job(monkeypatch, ROWS, "persistence", ["persistence"])
    out = await call("cdexp_job_results", job_id="1-1", where={"kind": {"in": ["cron_job", "x"]}})
    assert out["matched"] == 0
    assert out["where_values_seen"] == {"_untrusted": srv.UNTRUSTED, "kind": ["cron job", "systemd unit"]}
    assert out["where_values_seen_note"] == srv.WHERE_VALUES_SEEN_NOTE and "_untrusted" in srv.WHERE_VALUES_SEEN_NOTE
    counted = await call("cdexp_job_results", job_id="1-1", where={"kind": {"eq": "systemd"}}, count_only=True)
    assert counted["where_values_seen"]["kind"] == ["systemd unit", "cron job"]  # inside a value: still given


async def test_no_values_where_a_test_held_or_the_column_has_too_many(call, monkeypatch):
    _job(monkeypatch, ROWS, "persistence", ["persistence"])
    out = await call("cdexp_job_results", job_id="1-1", where={"kind": {"in": ["cron job"]}})
    assert out["matched"] == 2 and "where_values_seen" not in out and "where_values_seen_note" not in out
    many = [{"kind": f"k{i:02}"} for i in range(srv.VALUES_SEEN_MAX + 1)]
    _job(monkeypatch, many, "persistence", ["persistence"])
    assert "where_values_seen" not in await call("cdexp_job_results", job_id="1-1", where={"kind": {"eq": "zz"}})
    _job(monkeypatch, many[:srv.VALUES_SEEN_MAX], "persistence", ["persistence"])
    seen = (await call("cdexp_job_results", job_id="1-1", where={"kind": {"eq": "kx"}}))["where_values_seen"]
    assert len(seen["kind"]) == srv.VALUES_SEEN_SHOWN


async def test_a_case_sensitive_miss_shows_the_values_written_otherwise(call, monkeypatch):
    _job(monkeypatch, ROWS, "persistence", ["persistence"])
    out = await call("cdexp_job_results", job_id="1-1", where={"kind": {"eq": "Cron job", "case_sensitive": True}})
    assert out["matched"] == 0 and out["where_values_seen"]["kind"][0] == "cron job"


def test_values_are_cut_and_counted_once():
    found = srv._Matched(0, 10, float("inf"), {"name": srv.WhereTest(eq="none")})
    found.feed([{"name": "a" * 100}, {"name": "a" * 100 + "b"}, {"name": "c"}], {"name": srv.WhereTest(eq="none")})
    assert found.values_seen(["name"]) == {"name": ["a" * srv.VALUE_SEEN_CHARS, "c"]} or \
        found.values_seen(["name"]) == {"name": ["c", "a" * srv.VALUE_SEEN_CHARS]}
    assert len(found.seen["name"]) == 2


# -- 4: case_sensitive ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("test, cell, ignoring, exact", [
    ({"not": "user=root"}, "sudo: USER=root ; COMMAND=/usr/sbin/useradd", False, True),
    ({"contains": "USER=root"}, "sudo: user=root", True, False),
    ({"any": ["Root"]}, "user=root", True, False),
    ({"any": ["Root"]}, ["user=root"], True, False),
    ({"any": ["root"]}, "user=ROOT", True, False),
    ({"not": "USER=root"}, "user=root", False, True),
    ({"prefix": "Sudo"}, "sudo: x", True, False),
    ({"not_prefix": "Sudo"}, "sudo: x", False, True),
    ({"eq": "Cron"}, "cron", True, False),
    ({"in": ["Cron"]}, "cron", True, False),
    ({"not_in": ["Cron"]}, "cron", False, True),
    ({"not_contains": "ROOT"}, "root", False, True),
    ({"contains": "a"}, ["A"], True, False),
    ({"not_contains": "a"}, ["A"], False, True),
    ({"eq": 5}, "5", True, True),
])
def test_case_sensitive_compares_text_as_written(test, cell, ignoring, exact):
    assert srv._passes(cell, srv.WhereTest.model_validate(test)) is ignoring
    assert srv._passes(cell, srv.WhereTest.model_validate({**test, "case_sensitive": False})) is ignoring
    assert srv._passes(cell, srv.WhereTest.model_validate({**test, "case_sensitive": True})) is exact


async def test_case_sensitive_in_a_call_and_its_checks(call, monkeypatch):
    rows = [{"line": "sudo: USER=root ; COMMAND=/usr/sbin/useradd"}, {"line": "su: user=root"}]
    _job(monkeypatch, rows, "text-logs", ["text-logs"])
    plain = await call("cdexp_job_results", job_id="1-1", where={"line": {"not": "user=root"}})
    exact = await call("cdexp_job_results", job_id="1-1", where={"line": {"not": "user=root", "case_sensitive": True}})
    assert plain["matched"] == 0 and exact["matched"] == 1 and exact["rows"][0]["line"].startswith("sudo")
    with pytest.raises(ToolFailed, match="case_sensitive goes with them"):
        await call("cdexp_job_results", job_id="1-1", where={"line": {"case_sensitive": True}})
    with pytest.raises(ToolFailed, match="`case_sensitive` takes true or false"):
        await call("cdexp_job_results", job_id="1-1", where={"line": {"not": "x", "case_sensitive": "yes"}})
    assert "case_sensitive" in srv.WHERE_TESTS
    schema = srv._where_schema()
    assert "case_sensitive" in str(schema)


# -- 5: explorer ------------------------------------------------------------------------------------------------------

async def test_explorers_value_brings_text_and_text_is_its_substance(call, monkeypatch):
    rows = [{"user": "u", "list": "WordWheelQuery", "key": "K", "position": 0, "value": "0", "text": "words",
             "target": None}]
    _job(monkeypatch, rows, "explorer", ["explorer"])
    out = await call("cdexp_job_results", job_id="1-1", columns=["value", "target"])
    # Round r1212, item 20: user and key come with them (whose hive, which list).
    assert out["columns_added"] == ["text", "user", "key"] and out["rows"][0]["text"] == "words"
    assert out["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["explorer"]
    left = await call("cdexp_job_results", job_id="1-1", columns=["list", "position"])
    assert left["substance_left_out"] == {"text": 1} and left["columns_added"] == ["user", "key"]
    for column in ("text", "target"):
        alone = await call("cdexp_job_results", job_id="1-1", columns=[column])
        assert alone["columns_added"] == ["user", "key"], column
    assert (await call("cdexp_job_results", job_id="1-1", columns=["value"]))["columns_added"] == ["text", "user", "key"]
    named = await call("cdexp_job_results", job_id="1-1", columns=["text", "user", "key"])
    assert "columns_added" not in named  # asked for already


# -- 6: chunks not decoded --------------------------------------------------------------------------------------------

NOTES = ["/Windows/System32/winevt/Logs/Security.evtx: chunk 7 (offset 462848): a record could not be decoded "
         "(MalformedElfChnkException); the chunk's later records are not read", "another note",
         "chunk 2 (offset 135168): a record could not be decoded (X); the chunk's later records are not read", 5]


@pytest.mark.parametrize("analysis", ["evtx", "clock-changes", "mail"])
async def test_a_decode_failure_is_counted_first_with_fixed_words_and_flagged(call, monkeypatch, analysis):
    _job(monkeypatch, [{"provider": "x"}], analysis, [analysis], summary={"notes": NOTES})
    _generation(monkeypatch)
    out = await srv._finished(_done(analysis))
    assert list(out)[:2] == ["chunks_not_decoded", "chunks_not_decoded_note"] and out["chunks_not_decoded"] == 2
    assert out["chunks_not_decoded_note"] == srv.DECODE_NOTE and "MalformedElf" not in srv.DECODE_NOTE
    assert {"flag": "chunks_not_decoded", "count": 2} in srv._flags_of(out, {"notes": NOTES})
    assert srv.FLAG_NOTES["chunks_not_decoded"] == srv.DECODE_NOTE
    first = await call("cdexp_job_results", job_id="1-1")
    assert first["chunks_not_decoded"] == 2
    assert "chunks_not_decoded" not in await call("cdexp_job_results", job_id="1-1", offset=1)


def test_no_decode_note_without_one_and_the_others_kept():
    assert srv._decode_failures({"notes": ["x"]}) is None and srv._decode_failures(None) is None
    assert srv._decode_failures({"notes": "a record could not be decoded"}) is None
    assert srv._unread_note("evtx", {"notes": ["x"]}) == {}
    both = srv._unread_note("exif", {"notes": NOTES, "videos_not_read": 2})
    assert both["chunks_not_decoded"] == 2 and both["videos_not_read"] == 2
    assert srv._summary_flags("hashset", {"known_bad": 1, "notes": NOTES}) == [
        {"flag": "known_bad", "count": 1}, {"flag": "chunks_not_decoded", "count": 2}]


async def test_value_names_with_subkey_values_leaves_the_keys_own_values_whole(call, monkeypatch):
    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["registry"]}, {}
        if segments[-1] == "registry" and not (params or {}).get("key", "").endswith("Sub"):
            return {"key": "K", "written": None, "subkeys": [{"name": "Sub", "written": None}],
                    "values": [{"name": "A", "type": "REG_SZ", "data": "1"}, {"name": "B", "type": "REG_SZ", "data": "2"}]}, {}
        if segments[-1] == "registry":
            return {"key": "K\\Sub", "written": None, "subkeys": [],
                    "values": [{"name": "A", "type": "REG_SZ", "data": "3"}, {"name": "C", "type": "REG_SZ", "data": "4"}]}, {}
        raise AssertionError(segments)

    async def feats():
        return ["registry"]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", feats)
    both = await call("cdexp_registry", disk="d", volume="0", hive="/h", key="K", subkey_values=True, value_names=["a"])
    assert [v["name"] for v in both["values"]] == ["A", "B"] and "values_in_key" not in both
    assert [v["name"] for v in both["subkeys"][0]["values"]] == ["A"]
    own = await call("cdexp_registry", disk="d", volume="0", hive="/h", key="K", value_names=["b"])
    assert [v["name"] for v in own["values"]] == ["B"] and own["values_in_key"] == 2 and own["values_total"] == 1
