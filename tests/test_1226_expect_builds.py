"""A hashed diff that this server let start is of the index builds that its cost was judged by, or of none (cdexp's expect-builds;
security review, acf_920e6326: an index could be built again between this server's look and the diff's start)."""

from __future__ import annotations

import asyncio
import gzip
import os
import re
import subprocess
import tarfile
from pathlib import Path

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv
from test_1223_clocks import GIB, HASHED, SAID, _gate, _limit, _run

SWAPPED = {**SAID, "index_builds": {"a": "old-1", "b": "pc-1"}}  # the job had changed its sides (older_first)


@pytest.fixture
def diff(monkeypatch):
    """Two remote sides with one finished estimate: what cdexp is sent, the index builds there now, and the estimate's rows."""
    options = {**HASHED, "other_disk": "old", "other_volume": "1"}
    kinds = monkeypatch.kinds = {}
    rows, builds, posts = [_limit(None, 1)], {"pc": "pc-1", "old": "old-1"}, []
    _gate(monkeypatch, [_run(options={**{k: v for k, v in options.items() if k != "hash"}, "hash_estimate": True})], {"9": (rows, SWAPPED)})
    gate_get = srv.client.get

    async def get(*segments, params=None):
        if segments[0] == "disks" and len(segments) == 2:
            return {"volumes": [{"label": label, "fs_type": kinds.get(segments[1], "ntfs"), "index_build": builds[segments[1]]} for label in ("1", "2")]}, {}
        return await gate_get(*segments, params=params)

    async def post(*segments, body=None):
        posts.append(body)
        return {}

    async def nothing(*_a, **_k):
        return None

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", lambda started: nothing())
    for name in ("_require", "_check_diff_roots", "_concurrent_refusal", "_parse_unsafe"):
        monkeypatch.setattr(srv, name, nothing)

    async def saved():
        return {"pc", "old"}

    async def words(*_a, **_k):
        return ""

    monkeypatch.setattr(srv, "_saved_names", saved)

    monkeypatch.setattr(srv, "_source_place", words)

    async def run(**more):
        return await srv.cdexp_run_analysis("pc", "diff", volume="2", options=options, **more)

    return run, posts, builds, rows, options


def _token(refused) -> str:
    return re.search(r"confirm_cost_token: (cost-[0-9a-f]{12})", str(refused.value))[1]


async def test_a_confirmed_diff_names_the_estimates_builds_in_the_requests_order(diff):
    """An estimate of one byte asks too: it is a forecast, and nothing holds the run to it (security review)."""
    run, posts, _, _, options = diff
    with pytest.raises(Exception, match="a forecast, not a limit") as refused:
        await run()
    assert posts == []
    await run(confirm_cost=_token(refused))
    assert posts == [{**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}]


async def test_a_token_confirms_the_cost_of_the_index_builds_it_was_given_for_only(diff):
    run, posts, builds, rows, options = diff
    rows[0] = _limit(None, 90 * GIB)
    with pytest.raises(Exception, match="by cdexp's own estimate") as refused:
        await run()
    builds["old"] = "old-2"
    with pytest.raises(Exception, match="not given for the index builds that the volumes have now.*can read every file's data") as again:
        await run(confirm_cost=_token(refused))
    assert posts == []
    await run(confirm_cost=_token(again))
    assert posts == [{**options, "expect_builds": {"a": "pc-1", "b": "old-2"}}]
    builds["old"] = "old-1"
    await run(confirm_cost=_token(refused))
    assert posts[1:] == [{**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}]
    with pytest.raises(Exception, match="not for this call"):
        await run(confirm_cost="cost-000000000000")


async def test_builds_are_looked_at_before_the_sizes_and_the_estimate(diff, monkeypatch):
    run, posts, builds, _, _ = diff

    async def root(*_a):  # sized by the index: it is built again while that is under way
        builds["pc"] = "pc-2"

    monkeypatch.setattr(srv, "_tm_root", root)
    with pytest.raises(Exception, match="can read every file's data") as refused:
        await run()
    assert srv._cost_tokens[_token(refused)][-2:] == (("a", "pc-1"), ("b", "old-1")) and posts == []


