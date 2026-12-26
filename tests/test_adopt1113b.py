"""cdexp adoptions (2026-11-13, 2): backlog items 53 (cdexp's answers to item 51: diff-root?root=/ sizes a whole-volume
hashed diff side; 3570b56 download-kind-header: read_file and read_files show kind and a link's target; 167368b
nonzero-live: offered, explained, and taken into not_recovered), 54 (cdexp 13cc012: a URL cut keeps its fragment, and
browser-history's url brings state) and 55 (cdexp 45a14df: deleted ext names sharing an inode are counted on ls, find and
job pages; a cleared size is null, which nothing here reads as a size)."""
from __future__ import annotations

from urllib.parse import quote

import pytest
from test_batchA import BACKUP, OPTIONS, _bytes_gate, _file
from test_r1110b import GIB
from test_r1112 import MAP_JOB, _cdexp_jobs
from test_round26 import Volume, _done, _job
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv

ROUTE = ["diff-root-route", "diff-root-bytes"]
B1 = {"root": "/", "bytes": 1, "unread_dirs": 0, "unread_dirs_unnamed": 0}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_search_pace", "_files_run", "_file_seconds", "_has_cache", "_has_facts",
                 "_job_wanted", "_not_recovered_kept", "_offers", "_job_offers", "_nonzero_pace", "_cost_tokens"):
        monkeypatch.setattr(srv, name, {})


# -- 53 (1): a whole-volume side sized by diff-root?root=/ ------------------------------------------------------------

async def test_a_whole_volume_side_is_sized_by_cdexps_total_for_the_root(monkeypatch):
    finds, asked = _bytes_gate(monkeypatch, {"a": {"root": "/", "bytes": 6 * GIB}, "b": {"root": "/", "bytes": 5 * GIB}})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert f"come to {6 * GIB} and {5 * GIB} bytes" in refused
    for side in "AB":
        assert (f" Side {side} is compared from its whole volume: its files are counted by cdexp's total of their "
                "sizes (each hard link's name counted, an upper bound).") in refused
    # root "/" passed explicitly: with no root a Time Machine volume answers for its backup folder
    assert ("a", {"root": "/"}) in asked and ("b", {"root": "/"}) in asked and finds == []


async def test_a_whole_volume_total_under_the_limit_starts(monkeypatch):
    _bytes_gate(monkeypatch, {"a": {"root": "/", "bytes": 3 * GIB}, "b": {"root": "/", "bytes": str(4 * GIB - srv.DIFF_ESTIMATE_FILE)}})
    assert await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True}) is None  # decimal text is a total


async def test_the_whole_volumes_excludes_are_taken_off_by_logical_size(monkeypatch):
    listing = [_file("/Users/u/VM.vmdk", 2 * GIB, allocated=9 * GIB, ref=5),
               _file("/Users/u/VM.vmdk", 2 * GIB, allocated=9 * GIB, ref=5)]  # a second name of one file: once
    finds, _ = _bytes_gate(monkeypatch, {"a": {"root": "/", "bytes": 8 * GIB}, "b": {"root": "/", "bytes": 1}},
                           {("a", "/Users/u"): (listing, False)})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "exclude": ["/Users/u/VM.vmdk"]})
    assert f"come to {6 * GIB} and 1 bytes" in refused
    assert f"its files are counted by cdexp's total of their sizes (each hard link's name counted, an upper bound), " \
           f"less the {2 * GIB} bytes of files its excludes leave out." in refused
    assert ("a", "VM.vmdk", "/Users/u", None) in finds  # allocated never asked: cdexp's total is of logical sizes
    assert ", less the" not in refused.split(" Side")[0]  # not the volume-less-allocated sentence


async def test_with_deleted_the_roots_deleted_bytes_are_counted(monkeypatch):
    _bytes_gate(monkeypatch, {"a": {"root": "/", "bytes": 3 * GIB, "deleted_bytes": 2 * GIB},
                              "b": {"root": "/", "bytes": 1, "deleted_bytes": 0}},
                features=ROUTE + ["diff-root-deleted"])
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "deleted": True})
    assert f"come to {5 * GIB} and 1 bytes" in refused
    assert f", and its deleted file entries' {2 * GIB} bytes" in refused and srv.DIFF_DELETED_MORE not in refused


