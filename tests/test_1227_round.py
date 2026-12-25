"""Fixes from the evaluation round on mcp-stable-20261224d: a where that tests a column of words for true or false."""

from __future__ import annotations

import pytest
from test_r1112 import _job

import clouddiskexplorer_mcp.server as srv

WORDS = [{"kept": "live", "n": 1}, {"kept": "missing", "n": 2}, {"kept": "live", "n": 3}, {"kept": None, "n": 4}]


async def _where(call, monkeypatch, rows, where, **more):
    _job(monkeypatch, rows, "search-index", ["search-index"])
    return await call("cdexp_job_results", job_id="1-1", where=where, **more)


@pytest.mark.parametrize("values", [[True], [False], [True, False]])
@pytest.mark.parametrize("more", [{}, {"count_only": True}])
async def test_not_in_true_on_a_column_of_words_says_that_it_left_nothing_out(call, monkeypatch, values, more):
    out = await _where(call, monkeypatch, WORDS, {"kept": {"not_in": values}}, **more)
    assert out["matched"] == 3 and out["dropped_null"] == {"kept": 1}
    assert out["where_bool_not_columns"] == ["kept"] and out["where_bool_not_note"] == srv.WHERE_BOOL_NOT_NOTE
    assert out["where_values_seen"] == {"_untrusted": srv.UNTRUSTED, "kept": ["live", "missing"]}
    assert out["where_values_seen_note"] == srv.WHERE_VALUES_SEEN_NOTE and "where_bool_columns" not in out


@pytest.mark.parametrize("rows, where", [
    ([{"kept": True}, {"kept": "live"}], {"kept": {"not_in": [True]}}),  # true and false are there
    ([{"kept": "live"}, {"kept": False}], {"kept": {"not_in": [True]}}),
    ([{"kept": None}], {"kept": {"not_in": [True]}}),  # nothing to judge by
    (WORDS, {"kept": {"not_in": ["live"]}}),
    (WORDS, {"kept": {"not_in": [True, "live"]}}),  # the text did leave rows out
    (WORDS, {"n": {"gte": 2}})])
async def test_no_word_where_the_test_could_work(call, monkeypatch, rows, where):
    out = await _where(call, monkeypatch, rows, where)
    assert not {"where_bool_not_columns", "where_bool_not_note", "where_values_seen"} & set(out)


@pytest.mark.parametrize("where", [{"kept": True}, {"kept": {"eq": False}}, {"kept": {"in": [True]}}, {"kept": {"in": [False, True]}}])
async def test_true_that_matched_nothing_gives_the_words_there(call, monkeypatch, where):
    out = await _where(call, monkeypatch, WORDS, where)
    assert out["matched"] == 0 and out["where_bool_columns"] == ["kept"] and out["where_bool_note"] == srv.WHERE_BOOL_NOTE
    assert out["where_values_seen"]["kept"] == ["live", "missing"] and "where_bool_not_columns" not in out


async def test_a_text_among_the_values_is_no_test_of_true_alone(call, monkeypatch):
    out = await _where(call, monkeypatch, WORDS, {"kept": {"in": [True, "gone"]}})
    assert out["matched"] == 0 and "where_bool_columns" not in out and out["where_absent_columns"] == ["kept"]


async def test_many_words_are_not_listed_and_numbers_are_not_words(call, monkeypatch):
    many = [{"kept": f"w{i:02}"} for i in range(srv.VALUES_SEEN_MAX + 1)]
    out = await _where(call, monkeypatch, many, {"kept": {"not_in": [True]}})
    assert out["where_bool_not_columns"] == ["kept"] and "where_values_seen" not in out
    out = await _where(call, monkeypatch, [{"kept": 1}, {"kept": 0}], {"kept": {"not_in": [True]}})
    assert out["matched"] == 2 and out["where_bool_not_columns"] == ["kept"] and "where_values_seen" not in out


# -- cdexp_system's typed installs: whole packages ----------------------------------------------------------------------

