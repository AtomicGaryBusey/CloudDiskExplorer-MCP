"""Backlog item 24 (2026-11-12; cdexp 34c8bc8 and 91251e2, feature evtx-ranges): a shadow copy's clock-changes, burns
and cdrom evtx offers held back where, for every log the kind reads, the live log still starts at the copy's first
record (the same oldest record number and written time) and its newest record number is no lower than the copy's."""
from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

SYSTEM, SECURITY = srv.CLOCK_LOGS
CLOCK = {"disk": "pc", "volume": "1@vss1", "kind": "clock-changes"}
BURNS = {"disk": "pc", "volume": "1@vss1", "kind": "burns"}
CDROM = {"disk": "pc", "volume": "1@vss1", "kind": "evtx", "options": {"providers": ["cdrom"]}}
RAN = {"clock-changes": [("1-3", "pc", "1", "clock-changes", {}, "done")],
       "burns": [("1-3", "pc", "1", "burns", {}, "done")],
       "evtx": [("1-3", "pc", "1", "evtx", {"providers": ["cdrom"]}, "done")]}
T0, T1, T2, T9 = ("2015-03-20T09:00:00.000000000Z", "2015-03-22T09:00:00.000000000Z", "2015-03-25T16:00:00.000000000Z",
                  "2015-03-26T09:00:00.000000000Z")


def _range(path, oldest, written, newest, newest_written=T2, **more):
    return {"file": path, "format": "evtx", "oldest_record": oldest, "oldest_written": written,
            "newest_record": newest, "newest_written": newest_written, "chunks": 16, "chunks_with_records": 4,
            "header_chunks": 4, "next_record": newest + 1 if isinstance(newest, int) else None, "dirty": False, "read": "headers", "note": None, **more}


COPY = [_range(SYSTEM, 100, T0, 900), _range(SECURITY, 50, T0, 700)]
GROWN = [_range(SYSTEM, 100, T0, 1500, T9), _range(SECURITY, 50, T0, 1200, T9)]
# File states (find): the live logs have grown since the copy, so SHADOW_HELD's file rule alone keeps every offer.
FILES = {"1@vss1": [{"path": p, "kind": "file", "deleted": False, "size": 1_000_000, "mtime": T2} for p in srv.CLOCK_LOGS],
         "1": [{"path": p, "kind": "file", "deleted": False, "size": 1_100_000, "mtime": T9} for p in srv.CLOCK_LOGS]}


class Place:
    """A fake cdexp: find answers FILES, an evtx ranges POST makes a job whose rows are ROWS[volume]."""

    def __init__(self, monkeypatch, rows, *, runs=None, features=("evtx-ranges",), status="done", post_error=None,
                 summary=None, files=FILES):
        self.rows, self.status, self.posts, self.jobs = rows, status, [], {}
        self.summary = {"ranges": True} if summary is None else summary
        self.runs = runs
        self.post_error = post_error

        async def get(*segments, params=None):
            if segments == ("jobs",):
                return [{"id": n, "kind": "analysis", "analysis": "evtx", "disk": "pc", "volume": v,
                         "status": self.status} for n, v in self.jobs.items()], {}
            if segments[-1] == "find":
                if segments[3] not in files:
                    raise CdexpApiError(500, "internal", "no")
                return [r for r in files[segments[3]]
                        if r["path"].rsplit("/", 1)[-1].casefold() == params["pattern"].casefold()], {}
            if segments[0] == "jobs" and segments[-1] == "result":
                volume = self.jobs[int(segments[1])]
                got = self.rows[volume]
                if isinstance(got, Exception):
                    raise got
                return {"analysis": "evtx", "total": len(got), "rows": got, "summary": self.summary}, {}
            if segments == ("info",):
                return {"features": list(features)}, {}
            raise AssertionError(segments)

        async def post(*segments, body=None):
            assert segments[-2:] == ("analysis", "evtx"), segments
            self.posts.append((segments[3], body))
            if self.post_error:
                raise self.post_error
            number = len(self.jobs) + 7
            self.jobs[number] = segments[3]
            return {"job": {"id": number, "status": "running"}}

        async def generation():
            return 1

        async def runs_known():
            return list(RAN[self.kind] if self.runs is None else self.runs)

        async def feats():
            return list(features)

        self.kind = "clock-changes"
        monkeypatch.setattr(srv.client, "get", get)
        monkeypatch.setattr(srv.client, "post", post)
        monkeypatch.setattr(srv.client, "generation", generation)
        monkeypatch.setattr(srv, "_runs_known", runs_known)
        monkeypatch.setattr(srv, "_features", feats)
        monkeypatch.setattr(srv, "RANGES_POLL_SECONDS", 0.01)

    async def held(self, call):
        self.kind = call["kind"]
        return await srv._not_worth_offering(call)


