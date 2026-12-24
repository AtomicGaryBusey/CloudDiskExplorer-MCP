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


# -- diff-hash-estimate -----------------------------------------------------------------------------------------------

GIB = 1 << 30
SIDES = {"other_disk": "meta", "other_volume": "0"}


async def test_hash_estimate_is_sent_ungated_and_said_to_be_an_estimate(call, monkeypatch):
    posts = _posts(monkeypatch)

    async def refusal(*_a):
        return "not started: too much"

    async def offer(*_a):
        return {"offered": True}

    monkeypatch.setattr(srv, "_diff_hash_refusal", refusal)
    monkeypatch.setattr(srv, "_into_images_offer", offer)
    out = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="diff",
                     options={**SIDES, "hash": True, "hash_estimate": True})
    assert posts[0][1]["hash_estimate"] is True
    assert out["sides"]["meaning"].startswith("an estimate, no comparison") and "a" not in out["sides"]
    assert "offered" not in out
    with pytest.raises(ToolFailed, match="too much"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="diff", options={**SIDES, "hash": True})
    with pytest.raises(ToolFailed, match="true or false"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="diff", options={**SIDES, "hash_estimate": 1})


async def test_an_older_cdexp_is_not_asked_to_estimate(call, monkeypatch):
    posts = _posts(monkeypatch, lacking=("diff-hash-estimate",))
    with pytest.raises(ToolFailed, match="diff-hash-estimate"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="diff", options={**SIDES, "hash_estimate": True})
    assert posts == []


def _limit(size, a=0, b=0, possible=0, where="(volumes)", **fetch):
    return {"where": where, "max_size": size, "files_a": 1, "bytes_a": a, "files_b": 1, "bytes_b": b, "possible_files": 0,
            "possible_bytes": possible, "fetch_a": None, "fetch_b": None, "fetch_both": None, "fetch_unknown_files": None,
            "fetch_unknown_bytes": None, **fetch}


ROWS = [_limit(100, 1, 2, 4), _limit(1000, 10, 20, 40), _limit(None, 100, 200, 400)]
SAID = {"estimate": True}


@pytest.mark.parametrize("cap, size", [(None, 700), (1, 7), (100, 7), (101, 70), (1000, 70), (1001, 700)])
def test_an_estimates_figure_is_the_first_limit_that_takes_the_cap(cap, size):
    assert srv._estimate_read(ROWS, SAID, cap, False) == size


def test_an_estimates_figure_counts_every_image_and_the_pages_fetched():
    rows = [_limit(None, 1, where="(volumes)"), _limit(None, 2, where="/vm.vhd"), _limit(None, 3, where="(all)")]
    assert srv._estimate_read(rows, SAID, None, True) == 3
    fetched = {"fetch_both": 5000, "fetch_unknown_files": 2, "fetch_unknown_bytes": 30}
    assert srv._estimate_read([_limit(None, 1, **fetched)], SAID, None, False) == 5030 + 2 * srv.DIFF_ESTIMATE_FILE
    assert srv._estimate_read([_limit(None, 9000, fetch_both=5000)], SAID, None, False) == 9000
    assert srv._estimate_read([_limit(None, str(1 << 60))], SAID, None, False) == 1 << 60


@pytest.mark.parametrize("rows, summary, into, bounds", [
    (ROWS, {**SAID, "images_if_changed": 1}, True, False), (ROWS, {**SAID, "images_if_changed": 1}, False, True),
    (ROWS, {**SAID, "inside_images": {"/a": {"error": "x"}}}, True, False),
    (ROWS, {**SAID, "inside_images": {"/a": {"volume_a": "1"}}}, True, True),
    (ROWS, {**SAID, "inside_images": {"/a": "?"}}, True, False),
    (ROWS, {**SAID, "notes": [srv.DIFF_NOT_KEPT_MARK + ", so what is read is not kept"]}, False, False),
    (ROWS, {**SAID, "notes": [None, "another"]}, False, True),
    (ROWS, {}, False, False), (ROWS, None, False, False), ([], SAID, False, False), (["?"], SAID, False, False), ([*ROWS, "?"], SAID, False, False),
    ([_limit(None, a=True)], SAID, False, False), ([_limit(None, possible=None)], SAID, False, False),
    ([_limit("?", 1)], SAID, False, False), (["?", *ROWS], SAID, False, True)])
def test_an_estimate_that_does_not_bound_the_run_gives_no_figure(rows, summary, into, bounds):
    assert (srv._estimate_read(rows, summary, None, into) is not None) is bounds


def test_cdexp_says_these_words_of_a_source_it_does_not_keep():
    assert srv.DIFF_NOT_KEPT_MARK in conftest.cdexp_ops_text()


def _gate(monkeypatch, runs, tables, lacking=(), sides=10 * GIB, closed=()):
    """_diff_hash_refusal with both sides `sides` bytes over a network, and these finished jobs' tables."""
    async def size(_d, _v):
        return sides

    async def none(*_a, **_k):
        return None

    async def declared(feature):
        return feature == srv.DIFF_ESTIMATE_FEATURE and feature not in lacking

    async def place(_d):
        return "remote"

    async def known():
        return runs

    async def job_in(job_id):
        return job_id.partition("-")[2]

    async def get(*segments, params=None):
        rows, summary = tables[segments[1]]
        return {"total": len(rows), "rows": rows[params["offset"]:params["offset"] + params["limit"]],
                "summary": summary}, {}

    for name, fn in (("_volume_size", size), ("_tm_root", none), ("_declared", declared), ("_disk_place", place),
                     ("_runs_known", known), ("_job_in", job_in), ("_pace", lambda *_a: None)):
        monkeypatch.setattr(srv, name, fn)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_runs", {run[0]: (*run[1:4], run[4]) for run in runs})
    monkeypatch.setattr(srv, "_closed_jobs", set(closed))