def _entry(command, *packages):
    return {"time": "2016-04-03T16:54:07Z", "action": "install", "commandline": command, "packages": ", ".join(packages)}


def test_a_long_package_list_is_cut_between_packages_the_named_ones_first():
    many = [f"lib{i:02} 1.{i}-2ubuntu3" for i in range(20)]
    cut = srv._installs_cut(_entry("apt-get install make gcc:i386 zz", *many, "gcc:i386 4.8", "make 3.81-8.2ubuntu3"))
    kept = cut["packages"].split(", ")
    assert kept[0] == "make 3.81-8.2ubuntu3" and set(kept[1:]) < {*many, "gcc:i386 4.8"} and len(kept) > 3
    assert kept[1:] == many[:len(kept) - 1] and cut["packages_left_out"] == 22 - len(kept)
    assert len(cut["packages"]) <= srv.SYSTEM_PACKAGES_CHARS < len(cut["packages"]) + len(", " + many[len(kept) - 1])
    assert "cut]" not in cut["packages"] and list(cut)[:4] == ["time", "action", "commandline", "packages"]


def test_a_package_of_another_architecture_is_the_one_that_was_named():
    many = [f"lib{i:02} 1.{i}-2ubuntu3" for i in range(20)]
    assert srv._installs_cut(_entry("apt-get install wine", *many, "wine:i386 1.6"))["packages"].startswith("wine:i386 1.6, lib00 ")


def test_short_lists_and_odd_ones_are_left_as_they_are():
    whole = _entry("apt-get install b", "a 1", "b " + "2" * (srv.SYSTEM_PACKAGES_CHARS - 7))
    assert len(whole["packages"]) == srv.SYSTEM_PACKAGES_CHARS and srv._installs_cut(whole) == whole
    assert srv._installs_cut({"commandline": None, "packages": None}) == {"commandline": None, "packages": None}
    long = srv._installs_cut(_entry("apt-get install " + "x" * 400, "y" * 200, "z 1"))
    assert len(long["commandline"]) == srv.SYSTEM_COMMAND_CHARS and long["packages_left_out"] == 1
    assert len(long["packages"]) == srv.SYSTEM_PACKAGES_CHARS and "[...cut]" in long["packages"]
    alone = srv._installs_cut({"commandline": None, "packages": "y" * 200})
    assert "packages_left_out" not in alone and len(alone["packages"]) == srv.SYSTEM_PACKAGES_CHARS
    assert "packages_left_out" in srv.SYSTEM_INSTALLS_NOTE
    stops = srv._installs_cut(_entry("apt-get install b", "a 1", "b 2", "c " + "3" * 200, "d 4"))
    assert stops["packages"] == "b 2, a 1" and stops["packages_left_out"] == 2  # in order: nothing after the first that does not fit


# -- a count with recovered: its first matches placed in a recovery job's files -----------------------------------------

async def test_a_count_places_its_first_matches_in_recovered_files(call, monkeypatch):
    from test_tools import FAT, HELLO, RECOVERED_ROWS, _recovered_job
    label, job = await _recovered_job(call, monkeypatch, RECOVERED_ROWS)
    args = {"pattern": "hello from a floppy", "encodings": ["utf-8"], "case_sensitive": True, "count_only": True}
    out = await call("cdexp_search_bytes", disk="hidden", volume=label, recovered=job["id"], **args)
    assert [m["offset"] for m in out["first_matches"]] == out["first_offsets"] and out["count"] >= 1
    match = next(m for m in out["first_matches"] if m["offset"] == HELLO - FAT)
    assert [r["path"] for r in match["recovered"]] == ["/lost/A.TXT", "/lost/B.DOC", "/lost/short"]
    assert "owner" not in match and "owners" not in out and out["first_matches_note"] == srv.FIRST_MATCHES_NOTE
    assert out["recovered"]["job"] == job["id"] and not srv.COUNT_BY_FILE & set(out["recovered"])
    assert "recovered_job" not in out and "matches" not in out
    # The whole disk, with owners: both on one match, each in its own offsets.
    both = await call("cdexp_search_bytes", disk="hidden", recovered=job["id"], owners=label, **args)
    match = next(m for m in both["first_matches"] if m["offset"] == HELLO)
    assert match["recovered_volume_offset"] == HELLO - FAT and match["recovered"] and match["owner"]
    assert both["owners"]["job"] and both["recovered"]["volume_disk_offset"] == FAT
    none = await call("cdexp_search_bytes", disk="hidden", volume=label, recovered=job["id"], **{**args, "pattern": "not there"})
    assert none["count"] == 0 and not {"recovered", "first_matches", "recovered_error"} & set(none)


