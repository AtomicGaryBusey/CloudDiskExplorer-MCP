"""cdexp's batch 29c45212..a0f3432f, the clock and the hashed diff's estimate (features clock-after-correction,
clock-estimate-bounds, registry-clock-corrected and diff-hash-estimate)."""

import pytest

import conftest
from clouddiskexplorer_mcp import server as srv
from conftest import ToolFailed

T = "2021-05-01T10:00:00Z"
E = "2021-05-01T08:00:02Z"


def _row(verdict, **more):
    return {"time": T, "utc": T, "verdict": verdict, "corrected": None, "note": "a note", **more}


def _checked(*rows):
    return srv._checked_times({"checked_times": list(rows)})


# -- check_times: after_correction, and estimated ----------------------------------------------------------------------

def test_a_time_after_a_correction_keeps_its_verdict():
    out = _checked(_row("after_correction", estimated=None))
    assert out["checked_times"] == [{"time": T, "utc": T, "verdict": "after_correction", "corrected": None, "note": "a note"}]
    note = out["checked_times_note"]
    assert "after_correction: written after a logged change set the clock" in note and "the log does not show" in note
    assert '"after_correction"' in conftest.cdexp_ops_text()


def test_a_verdict_this_server_does_not_know_is_not_checked_and_the_note_covers_it():
    out = _checked(_row("something_new", estimated=E))
    assert out["checked_times"][0]["verdict"] == "not_checked" and "estimated" not in out["checked_times"][0]
    assert "gave an answer this server does not know" in out["checked_times_note"]


@pytest.mark.parametrize("verdict, shown", [("estimated", True), ("measured", True), ("after_correction", False),
                                            ("corrected", False)])
def test_an_estimated_time_is_given_only_with_a_verdict_that_offers_one(verdict, shown):
    row = _checked(_row(verdict, estimated=E))["checked_times"][0]
    assert row.get("estimated") == (E if shown else None) and ("estimated" in row) is shown
    assert row["corrected"] is None


@pytest.mark.parametrize("row, warned", [(_row("estimated"), True), (_row("estimated", estimated=E), False),
                                         (_row("measured"), False), (_row("not_known"), False)])
def test_an_older_cdexps_estimate_comes_with_its_limit(row, warned):
    out = _checked(row)
    assert (srv.ESTIMATE_UNBOUNDED_NOTE in out["checked_times_note"]) is warned
    assert ("estimated" in out["checked_times"][0]) is ("estimated" in row)


def test_one_older_estimate_among_several_times_is_warned_of():
    assert srv.ESTIMATE_UNBOUNDED_NOTE in _checked(_row("estimated"), _row("not_known"))["checked_times_note"]


def test_cdexps_text_of_a_time_is_scrubbed(monkeypatch):
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("secret", "[hidden]"))
    row = _checked(_row("estimated", estimated="secret", note="a secret note"))["checked_times"][0]
    assert row["estimated"] == "[hidden]" and row["note"] == "a [hidden] note"


def test_the_help_says_what_changed_with_the_bounds():
    text = srv.ANALYSIS_HELP["clock-changes"]
    for word in ("clock-after-correction", "after_correction", "clock-estimate-bounds", "most_fast_seconds", "set_clock_read"):
        assert word in text
        assert word in conftest.cdexp_ops_text() or word.startswith("clock-")
    assert "not corrected, estimated TIME" in srv.ANALYSIS_HELP["timeline"]


# -- registry-clock-corrected: six kinds ------------------------------------------------------------------------------

def _posts(monkeypatch, lacking=()):
    """What is sent to cdexp, which declares every feature but `lacking`."""
    posts = []

    async def post(*segments, body=None):
        posts.append((segments, body))
        return {"job": {"id": "7", "kind": "analysis", "status": "running", "analysis": segments[-1]}}

    class _All(list):
        def __contains__(self, feature):
            return feature not in lacking

    async def features():
        return _All(["any"])

    async def nothing(*_a, **_kw):
        return None

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_features", features)
    for name in ("_disk_place", "_parse_unsafe", "_concurrent_refusal"):
        monkeypatch.setattr(srv, name, nothing)
    return posts


KINDS = ("execution", "explorer", "jumplists", "launched", "shellbags", "tasks")


@pytest.mark.parametrize("kind", KINDS)
async def test_the_registrys_kinds_take_clock_corrected(call, monkeypatch, kind):
    posts = _posts(monkeypatch)
    await call("cdexp_run_analysis", disk="pc", volume="2", kind=kind, options={"clock_corrected": True})
    assert posts == [(("disks", "pc", "volumes", "2", "analysis", kind), {"clock_corrected": True})]
    with pytest.raises(ToolFailed, match="true or false"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind=kind, options={"clock_corrected": "yes"})


@pytest.mark.parametrize("kind", KINDS)
async def test_an_older_cdexp_is_not_sent_clock_corrected(call, monkeypatch, kind):
    posts = _posts(monkeypatch, lacking=("registry-clock-corrected",))
    with pytest.raises(ToolFailed, match="registry-clock-corrected"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind=kind, options={"clock_corrected": True})
    assert posts == []


@pytest.fixture
def own_jobs(monkeypatch):
    """Jobs that cdexp itself runs here leave no options behind for a later test's made-up job of the same number."""
    monkeypatch.setattr(srv, "_job_options", {})
    monkeypatch.setattr(srv, "_runs", {})


async def test_cdexp_takes_clock_corrected_on_each_of_them(call, indexed_ntfs, own_jobs):
    for kind in KINDS:
        out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind=kind,
                         options={"clock_corrected": True}, wait_seconds=60)
        assert out["job"]["status"] == "done", kind


@pytest.mark.parametrize("kind, times", [
    ("execution", ["time"]), ("explorer", ["key_written", "opened"]), ("jumplists", ["last_access"]),
    ("launched", ["last_run", "bam_last", "prefetch_first"]), ("shellbags", ["key_written", "folder_written"]),
    ("tasks", ["last_run", "stored", "tree_written"])])
def test_the_help_names_the_times_cdexp_judges(kind, times):
    text = srv.ANALYSIS_HELP[kind]
    named = text[text.index("clock_corrected: bool"):]
    assert "registry-clock-corrected" in named and "No options" not in text and "no options" not in text
    listed = named[named.index("clock_note, for ") + 16:].split(".")[0].split(" (")[0]
    assert srv.re.split(r", | and ", listed) == times


@pytest.mark.parametrize("kind", ["lnk", *srv.CLOCK_REGISTRY_KINDS])
async def test_a_default_page_shows_the_corrected_times_asked_for(call, monkeypatch, kind):
    default = {k: "x" for k in srv.COLUMNS_DEFAULT.get(kind, ("path",))}
    row = {**default, "other": "x", "time_corrected": E, "clock_note": "a note", "time_estimated": None}

    async def job_in(_job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "analysis": kind, "disk": "pc", "volume": "2"}], {}
        if segments == ("info",):
            return {"features": []}, {}
        return {"analysis": kind, "total": 1, "offset": 0, "columns": [{"key": k, "label": k} for k in row],
                "rows": [row], "summary": {}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["rows"][0]["time_corrected"] == E and out["rows"][0]["clock_note"] == "a note"
    assert ("other" in out["rows"][0]) is (kind not in srv.COLUMNS_DEFAULT)


def test_the_clock_jobs_note_names_every_kind():
    for word in (*srv.CLOCK_KINDS, "registry-clock-corrected"):
        assert word in srv.CLOCK_WINDOWS_NOTE
