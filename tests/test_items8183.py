"""Backlog items 81 and 82.

81. A hashed diff's whole-volume excludes take a file off only where every name of it is excluded: outside FAT and exFAT
    a file can have more names (hard links), and the diff still reads one no exclude names. From find's shared where
    cdexp declares find-shared and has built the extent table, else on ext from each inode's link count, else nothing.
    (b) The refusal names cdexp_owner where the gate met extents_not_built.
82. Two-phase (and restarted) estimates take a stretch's time from cdexp's busy_seconds where both of its points carry
    one, so a wait this server did not see is not in its pace."""
from __future__ import annotations

import math

import pytest
from test_adopt1113c import _fs
from test_backlog7172 import _job as _running, _scan, clock  # noqa: F401 - clock is a fixture
from test_batchA import OPTIONS, _bytes_gate
from test_batchA import _file as _row
from test_lows import REAL_SHARES
from test_round28 import _real_features
from test_adopt1113c import ROOT

import clouddiskexplorer_mcp.server as srv

REAL_ONE_NAME = srv._one_name  # conftest stubs it


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_phases", "_has_cache"):
        monkeypatch.setattr(srv, name, {})


def _gate(monkeypatch, listings, fs, features=()):
    monkeypatch.setattr(srv, "_one_name", REAL_ONE_NAME)
    monkeypatch.setattr(srv, "_shares_extents", REAL_SHARES)
    _fs(monkeypatch, fs)
    return _bytes_gate(monkeypatch, {}, listings, features=features)[0]


def _linked(path, size, ref, links=None, **more):
    row = _row(path, size, allocated=size, ref=ref, **more)
    if links is not None:
        row["owner"] = {"uid": 0, "gid": 0, "mode": 33188, "links": links, "dtime": None}
    return row


def _shared(path, size, ref, sharers, held=None, more=0):
    return {**_linked(path, size, ref), "shared_bytes": size if held is None else held, "shared_with": sharers,
            "shared_with_more": more, "shared_cut": False}


SHARED = ("find-shared", "find-shared-cut")
SXS = [_linked("/Windows/WinSxS/x/a.dll", 100, 5, links=2)]  # its other name, /Windows/System32/a.dll, is kept


# -- 81 (a): a file whose other name the diff still reads -----------------------------------------------------------

async def test_a_hard_linked_file_whose_other_name_is_kept_is_not_taken_off(monkeypatch):
    # The failing case before this change: taken off by its ref, though the diff reads it by its System32 name.
    finds = _gate(monkeypatch, {("a", "/Windows/WinSxS"): (SXS, False)}, "ntfs")
    assert await srv._excluded_bytes("a", "1", ["/Windows/WinSxS/*"]) == 0
    assert finds == []  # nothing would be taken off: no find is asked


@pytest.mark.parametrize("fs, off", [("fat", 100), ("exfat", 100), ("ntfs", 0), ("udf", 0), ("hfs", 0), (None, 0)])
async def test_only_fat_and_exfat_give_a_file_one_name(monkeypatch, fs, off):
    _gate(monkeypatch, {("a", "/Windows/WinSxS"): (SXS, False)}, fs)
    assert await srv._excluded_bytes("a", "1", ["/Windows/WinSxS/*"]) == off


async def test_cdexps_logical_totals_are_still_taken_off_by_ref(monkeypatch):
    # cdexp's totals count each name, so a name excluded takes its size off them whatever the other names
    finds = _gate(monkeypatch, {("a", "/Windows/WinSxS"): (SXS, False)}, "ntfs")
    assert await srv._excluded_bytes("a", "1", ["/Windows/WinSxS/*"], logical=True) == 100
    assert finds == [("a", "*", "/Windows/WinSxS", None)]


async def test_with_cdexps_shared_a_file_is_taken_off_once_where_every_name_is_excluded(monkeypatch):
    rows = [_shared("/a/x", 100, 5, ["/b/x"]), _shared("/a/lone", 7, 6, [])]
    finds = _gate(monkeypatch, {("a", "/a"): (rows, False), ("a", "/b"): ([_shared("/b/x", 100, 5, ["/a/x"])], False)},
                  "ntfs", SHARED)
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 7  # /b/x is read by the diff
    assert await srv._excluded_bytes("a", "1", ["/a/*", "/b/*"]) == 107  # both names left out: once
    assert finds[0] == ("a", "*", "/a", {"allocated": 1, "shared": 1})