async def test_a_count_names_the_recovery_job_that_could_place_it(call, monkeypatch):
    from test_tools import RECOVERED_ROWS, _recovered_job
    label, job = await _recovered_job(call, monkeypatch, RECOVERED_ROWS)
    asked = []

    async def hint(disk, volume, matches=None):
        asked.append((disk, volume, matches))
        return {"recovered_job": job["id"], "recovered_note": "the search's"}

    monkeypatch.setattr(srv, "_recovered_hint", hint)
    args = {"disk": "hidden", "volume": label, "encodings": ["utf-8"], "count_only": True}
    out = await call("cdexp_search_bytes", pattern="hello from a floppy", **args)
    assert out["recovered_job"] == job["id"] and out["recovered_note"] == srv.COUNT_RECOVERED_NOTE
    assert asked == [("hidden", label, [{"offset": at} for at in out["first_offsets"]])]
    assert "recovered_job" not in await call("cdexp_search_bytes", pattern="not there", **args) and len(asked) == 1

    async def nothing(*_a):
        return {}

    monkeypatch.setattr(srv, "_recovered_hint", nothing)
    assert "recovered_note" not in await call("cdexp_search_bytes", pattern="hello from a floppy", **args)


PLACE = {"id": "1-4", "number": "4", "analysis": "fat-orphans", "volume": "0", "base": None, "rows": 1}


async def test_a_count_stands_when_the_recovery_job_cannot_be_read(monkeypatch):
    async def gone(*_a):
        raise srv.ToolError("that job is gone")

    monkeypatch.setattr(srv, "_recovered_in", gone)
    named = {"owners": {"job": "1-9"}, "first_matches": [{"offset": 5, "owner": [{"path": "/a"}]}]}
    assert await srv._first_recovered(PLACE, named, [5], 9000) == {**named, "recovered_error": "that job is gone"}
    assert await srv._first_recovered(PLACE, {}, [], 9000) == {}


