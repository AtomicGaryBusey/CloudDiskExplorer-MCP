"""Fixes from the evaluation round on mcp-stable-20261226b: a small hashed diff starts with a fetch_limit of this server's own, and a
where that leaves out true or yes on a column of other words says that it left nothing out."""

from __future__ import annotations

import io
import subprocess
import tarfile

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP, ToolFailed
from test_1223_clocks import GIB, _limit
from test_1226_expect_builds import _token, diff  # noqa: F401 (fixture)
from test_1226_fetch_limit import LIMIT, limited, served  # noqa: F401 (fixtures)
from test_1227_round import WORDS, _where

OWN = {"fetch_limit": srv.DIFF_OWN_LIMIT}
BUILDS = {"expect_builds": {"a": "pc-1", "b": "old-1"}}


@pytest.fixture
def small(limited, monkeypatch):  # noqa: F811
    """The limited fixture, with what cdexp's job list holds (an exception: it does not answer)."""
    listed, get = [], srv.client.get

    async def with_jobs(*segments, params=None):
        if segments != ("jobs",):
            return await get(*segments, params=params)
        if listed and isinstance(listed[0], Exception):
            raise listed[0]
        return (await get(*segments, params=params))[0] + listed, {}

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", with_jobs)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_runs", dict(srv._runs))
    return (*limited, listed)


async def _refused(run, posts):
    with pytest.raises(Exception, match="confirm_cost_token") as refused:
        await run()
    assert posts == []
    return refused


async def test_a_small_estimate_starts_with_the_servers_own_limit(small):
    run, posts, _, _, options, *_ = small
    before = dict(options)
    await run()
    assert posts == [{**options, **OWN, **BUILDS}] and options == before  # the agent's own options are left as they were


@pytest.mark.parametrize("over, starts", [(0, True), (1, False)])
async def test_the_sizes_count_where_there_is_no_estimate(small, monkeypatch, over, starts):
    run, posts, _, rows, *_ = small
    rows[0] = "no estimate"
    each = srv.DIFF_OWN_SMALL // 2

    async def size(disk, _volume):
        return each + (over if disk == "old" else 0)

    monkeypatch.setattr(srv, "_volume_size", size)
    if starts:
        await run()
        assert posts[0]["fetch_limit"] == srv.DIFF_OWN_LIMIT
    else:
        await _refused(run, posts)


async def test_a_large_one_and_an_older_cdexp_are_refused_as_before(small):
    run, posts, _, rows, _, lacking, _ = small
    lacking.add(LIMIT)
    await _refused(run, posts)
    lacking.clear()
    rows[0] = _limit(None, 90 * GIB)
    refused = await _refused(run, posts)
    await run(confirm_cost=_token(refused))
    assert "fetch_limit" not in posts[0]


async def test_a_limit_of_the_agents_is_not_replaced(small):
    run, posts, _, _, options, *_ = small
    options["fetch_limit"] = 5 * GIB  # over what starts without a token
    await _refused(run, posts)


def _sides_of(monkeypatch, each):
    async def size(*_a):
        return each

    monkeypatch.setattr(srv, "_volume_size", size)


async def test_images_whose_contents_are_not_counted_are_no_small_diff(small, monkeypatch):
    run, posts, _, rows, options, *_ = small
    rows[0] = "no estimate"
    _sides_of(monkeypatch, 5)
    options["into_images"] = True
    await _refused(run, posts)


async def test_nor_are_images_that_an_estimate_counted(small, monkeypatch):
    run, posts, _, _, options, *_ = small
    options["into_images"] = True

    async def estimated(*_a):
        return "1-9", 5, {"a": "pc-1", "b": "old-1"}

    monkeypatch.setattr(srv, "_diff_estimated", estimated)
    await _refused(run, posts)


@pytest.mark.parametrize("ran, starts", [
    (("pc", "2", "diff", {"other_disk": "x"}), False), (("x", "2", "diff", {"other_disk": "old"}), False),
    (("old", "1", "diff", {}), False), (None, False), (("x", "2", "diff", {"other_disk": "y"}), True), (("x", "2", "diff", {}), True)])
async def test_where_no_limit_could_be_kept_none_is_added(small, ran, starts):
    run, posts, *_, listed = small
    listed.append({"id": 7, "kind": "analysis", "status": "error", "error_code": srv.LIMIT_NOT_KEPT})
    if ran:
        srv._runs["1-7"] = ran
    if starts:
        await run()
        assert posts[0]["fetch_limit"] == srv.DIFF_OWN_LIMIT
    else:
        await _refused(run, posts)


async def test_another_error_does_not_stop_it_and_an_unread_job_list_does(small, monkeypatch):
    run, posts, *_, listed = small
    _sides_of(monkeypatch, 5)  # small with no estimate too, which needs the job list itself
    listed.append({"id": 7, "kind": "analysis", "status": "error", "error_code": srv.FETCH_LIMIT})
    srv._runs["1-7"] = ("pc", "2", "diff", {"other_disk": "old"})
    await run()
    assert posts.pop()["fetch_limit"] == srv.DIFF_OWN_LIMIT
    listed[:] = [OSError("gone")]
    await _refused(run, posts)