@pytest.mark.parametrize("known", [False, None], ids=["an older cdexp", "a side with no index"])
async def test_without_known_builds_none_is_named(diff, monkeypatch, known):
    run, posts, builds, _, options = diff
    if known is None:
        builds["old"] = None
    else:
        declared = srv._declared

        async def older(feature):
            return feature != "expect-builds" and await declared(feature)

        monkeypatch.setattr(srv, "_declared", older)
    with pytest.raises(Exception, match="can read every file's data") as refused:
        await run()
    await run(confirm_cost=_token(refused))
    assert posts == [options]


@pytest.fixture
def summed(diff, monkeypatch):
    """The two sides of 10 GiB compared from folders of 1 GiB each by their indexes; each index is built again once its sum was
    read, which is before the diff starts."""
    _, _, builds, rows, options = diff
    options.update(root_a="/a", root_b="/b", exclude=["/x"], hash_max_size=5 * GIB)
    rows[0] = "no estimate"
    asked, declared = [], srv._declared

    async def root(_disk, _volume, given):
        return given

    async def answer(disk, *_a):
        asked.append(disk)
        builds[disk] = f"{builds[disk]}-again"
        return {"bytes": GIB, "files": 1}

    async def nothing(*_a, **_k):
        return 0

    async def no_images(*_a):
        return 0, 0, 0

    async def says(feature):
        return feature in (srv.DIFF_ROOT_BYTES, srv.DIFF_ROOT_IMAGES) or await declared(feature)

    for name, fn in (("_tm_root", root), ("_root_answer", answer), ("_excluded_bytes", nothing), ("_root_short", nothing),
                     ("_images_sized", no_images), ("_declared", says)):
        monkeypatch.setattr(srv, name, fn)
    return asked


async def test_a_sum_from_an_index_starts_nothing_by_itself(diff, summed):
    """It did until 2026-12-26: no sum of sizes shows the pages that files in many pieces cost (security review)."""
    run, posts, builds, _, options = diff
    with pytest.raises(Exception, match="each costs whole pages") as refused:
        await run()
    assert summed == ["pc", "old"] and posts == []
    builds.update(pc="pc-1", old="old-1")
    await run(confirm_cost=_token(refused))
    assert posts == [{**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}]


@pytest.mark.parametrize("images", [False, True])
@pytest.mark.parametrize("why", ["an older cdexp", "a side with no index", "no answer"])
async def test_no_sum_from_an_index_that_the_diff_cannot_be_held_to_starts_one(diff, summed, monkeypatch, why, images):
    run, posts, builds, _, options = diff
    options["into_images"] = images
    if why == "a side with no index":
        builds["old"] = None
    elif why == "no answer":
        async def gone(_sides):
            raise KeyError("volumes")
        monkeypatch.setattr(srv, "_builds_now", gone)
    else:
        declared = srv._declared

        async def older(feature):
            return feature != "expect-builds" and await declared(feature)

        monkeypatch.setattr(srv, "_declared", older)
    with pytest.raises(Exception) as refused:
        await run()
    said = str(refused.value)
    assert posts == [] and summed == []
    assert f"The sides come to {10 * GIB} and {10 * GIB} bytes (20.0 GiB together)" in said and "These are the whole volumes" in said
    assert "compared from" not in said and (srv.DIFF_IMAGES_UNBOUND in said) is images
    await run(confirm_cost=_token(refused))
    assert posts == [options]


@pytest.fixture
def inside(diff, monkeypatch):
    """The same diff with into_images, its estimate small, and what cdexp's diff-root says of the images under each side."""
    _, _, _, rows, options = diff
    options["into_images"] = True
    monkeypatch.setattr(srv, "_diff_asks", lambda asked: {k: v for k, v in asked.items() if k in ("other_disk", "other_volume")})
    images, declared = {"pc": (1, GIB, 0), "old": (0, 0, 0)}, srv._declared

    async def sized(disk, _volume, _root):
        return images[disk]

    async def says(feature):
        return feature == srv.DIFF_ROOT_IMAGES or await declared(feature)

    monkeypatch.setattr(srv, "_images_sized", sized)
    monkeypatch.setattr(srv, "_declared", says)
    return images