@pytest.mark.parametrize("answer", [{"root": "/", "bytes": GIB, "unread_dirs": 2, "unread_dirs_unnamed": 0},
                                    {"root": "/", "bytes": GIB, "unread_dirs": 0}])
async def test_a_short_whole_volume_total_counts_the_volume(monkeypatch, answer):
    _bytes_gate(monkeypatch, {"a": answer, "b": B1}, features=ROUTE + ["diff-root-unread"])
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert f"come to {10 * GIB} and 1 bytes" in refused
    assert (" Side A is compared from its whole volume, whose total cdexp gives short (its index build could not read "
            "some folders): the volume's size is counted.") in refused


@pytest.mark.parametrize("answer", [{"root": "/"}, {"root": "/", "bytes": True}, {"root": "/", "bytes": -1},
                                    {"root": "/2026-10-01-120000.backup", "bytes": 1}, RuntimeError("down")])
async def test_no_total_for_the_root_counts_the_volume_less_its_excludes_as_before(monkeypatch, answer):
    listing = [_file("/x.iso", 3 * GIB, allocated=2 * GIB)]
    finds, _ = _bytes_gate(monkeypatch, {"a": answer, "b": B1},
                           {("a", "/"): (listing, False)}, features=ROUTE + ["diff-root-unread"])
    monkeypatch.setattr(srv, "_tm_root", lambda *a: _root("/"))
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "exclude": ["/x.iso"]})
    assert f"come to {8 * GIB} and 1 bytes" in refused  # less the allocated bytes, as before
    assert "Side A" not in refused and "short" not in refused
    assert ("a", "x.iso", "/", {"allocated": 1}) in finds


async def test_an_older_cdexp_is_not_asked_for_the_roots_total(monkeypatch):
    _, asked = _bytes_gate(monkeypatch, {"a": {"root": "/", "bytes": 1}, "b": {"root": "/", "bytes": 1}},
                           features=["diff-root-route"])
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert f"come to {10 * GIB} and {10 * GIB} bytes" in refused
    assert all(params is None for _, params in asked)


async def test_a_folder_side_beside_a_whole_one_keeps_its_own_root(monkeypatch):
    _, asked = _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "bytes": 7 * GIB}, "b": {"root": "/", "bytes": 1}})
    await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert ("a", {"root": "/"}) not in asked and ("b", {"root": "/"}) in asked


async def _root(value):
    return value


# -- 53 (2): a download's kind and a link's target -------------------------------------------------------------------

def _download(monkeypatch, sent: dict, features=("download-kind-header",), data=b"../target"):
    asked: list = []

    async def post(*segments, body=None):
        return {"ticket": "t", "expires_in": 60}

    async def chunks(segments, ticket, params=None, headers=None):
        asked.append(headers is not None)
        if headers is not None:
            headers.update(sent)
        yield data

    async def feats():
        return list(features)

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_features", feats)
    return asked


LINK = "/var/www/../ünï cødé %/x"


async def test_read_file_gives_a_links_kind_and_target_decoded(call, monkeypatch):
    asked = _download(monkeypatch, {"x-cdexp-kind": "symlink", "x-cdexp-link": quote(LINK, safe="/")})
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/l")
    assert asked == [True]
    assert out["kind"] == "symlink" and out["link"] == LINK and out["link_note"] == srv.LINK_NOTE
    assert "link_may_be_cut" not in out and out["_untrusted"]


async def test_a_file_gives_its_kind_alone(call, monkeypatch):
    _download(monkeypatch, {"X-Cdexp-Kind": "file"}, data=b"hello")
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/f")
    assert out["kind"] == "file" and "link" not in out and "link_note" not in out


@pytest.mark.parametrize("kind", ["File", "sym link", "x" * 33, "", "1file"])
async def test_a_kind_not_a_short_word_is_left_out(call, monkeypatch, kind):
    _download(monkeypatch, {"x-cdexp-kind": kind})
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/f")
    assert "kind" not in out


async def test_without_the_feature_no_header_is_asked_for_or_read(call, monkeypatch):
    asked = _download(monkeypatch, {"x-cdexp-kind": "symlink", "x-cdexp-link": "a"}, features=())
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/l")
    assert asked == [False] and "kind" not in out and "link" not in out


