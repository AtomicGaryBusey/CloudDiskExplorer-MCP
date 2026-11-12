"""Backlog item 10 (2026-11-12): Time Machine sides in diffs. With no root_a or root_b, cdexp's diff compares a Time
Machine backup volume from its backup folder by itself (ops._diff_root), and its rows' paths, under and exclude are
relative to that folder; cdexp 47a3235's summary.roots says where each side was compared from."""
from __future__ import annotations

import pytest
from test_r1110b import GIB, _diff_place
from test_round25 import _done, _features

import clouddiskexplorer_mcp.server as srv

REAL_TM_ROOT = srv._tm_root  # conftest stubs it in every test (no backup folder); these tests put it back
BACKUP = "/2026-10-01-120000.backup"
STICKY = "/Users/u/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options"):
        monkeypatch.setattr(srv, name, {})


def _root_listing(monkeypatch, pages: list[list[dict]] | Exception, truncated_last: bool = False) -> list[dict]:
    asked: list[dict] = []

    async def get(*segments, params=None):
        assert segments[-1] == "ls"
        asked.append(dict(params))
        if isinstance(pages, Exception):
            raise pages
        at = len(asked) - 1
        last = at == len(pages) - 1
        return pages[min(at, len(pages) - 1)], {"X-Cdexp-Truncated": "1" if not last or truncated_last else "0"}

    monkeypatch.setattr(srv, "_tm_root", REAL_TM_ROOT)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, [])  # an older cdexp, without diff-root-route: this server's copy of its test
    return asked


def _dir(path: str, **more) -> dict:
    return {"path": path, "name": path.strip("/"), "kind": "dir", "deleted": False, **more}


# -- (a) which side cdexp roots by itself: its own test, on the root listing -------------------------------------------

@pytest.mark.parametrize("rows, expected", [
    ([_dir(BACKUP), _dir("/Applications")], BACKUP),
    ([_dir("/2026-10-01-120000.previous")], "/2026-10-01-120000.previous"),
    ([_dir("/2026-10-01-120000.inprogress")], "/2026-10-01-120000.inprogress"),
    ([_dir(BACKUP), _dir("/2026-10-02-120000.backup")], "/"),  # two: cdexp compares from "/"
    ([_dir("/Applications")], "/"),
    ([], "/"),
    ([_dir(BACKUP, deleted=True)], "/"),  # cdexp reads live folders only
    ([_dir(BACKUP, carved=True)], "/"),
    ([{**_dir(BACKUP), "kind": "file"}], "/"),
    ([_dir("/2026-10-01-120000.Backup")], "/"),  # cdexp's test is case-sensitive
    ([_dir("/2026-10-01-12000.backup")], "/"),
    ([_dir("/x/2026-10-01-120000.backup")], "/"),
    ([_dir("/2026-10-01-120000.backup.old")], "/"),
    ([_dir(BACKUP), {"path": 7, "kind": "dir"}, "junk"], BACKUP),
])
async def test_a_side_is_rooted_where_cdexp_would_root_it(monkeypatch, rows, expected):
    asked = _root_listing(monkeypatch, [rows])
    assert await srv._tm_root("tm", "1") == expected
    assert asked == [{"path": "/", "deleted": False, "limit": srv.LS_MAX, "offset": 0}]


async def test_every_page_of_the_root_is_read(monkeypatch):
    asked = _root_listing(monkeypatch, [[_dir("/a"), _dir("/b")], [_dir(BACKUP)]])
    assert await srv._tm_root("tm", "1") == BACKUP
    assert [a["offset"] for a in asked] == [0, 2]
    asked = _root_listing(monkeypatch, [[_dir(BACKUP)], [_dir("/2026-10-02-120000.backup")]])
    assert await srv._tm_root("tm", "1") == "/"


@pytest.mark.parametrize("pages", [srv.CdexpApiError(404, "not_indexed", "x"), {"rows": []}])
async def test_a_listing_not_known_is_not_known(monkeypatch, pages):
    _root_listing(monkeypatch, pages if isinstance(pages, Exception) else [pages])
    assert await srv._tm_root("tm", "1") is None


async def test_a_root_past_the_pages_read_is_not_known(monkeypatch):
    asked = _root_listing(monkeypatch, [[_dir(f"/d{i}")] for i in range(srv.LS_SCAN_PAGES + 5)])
    assert await srv._tm_root("tm", "1") is None
    assert len(asked) == srv.LS_SCAN_PAGES


async def test_a_last_page_that_is_empty_ends_the_listing(monkeypatch):
    _root_listing(monkeypatch, [[_dir(BACKUP)], []], truncated_last=True)
    assert await srv._tm_root("tm", "1") == BACKUP


# -- (a) the hashed diff's gate takes nothing off a side cdexp roots by itself ------------------------------------------

def _gate(monkeypatch, tm: dict) -> list:
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    looked: list = []

    async def tm_root(disk, volume, given=None):
        looked.append((disk, volume))
        return tm[(disk, volume)]

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *rest, **kw):
        if under not in ("", "/"):  # backlog item 36: a folder's own find, cut off by cdexp's limit
            return [], True, True
        return [{"path": "/VM.vmdk", "kind": "file", "size": 8 * GIB}], False, True

    monkeypatch.setattr(srv, "_tm_root", tm_root)
    monkeypatch.setattr(srv, "_select", select)
    return looked