@pytest.mark.parametrize("no_size", [False, True])
@pytest.mark.parametrize("images", [(1, GIB, 0), (1, 0, 0), (1, 0, 1), None])
async def test_no_estimate_starts_a_diff_that_hashes_inside_images(diff, inside, monkeypatch, images, no_size):
    """cdexp builds an inner index that is missing or old again between the estimate and the run, and nothing tells: the
    two volumes' own builds are the same."""
    run, posts, builds, _, options = diff
    if no_size:
        async def size(*_a):
            return None
        monkeypatch.setattr(srv, "_volume_size", size)
    for one, other in (("pc", "old"), ("old", "pc")):
        inside.update({one: images, other: (0, 0, 0)})
        with pytest.raises(Exception, match="not started") as refused:
            await run()
        assert posts == [] and (srv.DIFF_ESTIMATE_INNER in str(refused.value)) is not no_size
    assert builds == {"pc": "pc-1", "old": "old-1"}
    await run(confirm_cost=_token(refused))
    assert posts == [{**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}]


@pytest.mark.parametrize("local, starts", [(("pc", "old"), True), (("pc",), False), (("old",), False)])
async def test_one_local_side_does_not_make_a_diff_local(diff, monkeypatch, local, starts):
    run, posts, *_ = diff

    async def place(disk):
        return "local" if disk in local else None

    monkeypatch.setattr(srv, "_disk_place", place)
    if not starts:
        with pytest.raises(Exception, match="a forecast, not a limit"):
            await run()
    else:
        await run()
    assert len(posts) == starts


@pytest.mark.parametrize("no_size", [False, True])
async def test_a_small_estimate_asks_where_no_side_holds_an_image(diff, inside, monkeypatch, no_size):
    run, posts, *_ = diff
    inside["pc"] = (0, 0, 0)
    if no_size:
        async def size(*_a):
            return None
        monkeypatch.setattr(srv, "_volume_size", size)
    with pytest.raises(Exception, match="gives no size" if no_size else "a forecast, not a limit") as refused:
        await run()
    assert posts == []
    await run(confirm_cost=_token(refused))
    assert len(posts) == 1


async def test_images_of_any_size_need_a_token(diff, inside, monkeypatch):
    """Their own sizes bound nothing: sparse or cluster-sharing files inside come to more."""
    run, posts, _, rows, _ = diff
    rows[0] = "no estimate"

    async def size(*_a):
        return 1

    monkeypatch.setattr(srv, "_volume_size", size)
    inside["pc"] = (1, 1, 0)
    with pytest.raises(Exception) as refused:
        await run()
    assert srv.DIFF_ESTIMATE_SUGGEST in str(refused.value)
    assert posts == []
    await run(confirm_cost=_token(refused))
    assert len(posts) == 1


async def test_a_cdexp_that_does_not_say_which_images_there_are_has_no_estimate_decide(diff, inside, monkeypatch):
    run, posts, *_ = diff
    says = srv._declared

    async def silent(feature):
        return feature != srv.DIFF_ROOT_IMAGES and await says(feature)

    monkeypatch.setattr(srv, "_declared", silent)
    with pytest.raises(Exception, match="not held to that estimate"):
        await run()
    assert posts == []


@pytest.fixture
def unsized(diff, monkeypatch):
    """cdexp gives no size for the volumes of the disks in this set."""
    gone, size = {"old"}, srv._volume_size

    async def sized(disk, volume):
        return None if disk in gone else await size(disk, volume)

    monkeypatch.setattr(srv, "_volume_size", sized)
    return gone