@pytest.mark.parametrize("fs, deleted, off", [("ntfs", True, 0), ("ntfs", False, 7), ("ext", True, 7),
                                               ("hfs", True, 7), ("udf", True, 0)])
async def test_shared_is_not_used_with_deleted_where_deleted_entries_are_indexed(monkeypatch, fs, deleted, off):
    rows = [_shared("/a/lone", 7, 6, [])]
    _gate(monkeypatch, {("a", "/a"): (rows, False)}, fs, SHARED)
    assert await srv._excluded_bytes("a", "1", ["/a/*"], deleted=deleted) == off


async def test_without_the_extent_table_nothing_is_taken_off_and_the_caller_is_told(monkeypatch):
    finds = _gate(monkeypatch, {("a", "/a"): srv.CdexpApiError(409, "extents_not_built", "not built")}, "ntfs",
                  SHARED)
    told: list[bool] = []
    assert await srv._excluded_bytes("a", "1", ["/a/*", "/b/*"], no_table=told) == 0
    assert told == [True] and len(finds) == 1  # no table: no other find
    told = []
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 0  # (no_table not given)
    other = _gate(monkeypatch, {("a", "/a"): srv.CdexpApiError(503, "source_waiting", "x")}, "ntfs", SHARED)
    assert await srv._excluded_bytes("a", "1", ["/a/*"], no_table=told) == 0 and told == [] and len(other) == 1


async def test_a_shared_extent_volume_without_the_table_tells_the_caller_too(monkeypatch):
    _gate(monkeypatch, {("a", "/a"): srv.CdexpApiError(409, "extents_not_built", "not built")}, "apfs",
          SHARED)
    told: list[bool] = []
    assert await srv._excluded_bytes("a", "1", ["/a/*"], no_table=told) == 0 and told == [True]


# -- 81 (a): ext's link count ---------------------------------------------------------------------------------------

EXT = ("ext-deleted-entries",)


async def test_on_ext_a_file_is_taken_off_once_its_excluded_names_are_as_many_as_its_links(monkeypatch):
    rows_a = [_linked("/a/one", 9, 11, links=1), _linked("/a/two", 100, 12, links=2), _linked("/a/odd", 5, 13)]
    rows_b = [_linked("/b/two", 100, 12, links=2)]
    finds = _gate(monkeypatch, {("a", "/a"): (rows_a, False), ("a", "/b"): (rows_b, False)}, "ext", EXT)
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 9  # /b/two still read; /a/odd's links not known
    assert await srv._excluded_bytes("a", "1", ["/a/*", "/b/*"]) == 109
    assert await srv._excluded_bytes("a", "1", ["/a/*", "/a/two"]) == 9  # one name seen twice is still one
    assert finds[0] == ("a", "*", "/a", {"allocated": 1, "owner": 1})


async def test_on_ext_only_the_names_a_pattern_leaves_out_count(monkeypatch):
    rows = [_linked("/a/one", 9, 11, links=1), _linked("/a/kept", 50, 12, links=1)]
    _gate(monkeypatch, {("a", "/a"): (rows, False)}, "ext", EXT)  # the find lists the folder; the pattern names one
    assert await srv._excluded_bytes("a", "1", ["/a/o*"]) == 9


@pytest.mark.parametrize("change", [{"owner": None}, {"owner": {"links": True}}, {"owner": {"links": 0}},
                                    {"owner": {"links": -1}}, {"owner": {}}, {"ref": None}, {"ref": True}])
async def test_a_link_count_or_ref_not_known_takes_nothing_off(monkeypatch, change):
    _gate(monkeypatch, {("a", "/a"): ([{**_linked("/a/one", 9, 11, links=1), **change}], False)}, "ext", EXT)
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 0