async def test_a_log_that_grew_is_held_back_with_one_job_per_volume(monkeypatch):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN})
    assert await place.held(CLOCK) is True
    # review of the 2026-11-12 backlog work: burns reads the change journal too (a ring the logs say nothing of)
    assert await place.held(BURNS) is False
    assert await place.held(CDROM) is True
    assert sorted(v for v, _ in place.posts) == ["1", "1@vss1"]  # once per volume, kept for every later offer
    assert all(body == {"ranges": True, "path": [SYSTEM, SECURITY]} for _, body in place.posts)


@pytest.mark.parametrize("live", [
    [_range(SYSTEM, 400, T1, 1500), _range(SECURITY, 50, T0, 1200)],  # System wrapped past the copy's first records
    [_range(SYSTEM, 1, T9, 30, T9), _range(SECURITY, 50, T0, 1200)],  # cleared: numbers restart, times differ
    [_range(SYSTEM, 100, T1, 1500), _range(SECURITY, 50, T0, 1200)],  # cleared and refilled to the same number
    [_range(SYSTEM, 99, T0, 1500), _range(SECURITY, 50, T0, 1200)],  # another oldest record
    [_range(SYSTEM, 100, T0, 899), _range(SECURITY, 50, T0, 1200)],  # the copy has a newer record
    [_range(SYSTEM, 100, T0, 1500)],  # Security.evtx missing
    [_range(SYSTEM, None, None, None, None), _range(SECURITY, 50, T0, 1200)],  # a log with no record
    [_range(SYSTEM, 100, T0, None, None), _range(SECURITY, 50, T0, 1200)],  # the newest not known
])
async def test_a_live_log_that_lost_or_lacks_records_keeps_the_offer(monkeypatch, live):
    assert await Place(monkeypatch, {"1@vss1": COPY, "1": live}).held(CLOCK) is False


async def test_a_kind_is_judged_by_the_logs_it_reads(monkeypatch):
    live = [_range(SYSTEM, 100, T0, 1500)]  # Security.evtx missing: cdrom reads System.evtx alone
    place = Place(monkeypatch, {"1@vss1": COPY, "1": live})
    assert await place.held(CLOCK) is False
    assert await place.held(BURNS) is False  # never by the logs (review of the 2026-11-12 work)
    assert await place.held(CDROM) is True
    wrapped = [_range(SYSTEM, 100, T0, 1500), _range(SECURITY, 300, T1, 1200)]
    place = Place(monkeypatch, {"1@vss1": COPY, "1": wrapped})
    srv._ranges.clear()
    assert await place.held(CDROM) is True and await place.held(CLOCK) is False