@pytest.mark.parametrize("both", [False, True])
@pytest.mark.parametrize("why", ["an older cdexp", "a side with no index", "no answer", "an outage"])
async def test_no_size_and_no_known_index_start_nothing_and_no_token_does(diff, unsized, monkeypatch, why, both):
    run, posts, builds, _, _ = diff
    if both:
        unsized.add("pc")
    if why == "a side with no index":
        builds["old"] = None
    elif why == "an older cdexp":
        declared = srv._declared

        async def older(feature):
            return feature != "expect-builds" and await declared(feature)

        monkeypatch.setattr(srv, "_declared", older)
    else:
        async def gone(_sides):
            raise KeyError("volumes")

        async def waits(disk):
            return why == "an outage" and disk == "old"

        monkeypatch.setattr(srv, "_builds_now", gone)
        monkeypatch.setattr(srv, "_source_waits", waits)
    for token in (None, "cost-0123456789ab"):
        with pytest.raises(Exception, match="gives no size for a side's volume") as refused:
            await run(**({"confirm_cost": token} if token else {}))
        said = str(refused.value)
        assert "confirm_cost_token" not in said and srv.DIFF_HASH_READS + srv.DIFF_UNSIZED in said
        assert (srv.DIFF_UNSIZED_WAITS in said) is (why == "an outage") and (srv.DIFF_UNSIZED_BUILDS in said) is (why != "an outage")
    monkeypatch.setattr(srv, "_unbound", lambda *_a: asyncio.sleep(0, True))
    monkeypatch.setattr(srv, "_no_such_volume", lambda *_a: asyncio.sleep(0, False))
    with pytest.raises(Exception) as refused:  # round r1232: hash_changed's opened as hash's does
        await srv._diff_unsized("pc", "2", {"hash_changed": True}, None, [("pc", "2"), ("old", "2")], [1, None])
    assert str(refused.value).startswith(srv.DIFF_CHANGED_READS + srv.DIFF_UNSIZED)
    assert posts == []


@pytest.mark.parametrize("listed, said", [
    ({"volumes": [{"label": "0"}, {"label": "1@vss2"}]}, 'there is no volume "1" on disk "old"'),
    ({"volumes": [{"label": "0"}], "layout_skipped": True}, "gives no size"),  # not all of them
    ({"volumes": []}, "gives no size"), ({}, "gives no size"), ({"volumes": [{"label": "1"}]}, "gives no size"),
    ({"volumes": [{"label": "0"}], "at": "at:512"}, "gives no size")])  # cdexp never lists an at: volume
async def test_a_label_that_the_disk_does_not_have_is_named_as_that(diff, monkeypatch, listed, said):
    run, posts, _, _, options = diff
    options["other_volume"] = listed.pop("at", "1")
    get = srv.client.get

    async def answer(*segments, params=None):
        return (listed, {}) if segments == ("disks", "old") else await get(*segments, params=params)

    async def size(disk, _volume):
        return None if disk == "old" else 10 * GIB

    monkeypatch.setattr(srv.client, "get", answer)
    monkeypatch.setattr(srv, "_volume_size", size)
    with pytest.raises(Exception, match=re.escape(said)) as refused:
        await run()
    assert posts == [] and ("index of both volumes" in str(refused.value)) is ("gives no size" in said)


async def test_no_size_but_known_indexes_start_by_a_token_only(diff, unsized):
    run, posts, _, rows, options = diff
    held = {**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}
    for rows[0] in (_limit(None, 1), _limit(None, 90 * GIB), "no estimate"):
        with pytest.raises(Exception, match="gives no size for a side's volume") as refused:
            await run()
        assert posts == []
    await run(confirm_cost=_token(refused))
    assert posts == [held]


async def test_no_size_and_no_held_sizes_start_by_a_token_only(diff, unsized, monkeypatch):
    run, posts, _, _, options = diff
    declared = srv._declared

    async def older(feature):
        return feature != "diff-held-sizes" and await declared(feature)

    monkeypatch.setattr(srv, "_declared", older)
    with pytest.raises(Exception, match="gives no size for a side's volume") as refused:
        await run()
    assert posts == []
    await run(confirm_cost=_token(refused))
    assert posts == [{**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}]


@pytest.mark.parametrize("kind", ["archive", None])
@pytest.mark.parametrize("side", ["pc", "old"])
@pytest.mark.parametrize("no_size", [False, True])
async def test_no_estimate_starts_a_diff_of_an_archive(diff, monkeypatch, kind, side, no_size):
    run, posts, _, _, options = diff
    if no_size:
        async def size(*_a):
            return None

        monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.kinds[side] = kind
    with pytest.raises(Exception, match="not started") as refused:
        await run()
    assert posts == [] and (no_size or srv.DIFF_ARCHIVE in str(refused.value))
    await run(confirm_cost=_token(refused))
    assert posts == [{**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}]