async def test_ext_without_the_owner_field_or_shared_takes_nothing_off(monkeypatch):
    finds = _gate(monkeypatch, {("a", "/a"): ([_linked("/a/one", 9, 11, links=1)], False)}, "ext")
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 0 and finds == []
    on_xfs = _gate(monkeypatch, {("a", "/a"): ([_linked("/a/one", 9, 11, links=1)], False)}, "ntfs", EXT)
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 0 and on_xfs == []  # links: ext only


async def test_on_ext_without_the_table_the_find_is_asked_again_for_link_counts(monkeypatch):
    calls: list = []

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *rest, extra=None, **kw):
        calls.append(extra)
        if extra and extra.get("shared"):
            raise srv.CdexpApiError(409, "extents_not_built", "not built")
        return [_linked(f"{under}/one", 9, len(calls), links=1)], False, True

    _gate(monkeypatch, {}, "ext", EXT + SHARED)
    monkeypatch.setattr(srv, "_select", select)
    told: list[bool] = []
    assert await srv._excluded_bytes("a", "1", ["/a/*", "/b/*"], no_table=told) == 9 + 9
    assert calls == [{"allocated": 1, "shared": 1}, {"allocated": 1, "owner": 1}, {"allocated": 1, "owner": 1}]
    assert told == [True]


async def test_on_ext_with_the_table_shared_decides(monkeypatch):
    rows = [{**_shared("/a/two", 100, 12, ["/b/two"]), "owner": {"links": 2}}]
    finds = _gate(monkeypatch, {("a", "/a"): (rows, False)}, "ext", EXT + SHARED)
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 0
    assert await srv._excluded_bytes("a", "1", ["/a/*", "/b/*"]) == 100  # shared_with names /b/two: left out too
    assert finds[0][3] == {"allocated": 1, "shared": 1}


async def test_without_find_allocated_ext_asks_the_owner_only_and_takes_off_sizes(monkeypatch):
    finds = _gate(monkeypatch, {("a", "/a"): ([{**_linked("/a/one", 9, 11, links=1), "allocated": 50}], False)},
                  "ext", EXT)
    srv_features = await srv._features()

    async def without():
        return [f for f in srv_features if f != "find-allocated"]

    monkeypatch.setattr(srv, "_features", without)
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 9
    assert finds == [("a", "*", "/a", {"owner": 1})]


async def test_a_find_of_every_file_asks_no_link_counts(monkeypatch):
    finds = _gate(monkeypatch, {("a", "/"): ([_linked("/x", 9, 11, links=1)], False)}, "ext", EXT)
    assert await srv._excluded_bytes("a", "1", ["/*"]) == 0
    assert finds == [("a", "*", "/", None)]


# -- 81 (b): the refusal names cdexp_owner ---------------------------------------------------------------------------

def _refusing_gate(monkeypatch, met):
    _bytes_gate(monkeypatch, {}, features=SHARED)

    async def root(disk, volume, given=None):
        return "/"

    async def excluded(disk, volume, excludes, root="/", logical=False, deleted=False, no_table=None, fat_doubt=None):
        if disk in met:
            no_table.append(True)
        return 0

    monkeypatch.setattr(srv, "_tm_root", root)
    monkeypatch.setattr(srv, "_excluded_bytes", excluded)


@pytest.mark.parametrize("met, words", [((), None), (("a",), "On side A,"), (("b",), "On side B,"),
                                        (("a", "b"), "On sides A and B,")])
async def test_the_refusal_says_what_builds_the_extent_table(monkeypatch, met, words):
    _refusing_gate(monkeypatch, met)
    refused = await srv._diff_hash_refusal("a", "1", {**OPTIONS, "hash": True, "exclude": ["/x"]})
    assert refused.startswith("not started")
    if words is None:
        assert "cdexp_owner" not in refused
    else:
        assert srv.EXTENTS_OFF_SENTENCE.format(sides=words[3:-1]) in refused
        assert "cdexp_owner" in refused and "(clones, hard links)" in refused


