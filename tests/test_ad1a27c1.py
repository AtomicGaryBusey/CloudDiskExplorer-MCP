"""cdexp ad1a27c1's asks of round r1229: diff's hash_changed, clock-changes' basis and stretches, and the boot sectors that place
fat-orphans' directories of another geometry."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP_SRC, ToolFailed
from test_1223_clocks import GIB, SAID, _gate, _limit, _run
from test_1226_expect_builds import _token, diff  # noqa: F401 (fixture)
from test_1226_fetch_limit import limited  # noqa: F401 (fixture)
from test_1229_clock_steps import FIRST_BOOT, KERNEL, LOGGED, NEW, STEPS, TRACES, UNLOGGED, _logged, _step
from test_round36 import _flag_job

CHANGED = srv.DIFF_HASH_CHANGED_FEATURE


def _source(name):
    return (CDEXP_SRC / "cdexp" / name).read_text(encoding="utf-8")


@pytest.fixture
def changed(limited, monkeypatch):  # noqa: F811
    """The limited fixture, asked for hash_changed, with a cdexp that has it unless it is taken off."""
    run, posts, _, rows, options, lacking = limited
    declared = srv._declared

    async def with_changed(feature):
        return feature not in lacking and (feature == CHANGED or await declared(feature))

    monkeypatch.setattr(srv, "_declared", with_changed)
    options.pop("hash")
    options["hash_changed"] = True
    rows[0] = _limit(None, 90 * GIB)
    return run, posts, options, lacking


# -- hash_changed -----------------------------------------------------------------------------------------------------

async def test_a_remote_diff_with_hash_changed_asks_for_its_cost(changed):
    run, posts, options, _ = changed
    with pytest.raises(Exception, match="confirm_cost_token") as refused:
        await run()
    assert posts == [] and srv.DIFF_CHANGED_ASKED in str(refused.value) and srv.DIFF_CHANGED_SUGGEST not in str(refused.value)
    await run(confirm_cost=_token(refused))
    assert posts == [{**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}]


async def test_a_small_fetch_limit_starts_it(changed):
    run, posts, options, _ = changed
    options["fetch_limit"] = 5
    await run()
    assert posts[0]["hash_changed"] is True and posts[0]["fetch_limit"] == 5


async def test_an_estimate_of_one_is_not_taken_for_the_other(monkeypatch):
    asked = {k: v for k, v in _run()[4].items() if k != "hash_estimate"}
    table = {"9": ([_limit(None, 3 * GIB)], SAID)}
    mine = _run(options={**asked, "hash_changed": True, "hash_estimate": True})
    for runs, options, taken in (([mine], {"hash_changed": True}, True), ([mine], {"hash": True}, False),
                                 ([_run()], {"hash_changed": True}, False), ([_run()], {"hash": True}, True)):
        _gate(monkeypatch, runs, table)
        text = await srv._diff_hash_refusal("pc", "2", {**asked, **options})
        assert ("by cdexp's own estimate" in text) is taken
        assert (srv.DIFF_CHANGED_ASKED in text) is ("hash_changed" in options and not taken)


async def test_its_refusal_opens_with_what_it_reads_and_hashes_does_not(monkeypatch):
    # Round r1232, item 1: it opened as hash's refusal does ("can read every file's data"), and said that it reads less 1,800 characters on.
    _gate(monkeypatch, [], {})
    sides = {"other_disk": "old", "other_volume": "2"}
    text = await srv._diff_hash_refusal("pc", "2", {**sides, "hash_changed": True})
    assert text.startswith("not started: " + srv.DIFF_CHANGED_OPENS + srv.DIFF_CHANGED_ASKED + " The sides come to ")
    assert text.count(srv.DIFF_CHANGED_ASKED) == 1 and text.count(srv.DIFF_HASH_SUGGEST) == 1
    assert "can read every file's data" not in text and "in place of hash" not in text
    hashed = await srv._diff_hash_refusal("pc", "2", {**sides, "hash": True})
    assert hashed.startswith("not started: a diff with hash can read every file's data on both sides to hash it. The sides come to ")
    assert srv.DIFF_CHANGED_OPENS not in hashed and srv.DIFF_CHANGED_ASKED not in hashed and srv.DIFF_ESTIMATE_SUGGEST in hashed


@pytest.mark.parametrize("has", [True, False])
async def test_a_refused_hash_names_hash_changed_where_cdexp_has_it(monkeypatch, has):
    _gate(monkeypatch, [], {})
    declared = srv._declared

    async def with_changed(feature):
        return has if feature == CHANGED else await declared(feature)

    monkeypatch.setattr(srv, "_declared", with_changed)
    text = await srv._diff_hash_refusal("pc", "2", {"other_disk": "old", "other_volume": "2", "hash": True})
    assert (srv.DIFF_CHANGED_SUGGEST in text) is has and srv.DIFF_HASH_SUGGEST in text


async def test_hash_and_hash_changed_are_refused_together_and_the_option_is_checked(call):
    where = {"disk": "ntfs", "volume": "0", "kind": "diff"}
    sides = {"other_disk": "ntfs", "other_volume": "0"}
    with pytest.raises(ToolFailed, match="give one of them"):
        await call("cdexp_run_analysis", **where, options={**sides, "hash": True, "hash_changed": True})
    with pytest.raises(ToolFailed, match="hash_changed"):
        await call("cdexp_run_analysis", **where, options={**sides, "hash_changed": "yes"})


async def test_an_older_cdexp_is_not_sent_it(call, monkeypatch):
    features = await srv._features() or []

    async def without():
        return [f for f in features if f != CHANGED]

    monkeypatch.setattr(srv, "_features", without)
    with pytest.raises(ToolFailed, match="diff-hash-changed"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="diff",
                   options={"other_disk": "ntfs", "other_volume": "0", "hash_changed": True})


def _images(monkeypatch, refusal, lacking=()):
    async def declared(feature):
        return feature not in lacking

    async def sized(*_a):
        return 1, 5 * GIB, 0

    async def refused(*_a, **_k):
        return refusal

    for name, fn in (("_declared", declared), ("_images_sized", sized), ("_diff_hash_refusal", refused)):
        monkeypatch.setattr(srv, name, fn)


PLAIN = {"other_disk": "b", "other_volume": "1"}


@pytest.mark.parametrize("asked", [{"hash": True, "hash_max_size": 9}, {"hash_changed": True, "hash_max_size": 9}, {}])
@pytest.mark.parametrize("lacking", [(), (CHANGED,), (srv.DIFF_FETCH_LIMIT_FEATURE,)])
async def test_a_diff_unhashed_inside_the_images_is_offered_hashed_with_a_limit(monkeypatch, asked, lacking):
    _images(monkeypatch, "too much", lacking)
    out = await srv._into_images_offer("a", "1", {**PLAIN, **asked})
    assert out["into_images_call"]["arguments"]["options"] == {**PLAIN, "into_images": True}
    assert (srv.INTO_IMAGES_UNHASHED in out["into_images_note"]) is bool(asked)
    assert (srv.INTO_IMAGES_CHANGED in out["into_images_note"]) is (not lacking)
    if lacking:
        assert "into_images_hashed_call" not in out
        return
    cap = {"hash_max_size": 9} if asked else {}
    assert out["into_images_hashed_call"] == {"tool": "cdexp_run_analysis", "arguments": {"disk": "a", "volume": "1", "kind": "diff", "options": {
        **PLAIN, "into_images": True, **cap, "hash_changed": True, "fetch_limit": srv.INTO_IMAGES_LIMIT}}}
    srv._check_options("diff", out["into_images_hashed_call"]["arguments"]["options"], {"a", "b"})  # one that can be sent as it is
    assert srv.INTO_IMAGES_LIMIT <= srv.COST_LARGE  # so that no confirm_cost is asked for


@pytest.mark.parametrize("asked", ["hash", "hash_changed"])
async def test_a_diff_that_is_hashed_inside_already_gets_no_second_offer(monkeypatch, asked):
    _images(monkeypatch, None)
    out = await srv._into_images_offer("a", "1", {**PLAIN, asked: True})
    assert out["into_images_call"]["arguments"]["options"] == {**PLAIN, asked: True, "into_images": True}
    assert "into_images_hashed_call" not in out and srv.INTO_IMAGES_CHANGED not in out["into_images_note"]


def test_the_help_says_what_an_image_of_another_size_gets():
    assert "changed image of the same size" in srv.ANALYSIS_HELP["diff"] and 'says "sizes differ"' in srv.ANALYSIS_HELP["diff"]


async def test_cdexp_hashes_what_changed(call, indexed_ntfs):
    if CHANGED not in (await srv._features() or []):
        pytest.skip("this cdexp has no diff-hash-changed")
    out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="diff", wait_seconds=60, options={
        "other_disk": indexed_ntfs, "other_volume": "0", "hash_changed": True})
    assert out["job"]["status"] == "done"
    said = _source("analyses/casework.py")
    for words in ("not hashed: an image; its largest file system is compared inside", "not hashed: an image that was not compared inside either"):
        assert words in said


# -- clock-changes' basis ---------------------------------------------------------------------------------------------

def _basis(row, basis, by=(None, None)):
    return {**row, "basis": basis, "explained_by": by[0], "explained_record": by[1], "source": "words of a later cdexp"
            if basis != "logged" else row["source"]}


def test_the_fields_are_read_before_the_words():
    logged = [_basis(r, "logged") for r in LOGGED]
    traces = [_basis(TRACES[0], "record order", (KERNEL, 502)), _basis(TRACES[1], "record order", (srv.CLOCK_4616_SOURCE, 5874))]
    steps = [_basis(r, b) for r, b in zip(STEPS, ("record order", "record order", "before first boot"))]
    assert srv._clock_counts(logged + traces) == srv._clock_counts(LOGGED + TRACES)
    given, worded = srv._clock_counts(logged + traces + steps), srv._clock_counts(LOGGED + TRACES + STEPS)
    assert given == worded and len(given["inferred"]) == 3


def test_a_trace_of_a_record_not_read_and_a_basis_not_known_are_no_logged_changes():
    trace = _basis(TRACES[0], "record order", (KERNEL, 999))
    counts = srv._clock_counts([trace, _basis(STEPS[0], "something new")])
    assert len(counts["inferred"]) == 2 and not counts["back"] and not counts["forward"]
    assert {b for _, b in counts["jump_bases"]} == {srv.CLOCK_TRACE_BASIS, srv.CLOCK_BASIS_UNKNOWN}


def test_a_logged_change_is_counted_whatever_its_source_says():
    row = {**_logged(KERNEL, 1), "basis": "logged", "source": UNLOGGED}
    assert len(srv._clock_counts([row])["back"]) == 1 and "inferred" not in srv._clock_counts([row])


@pytest.mark.parametrize("basis", [None, 3, "", ["logged"]])
def test_a_basis_that_is_no_text_leaves_the_words(basis):
    counts = srv._clock_counts([{**_step(FIRST_BOOT, "2021-04-25T19:27:29Z"), "basis": basis}])
    assert {b for _, b in counts["jump_bases"]} == {"records stamped before the log's first boot"}


@pytest.mark.parametrize("by", [(KERNEL, True), (KERNEL, "502"), (None, 502)])
def test_an_explanation_not_whole_names_no_record(by):
    assert srv._clock_basis(_basis(TRACES[0], "record order", by)) == ("no change logged", None)


# -- clock-changes' stretches -----------------------------------------------------------------------------------------

STRETCH = {"from": "2021-04-28T14:00:00Z", "until": NEW, "clock_off_seconds": 7198, "basis": "logged", "logged_again": 0,
           "verdict": "7198 s fast; set back by a logged change"}
SHOWN = {"from": STRETCH["from"], "until": NEW, "off_seconds": 7198, "verdict": STRETCH["verdict"]}


async def test_the_stretches_lead_the_status_and_the_page_once(call, monkeypatch):
    summary = {"stretches": [STRETCH], "verdicts": ["a long sentence"]}
    _flag_job(monkeypatch, LOGGED, "clock-changes", summary=summary)
    job = await call("cdexp_job_status", job_id="1-1")
    assert job["clock_stretches"] == [SHOWN] and job["clock_stretches_note"] == srv.CLOCK_STRETCHES_NOTE
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["clock_stretches"] == [SHOWN] and "stretches" not in page["summary"] and "verdicts" not in page["summary"]
    assert list(page).index("clock_stretches") < list(page).index("rows")


def test_stretches_are_read_strictly_cut_and_counted():
    bad = [{**STRETCH, k: v} for k, v in (("from", "x"), ("until", None), ("clock_off_seconds", True), ("clock_off_seconds", 1.5),
                                          ("verdict", 3))]
    out = srv._clock_windows("clock-changes", {"stretches": [None, *bad, *[STRETCH] * 23]})
    assert out["clock_stretches"] == [SHOWN] * 20 and out["clock_stretches_left_out"] == 3
    assert "clock_stretches" not in srv._clock_windows("clock-changes", {"stretches": bad})
    assert "clock_stretches" not in srv._clock_windows("clock-changes", {"stretches": "x", "verdicts": ["v"]})
    long = srv._clock_windows("clock-changes", {"stretches": [{**STRETCH, "verdict": "v" * 5000}]})
    assert len(long["clock_stretches"][0]["verdict"]) == srv.CLOCK_VERDICT_CHARS and "clock_stretches_left_out" not in long
    assert {"clock_stretches", "clock_stretches_left_out", "clock_stretches_note"} <= set(srv.CLOCK_WINDOWS_TOP)
    assert "stretches" in srv.CLOCK_SUMMARY_ONCE


def test_a_verdicts_secret_is_hidden(monkeypatch):
    monkeypatch.setattr(srv, "_scrub_all", lambda text: text.replace("SECRET", "[hidden]"))
    said = srv._clock_windows("clock-changes", {"stretches": [{**STRETCH, "verdict": "x SECRET"}]})
    assert said["clock_stretches"][0]["verdict"] == "x [hidden]"


def test_cdexp_gives_these_fields():
    if "BY_FIRST_BOOT" not in _source("ops.py"):
        pytest.skip("this cdexp has no clock-changes-basis")
    assert 'BY_LOG, BY_ORDER, BY_FIRST_BOOT, BY_LATE = "logged", "record order", "before first boot", "written late"' in _source("ops.py")
    assert '"clock_off_seconds": seconds' in _source("analyses/winruns.py")


# -- fat-orphans' earlier volumes -------------------------------------------------------------------------------------

def _boot(volume="at:16384:4004495360", directories=1):
    return {"offset": 16384, "fs": "fat32", "volume": volume, "cluster_size": 16384, "data_start": 1, "directories": directories,
            "alike": [], "alike_more": 0}


async def test_a_boot_sector_that_places_directories_is_offered_as_a_volume(call, monkeypatch):
    summary = {"unplaced_boot_sectors": [_boot(directories=2), _boot("at:99:1", 0)], "unplaced_boot_sectors_more": {"fitting": 0, "others": 0}}
    _flag_job(monkeypatch, [{"directory": "unplaced@5"}], "fat-orphans", summary=summary)
    job = (await call("cdexp_job_status", job_id="1-1"))
    assert job["earlier_volumes"] == [{"volume": "at:16384:4004495360", "directories": 2, "call": {
        "tool": "cdexp_index_volume", "arguments": {"disk": "pc", "volume": "at:16384:4004495360", "wait_seconds": 120}}}]
    assert job["earlier_volumes_note"] == srv.EARLIER_VOLUMES_NOTE and "earlier_volumes_left_out" not in job
    monkeypatch.setattr(srv, "_closed_jobs", {"1-1"})  # its disk was closed: the call could not run
    assert "earlier_volumes" not in await call("cdexp_job_status", job_id="1-1")


def test_only_volumes_of_cdexps_form_that_place_some_are_offered_and_the_rest_counted():
    bad = [None, "x", _boot("at:1:2; rm"), _boot("0"), _boot(None), _boot(directories=True), _boot(directories="2"), _boot(directories=0)]
    assert srv._earlier_volumes("pc", {"unplaced_boot_sectors": bad}) == {}
    for summary in (None, {}, {"unplaced_boot_sectors": None}, {"unplaced_boot_sectors": "x"}):
        assert srv._earlier_volumes("pc", summary) == {}
    many = {"unplaced_boot_sectors": [_boot(f"at:{i}:9") for i in range(1, 9)], "unplaced_boot_sectors_more": {"fitting": 4, "others": 7}}
    out = srv._earlier_volumes("pc", many)
    assert [v["volume"] for v in out["earlier_volumes"]] == [f"at:{i}:9" for i in range(1, 6)] and out["earlier_volumes_left_out"] == 7
    assert srv._earlier_volumes("pc", {**many, "unplaced_boot_sectors_more": None})["earlier_volumes_left_out"] == 3
    assert srv._earlier_volumes(None, many) == {}


def test_cdexp_gives_the_boot_sectors():
    text = _source("analyses/recovery.py")
    if "unplaced_boot_sectors" not in text:
        pytest.skip("this cdexp tries no earlier boot sector")
    assert '"volume": f["volume"]' in text and '"directories": f["directories"]' in text and '"fitting": uncounted[0]' in text