async def test_a_counts_placements_stay_within_their_room(monkeypatch):
    rows = [{"path": "/lost/" + "x" * 900, "kind": "file", "size": 1 << 20, "data_offset": 0}]

    async def get(*_segments, params=None):
        return {"total": 1, "rows": rows[params["offset"]:]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    named = {"first_matches": [{"offset": at, "owner": [{"path": "/a"}]} for at in range(20)]}
    out = await srv._first_recovered(PLACE, named, list(range(20)), 16000)
    held = [m for m in out["first_matches"] if "recovered" in m]
    assert 0 < len(held) < 20 and out["recovered"]["placements_not_shown"] == 20 - len(held)
    assert out["recovered"]["placements_not_shown_note"] == srv.COUNT_NOT_SHOWN_NOTE
    assert srv._size(out) - srv._size(named) <= 16000 and all(m["owner"] for m in out["first_matches"])
    assert not any("recovered" in m for m in named["first_matches"])  # what was given is not changed


# -- an offer whose analysis ran on the other of a volume and its replayed view -----------------------------------------

@pytest.mark.parametrize("volume, ran, other", [
    ("0", [("0@replayed", "packages", "done")], "0@replayed"),
    ("0@replayed", [("0", "packages", "done")], "0"),
    ("0", [("0@replayed", "packages", "running")], "0@replayed"),
    ("0", [("0@replayed", "persistence", "done")], None),  # another kind
    ("0", [("1@replayed", "packages", "done")], None),  # another volume's view
    ("0", [("0@replayed", "packages", "error")], None),
    ("0", [], None)])
async def test_an_offer_run_on_the_other_view_stays_listed_and_says_so(call, monkeypatch, volume, ran, other):
    generation = await srv.client.generation()

    async def known():
        return [(f"1-{i}", "lx", v, kind, {}, status) for i, (v, kind, status) in enumerate(ran)]

    async def worth(_arguments):
        return False

    offer = {"disk": "lx", "volume": volume, "kind": "packages", "options": {}}
    monkeypatch.setattr(srv, "_runs_known", known)
    monkeypatch.setattr(srv, "_not_worth_offering", worth)
    monkeypatch.setattr(srv, "_offers", {(str(generation), srv._offer_key(offer)): {**offer, "why": "w"}})
    out = await call("cdexp_flagged")
    assert out["offered_not_run"] == [{**offer, "why": "w", **({"ran_on_other_view": other} if other else {})}]
    assert out["offered_not_run_note"] == srv.OFFERED_NOT_RUN_NOTE + (srv.OTHER_VIEW_NOTE if other else "")


async def test_an_offer_with_no_volume_has_no_other_view():
    assert srv._ran_on_other_view({"disk": "lx", "kind": "check-disk"}, []) == {}
    assert srv._ran_on_other_view({"disk": "lx", "volume": "", "kind": "check-disk"},
                                  [("1-1", "lx", "@replayed", "check-disk", {}, "done")]) == {}


# -- cdexp_find's by_folder at a depth ----------------------------------------------------------------------------------

def _found(monkeypatch, paths):
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] == "find":
            return [{"path": p, "name": p.rsplit("/", 1)[-1], "kind": "file", "size": 10, "ref": i} for i, p in enumerate(paths)], {}
        return await real(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)


TREE = ["/t.txt", "/d/x.txt", "/d/a/1", "/d/a/2", "/d/a/k/3", "/d/a/k/l/4", "/d/b/5"]


@pytest.mark.parametrize("more, counts", [
    ({"by_folder": True}, {"/d": 6, "/": 1}),
    ({"folder_depth": 2}, {"/d/a": 4, "/": 1, "/d/": 1, "/d/b": 1}),
    ({"by_folder": True, "folder_depth": 3}, {"/d/a/": 2, "/d/a/k": 2, "/": 1, "/d/": 1, "/d/b/": 1}),
    ({"folder_depth": 64}, {"/d/a/": 2, "/": 1, "/d/": 1, "/d/a/k/": 1, "/d/a/k/l/": 1, "/d/b/": 1})])
async def test_find_counts_by_folder_at_a_depth(call, indexed_ntfs, monkeypatch, more, counts):
    _found(monkeypatch, TREE)
    out = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="*", **more)
    assert {k: v["entries"] for k, v in out["by_folder"].items()} == counts and "entries" not in out
    assert all(v["bytes"] == 10 * v["entries"] for v in out["by_folder"].values())
    assert out["by_folder_note"] == srv.BY_FOLDER_KEYS_NOTE and "by_folder_total" not in out


async def test_the_depth_is_counted_from_under(call, indexed_ntfs, monkeypatch):
    _found(monkeypatch, [p for p in TREE if p.startswith("/d/")])
    out = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="*", under="/d", folder_depth=2)
    assert {k: v["entries"] for k, v in out["by_folder"].items()} == {"/d/a/": 2, "/d/a/k": 2, "/d/": 1, "/d/b/": 1}


