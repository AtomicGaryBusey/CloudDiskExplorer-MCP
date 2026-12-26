"""A diff's fetch_limit (cdexp 35d3314b, feature diff-fetch-limit): cdexp ends the run before it asks its remote sources for more, so a
small one lets a hashed diff start without a confirm_cost; and one that was stopped so is never read as a whole one."""

import http.server
import io
import re
import subprocess
import tarfile
import threading

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP, ToolFailed
from test_1223_clocks import GIB, HASHED, _gate, _limit
from test_1226_expect_builds import _token, diff  # noqa: F401 (fixture)
from test_r1104 import _analysis, _features, _generation, _job, _jobs_listed

LIMIT = srv.DIFF_FETCH_LIMIT_FEATURE


@pytest.fixture
def limited(diff, monkeypatch):  # noqa: F811
    """The diff fixture's two remote sides, with a cdexp that has the limit unless it is taken off lacking."""
    lacking, declared = set(), srv._declared

    async def with_limit(feature):
        return feature not in lacking and (feature == LIMIT or await declared(feature))

    monkeypatch.setattr(srv, "_declared", with_limit)
    return (*diff, lacking)


@pytest.mark.parametrize("limit, starts", [(0, True), (1, True), (4 * GIB, True), (4 * GIB + 1, False), (None, False)])
async def test_a_small_limit_starts_a_hashed_diff_of_its_builds(limited, limit, starts):
    run, posts, _, rows, options, _ = limited
    rows[0] = _limit(None, 90 * GIB)  # whatever an estimate says: the run is held to the limit
    if limit is not None:
        options["fetch_limit"] = limit
    if not starts:
        with pytest.raises(Exception, match="confirm_cost_token") as refused:
            await run()
        assert posts == []
        await run(confirm_cost=_token(refused))
    else:
        await run()
    assert posts == [{**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}]


async def test_a_limit_that_cdexp_does_not_have_starts_nothing(limited):
    run, posts, _, _, options, lacking = limited
    options["fetch_limit"] = 1
    lacking.add(LIMIT)
    with pytest.raises(Exception, match="confirm_cost_token"):
        await run()
    assert posts == []


@pytest.mark.parametrize("builds_known", [True, False])
async def test_a_small_limit_starts_one_whose_volumes_have_no_size(limited, monkeypatch, builds_known):
    run, posts, _, _, options, lacking = limited

    async def size(*_a):
        return None

    monkeypatch.setattr(srv, "_volume_size", size)
    if not builds_known:
        lacking.add("expect-builds")
    options["fetch_limit"] = 5
    await run()
    assert posts == [{**options, **({"expect_builds": {"a": "pc-1", "b": "old-1"}} if builds_known else {})}]


@pytest.mark.parametrize("has", [True, False])
@pytest.mark.parametrize("why", ["an estimate", "sizes", "no size", "no size, no builds"])
async def test_each_refusal_offers_the_limit_where_cdexp_has_it(limited, monkeypatch, why, has):
    run, _, _, rows, _, lacking = limited
    rows[0] = _limit(None, 90 * GIB) if why == "an estimate" else "no estimate"
    if why.startswith("no size"):
        async def size(*_a):
            return None
        monkeypatch.setattr(srv, "_volume_size", size)
    if why.endswith("no builds"):
        lacking.add("expect-builds")
    if not has:
        lacking.add(LIMIT)
    with pytest.raises(Exception) as refused:
        await run()
    assert (f" Or add fetch_limit (bytes, at most {4 * GIB}): it then starts" in str(refused.value)) is has


@pytest.mark.parametrize("value", [-1, True, 1.5, "5", None])
async def test_what_is_no_number_of_bytes_is_refused(limited, value):
    run, posts, _, _, options, _ = limited
    options["fetch_limit"] = value
    with pytest.raises(Exception, match="diff fetch_limit: a whole number of bytes, 0 or more"):
        await run()
    assert posts == []


@pytest.mark.parametrize("value", [0, 5])
async def test_an_older_cdexp_is_not_sent_one(diff, monkeypatch, value):  # noqa: F811
    run, posts, _, _, options = diff
    needed = []

    async def require(feature, since):
        needed.append((feature, since))
        if feature == LIMIT:
            raise ToolFailed(feature)

    monkeypatch.setattr(srv, "_require", require)
    options.update(fetch_limit=value, hash=False)
    with pytest.raises(ToolFailed, match=LIMIT):
        await run()
    assert (LIMIT, "35d3314b") in needed and posts == []


