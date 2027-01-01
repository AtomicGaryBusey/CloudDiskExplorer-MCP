"""A search that cdexp stopped because its regular expression took too long (cdexp's pattern-timeout) is never read as one
that found nothing (security review, acf_62c2a8d7 and acf_b0588a82)."""

import re

import pytest

import clouddiskexplorer_mcp.server as srv
from test_r1104 import _analysis, _features, _generation, _job, _jobs_listed

FEATURES = ["grep", "analysis-partial", "pattern-timeout"]
MESSAGE = ("the regular expression took more than 60 seconds on one piece of a file: the search did not end, so what it did "
           "not list may be there all the same. Give a simpler pattern")


def _stopped(monkeypatch, rows, **more):
    summary = {"pattern_timeout": True, "notes": [f"{MESSAGE.partition(':')[0]}: these {len(rows)} row(s) are what was found "
                                                  "before it was stopped, not the whole result"]}
    _job(monkeypatch, rows, "grep", FEATURES, summary=summary)
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "grep", {"regex": ["a+b"]})
    _jobs_listed(monkeypatch, [{**_analysis(1, "grep", "error"), "error_code": "pattern_timeout", "message": MESSAGE,
                                "partial_rows": len(rows), "result": {"rows": len(rows), "formats": ["csv", "json"]}, **more}])


ROWS = [{"path": "/a.txt", "offset": 1}, {"path": "/b.txt", "offset": 2}]


@pytest.mark.parametrize("rows", [ROWS, []], ids=["two rows", "none"])
async def test_its_rows_say_first_that_the_search_did_not_end(call, monkeypatch, rows):
    _stopped(monkeypatch, rows)
    out = await call("cdexp_job_results", job_id="1-1")
    assert list(out)[1:3] == ["partial_rows", "partial_note"]
    for out in (out, await call("cdexp_job_results", job_id="1-1", count_only=True)):
        assert list(out).index("partial_note") <= 2 and out["partial_rows"] == len(rows)
        assert "did not end" in out["partial_note"] and "report nothing as absent" in out["partial_note"]
        assert "cancelled" not in out["partial_note"]


@pytest.mark.parametrize("rows", [ROWS, []], ids=["two rows", "none"])
async def test_its_status_says_so_first(call, monkeypatch, rows):
    _stopped(monkeypatch, rows)
    out = await call("cdexp_job_status", job_id="1-1")
    assert list(out)[1:3] == ["partial_rows", "partial_note"] and out["partial_rows"] == len(rows)
    assert "did not end" in out["partial_note"] and out["status"] == "error" and "may be there all the same" in out["message"]


async def test_flagged_lists_one_that_kept_rows(call, monkeypatch):
    _stopped(monkeypatch, ROWS)
    out = await call("cdexp_flagged")
    assert out["flagged"][0]["flag"] == "pattern_timeout" and out["flagged"][0]["count"] == 2
    assert "report nothing as absent" in out["notes"]["pattern_timeout"] and "cancelled" not in out["notes"]["pattern_timeout"]
    assert "partial_result" not in out["notes"] and "not_finished" not in out
    assert out["unread"][0]["job_id"] == "1-1" and out["unread"][0]["partial"] is True


async def test_flagged_lists_one_that_kept_none_as_not_finished(call, monkeypatch):
    _stopped(monkeypatch, [])
    out = await call("cdexp_flagged")
    assert out["not_finished"] == [{"job_id": "1-1", "kind": "grep", "status": "error", "pattern_timeout": True}]
    assert "simpler one" in out["not_finished_note"] and "do not report it as absent" in out["not_finished_note"]


async def test_another_error_is_not_called_a_stopped_search(call, monkeypatch):
    _stopped(monkeypatch, [], error_code="other")
    out = await call("cdexp_flagged")
    assert out["not_finished"] == [{"job_id": "1-1", "kind": "grep", "status": "error"}]
    assert "simpler one" not in out["not_finished_note"]
    assert "partial_note" not in await call("cdexp_job_status", job_id="1-1")


