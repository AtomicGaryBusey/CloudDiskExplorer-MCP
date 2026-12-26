"""What the reviewer left open on 2026-12-26: a hash computed and dropped at a page's end, and a part's name that a page of a blind
report starts or ends in."""

from __future__ import annotations

import subprocess
import tarfile

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv
from test_1223_clocks import HASHED, SAID, _gate, _limit, _run
from test_round23 import _report


@pytest.mark.parametrize("payload", [b"\0", b"x", b""])
async def test_no_file_is_hashed_and_then_left_out(monkeypatch, payload):
    hashed = []

    async def declared(*_a, **_k):
        return False

    async def get(*_a, **_k):
        return {"size": len(payload)}, {}

    async def post(*_a, **_k):
        return {"ticket": "t"}

    async def download(*_a, **_k):
        hashed.append(1)
        yield payload

    async def later(*_a, **_k):
        return None

    for where, name, fn in ((srv, "_declared", declared), (srv.client, "get", get), (srv.client, "post", post),
                            (srv, "_download_resumed", download), (srv, "_damage_later", later)):
        monkeypatch.setattr(where, name, fn)
    for count, length in [(98, 100), *((n, size) for n in (96, 97, 98, 99, 100) for size in range(85, 125, 4))]:  # the page's edge
        hashed.clear()
        out = await srv.cdexp_hash_files("d", "0", [f"/{n:03}{'a' * length}" for n in range(count)], max_seconds=60)
        assert len(hashed) == len(out["items"]) and out["next_index"] == (len(hashed) if len(hashed) < count else None), (count, length)


REPORT = ("image: EWF, split into 3 parts (a\nquokka one\nquokka two\nb.001 ...)\nchunks: 12\nINCOMPLETE: part quokka\nx is missing and "
          "quokka is here, so only the 1 part before it is read\nINCOMPLETE: part of it\nmodel: Cruzer\nlast line\n")


@pytest.mark.parametrize("step", range(1, 60))
async def test_a_blind_report_read_in_pages_of_any_size_shows_no_part_name(call, monkeypatch, step):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    _report(monkeypatch, REPORT)
    shown, at = "", 0
    while at is not None:
        page = await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=at, max_bytes=step)
        shown, at = shown + page["data"], page["next_offset"]
    assert not [word for word in ("quokka", "uokka", "kka", "b.001", "one", "two") if word in shown.replace(srv.HIDDEN_LABEL, "")], shown
    assert "last line" in shown and "Cruzer" in shown


def test_a_line_that_the_piece_cuts_is_judged_by_what_is_around_it():
    # a name on one line, its end past the piece; and one whose start is before it
    assert srv._blind_lines(b"x\n", b"INCOMPLETE: part quok", b"ka.001 is missing and it is here, so only the 1 part before it is read") == (
        b"INCOMPLETE: part " + srv.PARTS_HIDDEN.encode())
    assert srv._blind_lines(b"x\n", b"INCOMPLETE: part of", b" it\n") == b"INCOMPLETE: part of"
    # a label's line begun before the piece: the placeholder alone, not the line again from its start
    assert srv._blind_lines(b"x\ndescript", b"ion: quokka\nmodel: y", b"") == srv.HIDDEN_LABEL.encode() + b"\nmodel: y"
    assert srv._blind_lines(b"x\nmod", b"el: y\nz", b"") == b"el: y\nz"


@pytest.mark.parametrize("start, end", [("INCOMPLETE: part ", " is missing and quokka is here, so only the 1 part before it is read"),
                                        ("image: split into 3 parts (", " ...)"), ("note: split into 3 parts (", " ...)")])
