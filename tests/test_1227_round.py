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