OPTIONS = {"other_disk": "b", "other_volume": "1", "hash": True, "exclude": ["/VM.vmdk"]}


@pytest.mark.parametrize("tm, left_out", [
    ({("a", "1"): "/", ("b", "1"): "/"}, (8, 8)),
    ({("a", "1"): BACKUP, ("b", "1"): "/"}, (0, 8)),
    ({("a", "1"): "/", ("b", "1"): None}, (8, 0)),  # not known: nothing taken off
    ({("a", "1"): None, ("b", "1"): BACKUP}, (0, 0)),
])
async def test_a_side_rooted_by_cdexp_or_not_known_takes_nothing_off(monkeypatch, tm, left_out):
    looked = _gate(monkeypatch, tm)
    refused = await srv._too_costly("a", "1", "diff", OPTIONS)
    if left_out == (8, 8):
        assert refused is None  # 2 GiB a side left
    else:
        assert refused and f"come to {(10 - left_out[0]) * GIB} and {(10 - left_out[1]) * GIB} bytes" in refused
    assert looked == [("a", "1"), ("b", "1")]


async def test_each_sides_root_is_asked_with_the_root_given(monkeypatch):
    # Backlog item 36: the root is asked for every side, a root given too (cdexp reads it), and with no excludes (a
    # side compared from a folder is sized by that folder).
    looked = _gate(monkeypatch, {("a", "1"): "/", ("b", "1"): "/"})
    await srv._too_costly("a", "1", "diff", {**OPTIONS, "root_a": "/Data"})
    assert looked == [("a", "1"), ("b", "1")]
    looked.clear()
    await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": []})
    assert looked == [("a", "1"), ("b", "1")]


# -- (b) summary.roots and the note, on the results and the finished job -----------------------------------------------

@pytest.mark.parametrize("roots, chosen", [
    ({"a": BACKUP, "b": "/", "a_chosen": True, "b_chosen": False}, "side A's"),
    ({"a": "/", "b": BACKUP, "a_chosen": False, "b_chosen": True}, "side B's"),
    ({"a": BACKUP, "b": "/2026-10-02-120000.backup", "a_chosen": True, "b_chosen": True}, "both sides'"),
    ({"a": "/Data", "b": "/", "a_chosen": False, "b_chosen": False}, None),
    ({"a": "/", "b": "/Data", "a_chosen": False, "b_chosen": False}, None),
])
def test_roots_are_shown_with_the_note(roots, chosen):
    out = srv._roots_shown("diff", {"roots": roots})
    assert out["roots"] == roots
    assert "relative to that side's folder" in out["roots_note"] and "cdexp_hash_files" in out["roots_note"]
    if chosen:
        assert f"cdexp chose {chosen} folder itself" in out["roots_note"]
    else:
        assert "chose" not in out["roots_note"]


@pytest.mark.parametrize("analysis, summary", [
    ("diff", {"roots": {"a": "/", "b": "/", "a_chosen": False, "b_chosen": False}}),
    ("diff", {}), ("diff", None), ("diff", {"roots": "/"}),
    ("mail-diff", {"roots": {"a": BACKUP, "b": "/", "a_chosen": True, "b_chosen": False}}),
])
def test_no_roots_note_where_both_sides_are_whole_volumes(analysis, summary):
    assert srv._roots_shown(analysis, summary) == {}


async def test_the_roots_ride_on_the_results_and_the_finished_job(call, monkeypatch):
    rows = [{"change": "+", "path": "/Users/u/a.txt"}]
    roots = {"a": BACKUP, "b": "/", "a_chosen": True, "b_chosen": False}
    summary = {"roots": roots, "notes": []}

    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        return {"analysis": "diff", "total": 1, "offset": 0, "columns": [{"key": k} for k in rows[0]], "rows": rows,
                "summary": summary}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, [])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["roots"] == roots and "cdexp chose side A's folder itself" in out["roots_note"]
    finished = await srv._finished(_done("diff"))
    assert finished["roots"] == roots and finished["roots_note"] == out["roots_note"]
    summary["roots"] = {"a": "/", "b": "/", "a_chosen": False, "b_chosen": False}
    assert "roots_note" not in await call("cdexp_job_results", job_id="1-1")
    assert "summary.roots" in srv.ANALYSIS_HELP["diff"]


# -- (c) next_calls from a diff's rows take the side's root back, or leave the rows out --------------------------------

def _sticky(change: str) -> dict:
    return {"change": change, "path": STICKY, "kind": "file"}