async def test_an_estimate_is_of_the_same_diff_with_a_limit(monkeypatch):
    options = {**HASHED, "fetch_limit": 9}
    assert srv._diff_asks(options) == srv._diff_asks(HASHED)


# -- a stopped one is not whole ----------------------------------------------------------------------------------------

FEATURES = ["diff", "analysis-partial", LIMIT]
ROWS = [{"change": "modified", "path": "/a.txt"}, {"change": "added", "path": "/b.txt"}]
WHAT = {"other_disk": "old", "other_volume": "1", "hash": True}


def _stopped(monkeypatch, rows, *later, limit=100, code="fetch_limit"):
    _job(monkeypatch, rows, "diff", FEATURES, summary={code: True, "notes": ["stopped"]})
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "diff", {**WHAT, "fetch_limit": limit})
    _jobs_listed(monkeypatch, [{**_analysis(1, "diff", "error"), "error_code": code, "message": "stopped",
                                "partial_rows": len(rows), "result": {"rows": len(rows), "formats": ["csv", "json"]}}, *later])


@pytest.mark.parametrize("rows", [ROWS, []], ids=["two rows", "none"])
async def test_its_rows_and_status_say_first_that_it_did_not_end(call, monkeypatch, rows):
    _stopped(monkeypatch, rows)
    for tool in ("cdexp_job_results", "cdexp_job_status"):
        out = await call(tool, job_id="1-1")
        assert list(out)[1:3] == ["partial_rows", "partial_note"] and out["partial_rows"] == len(rows), tool
        assert "The comparison did not end" in out["partial_note"] and "report nothing as unchanged" in out["partial_note"]


async def test_flagged_lists_one_that_kept_rows(call, monkeypatch):
    _stopped(monkeypatch, ROWS)
    out = await call("cdexp_flagged")
    assert out["flagged"][0]["flag"] == "fetch_limit" and out["flagged"][0]["count"] == 2
    assert "The comparison did not end" in out["notes"]["fetch_limit"] and "partial_result" not in out["notes"]
    assert out["unread"][0]["partial"] is True and "not_finished" not in out


async def test_flagged_lists_one_that_kept_none_as_not_finished(call, monkeypatch):
    _stopped(monkeypatch, [])
    out = await call("cdexp_flagged")
    assert out["not_finished"] == [{"job_id": "1-1", "kind": "diff", "status": "error", "fetch_limit": True}]
    assert srv.NOT_FINISHED_LIMIT in out["not_finished_note"] and srv.NOT_FINISHED_PATTERN not in out["not_finished_note"]


# cdexp 5fef5918: where a source does not tell of its requests, a higher limit would end the same way.
@pytest.mark.parametrize("rows", [ROWS, []], ids=["two rows", "none"])
async def test_a_limit_that_cannot_be_kept_is_not_to_be_raised(call, monkeypatch, rows):
    _stopped(monkeypatch, rows, code="fetch_limit_not_kept")
    said = []
    for tool in ("cdexp_job_results", "cdexp_job_status"):
        out = await call(tool, job_id="1-1")
        assert list(out)[1:3] == ["partial_rows", "partial_note"] and out["partial_rows"] == len(rows), tool
        said.append(out["partial_note"])
    out = await call("cdexp_flagged")
    if rows:
        assert out["flagged"][0]["flag"] == "fetch_limit_not_kept" and out["flagged"][0]["count"] == 2 and "not_finished" not in out
        assert "fetch_limit" not in out["notes"]
        said.append(out["notes"]["fetch_limit_not_kept"])
    else:
        assert out["not_finished"] == [{"job_id": "1-1", "kind": "diff", "status": "error", "fetch_limit_not_kept": True}]
        assert srv.NOT_FINISHED_NOT_KEPT in out["not_finished_note"] and srv.NOT_FINISHED_LIMIT not in out["not_finished_note"]
        said.append(out["not_finished_note"])
    for note in said:
        assert "cannot be counted" in note and "run it without one" in note and "with a higher" not in note
    assert all("report nothing as unchanged" in note for note in said[:2])


async def test_a_reached_limit_is_not_called_one_that_cannot_be_kept(call, monkeypatch):
    _stopped(monkeypatch, [])
    assert srv.NOT_FINISHED_NOT_KEPT not in (await call("cdexp_flagged"))["not_finished_note"]