@pytest.mark.parametrize("copy", [
    [_range(SYSTEM, 100, T0, 900, "2015-03-19T00:00:00Z", note="these two times do not bound the log's times"),
     _range(SECURITY, 50, T0, 700)],  # the copy's oldest was written after its newest (the clock set back)
    [_range(SYSTEM, 100, T0, 900, next_record=20, dirty=True, header_chunks=1), _range(SECURITY, 50, T0, 700)],
    [_range(SYSTEM, "100", T0, "900"), _range(SECURITY, 50, T0, 700)],  # numbers as decimal strings
])
async def test_only_the_oldest_record_its_time_and_the_newest_number_decide(monkeypatch, copy):
    # 91251e2: oldest and newest go by number, so their times bound nothing; a dirty copy's next_record and its
    # header_chunks are stale. None of them decides.
    assert await Place(monkeypatch, {"1@vss1": copy, "1": GROWN}).held(CLOCK) is True


async def test_a_ranges_job_that_fails_keeps_the_offer_and_is_not_started_again(monkeypatch):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, post_error=CdexpApiError(500, "internal", "no"))
    assert await place.held(CLOCK) is False
    assert await place.held(CLOCK) is False
    assert len(place.posts) == 2  # one a volume, never again in this cdexp gui
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, status="error")
    srv._ranges.clear()
    assert await place.held(CLOCK) is False
    place.status = "done"
    assert await place.held(CLOCK) is False  # an errored job is not known, and not read again
    place = Place(monkeypatch, {"1@vss1": COPY, "1": CdexpApiError(409, "not_ready", "no")})
    srv._ranges.clear()
    assert await place.held(CLOCK) is False


async def test_a_job_still_running_is_unknown_until_it_is_done(monkeypatch):
    monkeypatch.setattr(srv, "RANGES_WAIT_SECONDS", 0.05)
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, status="running")
    assert await place.held(CLOCK) is False
    place.status = "done"
    assert await place.held(CLOCK) is True
    assert len(place.posts) == 2  # the running jobs were read, not started again


async def test_an_answer_that_is_not_ranges_keeps_the_offer(monkeypatch):
    # A cdexp that ignored the field lists records: no summary.ranges.
    assert await Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, summary={"files": 2}).held(CLOCK) is False


async def test_without_the_feature_only_the_file_rule_holds(monkeypatch):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, features=())
    assert await place.held(CLOCK) is False
    assert await place.held(BURNS) is False
    assert place.posts == []
    same = {"1@vss1": FILES["1@vss1"], "1": FILES["1@vss1"]}
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, features=(), files=same)
    assert await place.held(CLOCK) is True and place.posts == []  # the same files: held as before


async def test_nothing_is_started_where_no_live_run_covers_the_offer(monkeypatch):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN}, runs=[])
    assert await place.held(CLOCK) is False
    assert await place.held(CDROM) is False
    assert place.posts == []


@pytest.mark.parametrize("call", [
    {**CDROM, "options": {"providers": ["cdrom"], "ids": [133]}},
    {**CDROM, "options": {"providers": ["cdrom", "disk"]}},
    {**CDROM, "options": {}},
])
async def test_other_offers_of_those_kinds_keep_the_file_rule(monkeypatch, call):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN},
                  runs=[("1-3", "pc", "1", call["kind"], call.get("options") or {}, "done")])
    assert await place.held(call) is False
    assert place.posts == []


async def test_the_ranges_job_covers_no_offer_and_says_whose_it_is(monkeypatch):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN})
    assert await place.held(CLOCK) is True
    monkeypatch.undo()
    srv._ranges_jobs.update({"1-7", "1-8"})

    async def get(*segments, params=None):
        assert segments == ("jobs",)
        return [{"id": 7, "kind": "analysis", "analysis": "evtx", "disk": "pc", "volume": "1", "status": "done"},
                {"id": 9, "kind": "analysis", "analysis": "evtx", "disk": "pc", "volume": "1", "status": "done"}], {}

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    assert [run[0] for run in await srv._runs_known()] == ["1-9"]
    assert srv._job_out({"id": 7, "kind": "analysis"}, 1)["server_check"] == srv.RANGES_JOB_NOTE
    assert "server_check" not in srv._job_out({"id": 9, "kind": "analysis"}, 1)
    srv._forget_jobs({"1-7"})
    assert srv._ranges_jobs == {"1-8"}