ASKED = {**SIDES, "exclude": ["/x"]}
HASHED = {**ASKED, "hash": True}


def _run(job_id="1-9", options=None, status="done", place=("pc", "2")):
    return (job_id, *place, "diff", {**ASKED, "hash_estimate": True} if options is None else options, status)


async def test_a_finished_estimate_decides_the_hashed_diff(monkeypatch):
    small = [*[_limit(n, where="(volumes)") for n in range(1, 30)], _limit(None, GIB, GIB)]
    _gate(monkeypatch, [_run()], {"9": (small, SAID)})
    assert await srv._diff_hash_refusal("pc", "2", HASHED) is None
    _gate(monkeypatch, [_run()], {"9": ([_limit(GIB, 1), _limit(None, 3 * GIB, 3 * GIB)], SAID)})
    text = await srv._diff_hash_refusal("pc", "2", HASHED)
    assert text.startswith("not started: by cdexp's own estimate (job 1-9)") and f"up to {6 * GIB} bytes (6.0 GiB)" in text
    assert text.endswith("To hash them anyway")
    assert await srv._diff_hash_refusal("pc", "2", {**HASHED, "hash_max_size": GIB}) is None


async def test_the_newest_estimate_that_bounds_the_run_is_taken(monkeypatch):
    big, small = ([_limit(None, 5 * GIB)], SAID), ([_limit(None, 1)], SAID)
    _gate(monkeypatch, [_run("1-9"), _run("1-10")], {"9": big, "10": small})
    assert await srv._diff_hash_refusal("pc", "2", HASHED) is None
    _gate(monkeypatch, [_run("1-9"), _run("1-10")], {"9": big, "10": ([_limit(None, 1)], {})})
    assert "job 1-9" in await srv._diff_hash_refusal("pc", "2", HASHED)


@pytest.mark.parametrize("run, closed, lacking", [
    (_run(options={**SIDES, "hash_estimate": True}), (), ()), (_run(options=ASKED), (), ()),
    (_run(options={**ASKED, "deleted": True, "hash_estimate": True}), (), ()), (_run(status="running"), (), ()),
    (_run(place=("pc", "3")), (), ()), (_run(place=("meta", "2")), (), ()), (_run(), ("1-9",), ()),
    (_run(), (), ("diff-hash-estimate",)), ((*_run()[:4], None, "done"), (), ())])
async def test_no_other_jobs_figure_is_taken(monkeypatch, run, closed, lacking):
    _gate(monkeypatch, [run], {"9": ([_limit(None, 1)], SAID)}, lacking=lacking, closed=closed)
    text = await srv._diff_hash_refusal("pc", "2", HASHED)
    assert "can read every file's data on both sides" in text
    assert ("hash_estimate: true in place of hash" in text) is (not lacking)


async def test_an_estimate_that_cannot_be_read_leaves_this_servers_count(monkeypatch):
    _gate(monkeypatch, [_run()], {})
    assert "can read every file's data on both sides" in await srv._diff_hash_refusal("pc", "2", HASHED)


async def test_options_left_at_nothing_and_the_labels_make_no_other_diff(monkeypatch):
    _gate(monkeypatch, [_run(options={**ASKED, "hash_estimate": True, "deleted": False, "label_a": "a"})],
          {"9": ([_limit(None, 1)], SAID)})
    assert await srv._diff_hash_refusal("pc", "2", {**HASHED, "only": None, "label_b": "b"}) is None


async def test_an_estimate_run_by_cdexp_reads_as_a_table_of_limits(call, indexed_ntfs, indexed_meta, monkeypatch, own_jobs):
    async def order(*_a):
        return {"sides_order": {}}

    monkeypatch.setattr(srv, "_sides_order", order)
    out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="diff", wait_seconds=60, options={
        "other_disk": indexed_meta, "other_volume": "0", "hash_estimate": True})
    assert out["job"]["status"] == "done"
    page = await call("cdexp_job_results", job_id=out["job"]["id"])
    assert page["rows"][-1]["max_size"] is None and page["summary"]["estimate"] is True
    assert {"max_size", "bytes_a", "bytes_b", "possible_bytes"} <= set(page["rows"][0])
    assert "sides_order" not in page
    assert srv._estimate_read(page["rows"], page["summary"], None, False) is not None


def test_a_later_estimate_is_no_later_diff_of_the_same_sides(monkeypatch):
    options = {"other_disk": "old", "other_volume": "1"}
    listed = [{"id": "1", "analysis": "diff", "status": "done"}, {"id": "2", "analysis": "diff", "status": "done"}]
    monkeypatch.setattr(srv, "_results_read", {"1-2": True})
    for more, later in (({"hash_estimate": True}, {}), ({"hash": True}, {"later_run": ["1-2"]})):
        monkeypatch.setattr(srv, "_runs", {"1-1": ("pc", "2", "diff", options), "1-2": ("pc", "2", "diff", {**options, **more})})
        assert srv._later_run(listed[0], "1-1", listed, 1) == later


def test_the_diffs_help_names_the_estimates_columns():
    text = srv.ANALYSIS_HELP["diff"]
    for word in ("diff-hash-estimate", "where", "max_size", "files_a", "bytes_a", "files_b", "bytes_b", "possible_files",
                 "possible_bytes"):
        assert word in text and (f'"{word}"' in conftest.cdexp_ops_text() or "-" in word)
