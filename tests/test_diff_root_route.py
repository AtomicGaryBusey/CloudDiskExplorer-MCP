"""Backlog item 36 (2026-11-12): cdexp b3ef4a4's diff-root-route (GET .../diff-root: where diff would compare a volume
from, by its own rule, before a job) and diff-summary-roots (every diff summary has roots). The hashed diff's gate asks
the route instead of copying cdexp's Time Machine test, refuses a root_a or root_b that is no live folder before the
job, and sizes a side compared from a folder by that folder; a summary's roots are never guessed from cdexp's note; and
the long diff's narrowing note says the exclude patterns are relative on a side compared from a folder."""
from __future__ import annotations

from pathlib import Path

import json
import re

import pytest
from test_r1110b import GIB, _diff_place
from test_round25 import _features
from test_round31 import APPDATA_EVIDENCE, RECYCLED

import clouddiskexplorer_mcp.server as srv

REAL_TM_ROOT = srv._tm_root  # conftest stubs it ("/" for every side)
BACKUP = "/2026-10-01-120000.backup"
ROUTE = ["diff-root-route"]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options"):
        monkeypatch.setattr(srv, name, {})


def _route(monkeypatch, answers: dict, features=ROUTE) -> list:
    """client.get answering diff-root by (disk, volume) from answers (a dict, or an exception to raise); records each
    (disk, volume, params) asked, and fails on any other route."""
    asked: list = []

    async def get(*segments, params=None):
        assert segments[-1] == "diff-root", segments
        asked.append((segments[1], segments[3], params))
        answer = answers[(segments[1], segments[3])]
        if isinstance(answer, Exception):
            raise answer
        return answer, {}

    monkeypatch.setattr(srv, "_tm_root", REAL_TM_ROOT)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, features)
    return asked


def _bad(message="not a folder on 1: /Nope"):
    return srv.CdexpApiError(400, "bad_request", message)


# -- 1: _tm_root asks cdexp's route where it is declared -------------------------------------------------------------

@pytest.mark.parametrize("given, params", [
    (None, None), ("", None), ("/", {"root": "/"}), ("Data/", {"root": "Data/"}), (7, None),
])
async def test_the_route_is_asked_with_the_root_as_given(monkeypatch, given, params):
    asked = _route(monkeypatch, {("tm", "1"): {"root": BACKUP, "chosen": True}})
    assert await srv._tm_root("tm", "1", given) == BACKUP
    assert asked == [("tm", "1", params)]


@pytest.mark.parametrize("answer", [
    srv.CdexpApiError(409, "not_indexed", "x"), _bad(), srv.CdexpApiError(500, "error", "x"), RuntimeError("x"),
    {"root": None}, {"root": "Data"}, {"chosen": True}, ["/"], {"root": 5},
])
async def test_an_answer_not_known_is_not_known(monkeypatch, answer):
    _route(monkeypatch, {("tm", "1"): answer})
    assert await srv._tm_root("tm", "1") is None


async def test_the_whole_volume_is_its_own_answer(monkeypatch):
    _route(monkeypatch, {("tm", "1"): {"root": "/", "chosen": False}})
    assert await srv._tm_root("tm", "1", "/") == "/"


async def test_without_the_route_a_root_given_is_read_as_cdexp_reads_it(monkeypatch):
    _route(monkeypatch, {}, features=[])  # neither the route nor the listing is asked
    assert await srv._tm_root("tm", "1", "Data//") == "/Data"
    assert await srv._tm_root("tm", "1", "/") == "/"


# -- 1: a root that is no live folder refuses the diff before it starts ------------------------------------------------

OPTIONS = {"other_disk": "b", "other_volume": "2"}


async def test_a_root_that_is_no_live_folder_is_refused_with_cdexps_words(monkeypatch):
    asked = _route(monkeypatch, {("a", "1"): {"root": "/Data", "chosen": False},
                                 ("b", "2"): _bad("not a folder on 2: Nope")})
    with pytest.raises(srv.ToolError) as raised:
        await srv._check_diff_roots("a", "1", {**OPTIONS, "root_a": "Data", "root_b": "Nope"})
    text = str(raised.value)
    assert text.startswith("not started: diff's root_b names no live folder on side B (b / 2)")
    assert text.endswith("not a folder on 2: Nope [bad_request]")
    assert asked == [("a", "1", {"root": "Data"}), ("b", "2", {"root": "Nope"})]


async def test_side_a_is_refused_too(monkeypatch):
    _route(monkeypatch, {("a", "1"): _bad()})
    with pytest.raises(srv.ToolError, match=r"root_a names no live folder on side A \(a / 1\)"):
        await srv._check_diff_roots("a", "1", {**OPTIONS, "root_a": "Nope"})