@pytest.mark.parametrize("kind", ["archive", "ntfs"])
async def test_an_estimate_is_offered_as_what_starts_nothing(diff, monkeypatch, kind):
    run, _, _, rows, _ = diff
    rows[0] = "no estimate"
    monkeypatch.kinds["old"] = kind
    with pytest.raises(Exception, match="It starts nothing by itself"):
        await run()


async def test_no_size_known_of_two_local_disks_starts_as_any_size_of_theirs_does(diff, unsized, monkeypatch):
    run, posts, builds, _, options = diff
    builds["old"] = None

    places = {"pc": "local"}

    async def place(disk):
        return places.get(disk)

    monkeypatch.setattr(srv, "_disk_place", place)
    with pytest.raises(Exception, match="gives no size"):
        await run()  # one of them only
    places["old"] = "local"
    await run()
    assert posts == [options]


async def test_an_outage_of_the_side_whose_size_is_known_is_not_named_as_the_cause(diff, unsized, monkeypatch):
    run, posts, _, rows, _ = diff
    rows[0] = "no estimate"
    waiting = {"pc"}

    async def waits(disk):
        return disk in waiting

    monkeypatch.setattr(srv, "_source_waits", waits)
    with pytest.raises(Exception, match="gives no size for a side's volume"):
        await run()
    waiting.add("old")
    with pytest.raises(Exception, match="waiting out an outage of a side's source"):
        await run()
    assert posts == []


@pytest.mark.parametrize("bound", [False, True])
async def test_small_volumes_whose_images_are_not_sized_start_nothing_either(diff, summed, monkeypatch, bound):
    run, posts, _, _, options = diff
    options["into_images"] = True

    async def size(*_a):
        return GIB

    monkeypatch.setattr(srv, "_volume_size", size)
    if bound:
        with pytest.raises(Exception, match="each costs whole pages"):
            await run()
        assert posts == []
        return

    async def unknown(_sides):
        return None

    monkeypatch.setattr(srv, "_builds_now", unknown)
    with pytest.raises(Exception, match="is not in this figure"):
        await run()
    assert posts == []


async def test_a_disk_that_does_not_answer_is_no_reason_to_fail(diff, monkeypatch):
    run, posts, _, _, options = diff

    async def gone(_sides):
        raise KeyError("volumes")

    monkeypatch.setattr(srv, "_builds_now", gone)
    with pytest.raises(Exception, match="can read every file's data"):
        await run()


async def test_an_estimate_that_is_shown_always_gives_its_builds(diff, monkeypatch):
    """Also where the disk did not answer the look before it."""
    run, posts, _, _, options = diff
    looks, real = [], srv._builds_now

    async def second(sides):
        looks.append(sides)
        return await real(sides) if len(looks) > 1 else None

    monkeypatch.setattr(srv, "_builds_now", second)
    with pytest.raises(Exception, match="a forecast, not a limit") as refused:
        await run()
    looks.clear()
    await run(confirm_cost=_token(refused))
    assert posts == [{**options, "expect_builds": {"a": "pc-1", "b": "old-1"}}]


async def test_an_agent_cannot_name_the_builds_itself(call):
    with pytest.raises(ToolFailed, match="expect_builds"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="diff", options={
            "other_disk": "ntfs", "other_volume": "0", "expect_builds": {"a": "x", "b": "y"}})


async def test_the_ended_job_says_that_nothing_was_compared():
    job = {"id": 1, "kind": "analysis", "analysis": "diff", "status": "error", "error_code": "index_changed", "message": "x"}
    out = await srv._finished(job)
    assert next(iter(out)) == "index_changed_note" and "no sign that the sides are alike" in out["index_changed_note"]
    assert "index_changed_note" not in await srv._finished({**job, "error_code": "other"})