async def test_the_real_gate_passes_extents_not_built_to_the_refusal(monkeypatch):
    _gate(monkeypatch, {("a", "/vm"): srv.CdexpApiError(409, "extents_not_built", "not built"),
                        ("b", "/vm"): srv.CdexpApiError(409, "extents_not_built", "not built")}, "apfs",
          SHARED)

    async def root(disk, volume, given=None):
        return "/"

    monkeypatch.setattr(srv, "_tm_root", root)
    refused = await srv._diff_hash_refusal("a", "1", {**OPTIONS, "hash": True, "exclude": ["/vm/*"]})
    assert srv.EXTENTS_OFF_SENTENCE.format(sides="sides A and B") in refused


def test_the_sentence_is_fixed_words():
    assert set(srv.EXTENTS_OFF_SENTENCE.replace("{sides}", "")) <= set(
        "abcdefghijklmnopqrstuvwxyzO_ (),.:'")


# -- 82: a stretch's busy time ---------------------------------------------------------------------------------------

def test_a_wait_this_server_did_not_see_is_not_in_the_stretchs_pace(clock):  # noqa: F811
    assert "estimated_seconds_left" not in srv._time_left(_running(_scan(20000), busy_seconds=100.0))
    clock.now = 1100.0  # 100 s on the wall clock, 90 of them a read waiting out an outage between two reads
    out = srv._time_left(_running(_scan(40000), busy_seconds=110.0))
    assert out["estimated_seconds_left"] == 30  # 10 s for 20000 clusters, 60000 left (the wall clock: 300)
    assert out["estimate_note"] == srv.ESTIMATE_PACE_NOTE + srv.ESTIMATE_STRETCH_BUSY
    assert "busy_seconds" in srv.ESTIMATE_STRETCH_BUSY


@pytest.mark.parametrize("first, last", [(None, 110.0), (100.0, None), (True, 110.0), (100.0, True),
                                         (100.0, math.nan), (-1, 110.0), (100.0, "110"), (100.0, 99.0)])
def test_without_two_busy_times_the_wall_clock_is_the_stretchs(clock, first, last):  # noqa: F811
    srv._time_left(_running(_scan(20000), busy_seconds=first))
    clock.now = 1100.0
    out = srv._time_left(_running(_scan(40000), busy_seconds=last))
    assert out["estimated_seconds_left"] == 300 and out["estimate_note"] == srv.ESTIMATE_PACE_NOTE


def test_the_stretch_needs_ten_seconds_of_busy_time(clock):  # noqa: F811
    srv._time_left(_running(_scan(20000), busy_seconds=100.0))
    clock.now = 1100.0
    out = srv._time_left(_running(_scan(40000), busy_seconds=109.0))
    assert "estimated_seconds_left" not in out and out["estimate_later_note"] == srv.ESTIMATE_LATER_NOTE


def test_the_busy_time_is_the_latest_points(clock):  # noqa: F811
    srv._time_left(_running(_scan(20000), busy_seconds=100.0))
    clock.now = 1050.0
    srv._time_left(_running(_scan(30000), busy_seconds=105.0))
    clock.now = 1100.0
    assert srv._time_left(_running(_scan(40000), busy_seconds=120.0))["estimated_seconds_left"] == 60


def test_the_second_phase_by_bytes_takes_busy_time_too(clock):  # noqa: F811
    read = "read {} of 9 entries of the directories found, {} of 1000 bytes"
    srv._time_left(_running(read.format(1, 100), busy_seconds=50.0))
    clock.now = 1200.0
    out = srv._time_left(_running(read.format(2, 300), busy_seconds=70.0))
    assert out["estimated_seconds_left"] == 70  # 20 s for 200 bytes, 700 left
    assert out["estimate_note"] == srv.ESTIMATE_BYTES_NOTE + srv.ESTIMATE_STRETCH_BUSY


def test_a_fraction_that_fell_is_estimated_by_busy_time_since_the_fall(clock):  # noqa: F811
    srv._time_left(_running("x", "diff", progress=0.6, busy_seconds=10.0))
    srv._time_left(_running("x", "diff", progress=0.1, busy_seconds=20.0))  # it fell: a new stretch
    clock.now = 1100.0
    out = srv._time_left(_running("x", "diff", progress=0.3, busy_seconds=40.0))
    assert out == {"estimated_seconds_left": 70,  # 20 s for 0.2, 0.7 left
                   "estimate_note": srv.ESTIMATE_RESTART_NOTE + srv.ESTIMATE_STRETCH_BUSY}