@pytest.mark.parametrize("error", [
    srv.CdexpApiError(409, "not_indexed", "x"), srv.CdexpApiError(400, "bad_volume", "x"),
    srv.CdexpApiError(404, "bad_request", "x"), srv.CdexpApiError(500, "error", "x"), RuntimeError("x"),
])
async def test_only_a_400_bad_request_refuses(monkeypatch, error):
    asked = _route(monkeypatch, {("a", "1"): error, ("b", "2"): error})
    await srv._check_diff_roots("a", "1", {**OPTIONS, "root_a": "x", "root_b": "y"})
    assert len(asked) == 2  # an error on side A does not stop side B's check


async def test_no_root_given_or_no_route_asks_nothing(monkeypatch):
    asked = _route(monkeypatch, {("a", "1"): _bad(), ("b", "2"): _bad()})
    await srv._check_diff_roots("a", "1", {**OPTIONS})
    await srv._check_diff_roots("a", "1", {**OPTIONS, "root_a": ""})
    assert asked == []
    asked = _route(monkeypatch, {("a", "1"): _bad(), ("b", "2"): _bad()}, features=[])
    await srv._check_diff_roots("a", "1", {**OPTIONS, "root_b": "Nope"})
    assert asked == []


async def test_only_the_side_given_a_root_is_asked(monkeypatch):
    asked = _route(monkeypatch, {("b", "2"): {"root": "/x", "chosen": False}})
    await srv._check_diff_roots("a", "1", {**OPTIONS, "root_b": "x"})
    assert asked == [("b", "2", {"root": "x"})]


async def test_the_diff_is_refused_before_it_is_posted(call, monkeypatch):
    _route(monkeypatch, {("a", "1"): _bad()}, features=ROUTE + ["diff-roots"])
    posted: list = []

    async def post(*segments, body=None):
        posted.append(segments)
        return {"job": {"id": "4", "kind": "analysis", "status": "running"}}

    async def saved():
        return {"a", "b"}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_saved_names", saved)
    with pytest.raises(Exception, match="names no live folder on side A"):
        await call("cdexp_run_analysis", disk="a", volume="1", kind="diff",
                   options={**OPTIONS, "root_a": "Nope"})
    assert posted == []


# -- 4: a side compared from a folder is sized by that folder ----------------------------------------------------------

def _gate(monkeypatch, roots: dict, listings: dict, sizes=None) -> list:
    """The gate with each side's root (by disk) and each folder's find (rows, truncated) or an exception."""
    _diff_place(monkeypatch, sizes or {("a", "1"): 10 * GIB, ("b", "2"): 10 * GIB})
    finds: list = []

    async def tm_root(disk, volume, given=None):
        return roots[disk]

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *rest, **kw):
        finds.append((disk, volume, pattern, deleted, under, kind, exclude))
        found = listings[(disk, under)]
        if isinstance(found, Exception):
            raise found
        return found[0], found[1], True

    monkeypatch.setattr(srv, "_tm_root", tm_root)
    monkeypatch.setattr(srv, "_select", select)
    return finds


def _file(path, size, **more):
    return {"path": path, "kind": "file", "size": size, **more}


async def test_a_folder_side_is_sized_by_its_files_less_its_excludes(monkeypatch):
    files = [_file(BACKUP + "/Users/u/big.dmg", 6 * GIB), _file(BACKUP + "/Users/u/VM.vmdk", 3 * GIB),
             _file(BACKUP + "/Users/u/big.dmg", 9 * GIB, stream="x"),  # a stream is not a file of its own
             {"path": None, "size": 9 * GIB}, _file(BACKUP, 1)]
    finds = _gate(monkeypatch, {"a": BACKUP, "b": "/"}, {("a", BACKUP): (files, False), ("b", ""): ([], False)})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "exclude": ["/Users/u/VM.vmdk"]})
    assert f"come to {6 * GIB + 1} and {10 * GIB} bytes" in refused
    assert " Side A is compared from a folder: only that folder's files are counted." in refused
    assert "Side B" not in refused
    # backlog item 53: side B's exclude find (its whole volume) now comes after the folders' sizes
    assert ("a", "1", "*", "exclude", BACKUP, ["file"], "") in finds


async def test_a_folder_sized_by_a_find_starts_nothing_by_itself(monkeypatch):
    _gate(monkeypatch, {"a": BACKUP, "b": BACKUP}, {("a", BACKUP): ([_file(BACKUP + "/x", 4 * GIB)], False),
                                                  ("b", BACKUP): ([_file(BACKUP + "/x", 4 * GIB)], False)})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})  # this cdexp holds the diff to no index
    assert f"come to {4 * GIB} and {4 * GIB} bytes" in refused and srv.DIFF_SIZES_NOT_HELD in refused