@pytest.mark.parametrize("again", ["old", "new"])
async def test_an_index_built_again_just_before_the_start_ends_the_diff_unread(call, cdexp_env, tmp_path, monkeypatch, again):
    if "expect-builds" not in (await srv._features() or []):
        pytest.skip("this cdexp cannot be told which builds to compare")
    for name in ("old", "new"):
        (tmp_path / "f.txt").write_text(name * 100)
        with tarfile.open(tmp_path / f"{name}.tar", "w") as tar:
            tar.add(tmp_path / "f.txt", "f.txt")
        subprocess.run([str(CDEXP), "add", f"e{again}-{name}", str(tmp_path / f"{name}.tar")], env=cdexp_env, check=True, capture_output=True)
        await call("cdexp_index_volume", disk=f"e{again}-{name}", volume="0", wait_seconds=60)
    monkeypatch.setattr(srv, "DIFF_OWN_SMALL", -1)  # no limit of this server's own (test_1229_round.py): this is of the token
    options = {"other_disk": f"e{again}-new", "other_volume": "0"}
    await call("cdexp_run_analysis", disk=f"e{again}-old", volume="0", kind="diff", options={**options, "hash_estimate": True}, wait_seconds=60)

    async def size(*_a):
        return 90 * GIB

    async def place(*_a):
        return "remote"

    monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.setattr(srv, "_disk_place", place)
    monkeypatch.setattr(srv, "_packed", lambda _sides: _false())  # an archive always asks: this is of the indexes
    _fetch_known(monkeypatch)
    hashed = {"disk": f"e{again}-old", "volume": "0", "kind": "diff", "options": {**options, "hash": True}, "wait_seconds": 60}
    hashed["confirm_cost"] = await _asked(call, hashed, "a forecast, not a limit")
    assert (await call("cdexp_run_analysis", **hashed))["job"]["status"] == "done"
    looked = srv._too_costly

    async def then_built_again(*args):
        refused = await looked(*args)
        subprocess.run([str(CDEXP), "index", f"e{again}-{again}", "-v", "0"], env=cdexp_env, check=True, capture_output=True)
        return refused

    monkeypatch.setattr(srv, "_too_costly", then_built_again)
    out = await call("cdexp_run_analysis", **hashed)
    assert out["job"]["status"] == "error" and out["job"]["error_code"] == "index_changed" and "index_changed_note" in out["job"], out
    assert "index_changed_note" in await call("cdexp_job_status", job_id=out["job"]["id"])
    monkeypatch.setattr(srv, "_too_costly", looked)
    hashed["confirm_cost"] = await _asked(call, hashed, "each costs whole pages")  # the estimate was of the index before
    assert (await call("cdexp_run_analysis", **hashed))["job"]["status"] == "done"


async def test_an_index_inside_an_image_that_is_gone_is_built_again_with_nothing_said(call, cdexp_env, tmp_path, monkeypatch):
    """Real cdexp: the outer builds stay the same, and the run makes the inner indexes anew. So the estimate starts nothing."""
    if not {"expect-builds", "diff-into-images", "diff-root-images"} <= set(await srv._features() or []):
        pytest.skip("this cdexp cannot be told which builds to compare, or does not look inside images")
    floppy = gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "floppy-1440.img.gz").read_bytes())
    sides = {"old": floppy, "new": floppy[:-1] + bytes([floppy[-1] ^ 1])}
    for name, data in sides.items():
        (tmp_path / "vm.img").write_bytes(data)
        os.utime(tmp_path / "vm.img", (1_700_000_000, 1_700_000_000 + (name == "new")))
        (tmp_path / "one.bin").write_bytes(b"1" * ((20 << 20) + len(name) + (name == "new")))  # of a size of its own: never hashed
        with tarfile.open(tmp_path / f"{name}.tar", "w") as tar:
            tar.add(tmp_path / "vm.img", "vm.img")
            tar.add(tmp_path / "one.bin", f"{name}.bin")
        subprocess.run([str(CDEXP), "add", f"inside-{name}", str(tmp_path / f"{name}.tar")], env=cdexp_env, check=True, capture_output=True)
        await call("cdexp_index_volume", disk=f"inside-{name}", volume="0", wait_seconds=60)

    def indexes():
        return {p for p in Path(cdexp_env["CDEXP_CACHE"]).rglob("*") if p.is_file() and p.read_bytes()[:15] == b"SQLite format 3"}

    outer = indexes()
    options = {"other_disk": "inside-new", "other_volume": "0", "into_images": True}
    where = {"disk": "inside-old", "volume": "0", "kind": "diff", "wait_seconds": 60}
    estimate = await call("cdexp_run_analysis", **where, options={**options, "hash_estimate": True})
    assert estimate["job"]["status"] == "done"
    inner = indexes() - outer
    assert len(inner) == 2, inner
    pair = [("inside-old", "0"), ("inside-new", "0")]
    builds = await srv._builds_now(pair)
    for path in inner:
        path.unlink()

    async def size(*_a):
        return 90 * GIB

    async def place(*_a):
        return "remote"

    monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.setattr(srv, "_disk_place", place)
    _fetch_known(monkeypatch)
    monkeypatch.setattr(srv, "COST_LARGE", 15 << 20)  # between the estimate, about 6 MB, and all of a side
    with pytest.raises(ToolFailed, match="by cdexp's own estimate.*not held to that estimate") as refused:
        await call("cdexp_run_analysis", **where, options={**options, "hash": True})
    assert not indexes() & inner
    ran = await call("cdexp_run_analysis", **where, options={**options, "hash": True}, confirm_cost=_token(refused))
    assert ran["job"]["status"] == "done" and await srv._builds_now(pair) == builds and inner <= indexes()