@pytest.mark.parametrize("summary, options, whys_a, whys_b", [
    ({"roots": {"a": "/", "b": "/", "a_chosen": False, "b_chosen": False}}, {}, True, True),
    ({"roots": {"a": "/Windows.old", "b": "/", "a_chosen": False, "b_chosen": False}}, {}, False, True),
    ({"roots": {"a": "/", "b": BACKUP, "a_chosen": False, "b_chosen": True}}, {}, True, False),
    # an older cdexp, without summary.roots: the root options given, and a side given none not known where cdexp's
    # Time Machine note says a backup folder was compared
    ({}, {"root_a": "Windows.old/"}, False, True),
    ({"notes": [srv.TM_COMPARED_NOTE + ": its ACL"]}, {}, None, None),
    # backlog item 36: a root given as "/" is that side's own, as cdexp's `if given` reads it
    ({"notes": [srv.TM_COMPARED_NOTE + ": its ACL"]}, {"root_a": "/x", "root_b": "/"}, False, True),
    ({"notes": ["something else"]}, {}, True, True),
])
def test_a_rooted_sides_rows_are_offered_on_their_volume_paths(summary, options, whys_a, whys_b):
    srv._job_options["1-1"] = {"other_disk": "b", "other_volume": "1", **options}
    groups = srv._wanted_groups([_sticky("-"), _sticky("+")], "diff", "1-1", summary)
    for (whys, elsewhere, _, _), expected in zip(groups, (whys_a, whys_b)):
        if expected is None:  # not known: the rows are left out
            assert "sticky-notes" not in whys and not elsewhere
        else:
            assert ("sticky-notes" in whys) is expected
            assert ("sticky-notes" in elsewhere) is not expected  # inside the folder: run it with path


def test_the_root_is_put_back_exactly():
    srv._job_options["1-1"] = {"other_disk": "b", "other_volume": "1"}
    rows = [{"change": "-", "path": "/a/b"}, {"change": "-", "path": "/"}, {"change": "-", "path": "rel"},
            {"change": "-", "path": None}, {"change": "+", "path": "/c", "file": "/d"}]
    summary = {"roots": {"a": BACKUP, "b": "/Data", "a_chosen": True, "b_chosen": False}}
    (side_a, place_a), (side_b, place_b) = srv._diff_groups(rows, "1-1", summary)
    assert [r["path"] for r in side_a] == [BACKUP + "/a/b", BACKUP, "rel", None]
    assert side_b == [{"change": "+", "path": "/Data/c", "file": "/Data/d"}]
    assert place_a is None and place_b == ("b", "1")
    assert rows[0]["path"] == "/a/b"  # the rows shown are not changed


def test_an_older_first_swap_takes_the_root_options_with_the_sides():
    srv._job_options["1-1"] = {"other_disk": "b", "other_volume": "1", "older_first": True, "root_a": "/x"}
    srv._runs["1-1"] = ("a", "1", "diff", {})
    swapped = {"sides_order": {"older": "A", "basis": "shadow", "swapped": True}}
    assert srv._diff_roots(swapped, srv._job_options["1-1"]) == ("/", "/x")
    kept = {"sides_order": {"older": "A", "basis": "shadow", "swapped": False}}
    assert srv._diff_roots(kept, srv._job_options["1-1"]) == ("/x", "/")
    assert srv._diff_roots({}, srv._job_options["1-1"]) == (None, None)


async def test_per_file_offers_remember_each_sides_files_on_its_volume(monkeypatch):
    srv._job_options["1-1"] = {"other_disk": "b", "other_volume": "2"}
    _features(monkeypatch, ["sticky-notes"])

    async def fits(why, disk, volume):
        return True

    async def nothing(*args, **kwargs):
        return False

    async def none(*args, **kwargs):
        return []

    async def no_words(*args):
        return ""

    monkeypatch.setattr(srv, "_fits", fits)
    monkeypatch.setattr(srv, "_not_worth_offering", nothing)
    monkeypatch.setattr(srv, "_runs_known", none)
    monkeypatch.setattr(srv, "_cost_words", no_words)
    monkeypatch.setattr(srv, "_remember_offers", nothing)
    rows = [_sticky("+"), {**_sticky("-"), "path": "/Users/v/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"}]
    summary = {"roots": {"a": "/", "b": "/", "a_chosen": False, "b_chosen": False}}
    out = await srv._next_calls(rows, "a", "1", "diff", job_id="1-1", summary=summary)
    assert {(c["arguments"]["disk"], c["arguments"]["volume"]) for c in out["next_calls"]} == {("a", "1"), ("b", "2")}
    assert set(srv._offer_files[("a", "1", "sticky-notes")]) == {"/users/v/appdata/roaming/microsoft/sticky notes/"
                                                                 "stickynotes.snt"}
    assert set(srv._offer_files[("b", "2", "sticky-notes")]) == {STICKY.casefold()}


def test_a_root_is_read_as_cdexp_reads_it_and_the_whole_volume_changes_nothing():
    assert srv._cdexp_root("Windows.old/") == "/Windows.old" and srv._cdexp_root("//a/b//") == "/a/b"
    assert srv._cdexp_root("/") == srv._cdexp_root("") == srv._cdexp_root(None) == "/"
    rows = [{"change": "-", "path": "/"}, {"change": "-", "path": "/a"}]
    assert srv._on_volume(rows, "/") == rows and srv._on_volume(rows, None) == []