@pytest.mark.parametrize("listing", [
    ([_file(BACKUP + "/x", 1)], True),  # cut off by cdexp's limit
    ([_file(BACKUP + "/x", 1), _file(BACKUP + "/y", None)], False),  # a size not known
    ([_file(BACKUP + "/x", 1), _file(BACKUP + "/y", True)], False),
    srv.CdexpApiError(409, "not_indexed", "x"),
])
async def test_a_folder_not_listed_whole_is_sized_by_its_volume(monkeypatch, listing):
    _gate(monkeypatch, {"a": BACKUP, "b": "/"}, {("a", BACKUP): listing, ("b", ""): ([], False)})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "exclude": ["/x"]})
    assert f"come to {10 * GIB} and {10 * GIB} bytes" in refused
    assert (" Side A is compared from a folder whose files one find could not list whole: its whole volume is "
            "counted.") in refused


async def test_a_side_not_known_is_sized_by_its_volume_and_says_so(monkeypatch):
    finds = _gate(monkeypatch, {"a": "/", "b": None}, {("a", "/"): ([], False)})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert " Where side B is compared from is not known: its whole volume is counted." in refused
    assert "Side A" not in refused and "side A is compared" not in refused
    assert finds == []  # no excludes on the whole-volume side, and no folder known on the other


async def test_the_folder_find_is_relative_to_a_root_with_a_slash(monkeypatch):
    root = "/Data/"
    files = [_file("/Data/keep", 5 * GIB), _file("/Data/skip.iso", 4 * GIB)]
    _gate(monkeypatch, {"a": root, "b": "/"}, {("a", root): (files, False), ("b", ""): ([], False)})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "exclude": ["/skip.iso"]})
    assert f"come to {5 * GIB} and" in refused


async def test_folder_bytes_reads_a_root_entry_as_slash(monkeypatch):
    seen: list = []

    def test_of(pattern):
        return lambda path: seen.append(path) or path == "/"

    async def select(*args, **kwargs):
        return [_file("/Data", 3), _file("/Data/a", 5)], False, True

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_exclude_test", test_of)
    assert await srv._folder_bytes("a", "1", "/Data", ["x"]) == 5
    assert seen == ["/", "/a"]


# -- 2: a summary's roots, never cdexp's note where roots are there or declared ---------------------------------------

NOTE = {"notes": [srv.TM_COMPARED_NOTE + ": its ACL"]}


@pytest.mark.parametrize("summary, features, options, expected", [
    ({}, [], {}, ("/", "/")),
    (NOTE, [], {}, (None, None)),  # an older cdexp: its note says a backup folder was compared
    (NOTE, [], {"root_a": "x"}, ("/x", None)),
    ({"notes": ["other"]}, ["diff-summary-roots"], {}, (None, None)),  # declared: never "/" guessed
    ({}, ["diff-summary-roots"], {"root_b": "/y/"}, (None, "/y")),
    ({"roots": None}, [], {}, (None, None)),  # roots there, though not whole
    ({"roots": {"a": "/"}}, [], {"root_a": "/"}, ("/", None)),
    ({"roots": {"a": "/", "b": BACKUP}, **NOTE}, [], {}, ("/", BACKUP)),
])
def test_the_note_is_read_only_without_roots_and_the_feature(monkeypatch, summary, features, options, expected):
    monkeypatch.setattr(srv, "_features_seen", features)
    assert srv._diff_roots(summary, options) == expected


# -- 3: the long diff's narrowing note on a side compared from a folder ------------------------------------------------

def _suggested(text: str) -> list[str]:
    return re.findall(r'"([/*][^"]*)"', text.replace(srv.APPDATA_EVIDENCE, ""))


@pytest.mark.parametrize("roots, rooted, whole", [
    ({"a": BACKUP, "b": "/"}, "side A was", "B"),
    ({"a": "/", "b": "/Data"}, "side B was", "A"),
    ({"a": BACKUP, "b": "/Data"}, "both sides were", None),
])
def test_the_narrowing_note_says_the_patterns_are_relative(roots, rooted, whole):
    note = srv._narrow_note({"roots": roots}, {})
    assert note != srv.DIFF_NARROW_NOTE
    assert f"{rooted} compared from a folder (roots)" in note
    assert "names a file by its path below that folder" in note and srv.APPDATA_EVIDENCE in note
    if whole:
        assert f"for side {whole}, compared from the whole volume, on a Windows volume" in note
        assert srv.WINDOWS_DIFF_EXCLUDE_TEXT in note
    else:
        assert srv.WINDOWS_DIFF_EXCLUDE_TEXT not in note and "whole volume" not in note
    for pattern in _suggested(note):  # as round 31: none drops the Recycle Bin or AppData's evidence
        rx = srv._name_pattern(pattern, ascii_case=False)
        assert not any(rx.fullmatch(p) for p in RECYCLED + APPDATA_EVIDENCE), pattern
    assert "{" not in note and "}" not in note