@pytest.mark.parametrize("fill", ["x" * 70000, "x\n" * 40000], ids=["one line", "many lines"])  # Windows takes no test ID that long
async def test_a_name_whose_end_is_not_in_what_was_read_is_hidden(call, monkeypatch, start, end, fill):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_window_scrubber", lambda: None)
    _report(monkeypatch, "first\n" + start + "quokka" + fill + end + "\nlast\n")
    for offset, size in ((0, 40), (0, 200), (20, 30), (30, 9), (50, 30), (300, 40), (0, None)):
        page = await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=offset, **({"max_bytes": size} if size else {}))
        assert "quo" not in page["data"] and "kka" not in page["data"] and "x" not in page["data"].replace("explorer", ""), (offset, size, page["data"][:200])


async def test_a_blind_page_looks_past_its_end_far_enough_to_hide_no_more(call, monkeypatch):
    """Other words can follow "INCOMPLETE: part": where the report's end is seen, and no end of a name is there, they stay."""
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_window_scrubber", lambda: None)
    _report(monkeypatch, "INCOMPLETE: part of it\nmodel: Cruzer\n" + "row\n" * 10000)
    assert (await call("cdexp_job_result_text", job_id="1-1", format="txt", max_bytes=40))["data"] == "INCOMPLETE: part of it\nmodel: Cruzer\n"


async def test_a_blind_page_sees_a_name_that_goes_on_over_many_lines(call, monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_window_scrubber", lambda: None)
    _report(monkeypatch, "INCOMPLETE: part quokka" + "\n".join("n" * 90 for _ in range(300)) + " is missing and quokka is here, so only the 1 part before it is read\n")
    page = await call("cdexp_job_result_text", job_id="1-1", format="txt", max_bytes=20)
    assert "quo" not in page["data"]


async def test_a_blind_report_is_not_read_as_text_past_where_all_before_can_be_looked_at(call, monkeypatch):
    from conftest import ToolFailed
    monkeypatch.setattr(srv, "BLIND_BACK", 50)
    _report(monkeypatch, REPORT)
    with monkeypatch.context() as blind:
        blind.setenv(srv.HIDE_SOURCES_ENV, "1")
        for offset, size in ((40, 20), (49, 20), (0, 200), (0, None)):
            page = await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=offset, **({"max_bytes": size} if size else {}))
            assert page["truncated"] and offset < page["next_offset"] <= 50  # nothing past it is given
        with pytest.raises(ToolFailed, match="up to byte 50 only"):
            await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=50)
    assert (await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=51))["data"] == REPORT[51:]


# -- acf_920e6326: an estimate is of the index builds that it read, whichever program built them since --------------------------

@pytest.mark.parametrize("read, now, stands", [
    ({"a": "x1", "b": "y1"}, ("x1", "y1"), True), ({"a": "y1", "b": "x1"}, ("x1", "y1"), True),  # older_first swapped them
    ({"a": "x1", "b": "y1"}, ("x2", "y1"), False), ({"a": "x1", "b": "y1"}, ("x1", "y2"), False),
    ({"a": "time-5", "b": "y1"}, ("time-5", "y1"), True), ({"a": "time-5", "b": "y1"}, ("time-6", "y1"), False),
    ({"a": "x1", "b": "x1"}, ("x1", "y1"), False), ({"a": None, "b": "y1"}, (None, "y1"), False), ({"a": "", "b": "y1"}, ("", "y1"), False),
    ({"a": "x1"}, ("x1", "y1"), False), (None, ("x1", "y1"), False), ("odd", ("x1", "y1"), False),
    ({"a": "x1", "b": "y1"}, ("x1", KeyError()), False), ({"a": "x1", "b": "y1"}, ("x1", "gone"), False)])