async def test_a_link_as_long_as_cdexp_sends_may_be_cut(call, monkeypatch):
    _download(monkeypatch, {"x-cdexp-link": quote("é" * srv.DOWNLOAD_LINK_MAX)})
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/l")
    assert out["link_may_be_cut"] is True and out["link_cut_note"] == srv.LINK_CUT_NOTE
    assert out["link_note"] == srv.LINK_NOTE  # a link target, whatever the kind says
    _download(monkeypatch, {"x-cdexp-link": quote("é" * (srv.DOWNLOAD_LINK_MAX - 1))})
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/l")
    assert "link_may_be_cut" not in out


async def test_a_link_is_scrubbed_as_evidence(call, monkeypatch):
    _download(monkeypatch, {"x-cdexp-kind": "symlink", "x-cdexp-link": quote("/mnt/hidden-source/x")})
    seen: list = []

    def scrub(value, scrub=None):
        seen.append(value)
        return {k: v.replace("hidden-source", "[a source]") for k, v in value.items()}

    monkeypatch.setattr(srv, "_scrub_cells", scrub)
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/l")
    assert out["link"] == "/mnt/[a source]/x" and seen == [{"link": "/mnt/hidden-source/x"}]


async def test_read_files_items_carry_kind_and_link_with_the_short_note(call, monkeypatch):
    asked = _download(monkeypatch, {"x-cdexp-kind": "symlink", "x-cdexp-link": quote("/etc/x")})
    out = await call("cdexp_read_files", disk="ext", volume="1", paths=["/a", "/b"])
    assert asked == [True, True]
    for item in out["items"]:
        assert item["kind"] == "symlink" and item["link"] == "/etc/x" and item["link_note"] == srv.LINK_SHORT
    _download(monkeypatch, {"x-cdexp-link": quote("é" * srv.DOWNLOAD_LINK_MAX)})
    item = (await call("cdexp_read_files", disk="ext", volume="1", paths=["/a"]))["items"][0]
    assert item["link_may_be_cut"] is True and "link_cut_note" not in item
    asked = _download(monkeypatch, {"x-cdexp-kind": "symlink"}, features=())
    item = (await call("cdexp_read_files", disk="ext", volume="1", paths=["/a"]))["items"][0]
    assert asked == [False] and "kind" not in item


def test_a_bad_percent_escape_is_kept_readable():
    assert srv._download_kind({"x-cdexp-link": "%ff%2Fa"})["link"] == "�/a"


# -- 53 (3): nonzero-map live ----------------------------------------------------------------------------------------

MAP_SUMMARY = {"scanned_from": 4096, "min_run": 8192, "granularity": 512, "max_runs": 50, "truncated": False}
MAP_ROWS = [{"offset": 4096, "length": 8192, "end": 12288, "disk_offset": None}]


def _live_calls(out: dict) -> list:
    return [c for c in out.get("next_calls", []) if c["arguments"].get("kind") == "nonzero-map"]


async def test_a_map_without_live_offers_itself_with_live_on_the_same_numbers(monkeypatch):
    _job(monkeypatch, MAP_ROWS, "nonzero-map", ["nonzero-map", "nonzero-live"], summary=MAP_SUMMARY)
    _generation(monkeypatch)
    srv._job_options["1-1"] = {}
    out = await srv._finished(_done("nonzero-map"))
    [call] = _live_calls(out)
    assert call["arguments"] == {"disk": "pc", "volume": "2", "kind": "nonzero-map", "options": {
        "live": True, "start": 4096, "min_run": 8192, "granularity": 512, "max_runs": 50}}
    assert call["why"] == srv.NEXT_WHY["nonzero-live"] + srv.NONZERO_LIVE_COST


@pytest.mark.parametrize("features, summary, volume", [
    (["nonzero-map"], MAP_SUMMARY, Volume()),  # not declared
    (["nonzero-map", "nonzero-live"], {**MAP_SUMMARY, "live": True, "live_bytes": 0}, Volume()),  # already with live
    (["nonzero-map", "nonzero-live"], {**MAP_SUMMARY, "not_live_bytes": 3}, Volume()),
    (["nonzero-map", "nonzero-live"], {**MAP_SUMMARY, "live_bytes": 3}, Volume()),
    (["nonzero-map", "nonzero-live"], {**MAP_SUMMARY, "live": True}, Volume()),
    (["nonzero-map", "nonzero-live"], MAP_SUMMARY, Volume(unindexed={"2"})),  # live needs the index
    (["nonzero-map", "nonzero-live"], MAP_SUMMARY, Volume(broken=True)),  # not known: no offer on a guess
])
async def test_no_live_offer_where_it_cannot_run_or_already_did(monkeypatch, features, summary, volume):
    _job(monkeypatch, MAP_ROWS, "nonzero-map", features, volume, summary=summary)
    _generation(monkeypatch)
    assert _live_calls(await srv._finished(_done("nonzero-map"))) == []