def test_whole_volumes_keep_the_note(monkeypatch):
    assert srv._narrow_note({"roots": {"a": "/", "b": "/"}}, {}) == srv.DIFF_NARROW_NOTE
    assert srv._narrow_note({}, {"root_a": "/"}) == srv.DIFF_NARROW_NOTE
    assert srv._narrow_note({}, {"root_a": "Data"}) != srv.DIFF_NARROW_NOTE  # an older cdexp: the root given
    monkeypatch.setattr(srv, "_features_seen", ["diff-summary-roots"])
    assert srv._narrow_note({}, {}) != srv.DIFF_NARROW_NOTE  # roots missing where declared: not known


def _long_diff(monkeypatch, summary: dict) -> None:
    rows = [{"change": "added", "path": "/x"}]

    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        return {"analysis": "diff", "total": srv.DIFF_NARROW_ROWS, "offset": 0,
                "columns": [{"key": k} for k in rows[0]], "rows": rows, "summary": summary}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, [])


async def test_the_results_page_gives_the_note_by_its_roots(call, monkeypatch):
    _long_diff(monkeypatch, {"roots": {"a": BACKUP, "b": "/", "a_chosen": True, "b_chosen": False}})
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["narrow_note"] == srv._narrow_note({"roots": {"a": BACKUP, "b": "/"}}, {})
    _long_diff(monkeypatch, {"roots": {"a": "/", "b": "/", "a_chosen": False, "b_chosen": False}})
    assert (await call("cdexp_job_results", job_id="1-1"))["narrow_note"] == srv.DIFF_NARROW_NOTE


async def test_the_results_page_reads_the_jobs_own_root_options(call, monkeypatch):
    _long_diff(monkeypatch, {})  # an older cdexp: no roots
    srv._job_options["1-1"] = {"other_disk": "b", "other_volume": "2", "root_b": "Data"}
    out = await call("cdexp_job_results", job_id="1-1")
    assert "side B was compared from a folder" in out["narrow_note"]


@pytest.mark.parametrize("roots, features, options, rooted", [
    ({"a": BACKUP, "b": "/", "a_chosen": True, "b_chosen": False}, [], {}, "side A was"),
    (None, ["diff-summary-roots"], {"root_b": "Data"}, None),  # none shown, declared: both whole volumes
    (None, [], {"root_b": "Data"}, "side B was"),  # an older cdexp: the root given
    (None, [], {}, None),
])
async def test_the_started_diff_gives_the_note_by_its_roots(call, monkeypatch, roots, features, options, rooted):
    _diff_place(monkeypatch, {})
    done = {"id": "4", "kind": "analysis", "status": "done", "analysis": "diff",
            "result": {"rows": srv.DIFF_NARROW_ROWS}, **({"roots": roots} if roots else {})}

    async def post(*segments, body=None):
        return {"job": done}

    async def with_job(started):
        return started

    async def nothing(*args, **kwargs):
        return None

    async def no_order(*args, **kwargs):
        return {}

    async def saved():
        return {"a", "b"}

    monkeypatch.setattr(srv, "_saved_names", saved)

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", with_job)
    monkeypatch.setattr(srv, "_too_costly", nothing)
    monkeypatch.setattr(srv, "_check_diff_roots", nothing)
    monkeypatch.setattr(srv, "_sides_order", no_order)
    monkeypatch.setattr(srv, "_features_seen", features)

    async def feats():
        return ["diff", "diff-roots"]

    monkeypatch.setattr(srv, "_features", feats)
    out = await call("cdexp_run_analysis", disk="a", volume="1", kind="diff", options={**OPTIONS, **options})
    if rooted:
        assert f"{rooted} compared from a folder" in out["narrow_note"]
    else:
        assert out["narrow_note"] == srv.DIFF_NARROW_NOTE


# -- the help and the README -------------------------------------------------------------------------------------------

def test_the_help_and_readme_name_it():
    assert "before the job starts with cdexp b3ef4a4+" in srv.ANALYSIS_HELP["diff"]
    readme = (Path(srv.__file__).parents[2] / "README.md").read_text(encoding="utf-8")
    assert "(feature `diff-root-route`)" in readme and "(feature `diff-summary-roots`)" in readme
    assert json.loads(srv.WINDOWS_DIFF_EXCLUDE_TEXT)