async def test_offered_not_run_leaves_out_an_offer_held_back_by_ranges(monkeypatch):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN})
    place.kind = "clock-changes"
    monkeypatch.setattr(srv, "_offers", {})
    monkeypatch.setattr(srv, "_job_offers", {})
    await srv._remember_offers([{"tool": "cdexp_run_analysis", "arguments": CLOCK, "why": "w"}], None)
    assert await srv._offered_not_run() == []
    srv._ranges.clear()
    place.rows = {"1@vss1": COPY, "1": [_range(SYSTEM, 400, T1, 1500), _range(SECURITY, 50, T0, 1200)]}
    assert [o["kind"] for o in await srv._offered_not_run()] == ["clock-changes"]


async def test_the_jobs_started_are_remembered_as_this_servers_own(monkeypatch):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN})
    assert await place.held(CLOCK) is True
    assert srv._ranges_jobs == {f"1-{n}" for n in place.jobs}


@pytest.mark.parametrize("copy, live, holds", [
    (_range(SYSTEM, 100, T0, 900), _range(SYSTEM, 100, T0, 900), True),  # the same records: nothing added
    (_range(SYSTEM, 1, T0, 900), _range(SYSTEM, True, T0, 900), False),  # a boolean is no record number
    (_range(SYSTEM, 0, T0, 900), _range(SYSTEM, -0, T0, 900), True),
    (_range(SYSTEM, 100, T0, 900), _range(SYSTEM, -100, T0, 900), False),
    (_range(SYSTEM, 100, None, 900), _range(SYSTEM, 100, None, 900), False),  # no time: not known the same record
    (_range(SYSTEM, 100, "", 900), _range(SYSTEM, 100, "", 900), False),
    (_range(SYSTEM, 100, T0, 900), _range(SYSTEM, 100, T0, None), False),  # the live newest not known
    (_range(SYSTEM, 100, T0, 900), None, False),
])
def test_still_holds(copy, live, holds):
    assert srv._still_holds(copy, live) is holds


@pytest.mark.parametrize("dies_before", ["the start", "the wait", "the rows", None])
async def test_a_job_of_the_next_cdexp_gui_is_never_read_as_this_ones(monkeypatch, dies_before):
    """RTX, 2026-12-23: cdexp dies between two of the requests, and the next one's job of that number was read."""
    place = Place(monkeypatch, {"1": COPY})
    asked, now, get, post = [], {"generation": 1}, srv.client.get, srv.client.post

    async def generation():
        return now["generation"]

    async def getting(*segments, params=None):
        what = "the wait" if segments == ("jobs",) else "the rows"
        if dies_before == what:
            now["generation"] = 2
        asked.append(segments)
        srv.answered_by.set(now["generation"])
        return await get(*segments, params=params)

    async def posting(*segments, body=None):
        if dies_before == "the start":
            now["generation"] = 2
        srv.answered_by.set(now["generation"])
        return await post(*segments, body=body)

    async def safe():
        return False

    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv.client, "get", getting)
    monkeypatch.setattr(srv.client, "post", posting)
    monkeypatch.setattr(srv, "_parse_unsafe", safe)
    found = await srv._log_ranges("pc", "1")
    assert len(place.posts) == 1
    if dies_before in ("the start", "the wait"):
        assert found is None and not any(s[-1] == "result" for s in asked)
        assert srv._ranges_jobs == {"2-7" if dies_before == "the start" else "1-7"}
        if dies_before == "the start":  # nothing waits for it, and nothing is kept under the gone gui's key
            assert not srv._ranges and not srv._ranges_running
    else:  # the real client refuses a number of another gui (test_a_job_number_is_never_asked_of_another_cdexp)
        assert asked[-1][1].generation == 1 and set(found) == {SYSTEM.casefold(), SECURITY.casefold()}