async def _false():
    return False


async def _asked(call, arguments, words):
    """The token of a call that is refused with these words. An old token in arguments confirms nothing by then."""
    with pytest.raises(ToolFailed, match=words) as refused:
        await call("cdexp_run_analysis", **arguments)
    return _token(refused)


def _fetch_known(monkeypatch):
    """The disks here are local, for which cdexp gives no fetch: say that it is as many bytes as are read."""
    read = srv._estimate_read
    monkeypatch.setattr(srv, "_estimate_read", lambda rows, summary, *more: read(
        [{**row, "fetch_both": row["bytes_a"], "fetch_unknown_files": 0} for row in rows], {**summary, "fetch_pages_kept": True}, *more))


async def test_a_small_diff_of_remote_disks_starts_by_a_token_only(call, cdexp_env, tmp_path, monkeypatch):
    """Real cdexp, two floppy disks taken for remote ones: the diff asks, with an estimate too, and says what is known."""
    if not {"expect-builds", "diff-held-sizes"} <= set(await srv._features() or []):
        pytest.skip("this cdexp does not stop at a file's size in the index")
    monkeypatch.setattr(srv, "DIFF_OWN_SMALL", -1)  # no limit of this server's own (test_1229_round.py): this is of the token
    floppy = gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "floppy-1440.img.gz").read_bytes())
    for name, data in {"old": floppy, "new": floppy[:-1] + bytes([floppy[-1] ^ 1])}.items():
        (tmp_path / f"{name}.img").write_bytes(data)
        with tarfile.open(tmp_path / f"{name}.tar", "w") as tar:
            tar.add(tmp_path / f"{name}.img", "f.bin")
        for kind in ("img", "tar"):
            subprocess.run([str(CDEXP), "add", f"held-{name}-{kind}", str(tmp_path / f"{name}.{kind}")], env=cdexp_env, check=True, capture_output=True)
            await call("cdexp_index_volume", disk=f"held-{name}-{kind}", volume="0", wait_seconds=60)

    async def place(*_a):
        return "remote"

    monkeypatch.setattr(srv, "_disk_place", place)

    def of(kind, how="hash"):
        return {"disk": f"held-old-{kind}", "volume": "0", "kind": "diff", "wait_seconds": 60,
                "options": {"other_disk": f"held-new-{kind}", "other_volume": "0", how: True}}

    await _asked(call, of("img"), "each costs whole pages")
    for kind in ("img", "tar"):
        assert (await call("cdexp_run_analysis", **of(kind, "hash_estimate")))["job"]["status"] == "done"
    await _asked(call, of("img"), "each costs whole pages")  # a local disk's estimate says nothing of a fetch
    _fetch_known(monkeypatch)
    token = await _asked(call, of("img"), "a forecast, not a limit")
    assert (await call("cdexp_run_analysis", **of("img"), confirm_cost=token))["job"]["status"] == "done"
    await _asked(call, of("tar"), "a side is an archive")