async def test_an_unindexed_answer_is_not_kept(monkeypatch):
    volume = _job(monkeypatch, MAP_ROWS, "nonzero-map", ["nonzero-map", "nonzero-live"], Volume(unindexed={"2"}),
                  summary=MAP_SUMMARY)
    _generation(monkeypatch)
    assert await srv._volume_check("pc", "2", "indexed") is False
    volume.unindexed.clear()  # indexed since, in this cdexp gui
    assert await srv._volume_check("pc", "2", "indexed") is True
    assert await srv._volume_check("pc", "2", "indexed") is True and any(v is True for v in srv._has_cache.values())
    srv._has_cache.clear()
    volume.broken = True
    assert await srv._volume_check("pc", "2", "indexed") is None  # another error: not known


def test_the_maps_numbers_are_read_as_counts():
    assert srv._nonzero_live_numbers({"scanned_from": "0", "min_run": True, "granularity": -1, "max_runs": 3}) == {
        "start": 0, "max_runs": 3}
    assert srv._nonzero_live_numbers(None) is None and srv._nonzero_live_numbers({"live": True}) is None


async def test_a_map_started_with_live_gets_its_cost_note():
    assert await srv._cost_note("pc", "2", "nonzero-map", {"live": True}) == srv.NONZERO_LIVE_COST_NOTE
    assert await srv._cost_note("pc", "2", "nonzero-map", {"live": False}) is None
    assert await srv._cost_note("pc", "2", "nonzero-map", {}) is None
    for words in ("index", "first use", "table"):
        assert words in srv.NONZERO_LIVE_COST_NOTE and words in srv.ANALYSIS_HELP["nonzero-map"]
    for words in ("structures", "deleted files' data", "slack", "zero gaps", "files_not_located"):
        assert words in srv.ANALYSIS_HELP["nonzero-map"]


LIVE_MAP = [{"offset": 0, "length": 100, "live_bytes": 0},  # nothing live: exact
            {"offset": 1000, "length": 500, "live_bytes": 500},  # all live: exact
            {"offset": 2000, "length": 400, "live_bytes": 100},  # partly live, partly placed: bounds
            {"offset": 3000, "length": 50, "live_bytes": 20}]  # partly live, none placed: exact (30)


async def test_not_recovered_bounds_the_bytes_in_no_live_file(monkeypatch):
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": LIVE_MAP},
                              "1-2": {"kind": "udf-history", "rows": [{"data_runs": "0+40;1000+100;2000+150"}]}})
    out = await srv._not_recovered(MAP_JOB, {})
    found = out["not_recovered"]
    assert found["bytes"] == 60 + 400 + 250 + 50
    # run 3: 250 not placed of 400, 100 live: 150 to 250 in no live file; run 4: 30 exactly
    assert found["not_live"] == {"at_least": 60 + 0 + 150 + 30, "at_most": 60 + 0 + 250 + 30, "exact": False}
    # by offset (round r1223, item 3: the runs come largest first, and each takes its own value)
    assert {r["offset"]: r.get("live_bytes", "missing") for r in found["runs"]} == {40: 0, 1100: 400, 2150: None,
                                                                                     3000: 20}
    assert out["not_live_note"] == srv.NOT_LIVE_NOTE.format(folders=srv.NOT_LIVE_FOLDERS[False])  # item 77


async def test_exact_where_every_run_is(monkeypatch):
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": LIVE_MAP[:2]},
                              "1-2": {"kind": "fat-orphans", "rows": [{"data_offset": 1000, "size": 100}]}})
    found = (await srv._not_recovered(MAP_JOB, {}))["not_recovered"]
    assert found["not_live"] == {"at_least": 100, "at_most": 100, "exact": True}