async def test_an_estimate_stands_for_the_builds_it_read_only(monkeypatch, read, now, stands):
    options = {**HASHED, "other_disk": "old", "other_volume": "1"}
    run = _run(options={**{k: v for k, v in options.items() if k != "hash"}, "hash_estimate": True})
    for since in (False, True):  # a cdexp that does not say which build it is, and one that does
        _gate(monkeypatch, [run], {"9": ([_limit(None, 1)], {**SAID, "index_builds": read} if since else SAID)})
        jobs_get = srv.client.get

        async def declared(feature, since=since):
            return feature == srv.DIFF_ESTIMATE_FEATURE or since and feature in ("index-build", "expect-builds", "diff-held-sizes")

        async def get(*segments, params=None, jobs_get=jobs_get):
            if segments[0] != "disks" or len(segments) != 2:
                return await jobs_get(*segments, params=params)
            build = now[segments[1] == "old"]
            if isinstance(build, Exception):
                raise build
            label = {"pc": "2", "old": "1"}[segments[1]] if build != "gone" else "7"
            return {"volumes": [{"label": "0", "index_build": "other"}, {"label": label, "fs_type": "ntfs", "indexed": True, "index_build": build}]}, {}

        monkeypatch.setattr(srv, "_declared", declared)
        monkeypatch.setattr(srv.client, "get", get)
        assert (await srv._diff_hash_refusal("pc", "2", options) is None) is (stands and since)


@pytest.mark.parametrize("again", ["old", "new"])
async def test_an_index_built_again_by_the_command_line_is_seen(call, cdexp_env, tmp_path, monkeypatch, again):
    if "expect-builds" not in (await srv._features() or []):
        pytest.skip("this cdexp cannot be told which builds to compare")
    for name in ("old", "new"):
        (tmp_path / "f.txt").write_text(name * 100)
        with tarfile.open(tmp_path / f"{name}.tar", "w") as tar:
            tar.add(tmp_path / "f.txt", "f.txt")
        subprocess.run([str(CDEXP), "add", f"{again}-{name}", str(tmp_path / f"{name}.tar")], env=cdexp_env, check=True, capture_output=True)
        await call("cdexp_index_volume", disk=f"{again}-{name}", volume="0", wait_seconds=60)
    options = {"other_disk": f"{again}-new", "other_volume": "0"}
    job = await call("cdexp_run_analysis", disk=f"{again}-old", volume="0", kind="diff", options={**options, "hash_estimate": True}, wait_seconds=60)
    hashed = (f"{again}-old", "0", {**options, "hash": True})
    read = srv._estimate_read  # local disks here, for which cdexp gives no fetch
    monkeypatch.setattr(srv, "_estimate_read", lambda rows, summary, *more: read(
        [{**row, "fetch_both": 0, "fetch_unknown_files": 0} for row in rows], {**summary, "fetch_pages_kept": True}, *more))
    assert (await srv._diff_estimated(*hashed))[0] == job["job"]["id"]
    subprocess.run([str(CDEXP), "index", f"{again}-{again}", "-v", "0"], env=cdexp_env, check=True, capture_output=True)
    assert await srv._diff_estimated(*hashed) is None


@pytest.mark.parametrize("lacking, words, none", [
    ((), "which then decides here", "does not decide here"), (("expect-builds",), "It does not decide here", "which then decides here"),
    (("diff-held-sizes",), "It does not decide here", "which then decides here"),
    (("diff-hash-estimate",), "with hash", "hash_estimate")])
async def test_an_estimate_is_said_to_decide_only_where_it_does(monkeypatch, lacking, words, none):
    _gate(monkeypatch, [], {}, lacking=lacking)
    refusal = await srv._diff_hash_refusal("pc", "2", HASHED)
    assert words in refusal and none not in refusal


@pytest.mark.parametrize("lacking, decides", [((), True), (("index-build",), False), (("expect-builds",), False), (("diff-held-sizes",), False)])
async def test_an_estimate_decides_nothing_with_a_cdexp_that_names_no_build(monkeypatch, lacking, decides):
    _gate(monkeypatch, [_run()], {"9": ([_limit(None, 1)], SAID)}, lacking=lacking)
    assert (await srv._diff_hash_refusal("pc", "2", HASHED) is None) is decides