async def test_a_run_that_only_had_a_limit_is_not_called_stopped(call, monkeypatch):
    _job(monkeypatch, ROWS, "diff", FEATURES, summary={"fetch_limit": False, "pattern_timeout": 100})
    _generation(monkeypatch)
    assert "partial_note" not in await call("cdexp_job_results", job_id="1-1")


async def test_another_error_is_not_told_of_a_limit(call, monkeypatch):
    _stopped(monkeypatch, [])
    _jobs_listed(monkeypatch, [_analysis(1, "diff", "error")])
    assert srv.NOT_FINISHED_LIMIT not in (await call("cdexp_flagged"))["not_finished_note"]


@pytest.mark.parametrize("later, covers", [({**WHAT, "fetch_limit": 200}, True), (WHAT, True), ({**WHAT, "under": "/x"}, False)])
async def test_a_later_whole_run_covers_it_whatever_its_limit(call, monkeypatch, later, covers):
    _stopped(monkeypatch, [], {**_analysis(2, "diff", "done"), "result": {"rows": 0, "formats": ["csv"]}})
    srv._remember_run("1-2", "pc", "2", "diff", later)
    assert ("not_finished" not in await call("cdexp_flagged")) is covers


# -- real cdexp, two disks over HTTP -----------------------------------------------------------------------------------

@pytest.fixture
def served():
    """Bytes served at 127.0.0.1 by HTTP ranges, with a strong ETag: (serve, the bytes sent so far for GETs)."""
    servers, sent = [], [0]

    def serve(name: str, data: bytes) -> str:
        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self, body: bool) -> None:
                if self.path != f"/{name}":
                    self.send_error(404)
                    return
                asked = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
                first = int(asked[1]) if asked else 0
                part = data[first:int(asked[2]) + 1 if asked and asked[2] else None]
                self.send_response(206 if asked else 200)
                if asked:
                    self.send_header("Content-Range", f"bytes {first}-{first + len(part) - 1}/{len(data)}")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("ETag", f'"{name}"')
                self.send_header("Content-Length", str(len(part)))
                self.end_headers()
                if body:
                    sent[0] += len(part)
                    self.wfile.write(part)

            def do_GET(self) -> None:
                self.answer(True)

            def do_HEAD(self) -> None:
                self.answer(False)

            def log_message(self, *_a) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}/{name}"

    yield serve, sent
    for server in servers:
        server.shutdown()
        server.server_close()


async def test_a_remote_diff_is_held_to_its_limit(call, cdexp_env, served):
    if LIMIT not in (await srv._features() or []):
        pytest.skip("this cdexp has no fetch_limit")
    serve, sent = served
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w") as tar:  # large enough that an index does not read it all
        for n in range(3):
            info = tarfile.TarInfo(f"{n}.bin")
            info.size = 8 << 20
            tar.addfile(info, io.BytesIO(bytes([n + 1]) * info.size))
    data = held.getvalue()
    for name in ("old", "new"):
        subprocess.run([str(CDEXP), "add", f"far-{name}", serve(f"{name}.tar", data)], env=cdexp_env, check=True, capture_output=True)
        await call("cdexp_index_volume", disk=f"far-{name}", volume="0", wait_seconds=60)
    asked = {"disk": "far-old", "volume": "0", "kind": "diff", "wait_seconds": 60}
    options = {"other_disk": "far-new", "other_volume": "0", "hash": True}
    with pytest.raises(ToolFailed, match="Or add fetch_limit"):
        await call("cdexp_run_analysis", **asked, options=options)
    before = sent[0]
    job = (await call("cdexp_run_analysis", **asked, options={**options, "fetch_limit": 0}))["job"]
    assert job["status"] == "error" and job["error_code"] == "fetch_limit" and sent[0] == before
    middle = 10 << 20
    job = (await call("cdexp_run_analysis", **asked, options={**options, "fetch_limit": middle}))["job"]
    assert job["error_code"] == "fetch_limit" and before < sent[0] <= before + middle
    before = sent[0]
    with pytest.raises(ToolFailed, match="stopped before it asked the remote source for more"):  # it kept no rows
        await call("cdexp_job_results", job_id=job["id"])
    assert {"job_id": job["id"], "kind": "diff", "status": "error", "fetch_limit": True} in (await call("cdexp_flagged"))["not_finished"]
    job = (await call("cdexp_run_analysis", **asked, options={**options, "fetch_limit": 4 * len(data)}))["job"]
    assert job["status"] == "done" and before < sent[0] <= before + 4 * len(data)