@pytest.mark.parametrize("chars, most", [(4, srv.BY_FOLDER_MAX), (900, 60)])
async def test_a_map_of_many_folders_stays_within_the_page(call, indexed_ntfs, monkeypatch, chars, most):
    _found(monkeypatch, [f"/{'f' * chars}{i:03}/{j}" for i in range(250) for j in range(1 + (i == 249))])
    out = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="*", by_folder=True)
    assert 0 < len(out["by_folder"]) <= most and out["by_folder_total"] == 250
    assert next(iter(out["by_folder"])) == f"/{'f' * chars}249"  # the most entries first
    assert out["by_folder_note"] == srv.BY_FOLDER_KEYS_NOTE + srv.BY_FOLDER_CUT_NOTE
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET and (chars > 4 or len(out["by_folder"]) == most)


# -- a where that leaves rows out by one of a row's joined values gives the call that keeps them -------------------------

RAN = [{"program": "tool.exe", "paths": "C:\\Windows\\System32\\tool.exe | C:\\Users\\a\\tool.exe", "ran": True},
       {"program": "calc.exe", "paths": "C:\\Windows\\System32\\calc.exe", "ran": True},
       {"program": "own.exe", "paths": "C:\\Users\\a\\own.exe", "ran": False}]
HIDE = {"not_any": ["\\windows\\"]}


async def test_the_ready_call_keeps_every_row_with_the_values_that_pass(call, monkeypatch):
    _job(monkeypatch, RAN, "launched", ["launched"])
    out = await call("cdexp_job_results", job_id="1-1", where={"paths": HIDE, "program": {"not_any": ["calc"]}},
                     columns=["program"], rows_as="table", max_cell_chars=400, limit=7)
    ready = out["where_joined_call"]
    assert ready == {"tool": "cdexp_job_results", "arguments": {
        "job_id": "1-1", "where": {"program": {"not_any": ["calc"]}}, "items": {"paths": HIDE}, "columns": ["program", "paths"],
        "limit": 7, "max_cell_chars": 400, "rows_as": "table"}}
    assert out["where_joined_call_note"] == srv.JOINED_CALL_NOTE and out["matched"] == 1
    assert out["where_joined_note"] == srv.JOINED_WHERE_NOTE.format(columns="paths")
    plain = (await call("cdexp_job_results", job_id="1-1", where={"paths": HIDE}))["where_joined_call"]["arguments"]
    assert plain == {"job_id": "1-1", "items": {"paths": HIDE}, "columns": ["program", "ran", "paths"]}  # the default page's, and it
    shown = await call("cdexp_job_results", **plain)
    assert [r["paths"] for r in shown["rows"]] == ["C:\\Users\\a\\tool.exe", None, "C:\\Users\\a\\own.exe"]
    assert "where_joined_call" not in shown and "where_joined_note" not in shown


@pytest.mark.parametrize("where, more", [
    ({"paths": {"not_any": ["zzz"]}}, {}),  # it left nothing out
    ({"paths": {**HIDE, "exists": True}}, {}),  # a test that items would read another way
    ({"paths": {**HIDE, "prefix": "C:"}}, {}),
    ({"paths": HIDE}, {"items": {"paths": {"not_any": ["b"]}}}),  # its items are given
    ({"program": {"not_any": ["calc"]}}, {})])  # no joined column
async def test_no_ready_call_where_it_would_not_be_this_test(call, monkeypatch, where, more):
    _job(monkeypatch, RAN, "launched", ["launched"])
    assert "where_joined_call" not in await call("cdexp_job_results", job_id="1-1", where=where, **more)


async def test_a_regex_on_joined_values_is_told_what_items_takes(call, monkeypatch):
    _job(monkeypatch, RAN, "launched", ["launched"])
    out = await call("cdexp_job_results", job_id="1-1", where={"paths": {"not_regex": "system32"}})
    assert out["matched"] == 1 and "where_joined_call" not in out
    assert out["where_joined_note"] == ". ".join(n.format(columns="paths") for n in (srv.JOINED_WHERE_NOTE, srv.JOINED_REGEX_NOTE))