def test_observe_phase_keeps_each_points_busy_time(clock):  # noqa: F811
    state = srv._observe_phase(_running(_scan(20000), busy_seconds=100.0))
    assert (state["b0"], state["busy"]) == (100.0, 100.0)
    state = srv._observe_phase(_running(_scan(30000), busy_seconds=104.5))
    assert (state["b0"], state["busy"]) == (100.0, 104.5)
    state = srv._observe_phase(_running(_scan(31000)))
    assert (state["b0"], state["busy"]) == (100.0, None)


# -- 84: shared_cut ------------------------------------------------------------------------------------------------

def test_cdexp_declares_shared_cut_and_the_readme_names_it():
    assert "find-shared-cut" in _real_features(burns=True) and srv.FIND_SHARED_CUT == "find-shared-cut"
    assert "feature `find-shared-cut`" in (ROOT / "README.md").read_text()
    assert srv._shape({"path": "/a", "shared_cut": True}, False, ["shared"])["shared_cut"] is True


@pytest.mark.parametrize("fs", ["apfs", "ntfs"])
async def test_without_shared_cut_shared_takes_nothing_off(monkeypatch, fs):
    rows = [_shared("/a/lone", 7, 6, [])]
    finds = _gate(monkeypatch, {("a", "/a"): (rows, False)}, fs, ("find-shared",))
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 0 and finds == []


async def test_without_shared_cut_ext_falls_back_to_link_counts(monkeypatch):
    finds = _gate(monkeypatch, {("a", "/a"): ([_linked("/a/one", 9, 11, links=1)], False)}, "ext",
                  EXT + ("find-shared",))
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 9
    assert finds == [("a", "*", "/a", {"allocated": 1, "owner": 1})]


@pytest.mark.parametrize("cut", [True, None, 0, "false", "no key"])
async def test_a_file_cdexp_stopped_looking_at_is_never_taken_off(monkeypatch, cut):
    lone = _shared("/a/lone", 7, 6, [], held=0)
    if cut == "no key":
        del lone["shared_cut"]
    else:
        lone["shared_cut"] = cut
    _gate(monkeypatch, {("a", "/a"): ([lone, _shared("/a/two", 5, 8, [], held=0)], False)}, "apfs", SHARED)
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 5


async def test_a_cut_file_is_never_its_groups_whole_file_but_still_closes_its_sharers(monkeypatch):
    # /a/big (cut) shares with /a/x; /a/x's own look is whole and names only /a/big, which is excluded: /a/x is
    # closed and comes off whole; /a/big adds nothing, though it would add most
    big = {**_shared("/a/big", 1000, 1, ["/a/x"], held=900), "shared_cut": True}
    x = _shared("/a/x", 100, 2, ["/a/big"])
    _gate(monkeypatch, {("a", "/a"): ([big, x], False)}, "apfs", SHARED)
    assert await srv._excluded_bytes("a", "1", ["/a/*"]) == 100


@pytest.mark.parametrize("seed", range(200))
def test_cut_files_left_out_never_take_off_more_than_only_excluded_entries_hold(seed):
    # Files as block sets; a cut file's own numbers may be anything (short), and it is left out of files, as
    # _excluded_bytes leaves it; every other file's numbers are its own whole look.
    import random
    rnd = random.Random(seed)
    blocks = {f"/{c}{i}": set(rnd.sample(range(40), rnd.randint(1, 8))) for c in "xk" for i in range(4)}
    cut = {name for name in blocks if rnd.random() < 0.3}
    excluded = {name for name in blocks if name.startswith("/x")}
    files = {}
    for name in excluded - cut:
        others = [o for o in blocks if o != name and blocks[o] & blocks[name]]
        held = len(set().union(*(blocks[o] for o in others)) & blocks[name]) if others else 0
        files[name] = (len(blocks[name]), held, sorted(others) if all(o in excluded for o in others) else None)
    kept = set().union(*(blocks[n] for n in blocks if n not in excluded))
    only = set().union(*(blocks[n] for n in excluded)) - kept
    assert srv._shared_off(files) <= len(only)