async def test_its_text_says_so(call, monkeypatch):
    job = {"id": 1, "kind": "analysis", "analysis": "grep", "status": "error", "error_code": "pattern_timeout", "partial_rows": 1}
    assert srv._partial(job) and srv._partial_note(job) == srv.PATTERN_NOTE
    assert srv._partial_note({**job, "status": "cancelled"}) == srv.PARTIAL_NOTE
    data = b"path,offset\n/a,1\n"

    async def job_in(job_id):
        return "1"

    async def one(job_id):
        return job

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def download(segments, ticket, offset, max_bytes):
        return data[offset:offset + max_bytes], False

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv, "_job", one)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)
    _generation(monkeypatch)
    _features(monkeypatch, FEATURES)
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv")
    assert out["partial_rows"] == 1 and "did not end" in out["partial_note"]


# -- a cdexp with no time limit is sent no regular expression ----------------------------------------------------------

@pytest.fixture
def sent(monkeypatch):
    posts, features = [], [*srv.PATTERN_OPTIONS, "pattern-timeout"]

    async def post(*segments, body=None):
        posts.append((segments[-1], body))
        return {}

    async def nothing(*_a, **_k):
        return None

    async def declared(feature):
        return feature in features

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", lambda _started: nothing())
    monkeypatch.setattr(srv, "_declared", declared)
    for name in ("_require", "_too_costly", "_concurrent_refusal", "_parse_unsafe"):
        monkeypatch.setattr(srv, name, nothing)
    return posts, features


@pytest.mark.parametrize("kind, option, value", [
    ("grep", "regex", ["a.b"]), *((kind, "grep", "a.b") for kind in ("text-logs", "systemd-journal", "search-index", "unified-log", "linuxaudit"))])
async def test_a_pattern_is_sent_only_to_a_cdexp_that_can_stop_it(sent, kind, option, value):
    posts, features = sent
    await srv.cdexp_run_analysis("pc", kind, volume="2", options={option: value})
    assert [(k, body[option]) for k, body in posts] == [(kind, value)]
    features.remove("pattern-timeout")
    with pytest.raises(Exception, match=f"{kind} {option}: not started: this cdexp has no time limit.*Without it: (give literal|run it without)"):
        await srv.cdexp_run_analysis("pc", kind, volume="2", options={option: value})
    assert len(posts) == 1


@pytest.mark.parametrize("kind, options", [
    ("grep", {"text": ["a"]}), ("grep", {"hex": ["6162"], "regex": []}), ("text-logs", {}), ("fsevents", {"grep": "a"}),
    ("spotlight", {"grep": "a"}), ("unified-log", {"path": "/x"})])
async def test_what_holds_no_pattern_is_sent_to_any_cdexp(sent, kind, options):
    posts, features = sent
    features.remove("pattern-timeout")
    await srv.cdexp_run_analysis("pc", kind, volume="2", options=options)
    assert len(posts) == 1


def test_these_are_all_the_patterns_that_cdexp_matches_apart():
    """A kind of cdexp's that takes a request's pattern goes through its _regex_allowed, or takes `regex`: a new one belongs in
    the table. Read from cdexp's code: its page was rewritten on 2026-12-31, and this test, which looked for a sentence of it,
    skipped itself."""
    import ast
    from conftest import CDEXP_SRC
    gui = CDEXP_SRC / "cdexp" / "gui"
    if '"pattern-timeout"' not in (gui / "server.py").read_text(encoding="utf-8"):
        pytest.skip("this cdexp has no time limit for a pattern")
    source = (gui / "analysis.py").read_text(encoding="utf-8")
    kinds = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.If) and (kind := re.fullmatch(r"kind == '([a-z0-9-]+)'", ast.unparse(node.test))):
            body = "\n".join(ast.unparse(line) for line in node.body)
            if "_regex_allowed(" in body or "'regex'" in body:
                kinds.add(kind[1])
    assert kinds == set(srv.PATTERN_OPTIONS)


@pytest.mark.parametrize("timed", [True, False])
async def test_no_grep_with_a_pattern_is_offered_that_would_be_refused(sent, timed):
    _, features = sent
    if not timed:
        features.remove("pattern-timeout")
    given = {"disk": "pc", "volume": "2", "pattern": "a.b", "regex": True}
    assert bool(await srv._grep_pointer(given, "include")) is timed
    assert await srv._grep_pointer({**given, "regex": False}, "include")