@pytest.mark.parametrize("rows", [
    [{"offset": 0, "length": 100}],  # no live: the map was run without it
    [{"offset": 0, "length": 100, "live_bytes": None}],
    [{"offset": 0, "length": 100, "live_bytes": 101}],  # more than the run holds
    [{"offset": 0, "length": 100, "live_bytes": -1}],  # not a count
    [{"offset": 0, "length": 100, "live_bytes": 1.5}],
    [{"offset": 0, "length": 100, "live_bytes": 1}, {"offset": 50, "length": 100, "live_bytes": 1}],  # overlapping
])
async def test_no_bounds_without_live_counts_that_fit(monkeypatch, rows):
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": rows},
                              "1-2": {"kind": "fat-orphans", "rows": [{"data_offset": 10, "size": 5}]}})
    out = await srv._not_recovered(MAP_JOB, {})
    assert "not_live" not in out["not_recovered"] and "not_live_note" not in out
    assert all("live_bytes" not in r for r in out["not_recovered"]["runs"])


def test_live_counts_by_run():
    assert srv._map_live([{"offset": "5", "length": 3, "live_bytes": "2"}, {"offset": 9, "length": 0,
                                                                            "live_bytes": 0}]) == {(5, 8): 2}
    assert srv._map_live([["x"]]) is None
    assert srv._map_live([{"offset": 5, "length": None, "live_bytes": 0}]) is None


def test_a_piece_lying_in_no_run_gives_no_bounds():
    assert srv._not_live([(0, 10)], [(20, 30)], {(0, 10): 0}, []) == {}
    assert srv._not_live([(0, 10)], [(5, 15)], {(0, 10): 0}, []) == {}
    assert srv._not_live([(0, 10), (20, 30)], [(25, 30)], {(0, 10): 10}, []) == {}  # a run with no count


def test_bounds_by_hand():
    shown = [{"offset": 0, "length": 4}, {"offset": 6, "length": 4}]
    # one run of 10, 3 live, pieces of 4 and 4 unplaced: 5 to 7 in no live file
    assert srv._not_live([(0, 10)], [(0, 4), (6, 10)], {(0, 10): 3}, shown) == {
        "not_live": {"at_least": 5, "at_most": 7, "exact": False}}
    assert shown == [{"offset": 0, "length": 4, "live_bytes": None}, {"offset": 6, "length": 4, "live_bytes": None}]
    # no piece unplaced: 0, exact
    assert srv._not_live([(0, 10)], [], {(0, 10): 3}, []) == {"not_live": {"at_least": 0, "at_most": 0,
                                                                           "exact": True}}
    # the whole run unplaced: its own count, exact
    shown = [{"offset": 0, "length": 10}]
    assert srv._not_live([(0, 10)], [(0, 10)], {(0, 10): 3}, shown) == {"not_live": {"at_least": 7, "at_most": 7,
                                                                                     "exact": True}}
    assert shown[0]["live_bytes"] == 3


# -- 54: a URL cut keeps its fragment; url brings state ---------------------------------------------------------------

INSTANT = "https://www.google.com/search?q=" + "earlier+terms+" * 20 + "&ie=UTF-8#q=what+was+searched"


def test_a_long_url_keeps_its_start_and_fragment():
    cut = srv._cut_url(INSTANT, 80)
    assert cut.endswith(srv.URL_CUT_JOIN + "q=what+was+searched")
    assert cut.startswith("https://www.google.com/search?q=earlier")
    assert len(cut) == 80 + len(srv.CELL_CUT_MARK)
    rows, n = srv._cut_cells([{"url": INSTANT, "referrer": INSTANT, "title": INSTANT}], 80)
    assert n == 3 and srv.URL_CUT_JOIN in rows[0]["url"] and srv.URL_CUT_JOIN in rows[0]["referrer"]
    assert rows[0]["title"] == INSTANT[:80] + srv.CELL_CUT_MARK  # not a URL column: cut at its end
    assert srv._url_column("from_url") and srv._url_column("URL") and not srv._url_column("urls")


def test_a_long_fragment_is_cut_at_its_end_too():
    url = "https://example.com/search?q=a#q=" + "x" * 200
    cut = srv._cut_url(url, 60)
    assert cut == url[:srv.URL_HEAD_MIN] + srv.CELL_CUT_MARK + url[url.index("#"):][:60 - srv.URL_HEAD_MIN] \
        + srv.CELL_CUT_MARK