async def test_a_run_beside_another_is_confirmed_with_the_limit(small, monkeypatch):
    run, posts, *_ = small

    async def beside():
        return "not started: another job runs"

    monkeypatch.setattr(srv, "_concurrent_refusal", beside)
    refused = await _refused(run, posts)
    await run(confirm_cost=_token(refused))
    assert posts == [{**small[4], **OWN, **BUILDS}]


@pytest.mark.parametrize("own", [True, False])
async def test_the_offer_inside_images_keeps_hash_where_it_would_start(monkeypatch, own):
    async def yes(*_a, **_k):
        return True

    async def sized(*_a):
        return (1, 5, 0)

    async def refusal(*_a, small=None):
        small.append(5)
        return "refused"

    async def limit(disk, options, small):
        assert (disk, options["into_images"], small) == ("pc", True, [5])
        return own

    for name, what in (("_declared", yes), ("_images_sized", sized), ("_diff_hash_refusal", refusal), ("_own_limit", limit)):
        monkeypatch.setattr(srv, name, what)
    out = await srv._into_images_offer("pc", "2", {"other_disk": "old", "hash": True})
    assert ("hash" in out["into_images_call"]["arguments"]["options"]) is own


async def test_a_small_remote_diff_starts_and_says_its_limit(call, cdexp_env, served, monkeypatch):  # noqa: F811
    if LIMIT not in (await srv._features() or []):
        pytest.skip("this cdexp has no fetch_limit")
    serve, _ = served
    for name, byte in (("a", b"a"), ("b", b"b")):
        held = io.BytesIO()
        with tarfile.open(fileobj=held, mode="w") as tar:
            info = tarfile.TarInfo("same-size.bin")
            info.size = 1 << 20
            tar.addfile(info, io.BytesIO(byte * info.size))
        subprocess.run([str(CDEXP), "add", f"tiny-{name}", serve(f"{name}.tar", held.getvalue())], env=cdexp_env, check=True, capture_output=True)
        await call("cdexp_index_volume", disk=f"tiny-{name}", volume="0", wait_seconds=60)
    asked = {"disk": "tiny-a", "volume": "0", "kind": "diff", "wait_seconds": 60}
    out = await call("cdexp_run_analysis", **asked, options={"other_disk": "tiny-b", "other_volume": "0", "hash": True})
    assert out["job"]["status"] == "done"
    assert out["fetch_limit_added"] == srv.DIFF_OWN_LIMIT and out["fetch_limit_added_note"] == srv.DIFF_OWN_LIMIT_NOTE
    rows = await call("cdexp_job_results", job_id=out["job"]["id"])
    assert [r["change"] for r in rows["rows"]] == ["modified"]
    out = await call("cdexp_run_analysis", **asked, options={"other_disk": "tiny-b", "other_volume": "0"})
    assert "fetch_limit_added" not in out
    monkeypatch.setattr(srv, "DIFF_OWN_SMALL", -1)
    options = {"other_disk": "tiny-b", "other_volume": "0", "hash": True}
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", **asked, options=options)
    out = await call("cdexp_run_analysis", **asked, options=options, confirm_cost=_token(refused))
    assert out["job"]["status"] == "done" and "fetch_limit_added" not in out


# -- where: true, yes and their like on a column of other words ---------------------------------------------------------

@pytest.mark.parametrize("test", [{"not_in": [True, "yes"]}, {"not": "true"}, {"not": ["Yes ", "TRUE"]}, {"not_in": ["no"]},
                                  {"not": "false", "not_in": [False]}])
async def test_leaving_out_true_in_words_says_that_it_left_nothing_out(call, monkeypatch, test):
    out = await _where(call, monkeypatch, WORDS, {"kept": test})
    assert out["matched"] == 3 and out["where_bool_not_columns"] == ["kept"]
    assert out["where_bool_not_note"] == srv.WHERE_BOOL_NOT_NOTE and out["where_values_seen"]["kept"] == ["live", "missing"]


@pytest.mark.parametrize("cells, test", [
    (["yes", "live"], {"not_in": ["yes"]}), (["YES", "live"], {"not": "yes"}),  # it left a row out
    (["unknown", "live"], {"not": "no"}),  # inside a longer word too, as not reads it
    ([True, "live"], {"not": "yes"}), (["live"], {"not": "gone"}), (["live"], {"not_in": [True, "gone"]}),
    (["live"], {"not": ["true", "gone"]}), (["live"], {"not_prefix": "true"})])
async def test_no_word_where_a_row_was_left_out_or_another_was_tested(call, monkeypatch, cells, test):
    out = await _where(call, monkeypatch, [{"kept": c} for c in cells], {"kept": test})
    assert not {"where_bool_not_columns", "where_bool_not_note"} & set(out)


async def test_case_counts_where_the_test_says_so(call, monkeypatch):
    rows = [{"kept": "YES"}, {"kept": "live"}]
    for test in ({"not_in": ["yes"]}, {"not": "yes"}):
        out = await _where(call, monkeypatch, rows, {"kept": {**test, "case_sensitive": True}})
        assert out["matched"] == 2 and out["where_bool_not_columns"] == ["kept"]