@pytest.mark.parametrize("url", ["https://example.com/" + "a" * 100,  # no fragment
                                 "https://example.com/" + "a" * 100 + "#",  # an empty one
                                 "https://e.com/#" + "a" * 100])  # the fragment starts within the first characters
def test_without_a_fragment_to_save_a_url_is_cut_as_text(url):
    assert srv._cut_url(url, 40) is None
    assert srv._cut_cells([{"url": url}], 40)[0][0]["url"] == url[:40] + srv.CELL_CUT_MARK


async def test_a_url_page_says_how_urls_are_cut_and_brings_state(call, monkeypatch):
    rows = [{"url": INSTANT, "state": "a search kept in the fragment", "time": "t"}]
    _job(monkeypatch, rows, "browser-history", ["browser-history"])
    out = await call("cdexp_job_results", job_id="1-1", columns=["url", "time"], max_cell_chars=80)
    assert out["columns_added"] == ["state"] and out["rows"][0]["state"] == rows[0]["state"]
    assert out["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["browser-history"]
    assert out["url_cut_note"] == srv.URL_CUT_NOTE and srv.URL_CUT_JOIN in out["rows"][0]["url"]
    out = await call("cdexp_job_results", job_id="1-1", columns=["url", "time"], max_cell_chars=5000)
    assert "url_cut_note" not in out


# -- 55: deleted ext names sharing an inode; a cleared size --------------------------------------------------------

def _ext(name, names, size=None):
    return {"path": "/tmp/" + name, "kind": "file", "deleted": True, "size": size,
            "carved": "a deleted name ...", "ext_recovery": {"inode": 12, "inode_names": names}}


def test_rows_sharing_an_inode_are_counted_by_the_number_alone():
    rows = [_ext("a", 2), _ext("b", 2), _ext("c", 1), _ext("d", "3"), _ext("e", True), _ext("f", None),
            {"path": "/x", "ext_recovery": "2"}, "x"]
    assert srv._shared_inodes(rows) == {"shared_inode_rows": 3, "shared_inode_note": srv.SHARED_INODE_NOTE}
    assert srv._shared_inodes([_ext("c", 1)]) == {}
    # cdexp's carved text saying so is never read
    assert srv._shared_inodes([{**_ext("c", 1), "carved": "2 deleted names of this folder give inode 12"}]) == {}


async def test_ls_and_find_count_the_rows_shown(call, monkeypatch):
    rows = [_ext("a", 2), _ext("b", 2), _ext("c", 1)]

    async def get(*segments, params=None):
        if segments[-1] == "ls":
            return rows, {}
        if segments[-1] == "find":
            return rows, {}
        if segments == ("info",):
            return {"features": ["find-filters"]}, {}
        raise srv.CdexpApiError(404, "not_found", "no")

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_ls", disk="ext", volume="1", path="/tmp")
    assert out["shared_inode_rows"] == 2 and out["shared_inode_note"] == srv.SHARED_INODE_NOTE
    out = await call("cdexp_ls", disk="ext", volume="1", path="/tmp", limit=1)
    assert out["shared_inode_rows"] == 1
    out = await call("cdexp_find", disk="ext", volume="1", pattern="*", offset=2)
    assert "shared_inode_rows" not in out  # the third row alone is shown
    out = await call("cdexp_find", disk="ext", volume="1", pattern="*")
    assert out["shared_inode_rows"] == 2


async def test_a_job_page_and_a_finished_job_count_them(call, monkeypatch):
    rows = [_ext("a", 2), _ext("b", 3)]
    _job(monkeypatch, rows, "owner", ["owner"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["shared_inode_rows"] == 2
    assert (await srv._finished(_done("owner")))["shared_inode_rows"] == 2


def test_a_cleared_size_takes_nothing_off_and_places_nothing():
    assert srv._taken_off(None) is None
    assert srv._files_plan([{"size": None}, {"size": 5}], 0, 10, 100, 100) == [0, 5]
    assert srv._row_extents({"data_offset": 4096, "size": None}) is None


async def test_live_cdexp_names_a_files_kind(call, indexed_ntfs):
    out = await call("cdexp_read_file", disk="ntfs", volume="0", path="/$UpCase", max_bytes=16)
    assert out["kind"] == "file" and "link" not in out and "link_note" not in out
